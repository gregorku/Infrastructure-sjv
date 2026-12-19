"""Unit tests for CRC-preserving canonical wM-Bus frames."""

import hashlib
import unittest

from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code
from sjv_ingest.wmbus_frame import canonicalize_crc_valid_frame


def format_b_frame(*, acc=0x11, payload=b"\x00\x00", wmbus_id=b"\xa1\xb2\xc3\xd4"):
    manufacturer = encode_manufacturer_code("TST")
    after_l = bytes([0x44]) + manufacturer + wmbus_id + bytes([0x01, 0x07, 0x78, acc]) + payload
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

    def test_format_a_strips_block_crc(self):
        original = format_a_frame()
        parsed = canonicalize_crc_valid_frame(
            original, frame_format="A", crc_included=True
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.original_frame, original)
        self.assertNotEqual(parsed.canonical_frame, original)
        self.assertEqual(parsed.access_number, 0x11)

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
