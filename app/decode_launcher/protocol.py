"""sjv-decode/1 framing and request validation. JSONL is not logged."""

from __future__ import annotations

import json
import re
import struct

from decode_launcher import PROTOCOL
from decode_launcher.errors import (
    DECODE_FAILED,
    INVALID_DECODER_OUTPUT,
    PROTOCOL_INVALID,
    PROTOCOL_UNSUPPORTED,
    REQUEST_TOO_LARGE,
    LauncherError,
)

MAX_REQUEST_BYTES = 4096
MAX_RESPONSE_BYTES = 65536
MAX_STDOUT_BYTES = 65536
MAX_STDERR_BYTES = 8192
REQUEST_FIELDS = frozenset(("protocol", "request_id", "jsonl"))
JSONL_FIELDS = frozenset(("_", "telegram", "key", "driver", "format"))
ALLOWED_DRIVERS = frozenset(
    ("sontex868", "apator08", "apator162", "apator172", "apatorna1")
)
_HEX = re.compile(r"^[0-9A-Fa-f]+$")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_FORBIDDEN_REQUEST_FIELDS = frozenset(
    (
        "image",
        "image_id",
        "tag",
        "mode",
        "network",
        "mount",
        "user",
        "entrypoint",
        "command",
        "cmd",
        "environment",
        "env",
        "docker",
    )
)


def encode_frame(payload):
    if isinstance(payload, str):
        body = payload.encode("utf-8")
    else:
        body = payload
    if not isinstance(body, (bytes, bytearray)):
        raise LauncherError(PROTOCOL_INVALID)
    return struct.pack(">I", len(body)) + bytes(body)


def read_exact(conn, size, timeout_s):
    conn.settimeout(timeout_s)
    chunks = []
    remaining = size
    while remaining:
        try:
            chunk = conn.recv(remaining)
        except TimeoutError:
            raise LauncherError(PROTOCOL_INVALID) from None
        except OSError:
            raise LauncherError(PROTOCOL_INVALID) from None
        if not chunk:
            raise LauncherError(PROTOCOL_INVALID)
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_frame(conn, timeout_s, max_bytes, reject_extra=True):
    header = read_exact(conn, 4, timeout_s)
    (length,) = struct.unpack(">I", header)
    if length > max_bytes:
        raise LauncherError(REQUEST_TOO_LARGE)
    body = read_exact(conn, length, timeout_s)
    if not reject_extra:
        return body
    conn.settimeout(0.2)
    try:
        extra = conn.recv(1)
    except TimeoutError:
        extra = b""
    except OSError:
        extra = b""
    finally:
        conn.settimeout(timeout_s)
    if extra:
        raise LauncherError(PROTOCOL_INVALID)
    return body


def parse_request(body):
    try:
        text = body.decode("utf-8")
        payload = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise LauncherError(PROTOCOL_INVALID) from None
    if not isinstance(payload, dict):
        raise LauncherError(PROTOCOL_INVALID)
    if _FORBIDDEN_REQUEST_FIELDS.intersection(payload):
        raise LauncherError(PROTOCOL_INVALID)
    if set(payload) != REQUEST_FIELDS:
        raise LauncherError(PROTOCOL_INVALID)
    protocol = payload.get("protocol")
    if protocol != PROTOCOL:
        raise LauncherError(PROTOCOL_UNSUPPORTED)
    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
        raise LauncherError(PROTOCOL_INVALID)
    jsonl = payload.get("jsonl")
    if not isinstance(jsonl, str) or jsonl == "":
        raise LauncherError(PROTOCOL_INVALID)
    validate_jsonl(jsonl)
    return request_id, jsonl


def validate_jsonl(jsonl):
    if "\n" in jsonl.rstrip("\n") or jsonl.count("\n") > 1:
        raise LauncherError(PROTOCOL_INVALID)
    line = jsonl[:-1] if jsonl.endswith("\n") else jsonl
    if line == "":
        raise LauncherError(PROTOCOL_INVALID)
    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        raise LauncherError(PROTOCOL_INVALID) from None
    if not isinstance(payload, dict) or set(payload) != JSONL_FIELDS:
        raise LauncherError(PROTOCOL_INVALID)
    if payload.get("_") != "decode":
        raise LauncherError(PROTOCOL_INVALID)
    if payload.get("format") != "wmbus":
        raise LauncherError(PROTOCOL_INVALID)
    driver = payload.get("driver")
    if driver not in ALLOWED_DRIVERS:
        raise LauncherError(PROTOCOL_INVALID)
    for field in ("telegram", "key"):
        value = payload.get(field)
        if not isinstance(value, str) or not _HEX.fullmatch(value) or len(value) % 2:
            raise LauncherError(PROTOCOL_INVALID)


def build_response(
    request_id,
    status,
    code,
    verified_image_identity=None,
    decoder_stdout=None,
    decoder_returncode=None,
):
    payload = {
        "protocol": PROTOCOL,
        "request_id": request_id or "",
        "status": status,
        "code": code,
        "decoder_returncode": decoder_returncode,
    }
    if verified_image_identity is not None:
        payload["verified_image_identity"] = verified_image_identity
    if status == "ok":
        payload["decoder_stdout"] = decoder_stdout
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    if len(body) > MAX_RESPONSE_BYTES:
        payload = {
            "protocol": PROTOCOL,
            "request_id": request_id or "",
            "status": "error",
            "code": "decoder_output_too_large",
            "decoder_returncode": decoder_returncode,
        }
        if verified_image_identity is not None:
            payload["verified_image_identity"] = verified_image_identity
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    return body


def inspect_decoder_stdout(stdout):
    try:
        if not isinstance(stdout, str):
            raise LauncherError(INVALID_DECODER_OUTPUT)
        text = stdout.strip()
        if text == "":
            raise LauncherError(INVALID_DECODER_OUTPUT)
        payload = _load_object(text)
        if payload is None:
            last = ""
            for line in text.splitlines():
                if line.strip():
                    last = line.strip()
            payload = _load_object(last)
        if payload is None:
            raise LauncherError(INVALID_DECODER_OUTPUT)
        error = payload.get("error")
        if error not in (None, ""):
            raise LauncherError(DECODE_FAILED)
        return payload
    except LauncherError:
        raise
    except (TypeError, ValueError, AttributeError):
        raise LauncherError(INVALID_DECODER_OUTPUT) from None


def _load_object(text):
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict):
        return payload
    return None
