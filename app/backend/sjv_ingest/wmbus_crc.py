"""Authoritative Wireless M-Bus CRC check before raw_telegrams / decode.

Preserves original frame bytes for storage decisions elsewhere. This module
only verifies and reports; it does not invent a new wire format.
CRC-16 per EN 13757-4: poly 0x3D65, init 0x0000, final XOR 0xFFFF,
MSB-first with left shift. CRC bytes on the wire are big-endian.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

_POLY = 0x3D65
_FORMAT_A_FIRST_DATA = 10
_FORMAT_A_NEXT_DATA = 16
_FORMAT_B_SINGLE_CRC_MAX = 128


class CrcVerdict(str, Enum):
    OK = "ok"
    FAIL = "fail"
    SKIP_NO_CRC_MARK = "skip_no_crc_mark"
    UNSUPPORTED_FORMAT = "unsupported_format"
    FRAME_TOO_SHORT = "frame_too_short"


@dataclass(frozen=True)
class CrcCheckResult:
    verdict: CrcVerdict

    @property
    def ok_for_raw_telegram(self) -> bool:
        """Only OK frames may become raw_telegrams / readings."""
        return self.verdict is CrcVerdict.OK


def crc16_en13757(data: bytes) -> int:
    """CRC-16 used by Wireless M-Bus (EN 13757-4)."""
    crc = 0x0000
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ _POLY) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc ^ 0xFFFF


def _crc_bytes_be(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF))


def _crc_matches(data: bytes, stored: bytes) -> bool:
    return len(stored) == 2 and stored == _crc_bytes_be(crc16_en13757(data))


def link_frame_format(frame_format: str | None) -> str | None:
    """Map a wire ``fmt`` onto the link-layer CRC format.

    ``T1`` is a radio mode whose telegrams use link format A. ``A`` and ``B``
    pass through. Unknown values stay unsupported; they are not treated as A.
    """
    if not frame_format:
        return None
    fmt = frame_format.upper()
    if fmt == "T1":
        return "A"
    if fmt in {"A", "B"}:
        return fmt
    return None


def verify_wmbus_crc(
    frame: bytes | None,
    *,
    frame_format: str | None,
    crc_included: bool | None,
) -> CrcCheckResult:
    """Verify CRC blocks when ``crc_included`` is true.

    ``crc_included is False`` → not OK for raw (server requires CRC on ESP path
    when docs say original telegram includes CRC). ``None`` treated as missing.
    """
    if frame is None or len(frame) < 3:
        return CrcCheckResult(CrcVerdict.FRAME_TOO_SHORT)
    if crc_included is not True:
        return CrcCheckResult(CrcVerdict.SKIP_NO_CRC_MARK)

    fmt = link_frame_format(frame_format)
    if fmt == "A":
        return _verify_format_a(frame)
    if fmt == "B":
        return _verify_format_b(frame)
    return CrcCheckResult(CrcVerdict.UNSUPPORTED_FORMAT)


def _verify_format_a(frame: bytes) -> CrcCheckResult:
    """Format A: first block 10 data + 2 CRC, later blocks up to 16 data + 2 CRC."""
    if len(frame) < _FORMAT_A_FIRST_DATA + 2:
        return CrcCheckResult(CrcVerdict.FRAME_TOO_SHORT)
    pos = 0
    length = len(frame)
    first = True
    while pos < length:
        remaining = length - pos
        if remaining <= 2:
            return CrcCheckResult(CrcVerdict.FAIL)
        max_data = _FORMAT_A_FIRST_DATA if first else _FORMAT_A_NEXT_DATA
        if first and remaining < max_data + 2:
            return CrcCheckResult(CrcVerdict.FAIL)
        block_data_len = max_data if remaining > max_data + 2 else remaining - 2
        if block_data_len <= 0 or (first and block_data_len != _FORMAT_A_FIRST_DATA):
            return CrcCheckResult(CrcVerdict.FAIL)
        data = frame[pos : pos + block_data_len]
        stored = frame[pos + block_data_len : pos + block_data_len + 2]
        if not _crc_matches(data, stored):
            return CrcCheckResult(CrcVerdict.FAIL)
        pos += block_data_len + 2
        first = False
    return CrcCheckResult(CrcVerdict.OK)


def _verify_format_b(frame: bytes) -> CrcCheckResult:
    """Short Format B: one CRC over the frame including the L-field.

    Only frames up to 128 bytes are accepted. Longer Format B frames stay
    fail-closed until the long-frame CRC split is independently verified.
    """
    length = len(frame)
    if length < 12:
        return CrcCheckResult(CrcVerdict.FRAME_TOO_SHORT)
    if length > _FORMAT_B_SINGLE_CRC_MAX:
        return CrcCheckResult(CrcVerdict.FAIL)
    if not _crc_matches(frame[:-2], frame[-2:]):
        return CrcCheckResult(CrcVerdict.FAIL)
    return CrcCheckResult(CrcVerdict.OK)


def may_create_raw_telegram(
    frame: bytes | None,
    *,
    frame_format: str | None,
    crc_included: bool | None,
) -> bool:
    """Gate used before INSERT into ``raw_telegrams`` / decode / readings."""
    return verify_wmbus_crc(
        frame, frame_format=frame_format, crc_included=crc_included
    ).ok_for_raw_telegram
