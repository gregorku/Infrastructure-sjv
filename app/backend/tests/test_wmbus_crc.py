"""Unit tests for authoritative wMBus CRC gate before raw_telegrams."""

import unittest

from sjv_ingest.wmbus_crc import (
    CrcVerdict,
    crc16_en13757,
    may_create_raw_telegram,
    verify_wmbus_crc,
)


def _append_crc(data: bytes) -> bytes:
    c = crc16_en13757(data)
    return data + bytes((c & 0xFF, (c >> 8) & 0xFF))


class WmbusCrcTests(unittest.TestCase):
    def test_format_b_roundtrip(self):
        data = bytes([0x0A, 0x44, 0x2D, 0x2C, 0x11, 0x22, 0x33, 0x44])
        frame = data + bytes(
            (
                crc16_en13757(data[1:]) & 0xFF,
                (crc16_en13757(data[1:]) >> 8) & 0xFF,
            )
        )
        result = verify_wmbus_crc(frame, frame_format="B", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.OK)
        self.assertTrue(may_create_raw_telegram(frame, frame_format="B", crc_included=True))

    def test_format_b_fail_no_raw(self):
        data = bytes([0x0A, 0x44, 0x2D, 0x2C, 0x11, 0x22, 0x33, 0x44])
        frame = data + b"\x00\x00"
        result = verify_wmbus_crc(frame, frame_format="B", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.FAIL)
        self.assertFalse(
            may_create_raw_telegram(frame, frame_format="B", crc_included=True)
        )

    def test_format_a_block(self):
        block = bytes(range(16))
        frame = _append_crc(block)
        self.assertEqual(
            verify_wmbus_crc(frame, frame_format="A", crc_included=True).verdict,
            CrcVerdict.OK,
        )
        bad = block + b"\xff\xff"
        self.assertFalse(
            may_create_raw_telegram(bad, frame_format="A", crc_included=True)
        )

    def test_missing_crc_mark_blocks_raw(self):
        frame = bytes(range(20))
        self.assertFalse(
            may_create_raw_telegram(frame, frame_format="B", crc_included=False)
        )
        self.assertFalse(
            may_create_raw_telegram(frame, frame_format="B", crc_included=None)
        )


if __name__ == "__main__":
    unittest.main()
