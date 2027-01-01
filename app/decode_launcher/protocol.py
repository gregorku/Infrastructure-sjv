"""sjv-decode/1 framing and request validation. JSONL is not logged."""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass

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
PREFLIGHT_REQUEST_FIELDS = frozenset(("protocol", "request_id", "op"))
OP_PREFLIGHT = "preflight"
OP_DECODE = "decode"
JSONL_FIELDS = frozenset(("_", "telegram", "key", "driver", "format"))
ALLOWED_DRIVERS = frozenset(
    ("sontex868", "apator08", "apator162", "apator172", "apatorna1")
)
@dataclass(frozen=True)
class ParsedRequest:
    request_id: str
    operation: str
    jsonl: str | None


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
    protocol = payload.get("protocol")
    if protocol != PROTOCOL:
        raise LauncherError(PROTOCOL_UNSUPPORTED)
    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
        raise LauncherError(PROTOCOL_INVALID)
    fields = set(payload)
    if fields == PREFLIGHT_REQUEST_FIELDS:
        if payload.get("op") != OP_PREFLIGHT:
            raise LauncherError(PROTOCOL_INVALID)
        return ParsedRequest(request_id, OP_PREFLIGHT, None)
    if fields != REQUEST_FIELDS:
        raise LauncherError(PROTOCOL_INVALID)
    jsonl = payload.get("jsonl")
    if not isinstance(jsonl, str) or jsonl == "":
        raise LauncherError(PROTOCOL_INVALID)
    validate_jsonl(jsonl)
    return ParsedRequest(request_id, OP_DECODE, jsonl)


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


def _safe_request_id(request_id):
    if isinstance(request_id, str):
        return request_id
    return ""


def _safe_code(code):
    if isinstance(code, str) and code != "":
        return code
    return PROTOCOL_INVALID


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
        "request_id": _safe_request_id(request_id),
        "status": status if isinstance(status, str) else "error",
        "code": _safe_code(code),
        "decoder_returncode": decoder_returncode
        if isinstance(decoder_returncode, int) and not isinstance(decoder_returncode, bool)
        else None,
    }
    if isinstance(verified_image_identity, str):
        payload["verified_image_identity"] = verified_image_identity
    if payload["status"] == "ok":
        if isinstance(decoder_stdout, str):
            payload["decoder_stdout"] = decoder_stdout
        else:
            payload["status"] = "error"
            payload["code"] = INVALID_DECODER_OUTPUT
            payload.pop("decoder_stdout", None)
    try:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    except (TypeError, ValueError):
        body = json.dumps(
            {
                "protocol": PROTOCOL,
                "request_id": _safe_request_id(request_id),
                "status": "error",
                "code": PROTOCOL_INVALID,
                "decoder_returncode": None,
            },
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    if len(body) > MAX_RESPONSE_BYTES:
        payload = {
            "protocol": PROTOCOL,
            "request_id": _safe_request_id(request_id),
            "status": "error",
            "code": "decoder_output_too_large",
            "decoder_returncode": payload.get("decoder_returncode"),
        }
        if isinstance(verified_image_identity, str):
            payload["verified_image_identity"] = verified_image_identity
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    return body


def build_preflight_response(
    request_id,
    status,
    code=None,
    verified_image_identity=None,
):
    """Preflight reply. Never includes JSONL, stdout or a decoder return code."""
    payload = {
        "protocol": PROTOCOL,
        "request_id": _safe_request_id(request_id),
        "status": status if isinstance(status, str) else "error",
    }
    if payload["status"] == "ok" and isinstance(verified_image_identity, str):
        payload["verified_image_identity"] = verified_image_identity
    elif payload["status"] != "ok":
        payload["status"] = "error"
        payload["code"] = _safe_code(code)
    else:
        payload["status"] = "error"
        payload["code"] = PROTOCOL_INVALID
    try:
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    except (TypeError, ValueError):
        return json.dumps(
            {
                "protocol": PROTOCOL,
                "request_id": "",
                "status": "error",
                "code": PROTOCOL_INVALID,
            },
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")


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
