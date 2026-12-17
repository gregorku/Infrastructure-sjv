"""Wireless M-Bus DLL header helpers (EN 13757 / OMS).

Extracts manufacturer (M-field) and meter ID (A-field ID) from the cleartext
DLL header. Does not decrypt application data and does not modify frame bytes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WmbusDllIdentity:
    """Identity fields available without decryption."""

    manufacturer_code: str
    wmbus_id: str


def encode_manufacturer_code(code: str) -> bytes:
    """Encode a 3-letter EN 13757 manufacturer code to little-endian M-field."""

    if not isinstance(code, str) or len(code) != 3 or not code.isalpha():
        raise ValueError("manufacturer code must be exactly 3 letters")
    upper = code.upper()
    c1, c2, c3 = (ord(ch) for ch in upper)
    if not (65 <= c1 <= 90 and 65 <= c2 <= 90 and 65 <= c3 <= 90):
        raise ValueError("manufacturer code must be A-Z")
    man_id = (c1 - 64) * 1024 + (c2 - 64) * 32 + (c3 - 64)
    return bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))


def decode_manufacturer_id(man_id: int) -> str | None:
    """Decode 16-bit M-field value to 3-letter code, or None if invalid.

    EN 13757: bit 15 marks hard (0) vs soft (1) addressing. The manufacturer
    FLAG ID is always taken from the lower 15 bits (``man_id & 0x7FFF``).
    Soft vs hard does not change the stored ``manufacturer_code`` string.
    """

    if not isinstance(man_id, int) or isinstance(man_id, bool):
        return None
    if man_id < 0 or man_id > 0xFFFF:
        return None
    # Strip soft-address flag; letters live in 15 LSB only.
    man_id &= 0x7FFF
    c1 = (man_id // 1024) + 64
    c2 = ((man_id // 32) % 32) + 64
    c3 = (man_id % 32) + 64
    if not (65 <= c1 <= 90 and 65 <= c2 <= 90 and 65 <= c3 <= 90):
        return None
    return chr(c1) + chr(c2) + chr(c3)


def decode_manufacturer_field(m_bytes: bytes) -> str | None:
    """Decode little-endian 2-byte M-field to manufacturer code (15 LSB)."""

    if not isinstance(m_bytes, (bytes, bytearray)) or len(m_bytes) != 2:
        return None
    man_id = m_bytes[0] | (m_bytes[1] << 8)
    return decode_manufacturer_id(man_id)


def extract_wmbus_dll_identity(frame: bytes | None) -> WmbusDllIdentity | None:
    """Read manufacturer + 4-byte ID from DLL header (L C M M ID0..ID3 …).

    Requires at least 8 header bytes. Returns None when the frame is too short
    or the M-field does not decode to a valid A–Z manufacturer code.
    """

    if frame is None or len(frame) < 8:
        return None
    code = decode_manufacturer_field(frame[2:4])
    if code is None:
        return None
    return WmbusDllIdentity(manufacturer_code=code, wmbus_id=frame[4:8].hex())
