"""Unit checks for O1 R20 gate, S3 detection, and TX2 rowcount guard. No database."""

from __future__ import annotations

import unittest

from sjv_ingest.contract import Envelope, Item, SourceTime
from sjv_ingest.evaluator import (
    _allows_r20,
    _duplicate_msg_key_identities,
    _require_agreeing_optional,
    _require_one_row,
    _r20_message_kind,
)


def _item(**overrides):
    values = {
        "index": 0,
        "original": b"x",
        "message_kind": "raw_wmbus",
        "msg_key": "k",
        "msg_key_namespace": "mqtt",
        "proof_basis": "esp_queue_v1",
        "source_time": SourceTime(
            rx_instance_id="9f3c51a07be2d410",
            rx_boot=1,
            rx_uptime_ms=1,
        ),
    }
    values.update(overrides)
    return Item(**values)


class _RowCount:
    def __init__(self, rowcount):
        self.rowcount = rowcount


class EvaluatorO1UnitTest(unittest.TestCase):
    def test_allows_r20_is_o1_gate_only(self):
        self.assertTrue(_allows_r20("esp_queue_v1", "k", "mqtt"))
        self.assertFalse(_allows_r20(None, "k", "mqtt"))
        self.assertFalse(_allows_r20("other", "k", "mqtt"))
        self.assertFalse(_allows_r20("esp_queue_v1", "k", "https"))
        self.assertFalse(_allows_r20("esp_queue_v1", "", "mqtt"))
        self.assertFalse(_allows_r20("esp_queue_v1", "   ", "mqtt"))

    def test_r20_message_kind_maps_schema_enum(self):
        # ingest_message_keys.message_kind CHECK uses telegram, not raw_wmbus.
        self.assertEqual(_r20_message_kind("raw_wmbus"), "telegram")
        self.assertEqual(_r20_message_kind("decoded"), "decoded")
        self.assertIsNone(_r20_message_kind("not-a-kind"))
        self.assertIsNone(_r20_message_kind(None))

    def test_unmapped_kind_forces_invalid_only_when_o1_gate_open(self):
        # Mirrors evaluate_item: mapping invalid only if _allows_r20 is true.
        allows_esp = _allows_r20("esp_queue_v1", "k", "mqtt")
        allows_null = _allows_r20(None, "k", "mqtt")
        allows_unknown = _allows_r20("legacy_or_unknown", "k", "mqtt")
        self.assertTrue(allows_esp)
        self.assertFalse(allows_null)
        self.assertFalse(allows_unknown)

        unmapped = _r20_message_kind("not-a-kind")
        mapped = _r20_message_kind("raw_wmbus")
        self.assertIsNone(unmapped)
        self.assertEqual(mapped, "telegram")

        force_invalid_esp = allows_esp and unmapped is None
        force_invalid_null = allows_null and unmapped is None
        force_invalid_unknown = allows_unknown and unmapped is None
        self.assertTrue(force_invalid_esp)
        self.assertFalse(force_invalid_null)
        self.assertFalse(force_invalid_unknown)

        # Valid kind under NULL basis must not be forced invalid by mapping alone.
        force_invalid_null_mapped = allows_null and mapped is None
        self.assertFalse(force_invalid_null_mapped)

    def test_duplicate_msg_key_identities_are_namespace_sensitive(self):
        envelope = Envelope(
            ingest_source_id=1,
            transport="https",
            server_received_at=None,
            original=b"e",
            items=(
                _item(index=0, msg_key="same", msg_key_namespace="mqtt"),
                _item(index=1, msg_key="same", msg_key_namespace="mqtt"),
                _item(index=2, msg_key="same", msg_key_namespace="https"),
                _item(index=3, msg_key="other", msg_key_namespace="mqtt"),
            ),
        )
        duplicates = _duplicate_msg_key_identities(envelope)
        self.assertEqual(duplicates, frozenset({("mqtt", "same")}))

    def test_blank_msg_key_ignored_for_s3(self):
        envelope = Envelope(
            ingest_source_id=1,
            transport="https",
            server_received_at=None,
            original=b"e",
            items=(
                _item(index=0, msg_key="   ", msg_key_namespace="mqtt"),
                _item(index=1, msg_key="   ", msg_key_namespace="mqtt"),
                _item(index=2, msg_key=None, msg_key_namespace="mqtt"),
            ),
        )
        self.assertEqual(_duplicate_msg_key_identities(envelope), frozenset())

    def test_require_one_row_accepts_exactly_one(self):
        _require_one_row(_RowCount(1), "ok")

    def test_require_one_row_rejects_zero_and_many(self):
        with self.assertRaises(RuntimeError):
            _require_one_row(_RowCount(0), "zero")
        with self.assertRaises(RuntimeError):
            _require_one_row(_RowCount(2), "many")

    def test_require_agreeing_optional_rejects_filled_disagreement(self):
        with self.assertRaises(LookupError):
            _require_agreeing_optional("a", "b", "msg_key")
        with self.assertRaises(LookupError):
            _require_agreeing_optional("mqtt", "https", "msg_key_namespace")
        self.assertEqual(_require_agreeing_optional("a", "a", "msg_key"), "a")
        self.assertEqual(_require_agreeing_optional(None, "a", "msg_key"), "a")
        self.assertEqual(_require_agreeing_optional("a", None, "msg_key"), "a")
        self.assertIsNone(_require_agreeing_optional(None, None, "msg_key"))


if __name__ == "__main__":
    unittest.main()
