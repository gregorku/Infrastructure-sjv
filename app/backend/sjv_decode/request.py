"""Build one wmbusmeters 3.1.1 stdin:jsonl decode request.

JSONL construction that includes an AES key is an internal detail of the
decode layer. It is not a public package export. Callers of the public
API must not obtain JSONL containing an arbitrarily supplied AES key.

The pinned 3.1.1 handler accepts ``_``, ``telegram``, ``key``, ``driver``
and ``format``. ``command_handler.cc`` of commit
``80ea82184569412d53060037ed8e9bd3af1b6b05`` treats ``format`` ``wmbus`` as
Wireless M-Bus and ``mbus`` as wired M-Bus. SJV telegrams are Wireless
M-Bus, so the request uses ``wmbus``. The handler does not read
``stateless``. That field is omitted.
"""

from __future__ import annotations

import json
import re

from sjv_decode.errors import DecodeError
from sjv_keys.meter_key import METER_KEY_LENGTHS

_HEX_TELEGRAM = re.compile(r"^[0-9A-Fa-f]+$")
_DRIVER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
SONTEX_DRIVER = "sontex868"
# Water drivers present in pinned wmbusmeters 3.1.1. The project schema
# does not constrain meters.driver, and the 97-meter import fixture has
# no driver column. Production meters.driver values were not queried.
APATOR_WATER_DRIVERS = frozenset(
    {
        "apator08",
        "apator162",
        "apator172",
        "apatorna1",
    }
)
JSONL_FRAME_FORMAT = "wmbus"


def telegram_family(driver):
    """Return sontex or apator. Unknown drivers fail closed."""
    if not isinstance(driver, str) or driver.strip() == "":
        raise DecodeError("invalid_driver")
    name = driver.strip()
    if name == SONTEX_DRIVER:
        return "sontex"
    if name in APATOR_WATER_DRIVERS:
        return "apator"
    raise DecodeError("unknown_driver")


def _build_decode_request(telegram_hex, meter_key, driver):
    """Return one JSONL line. The AES key is only in that line, as hex.

    This helper is internal. The public package API does not export it.
    """
    if not isinstance(telegram_hex, str) or not _HEX_TELEGRAM.fullmatch(telegram_hex):
        raise DecodeError("invalid_telegram")
    if len(telegram_hex) % 2 != 0:
        raise DecodeError("invalid_telegram")
    if not isinstance(meter_key, (bytes, bytearray)) or len(meter_key) not in METER_KEY_LENGTHS:
        raise DecodeError("invalid_meter_key")
    if not isinstance(driver, str) or not _DRIVER_NAME.fullmatch(driver):
        raise DecodeError("invalid_driver")
    telegram_family(driver)
    payload = {
        "_": "decode",
        "telegram": telegram_hex.upper(),
        "key": bytes(meter_key).hex().upper(),
        "driver": driver,
        "format": JSONL_FRAME_FORMAT,
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True) + "\n"
