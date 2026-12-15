"""Authoritative Wireless M-Bus CRC check before raw_telegrams / decode.

Preserves original frame bytes for storage decisions elsewhere. This module
only verifies and reports; it does not invent a new wire format.
CRC-16 per EN 13757-4 (poly 0x3D65, init 0, xor 0xFFFF, refin/refout).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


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
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0x3D65
            else:
                crc >>= 1
    return crc ^ 0xFFFF


def _crc_bytes_le(value: int) -> bytes:
    return bytes((value & 0xFF, (value >> 8) & 0xFF))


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

    fmt = (frame_format or "").upper()
    if fmt == "A":
        return _verify_format_a(frame)
    if fmt == "B":
        return _verify_format_b(frame)
    return CrcCheckResult(CrcVerdict.UNSUPPORTED_FORMAT)


def _verify_format_a(frame: bytes) -> CrcCheckResult:
    """Format A: CRC-16 after each 16-byte block (last block may be shorter)."""
    if len(frame) < 10:
        return CrcCheckResult(CrcVerdict.FRAME_TOO_SHORT)
    pos = 0
    length = len(frame)
    while pos < length:
        remaining = length - pos
        if remaining <= 2:
            return CrcCheckResult(CrcVerdict.FAIL)
        block_data_len = min(16, remaining - 2)
        if block_data_len <= 0:
            return CrcCheckResult(CrcVerdict.FAIL)
        data = frame[pos : pos + block_data_len]
        stored = frame[pos + block_data_len : pos + block_data_len + 2]
        if len(stored) != 2:
            return CrcCheckResult(CrcVerdict.FAIL)
        if stored != _crc_bytes_le(crc16_en13757(data)):
            return CrcCheckResult(CrcVerdict.FAIL)
        pos += block_data_len + 2
    return CrcCheckResult(CrcVerdict.OK)


def _verify_format_b(frame: bytes) -> CrcCheckResult:
    """Format B: one CRC-16 over bytes from C-field through last data byte."""
    if len(frame) < 4:
        return CrcCheckResult(CrcVerdict.FRAME_TOO_SHORT)
    data, stored = frame[:-2], frame[-2:]
    # Cover from C field (index 1) through end of data (exclude L at 0).
    if len(data) < 2:
        return CrcCheckResult(CrcVerdict.FRAME_TOO_SHORT)
    calc = crc16_en13757(data[1:])
    if stored != _crc_bytes_le(calc):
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
