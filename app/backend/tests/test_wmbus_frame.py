"""Unit tests for CRC-preserving canonical wM-Bus frames."""

import hashlib
import unittest

from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code, meter_key_from_manufacturer
from sjv_ingest.wmbus_frame import canonicalize_crc_valid_frame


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
    length = len(after_l) + 2
    data = bytes([length]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def format_a_frame():
    raw = format_b_frame()
    canonical = raw[:-2]
    blocks = []
    pos = 0
    while pos < len(canonical):
        block = canonical[pos : pos + 16]
        crc = crc16_en13757(block)
        blocks.append(block + bytes((crc & 0xFF, (crc >> 8) & 0xFF)))
        pos += 16
    return b"".join(blocks)


class WmbusFrameTests(unittest.TestCase):
    def test_format_b_keeps_original_and_strips_crc(self):
        original = format_b_frame()
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="B", crc_included=True
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.original_frame, original)
        self.assertEqual(parsed.canonical_frame, bytes([len(original) - 3]) + original[1:-2])
        self.assertEqual(parsed.frame_hash, hashlib.sha256(parsed.canonical_frame).digest())
        self.assertEqual(parsed.access_number, 0x11)
        self.assertEqual(parsed.manufacturer_code, "TST")
        self.assertEqual(parsed.wmbus_id, "a1b2c3d4")
        self.assertEqual(parsed.meter_key, encode_manufacturer_code("TST") + b"\xa1\xb2\xc3\xd4")
        self.assertEqual(len(parsed.meter_key), 6)
        self.assertEqual(original[4:8], b"\xd4\xc3\xb2\xa1")

    def test_format_a_strips_block_crc(self):
        original = format_a_frame()
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="A", crc_included=True
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.original_frame, original)
        self.assertNotEqual(parsed.canonical_frame, original)
        self.assertEqual(parsed.access_number, 0x11)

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

    def test_bad_crc_returns_none(self):
        frame = bytearray(format_b_frame())
        frame[-1] ^= 0xFF
        self.assertIsNone(
            canonicalize_crc_valid_frame(
                bytes(frame), frame_format="B", crc_included=True
            )
        )


if __name__ == "__main__":
    unittest.main()
