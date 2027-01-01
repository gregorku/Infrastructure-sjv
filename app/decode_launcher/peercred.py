"""Linux SO_PEERCRED helpers. UID and primary GID are both required."""

from __future__ import annotations

import socket
import struct

from decode_launcher.errors import CLIENT_UNAUTHORIZED, LauncherError

_PEERCRED = struct.Struct("3i")


def read_peer_credentials(conn):
    if not hasattr(socket, "SO_PEERCRED"):
        raise LauncherError(CLIENT_UNAUTHORIZED)
    try:
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEERCRED.size)
        pid, uid, gid = _PEERCRED.unpack(raw)
    except OSError:
        raise LauncherError(CLIENT_UNAUTHORIZED) from None
    return pid, uid, gid


def require_peer(conn, allowed_uid, allowed_gid):
    _pid, uid, gid = read_peer_credentials(conn)
    if uid != int(allowed_uid) or gid != int(allowed_gid):
        raise LauncherError(CLIENT_UNAUTHORIZED)
    return uid, gid
