"""Immutable content digest for ESP queue identity (R37 ``esp_queue_immutable_v1``).

The digest is recomputed from stored item fields. It is not a database column and
it is not ``ingest_receipts.content_hash``.
"""

from __future__ import annotations

import hashlib
import re
import struct

from sjv_ingest.contract import Item

_VERSION = b"esp_queue_immutable_v1"
_MQTT = b"mqtt"
_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_UINT32_MAX = 0xFFFFFFFF
_UINT64_MAX = 0xFFFFFFFFFFFFFFFF
_INT32_MIN = -0x80000000
_INT32_MAX = 0x7FFFFFFF


def esp_queue_immutable_v1(item: Item) -> bytes:
    """Return the 32-byte SHA-256 digest for one stored ESP queue item.

    Raises ``ValueError`` when any required field is missing or invalid.
    Does not normalize inputs.
    """

    if not isinstance(item, Item):
        raise ValueError("item must be an Item")

    msg_key = _require_nonempty_str("msg_key", item.msg_key)
    namespace = item.msg_key_namespace
    if namespace != "mqtt":
        raise ValueError("msg_key_namespace must be exactly 'mqtt'")

    original = _require_bytes("original", item.original)

    frame = item.frame
    if frame is None:
        frame_original = None
        frame_format = None
        crc_included = None
        rssi = None
    else:
        frame_original = frame.original
        frame_format = frame.frame_format
        crc_included = frame.crc_included
        rssi = frame.rssi

    if frame_original is not None:
        frame_original = _require_bytes("frame.original", frame_original)
    if frame_format is not None and not isinstance(frame_format, str):
        raise ValueError("frame_format must be str or None")
    crc_bytes = _crc_included_chunk(crc_included)
    rssi_bytes = _optional_int32("rssi", rssi)

    source_time = item.source_time
    if source_time is None:
        raise ValueError("source_time is required for esp_queue_immutable_v1")

    rx_instance_id = _require_rx_instance_id(source_time.rx_instance_id)
    rx_boot = _require_uint32("rx_boot", source_time.rx_boot)
    rx_uptime_ms = _require_uint64("rx_uptime_ms", source_time.rx_uptime_ms)
    device_rx = _optional_uint64("device_rx_unix_ms", source_time.device_rx_unix_ms)

    payload = b"".join(
        (
            _chunk(_VERSION),
            _chunk(msg_key.encode("utf-8")),
            _chunk(_MQTT),
            _chunk(original),
            _chunk(b"" if frame_original is None else frame_original),
            _chunk(b"" if frame_format is None else frame_format.encode("utf-8")),
            _chunk(crc_bytes),
            _chunk(rssi_bytes),
            _chunk(rx_instance_id.encode("utf-8")),
            _chunk(struct.pack(">I", rx_boot)),
            _chunk(struct.pack(">Q", rx_uptime_ms)),
            _chunk(b"" if device_rx is None else struct.pack(">Q", device_rx)),
        )
    )
    return hashlib.sha256(payload).digest()


def _chunk(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _require_nonempty_str(name: str, value) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{name} must be a non-empty str")
    return value


def _require_bytes(name: str, value) -> bytes:
    if not isinstance(value, bytes):
        raise ValueError(f"{name} must be bytes")
    return value


def _require_rx_instance_id(value) -> str:
    if not isinstance(value, str):
        raise ValueError("rx_instance_id must be a str of 16 lowercase hex characters")
    if _HEX16.fullmatch(value) is None:
        raise ValueError("rx_instance_id must be exactly 16 lowercase hex characters")
    return value


def _require_uint32(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int in 0..2^32-1")
    if value < 0 or value > _UINT32_MAX:
        raise ValueError(f"{name} must be an int in 0..2^32-1")
    return value


def _require_uint64(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int in 0..2^64-1")
    if value < 0 or value > _UINT64_MAX:
        raise ValueError(f"{name} must be an int in 0..2^64-1")
    return value


def _optional_uint64(name: str, value) -> int | None:
    if value is None:
        return None
    return _require_uint64(name, value)


def _optional_int32(name: str, value) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int in int32 range or None")
    if value < _INT32_MIN or value > _INT32_MAX:
        raise ValueError(f"{name} must be an int in int32 range or None")
    return struct.pack(">i", value)


def _crc_included_chunk(value) -> bytes:
    if value is None:
        return b""
    if value is True:
        return b"\x01"
    if value is False:
        return b"\x00"
    raise ValueError("crc_included must be bool or None")
