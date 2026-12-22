"""Registry failures. Messages never include AES or KEK material."""

from __future__ import annotations


class RegistryError(Exception):
    """Application registry failure identified by a stable code."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)
