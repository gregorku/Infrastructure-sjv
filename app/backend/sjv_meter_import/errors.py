"""Import failures. Messages never include AES, KEK or database passwords."""

from __future__ import annotations


class ImportError(Exception):
    """Application import failure identified by a stable code."""

    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(code if detail is None else f"{code}: {detail}")
