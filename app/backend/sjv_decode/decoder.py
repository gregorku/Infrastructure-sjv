"""Invoke a decoder process with JSONL on stdin.

The AES key must not appear in argv, the environment or a stored file.
Declared pinned identity is separate from a verified identity of the
program that actually ran. This module does not start Docker and does
not mount a Docker socket.

``SubprocessDecoder`` is not a production decoder. Returning JSON does
not prove that the process is the pinned image.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass

from sjv_decode.errors import DecodeError

DECLARED_DECODER_IMAGE = "infrastructure-sjv/wmbusmeters:3.1.1-sontex868"
DECLARED_DECODER_VERSION = "3.1.1"
# Compatibility aliases for the declared pin. They are not a verification.
PINNED_DECODER_IMAGE = DECLARED_DECODER_IMAGE
PINNED_DECODER_VERSION = DECLARED_DECODER_VERSION
DECODER_ARGV_TAIL = ("--silent", "--format=json", "stdin:jsonl")
_SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TZ", "HOME")


@dataclass(frozen=True)
class DecoderIdentity:
    declared_image: str
    declared_version: str
    verified_image: str | None
    verified_version: str | None
    verified: bool


@dataclass(frozen=True)
class DecoderRun:
    returncode: int
    stdout: str
    argv: tuple
    identity: DecoderIdentity


UNVERIFIED_SUBPROCESS_IDENTITY = DecoderIdentity(
    declared_image=DECLARED_DECODER_IMAGE,
    declared_version=DECLARED_DECODER_VERSION,
    verified_image=None,
    verified_version=None,
    verified=False,
)


def library_decoder_identity(decoder):
    """Return identity decided by this library, not by the caller.

    Caller-supplied objects cannot mark a run as verified. Isolated and
    subprocess runs stay unverified. Production verification belongs to
    the library launcher client.
    """
    del decoder
    return UNVERIFIED_SUBPROCESS_IDENTITY


def production_decoder_is_verified(decoder):
    """True only for a library-verified pinned decoder.

    ``SubprocessDecoder`` and any caller-supplied object are unverified.
    Production verification is performed by the library launcher client,
    not by a decoder object.
    """
    del decoder
    return False


class SubprocessDecoder:
    """Run one local decoder command. Not authorized for production keys.

    Running a local command does not prove that the process is the pinned
    image. Identity stays unverified.
    """

    def __init__(self, command, timeout_s=30, extra_env=None):
        if isinstance(command, str):
            command = (command,)
        if (
            not isinstance(command, (tuple, list))
            or not command
            or any(not isinstance(part, str) or part == "" for part in command)
        ):
            raise DecodeError("decoder_unavailable")
        if not isinstance(timeout_s, (int, float)) or timeout_s <= 0:
            raise DecodeError("decoder_unavailable")
        if extra_env is None:
            extra_env = {}
        if not isinstance(extra_env, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in extra_env.items()
        ):
            raise DecodeError("decoder_unavailable")
        self.command = tuple(command)
        self.timeout_s = timeout_s
        self.extra_env = dict(extra_env)

    def argv(self):
        return (*self.command, *DECODER_ARGV_TAIL)

    def identity(self):
        return UNVERIFIED_SUBPROCESS_IDENTITY

    def run(self, jsonl_line):
        if not isinstance(jsonl_line, str) or jsonl_line == "":
            raise DecodeError("invalid_request")
        argv = self.argv()
        _refuse_key_in_argv(argv, jsonl_line, self.extra_env)
        env = {key: os.environ[key] for key in _SAFE_ENV_KEYS if key in os.environ}
        env.update(self.extra_env)
        try:
            completed = subprocess.run(
                argv,
                input=jsonl_line.encode("ascii"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=self.timeout_s,
                check=False,
            )
        except FileNotFoundError:
            raise DecodeError("decoder_unavailable") from None
        except subprocess.TimeoutExpired:
            raise DecodeError("decoder_timeout") from None
        except OSError:
            raise DecodeError("decoder_failed") from None
        stdout = completed.stdout.decode("utf-8", errors="replace")
        return DecoderRun(completed.returncode, stdout, argv, self.identity())


def _refuse_key_in_argv(argv, jsonl_line, extra_env):
    try:
        payload = json.loads(jsonl_line)
    except json.JSONDecodeError:
        raise DecodeError("invalid_request") from None
    if not isinstance(payload, dict):
        raise DecodeError("invalid_request")
    key_hex = payload.get("key")
    if not isinstance(key_hex, str) or key_hex == "":
        raise DecodeError("invalid_request")
    needle = key_hex.lower()
    joined = " ".join(argv).lower()
    if needle in joined:
        raise DecodeError("key_in_arguments")
    for value in extra_env.values():
        if needle in value.lower():
            raise DecodeError("key_in_environment")
