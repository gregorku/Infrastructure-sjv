"""Fixed mode identities. UID and GID are not taken from CLI or IPC."""

from __future__ import annotations

from dataclasses import dataclass

from decode_launcher import MODE_OFFLINE, MODE_PRODUCTION
from decode_launcher.errors import LAUNCHER_MODE_REJECTED, LauncherError
from decode_launcher.identity import (
    DEFAULT_CANDIDATE_FILE,
    DEFAULT_OFFLINE_HELPER_SOCKET,
    DEFAULT_OFFLINE_SOCKET,
    DEFAULT_PIN_FILE,
    DEFAULT_PRODUCTION_HELPER_SOCKET,
    DEFAULT_PRODUCTION_SOCKET,
    IDENTITY_FILE_MODE,
    IDENTITY_OWNER_UID,
)

# Reserved host identities for the decode boundary. Runtime start fails
# closed unless the process and sockets already match these values.
PRODUCTION_LAUNCHER_UID = 11001
PRODUCTION_LAUNCHER_GID = 11001
OFFLINE_LAUNCHER_UID = 11002
OFFLINE_LAUNCHER_GID = 11002
WORKER_CLIENT_UID = 11011
WORKER_CLIENT_GID = 11011
OFFLINE_CLIENT_UID = 11012
OFFLINE_CLIENT_GID = 11012
PIN_GROUP_GID = 11021
CANDIDATE_GROUP_GID = 11022
HELPER_UID = 0
HELPER_GID = 0
HELPER_SOCKET_UID = 0
HELPER_DIR_UID = 0
HELPER_DIR_GID = 11030
SOCKET_MODE = 0o660
SOCKET_DIR_MODE = 0o750
IDENTITY_DIR_MODE = 0o750


@dataclass(frozen=True)
class ModePolicy:
    mode: str
    launcher_uid: int
    launcher_gid: int
    client_uid: int
    client_gid: int
    identity_file: str
    identity_owner_uid: int
    identity_owner_gid: int
    identity_mode: int
    identity_dir_mode: int
    launcher_socket: str
    launcher_socket_uid: int
    launcher_socket_gid: int
    launcher_socket_mode: int
    launcher_dir_mode: int
    helper_socket: str
    helper_uid: int
    helper_gid: int
    helper_socket_uid: int
    helper_socket_gid: int
    helper_socket_mode: int
    helper_dir_uid: int
    helper_dir_gid: int
    helper_dir_mode: int


PRODUCTION_POLICY = ModePolicy(
    mode=MODE_PRODUCTION,
    launcher_uid=PRODUCTION_LAUNCHER_UID,
    launcher_gid=PRODUCTION_LAUNCHER_GID,
    client_uid=WORKER_CLIENT_UID,
    client_gid=WORKER_CLIENT_GID,
    identity_file=DEFAULT_PIN_FILE,
    identity_owner_uid=IDENTITY_OWNER_UID,
    identity_owner_gid=PIN_GROUP_GID,
    identity_mode=IDENTITY_FILE_MODE,
    identity_dir_mode=IDENTITY_DIR_MODE,
    launcher_socket=DEFAULT_PRODUCTION_SOCKET,
    launcher_socket_uid=PRODUCTION_LAUNCHER_UID,
    launcher_socket_gid=WORKER_CLIENT_GID,
    launcher_socket_mode=SOCKET_MODE,
    launcher_dir_mode=SOCKET_DIR_MODE,
    helper_socket=DEFAULT_PRODUCTION_HELPER_SOCKET,
    helper_uid=HELPER_UID,
    helper_gid=HELPER_GID,
    helper_socket_uid=HELPER_SOCKET_UID,
    helper_socket_gid=PRODUCTION_LAUNCHER_GID,
    helper_socket_mode=SOCKET_MODE,
    helper_dir_uid=HELPER_DIR_UID,
    helper_dir_gid=HELPER_DIR_GID,
    helper_dir_mode=SOCKET_DIR_MODE,
)

OFFLINE_POLICY = ModePolicy(
    mode=MODE_OFFLINE,
    launcher_uid=OFFLINE_LAUNCHER_UID,
    launcher_gid=OFFLINE_LAUNCHER_GID,
    client_uid=OFFLINE_CLIENT_UID,
    client_gid=OFFLINE_CLIENT_GID,
    identity_file=DEFAULT_CANDIDATE_FILE,
    identity_owner_uid=IDENTITY_OWNER_UID,
    identity_owner_gid=CANDIDATE_GROUP_GID,
    identity_mode=IDENTITY_FILE_MODE,
    identity_dir_mode=IDENTITY_DIR_MODE,
    launcher_socket=DEFAULT_OFFLINE_SOCKET,
    launcher_socket_uid=OFFLINE_LAUNCHER_UID,
    launcher_socket_gid=OFFLINE_CLIENT_GID,
    launcher_socket_mode=SOCKET_MODE,
    launcher_dir_mode=SOCKET_DIR_MODE,
    helper_socket=DEFAULT_OFFLINE_HELPER_SOCKET,
    helper_uid=HELPER_UID,
    helper_gid=HELPER_GID,
    helper_socket_uid=HELPER_SOCKET_UID,
    helper_socket_gid=OFFLINE_LAUNCHER_GID,
    helper_socket_mode=SOCKET_MODE,
    helper_dir_uid=HELPER_DIR_UID,
    helper_dir_gid=HELPER_DIR_GID,
    helper_dir_mode=SOCKET_DIR_MODE,
)

MODE_POLICIES = {
    MODE_PRODUCTION: PRODUCTION_POLICY,
    MODE_OFFLINE: OFFLINE_POLICY,
}


def policy_for_mode(mode):
    policy = MODE_POLICIES.get(mode)
    if policy is None:
        raise LauncherError(LAUNCHER_MODE_REJECTED)
    return policy
