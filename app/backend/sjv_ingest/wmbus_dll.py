"""Wireless M-Bus DLL header helpers (EN 13757 / OMS).

Extracts manufacturer (M-field) and meter ID (A-field ID) from the cleartext
DLL header. Does not decrypt application data and does not modify frame bytes.

The received A-field ID is four bytes at ``frame[4:8]``. Database
``wmbus_id`` and ``meter_key`` use the same four bytes in reverse order.
"""

from __future__ import annotations

from dataclasses import dataclass

METER_KEY_LENGTH = 6
_M_FIELD_LENGTH = 2
_A_FIELD_ID_LENGTH = 4
_SOFT_ADDRESS_MASK = 0x7FFF


@dataclass(frozen=True)
class WmbusDllIdentity:
    """Identity fields available without decryption."""

    manufacturer_code: str
    wmbus_id: str


def canonical_a_field_id_bytes(
    a_field_id: bytes | bytearray | None,
) -> bytes | None:
    """Return the four A-field ID bytes in canonical DB order, or None.

    Wire order is the received sequence ``frame[4:8]``. Canonical order is
    that sequence reversed. Example: wire ``70 68 78 04`` → ``04 78 68 70``.
    """

    if (
        not isinstance(a_field_id, (bytes, bytearray))
        or len(a_field_id) != _A_FIELD_ID_LENGTH
    ):
        return None
    return bytes(a_field_id)[::-1]


def canonical_wmbus_id_from_a_field(
    a_field_id: bytes | bytearray | None,
) -> str | None:
    """Return the 8-character lowercase hex canonical ``wmbus_id``, or None."""

    ident = canonical_a_field_id_bytes(a_field_id)
    if ident is None:
        return None
    return ident.hex()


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


def normalize_m_field(m_bytes: bytes | bytearray | None) -> bytes | None:
    """Return the hard-address 2-byte M-field used by radio identity.

    EN 13757 bit 15 marks soft addressing. Manufacturer decoding already
    ignores that bit (``man_id & 0x7FFF``). The stored M-field of
    ``meter_key`` uses the same 15-bit FLAG ID, little-endian.
    """

    if not isinstance(m_bytes, (bytes, bytearray)) or len(m_bytes) != _M_FIELD_LENGTH:
        return None
    if decode_manufacturer_field(m_bytes) is None:
        return None
    man_id = (m_bytes[0] | (m_bytes[1] << 8)) & _SOFT_ADDRESS_MASK
    return bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))


def build_meter_key(
    m_field: bytes | bytearray | None,
    a_field_id: bytes | bytearray | None,
) -> bytes | None:
    """Return ``normalized M-field (2 B) + canonical A-field ID (4 B)``, or None.

    ``a_field_id`` must already be in canonical DB order (reverse of wire
    ``frame[4:8]``).
    """

    normalized = normalize_m_field(m_field)
    if normalized is None:
        return None
    if (
        not isinstance(a_field_id, (bytes, bytearray))
        or len(a_field_id) != _A_FIELD_ID_LENGTH
    ):
        return None
    key = normalized + bytes(a_field_id)
    if len(key) != METER_KEY_LENGTH:
        return None
    return key


def meter_key_from_manufacturer(manufacturer_code: str, wmbus_id: str) -> bytes:
    """Build the 6-byte radio identity from a manufacturer code and canonical ID.

    ``wmbus_id`` is the database text form: 8 hex characters of the canonical
    A-field ID, not the received wire order.
    """

    manufacturer = encode_manufacturer_code(manufacturer_code)
    if not isinstance(wmbus_id, str) or len(wmbus_id) != 8:
        raise ValueError("wmbus id must be exactly 8 hex characters")
    try:
        ident = bytes.fromhex(wmbus_id)
    except ValueError:
        raise ValueError("wmbus id must be exactly 8 hex characters") from None
    key = build_meter_key(manufacturer, ident)
    if key is None:
        raise ValueError("radio identity is not usable")
    return key


def meter_key_from_frame(frame: bytes | None) -> bytes | None:
    """Build the 6-byte radio identity from a DLL header, or None.

    The A-field ID is converted to the same canonical order used by
    ``extract_wmbus_dll_identity`` and ``meters.wmbus_id``.
    """

    if frame is None or len(frame) < 8:
        return None
    ident = canonical_a_field_id_bytes(frame[4:8])
    if ident is None:
        return None
    return build_meter_key(frame[2:4], ident)


def extract_wmbus_dll_identity(frame: bytes | None) -> WmbusDllIdentity | None:
    """Read manufacturer + canonical 4-byte ID from DLL header.

    Requires at least 8 header bytes. Manufacturer is decoded from
    ``frame[2:4]``. ``wmbus_id`` is ``frame[4:8]`` reversed and written as
    8 lowercase hex characters. Returns None when the frame is too short
    or the M-field does not decode to a valid A–Z manufacturer code.
    """

    if frame is None or len(frame) < 8:
        return None
    code = decode_manufacturer_field(frame[2:4])
    if code is None:
        return None
    wmbus_id = canonical_wmbus_id_from_a_field(frame[4:8])
    if wmbus_id is None:
        return None
    return WmbusDllIdentity(manufacturer_code=code, wmbus_id=wmbus_id)
