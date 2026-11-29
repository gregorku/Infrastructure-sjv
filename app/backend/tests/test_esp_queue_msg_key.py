"""Unit checks for R37 canonical ESP queue msg_key. No database."""

from __future__ import annotations

import unittest

from sjv_ingest.esp_queue_msg_key import EspQueueMsgKey, parse_esp_queue_msg_key

_INSTANCE = "9f3c51a07be2d410"


class EspQueueMsgKeyTest(unittest.TestCase):
    def test_valid_canonical_key(self):
        text = f"{_INSTANCE}-17-104233"
        parsed = parse_esp_queue_msg_key(text)
        self.assertEqual(
            parsed,
            EspQueueMsgKey(
                instance_id=_INSTANCE,
                boot_counter=17,
                seq=104233,
                text=text,
            ),
        )
        self.assertIs(parsed.text, text)

    def test_zero_boot_and_seq_are_canonical(self):
        text = f"{_INSTANCE}-0-0"
        parsed = parse_esp_queue_msg_key(text)
        self.assertEqual(parsed.boot_counter, 0)
        self.assertEqual(parsed.seq, 0)
        self.assertEqual(parsed.text, text)

    def test_uint32_max_is_accepted(self):
        text = f"{_INSTANCE}-4294967295-4294967295"
        parsed = parse_esp_queue_msg_key(text)
        self.assertEqual(parsed.boot_counter, 0xFFFFFFFF)
        self.assertEqual(parsed.seq, 0xFFFFFFFF)

    def test_wrong_instance_id_length(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key("9f3c51a07be2d41-17-1")  # 15 hex
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key("9f3c51a07be2d410a-17-1")  # 17 hex

    def test_uppercase_instance_id(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key("9F3C51A07BE2D410-17-1")

    def test_invalid_hex_character(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key("9f3c51a07be2d41g-17-1")

    def test_boot_counter_out_of_range(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-4294967296-1")

    def test_seq_out_of_range(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-1-4294967296")

    def test_leading_zeros_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-01-1")
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-1-01")
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-00-1")

    def test_missing_or_extra_parts(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-17")
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-17-1-9")
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(_INSTANCE)
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key("")

    def test_no_normalization_of_whitespace(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f" {_INSTANCE}-17-1")
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-17-1 ")

    def test_negative_or_signed_decimal_rejected(self):
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}--1-1")
        with self.assertRaises(ValueError):
            parse_esp_queue_msg_key(f"{_INSTANCE}-+1-1")

    def test_unicode_digits_are_rejected(self):
        # str.isdigit() accepts these; R37 requires ASCII 0-9 only.
        cases = (
            f"{_INSTANCE}-\u0661-1",  # Arabic-Indic digit ١ as boot
            f"{_INSTANCE}-1-\u0662",  # Arabic-Indic digit ٢ as seq
            f"{_INSTANCE}-\uff11-1",  # fullwidth digit １ as boot
            f"{_INSTANCE}-1-\uff12",  # fullwidth digit ２ as seq
            f"{_INSTANCE}-\u00b9-1",  # superscript ¹ as boot
            f"{_INSTANCE}-1-\u00b2",  # superscript ² as seq
        )
        for bad_key in cases:
            with self.subTest(msg_key=bad_key):
                with self.assertRaises(ValueError):
                    parse_esp_queue_msg_key(bad_key)


if __name__ == "__main__":
    unittest.main()
