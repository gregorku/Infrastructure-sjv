"""Unit checks for ESP telegrams wire parser. No database."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sjv_ingest.trusted_esp import TrustedEspAuth, TrustedEspAcceptInput, build_trusted_envelope
from sjv_ingest.wire_esp import (
    WireParseError,
    parse_esp_telegrams_payload,
    stored_telegrams_payload,
)

RECEIVED = datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc)
INSTANCE = "9f3c51a07be2d410"
FRAME_HEX = "2a442d2c"
FRAME_BYTES = bytes.fromhex(FRAME_HEX)


def _tx(**overrides):
    values = {
        "instance": INSTANCE,
        "boot": 17,
        "uptime_ms": 98402100,
        "at": "2026-11-09T13:10:02.100Z",
    }
    values.update(overrides)
    return values


def _item(**overrides):
    values = {
        "msg_key": f"{INSTANCE}-17-104233",
        "rx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 87000250,
            "unix_ms": 1762682400250,
        },
        "age_ms": 11401850,
        "rssi": -81,
        "fmt": "A",
        "crc": True,
        "frame": FRAME_HEX,
    }
    values.update(overrides)
    return values


def _payload(body: dict) -> bytes:
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def _valid_body(**overrides) -> dict:
    values = {"v": 1, "tx": _tx(), "items": [_item()]}
    values.update(overrides)
    return values


class WireEspParseTest(unittest.TestCase):
    def test_valid_envelope_mapping(self):
        raw = _payload(_valid_body())
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        self.assertEqual(parsed.envelope_source_time.tx_instance_id, INSTANCE)
        self.assertEqual(parsed.envelope_source_time.tx_boot, 17)
        self.assertEqual(parsed.envelope_source_time.tx_uptime_ms, 98402100)
        self.assertEqual(
            parsed.envelope_source_time.tx_at,
            datetime(2026, 11, 9, 13, 10, 2, 100000, tzinfo=timezone.utc),
        )
        self.assertEqual(len(parsed.items), 1)
        item = parsed.items[0]
        self.assertEqual(item.index, 0)
        self.assertEqual(item.msg_key, f"{INSTANCE}-17-104233")
        self.assertIsNone(item.msg_key_namespace)
        self.assertFalse(item.identifier_proven)
        self.assertIsNone(item.proof_basis)
        self.assertEqual(item.message_kind, "raw_wmbus")
        self.assertEqual(item.original, FRAME_BYTES)
        self.assertEqual(item.source_time.rx_instance_id, INSTANCE)
        self.assertEqual(item.source_time.rx_boot, 17)
        self.assertEqual(item.source_time.rx_uptime_ms, 87000250)
        self.assertEqual(item.source_time.device_rx_unix_ms, 1762682400250)
        self.assertEqual(item.source_time.age_ms, 11401850)
        self.assertEqual(item.source_time.tx_instance_id, INSTANCE)
        self.assertEqual(item.frame.original, FRAME_BYTES)
        self.assertEqual(item.frame.frame_format, "A")
        self.assertIs(item.frame.crc_included, True)
        self.assertEqual(item.frame.rssi, -81)

    def test_fmt_t1_is_preserved_on_the_wire_frame(self):
        raw = _payload(_valid_body(items=[_item(fmt="T1")]))
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        item = parsed.items[0]
        self.assertEqual(item.frame.frame_format, "T1")
        self.assertEqual(item.original, FRAME_BYTES)
        self.assertEqual(item.frame.original, FRAME_BYTES)

    def test_hex_to_bytes_preserves_payload_for_accept_input(self):
        raw = _payload(_valid_body())
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        auth = TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3)
        delivery = TrustedEspAcceptInput(
            auth=auth,
            server_received_at=parsed.received_at,
            original=raw,
            items=parsed.items,
        )
        self.assertIs(delivery.original, raw)
        self.assertEqual(delivery.server_received_at, RECEIVED)
        envelope = build_trusted_envelope(
            delivery.auth,
            delivery.server_received_at,
            delivery.original,
            delivery.items,
        )
        self.assertIs(envelope.original, raw)
        self.assertEqual(envelope.device_id, 1)
        self.assertEqual(envelope.items[0].msg_key_namespace, "mqtt")
        self.assertIsNone(envelope.items[0].proof_basis)

    def test_empty_items_allowed(self):
        parsed = parse_esp_telegrams_payload(
            _payload(_valid_body(items=[])),
            received_at=RECEIVED,
        )
        self.assertEqual(parsed.items, ())

    def test_invalid_version(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(v=2)),
                received_at=RECEIVED,
            )

    def test_bool_version_rejected(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(v=True)),
                received_at=RECEIVED,
            )

    def test_missing_tx(self):
        body = _valid_body()
        del body["tx"]
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(_payload(body), received_at=RECEIVED)

    def test_missing_tx_fields(self):
        for field in ("instance", "boot", "uptime_ms", "at"):
            tx = _tx()
            del tx[field]
            with self.assertRaises(WireParseError, msg=field):
                parse_esp_telegrams_payload(
                    _payload(_valid_body(tx=tx)),
                    received_at=RECEIVED,
                )

    def test_invalid_uint_ranges(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(boot=-1))),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(boot=0x100000000))),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(uptime_ms=-1))),
                received_at=RECEIVED,
            )

    def test_bool_as_integer_rejected(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(boot=True))),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(items=[_item(age_ms=False)])),
                received_at=RECEIVED,
            )

    def test_float_rejected(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(boot=17.0))),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(uptime_ms=1.5))),
                received_at=RECEIVED,
            )

    def test_decimal_rejected_by_uint_helper_path(self):
        # JSON cannot express Decimal; exercise the same typed guard used for wire ints.
        from sjv_ingest import wire_esp

        with self.assertRaises(WireParseError):
            wire_esp._require_uint64(Decimal("1.5"), "tx.uptime_ms")
        with self.assertRaises(WireParseError):
            wire_esp._require_uint32(Decimal("17.1"), "tx.boot")

    def test_invalid_timestamps(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(at="not-a-time"))),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(at="2026-11-09T13:10:02.100"))),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(
                    _valid_body(
                        tx=_tx(at="2026-11-09T14:10:02.100+01:00"),
                    )
                ),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body()),
                received_at=datetime(2026, 11, 9, 13, 10, 5),
            )

    def test_bad_hex_frame(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(items=[_item(frame="2a442")])),
                received_at=RECEIVED,
            )
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(items=[_item(frame="zz")])),
                received_at=RECEIVED,
            )

    def test_unknown_keys_ignored(self):
        body = _valid_body()
        body["extra_envelope"] = {"x": 1}
        body["device_id"] = 999
        body["proof_basis"] = "esp_queue_v1"
        body["ingest_source_id"] = 42
        body["msg_key_namespace"] = "https"
        body["items"][0]["proof_basis"] = "esp_queue_v1"
        body["items"][0]["device_id"] = 999
        body["items"][0]["msg_key_namespace"] = "https"
        body["items"][0]["unexpected"] = True
        parsed = parse_esp_telegrams_payload(_payload(body), received_at=RECEIVED)
        item = parsed.items[0]
        self.assertIsNone(item.proof_basis)
        self.assertIsNone(item.msg_key_namespace)
        self.assertFalse(item.identifier_proven)
        delivery = TrustedEspAcceptInput(
            auth=TrustedEspAuth(1, 2, 3),
            server_received_at=parsed.received_at,
            original=_payload(body),
            items=parsed.items,
        )
        envelope = build_trusted_envelope(
            delivery.auth,
            delivery.server_received_at,
            delivery.original,
            delivery.items,
        )
        self.assertEqual(envelope.device_id, 1)
        self.assertEqual(envelope.ingest_source_id, 2)
        self.assertEqual(envelope.endpoint_id, 3)
        self.assertEqual(envelope.items[0].msg_key_namespace, "mqtt")
        self.assertIsNone(envelope.items[0].proof_basis)

    def test_msg_key_not_normalized(self):
        weird = "9F3C51A07BE2D410-17-104233"
        parsed = parse_esp_telegrams_payload(
            _payload(_valid_body(items=[_item(msg_key=weird)])),
            received_at=RECEIVED,
        )
        self.assertEqual(parsed.items[0].msg_key, weird)

    def test_tx_at_plus_zero_accepted(self):
        parsed = parse_esp_telegrams_payload(
            _payload(_valid_body(tx=_tx(at="2026-11-09T13:10:02.100+00:00"))),
            received_at=RECEIVED,
        )
        self.assertEqual(
            parsed.envelope_source_time.tx_at,
            datetime(2026, 11, 9, 13, 10, 2, 100000, tzinfo=timezone.utc),
        )

    def test_missing_items_key(self):
        body = _valid_body()
        del body["items"]
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(_payload(body), received_at=RECEIVED)

    def test_uppercase_tx_instance_rejected(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body(tx=_tx(instance=INSTANCE.upper()))),
                received_at=RECEIVED,
            )

    def test_received_at_non_utc_offset_normalized(self):
        local = datetime(2026, 11, 9, 14, 10, 5, tzinfo=timezone(timedelta(hours=1)))
        parsed = parse_esp_telegrams_payload(_payload(_valid_body()), received_at=local)
        self.assertEqual(
            parsed.received_at,
            datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc),
        )
        self.assertEqual(parsed.received_at.utcoffset(), timedelta(0))

    def test_received_at_naive_rejected(self):
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(_valid_body()),
                received_at=datetime(2026, 11, 9, 13, 10, 5),
            )

    def test_noncanonical_rx_instance_does_not_reject_envelope(self):
        good = _item()
        bad_rx = _item()
        bad_rx["rx"] = {
            "instance": INSTANCE.upper(),
            "boot": 17,
            "uptime_ms": 87000250,
        }
        bad_rx["msg_key"] = f"{INSTANCE}-17-999"
        parsed = parse_esp_telegrams_payload(
            _payload(_valid_body(items=[good, bad_rx])),
            received_at=RECEIVED,
        )
        self.assertEqual(len(parsed.items), 2)
        self.assertEqual(parsed.items[0].source_time.rx_instance_id, INSTANCE)
        self.assertEqual(parsed.items[1].source_time.rx_instance_id, INSTANCE.upper())
        self.assertIsNone(parsed.items[0].proof_basis)
        self.assertIsNone(parsed.items[1].proof_basis)
        from sjv_ingest.trusted_esp import item_passes_p3_p6

        self.assertTrue(item_passes_p3_p6(parsed.items[0]))
        self.assertFalse(item_passes_p3_p6(parsed.items[1]))

    def test_item_uint_out_of_range_is_wire_error(self):
        # Matches T2 INVALID_TIME / PG rx_* CHECKs: reject before TX1.
        with self.assertRaises(WireParseError):
            parse_esp_telegrams_payload(
                _payload(
                    _valid_body(
                        items=[_item(rx={**_item()["rx"], "boot": 0x100000000})]
                    )
                ),
                received_at=RECEIVED,
            )


class StoredTelegramsPayloadTest(unittest.TestCase):
    def test_all_kept_returns_original_bytes(self):
        raw = _payload(_valid_body())
        stored = stored_telegrams_payload(raw, (0,), parsed_item_count=1)
        self.assertIs(stored, raw)

    def test_mixed_keeps_allowed_frame_hex_including_crc(self):
        allowed_hex = "2A442D2CFFEE"
        rejected_hex = "00c0ffeeaa"
        raw = _payload(
            _valid_body(
                items=[
                    _item(frame=allowed_hex, msg_key=f"{INSTANCE}-17-1"),
                    _item(frame=rejected_hex, msg_key=f"{INSTANCE}-17-2"),
                ]
            )
        )
        stored = stored_telegrams_payload(raw, (0,), parsed_item_count=2)
        self.assertIsNot(stored, raw)
        body = json.loads(stored.decode("utf-8"))
        self.assertEqual(body["v"], 1)
        self.assertEqual(body["tx"], _tx())
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["frame"], allowed_hex)
        self.assertNotIn(rejected_hex, stored.decode("utf-8"))
        parsed = parse_esp_telegrams_payload(stored, received_at=RECEIVED)
        self.assertEqual(parsed.items[0].frame.original, bytes.fromhex(allowed_hex))


if __name__ == "__main__":
    unittest.main()
