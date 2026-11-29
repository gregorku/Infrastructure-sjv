"""Unit checks for esp_queue_immutable_v1. No database."""

from __future__ import annotations

import hashlib
import struct
import unittest

from sjv_ingest.contract import Frame, Item, SourceTime
from sjv_ingest.esp_queue_immutable import esp_queue_immutable_v1


def _chunk(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _reference_digest(
    *,
    msg_key: str,
    original: bytes,
    frame_original: bytes | None,
    frame_format: str | None,
    crc_included: bool | None,
    rssi: int | None,
    rx_instance_id: str,
    rx_boot: int,
    rx_uptime_ms: int,
    device_rx_unix_ms: int | None,
) -> bytes:
    if crc_included is None:
        crc_bytes = b""
    elif crc_included is True:
        crc_bytes = b"\x01"
    elif crc_included is False:
        crc_bytes = b"\x00"
    else:
        raise AssertionError("bad crc fixture")
    if rssi is None:
        rssi_bytes = b""
    else:
        rssi_bytes = struct.pack(">i", rssi)
    if device_rx_unix_ms is None:
        device_bytes = b""
    else:
        device_bytes = struct.pack(">Q", device_rx_unix_ms)
    payload = b"".join(
        (
            _chunk(b"esp_queue_immutable_v1"),
            _chunk(msg_key.encode("utf-8")),
            _chunk(b"mqtt"),
            _chunk(original),
            _chunk(b"" if frame_original is None else frame_original),
            _chunk(b"" if frame_format is None else frame_format.encode("utf-8")),
            _chunk(crc_bytes),
            _chunk(rssi_bytes),
            _chunk(rx_instance_id.encode("utf-8")),
            _chunk(struct.pack(">I", rx_boot)),
            _chunk(struct.pack(">Q", rx_uptime_ms)),
            _chunk(device_bytes),
        )
    )
    return hashlib.sha256(payload).digest()


def _base_item(**overrides) -> Item:
    values = {
        "index": 0,
        "original": b"\x01body",
        "message_kind": "raw_wmbus",
        "msg_key": "9f3c51a07be2d410-17-1",
        "msg_key_namespace": "mqtt",
        "source_time": SourceTime(
            rx_instance_id="9f3c51a07be2d410",
            rx_boot=17,
            rx_uptime_ms=104233,
            device_rx_unix_ms=1_700_000_000_000,
        ),
        "frame": Frame(
            original=b"\x2a\x44",
            frame_format="A",
            crc_included=True,
            rssi=-72,
        ),
    }
    values.update(overrides)
    return Item(**values)


class EspQueueImmutableTest(unittest.TestCase):
    def test_deterministic_digest_matches_independent_chunks(self):
        item = _base_item()
        expected = _reference_digest(
            msg_key=item.msg_key,
            original=item.original,
            frame_original=item.frame.original,
            frame_format=item.frame.frame_format,
            crc_included=item.frame.crc_included,
            rssi=item.frame.rssi,
            rx_instance_id=item.source_time.rx_instance_id,
            rx_boot=item.source_time.rx_boot,
            rx_uptime_ms=item.source_time.rx_uptime_ms,
            device_rx_unix_ms=item.source_time.device_rx_unix_ms,
        )
        digest = esp_queue_immutable_v1(item)
        self.assertEqual(len(digest), 32)
        self.assertEqual(digest, expected)

    def test_each_included_field_changes_digest(self):
        base = esp_queue_immutable_v1(_base_item())
        variants = (
            _base_item(msg_key="9f3c51a07be2d410-17-2"),
            _base_item(original=b"\x01body-other"),
            _base_item(frame=Frame(original=b"\xff", frame_format="A", crc_included=True, rssi=-72)),
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="B", crc_included=True, rssi=-72)),
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="A", crc_included=False, rssi=-72)),
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="A", crc_included=True, rssi=-71)),
            _base_item(
                source_time=SourceTime(
                    rx_instance_id="aaaaaaaaaaaaaaaa",
                    rx_boot=17,
                    rx_uptime_ms=104233,
                    device_rx_unix_ms=1_700_000_000_000,
                )
            ),
            _base_item(
                source_time=SourceTime(
                    rx_instance_id="9f3c51a07be2d410",
                    rx_boot=18,
                    rx_uptime_ms=104233,
                    device_rx_unix_ms=1_700_000_000_000,
                )
            ),
            _base_item(
                source_time=SourceTime(
                    rx_instance_id="9f3c51a07be2d410",
                    rx_boot=17,
                    rx_uptime_ms=104234,
                    device_rx_unix_ms=1_700_000_000_000,
                )
            ),
            _base_item(
                source_time=SourceTime(
                    rx_instance_id="9f3c51a07be2d410",
                    rx_boot=17,
                    rx_uptime_ms=104233,
                    device_rx_unix_ms=1_700_000_000_001,
                )
            ),
            _base_item(
                source_time=SourceTime(
                    rx_instance_id="9f3c51a07be2d410",
                    rx_boot=17,
                    rx_uptime_ms=104233,
                    device_rx_unix_ms=None,
                )
            ),
            _base_item(frame=Frame(original=None, frame_format="A", crc_included=True, rssi=-72)),
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format=None, crc_included=True, rssi=-72)),
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="A", crc_included=None, rssi=-72)),
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="A", crc_included=True, rssi=None)),
        )
        for variant in variants:
            with self.subTest(variant=variant):
                self.assertNotEqual(esp_queue_immutable_v1(variant), base)

    def test_excluded_fields_do_not_change_digest(self):
        base = esp_queue_immutable_v1(_base_item())
        same = (
            _base_item(index=7),
            _base_item(identifier_proven=True),
            _base_item(proof_basis="esp_queue_v1"),
            _base_item(message_kind="event"),
            _base_item(
                source_time=SourceTime(
                    rx_instance_id="9f3c51a07be2d410",
                    rx_boot=17,
                    rx_uptime_ms=104233,
                    device_rx_unix_ms=1_700_000_000_000,
                    age_ms=999,
                    tx_instance_id="deadbeefdeadbeef",
                    tx_boot=99,
                    tx_uptime_ms=1,
                )
            ),
        )
        for variant in same:
            with self.subTest(variant=variant):
                self.assertEqual(esp_queue_immutable_v1(variant), base)

    def test_device_rx_unix_ms_null_vs_zero(self):
        null_item = _base_item(
            source_time=SourceTime(
                rx_instance_id="9f3c51a07be2d410",
                rx_boot=17,
                rx_uptime_ms=104233,
                device_rx_unix_ms=None,
            )
        )
        zero_item = _base_item(
            source_time=SourceTime(
                rx_instance_id="9f3c51a07be2d410",
                rx_boot=17,
                rx_uptime_ms=104233,
                device_rx_unix_ms=0,
            )
        )
        null_digest = esp_queue_immutable_v1(null_item)
        zero_digest = esp_queue_immutable_v1(zero_item)
        self.assertNotEqual(null_digest, zero_digest)
        self.assertEqual(
            null_digest,
            _reference_digest(
                msg_key=null_item.msg_key,
                original=null_item.original,
                frame_original=null_item.frame.original,
                frame_format=null_item.frame.frame_format,
                crc_included=null_item.frame.crc_included,
                rssi=null_item.frame.rssi,
                rx_instance_id="9f3c51a07be2d410",
                rx_boot=17,
                rx_uptime_ms=104233,
                device_rx_unix_ms=None,
            ),
        )
        self.assertEqual(
            zero_digest,
            _reference_digest(
                msg_key=zero_item.msg_key,
                original=zero_item.original,
                frame_original=zero_item.frame.original,
                frame_format=zero_item.frame.frame_format,
                crc_included=zero_item.frame.crc_included,
                rssi=zero_item.frame.rssi,
                rx_instance_id="9f3c51a07be2d410",
                rx_boot=17,
                rx_uptime_ms=104233,
                device_rx_unix_ms=0,
            ),
        )

    def test_crc_included_null_false_true(self):
        digests = {
            label: esp_queue_immutable_v1(
                _base_item(
                    frame=Frame(
                        original=b"\x2a\x44",
                        frame_format="A",
                        crc_included=value,
                        rssi=-72,
                    )
                )
            )
            for label, value in (("null", None), ("false", False), ("true", True))
        }
        self.assertEqual(len(set(digests.values())), 3)

    def test_rssi_null_vs_zero(self):
        null_rssi = esp_queue_immutable_v1(
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="A", crc_included=True, rssi=None))
        )
        zero_rssi = esp_queue_immutable_v1(
            _base_item(frame=Frame(original=b"\x2a\x44", frame_format="A", crc_included=True, rssi=0))
        )
        self.assertNotEqual(null_rssi, zero_rssi)

    def test_missing_source_time_raises(self):
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(source_time=None))

    def test_required_rx_null_raises(self):
        cases = (
            SourceTime(rx_instance_id=None, rx_boot=17, rx_uptime_ms=1),
            SourceTime(rx_instance_id="9f3c51a07be2d410", rx_boot=None, rx_uptime_ms=1),
            SourceTime(rx_instance_id="9f3c51a07be2d410", rx_boot=17, rx_uptime_ms=None),
        )
        for source_time in cases:
            with self.subTest(source_time=source_time):
                with self.assertRaises(ValueError):
                    esp_queue_immutable_v1(_base_item(source_time=source_time))

    def test_rx_instance_id_invalid_shapes_raise(self):
        invalid = (
            "9f3c51a07be2d41",  # short
            "9f3c51a07be2d4100",  # long
            "9F3C51A07BE2D410",  # uppercase
            "9f3c51a07be2d41g",  # non-hex
            "9f3c51a07be2d41G",
            "",
            123,
        )
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    esp_queue_immutable_v1(
                        _base_item(
                            source_time=SourceTime(
                                rx_instance_id=value,
                                rx_boot=17,
                                rx_uptime_ms=1,
                            )
                        )
                    )

    def test_rx_boot_out_of_range_and_bool_raise(self):
        for value in (-1, 2**32, True, False, 1.5, "1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    esp_queue_immutable_v1(
                        _base_item(
                            source_time=SourceTime(
                                rx_instance_id="9f3c51a07be2d410",
                                rx_boot=value,
                                rx_uptime_ms=1,
                            )
                        )
                    )

    def test_rx_uptime_ms_out_of_range_and_bool_raise(self):
        for value in (-1, 2**64, True, False, 1.0, "1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    esp_queue_immutable_v1(
                        _base_item(
                            source_time=SourceTime(
                                rx_instance_id="9f3c51a07be2d410",
                                rx_boot=17,
                                rx_uptime_ms=value,
                            )
                        )
                    )

    def test_device_rx_unix_ms_invalid_raise(self):
        for value in (-1, 2**64, True, False, 1.0, "0"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    esp_queue_immutable_v1(
                        _base_item(
                            source_time=SourceTime(
                                rx_instance_id="9f3c51a07be2d410",
                                rx_boot=17,
                                rx_uptime_ms=1,
                                device_rx_unix_ms=value,
                            )
                        )
                    )

    def test_rssi_out_of_range_and_bool_raise(self):
        for value in (-(2**31) - 1, 2**31, True, False, 1.5, "1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    esp_queue_immutable_v1(
                        _base_item(
                            frame=Frame(
                                original=b"\x2a\x44",
                                frame_format="A",
                                crc_included=True,
                                rssi=value,
                            )
                        )
                    )

    def test_crc_included_invalid_type_raises(self):
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(
                _base_item(
                    frame=Frame(
                        original=b"\x2a\x44",
                        frame_format="A",
                        crc_included=1,
                        rssi=-72,
                    )
                )
            )

    def test_invalid_original_and_msg_key_and_frame_original(self):
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(original=None))
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(original=bytearray(b"x")))
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(msg_key=None))
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(msg_key=""))
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(msg_key="   \t\n"))
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(_base_item(msg_key_namespace="https"))
        with self.assertRaises(ValueError):
            esp_queue_immutable_v1(
                _base_item(
                    frame=Frame(
                        original=bytearray(b"\x2a"),
                        frame_format="A",
                        crc_included=True,
                        rssi=-72,
                    )
                )
            )

    def test_missing_frame_is_empty_optional_chunks(self):
        item = _base_item(frame=None)
        expected = _reference_digest(
            msg_key=item.msg_key,
            original=item.original,
            frame_original=None,
            frame_format=None,
            crc_included=None,
            rssi=None,
            rx_instance_id=item.source_time.rx_instance_id,
            rx_boot=item.source_time.rx_boot,
            rx_uptime_ms=item.source_time.rx_uptime_ms,
            device_rx_unix_ms=item.source_time.device_rx_unix_ms,
        )
        self.assertEqual(esp_queue_immutable_v1(item), expected)


if __name__ == "__main__":
    unittest.main()
