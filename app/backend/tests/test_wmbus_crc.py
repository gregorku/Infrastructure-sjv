"""Unit tests for authoritative wMBus CRC gate before raw_telegrams."""

import unittest
from pathlib import Path

from sjv_ingest.wmbus_crc import (
    CrcVerdict,
    crc16_en13757,
    link_frame_format,
    may_create_raw_telegram,
    verify_wmbus_crc,
)

# Published EN 13757-4 / OMS check value, independent of this implementation.
_CRC_CHECK_123456789 = 0xC2B7

# EN 13757-4:2019 Annex C.1, Format A, published CRC bytes 44 47 and 1E 6D.
_EN_FORMAT_A = bytes.fromhex("0F44AE0C7856341201074447780B134365871E6D")

# EN 13757-4:2019 Annex C.3, Format B, published CRC bytes 7A C5.
# CRC covers the frame including the L-field; high byte first.
_EN_FORMAT_B = bytes.fromhex("1444AE0C7856341201078C2027780B134365877AC5")

_LILYGO_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "lilygo-t1-format-a-127.hex"
)


def _lilygo_frame() -> bytes:
    return bytes.fromhex(_LILYGO_FIXTURE.read_text(encoding="ascii").strip())


def _format_b_frame_of_length(length: int) -> bytes:
    """Synthetic Format B frame whose L-field is the frame length minus one."""
    if length < 3:
        raise ValueError("Format B test frame is too short")
    data = bytes([length - 1]) + bytes((i & 0xFF) for i in range(length - 3))
    crc = crc16_en13757(data)
    return data + bytes(((crc >> 8) & 0xFF, crc & 0xFF))


class WmbusCrcTests(unittest.TestCase):
    def test_crc_check_vector_123456789(self):
        self.assertEqual(crc16_en13757(b"123456789"), _CRC_CHECK_123456789)

    def test_format_a_en_annex_c1_published_crc(self):
        result = verify_wmbus_crc(_EN_FORMAT_A, frame_format="A", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.OK)
        self.assertTrue(
            may_create_raw_telegram(_EN_FORMAT_A, frame_format="A", crc_included=True)
        )

    def test_format_a_later_blocks_are_sixteen_and_last_may_be_shorter(self):
        frame = _lilygo_frame()
        self.assertEqual(len(frame), 127)
        result = verify_wmbus_crc(frame, frame_format="A", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.OK)

    def test_format_b_en_annex_c3_crc_covers_l_and_is_big_endian(self):
        result = verify_wmbus_crc(_EN_FORMAT_B, frame_format="B", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.OK)
        self.assertTrue(
            may_create_raw_telegram(_EN_FORMAT_B, frame_format="B", crc_included=True)
        )
        self.assertEqual(_EN_FORMAT_B[-2:], bytes.fromhex("7AC5"))
        self.assertEqual(len(_EN_FORMAT_B), _EN_FORMAT_B[0] + 1)

    def test_format_b_length_gap_129_130_fails_closed(self):
        for length in (129, 130):
            frame = _format_b_frame_of_length(length)
            self.assertEqual(len(frame), length)
            self.assertEqual(frame[0], length - 1)
            result = verify_wmbus_crc(frame, frame_format="B", crc_included=True)
            self.assertEqual(result.verdict, CrcVerdict.FAIL)
            self.assertFalse(
                may_create_raw_telegram(frame, frame_format="B", crc_included=True)
            )

    def test_format_b_long_frames_are_rejected(self):
        for length in (131, 160, 256):
            frame = _format_b_frame_of_length(length)
            self.assertEqual(len(frame), length)
            self.assertEqual(frame[0], length - 1)
            result = verify_wmbus_crc(frame, frame_format="B", crc_included=True)
            self.assertEqual(result.verdict, CrcVerdict.FAIL)
            self.assertFalse(
                may_create_raw_telegram(frame, frame_format="B", crc_included=True)
            )

    def test_damaged_crc_fails_closed(self):
        damaged_a = bytearray(_EN_FORMAT_A)
        damaged_a[10] ^= 0xFF
        self.assertEqual(
            verify_wmbus_crc(
                bytes(damaged_a), frame_format="A", crc_included=True
            ).verdict,
            CrcVerdict.FAIL,
        )
        self.assertFalse(
            may_create_raw_telegram(
                bytes(damaged_a), frame_format="A", crc_included=True
            )
        )
        damaged_b = bytearray(_EN_FORMAT_B)
        damaged_b[-1] ^= 0xFF
        self.assertEqual(
            verify_wmbus_crc(
                bytes(damaged_b), frame_format="B", crc_included=True
            ).verdict,
            CrcVerdict.FAIL,
        )
        self.assertFalse(
            may_create_raw_telegram(
                bytes(damaged_b), frame_format="B", crc_included=True
            )
        )
        damaged_lilygo = bytearray(_lilygo_frame())
        damaged_lilygo[10] ^= 0xFF
        self.assertEqual(
            verify_wmbus_crc(
                bytes(damaged_lilygo), frame_format="T1", crc_included=True
            ).verdict,
            CrcVerdict.FAIL,
        )

    def test_missing_crc_is_invalid(self):
        missing_a = _EN_FORMAT_A[:10]
        self.assertEqual(
            verify_wmbus_crc(missing_a, frame_format="A", crc_included=True).verdict,
            CrcVerdict.FRAME_TOO_SHORT,
        )
        incomplete_a = _EN_FORMAT_A[:11]
        self.assertEqual(
            verify_wmbus_crc(
                incomplete_a, frame_format="A", crc_included=True
            ).verdict,
            CrcVerdict.FRAME_TOO_SHORT,
        )
        truncated_a = _EN_FORMAT_A[:-1]
        self.assertNotEqual(
            verify_wmbus_crc(
                truncated_a, frame_format="A", crc_included=True
            ).verdict,
            CrcVerdict.OK,
        )
        missing_b = _EN_FORMAT_B[:-2]
        self.assertFalse(
            may_create_raw_telegram(missing_b, frame_format="B", crc_included=True)
        )
        truncated_lilygo = _lilygo_frame()[:-1]
        self.assertNotEqual(
            verify_wmbus_crc(
                truncated_lilygo, frame_format="T1", crc_included=True
            ).verdict,
            CrcVerdict.OK,
        )

    def test_unsupported_format_is_fail_closed(self):
        result = verify_wmbus_crc(
            _EN_FORMAT_B, frame_format="C1", crc_included=True
        )
        self.assertEqual(result.verdict, CrcVerdict.UNSUPPORTED_FORMAT)
        self.assertFalse(
            may_create_raw_telegram(
                _EN_FORMAT_B, frame_format="C1", crc_included=True
            )
        )
        self.assertIsNone(link_frame_format("C1"))
        self.assertIsNone(link_frame_format("S1"))
        self.assertIsNone(link_frame_format("T2"))

    def test_t1_maps_to_link_format_a(self):
        self.assertEqual(link_frame_format("T1"), "A")
        self.assertEqual(link_frame_format("t1"), "A")
        self.assertEqual(link_frame_format("A"), "A")
        self.assertEqual(link_frame_format("B"), "B")
        frame = _lilygo_frame()
        self.assertEqual(len(frame), 127)
        result = verify_wmbus_crc(frame, frame_format="T1", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.OK)
        self.assertTrue(
            may_create_raw_telegram(frame, frame_format="T1", crc_included=True)
        )
        as_format_b = verify_wmbus_crc(frame, frame_format="B", crc_included=True)
        self.assertEqual(as_format_b.verdict, CrcVerdict.FAIL)

    def test_lilygo_2026_12_31_frame_has_eight_valid_format_a_crc_blocks(self):
        frame = _lilygo_frame()
        self.assertEqual(len(frame), 127)
        self.assertEqual(frame[0], 0x6E)
        result = verify_wmbus_crc(frame, frame_format="A", crc_included=True)
        self.assertEqual(result.verdict, CrcVerdict.OK)

    def test_missing_crc_mark_blocks_raw(self):
        frame = _EN_FORMAT_B
        self.assertFalse(
            may_create_raw_telegram(frame, frame_format="B", crc_included=False)
        )
        self.assertFalse(
            may_create_raw_telegram(frame, frame_format="B", crc_included=None)
        )


if __name__ == "__main__":
    unittest.main()
