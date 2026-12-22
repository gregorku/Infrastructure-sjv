"""Radio identity, nameplate serial and meter_key checks for registration."""

from __future__ import annotations

import re

from sjv_ingest.wmbus_dll import encode_manufacturer_code
from sjv_registry.errors import RegistryError

MEDIA = frozenset({"cold_water", "hot_water", "heat", "heat_cost_allocator"})
STATUSES = frozenset({"active", "retired"})
_WMBUS_ID = re.compile(r"^[0-9a-fA-F]{8}$")
_METER_KEY_LENGTH = 8


def normalize_manufacturer_code(value):
    if not isinstance(value, str):
        raise RegistryError("invalid_manufacturer_code")
    code = value.strip().upper()
    try:
        encode_manufacturer_code(code)
    except ValueError:
        raise RegistryError("invalid_manufacturer_code") from None
    return code


def normalize_wmbus_id(value):
    if not isinstance(value, str) or _WMBUS_ID.fullmatch(value) is None:
        raise RegistryError("invalid_wmbus_id")
    return value.lower()


def normalize_nameplate_serial(value):
    if not isinstance(value, str):
        raise RegistryError("invalid_nameplate_serial")
    serial = value.strip()
    if serial == "":
        raise RegistryError("invalid_nameplate_serial")
    return serial


def normalize_medium(value):
    if not isinstance(value, str) or value not in MEDIA:
        raise RegistryError("invalid_medium")
    return value


def normalize_status(value):
    if not isinstance(value, str) or value not in STATUSES:
        raise RegistryError("invalid_status")
    return value


def normalize_optional_text(value, code):
    if value is None:
        return None
    if not isinstance(value, str):
        raise RegistryError(code)
    text = value.strip()
    return text or None


def normalize_uint8(value, code):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 255:
        raise RegistryError(code)
    return value


def derive_meter_key(manufacturer_code, wmbus_id, wmbus_version, wmbus_type):
    """Return the 8-byte M-field + A-field key used by meters.meter_key."""
    if wmbus_version is None or wmbus_type is None:
        raise RegistryError("meter_key_required")
    manufacturer = encode_manufacturer_code(manufacturer_code)
    ident = bytes.fromhex(wmbus_id)
    return manufacturer + ident + bytes((wmbus_version, wmbus_type))


def normalize_meter_key(value):
    if value is None:
        return None
    if not isinstance(value, (bytes, bytearray)) or len(value) != _METER_KEY_LENGTH:
        raise RegistryError("invalid_meter_key")
    return bytes(value)


def resolve_meter_key(
    manufacturer_code,
    wmbus_id,
    wmbus_version,
    wmbus_type,
    meter_key,
):
    supplied = normalize_meter_key(meter_key)
    if wmbus_version is not None and wmbus_type is not None:
        derived = derive_meter_key(
            manufacturer_code, wmbus_id, wmbus_version, wmbus_type
        )
        if supplied is not None and supplied != derived:
            raise RegistryError("meter_key_mismatch")
        return derived
    if supplied is None:
        raise RegistryError("meter_key_required")
    return supplied
