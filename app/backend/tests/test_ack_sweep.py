"""Unit checks for T3-C.2a/2b ACK sweep. No live DB / MQTT."""

from __future__ import annotations

import ast
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import psycopg

from sjv_ingest.ack import AckResult, ApplicationAck, ApplicationAckError
from sjv_ingest.ack_loader import DeliverySnapshotError
from sjv_ingest.ack_sweep import (
    ESP_MQTT_ENDPOINT_CODE,
    AckSweepCandidate,
    AckSweepMetrics,
    AckSweepMonthResult,
    _CANDIDATES_SQL,
    _LIST_PAYLOAD_PARTITIONS_SQL,
    fetch_ack_candidates,
    list_ack_sweep_months,
    sweep_ack_month,
    sweep_ack_run,
)
from sjv_ingest.recovery import default_hot_path_months


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


MONTH = date(2026, 11, 1)
OLDER = date(2026, 9, 1)
RECEIVED = datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc)


def _row(
    payload_id=10,
    *,
    month=MONTH,
    device_id=1,
    device_code="ESP-SJV-001",
    source_id=2,
    endpoint_id=3,
    received_at=RECEIVED,
):
    return (
        payload_id,
        month,
        device_id,
        device_code,
        source_id,
        endpoint_id,
        received_at,
    )


def _candidate(payload_id=10, *, month=MONTH) -> AckSweepCandidate:
    return AckSweepCandidate(
        payload_id=payload_id,
        partition_month=month,
        device_id=1,
        device_code="ESP-SJV-001",
        ingest_source_id=2,
        endpoint_id=3,
        received_at=RECEIVED,
    )


class FetchAckCandidatesInputTest(unittest.TestCase):
    def test_rejects_bool_batch_size(self):
        with self.assertRaises(TypeError):
            fetch_ack_candidates(MagicMock(), MONTH, batch_size=True)

    def test_rejects_zero_and_negative_batch_size(self):
        conn = MagicMock()
        with self.assertRaises(ValueError):
            fetch_ack_candidates(conn, MONTH, batch_size=0)
        with self.assertRaises(ValueError):
            fetch_ack_candidates(conn, MONTH, batch_size=-1)
        conn.execute.assert_not_called()

    def test_rejects_bool_after_payload_id(self):
        with self.assertRaises(TypeError):
            fetch_ack_candidates(MagicMock(), MONTH, after_payload_id=False)

    def test_rejects_negative_after_payload_id(self):
        conn = MagicMock()
        with self.assertRaises(ValueError):
            fetch_ack_candidates(conn, MONTH, after_payload_id=-1)
        conn.execute.assert_not_called()

    def test_rejects_non_first_of_month(self):
        with self.assertRaises(ValueError):
            fetch_ack_candidates(MagicMock(), date(2026, 11, 15))

    def test_rejects_datetime_as_partition_month(self):
        with self.assertRaises(TypeError):
            fetch_ack_candidates(MagicMock(), datetime(2026, 11, 1, tzinfo=timezone.utc))


class FetchAckCandidatesSqlTest(unittest.TestCase):
    def test_sql_filters_and_parameters(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        fetch_ack_candidates(conn, MONTH, after_payload_id=7, batch_size=25)
        sql, params = conn.execute.call_args.args[0], conn.execute.call_args.args[1]
        self.assertIs(sql, _CANDIDATES_SQL)
        self.assertIn("e.code = %(endpoint_code)s", sql)
        self.assertIn("e.transport = 'mqtt'", sql)
        self.assertNotIn("e.status", sql)
        self.assertNotIn("d.status", sql)
        self.assertIn("p.transport = 'mqtt'", sql)
        self.assertIn("p.device_id IS NOT NULL", sql)
        self.assertIn("s.kind = 'device'", sql)
        self.assertIn("s.device_id = p.device_id", sql)
        self.assertIn("i.message_kind IS DISTINCT FROM %(message_kind)s", sql)
        self.assertIn(
            "i.msg_key_namespace IS DISTINCT FROM %(msg_key_namespace)s",
            sql,
        )
        self.assertIn("ingest_receipts", sql)
        self.assertIn("NOT EXISTS", sql)
        self.assertIn("ORDER BY p.id", sql)
        self.assertIn("LIMIT %(batch_size)s", sql)
        self.assertIn("p.id > %(after_payload_id)s::bigint", sql)
        self.assertNotIn("proof_basis", sql)
        self.assertNotIn("content_kind", sql)
        self.assertNotIn("mqtt_topic", sql)
        self.assertEqual(params["endpoint_code"], ESP_MQTT_ENDPOINT_CODE)
        self.assertEqual(params["partition_month"], MONTH)
        self.assertEqual(params["message_kind"], "raw_wmbus")
        self.assertEqual(params["msg_key_namespace"], "mqtt")
        self.assertEqual(params["after_payload_id"], 7)
        self.assertEqual(params["batch_size"], 25)

    def test_first_page_passes_null_after(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        fetch_ack_candidates(conn, MONTH)
        params = conn.execute.call_args.args[1]
        self.assertIsNone(params["after_payload_id"])

    def test_empty_page(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        self.assertEqual(fetch_ack_candidates(conn, MONTH), ())

    def test_maps_rows_to_candidates_in_order(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([_row(10), _row(20)])
        page = fetch_ack_candidates(conn, MONTH, batch_size=2)
        self.assertEqual(len(page), 2)
        self.assertEqual(
            page[0],
            AckSweepCandidate(
                payload_id=10,
                partition_month=MONTH,
                device_id=1,
                device_code="ESP-SJV-001",
                ingest_source_id=2,
                endpoint_id=3,
                received_at=RECEIVED,
            ),
        )
        self.assertEqual(page[1].payload_id, 20)
        self.assertIsInstance(page[0], AckSweepCandidate)

    def test_stable_order_follows_sql_order_by_id(self):
        self.assertIn("ORDER BY p.id", _CANDIDATES_SQL)

    def test_single_execute_read_only(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([_row()])
        fetch_ack_candidates(conn, MONTH)
        self.assertEqual(conn.execute.call_count, 1)
        self.assertEqual(
            conn.execute.call_args,
            call(
                _CANDIDATES_SQL,
                {
                    "endpoint_code": ESP_MQTT_ENDPOINT_CODE,
                    "partition_month": MONTH,
                    "message_kind": "raw_wmbus",
                    "msg_key_namespace": "mqtt",
                    "after_payload_id": None,
                    "batch_size": 100,
                },
            ),
        )


class ListAckSweepMonthsTest(unittest.TestCase):
    def test_uses_pg_catalog_sql(self):
        self.assertIn("pg_inherits", _LIST_PAYLOAD_PARTITIONS_SQL)
        self.assertIn("pg_class", _LIST_PAYLOAD_PARTITIONS_SQL)
        self.assertIn("ingest_payloads", _LIST_PAYLOAD_PARTITIONS_SQL)
        self.assertIn("^ingest_payloads_p[0-9]{6}$", _LIST_PAYLOAD_PARTITIONS_SQL)

    def test_chronological_unique_months(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows(
            [
                ("ingest_payloads_p202611",),
                ("ingest_payloads_p202609",),
                ("ingest_payloads_p202610",),
                ("ingest_payloads_p202609",),
            ]
        )
        months = list_ack_sweep_months(conn)
        self.assertEqual(
            months,
            (date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)),
        )
        self.assertIs(_LIST_PAYLOAD_PARTITIONS_SQL, conn.execute.call_args.args[0])

    def test_ignores_malformed_and_unrelated_names(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows(
            [
                ("ingest_payloads_p202613",),  # invalid month
                ("ingest_receipts_p202609",),
                ("ingest_payloads_p2026",),
                ("ingest_payloads_p202609",),
            ]
        )
        # SQL already filters pattern; Python still rejects invalid month 13.
        months = list_ack_sweep_months(conn)
        self.assertEqual(months, (date(2026, 9, 1),))

    def test_ignores_invalid_year_zero(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows(
            [
                ("ingest_payloads_p000001",),
                ("ingest_payloads_p202610",),
            ]
        )
        months = list_ack_sweep_months(conn)
        self.assertEqual(months, (date(2026, 10, 1),))

    def test_empty_partitions(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        self.assertEqual(list_ack_sweep_months(conn), ())


class SweepAckMonthTest(unittest.TestCase):
    def test_pages_then_builds_in_order(self):
        conn = MagicMock()
        order: list[str] = []
        pages = {
            None: (_candidate(1), _candidate(2)),
            2: (_candidate(3),),
            3: (),
        }

        def fetch_side_effect(c, month, *, after_payload_id=None, batch_size=100):
            order.append(f"fetch:{after_payload_id}")
            return pages[after_payload_id]

        def build_side_effect(c, payload_id, partition_month):
            order.append(f"build:{payload_id}")
            return ApplicationAck(
                results=(AckResult(msg_key=f"k-{payload_id}", status="accepted"),)
            )

        with (
            patch(
                "sjv_ingest.ack_sweep.fetch_ack_candidates",
                side_effect=fetch_side_effect,
            ),
            patch(
                "sjv_ingest.ack_sweep.build_application_ack",
                side_effect=build_side_effect,
            ),
        ):
            result = sweep_ack_month(conn, MONTH, batch_size=2)

        self.assertEqual(
            order,
            [
                "fetch:None",
                "build:1",
                "build:2",
                "fetch:2",
                "build:3",
            ],
        )
        self.assertEqual(
            result,
            AckSweepMonthResult(
                partition_month=MONTH,
                candidates=3,
                built=3,
                incomplete=0,
                candidate_errors=0,
            ),
        )

    def test_none_counts_as_incomplete(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.ack_sweep.fetch_ack_candidates",
                side_effect=[(_candidate(5),), ()],
            ),
            patch(
                "sjv_ingest.ack_sweep.build_application_ack",
                return_value=None,
            ),
        ):
            result = sweep_ack_month(conn, MONTH, batch_size=10)
        self.assertEqual(result.incomplete, 1)
        self.assertEqual(result.built, 0)
        self.assertEqual(result.candidate_errors, 0)

    def test_domain_error_continues(self):
        conn = MagicMock()

        def build_side_effect(c, payload_id, partition_month):
            if payload_id == 1:
                raise DeliverySnapshotError("dup receipts")
            if payload_id == 2:
                raise ApplicationAckError("empty")
            return ApplicationAck(
                results=(AckResult(msg_key="ok", status="accepted"),)
            )

        with (
            patch(
                "sjv_ingest.ack_sweep.fetch_ack_candidates",
                side_effect=[
                    (_candidate(1), _candidate(2), _candidate(3)),
                    (),
                ],
            ),
            patch(
                "sjv_ingest.ack_sweep.build_application_ack",
                side_effect=build_side_effect,
            ),
        ):
            result = sweep_ack_month(conn, MONTH, batch_size=10)
        self.assertEqual(result.candidates, 3)
        self.assertEqual(result.built, 1)
        self.assertEqual(result.candidate_errors, 2)

    def test_database_error_aborts(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.ack_sweep.fetch_ack_candidates",
                side_effect=[(_candidate(1), _candidate(2)), ()],
            ),
            patch(
                "sjv_ingest.ack_sweep.build_application_ack",
                side_effect=[
                    ApplicationAck(
                        results=(AckResult(msg_key="a", status="accepted"),)
                    ),
                    psycopg.OperationalError("db down"),
                ],
            ),
        ):
            with self.assertRaises(psycopg.OperationalError):
                sweep_ack_month(conn, MONTH, batch_size=10)


class SweepAckRunTest(unittest.TestCase):
    def test_aggregates_across_months_oldest_first(self):
        conn = MagicMock()
        seen_months: list[date] = []

        def month_side_effect(c, month, *, batch_size=100):
            seen_months.append(month)
            if month == OLDER:
                return AckSweepMonthResult(OLDER, 2, 1, 1, 0)
            return AckSweepMonthResult(MONTH, 3, 2, 0, 1)

        with (
            patch(
                "sjv_ingest.ack_sweep.list_ack_sweep_months",
                return_value=(OLDER, MONTH),
            ),
            patch(
                "sjv_ingest.ack_sweep.sweep_ack_month",
                side_effect=month_side_effect,
            ),
        ):
            metrics = sweep_ack_run(conn, batch_size=50)

        self.assertEqual(seen_months, [OLDER, MONTH])
        self.assertEqual(metrics.months, 2)
        self.assertEqual(metrics.candidates, 5)
        self.assertEqual(metrics.built, 3)
        self.assertEqual(metrics.incomplete, 1)
        self.assertEqual(metrics.candidate_errors, 1)
        self.assertEqual(len(metrics.month_results), 2)
        self.assertIsInstance(metrics, AckSweepMetrics)

    def test_does_not_use_recovery_hot_path_window(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.ack_sweep.list_ack_sweep_months",
                return_value=(OLDER, date(2026, 10, 1), MONTH),
            ) as mock_list,
            patch(
                "sjv_ingest.ack_sweep.sweep_ack_month",
                return_value=AckSweepMonthResult(MONTH, 0, 0, 0, 0),
            ),
        ):
            metrics = sweep_ack_run(conn)
        mock_list.assert_called_once_with(conn)
        self.assertEqual(metrics.months, 3)
        hot = default_hot_path_months(
            datetime(2026, 11, 15, tzinfo=timezone.utc)
        )
        self.assertNotEqual(tuple(mock_list.return_value), hot)
        self.assertEqual(len(mock_list.return_value), 3)

    def test_list_db_error_propagates(self):
        with patch(
            "sjv_ingest.ack_sweep.list_ack_sweep_months",
            side_effect=psycopg.OperationalError("catalog"),
        ):
            with self.assertRaises(psycopg.OperationalError):
                sweep_ack_run(MagicMock())


class AckSweepModuleSafetyTest(unittest.TestCase):
    def test_no_mqtt_client_imports(self):
        import sjv_ingest.ack_sweep as mod

        tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".", 1)[0])
        for forbidden in ("paho", "mosquitto", "aiomqtt", "gmqtt"):
            self.assertNotIn(forbidden, roots)

    def test_module_has_no_write_sql_verbs(self):
        import sjv_ingest.ack_sweep as mod

        source = Path(mod.__file__).read_text(encoding="utf-8").upper()
        for verb in ("INSERT ", "UPDATE ", "DELETE ", "CREATE ", "ALTER ", "DROP "):
            self.assertNotIn(verb, source)


if __name__ == "__main__":
    unittest.main()
