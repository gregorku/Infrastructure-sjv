"""Load optional meter AES keys from a restricted file. Never log key bytes."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from sjv_keys.meter_key import METER_KEY_LENGTHS
from sjv_meter_import.errors import ImportError
from sjv_registry.errors import RegistryError
from sjv_registry.identity import normalize_wmbus_id

_ZERO_KEYS = frozenset({bytes(length) for length in METER_KEY_LENGTHS})


def _fail(code, detail):
    raise ImportError(code, detail)


def _read_restricted_file(path):
    target = Path(path)
    try:
        fd = os.open(
            str(target),
            os.O_RDONLY | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0),
        )
    except FileNotFoundError:
        _fail("aes_keys_missing", "AES key file is missing")
    except OSError:
        _fail("aes_keys_not_file", "AES key file cannot be opened")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            _fail("aes_keys_not_file", "AES key file must be a regular file")
        if info.st_mode & 0o777 not in (0o600, 0o400):
            _fail("aes_keys_permissions", "AES key file mode must be 600 or 400")
        chunks = []
        while True:
            piece = os.read(fd, 65536)
            if not piece:
                break
            chunks.append(piece)
            if sum(len(item) for item in chunks) > 1024 * 1024:
                _fail("aes_keys_invalid", "AES key file is too large")
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        _fail("aes_keys_invalid", "AES key file must be UTF-8 JSON")


def _parse_key_hex(value):
    if not isinstance(value, str):
        _fail("invalid_aes_key", "AES key must be hex text")
    text = value.strip()
    if text == "" or len(text) % 2 != 0:
        _fail("invalid_aes_key", "AES key must be hex text")
    try:
        key = bytes.fromhex(text)
    except ValueError:
        _fail("invalid_aes_key", "AES key must be hex text")
    if len(key) not in METER_KEY_LENGTHS:
        _fail("invalid_aes_key", "AES key length must be 16 or 32 bytes")
    return key


def load_aes_keys(path, *, allow_zero_aes_key=False):
    """Return ``{wmbus_id: key_bytes}``. The returned mapping is never logged."""

    if path is None:
        return {}
    text = _read_restricted_file(path)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        _fail("aes_keys_invalid", "AES key file JSON cannot be read")
    if not isinstance(payload, dict) or set(payload) != {"keys"}:
        _fail("aes_keys_invalid", "AES key file must contain only keys")
    rows = payload["keys"]
    if not isinstance(rows, list):
        _fail("aes_keys_invalid", "AES keys must be a list")
    loaded = {}
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or set(row) != {"wmbus_id", "aes_key_hex"}:
            _fail("aes_keys_invalid", f"AES key row {index} is invalid")
        try:
            wmbus_id = normalize_wmbus_id(row["wmbus_id"])
        except RegistryError:
            _fail("invalid_wmbus_id", f"AES key row {index} wmbus_id is invalid")
        if wmbus_id in loaded:
            _fail("duplicate_wmbus_id", f"AES key file repeats {wmbus_id}")
        key = _parse_key_hex(row["aes_key_hex"])
        if key in _ZERO_KEYS and not allow_zero_aes_key:
            _fail(
                "zero_aes_key_unconfirmed",
                "all-zero AES key requires --allow-zero-aes-key",
            )
        loaded[wmbus_id] = key
    return loaded


def aes_key_for(record, keys):
    """Return the key for one meter, or None when the file has no entry."""

    return keys.get(record["wmbus_id"])
