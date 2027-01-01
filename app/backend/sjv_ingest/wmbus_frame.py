"""Canonical Wireless M-Bus frame after a successful CRC check.

Original received bytes stay unchanged. Canonical form strips CRC blocks and
recomputes the L-field. This is not a new wire format.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sjv_ingest.wmbus_crc import link_frame_format, may_create_raw_telegram
from sjv_ingest.wmbus_dll import extract_wmbus_dll_identity, meter_key_from_frame

NORMALIZER_VERSION = "wmbus-canonical-v2"
_LONG_HEADER_CI = frozenset({0x72, 0x5B, 0x7C})
_FORMAT_A_FIRST_DATA = 10
_FORMAT_A_NEXT_DATA = 16
_FORMAT_B_SINGLE_CRC_MAX = 128


@dataclass(frozen=True)
class CanonicalTelegram:
    original_frame: bytes
    canonical_frame: bytes
    frame_hash: bytes
    meter_key: bytes
    access_number: int
    ci_field: int | None
    frame_format: str
    manufacturer_code: str
    wmbus_id: str


def canonicalize_crc_valid_frame(
    frame: bytes | None,
    *,
    frame_format: str | None,
    crc_included: bool | None,
    meter_key: bytes | None = None,
) -> CanonicalTelegram | None:
    """Return canonical telegram fields, or None when CRC/identity is unusable."""

    if not may_create_raw_telegram(
        frame, frame_format=frame_format, crc_included=crc_included
    ):
        return None
    if frame is None or frame_format is None:
        return None
    identity = extract_wmbus_dll_identity(frame)
    if identity is None:
        return None
    fmt = link_frame_format(frame_format)
    if fmt is None:
        return None
    canonical = _strip_crc(frame, fmt)
    if canonical is None or len(canonical) < 10:
        return None
    ci_field = canonical[10] if len(canonical) > 10 else None
    access_number = access_number_from_canonical_frame(canonical)
    if meter_key:
        resolved_key = meter_key
    else:
        resolved_key = meter_key_from_frame(canonical)
        if resolved_key is None:
            return None
    return CanonicalTelegram(
        original_frame=frame,
        canonical_frame=canonical,
        frame_hash=hashlib.sha256(canonical).digest(),
        meter_key=bytes(resolved_key),
        access_number=access_number,
        ci_field=None if ci_field is None else int(ci_field),
        frame_format=fmt,
        manufacturer_code=identity.manufacturer_code,
        wmbus_id=identity.wmbus_id,
    )


def _strip_crc(frame: bytes, frame_format: str) -> bytes | None:
    if frame_format == "B":
        return _strip_format_b(frame)
    if frame_format != "A":
        return None
    chunks: list[bytes] = []
    pos = 0
    length = len(frame)
    first = True
    while pos < length:
        remaining = length - pos
        if remaining <= 2:
            return None
        max_data = _FORMAT_A_FIRST_DATA if first else _FORMAT_A_NEXT_DATA
        if first and remaining < max_data + 2:
            return None
        block_data_len = max_data if remaining > max_data + 2 else remaining - 2
        if block_data_len <= 0 or (first and block_data_len != _FORMAT_A_FIRST_DATA):
            return None
        chunks.append(frame[pos : pos + block_data_len])
        pos += block_data_len + 2
        first = False
    body = bytearray(b"".join(chunks))
    if not body:
        return None
    body[0] = len(body) - 1
    return bytes(body)


def _strip_format_b(frame: bytes) -> bytes | None:
    length = len(frame)
    if length < 12 or length > _FORMAT_B_SINGLE_CRC_MAX:
        return None
    body = bytearray(frame[:-2])
    if not body:
        return None
    body[0] = len(body) - 1
    return bytes(body)


def access_number_from_canonical_frame(canonical: bytes | None) -> int:
    """Return ACC from a stored canonical frame, or -1 when it is absent.

    Offsets are the same ones used at ingest: CI is ``canonical[10]``.
    Long TPL headers ``0x72``, ``0x5B`` and ``0x7C`` keep ACC at
    ``canonical[15]``. Other CI values keep ACC at ``canonical[11]``.
    """
    if not isinstance(canonical, (bytes, bytearray)) or len(canonical) < 11:
        return -1
    frame = bytes(canonical)
    ci_field = frame[10] if len(frame) > 10 else None
    return _access_number(frame, ci_field)


def _access_number(canonical: bytes, ci_field: int | None) -> int:
    if ci_field is None:
        return -1
    if ci_field in _LONG_HEADER_CI:
        if len(canonical) > 15:
            return canonical[15]
        return -1
    if len(canonical) > 11:
        return canonical[11]
    return -1
