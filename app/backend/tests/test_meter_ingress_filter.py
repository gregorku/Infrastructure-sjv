"""Unit tests for strict SJV meter ingress filter (pre-ingest, no unknown rows)."""

import unittest

from pathlib import Path

from sjv_ingest.meter_ingress_filter import (
    FORBIDDEN_UNKNOWN_RADIO_TARGETS,
    AggregatedRejectStats,
    IngressDecision,
    IngressFailClosedError,
    InMemoryMeterRegistry,
    RejectedIngressItem,
    application_ack_for_ingress_rejects,
    classify_registered_meter,
    classify_wmbus_row,
    decide_before_ingest,
    extract_wmbus_id_from_frame,
    lookup_meter_for_ingress,
    merge_application_ack_with_ingress_rejects,
)


class MeterIngressFilterTests(unittest.TestCase):
    def setUp(self):
        self.reg = InMemoryMeterRegistry()
        self.stats = AggregatedRejectStats()

    def test_known_current_id_passes(self):
        self.reg.register("04806798", meter_id=1, status="active")
        self.reg.set_open_installation("04806798", True)
        v = decide_before_ingest(self.reg, "04806798", self.stats)
        self.assertTrue(v.allowed)
        self.assertEqual(v.decision, IngressDecision.ALLOW)
        self.assertEqual(v.meter_id, 1)
        self.assertEqual(self.stats.total_rejected, 0)

    def test_unknown_id_rejected_without_targets(self):
        v = decide_before_ingest(self.reg, "deadbeef", self.stats)
        self.assertFalse(v.allowed)
        self.assertEqual(v.decision, IngressDecision.REJECT_UNKNOWN)
        self.assertIsNone(v.meter_id)
        self.assertEqual(self.stats.unknown, 1)
        # Policy: no permanent per-identity tables for unknown radio
        for name in (
            "raw_telegrams",
            "meters",
            "meter_external_ids",
            "unknown_meter_sightings",
        ):
            self.assertIn(name, FORBIDDEN_UNKNOWN_RADIO_TARGETS)

    def test_historical_replaced_not_current(self):
        self.reg.register("11111111", meter_id=10, status="active")
        self.reg.set_open_installation("11111111", True)
        self.reg.replace(
            old_wmbus_id="11111111", new_wmbus_id="22222222", new_meter_id=11
        )
        # Old remains registered (history) but must not pass ingress
        old = decide_before_ingest(self.reg, "11111111", self.stats)
        self.assertEqual(old.decision, IngressDecision.REJECT_NOT_CURRENT)
        self.assertEqual(old.meter_id, 10)
        # New current passes
        new = decide_before_ingest(self.reg, "22222222", self.stats)
        self.assertTrue(new.allowed)
        self.assertEqual(new.meter_id, 11)
        self.assertEqual(self.stats.not_current, 1)
        self.assertEqual(self.stats.unknown, 0)

    def test_register_then_install_starts_acceptance(self):
        self.reg.register("33333333", meter_id=20, status="active")
        before = decide_before_ingest(self.reg, "33333333", self.stats)
        self.assertEqual(before.decision, IngressDecision.REJECT_NOT_CURRENT)
        self.reg.set_open_installation("33333333", True)
        after = decide_before_ingest(self.reg, "33333333", self.stats)
        self.assertTrue(after.allowed)

    def test_replacement_keeps_old_history_changes_allowlist(self):
        self.reg.register("aaaa0001", meter_id=1, status="active")
        self.reg.set_open_installation("aaaa0001", True)
        self.assertTrue(self.reg.lookup("aaaa0001").allowed)
        self.reg.replace(
            old_wmbus_id="aaaa0001", new_wmbus_id="bbbb0002", new_meter_id=2
        )
        # History: old meter still in registry
        self.assertIn("aaaa0001", self.reg.meters)
        self.assertEqual(self.reg.meters["aaaa0001"]["id"], 1)
        self.assertFalse(self.reg.meters["aaaa0001"]["open_install"])
        self.assertFalse(self.reg.lookup("aaaa0001").allowed)
        self.assertTrue(self.reg.lookup("bbbb0002").allowed)

    def test_retired_rejected(self):
        self.reg.register("cccccccc", meter_id=3, status="retired")
        self.reg.set_open_installation("cccccccc", True)
        v = decide_before_ingest(self.reg, "cccccccc", self.stats)
        self.assertEqual(v.decision, IngressDecision.REJECT_RETIRED)
        self.assertEqual(self.stats.retired, 1)

    def test_r7_paths_must_not_persist_unknown_identity(self):
        """No R7 sightings / receipts for unknown radio under strict policy."""
        forbidden = FORBIDDEN_UNKNOWN_RADIO_TARGETS
        self.assertIn("unknown_meter_sightings", forbidden)
        self.assertIn("ingest_receipts", forbidden)
        self.assertIn("ingest_payloads", forbidden)
        # Aggregated stats only — counters have no ID fields
        fields = set(AggregatedRejectStats.__dataclass_fields__)
        self.assertEqual(fields, {"unknown", "not_current", "retired"})

    def test_classify_wmbus_row_none(self):
        self.assertEqual(
            classify_wmbus_row(None).decision, IngressDecision.REJECT_UNKNOWN
        )

    def test_classify_sql_shaped_row(self):
        allow = classify_wmbus_row((5, "active", True))
        self.assertTrue(allow.allowed)
        hist = classify_wmbus_row((5, "active", False))
        self.assertEqual(hist.decision, IngressDecision.REJECT_NOT_CURRENT)

    def test_unknown_never_auto_creates_meter_identity(self):
        before = dict(self.reg.meters)
        decide_before_ingest(self.reg, "ffffffff", self.stats)
        self.assertEqual(self.reg.meters, before)

    def test_extract_wmbus_id_from_frame(self):
        # L C M M | ID bytes → hex id
        frame = bytes([0x2E, 0x44, 0x2D, 0x2C, 0x98, 0x67, 0x08, 0x04])
        self.assertEqual(extract_wmbus_id_from_frame(frame), "98670804")
        self.assertIsNone(extract_wmbus_id_from_frame(b"\x01\x02"))
        self.assertIsNone(extract_wmbus_id_from_frame(None))

    def test_no_sjv_ingest_writes_unknown_sightings(self):
        root = Path(__file__).resolve().parents[1] / "sjv_ingest"
        offenders = []
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "unknown_meter_sightings" in text and path.name != "meter_ingress_filter.py":
                offenders.append(path.name)
            if "INSERT INTO unknown_meter_sightings" in text.upper().replace(
                "\n", " "
            ):
                offenders.append(f"INSERT:{path.name}")
        self.assertEqual(
            offenders,
            [],
            f"R7 sightings must not be written from ingest code: {offenders}",
        )

    def test_fail_closed_on_db_error(self):
        class Boom:
            def execute(self, *args, **kwargs):
                raise RuntimeError("connection refused")

        with self.assertRaises(IngressFailClosedError):
            lookup_meter_for_ingress(Boom(), "04806798")

    def test_reject_ack_terminates_without_new_wire_status(self):
        rejected = (
            RejectedIngressItem(
                msg_key="9f3c51a07be2d410-17-1",
                decision=IngressDecision.REJECT_NOT_CURRENT,
            ),
        )
        ack = application_ack_for_ingress_rejects(rejected)
        self.assertEqual(ack.to_wire()["results"][0]["status"], "unknown_meter")
        merged = merge_application_ack_with_ingress_rejects(None, rejected)
        self.assertEqual(merged.results[0].msg_key, "9f3c51a07be2d410-17-1")


if __name__ == "__main__":
    unittest.main()
