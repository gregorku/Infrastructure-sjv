"""Launcher logging that records only codes, run ids and sizes."""

from __future__ import annotations

import logging
import re

LOGGER = logging.getLogger("sjv.decode_launcher")

_SECRETISH = re.compile(
    r"(jsonl|telegram|\"key\"|aes|kek|app-kek)",
    re.IGNORECASE,
)


def configure_logging():
    if LOGGER.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False


def log_event(code, run_id=None, request_bytes=None, stdout_bytes=None, mode=None):
    parts = [f"code={code}"]
    if mode:
        parts.append(f"mode={mode}")
    if run_id:
        parts.append(f"run_id={run_id}")
    if request_bytes is not None:
        parts.append(f"request_bytes={int(request_bytes)}")
    if stdout_bytes is not None:
        parts.append(f"stdout_bytes={int(stdout_bytes)}")
    message = " ".join(parts)
    if _SECRETISH.search(message):
        message = "code=log_refused"
    LOGGER.info(message)
