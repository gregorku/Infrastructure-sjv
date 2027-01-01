#!/usr/bin/env python3
"""Fake wmbusmeters for isolated decode-interface tests. No real AES keys."""

from __future__ import annotations

import json
import os
import sys


def main():
    argv_path = os.environ.get("FAKE_DECODER_ARGV_PATH")
    stdin_path = os.environ.get("FAKE_DECODER_STDIN_PATH")
    mode = os.environ.get("FAKE_DECODER_MODE", "ok")
    raw = sys.stdin.read()
    if argv_path:
        with open(argv_path, "w", encoding="utf-8") as handle:
            json.dump(sys.argv, handle)
    if stdin_path:
        with open(stdin_path, "w", encoding="utf-8") as handle:
            handle.write(raw)
    if mode == "invalid":
        sys.stdout.write("not-json\n")
        return 0
    if mode == "error":
        sys.stdout.write('{"error":"decoding failed"}\n')
        return 0
    if mode == "crash":
        sys.stderr.write("decoder crashed\n")
        return 2
    try:
        request = json.loads(raw)
    except json.JSONDecodeError:
        sys.stdout.write('{"error":"invalid jsonl"}\n')
        return 0
    payload = {
        "_": "telegram",
        "driver": request.get("driver"),
        "id": os.environ.get("FAKE_DECODER_ID", "21771942"),
        "media": "other",
    }
    if mode == "mismatch_driver":
        payload["driver"] = "otherdriver"
    elif mode == "mismatch_id":
        payload["id"] = "00000000"
    elif mode == "missing_id":
        payload.pop("id", None)
    elif mode == "missing_driver":
        payload.pop("driver", None)
    elif mode == "warning":
        payload["warning"] = "telegram only partially decoded (78 of 101 bytes)"
    sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
