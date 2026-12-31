"""Unit tests for W-MBus DLL manufacturer / ID extraction."""

import unittest

from sjv_ingest.wmbus_dll import (
    METER_KEY_LENGTH,
    build_meter_key,
    canonical_a_field_id_bytes,
    canonical_wmbus_id_from_a_field,
    decode_manufacturer_field,
    decode_manufacturer_id,
    encode_manufacturer_code,
    extract_wmbus_dll_identity,
    meter_key_from_frame,
    meter_key_from_manufacturer,
    normalize_m_field,
)


def _soft_m_field(code: str) -> bytes:
    """Hard encode then set EN 13757 soft-address MSB (bit 15)."""
    hard = encode_manufacturer_code(code)
    man_id = hard[0] | (hard[1] << 8) | 0x8000
    return bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))


class WmbusDllTests(unittest.TestCase):
    def test_encode_decode_roundtrip(self):
        for code in ("APA", "SON", "TST", "KAM"):
            field = encode_manufacturer_code(code)
            self.assertEqual(len(field), 2)
            self.assertEqual(decode_manufacturer_field(field), code)

    def test_encode_rejects_bad_codes(self):
        with self.assertRaises(ValueError):
            encode_manufacturer_code("AP")
        with self.assertRaises(ValueError):
            encode_manufacturer_code("ap1")

    def test_en_hard_m_field_ae0c_is_cen(self):
        # EN 13757 example: CEN = 0x0CAE, LE on wire AE 0C (MSB=0 hard).
        self.assertEqual(decode_manufacturer_field(bytes.fromhex("AE0C")), "CEN")
        self.assertEqual(decode_manufacturer_id(0x0CAE), "CEN")

    def test_en_soft_m_field_ae8c_is_cen(self):
        # Same FLAG ID with soft-address bit: 0x8CAE → LE AE 8C.
        self.assertEqual(decode_manufacturer_field(bytes.fromhex("AE8C")), "CEN")
        self.assertEqual(decode_manufacturer_id(0x8CAE), "CEN")

    def test_hard_and_soft_same_manufacturer_code(self):
        hard = decode_manufacturer_field(bytes.fromhex("AE0C"))
        soft = decode_manufacturer_field(bytes.fromhex("AE8C"))
        self.assertEqual(hard, soft)
        self.assertEqual(hard, "CEN")
        for code in ("APA", "SON", "TST", "KAM"):
            self.assertEqual(
                decode_manufacturer_field(encode_manufacturer_code(code)),
                decode_manufacturer_field(_soft_m_field(code)),
            )

    def test_invalid_manufacturer_id_rejected(self):
        self.assertIsNone(decode_manufacturer_id(0x0000))
        self.assertIsNone(decode_manufacturer_id(0xFFFF & 0x7FFF))  # still invalid letters
        self.assertIsNone(decode_manufacturer_field(bytes.fromhex("0000")))
        self.assertIsNone(decode_manufacturer_field(bytes.fromhex("FFFF")))
        self.assertIsNone(decode_manufacturer_id(-1))
        self.assertIsNone(decode_manufacturer_id(0x10000))
        self.assertIsNone(decode_manufacturer_id(True))  # type: ignore[arg-type]

    def test_extract_identity_from_header(self):
        m = encode_manufacturer_code("TST")
        frame = bytes([0x2E, 0x44]) + m + bytes.fromhex("98670804")
        identity = extract_wmbus_dll_identity(frame)
        self.assertIsNotNone(identity)
        assert identity is not None
        self.assertEqual(identity.manufacturer_code, "TST")
        self.assertEqual(identity.wmbus_id, "04086798")
        self.assertEqual(frame[4:8], bytes.fromhex("98670804"))

    def test_apator_wire_id_70687804_canonicalizes_to_04786870(self):
        # Documented MQTT telegram prefix: 6E 44 01 06 70 68 78 04
        frame = bytes.fromhex("6E44010670687804")
        identity = extract_wmbus_dll_identity(frame)
        self.assertIsNotNone(identity)
        assert identity is not None
        self.assertEqual(identity.manufacturer_code, "APA")
        self.assertEqual(identity.wmbus_id, "04786870")
        self.assertEqual(canonical_wmbus_id_from_a_field(bytes.fromhex("70687804")), "04786870")
        self.assertEqual(
            meter_key_from_frame(frame),
            meter_key_from_manufacturer("APA", "04786870"),
        )
        self.assertEqual(frame[4:8], bytes.fromhex("70687804"))

    def test_sontex_uses_the_same_a_field_canonicalization(self):
        canonical_id = "21771940"
        wire_id = bytes.fromhex(canonical_id)[::-1]
        frame = bytes([0x0F, 0x44]) + encode_manufacturer_code("SON") + wire_id
        identity = extract_wmbus_dll_identity(frame)
        self.assertIsNotNone(identity)
        assert identity is not None
        self.assertEqual(identity.manufacturer_code, "SON")
        self.assertEqual(identity.wmbus_id, canonical_id)
        self.assertEqual(canonical_a_field_id_bytes(wire_id), bytes.fromhex(canonical_id))
        self.assertEqual(
            meter_key_from_frame(frame),
            meter_key_from_manufacturer("SON", canonical_id),
        )
        self.assertEqual(frame[4:8], wire_id)

    def test_extract_rejects_short_or_invalid_m(self):
        self.assertIsNone(extract_wmbus_dll_identity(None))
        self.assertIsNone(extract_wmbus_dll_identity(b"\x01\x02"))
        self.assertIsNone(extract_wmbus_dll_identity(bytes([0x2E, 0x44, 0xAE])))
        # Valid length but M-field does not decode to A-Z letters.
        bad_m = bytes([0x2E, 0x44, 0x00, 0x00, 0x11, 0x22, 0x33, 0x44])
        self.assertIsNone(extract_wmbus_dll_identity(bad_m))

    def test_soft_address_preserves_a_field_id(self):
        wid = bytes.fromhex("78563412")
        hard_frame = bytes([0x0F, 0x44]) + bytes.fromhex("AE0C") + wid + bytes([0x01, 0x07])
        soft_frame = bytes([0x0F, 0x44]) + bytes.fromhex("AE8C") + wid + bytes([0x01, 0x07])
        hard_id = extract_wmbus_dll_identity(hard_frame)
        soft_id = extract_wmbus_dll_identity(soft_frame)
        self.assertIsNotNone(hard_id)
        self.assertIsNotNone(soft_id)
        assert hard_id is not None and soft_id is not None
        self.assertEqual(hard_id.manufacturer_code, "CEN")
        self.assertEqual(soft_id.manufacturer_code, "CEN")
        self.assertEqual(hard_id.wmbus_id, "12345678")
        self.assertEqual(soft_id.wmbus_id, hard_id.wmbus_id)
        # Soft flag must not rewrite A-field bytes.
        self.assertEqual(soft_frame[4:8], hard_frame[4:8])
        self.assertEqual(soft_frame[4:8], wid)

    def test_legacy_2d2c_decodes_to_kam(self):
        # Historical test header used M = 2D 2C (LE word 0x2C2D) → KAM.
        self.assertEqual(decode_manufacturer_field(bytes([0x2D, 0x2C])), "KAM")

    def test_hard_and_soft_m_field_normalize_to_the_same_bytes(self):
        hard = encode_manufacturer_code("SON")
        soft = _soft_m_field("SON")
        self.assertNotEqual(hard, soft)
        self.assertEqual(normalize_m_field(hard), hard)
        self.assertEqual(normalize_m_field(soft), hard)
        self.assertEqual(normalize_m_field(bytes.fromhex("AE0C")), bytes.fromhex("AE0C"))
        self.assertEqual(normalize_m_field(bytes.fromhex("AE8C")), bytes.fromhex("AE0C"))

    def test_sontex_and_apator_meter_key_is_six_bytes(self):
        sontex = meter_key_from_manufacturer("SON", "21771940")
        apator = meter_key_from_manufacturer("APA", "04786833")
        self.assertEqual(sontex, encode_manufacturer_code("SON") + bytes.fromhex("21771940"))
        self.assertEqual(apator, encode_manufacturer_code("APA") + bytes.fromhex("04786833"))
        self.assertEqual(len(sontex), METER_KEY_LENGTH)
        self.assertEqual(len(apator), METER_KEY_LENGTH)

    def test_meter_key_from_soft_address_frame_matches_hard_identity(self):
        canonical_id = "21771940"
        wid = bytes.fromhex(canonical_id)[::-1]
        hard_frame = bytes([0x0F, 0x44]) + encode_manufacturer_code("SON") + wid
        soft_frame = bytes([0x0F, 0x44]) + _soft_m_field("SON") + wid
        hard_key = meter_key_from_frame(hard_frame)
        soft_key = meter_key_from_frame(soft_frame)
        self.assertEqual(hard_key, meter_key_from_manufacturer("SON", canonical_id))
        self.assertEqual(soft_key, hard_key)
        self.assertEqual(len(soft_key), 6)
        # Frame bytes stay in received A-field order.
        self.assertEqual(soft_frame[4:8], wid)
        self.assertEqual(extract_wmbus_dll_identity(soft_frame).wmbus_id, canonical_id)

    def test_invalid_meter_key_parts_are_rejected(self):
        self.assertIsNone(normalize_m_field(b"\xae"))
        self.assertIsNone(normalize_m_field(bytes.fromhex("0000")))
        self.assertIsNone(build_meter_key(encode_manufacturer_code("APA"), b"\x01\x02"))
        self.assertIsNone(meter_key_from_frame(b"\x01\x02"))
        with self.assertRaises(ValueError):
            meter_key_from_manufacturer("APA", "0478683")
        with self.assertRaises(ValueError):
            meter_key_from_manufacturer("AP", "04786833")


if __name__ == "__main__":
    unittest.main()
