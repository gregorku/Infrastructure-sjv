"""Unit checks for CHECK definition normalization. No database."""

from __future__ import annotations

import unittest

from check_constraint_util import (
    ALL_UINT_CHECKS,
    O4B_UINT_CHECKS,
    SOURCE_TIME_UINT_CHECKS,
    UINT32_MAX,
    UINT64_MAX,
    expected_nullable_uint_check,
    normalize_check_def,
    uint_check_mismatch,
)


class CheckConstraintNormalizeTest(unittest.TestCase):
    def test_pg_quoted_bigint_upper_bound(self):
        # Actual VPS rendering for bigint columns.
        raw = (
            "CHECK (((rx_boot IS NULL) OR "
            "((rx_boot >= (0)::bigint) AND "
            "(rx_boot <= ('4294967295'::bigint)))))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))
        self.assertEqual(
            normalize_check_def(raw),
            expected_nullable_uint_check("rx_boot", UINT32_MAX),
        )

    def test_pg_quoted_numeric_upper_bound(self):
        raw = (
            "CHECK (((rx_uptime_ms IS NULL) OR "
            "((rx_uptime_ms >= (0)::numeric) AND "
            "(rx_uptime_ms <= ('18446744073709551615'::numeric)))))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_uptime_ms", UINT64_MAX))

    def test_pg_unquoted_numeric_cast_lower_bound(self):
        raw = (
            "CHECK (((rx_uptime_ms IS NULL) OR "
            "((rx_uptime_ms >= (0)::numeric) AND "
            "(rx_uptime_ms <= (18446744073709551615)::numeric))))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_uptime_ms", UINT64_MAX))

    def test_pg_unquoted_bigint_cast(self):
        raw = (
            "CHECK (((rx_boot IS NULL) OR "
            "((rx_boot >= (0)::bigint) AND (rx_boot <= (4294967295)::bigint))))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_plain_integer_without_cast(self):
        raw = (
            "CHECK (rx_boot IS NULL OR "
            "(rx_boot >= 0 AND rx_boot <= 4294967295))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_device_rx_quoted_numeric(self):
        raw = (
            "CHECK (((device_rx_unix_ms IS NULL) OR "
            "((device_rx_unix_ms >= (0)::numeric) AND "
            "(device_rx_unix_ms <= ('18446744073709551615'::numeric)))))"
        )
        self.assertIsNone(
            uint_check_mismatch(raw, "device_rx_unix_ms", UINT64_MAX)
        )

    def test_rejects_wrong_lower_bound(self):
        raw = (
            "CHECK (((rx_uptime_ms IS NULL) OR "
            "((rx_uptime_ms >= (1)::numeric) AND "
            "(rx_uptime_ms <= ('18446744073709551615'::numeric)))))"
        )
        err = uint_check_mismatch(raw, "rx_uptime_ms", UINT64_MAX)
        self.assertIsNotNone(err)
        self.assertIn("normalized mismatch", err)

    def test_rejects_negative_lower_bound(self):
        raw = (
            "CHECK (((rx_boot IS NULL) OR "
            "((rx_boot >= (-1)::bigint) AND "
            "(rx_boot <= ('4294967295'::bigint)))))"
        )
        self.assertIsNotNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_rejects_decimal_bound(self):
        # Quoted non-integer must keep quotes → must not match integer upper.
        raw = (
            "CHECK (((rx_uptime_ms IS NULL) OR "
            "((rx_uptime_ms >= (0)::numeric) AND "
            "(rx_uptime_ms <= ('18446744073709551615.0'::numeric)))))"
        )
        self.assertIsNotNone(uint_check_mismatch(raw, "rx_uptime_ms", UINT64_MAX))
        # Unquoted decimal also must not match.
        raw2 = (
            "CHECK (((rx_boot IS NULL) OR "
            "((rx_boot >= 0.5) AND (rx_boot <= 4294967295))))"
        )
        self.assertIsNotNone(uint_check_mismatch(raw2, "rx_boot", UINT32_MAX))

    def test_rejects_missing_null_branch(self):
        raw = (
            "CHECK (((rx_boot >= (0)::bigint) AND "
            "(rx_boot <= ('4294967295'::bigint))))"
        )
        self.assertIsNotNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_rejects_wrong_upper_bound(self):
        raw = (
            "CHECK (((device_rx_unix_ms IS NULL) OR "
            "((device_rx_unix_ms >= (0)::numeric) AND "
            "(device_rx_unix_ms <= ('18446744073709551614'::numeric)))))"
        )
        self.assertIsNotNone(
            uint_check_mismatch(raw, "device_rx_unix_ms", UINT64_MAX)
        )

    def test_does_not_unquote_text_cast(self):
        # Apostrophes only peel with numeric casts, not ::text.
        raw = (
            "CHECK (((rx_boot IS NULL) OR "
            "((rx_boot >= (0)::bigint) AND "
            "(rx_boot <= ('4294967295'::text)))))"
        )
        self.assertIsNotNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))
        self.assertIn("'4294967295'", normalize_check_def(raw))

    def test_all_six_o4b_checks_with_pg_quoted_casts(self):
        for _table, _name, column, upper in O4B_UINT_CHECKS:
            cast = "bigint" if upper == UINT32_MAX else "numeric"
            raw = (
                f"CHECK ((({column} IS NULL) OR "
                f"(({column} >= (0)::{cast}) AND "
                f"({column} <= ('{upper}'::{cast})))))"
            )
            self.assertIsNone(
                uint_check_mismatch(raw, column, upper),
                msg=f"{column} / {upper}",
            )
            self.assertEqual(
                normalize_check_def(raw),
                expected_nullable_uint_check(column, upper),
            )

    def test_source_time_uint_checks_catalog(self):
        self.assertEqual(len(SOURCE_TIME_UINT_CHECKS), 5)
        self.assertEqual(len(ALL_UINT_CHECKS), 11)
        names = {row[1] for row in SOURCE_TIME_UINT_CHECKS}
        self.assertIn("ck_ingest_payload_items_tx_boot", names)
        self.assertNotIn("ck_ingest_receipts_tx_boot", names)
        for _table, _name, column, upper in SOURCE_TIME_UINT_CHECKS:
            cast = "bigint" if upper == UINT32_MAX else "numeric"
            raw = (
                f"CHECK ((({column} IS NULL) OR "
                f"(({column} >= (0)::{cast}) AND "
                f"({column} <= ('{upper}'::{cast})))))"
            )
            self.assertIsNone(uint_check_mismatch(raw, column, upper))


if __name__ == "__main__":
    unittest.main()
