"""Decode-interface failures that never include key material."""

from __future__ import annotations


class DecodeError(Exception):
    """Failure whose message is only a stable code."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)
