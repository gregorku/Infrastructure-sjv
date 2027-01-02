"""Production client for the host decode launcher.

The production client opens only the fixed production Unix socket from
the D3 policy. It does not start Docker, does not talk to the Docker
Engine and does not accept a caller-supplied socket, process or identity
claim. JSONL stays in memory and is never logged.

``verify_ready()`` performs a preflight handshake without a telegram and
without an AES key. The launcher must inspect the pinned image and
return the identity of the image it actually verified. The current D3
launcher still accepts only a decode request with JSONL, so a real
production preflight stays fail-closed until D3 implements this
handshake.
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import secrets
import socket
import struct
import sys
import time
import weakref

from sjv_decode.errors import DecodeError

_APP_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(_APP_ROOT) not in sys.path:
    sys.path.append(str(_APP_ROOT))

from decode_launcher import PROTOCOL
from decode_launcher.errors import LauncherError
from decode_launcher.identity import IdentityPolicy, is_image_id, read_image_id
from decode_launcher.peercred import require_peer
from decode_launcher.policy import PRODUCTION_POLICY
from decode_launcher.protocol import MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES
from decode_launcher.sockets import (
    is_transient_connect_error,
    require_safe_directory,
    unix_entry_missing,
    verify_unix_socket,
)

REQUEST_TIMEOUT_S = 5
INSPECT_TIMEOUT_S = 5
DECODE_TIMEOUT_S = 30
RESPONSE_TIMEOUT_S = 5
D5_STARTUP_CONNECT_RETRY_S = 30
D5_STARTUP_CONNECT_INTERVAL_S = 0.1
PREFLIGHT_OP = "preflight"
PREFLIGHT_REQUEST_FIELDS = frozenset(("protocol", "request_id", "op"))
_LENGTH = struct.Struct(">I")


class _TransientLauncherUnavailable(Exception):
    """Offline launcher socket is not yet present or not yet accepting."""


_VERIFIED_SEAL = object()
_MINTED_PRODUCTION_IMAGES = weakref.WeakSet()
_PREFLIGHT_FORBIDDEN = frozenset(
    ("jsonl", "telegram", "key", "image", "image_id", "tag", "docker")
)
_LAUNCHER_TO_DECODE = {
    "client_unauthorized": "decoder_unverified",
    "launcher_unavailable": "decoder_unverified",
    "image_identity_unapproved": "decoder_unverified",
    "candidate_identity_missing": "candidate_identity_missing",
    "launcher_mode_rejected": "launcher_mode_rejected",
    "image_identity_mismatch": "image_identity_mismatch",
    "protocol_invalid": "protocol_invalid",
    "protocol_unsupported": "protocol_unsupported",
    "request_too_large": "request_too_large",
    "docker_unavailable": "decoder_failed",
    "image_missing": "decoder_unverified",
    "container_config_rejected": "decoder_failed",
    "concurrency_limited": "decoder_failed",
    "decoder_failed": "decoder_failed",
    "decoder_timeout": "decoder_timeout",
    "decoder_output_too_large": "decoder_output_too_large",
    "invalid_decoder_output": "invalid_decoder_output",
    "decode_failed": "decode_failed",
    "connection_lost": "connection_lost",
}


class VerifiedLauncherImage:
    """Sealed production image identity.

    Instances cannot be created by passing an Image ID, and a fake test
    client cannot mint them. Only a successful production preflight can.
    """

    __slots__ = ("_image_id", "_seal", "__weakref__")

    def __init__(self, *args, **kwargs):
        raise DecodeError("decoder_unverified")

    @property
    def image_id(self):
        return self._image_id


class _IsolatedVerifiedImage:
    """Test-client identity. Production verification refuses this type."""

    def __init__(self, image_id):
        if not is_image_id(image_id):
            raise DecodeError("decoder_unverified")
        self.image_id = image_id


def _mint_verified_launcher_image(image_id, production):
    if not production:
        raise DecodeError("decoder_unverified")
    if not is_image_id(image_id):
        raise DecodeError("decoder_unverified")
    verified = object.__new__(VerifiedLauncherImage)
    object.__setattr__(verified, "_image_id", image_id)
    object.__setattr__(verified, "_seal", _VERIFIED_SEAL)
    _MINTED_PRODUCTION_IMAGES.add(verified)
    return verified


def require_verified_launcher_image(value):
    """Accept only a production identity minted after successful preflight."""
    if type(value) is not VerifiedLauncherImage:
        raise DecodeError("decoder_unverified")
    if value not in _MINTED_PRODUCTION_IMAGES:
        raise DecodeError("decoder_unverified")
    try:
        seal = value._seal
        image_id = value._image_id
    except AttributeError:
        raise DecodeError("decoder_unverified") from None
    if seal is not _VERIFIED_SEAL or not is_image_id(image_id):
        raise DecodeError("decoder_unverified")
    return value


class ProductionLauncherClient:
    """Library-owned production launcher client.

    Construction takes no socket, pin, UID or identity argument. Paths and
    identities come only from the D3 production policy.
    """

    def __init__(self):
        self._client = _LauncherClient(
            policy=PRODUCTION_POLICY,
            identity_policy=_identity_policy_from_mode(PRODUCTION_POLICY),
            request_timeout_s=REQUEST_TIMEOUT_S,
            inspect_timeout_s=INSPECT_TIMEOUT_S,
            decode_timeout_s=DECODE_TIMEOUT_S,
            response_timeout_s=RESPONSE_TIMEOUT_S,
            production=True,
        )

    @property
    def verified_image_id(self):
        verified = self._client.verified_image
        if verified is None:
            return None
        return verified.image_id

    def verify_ready(self):
        """Preflight the launcher and the image it actually verified."""
        try:
            return require_verified_launcher_image(self._client.verify_ready())
        except DecodeError:
            raise DecodeError("decoder_unverified") from None

    def decode(self, jsonl_line, verified_image):
        verified = require_verified_launcher_image(verified_image)
        return self._client.decode(jsonl_line, verified)


def _isolated_launcher_client(
    *,
    socket_path,
    pin_path,
    launcher_uid,
    launcher_gid,
    socket_uid,
    socket_gid,
    pin_uid,
    pin_gid,
    request_timeout_s=REQUEST_TIMEOUT_S,
    inspect_timeout_s=INSPECT_TIMEOUT_S,
    decode_timeout_s=DECODE_TIMEOUT_S,
    response_timeout_s=RESPONSE_TIMEOUT_S,
):
    """Test-only IPC client. Cannot be used as production verification.

    The production socket, production pin and production launcher UID are
    refused, so a fake test server cannot satisfy production checks.
    """
    if socket_path == PRODUCTION_POLICY.launcher_socket:
        raise DecodeError("decoder_unverified")
    if pin_path == PRODUCTION_POLICY.identity_file:
        raise DecodeError("decoder_unverified")
    if int(launcher_uid) == PRODUCTION_POLICY.launcher_uid:
        raise DecodeError("decoder_unverified")
    policy = _TestPolicy(
        launcher_uid=int(launcher_uid),
        launcher_gid=int(launcher_gid),
        identity_file=pin_path,
        identity_owner_uid=int(pin_uid),
        identity_owner_gid=int(pin_gid),
        identity_mode=PRODUCTION_POLICY.identity_mode,
        identity_dir_mode=PRODUCTION_POLICY.identity_dir_mode,
        launcher_socket=socket_path,
        launcher_socket_uid=int(socket_uid),
        launcher_socket_gid=int(socket_gid),
        launcher_socket_mode=PRODUCTION_POLICY.launcher_socket_mode,
        launcher_dir_mode=PRODUCTION_POLICY.launcher_dir_mode,
    )
    identity_policy = IdentityPolicy(
        owner_uid=int(pin_uid),
        owner_gid=int(pin_gid),
        file_mode=PRODUCTION_POLICY.identity_mode,
        dir_owner_uid=int(pin_uid),
        dir_owner_gid=int(pin_gid),
        dir_mode=PRODUCTION_POLICY.identity_dir_mode,
    )
    return _LauncherClient(
        policy=policy,
        identity_policy=identity_policy,
        request_timeout_s=request_timeout_s,
        inspect_timeout_s=inspect_timeout_s,
        decode_timeout_s=decode_timeout_s,
        response_timeout_s=response_timeout_s,
        production=False,
    )


class _TestPolicy:
    def __init__(self, **fields):
        for name, value in fields.items():
            setattr(self, name, value)


class _LauncherClient:
    def __init__(
        self,
        *,
        policy,
        identity_policy,
        request_timeout_s,
        inspect_timeout_s,
        decode_timeout_s,
        response_timeout_s,
        production,
        identity_missing_code="image_identity_unapproved",
        connect_retry_s=0,
        connect_interval_s=D5_STARTUP_CONNECT_INTERVAL_S,
    ):
        if production and policy is not PRODUCTION_POLICY:
            raise DecodeError("decoder_unverified")
        if not isinstance(identity_missing_code, str) or identity_missing_code == "":
            raise DecodeError("decoder_unverified")
        if production and connect_retry_s:
            raise DecodeError("decoder_unverified")
        if (
            not isinstance(connect_retry_s, (int, float))
            or isinstance(connect_retry_s, bool)
            or not math.isfinite(connect_retry_s)
            or connect_retry_s < 0
            or not isinstance(connect_interval_s, (int, float))
            or isinstance(connect_interval_s, bool)
            or not math.isfinite(connect_interval_s)
            or connect_interval_s <= 0
        ):
            raise DecodeError("decoder_unverified")
        self._policy = policy
        self._identity_policy = identity_policy
        self._request_timeout_s = request_timeout_s
        self._inspect_timeout_s = inspect_timeout_s
        self._decode_timeout_s = decode_timeout_s
        self._response_timeout_s = response_timeout_s
        self._production = production
        self._identity_missing_code = identity_missing_code
        self._connect_retry_s = 0 if production else float(connect_retry_s)
        self._connect_interval_s = float(connect_interval_s)
        self._startup_connect_pending = self._connect_retry_s > 0
        self._verified_image = None

    @property
    def verified_image(self):
        return self._verified_image

    def verify_ready(self):
        pin_id = self._read_pin()
        request_id = secrets.token_hex(8)
        payload = {
            "protocol": PROTOCOL,
            "request_id": request_id,
            "op": PREFLIGHT_OP,
        }
        if set(payload) != PREFLIGHT_REQUEST_FIELDS:
            raise DecodeError("protocol_invalid")
        if _PREFLIGHT_FORBIDDEN.intersection(payload):
            raise DecodeError("protocol_invalid")
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
        if len(body) > MAX_REQUEST_BYTES:
            raise DecodeError("request_too_large")
        raw = self._exchange(
            body,
            self._request_timeout_s + self._inspect_timeout_s + self._response_timeout_s,
        )
        image_id = self._parse_preflight_response(raw, request_id, pin_id)
        if self._production:
            verified = _mint_verified_launcher_image(image_id, True)
        else:
            verified = _IsolatedVerifiedImage(image_id)
        self._verified_image = verified
        return verified

    def decode(self, jsonl_line, verified_image):
        verified = self._require_client_image(verified_image)
        if not isinstance(jsonl_line, str) or jsonl_line == "":
            raise DecodeError("invalid_request")
        pin_id = self._read_pin()
        if pin_id != verified.image_id:
            raise DecodeError("image_identity_mismatch")
        request_id = secrets.token_hex(8)
        payload = {
            "protocol": PROTOCOL,
            "request_id": request_id,
            "jsonl": jsonl_line,
        }
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
        if len(body) > MAX_REQUEST_BYTES:
            raise DecodeError("request_too_large")
        raw = self._exchange(
            body,
            self._decode_timeout_s + self._response_timeout_s,
        )
        returncode, stdout, image_id = self._parse_decode_response(
            raw, request_id, verified.image_id
        )
        if image_id != pin_id:
            raise DecodeError("image_identity_mismatch")
        return returncode, stdout, verified

    def _require_client_image(self, value):
        if self._production:
            return require_verified_launcher_image(value)
        if type(value) is not _IsolatedVerifiedImage:
            raise DecodeError("decoder_unverified")
        if not is_image_id(value.image_id):
            raise DecodeError("decoder_unverified")
        return value

    def _exchange(self, body, timeout_s):
        conn = self._connect_verified()
        try:
            try:
                conn.settimeout(self._request_timeout_s)
                conn.sendall(_LENGTH.pack(len(body)) + body)
                conn.shutdown(socket.SHUT_WR)
                return _read_response_frame(conn, timeout_s, MAX_RESPONSE_BYTES)
            except DecodeError:
                raise
            except OSError:
                raise DecodeError("connection_lost") from None
        finally:
            conn.close()

    def _connect_verified(self):
        retry_s = self._connect_retry_s if self._startup_connect_pending else 0
        interval_s = self._connect_interval_s
        deadline = time.monotonic() + retry_s
        while True:
            if retry_s > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DecodeError("launcher_unavailable")
                attempt_timeout = (
                    self._request_timeout_s
                    if self._request_timeout_s <= remaining
                    else remaining
                )
            else:
                attempt_timeout = self._request_timeout_s
            try:
                self._verify_socket_path()
                conn = self._connect(attempt_timeout)
                try:
                    self._verify_server(conn)
                except DecodeError:
                    conn.close()
                    raise
                self._startup_connect_pending = False
                return conn
            except _TransientLauncherUnavailable:
                if retry_s <= 0:
                    raise DecodeError("launcher_unavailable") from None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DecodeError("launcher_unavailable") from None
                time.sleep(interval_s if remaining > interval_s else remaining)

    def _read_pin(self):
        try:
            return read_image_id(
                self._policy.identity_file,
                self._identity_missing_code,
                self._identity_policy,
            )
        except LauncherError:
            raise DecodeError(self._identity_missing_code) from None

    def _verify_socket_path(self):
        socket_path = self._policy.launcher_socket
        directory = os.path.dirname(socket_path)
        if unix_entry_missing(directory):
            raise _TransientLauncherUnavailable()
        try:
            require_safe_directory(
                directory,
                self._policy.launcher_socket_uid,
                self._policy.launcher_socket_gid,
                self._policy.launcher_dir_mode,
            )
            if unix_entry_missing(socket_path):
                raise _TransientLauncherUnavailable()
            verify_unix_socket(
                socket_path,
                self._policy.launcher_socket_uid,
                self._policy.launcher_socket_gid,
                self._policy.launcher_socket_mode,
            )
        except _TransientLauncherUnavailable:
            raise
        except LauncherError:
            raise DecodeError("launcher_unavailable") from None
        except OSError:
            raise DecodeError("launcher_unavailable") from None

    def _connect(self, timeout_s=None):
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.settimeout(
                self._request_timeout_s if timeout_s is None else timeout_s
            )
            conn.connect(self._policy.launcher_socket)
        except OSError as exc:
            conn.close()
            if is_transient_connect_error(exc):
                raise _TransientLauncherUnavailable() from None
            raise DecodeError("launcher_unavailable") from None
        return conn

    def _verify_server(self, conn):
        try:
            require_peer(
                conn, self._policy.launcher_uid, self._policy.launcher_gid
            )
        except LauncherError:
            raise DecodeError("client_unauthorized") from None

    def _parse_preflight_response(self, raw, request_id, pin_id):
        payload = _load_response(raw, request_id)
        status = payload.get("status")
        code = payload.get("code")
        verified = payload.get("verified_image_identity")
        if status == "error":
            raise DecodeError(_map_launcher_code(code))
        if status != "ok":
            raise DecodeError("protocol_invalid")
        if _PREFLIGHT_FORBIDDEN.intersection(payload):
            raise DecodeError("protocol_invalid")
        if "decoder_stdout" in payload or "decoder_returncode" in payload:
            raise DecodeError("protocol_invalid")
        if verified != pin_id or not is_image_id(verified):
            raise DecodeError("image_identity_mismatch")
        return verified

    def _parse_decode_response(self, raw, request_id, pin_id):
        payload = _load_response(raw, request_id)
        status = payload.get("status")
        code = payload.get("code")
        verified = payload.get("verified_image_identity")
        if status == "error":
            raise DecodeError(_map_launcher_code(code))
        if status != "ok":
            raise DecodeError("protocol_invalid")
        if verified != pin_id or not is_image_id(verified):
            raise DecodeError("image_identity_mismatch")
        stdout = payload.get("decoder_stdout")
        returncode = payload.get("decoder_returncode")
        if not isinstance(stdout, str):
            raise DecodeError("invalid_decoder_output")
        if isinstance(returncode, bool) or not isinstance(returncode, int):
            raise DecodeError("invalid_decoder_output")
        return returncode, stdout, verified


def _load_response(raw, request_id):
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise DecodeError("protocol_invalid") from None
    if not isinstance(payload, dict):
        raise DecodeError("protocol_invalid")
    if payload.get("protocol") != PROTOCOL:
        raise DecodeError("protocol_unsupported")
    if payload.get("request_id") != request_id:
        raise DecodeError("protocol_invalid")
    return payload


def _identity_policy_from_mode(policy):
    return IdentityPolicy(
        owner_uid=policy.identity_owner_uid,
        owner_gid=policy.identity_owner_gid,
        file_mode=policy.identity_mode,
        dir_owner_uid=policy.identity_owner_uid,
        dir_owner_gid=policy.identity_owner_gid,
        dir_mode=policy.identity_dir_mode,
    )


def _read_response_frame(conn, timeout_s, max_bytes):
    header = _read_exact(conn, 4, timeout_s)
    (length,) = _LENGTH.unpack(header)
    if length > max_bytes:
        raise DecodeError("decoder_output_too_large")
    return _read_exact(conn, length, timeout_s)


def _read_exact(conn, size, timeout_s):
    conn.settimeout(timeout_s)
    chunks = []
    remaining = size
    while remaining:
        try:
            chunk = conn.recv(remaining)
        except TimeoutError:
            raise DecodeError("decoder_timeout") from None
        except OSError:
            raise DecodeError("connection_lost") from None
        if not chunk:
            raise DecodeError("connection_lost")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _map_launcher_code(code):
    if not isinstance(code, str) or code == "":
        return "decoder_failed"
    return _LAUNCHER_TO_DECODE.get(code, "decoder_failed")
