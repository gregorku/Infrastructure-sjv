"""Offline-validation client for the host decode launcher.

The D5 client opens only the fixed offline Unix socket from the D3 policy.
It does not start Docker, does not talk to the Docker Engine and does not
accept a caller-supplied socket, pin, process or identity claim. JSONL
stays in memory and is never logged.

``verify_ready()`` performs a preflight handshake without a telegram and
without an AES key. The launcher must inspect the candidate image and
return the identity of the image it actually verified. Production
preflight, the production socket and the production pin stay outside
this client. This module does not open a database connection and does
not look up an AES envelope.
"""

from __future__ import annotations

import os
import weakref

from sjv_decode.errors import DecodeError
from sjv_decode.launcher_client import (
    D5_STARTUP_CONNECT_INTERVAL_S,
    D5_STARTUP_CONNECT_RETRY_S,
    DECODE_TIMEOUT_S,
    INSPECT_TIMEOUT_S,
    REQUEST_TIMEOUT_S,
    RESPONSE_TIMEOUT_S,
    _identity_policy_from_mode,
    _LauncherClient,
    _TestPolicy,
)
from decode_launcher.identity import IdentityPolicy, is_image_id
from decode_launcher.policy import OFFLINE_POLICY, PRODUCTION_POLICY

_OFFLINE_SEAL = object()
_MINTED_OFFLINE_IMAGES = weakref.WeakSet()
OFFLINE_CLIENT_UID = OFFLINE_POLICY.client_uid
OFFLINE_CLIENT_GID = OFFLINE_POLICY.client_gid


class VerifiedOfflineLauncherImage:
    """Sealed offline image identity.

    Instances cannot be created by passing an Image ID. Only a successful
    D5 preflight can mint them. Production verification refuses this type.
    """

    __slots__ = ("_image_id", "_seal", "__weakref__")

    def __init__(self, *args, **kwargs):
        raise DecodeError("decoder_unverified")

    @property
    def image_id(self):
        return self._image_id


def _mint_verified_offline_image(image_id):
    if not is_image_id(image_id):
        raise DecodeError("decoder_unverified")
    verified = object.__new__(VerifiedOfflineLauncherImage)
    object.__setattr__(verified, "_image_id", image_id)
    object.__setattr__(verified, "_seal", _OFFLINE_SEAL)
    _MINTED_OFFLINE_IMAGES.add(verified)
    return verified


def require_verified_offline_image(value):
    """Accept only an offline identity minted after successful D5 preflight."""
    if type(value) is not VerifiedOfflineLauncherImage:
        raise DecodeError("decoder_unverified")
    if value not in _MINTED_OFFLINE_IMAGES:
        raise DecodeError("decoder_unverified")
    try:
        seal = value._seal
        image_id = value._image_id
    except AttributeError:
        raise DecodeError("decoder_unverified") from None
    if seal is not _OFFLINE_SEAL or not is_image_id(image_id):
        raise DecodeError("decoder_unverified")
    return value


def _require_d5_process():
    if os.getuid() != OFFLINE_CLIENT_UID or os.getgid() != OFFLINE_CLIENT_GID:
        raise DecodeError("client_unauthorized")


class OfflineLauncherClient:
    """Library-owned D5 launcher client.

    Construction takes no socket, candidate, UID or identity argument.
    Paths and identities come only from the D3 offline policy.
    """

    def __init__(self):
        _require_d5_process()
        if OFFLINE_POLICY.launcher_socket == PRODUCTION_POLICY.launcher_socket:
            raise DecodeError("decoder_unverified")
        if OFFLINE_POLICY.identity_file == PRODUCTION_POLICY.identity_file:
            raise DecodeError("decoder_unverified")
        if OFFLINE_POLICY.launcher_uid == PRODUCTION_POLICY.launcher_uid:
            raise DecodeError("decoder_unverified")
        self._client = _LauncherClient(
            policy=OFFLINE_POLICY,
            identity_policy=_identity_policy_from_mode(OFFLINE_POLICY),
            request_timeout_s=REQUEST_TIMEOUT_S,
            inspect_timeout_s=INSPECT_TIMEOUT_S,
            decode_timeout_s=DECODE_TIMEOUT_S,
            response_timeout_s=RESPONSE_TIMEOUT_S,
            production=False,
            identity_missing_code="candidate_identity_missing",
            connect_retry_s=D5_STARTUP_CONNECT_RETRY_S,
            connect_interval_s=D5_STARTUP_CONNECT_INTERVAL_S,
        )
        self._inner_verified = None
        self._verified_image = None

    @property
    def verified_image_id(self):
        if self._verified_image is None:
            return None
        return self._verified_image.image_id

    def verify_ready(self):
        """Preflight the offline launcher and the candidate image it verified."""
        _require_d5_process()
        inner = self._client.verify_ready()
        minted = _mint_verified_offline_image(inner.image_id)
        self._inner_verified = inner
        self._verified_image = minted
        return minted

    def decode(self, jsonl_line, verified_image):
        verified = require_verified_offline_image(verified_image)
        inner = self._inner_verified
        if inner is None or inner.image_id != verified.image_id:
            raise DecodeError("decoder_unverified")
        returncode, stdout, decoded = self._client.decode(jsonl_line, inner)
        if decoded.image_id != verified.image_id:
            raise DecodeError("image_identity_mismatch")
        return returncode, stdout, verified


def _isolated_d5_launcher_client(
    *,
    socket_path,
    candidate_path,
    launcher_uid,
    launcher_gid,
    socket_uid,
    socket_gid,
    candidate_uid,
    candidate_gid,
    request_timeout_s=REQUEST_TIMEOUT_S,
    inspect_timeout_s=INSPECT_TIMEOUT_S,
    decode_timeout_s=DECODE_TIMEOUT_S,
    response_timeout_s=RESPONSE_TIMEOUT_S,
    connect_retry_s=0,
    connect_interval_s=D5_STARTUP_CONNECT_INTERVAL_S,
):
    """Test-only offline IPC client. Cannot satisfy D5 or production checks.

    The production socket, production pin, production launcher UID, live
    offline socket and live candidate file are refused.
    """
    if socket_path == PRODUCTION_POLICY.launcher_socket:
        raise DecodeError("decoder_unverified")
    if candidate_path == PRODUCTION_POLICY.identity_file:
        raise DecodeError("decoder_unverified")
    if int(launcher_uid) == PRODUCTION_POLICY.launcher_uid:
        raise DecodeError("decoder_unverified")
    if socket_path == OFFLINE_POLICY.launcher_socket:
        raise DecodeError("decoder_unverified")
    if candidate_path == OFFLINE_POLICY.identity_file:
        raise DecodeError("decoder_unverified")
    if int(launcher_uid) == OFFLINE_POLICY.launcher_uid:
        raise DecodeError("decoder_unverified")
    policy = _TestPolicy(
        launcher_uid=int(launcher_uid),
        launcher_gid=int(launcher_gid),
        identity_file=candidate_path,
        identity_owner_uid=int(candidate_uid),
        identity_owner_gid=int(candidate_gid),
        identity_mode=OFFLINE_POLICY.identity_mode,
        identity_dir_mode=OFFLINE_POLICY.identity_dir_mode,
        launcher_socket=socket_path,
        launcher_socket_uid=int(socket_uid),
        launcher_socket_gid=int(socket_gid),
        launcher_socket_mode=OFFLINE_POLICY.launcher_socket_mode,
        launcher_dir_mode=OFFLINE_POLICY.launcher_dir_mode,
    )
    identity_policy = IdentityPolicy(
        owner_uid=int(candidate_uid),
        owner_gid=int(candidate_gid),
        file_mode=OFFLINE_POLICY.identity_mode,
        dir_owner_uid=int(candidate_uid),
        dir_owner_gid=int(candidate_gid),
        dir_mode=OFFLINE_POLICY.identity_dir_mode,
    )
    return _LauncherClient(
        policy=policy,
        identity_policy=identity_policy,
        request_timeout_s=request_timeout_s,
        inspect_timeout_s=inspect_timeout_s,
        decode_timeout_s=decode_timeout_s,
        response_timeout_s=response_timeout_s,
        production=False,
        identity_missing_code="candidate_identity_missing",
        connect_retry_s=connect_retry_s,
        connect_interval_s=connect_interval_s,
    )
