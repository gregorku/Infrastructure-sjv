"""Unit tests for CRC-preserving canonical wM-Bus frames."""

import hashlib
import unittest
from pathlib import Path

from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code, meter_key_from_manufacturer
from sjv_ingest.wmbus_frame import (
    NORMALIZER_VERSION,
    access_number_from_canonical_frame,
    canonicalize_crc_valid_frame,
)
from wmbus_crc_ref import format_a_frame_with_crc, format_b_frame_with_crc

_LILYGO_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "lilygo-t1-format-a-127.hex"
)


def _lilygo_frame() -> bytes:
    return bytes.fromhex(_LILYGO_FIXTURE.read_text(encoding="ascii").strip())


def format_b_frame(
    *,
    acc=0x11,
    payload=b"\x00\x00",
    wmbus_id=b"\xa1\xb2\xc3\xd4",
    manufacturer_code="TST",
    soft=False,
):
    """``wmbus_id`` is the canonical 4-byte ID; the frame stores it reversed."""

    manufacturer = encode_manufacturer_code(manufacturer_code)
    if soft:
        man_id = manufacturer[0] | (manufacturer[1] << 8) | 0x8000
        manufacturer = bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))
    wire_id = bytes(wmbus_id)[::-1]
    after_l = bytes([0x44]) + manufacturer + wire_id + bytes([0x01, 0x07, 0x78, acc]) + payload
    length = len(after_l)
    data = bytes([length]) + after_l
    return format_b_frame_with_crc(data)


def format_a_frame():
    raw = format_b_frame()
    canonical = raw[:-2]
    return format_a_frame_with_crc(canonical)


class WmbusFrameTests(unittest.TestCase):
    def test_en_format_b_keeps_original_and_strips_published_crc(self):
        original = bytes.fromhex("1444AE0C7856341201078C2027780B134365877AC5")
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="B", crc_included=True
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.original_frame, original)
        self.assertEqual(parsed.canonical_frame, bytes.fromhex("1244AE0C7856341201078C2027780B13436587"))
        self.assertEqual(parsed.canonical_frame[0], len(parsed.canonical_frame) - 1)
        self.assertEqual(parsed.manufacturer_code, "CEN")
        self.assertEqual(parsed.wmbus_id, "12345678")

    def test_format_b_keeps_original_and_strips_crc(self):
        original = format_b_frame()
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="B", crc_included=True
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.original_frame, original)
        self.assertEqual(parsed.canonical_frame, bytes([len(original) - 3]) + original[1:-2])
        self.assertEqual(parsed.canonical_frame[0], len(parsed.canonical_frame) - 1)
        self.assertEqual(parsed.frame_hash, hashlib.sha256(parsed.canonical_frame).digest())
        self.assertEqual(parsed.access_number, 0x11)
        self.assertEqual(
            access_number_from_canonical_frame(parsed.canonical_frame),
            0x11,
        )
        self.assertEqual(parsed.manufacturer_code, "TST")
        self.assertEqual(parsed.wmbus_id, "a1b2c3d4")
        self.assertEqual(parsed.meter_key, encode_manufacturer_code("TST") + b"\xa1\xb2\xc3\xd4")
        self.assertEqual(len(parsed.meter_key), 6)
        self.assertEqual(original[4:8], b"\xd4\xc3\xb2\xa1")

    def test_format_a_strips_block_crc_and_rewrites_l_field(self):
        original = format_a_frame()
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="A", crc_included=True
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.original_frame, original)
        self.assertNotEqual(parsed.canonical_frame, original)
        self.assertEqual(parsed.access_number, 0x11)
        self.assertEqual(parsed.canonical_frame[0], len(parsed.canonical_frame) - 1)
        self.assertEqual(parsed.canonical_frame, format_b_frame()[:-2])

    def test_t1_canonicalizes_as_format_a_and_keeps_original_bytes(self):
        original = _lilygo_frame()
        snapshot = bytes(original)
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="T1", crc_included=True
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertTrue(original == snapshot)
        self.assertTrue(parsed.original_frame == snapshot)
        self.assertEqual(parsed.frame_format, "A")
        self.assertEqual(len(parsed.original_frame), 127)
        self.assertEqual(len(parsed.canonical_frame), 111)
        self.assertEqual(parsed.canonical_frame[0], 110)
        self.assertEqual(parsed.canonical_frame[0], len(parsed.canonical_frame) - 1)
        self.assertEqual(parsed.canonical_frame[1:10], snapshot[1:10])

    def test_soft_address_meter_key_matches_hard_registration_identity(self):
        hard = canonicalize_crc_valid_frame(
            format_b_frame(manufacturer_code="APA", wmbus_id=bytes.fromhex("04786833")),
            frame_format="B",
            crc_included=True,
        )
        soft = canonicalize_crc_valid_frame(
            format_b_frame(
                manufacturer_code="APA",
                wmbus_id=bytes.fromhex("04786833"),
                soft=True,
            ),
            frame_format="B",
            crc_included=True,
        )
        expected = meter_key_from_manufacturer("APA", "04786833")
        self.assertIsNotNone(hard)
        self.assertIsNotNone(soft)
        assert hard is not None and soft is not None
        self.assertEqual(hard.meter_key, expected)
        self.assertEqual(soft.meter_key, expected)
        self.assertEqual(len(soft.meter_key), 6)
        self.assertNotEqual(soft.original_frame[2:4], hard.original_frame[2:4])

    def test_canonical_short_header_access_number_uses_byte_11(self):
        frame = bytearray(32)
        frame[10] = 0x7A
        frame[11] = 13
        frame[15] = 99
        self.assertEqual(access_number_from_canonical_frame(bytes(frame)), 13)

    def test_canonical_long_header_access_number_uses_byte_15(self):
        for ci_field in (0x72, 0x5B, 0x7C):
            frame = bytearray(32)
            frame[10] = ci_field
            frame[11] = 99
            frame[15] = 22
            self.assertEqual(
                access_number_from_canonical_frame(bytes(frame)),
                22,
                msg=f"CI {ci_field:#04x} must read ACC from byte 15",
            )

    def test_canonical_long_header_does_not_use_short_header_offset(self):
        frame = bytearray(32)
        frame[10] = 0x72
        frame[11] = 13
        frame[15] = 22
        self.assertEqual(access_number_from_canonical_frame(bytes(frame)), 22)
        self.assertNotEqual(access_number_from_canonical_frame(bytes(frame)), 13)

    def test_normalizer_version_is_canonical_v2(self):
        self.assertEqual(NORMALIZER_VERSION, "wmbus-canonical-v2")

    def test_long_format_b_cannot_be_canonicalized(self):
        length = 131
        data = bytes([length - 1]) + bytes((i & 0xFF) for i in range(length - 3))
        crc = crc16_en13757(data)
        frame = data + bytes(((crc >> 8) & 0xFF, crc & 0xFF))
        self.assertEqual(len(frame), length)
        self.assertEqual(frame[0], length - 1)
        self.assertIsNone(
            canonicalize_crc_valid_frame(
                frame, frame_format="B", crc_included=True
            )
        )

    def test_bad_crc_returns_none(self):
        frame = bytearray(format_b_frame())
        frame[-1] ^= 0xFF
        self.assertIsNone(
            canonicalize_crc_valid_frame(
                bytes(frame), frame_format="B", crc_included=True
            )
        )

    def test_unsupported_format_returns_none(self):
        self.assertIsNone(
            canonicalize_crc_valid_frame(
                format_b_frame(), frame_format="C1", crc_included=True
            )
        )


if __name__ == "__main__":
    unittest.main()
