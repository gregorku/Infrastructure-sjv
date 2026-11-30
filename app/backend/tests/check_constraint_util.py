"""Normalize ``pg_get_constraintdef()`` output for logical CHECK comparison.

PostgreSQL may render ``>= 0`` as ``>= (0)::numeric`` (or similar casts).
Comparisons strip casts, whitespace and parentheses so the test asserts
structure (NULL allowed, lower 0, exact upper bound), not cosmetic SQL.
"""

from __future__ import annotations

import re

_CAST = re.compile(r"::[a-z_][a-z0-9_]*", re.IGNORECASE)
_SPACE = re.compile(r"\s+")

UINT32_MAX = "4294967295"
UINT64_MAX = "18446744073709551615"

# (table, constraint_name, column, upper_bound_decimal)
O4B_UINT_CHECKS = (
    ("ingest_payload_items", "ck_ingest_payload_items_rx_boot", "rx_boot", UINT32_MAX),
    (
        "ingest_payload_items",
        "ck_ingest_payload_items_rx_uptime_ms",
        "rx_uptime_ms",
        UINT64_MAX,
    ),
    (
        "ingest_payload_items",
        "ck_ingest_payload_items_device_rx_unix_ms",
        "device_rx_unix_ms",
        UINT64_MAX,
    ),
    ("ingest_receipts", "ck_ingest_receipts_rx_boot", "rx_boot", UINT32_MAX),
    ("ingest_receipts", "ck_ingest_receipts_rx_uptime_ms", "rx_uptime_ms", UINT64_MAX),
    (
        "ingest_receipts",
        "ck_ingest_receipts_device_rx_unix_ms",
        "device_rx_unix_ms",
        UINT64_MAX,
    ),
)


def normalize_check_def(definition: str) -> str:
    """Return a comparable form of a CHECK constraint definition string."""

    text = definition.strip().lower()
    if text.startswith("check"):
        text = text[5:].lstrip()
    text = _CAST.sub("", text)
    text = _SPACE.sub("", text)
    return text.replace("(", "").replace(")", "")


def expected_nullable_uint_check(column: str, upper: str) -> str:
    """Normalized form of ``column IS NULL OR (column >= 0 AND column <= upper)``."""

    body = f"{column} IS NULL OR ({column} >= 0 AND {column} <= {upper})"
    return normalize_check_def(f"CHECK ({body})")


def uint_check_mismatch(definition: str, column: str, upper: str) -> str | None:
    """Return an error message if ``definition`` is not the expected uint CHECK."""

    got = normalize_check_def(definition)
    want = expected_nullable_uint_check(column, upper)
    if got == want:
        return None
    return (
        f"CHECK for {column} (upper {upper}) normalized mismatch: "
        f"got {got!r} want {want!r}; raw={definition!r}"
    )
