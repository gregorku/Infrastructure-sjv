"""Unit tests for strict SJV meter ingress filter (pre-ingest, no unknown rows)."""

import unittest
from datetime import datetime, timezone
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
    gate_frame_before_ingest,
    lookup_meter_for_ingress,
    merge_application_ack_with_ingress_rejects,
)
from sjv_ingest.contract import Envelope, Frame, Item
from sjv_ingest.telegram_persist import persist_evaluated_telegram
from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code, extract_wmbus_dll_identity


def _wire_id(canonical_hex8: str) -> bytes:
    return bytes.fromhex(canonical_hex8)[::-1]


def _dll_header(manufacturer_code: str, canonical_hex8: str, *, soft: bool = False) -> bytes:
    manufacturer = encode_manufacturer_code(manufacturer_code)
    if soft:
        man_id = manufacturer[0] | (manufacturer[1] << 8) | 0x8000
        manufacturer = bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))
    return bytes([0x2E, 0x44]) + manufacturer + _wire_id(canonical_hex8)


def _format_b_frame(manufacturer_code: str, canonical_hex8: str) -> bytes:
    manufacturer = encode_manufacturer_code(manufacturer_code)
    after_l = (
        bytes([0x44])
        + manufacturer
        + _wire_id(canonical_hex8)
        + bytes([0x01, 0x07, 0x78, 0x11, 0x10, 0x20])
    )
    data = bytes([len(after_l) + 2]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


class MeterIngressFilterTests(unittest.TestCase):
    def setUp(self):
        self.reg = InMemoryMeterRegistry()
        self.stats = AggregatedRejectStats()
        self.code = "TST"

    def test_known_current_id_passes(self):
        self.reg.register(
            "04806798", meter_id=1, status="active", manufacturer_code=self.code
        )
        self.reg.set_open_installation(
            "04806798", True, manufacturer_code=self.code
        )
        v = decide_before_ingest(self.reg, self.code, "04806798", self.stats)
        self.assertTrue(v.allowed)
        self.assertEqual(v.decision, IngressDecision.ALLOW)
        self.assertEqual(v.meter_id, 1)
        self.assertEqual(self.stats.total_rejected, 0)

    def test_unknown_id_rejected_without_targets(self):
        v = decide_before_ingest(self.reg, self.code, "deadbeef", self.stats)
        self.assertFalse(v.allowed)
        self.assertEqual(v.decision, IngressDecision.REJECT_UNKNOWN)
        self.assertIsNone(v.meter_id)
        self.assertEqual(self.stats.unknown, 1)
        for name in (
            "raw_telegrams",
            "meters",
            "meter_external_ids",
            "unknown_meter_sightings",
        ):
            self.assertIn(name, FORBIDDEN_UNKNOWN_RADIO_TARGETS)

    def test_wrong_manufacturer_same_id_rejected(self):
        self.reg.register(
            "04806798", meter_id=1, status="active", manufacturer_code="APA"
        )
        self.reg.set_open_installation(
            "04806798", True, manufacturer_code="APA"
        )
        v = decide_before_ingest(self.reg, "SON", "04806798", self.stats)
        self.assertEqual(v.decision, IngressDecision.REJECT_UNKNOWN)
        self.assertEqual(self.stats.unknown, 1)

    def test_historical_replaced_not_current(self):
        self.reg.register(
            "11111111", meter_id=10, status="active", manufacturer_code=self.code
        )
        self.reg.set_open_installation(
            "11111111", True, manufacturer_code=self.code
        )
        self.reg.replace(
            old_wmbus_id="11111111",
            new_wmbus_id="22222222",
            new_meter_id=11,
            manufacturer_code=self.code,
        )
        old = decide_before_ingest(self.reg, self.code, "11111111", self.stats)
        self.assertEqual(old.decision, IngressDecision.REJECT_NOT_CURRENT)
        self.assertEqual(old.meter_id, 10)
        new = decide_before_ingest(self.reg, self.code, "22222222", self.stats)
        self.assertTrue(new.allowed)
        self.assertEqual(new.meter_id, 11)
        self.assertEqual(self.stats.not_current, 1)
        self.assertEqual(self.stats.unknown, 0)

    def test_register_then_install_starts_acceptance(self):
        self.reg.register(
            "33333333", meter_id=20, status="active", manufacturer_code=self.code
        )
        before = decide_before_ingest(self.reg, self.code, "33333333", self.stats)
        self.assertEqual(before.decision, IngressDecision.REJECT_NOT_CURRENT)
        self.reg.set_open_installation(
            "33333333", True, manufacturer_code=self.code
        )
        after = decide_before_ingest(self.reg, self.code, "33333333", self.stats)
        self.assertTrue(after.allowed)

    def test_replacement_keeps_old_history_changes_allowlist(self):
        self.reg.register(
            "aaaa0001", meter_id=1, status="active", manufacturer_code=self.code
        )
        self.reg.set_open_installation(
            "aaaa0001", True, manufacturer_code=self.code
        )
        self.assertTrue(self.reg.lookup(self.code, "aaaa0001").allowed)
        self.reg.replace(
            old_wmbus_id="aaaa0001",
            new_wmbus_id="bbbb0002",
            new_meter_id=2,
            manufacturer_code=self.code,
        )
        old_key = f"{self.code}:aaaa0001"
        self.assertIn(old_key, self.reg.meters)
        self.assertEqual(self.reg.meters[old_key]["id"], 1)
        self.assertFalse(self.reg.meters[old_key]["open_install"])
        self.assertFalse(self.reg.lookup(self.code, "aaaa0001").allowed)
        self.assertTrue(self.reg.lookup(self.code, "bbbb0002").allowed)

    def test_retired_rejected(self):
        self.reg.register(
            "cccccccc", meter_id=3, status="retired", manufacturer_code=self.code
        )
        self.reg.set_open_installation(
            "cccccccc", True, manufacturer_code=self.code
        )
        v = decide_before_ingest(self.reg, self.code, "cccccccc", self.stats)
        self.assertEqual(v.decision, IngressDecision.REJECT_RETIRED)
        self.assertEqual(self.stats.retired, 1)

    def test_r7_paths_must_not_persist_unknown_identity(self):
        """No R7 sightings / receipts for unknown radio under strict policy."""
        forbidden = FORBIDDEN_UNKNOWN_RADIO_TARGETS
        self.assertIn("unknown_meter_sightings", forbidden)
        self.assertIn("ingest_receipts", forbidden)
        self.assertIn("ingest_payloads", forbidden)
        fields = set(AggregatedRejectStats.__dataclass_fields__)
        self.assertEqual(fields, {"unknown", "not_current", "retired", "isolated"})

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
        decide_before_ingest(self.reg, self.code, "ffffffff", self.stats)
        self.assertEqual(self.reg.meters, before)

    def test_extract_wmbus_id_from_frame(self):
        frame = bytes([0x2E, 0x44, 0x2D, 0x2C, 0x98, 0x67, 0x08, 0x04])
        self.assertEqual(extract_wmbus_id_from_frame(frame), "04086798")
        self.assertIsNone(extract_wmbus_id_from_frame(b"\x01\x02"))
        self.assertIsNone(extract_wmbus_id_from_frame(None))
        self.assertIsNone(extract_wmbus_id_from_frame(bytes([0x2E, 0x44, 0x01, 0x06, 0x70])))

    def test_gate_uses_manufacturer_and_id(self):
        class FakeConn:
            def __init__(self):
                self.params = None

            def execute(self, sql, params=None):
                self.params = params

                class Result:
                    def fetchone(self_inner):
                        if params == ("TST", "a1b2c3d4"):
                            return (9, "active", True)
                        return None

                return Result()

        frame = _dll_header("TST", "a1b2c3d4")
        conn = FakeConn()
        verdict = gate_frame_before_ingest(conn, frame)
        self.assertTrue(verdict.allowed)
        self.assertEqual(conn.params, ("TST", "a1b2c3d4"))
        self.assertEqual(frame[4:8], _wire_id("a1b2c3d4"))

        wrong = _dll_header("APA", "a1b2c3d4")
        self.assertFalse(gate_frame_before_ingest(conn, wrong).allowed)

    def test_apator_registered_meter_matches_after_canonicalization(self):
        class FakeConn:
            def __init__(self):
                self.params = None

            def execute(self, sql, params=None):
                self.params = params

                class Result:
                    def fetchone(self_inner):
                        if params == ("APA", "04786870"):
                            return (27, "active", True)
                        return None

                return Result()

        frame = bytes.fromhex("6E44010670687804")
        identity = extract_wmbus_dll_identity(frame)
        self.assertIsNotNone(identity)
        assert identity is not None
        self.assertEqual(identity.manufacturer_code, "APA")
        self.assertEqual(identity.wmbus_id, "04786870")

        conn = FakeConn()
        verdict = gate_frame_before_ingest(conn, frame)
        self.assertTrue(verdict.allowed)
        self.assertEqual(verdict.meter_id, 27)
        self.assertEqual(conn.params, ("APA", "04786870"))

        unknown = bytes.fromhex("6E44010670687805")
        self.assertEqual(
            gate_frame_before_ingest(FakeConn(), unknown).decision,
            IngressDecision.REJECT_UNKNOWN,
        )

    def test_sontex_registered_meter_matches_after_canonicalization(self):
        class FakeConn:
            def __init__(self):
                self.params = None

            def execute(self, sql, params=None):
                self.params = params

                class Result:
                    def fetchone(self_inner):
                        if params == ("SON", "21771940"):
                            return (40, "active", True)
                        return None

                return Result()

        frame = _dll_header("SON", "21771940")
        conn = FakeConn()
        verdict = gate_frame_before_ingest(conn, frame)
        self.assertTrue(verdict.allowed)
        self.assertEqual(conn.params, ("SON", "21771940"))
        self.assertEqual(
            gate_frame_before_ingest(FakeConn(), _dll_header("SON", "21771941")).decision,
            IngressDecision.REJECT_UNKNOWN,
        )

    def test_short_dll_header_is_rejected_unknown(self):
        class Boom:
            def execute(self, *args, **kwargs):
                raise RuntimeError("short header must not query the allowlist")

        self.assertIsNone(extract_wmbus_dll_identity(None))
        self.assertIsNone(extract_wmbus_dll_identity(b"\x6e\x44\x01\x06"))
        self.assertEqual(
            gate_frame_before_ingest(Boom(), bytes.fromhex("6E44010670")).decision,
            IngressDecision.REJECT_UNKNOWN,
        )

    def test_ingress_and_tx2_use_the_same_canonical_identity(self):
        frame = _format_b_frame("APA", "04786870")
        self.assertEqual(frame[2:4], bytes.fromhex("0106"))
        self.assertEqual(frame[4:8], bytes.fromhex("70687804"))

        class RecordingConn:
            def __init__(self):
                self.lookups = []

            def execute(self, sql, params=None):
                self.lookups.append((sql, params))

                class Result:
                    def fetchone(self_inner):
                        if params == ("APA", "04786870"):
                            return (27, "active", True)
                        if params == (27,):
                            return (27, b"\x01\x06" + bytes.fromhex("04786870"), None)
                        return None

                return Result()

        ingress_conn = RecordingConn()
        ingress = gate_frame_before_ingest(ingress_conn, frame)
        self.assertTrue(ingress.allowed)
        self.assertEqual(ingress_conn.lookups[0][1], ("APA", "04786870"))

        tx2_conn = RecordingConn()
        item = Item(
            index=0,
            original=frame,
            message_kind="raw_wmbus",
            frame=Frame(original=frame, frame_format="B", crc_included=True),
        )
        envelope = Envelope(
            ingest_source_id=1,
            transport="mqtt",
            server_received_at=datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc),
            original=b"{}",
            items=(item,),
        )
        result = persist_evaluated_telegram(tx2_conn, envelope, item, persist=False)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.receipt_status, "accepted")
        lock_params = [
            params
            for sql, params in tx2_conn.lookups
            if params == ("APA", "04786870")
        ]
        self.assertTrue(lock_params)
        self.assertEqual(
            extract_wmbus_dll_identity(frame).wmbus_id,
            ingress_conn.lookups[0][1][1],
        )
        self.assertEqual(lock_params[0][1], ingress_conn.lookups[0][1][1])

    def test_gate_allows_soft_address_known_meter(self):
        """Soft M-field MSB must not change manufacturer_code lookup key."""

        class FakeConn:
            def __init__(self):
                self.params = None

            def execute(self, sql, params=None):
                self.params = params

                class Result:
                    def fetchone(self_inner):
                        if params == ("TST", "a1b2c3d4"):
                            return (9, "active", True)
                        return None

                return Result()

        frame = _dll_header("TST", "a1b2c3d4", soft=True)
        conn = FakeConn()
        verdict = gate_frame_before_ingest(conn, frame)
        self.assertTrue(verdict.allowed)
        self.assertEqual(verdict.decision, IngressDecision.ALLOW)
        self.assertEqual(conn.params, ("TST", "a1b2c3d4"))
        self.assertEqual(frame[4:8], _wire_id("a1b2c3d4"))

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
            lookup_meter_for_ingress(Boom(), "TST", "04806798")

    def test_invalid_msg_key_is_isolated_without_aborting_batch(self):
        from sjv_ingest.contract import Item
        from sjv_ingest.meter_ingress_filter import partition_items_for_ingress

        class AllowOrUnknownConn:
            def execute(self, sql, params=None):
                class Result:
                    def fetchone(self_inner):
                        if params == ("TST", "04806798"):
                            return (1, "active", True)
                        return None

                return Result()

        allow_frame = _dll_header("TST", "04806798")
        unknown_frame = _dll_header("TST", "deadbeef")
        items = (
            Item(index=0, original=allow_frame, message_kind="raw_wmbus", msg_key=None),
            Item(
                index=1,
                original=allow_frame,
                message_kind="raw_wmbus",
                msg_key="9f3c51a07be2d410-17-2",
            ),
            Item(index=2, original=unknown_frame, message_kind="raw_wmbus", msg_key=""),
            Item(
                index=3,
                original=unknown_frame,
                message_kind="raw_wmbus",
                msg_key="   ",
            ),
            Item(
                index=4,
                original=unknown_frame,
                message_kind="raw_wmbus",
                msg_key="not-canonical",
            ),
            Item(
                index=5,
                original=unknown_frame,
                message_kind="raw_wmbus",
                msg_key="9f3c51a07be2d410-17-5",
            ),
        )
        stats = AggregatedRejectStats()
        allowed, rejected = partition_items_for_ingress(
            AllowOrUnknownConn(), items, stats
        )
        self.assertEqual(len(allowed), 1)
        self.assertEqual(allowed[0].msg_key, "9f3c51a07be2d410-17-2")
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0].msg_key, "9f3c51a07be2d410-17-5")
        self.assertEqual(stats.isolated, 4)
        ack = application_ack_for_ingress_rejects(rejected)
        self.assertEqual(
            [row.msg_key for row in ack.results],
            ["9f3c51a07be2d410-17-5"],
        )

    def test_missing_msg_key_isolates_without_database_lookup(self):
        from sjv_ingest.contract import Item
        from sjv_ingest.meter_ingress_filter import partition_items_for_ingress

        class BoomConn:
            def execute(self, *args, **kwargs):
                raise RuntimeError("database must not be queried for isolation")

        class AllowConn:
            def execute(self, sql, params=None):
                class Result:
                    def fetchone(self_inner):
                        if params == ("TST", "04806798"):
                            return (1, "active", True)
                        return None

                return Result()

        allow_frame = _dll_header("TST", "04806798")
        isolated = Item(
            index=0,
            original=allow_frame,
            message_kind="raw_wmbus",
            msg_key=None,
        )
        stats = AggregatedRejectStats()
        allowed, rejected = partition_items_for_ingress(BoomConn(), (isolated,), stats)
        self.assertEqual(allowed, ())
        self.assertEqual(rejected, ())
        self.assertEqual(stats.isolated, 1)
        self.assertEqual(stats.total_rejected, 0)

        mixed = (
            isolated,
            Item(
                index=1,
                original=allow_frame,
                message_kind="raw_wmbus",
                msg_key="9f3c51a07be2d410-17-2",
            ),
        )
        mixed_stats = AggregatedRejectStats()
        mixed_allowed, mixed_rejected = partition_items_for_ingress(
            AllowConn(), mixed, mixed_stats
        )
        self.assertEqual(len(mixed_allowed), 1)
        self.assertEqual(mixed_allowed[0].msg_key, "9f3c51a07be2d410-17-2")
        self.assertEqual(mixed_rejected, ())
        self.assertEqual(mixed_stats.isolated, 1)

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
