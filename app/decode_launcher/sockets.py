"""Create and verify Unix sockets against a fixed owner, group and mode."""

from __future__ import annotations

import os
import socket
import stat

from decode_launcher.errors import PROTOCOL_INVALID, LauncherError


def require_safe_directory(path, owner_uid, owner_gid, dir_mode):
    if not isinstance(path, str) or path == "" or not os.path.isabs(path):
        raise LauncherError(PROTOCOL_INVALID)
    try:
        st = os.lstat(path)
    except OSError:
        raise LauncherError(PROTOCOL_INVALID) from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise LauncherError(PROTOCOL_INVALID)
    if os.path.realpath(path) != path:
        raise LauncherError(PROTOCOL_INVALID)
    if st.st_uid != owner_uid or st.st_gid != owner_gid:
        raise LauncherError(PROTOCOL_INVALID)
    if stat.S_IMODE(st.st_mode) != dir_mode:
        raise LauncherError(PROTOCOL_INVALID)
    if stat.S_IMODE(st.st_mode) & 0o007:
        raise LauncherError(PROTOCOL_INVALID)


def prepare_unix_socket(socket_path, owner_uid, owner_gid, socket_mode, dir_owner_uid, dir_owner_gid, dir_mode):
    directory = os.path.dirname(socket_path)
    require_safe_directory(directory, dir_owner_uid, dir_owner_gid, dir_mode)
    if os.path.lexists(socket_path):
        st = os.lstat(socket_path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISSOCK(st.st_mode):
            raise LauncherError(PROTOCOL_INVALID)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.settimeout(0.2)
            probe.connect(socket_path)
        except OSError:
            os.unlink(socket_path)
        else:
            raise LauncherError(PROTOCOL_INVALID)
        finally:
            probe.close()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(socket_path)
    try:
        os.chmod(socket_path, socket_mode)
        current = os.lstat(socket_path)
        if current.st_uid != owner_uid or current.st_gid != owner_gid:
            os.chown(socket_path, owner_uid, owner_gid)
    except OSError:
        server.close()
        try:
            os.unlink(socket_path)
        except OSError:
            pass
        raise LauncherError(PROTOCOL_INVALID) from None
    verify_unix_socket(socket_path, owner_uid, owner_gid, socket_mode)
    return server


def verify_unix_socket(socket_path, owner_uid, owner_gid, socket_mode):
    try:
        st = os.lstat(socket_path)
    except OSError:
        raise LauncherError(PROTOCOL_INVALID) from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISSOCK(st.st_mode):
        raise LauncherError(PROTOCOL_INVALID)
    if st.st_uid != owner_uid or st.st_gid != owner_gid:
        raise LauncherError(PROTOCOL_INVALID)
    if stat.S_IMODE(st.st_mode) != socket_mode:
        raise LauncherError(PROTOCOL_INVALID)
