"""Canonical ESP queue ``msg_key`` (R37 §1).

Format: ``<instance_id>-<boot_counter>-<seq>``.

- ``instance_id``: exactly 16 lowercase hex characters ``[0-9a-f]``
- ``boot_counter`` / ``seq``: decimal uint32 with no redundant leading zeros
  (sole exception: the digit ``0``)

This module parses and validates only. It never normalizes or rewrites the key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_ASCII_DIGITS = re.compile(r"^[0-9]+$")
_UINT32_MAX = 0xFFFFFFFF


@dataclass(frozen=True)
class EspQueueMsgKey:
    """Parsed components of a canonical ESP queue ``msg_key``."""

    instance_id: str
    boot_counter: int
    seq: int
    text: str


def parse_esp_queue_msg_key(msg_key: object) -> EspQueueMsgKey:
    """Parse and validate a canonical ESP queue ``msg_key``.

    Returns the components and the original ``text`` unchanged.
    Raises ``ValueError`` when the value is not exactly the R37 canonical form.
    Does not strip, lower, or otherwise rewrite the input.
    """

    if not isinstance(msg_key, str):
        raise ValueError("msg_key must be a str")

    parts = msg_key.split("-")
    if len(parts) != 3:
        raise ValueError(
            "msg_key must be <instance_id>-<boot_counter>-<seq> with exactly "
            "three parts separated by '-'"
        )

    instance_id, boot_text, seq_text = parts
    if _HEX16.fullmatch(instance_id) is None:
        raise ValueError(
            "msg_key instance_id must be exactly 16 lowercase hex characters"
        )

    boot_counter = _canonical_uint32_decimal(boot_text, "boot_counter")
    seq = _canonical_uint32_decimal(seq_text, "seq")
    return EspQueueMsgKey(
        instance_id=instance_id,
        boot_counter=boot_counter,
        seq=seq,
        text=msg_key,
    )


def _canonical_uint32_decimal(part: str, name: str) -> int:
    if not part:
        raise ValueError(f"msg_key {name} must be a decimal uint32")
    # ASCII 0-9 only; str.isdigit() would accept Unicode decimal digits.
    if _ASCII_DIGITS.fullmatch(part) is None:
        raise ValueError(f"msg_key {name} must be a decimal uint32")
    value = int(part)
    if value > _UINT32_MAX:
        raise ValueError(f"msg_key {name} must be in 0..2^32-1")
    # Reject leading zeros and any other non-canonical decimal spelling.
    if str(value) != part:
        raise ValueError(
            f"msg_key {name} must be a canonical decimal uint32 "
            "(no redundant leading zeros)"
        )
    return value
