"""Unit checks for CHECK definition normalization. No database."""

from __future__ import annotations

import unittest

from check_constraint_util import (
    O4B_UINT_CHECKS,
    UINT32_MAX,
    UINT64_MAX,
    expected_nullable_uint_check,
    normalize_check_def,
    uint_check_mismatch,
)


class CheckConstraintNormalizeTest(unittest.TestCase):
    def test_pg_numeric_cast_lower_bound_matches(self):
        # As rendered by PostgreSQL for numeric(20,0) columns.
        raw = (
            "CHECK (((rx_uptime_ms IS NULL) OR "
            "((rx_uptime_ms >= (0)::numeric) AND "
            "(rx_uptime_ms <= (18446744073709551615)::numeric))))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_uptime_ms", UINT64_MAX))

    def test_pg_bigint_cast_boot_matches(self):
        raw = (
            "CHECK (((rx_boot IS NULL) OR "
            "((rx_boot >= (0)::bigint) AND (rx_boot <= (4294967295)::bigint))))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_plain_sqlalchemy_style_matches(self):
        raw = (
            "CHECK (rx_boot IS NULL OR "
            "(rx_boot >= 0 AND rx_boot <= 4294967295))"
        )
        self.assertIsNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_rejects_wrong_lower_bound(self):
        raw = (
            "CHECK (((rx_uptime_ms IS NULL) OR "
            "((rx_uptime_ms >= (1)::numeric) AND "
            "(rx_uptime_ms <= (18446744073709551615)::numeric))))"
        )
        err = uint_check_mismatch(raw, "rx_uptime_ms", UINT64_MAX)
        self.assertIsNotNone(err)
        self.assertIn("normalized mismatch", err)

    def test_rejects_missing_null_branch(self):
        raw = (
            "CHECK (((rx_boot >= (0)::bigint) AND "
            "(rx_boot <= (4294967295)::bigint)))"
        )
        self.assertIsNotNone(uint_check_mismatch(raw, "rx_boot", UINT32_MAX))

    def test_rejects_wrong_upper_bound(self):
        raw = (
            "CHECK (((device_rx_unix_ms IS NULL) OR "
            "((device_rx_unix_ms >= (0)::numeric) AND "
            "(device_rx_unix_ms <= (18446744073709551614)::numeric))))"
        )
        self.assertIsNotNone(
            uint_check_mismatch(raw, "device_rx_unix_ms", UINT64_MAX)
        )

    def test_all_o4b_expected_forms_are_stable(self):
        for _table, _name, column, upper in O4B_UINT_CHECKS:
            want = expected_nullable_uint_check(column, upper)
            # Round-trip through a PG-like rendering with casts.
            cast = "bigint" if upper == UINT32_MAX else "numeric"
            raw = (
                f"CHECK ((({column} IS NULL) OR "
                f"(({column} >= (0)::{cast}) AND "
                f"({column} <= ({upper})::{cast}))))"
            )
            self.assertEqual(normalize_check_def(raw), want)
            self.assertIsNone(uint_check_mismatch(raw, column, upper))


if __name__ == "__main__":
    unittest.main()
