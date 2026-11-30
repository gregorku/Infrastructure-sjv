"""Normalize ``pg_get_constraintdef()`` output for logical CHECK comparison.

PostgreSQL may render bounds as ``(0)::numeric``, ``'4294967295'::bigint``,
or plain integers. Normalization strips only cosmetic casts/quotes/parentheses
so tests assert NULL / >= 0 / <= upper structure, not SQL formatting.
"""

from __future__ import annotations

import re

# Quoted non-negative integer followed by a numeric cast (PG large-literal style).
_QUOTED_INT_CAST = re.compile(
    r"'([0-9]+)'::(bigint|int8|integer|int4|int|smallint|int2|numeric|decimal)\b",
    re.IGNORECASE,
)
# Remaining type casts after quote peel (e.g. (0)::numeric).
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

# 0007: age_ms / tx_boot / tx_uptime_ms (tx_boot only on payload items)
SOURCE_TIME_UINT_CHECKS = (
    ("ingest_payload_items", "ck_ingest_payload_items_age_ms", "age_ms", UINT64_MAX),
    ("ingest_payload_items", "ck_ingest_payload_items_tx_boot", "tx_boot", UINT32_MAX),
    (
        "ingest_payload_items",
        "ck_ingest_payload_items_tx_uptime_ms",
        "tx_uptime_ms",
        UINT64_MAX,
    ),
    ("ingest_receipts", "ck_ingest_receipts_age_ms", "age_ms", UINT64_MAX),
    (
        "ingest_receipts",
        "ck_ingest_receipts_tx_uptime_ms",
        "tx_uptime_ms",
        UINT64_MAX,
    ),
)

ALL_UINT_CHECKS = O4B_UINT_CHECKS + SOURCE_TIME_UINT_CHECKS


def normalize_check_def(definition: str) -> str:
    """Return a comparable form of a CHECK constraint definition string."""

    text = definition.strip().lower()
    if text.startswith("check"):
        text = text[5:].lstrip()
    # '4294967295'::bigint → 4294967295 (only digit-only quoted ints + numeric cast)
    text = _QUOTED_INT_CAST.sub(r"\1", text)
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
