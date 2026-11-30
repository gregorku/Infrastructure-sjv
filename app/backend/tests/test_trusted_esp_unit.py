"""Unit checks for trusted ESP TX1 helpers. No database."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from sjv_ingest.contract import Item, SourceTime
from sjv_ingest.service import IngestRejected
from sjv_ingest.trusted_esp import (
    ESP_QUEUE_PROOF_BASIS,
    EXPECTED_REGISTER_SQLSTATES,
    TRUSTED_NAMESPACE,
    TRUSTED_TRANSPORT,
    ActiveEspLookup,
    TrustedEspAuth,
    TrustedEspAcceptInput,
    _active_esp_instance,
    _resolve_p4_and_maybe_register,
    build_trusted_envelope,
    collect_v_set,
    has_p7_duplicate,
    item_passes_p3_p6,
    plan_proof_basis,
    trusted_esp_accept,
)
from sjv_ingest.validate import DUPLICATE_ITEM_INDEX, INVALID_TIME

INSTANCE_A = "aaaaaaaaaaaaaaaa"
INSTANCE_B = "bbbbbbbbbbbbbbbb"


def _item(
    index,
    *,
    instance=INSTANCE_A,
    boot=1,
    seq=1,
    rx_instance=None,
    rx_boot=None,
    uptime=10,
    device_rx_unix_ms=None,
    msg_key=None,
    namespace="https",
    proof_basis="esp_queue_v1",
):
    key = msg_key if msg_key is not None else f"{instance}-{boot}-{seq}"
    rx = instance if rx_instance is None else rx_instance
    boot_col = boot if rx_boot is None else rx_boot
    return Item(
        index=index,
        original=b"x",
        message_kind="raw_wmbus",
        msg_key=key,
        msg_key_namespace=namespace,
        proof_basis=proof_basis,
        source_time=SourceTime(
            rx_instance_id=rx,
            rx_boot=boot_col,
            rx_uptime_ms=uptime,
            device_rx_unix_ms=device_rx_unix_ms,
        ),
    )


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class TrustedEspUnitTest(unittest.TestCase):
    def test_v_set_order_independent_multi(self):
        ab = (_item(0, instance=INSTANCE_A), _item(1, instance=INSTANCE_B))
        ba = (_item(0, instance=INSTANCE_B), _item(1, instance=INSTANCE_A))
        self.assertEqual(collect_v_set(ab), frozenset({INSTANCE_A, INSTANCE_B}))
        self.assertEqual(collect_v_set(ab), collect_v_set(ba))

    def test_v_set_key_a_rx_b(self):
        items = (
            _item(
                0,
                instance=INSTANCE_A,
                rx_instance=INSTANCE_B,
            ),
        )
        self.assertEqual(collect_v_set(items), frozenset({INSTANCE_A, INSTANCE_B}))
        planned = plan_proof_basis(
            items,
            v_set=collect_v_set(items),
            p7_duplicate=False,
            p4_allows=True,
        )
        self.assertEqual(planned[0], None)
        self.assertFalse(item_passes_p3_p6(items[0]))

    def test_v_set_both_branches_same(self):
        items = (_item(0, instance=INSTANCE_A, rx_instance=INSTANCE_A),)
        self.assertEqual(collect_v_set(items), frozenset({INSTANCE_A}))

    def test_v_set_rx_only_when_key_invalid(self):
        items = (
            _item(
                0,
                msg_key="not-a-canonical-key",
                rx_instance=INSTANCE_B,
                rx_boot=1,
            ),
        )
        self.assertEqual(collect_v_set(items), frozenset({INSTANCE_B}))

    def test_p7_uses_trusted_namespace(self):
        a = _item(0, namespace="https", seq=1)
        b = _item(1, namespace="device", seq=1)
        # Same msg_key text; wire namespaces differ — P7 still sees duplicate under mqtt.
        self.assertTrue(has_p7_duplicate((a, b)))

    def test_build_envelope_discards_wire_basis_and_namespace(self):
        auth = TrustedEspAuth(device_id=9, ingest_source_id=3, endpoint_id=4)
        items = (_item(0, namespace="https", proof_basis="esp_queue_v1"),)
        env = build_trusted_envelope(
            auth,
            datetime(2026, 11, 30, tzinfo=timezone.utc),
            b"body",
            items,
        )
        self.assertEqual(env.transport, TRUSTED_TRANSPORT)
        self.assertEqual(env.device_id, 9)
        self.assertEqual(env.ingest_source_id, 3)
        self.assertEqual(env.endpoint_id, 4)
        self.assertIsNone(env.items[0].proof_basis)
        self.assertEqual(env.items[0].msg_key_namespace, TRUSTED_NAMESPACE)

    def test_build_envelope_applies_final_basis(self):
        auth = TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3)
        items = (_item(0),)
        env = build_trusted_envelope(
            auth,
            datetime(2026, 11, 30, tzinfo=timezone.utc),
            b"body",
            items,
            proof_basis_by_index={0: ESP_QUEUE_PROOF_BASIS},
        )
        self.assertEqual(env.items[0].proof_basis, ESP_QUEUE_PROOF_BASIS)
        self.assertEqual(env.items[0].msg_key_namespace, TRUSTED_NAMESPACE)

    def test_plan_p7_forces_all_null(self):
        items = (_item(0, seq=1), _item(1, seq=1))
        planned = plan_proof_basis(
            items,
            v_set=frozenset({INSTANCE_A}),
            p7_duplicate=True,
            p4_allows=True,
        )
        self.assertEqual(planned, {0: None, 1: None})

    def test_plan_multi_v_forces_all_null(self):
        items = (_item(0, instance=INSTANCE_A), _item(1, instance=INSTANCE_B))
        planned = plan_proof_basis(
            items,
            v_set=collect_v_set(items),
            p7_duplicate=False,
            p4_allows=True,
        )
        self.assertEqual(planned, {0: None, 1: None})

    def test_plan_happy_path(self):
        items = (_item(0),)
        planned = plan_proof_basis(
            items,
            v_set=frozenset({INSTANCE_A}),
            p7_duplicate=False,
            p4_allows=True,
        )
        self.assertEqual(planned[0], ESP_QUEUE_PROOF_BASIS)

    def test_expected_register_sqlstates_exact(self):
        self.assertEqual(
            EXPECTED_REGISTER_SQLSTATES,
            frozenset({"SJ014", "SJ015", "23505", "23P01"}),
        )

    def test_input_types(self):
        auth = TrustedEspAuth(1, 2, 3)
        delivery = TrustedEspAcceptInput(
            auth=auth,
            server_received_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
            original=b"{}",
            items=(),
        )
        self.assertEqual(delivery.auth.device_id, 1)
        self.assertEqual(delivery.items, ())

    def test_active_esp_none_single_multiple(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        self.assertEqual(_active_esp_instance(conn, 1), ActiveEspLookup("none"))

        conn.execute.return_value = _Rows([(INSTANCE_A,)])
        self.assertEqual(
            _active_esp_instance(conn, 1), ActiveEspLookup("single", INSTANCE_A)
        )

        conn.execute.return_value = _Rows([(INSTANCE_A,), (INSTANCE_B,)])
        self.assertEqual(_active_esp_instance(conn, 1), ActiveEspLookup("multiple"))

    def test_multiple_active_fail_closed_no_register(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([(INSTANCE_A,), (INSTANCE_B,)])
        conn.transaction = MagicMock()

        allowed = _resolve_p4_and_maybe_register(
            conn,
            device_id=42,
            v_set=frozenset({INSTANCE_A}),
            p7_duplicate=False,
            provisional={0: ESP_QUEUE_PROOF_BASIS},
        )
        self.assertFalse(allowed)
        # Only the SELECT of active rows — never register_free.
        self.assertEqual(conn.execute.call_count, 1)
        sql = conn.execute.call_args.args[0]
        self.assertIn("device_external_ids", sql)
        self.assertNotIn("sjv_esp_instance_register_free", sql)
        conn.transaction.assert_not_called()

    def test_duplicate_item_index_rejected_before_insert(self):
        auth = TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3)
        delivery = TrustedEspAcceptInput(
            auth=auth,
            server_received_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
            original=b"dup-idx",
            items=(_item(0, seq=1), _item(0, seq=2)),
        )
        conn = MagicMock()
        conn.autocommit = True
        with self.assertRaises(IngestRejected) as ctx:
            trusted_esp_accept(conn, delivery)
        codes = {issue.code for issue in ctx.exception.issues}
        self.assertIn(DUPLICATE_ITEM_INDEX, codes)
        conn.execute.assert_not_called()

    def test_device_rx_unix_ms_rejects_bool_float_decimal_for_basis(self):
        self.assertFalse(
            item_passes_p3_p6(_item(0, device_rx_unix_ms=True))
        )
        self.assertFalse(
            item_passes_p3_p6(_item(0, device_rx_unix_ms=1.5))
        )
        self.assertFalse(
            item_passes_p3_p6(_item(0, device_rx_unix_ms=Decimal("1")))
        )
        self.assertTrue(
            item_passes_p3_p6(_item(0, device_rx_unix_ms=0))
        )

    def test_device_rx_unix_ms_invalid_blocked_by_validate(self):
        auth = TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3)
        delivery = TrustedEspAcceptInput(
            auth=auth,
            server_received_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
            original=b"bad-rx-unix",
            items=(_item(0, device_rx_unix_ms=1.25),),
        )
        conn = MagicMock()
        conn.autocommit = True
        with self.assertRaises(IngestRejected) as ctx:
            trusted_esp_accept(conn, delivery)
        codes = {issue.code for issue in ctx.exception.issues}
        self.assertIn(INVALID_TIME, codes)
        conn.execute.assert_not_called()

    def test_foreign_v_sj015_savepoint_returns_false(self):
        import sys
        import types
        from unittest.mock import patch

        class SJ015(Exception):
            sqlstate = "SJ015"

        fake_psycopg = types.SimpleNamespace(Error=SJ015)
        conn = MagicMock()
        # First execute: active lookup → none; second: register_free raises SJ015.
        conn.execute.side_effect = [
            _Rows([]),
            SJ015("foreign"),
        ]
        savepoint = MagicMock()
        savepoint.__enter__ = MagicMock(return_value=None)
        savepoint.__exit__ = MagicMock(return_value=False)
        conn.transaction.return_value = savepoint

        with patch.dict(sys.modules, {"psycopg": fake_psycopg}):
            allowed = _resolve_p4_and_maybe_register(
                conn,
                device_id=7,
                v_set=frozenset({INSTANCE_A}),
                p7_duplicate=False,
                provisional={0: ESP_QUEUE_PROOF_BASIS},
            )
        self.assertFalse(allowed)
        conn.transaction.assert_called_once_with()
        register_call = conn.execute.call_args_list[1]
        self.assertIn("sjv_esp_instance_register_free", register_call.args[0])
        self.assertEqual(register_call.args[1], (7, INSTANCE_A))


if __name__ == "__main__":
    unittest.main()
