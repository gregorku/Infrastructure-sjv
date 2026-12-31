"""ESP MQTT telegrams wire JSON → internal Item / SourceTime (library-only).

Trusted identity, namespace and proof_basis are never taken from JSON.
No database access. Does not call trusted_esp_accept.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sjv_ingest.contract import Frame, Item, SourceTime

WIRE_VERSION = 1
MESSAGE_KIND_TELEGRAMS = "raw_wmbus"

_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_HEX_CHARS = re.compile(r"^[0-9a-fA-F]*$")
_UINT32_MAX = 0xFFFFFFFF
_UINT64_MAX = 0xFFFFFFFFFFFFFFFF


class WireParseError(ValueError):
    """Structural or typed wire failure before TX1."""


@dataclass(frozen=True)
class ParsedEspWire:
    """Parsed telegrams body. Trusted metadata is assembled outside this module."""

    items: tuple[Item, ...]
    envelope_source_time: SourceTime
    received_at: datetime


def parse_esp_telegrams_payload(
    raw: bytes,
    *,
    received_at: datetime,
) -> ParsedEspWire:
    """Parse ESP ``…/telegrams`` JSON into Item tuples and envelope SourceTime.

    ``received_at`` must be timezone-aware; the returned ``ParsedEspWire.received_at``
    is always normalized to UTC for ``TrustedEspAcceptInput.server_received_at``.
    Callers keep unchanged ``raw`` bytes as ``original`` only when every
    received item is allowed into TX1. A mixed batch stores a safe envelope
    built by ``stored_telegrams_payload``.
    """

    if not isinstance(raw, bytes):
        raise WireParseError("payload must be bytes")
    received_at_utc = _require_aware_as_utc(received_at, "received_at")

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WireParseError("payload is not UTF-8") from exc
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WireParseError("payload is not JSON") from exc
    if not isinstance(body, dict):
        raise WireParseError("payload root must be a JSON object")

    version = body.get("v")
    if isinstance(version, bool) or not isinstance(version, int) or version != WIRE_VERSION:
        raise WireParseError("v must be integer 1")

    tx = body.get("tx")
    if not isinstance(tx, dict):
        raise WireParseError("tx is required and must be an object")

    envelope_source_time = SourceTime(
        tx_instance_id=_require_hex16(tx.get("instance"), "tx.instance"),
        tx_boot=_require_uint32(tx.get("boot"), "tx.boot"),
        tx_uptime_ms=_require_uint64(tx.get("uptime_ms"), "tx.uptime_ms"),
        tx_at=_require_utc_datetime(tx.get("at"), "tx.at"),
    )

    items_raw = body.get("items")
    if not isinstance(items_raw, list):
        raise WireParseError("items must be a JSON array")

    items: list[Item] = []
    for index, entry in enumerate(items_raw):
        items.append(_parse_item(index, entry, envelope_source_time))
    return ParsedEspWire(
        items=tuple(items),
        envelope_source_time=envelope_source_time,
        received_at=received_at_utc,
    )


def stored_telegrams_payload(
    raw: bytes,
    keep_indexes,
    *,
    parsed_item_count: int,
) -> bytes:
    """Return bytes stored in ``ingest_payloads.payload`` after ingress filter.

    When every parsed item is kept, the original MQTT bytes are returned
    unchanged. When any item is rejected or isolated, the stored envelope
    keeps ``v``, ``tx`` and only the kept item objects copied from the
    received JSON. Frame hex strings, including CRC, are not rewritten.
    """

    if not isinstance(raw, bytes):
        raise WireParseError("payload must be bytes")
    if isinstance(parsed_item_count, bool) or not isinstance(parsed_item_count, int):
        raise WireParseError("parsed_item_count must be an integer")
    if parsed_item_count < 1:
        raise WireParseError("parsed_item_count must be at least 1")

    indexes = []
    seen = set()
    for value in keep_indexes:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise WireParseError("keep index must be a non-negative integer")
        if value in seen:
            raise WireParseError("keep indexes must be unique")
        seen.add(value)
        indexes.append(value)
    if not indexes:
        raise WireParseError("stored envelope requires at least one allowed item")
    if len(indexes) > parsed_item_count:
        raise WireParseError("keep indexes exceed parsed item count")
    if len(indexes) == parsed_item_count:
        return raw
    return _safe_telegrams_envelope(raw, indexes)


def _safe_telegrams_envelope(raw: bytes, keep_indexes) -> bytes:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WireParseError("payload is not UTF-8") from exc
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WireParseError("payload is not JSON") from exc
    if not isinstance(body, dict):
        raise WireParseError("payload root must be a JSON object")
    items_raw = body.get("items")
    if not isinstance(items_raw, list):
        raise WireParseError("items must be a JSON array")
    kept = []
    for index in keep_indexes:
        if index >= len(items_raw):
            raise WireParseError("keep index is outside received items")
        kept.append(items_raw[index])
    envelope = {
        "v": body.get("v"),
        "tx": body.get("tx"),
        "items": kept,
    }
    return json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _parse_item(index: int, entry, envelope_tx: SourceTime) -> Item:
    if not isinstance(entry, dict):
        raise WireParseError(f"items[{index}] must be an object")

    msg_key = entry.get("msg_key")
    if msg_key is not None and not isinstance(msg_key, str):
        raise WireParseError(f"items[{index}].msg_key must be a string when present")

    rx = entry.get("rx")
    if rx is None:
        rx = {}
    elif not isinstance(rx, dict):
        raise WireParseError(f"items[{index}].rx must be an object when present")

    # Identity fields: keep wire strings as sent (no hex16 gate here).
    # Non-canonical rx.instance fails P3–P6 → NULL proof_basis, not WireParseError.
    # Typed/range failures on uint fields raise WireParseError and match T2
    # INVALID_TIME (blocking) so out-of-range values never reach PG CHECKs.
    rx_instance = _optional_rx_instance(rx.get("instance"), f"items[{index}].rx.instance")
    rx_boot = _optional_uint32(rx.get("boot"), f"items[{index}].rx.boot")
    rx_uptime = _optional_uint64(rx.get("uptime_ms"), f"items[{index}].rx.uptime_ms")
    device_rx_unix = _optional_uint64(rx.get("unix_ms"), f"items[{index}].rx.unix_ms")
    age_ms = _optional_uint64(entry.get("age_ms"), f"items[{index}].age_ms")

    source_time = SourceTime(
        rx_instance_id=rx_instance,
        rx_boot=rx_boot,
        rx_uptime_ms=rx_uptime,
        device_rx_unix_ms=device_rx_unix,
        age_ms=age_ms,
        tx_instance_id=envelope_tx.tx_instance_id,
        tx_boot=envelope_tx.tx_boot,
        tx_uptime_ms=envelope_tx.tx_uptime_ms,
        tx_at=envelope_tx.tx_at,
    )

    frame_bytes = _optional_hex_frame(entry.get("frame"), f"items[{index}].frame")
    rssi = _optional_int(entry.get("rssi"), f"items[{index}].rssi")
    # Keep the received ``fmt`` as sent. Radio mode ``T1`` is mapped to link
    # format A only later, immediately before CRC validation.
    fmt = _optional_nonblank_str(entry.get("fmt"), f"items[{index}].fmt")
    crc = _optional_bool(entry.get("crc"), f"items[{index}].crc")

    frame = None
    if frame_bytes is not None or rssi is not None or fmt is not None or crc is not None:
        frame = Frame(
            original=frame_bytes,
            frame_format=fmt,
            crc_included=crc,
            rssi=rssi,
        )

    return Item(
        index=index,
        original=frame_bytes,
        message_kind=MESSAGE_KIND_TELEGRAMS,
        msg_key=msg_key,
        msg_key_namespace=None,
        identifier_proven=False,
        proof_basis=None,
        source_time=source_time,
        frame=frame,
    )


def _require_hex16(value, field: str) -> str:
    if not isinstance(value, str) or _HEX16.fullmatch(value) is None:
        raise WireParseError(f"{field} must be 16 lowercase hex characters")
    return value


def _optional_rx_instance(value, field: str) -> str | None:
    """Pass through wire rx.instance text; do not normalize or hex16-reject.

    Blank / non-string present values follow validate() INVALID_TIME rules:
    non-string cannot be stored on SourceTime safely → WireParseError;
    blank string is kept and becomes blocking INVALID_TIME at validate/T2.
    """

    if value is None:
        return None
    if not isinstance(value, str):
        raise WireParseError(f"{field} must be a string when present")
    return value


def _require_uint32(value, field: str) -> int:
    return _require_uint(value, field, _UINT32_MAX)


def _optional_uint32(value, field: str) -> int | None:
    if value is None:
        return None
    return _require_uint32(value, field)


def _require_uint64(value, field: str) -> int:
    return _require_uint(value, field, _UINT64_MAX)


def _optional_uint64(value, field: str) -> int | None:
    if value is None:
        return None
    return _require_uint64(value, field)


def _require_uint(value, field: str, maximum: int) -> int:
    if isinstance(value, bool) or isinstance(value, float):
        raise WireParseError(f"{field} must be an integer")
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise WireParseError(f"{field} must be an integer")
        value = int(value)
    if not isinstance(value, int):
        raise WireParseError(f"{field} must be an integer")
    if value < 0 or value > maximum:
        raise WireParseError(f"{field} out of range")
    return value


def _optional_int(value, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float) or isinstance(value, Decimal):
        raise WireParseError(f"{field} must be an integer")
    if not isinstance(value, int):
        raise WireParseError(f"{field} must be an integer")
    return value


def _optional_bool(value, field: str) -> bool | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise WireParseError(f"{field} must be a boolean")
    return value


def _optional_nonblank_str(value, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value.strip() == "":
        raise WireParseError(f"{field} must be a non-blank string")
    return value


def _optional_hex_frame(value, field: str) -> bytes | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise WireParseError(f"{field} must be a hex string")
    if len(value) % 2 != 0:
        raise WireParseError(f"{field} must have an even number of hex digits")
    if _HEX_CHARS.fullmatch(value) is None:
        raise WireParseError(f"{field} must contain only ASCII hex characters")
    return bytes.fromhex(value)


def _require_utc_datetime(value, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise WireParseError(f"{field} must be an ISO-8601 UTC timestamp string")
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise WireParseError(f"{field} must be an ISO-8601 UTC timestamp") from exc
    if not _aware_datetime(parsed):
        raise WireParseError(f"{field} must be timezone-aware")
    if parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise WireParseError(f"{field} must be UTC")
    return parsed.astimezone(timezone.utc)


def _require_aware_as_utc(value, field: str) -> datetime:
    if not _aware_datetime(value):
        raise WireParseError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _aware_datetime(value) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None
    )
