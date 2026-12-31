"""Fixture builders for persist tests. Not a CRC verification oracle.

CRC unit tests must not take expected CRC bytes from this module or from
``sjv_ingest.wmbus_crc``. Persist helpers only assemble frames that already
follow the independently checked EN 13757-4 CRC layout.
"""

from __future__ import annotations


def crc16_en13757_ref(data: bytes) -> int:
    """MSB-first CRC-16, poly 0x3D65, init 0x0000, final XOR 0xFFFF."""
    crc = 0x0000
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x3D65) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc ^ 0xFFFF


def crc_bytes_be(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF))


def append_crc_be(data: bytes) -> bytes:
    return data + crc_bytes_be(crc16_en13757_ref(data))


def format_b_frame_with_crc(data_including_l: bytes) -> bytes:
    """Append one Format B CRC covering the whole short frame including L."""
    return append_crc_be(data_including_l)


def format_a_frame_with_crc(canonical: bytes) -> bytes:
    """Insert Format A CRC blocks: first 10 data bytes, then up to 16."""
    if len(canonical) < 10:
        raise ValueError("canonical Format A body must contain the first 10 data bytes")
    out = bytearray()
    pos = 0
    first = True
    while pos < len(canonical):
        size = 10 if first else min(16, len(canonical) - pos)
        block = canonical[pos : pos + size]
        out.extend(append_crc_be(block))
        pos += size
        first = False
    return bytes(out)
