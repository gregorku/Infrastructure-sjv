"""Validate decoder JSON. Error text never includes the AES key.

This module inspects decoder output and meter identity. It does not
accept an AES key and it does not invoke a decoder.
"""

from __future__ import annotations

import json

from sjv_decode.errors import DecodeError


def parse_decoder_json(stdout):
    """Return one JSON object from decoder stdout, or fail closed."""
    if not isinstance(stdout, str):
        raise DecodeError("invalid_decoder_output")
    text = stdout.strip()
    if text == "":
        raise DecodeError("invalid_decoder_output")
    payload = _load_json_object(text)
    if payload is None:
        last = ""
        for line in text.splitlines():
            if line.strip():
                last = line.strip()
        payload = _load_json_object(last)
    if payload is None:
        raise DecodeError("invalid_decoder_output")
    error = payload.get("error")
    if error not in (None, ""):
        raise DecodeError("decode_failed")
    return payload


def require_decoded_identity(payload, meter):
    decoded_driver = payload.get("driver")
    decoded_id = payload.get("id")
    if not isinstance(decoded_driver, str) or decoded_driver.strip() == "":
        raise DecodeError("identity_mismatch")
    if not isinstance(decoded_id, str) or decoded_id.strip() == "":
        raise DecodeError("identity_mismatch")
    if decoded_driver.strip() != meter["driver"]:
        raise DecodeError("identity_mismatch")
    if decoded_id.strip().lower() != meter["wmbus_id"].strip().lower():
        raise DecodeError("identity_mismatch")


def warning_text(payload):
    warning = payload.get("warning")
    if warning in (None, ""):
        return None
    if isinstance(warning, str):
        return warning
    return "incomplete_decode"


def interpret_decoder_output(returncode, stdout, meter):
    """Validate one decoder run. Does not receive or forward an AES key."""
    if returncode != 0:
        raise DecodeError("decoder_failed")
    payload = parse_decoder_json(stdout)
    require_decoded_identity(payload, meter)
    warning = warning_text(payload)
    return payload, warning, warning is None


def _load_json_object(text):
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload
