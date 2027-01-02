"""Create and verify Unix sockets against a fixed owner, group and mode."""

from __future__ import annotations

import ctypes
import errno
import fcntl
import os
import secrets
import socket
import stat

from decode_launcher.errors import PROTOCOL_INVALID, LauncherError

_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_LOCK_MODE = 0o640

_TRANSIENT_CONNECT_ERRNOS = frozenset(
    code
    for code in (
        errno.ENOENT,
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.EAGAIN,
        getattr(errno, "EWOULDBLOCK", None),
    )
    if code is not None
)


def _new_prepare_path(socket_path):
    return "{}.prepare.{}.{}".format(socket_path, os.getpid(), secrets.token_hex(8))


def _socket_identity(path):
    current = os.lstat(path)
    return current.st_dev, current.st_ino


def _unlink_if_same_socket(path, identity):
    if identity is None:
        return
    try:
        current = os.lstat(path)
    except OSError:
        return
    if not stat.S_ISSOCK(current.st_mode):
        return
    if (current.st_dev, current.st_ino) != identity:
        return
    try:
        os.unlink(path)
    except OSError:
        pass


def _rename_noreplace(source, destination):
    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise OSError(errno.ENOSYS, "renameat2 is required to publish a Unix socket")
    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int
    result = renameat2(
        _AT_FDCWD,
        os.fsencode(source),
        _AT_FDCWD,
        os.fsencode(destination),
        _RENAME_NOREPLACE,
    )
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), destination)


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


def unix_entry_missing(path):
    if not isinstance(path, str) or path == "":
        return False
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def is_transient_connect_error(exc):
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    err = getattr(exc, "errno", None)
    return err in _TRANSIENT_CONNECT_ERRNOS


def _lock_path(socket_path):
    return socket_path + ".lock"


def _require_lock_stat(current, owner_uid, owner_gid):
    if (
        stat.S_ISLNK(current.st_mode)
        or not stat.S_ISREG(current.st_mode)
        or current.st_nlink != 1
        or current.st_uid != owner_uid
        or current.st_gid != owner_gid
        or stat.S_IMODE(current.st_mode) != _LOCK_MODE
        or stat.S_IMODE(current.st_mode) & 0o007
    ):
        raise LauncherError(PROTOCOL_INVALID)


def _verify_prepare_lock(fd, lock_path, owner_uid, owner_gid):
    opened = os.fstat(fd)
    current = os.lstat(lock_path)
    if os.path.realpath(lock_path) != lock_path:
        raise LauncherError(PROTOCOL_INVALID)
    _require_lock_stat(opened, owner_uid, owner_gid)
    _require_lock_stat(current, owner_uid, owner_gid)
    if opened.st_ino != current.st_ino or opened.st_dev != current.st_dev:
        raise LauncherError(PROTOCOL_INVALID)


def _open_prepare_lock(directory, socket_path, owner_uid, owner_gid):
    lock_path = _lock_path(socket_path)
    if os.path.dirname(lock_path) != directory:
        raise LauncherError(PROTOCOL_INVALID)
    create_flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC
    open_flags = os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        create_flags |= os.O_NOFOLLOW
        open_flags |= os.O_NOFOLLOW
    created = False
    try:
        fd = os.open(lock_path, create_flags, _LOCK_MODE)
        created = True
    except FileExistsError:
        try:
            fd = os.open(lock_path, open_flags)
        except OSError:
            raise LauncherError(PROTOCOL_INVALID) from None
    except OSError:
        raise LauncherError(PROTOCOL_INVALID) from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if created:
            os.fchown(fd, owner_uid, owner_gid)
            os.fchmod(fd, _LOCK_MODE)
        _verify_prepare_lock(fd, lock_path, owner_uid, owner_gid)
        _verify_prepare_lock(fd, lock_path, owner_uid, owner_gid)
        return fd
    except (OSError, LauncherError):
        os.close(fd)
        raise LauncherError(PROTOCOL_INVALID) from None


def _release_prepare_lock(fd):
    if fd is None:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _remove_stale_socket(socket_path):
    if not os.path.lexists(socket_path):
        return
    st = os.lstat(socket_path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISSOCK(st.st_mode):
        raise LauncherError(PROTOCOL_INVALID)
    identity = (st.st_dev, st.st_ino)
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.2)
        probe.connect(socket_path)
    except OSError as exc:
        if exc.errno != errno.ECONNREFUSED:
            raise LauncherError(PROTOCOL_INVALID) from None
        try:
            current = os.lstat(socket_path)
        except FileNotFoundError:
            return
        except OSError:
            raise LauncherError(PROTOCOL_INVALID) from None
        if stat.S_ISLNK(current.st_mode) or not stat.S_ISSOCK(current.st_mode):
            raise LauncherError(PROTOCOL_INVALID)
        if (current.st_dev, current.st_ino) != identity:
            raise LauncherError(PROTOCOL_INVALID)
        os.unlink(socket_path)
    else:
        raise LauncherError(PROTOCOL_INVALID)
    finally:
        probe.close()


def prepare_unix_socket(socket_path, owner_uid, owner_gid, socket_mode, dir_owner_uid, dir_owner_gid, dir_mode):
    directory = os.path.dirname(socket_path)
    require_safe_directory(directory, dir_owner_uid, dir_owner_gid, dir_mode)
    lock_fd = _open_prepare_lock(directory, socket_path, dir_owner_uid, dir_owner_gid)
    server = None
    try:
        require_safe_directory(directory, dir_owner_uid, dir_owner_gid, dir_mode)
        _remove_stale_socket(socket_path)
        prepare_path = _new_prepare_path(socket_path)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        created_identity = None
        published = False
        try:
            server.bind(prepare_path)
            created_identity = _socket_identity(prepare_path)
            os.chmod(prepare_path, socket_mode)
            current = os.lstat(prepare_path)
            if current.st_uid != owner_uid or current.st_gid != owner_gid:
                os.chown(prepare_path, owner_uid, owner_gid)
            verify_unix_socket(prepare_path, owner_uid, owner_gid, socket_mode)
            if os.path.lexists(socket_path):
                raise LauncherError(PROTOCOL_INVALID)
            _rename_noreplace(prepare_path, socket_path)
            published = True
            verify_unix_socket(socket_path, owner_uid, owner_gid, socket_mode)
            server.listen(16)
        except (OSError, LauncherError):
            server.close()
            _unlink_if_same_socket(prepare_path, created_identity)
            if published:
                _unlink_if_same_socket(socket_path, created_identity)
            raise LauncherError(PROTOCOL_INVALID) from None
        return server
    finally:
        _release_prepare_lock(lock_fd)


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
