"""Read the Image ID allowed by the current launcher mode.

Production reads only the approved pin. Offline validation reads only
the candidate evidence. Ownership, group and permissions come from the
mode configuration, not from the file contents or IPC.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass

from decode_launcher.errors import (
    CANDIDATE_IDENTITY_MISSING,
    IMAGE_IDENTITY_UNAPPROVED,
    LauncherError,
)
from decode_launcher.sockets import require_safe_directory

IMAGE_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

DEFAULT_PIN_FILE = "/docker-data/infrastructure-sjv/decode-pin/wmbusmeters-approved-image"
DEFAULT_CANDIDATE_FILE = (
    "/docker-data/infrastructure-sjv/decode-candidate/wmbusmeters-candidate-image"
)
DEFAULT_PRODUCTION_SOCKET = "/docker-data/infrastructure-sjv/decode/launcher.sock"
DEFAULT_OFFLINE_SOCKET = "/docker-data/infrastructure-sjv/decode-offline/launcher.sock"
DEFAULT_PRODUCTION_HELPER_SOCKET = (
    "/docker-data/infrastructure-sjv/decode-helper/production.sock"
)
DEFAULT_OFFLINE_HELPER_SOCKET = (
    "/docker-data/infrastructure-sjv/decode-helper/offline.sock"
)
DEFAULT_LOCK_DIR = "/docker-data/infrastructure-sjv/decode-lock"
DEFAULT_LOCK_FILE = "/docker-data/infrastructure-sjv/decode-lock/concurrency.lock"
LOCK_FILE_MODE = 0o660
LOCK_DIR_MODE = 0o750
LOCK_OWNER_UID = 0
IDENTITY_FILE_MODE = 0o640
IDENTITY_OWNER_UID = 0
PIN_BASENAME = "wmbusmeters-approved-image"
CANDIDATE_BASENAME = "wmbusmeters-candidate-image"


@dataclass(frozen=True)
class IdentityPolicy:
    owner_uid: int
    owner_gid: int
    file_mode: int = IDENTITY_FILE_MODE
    dir_owner_uid: int = IDENTITY_OWNER_UID
    dir_owner_gid: int = 0
    dir_mode: int = 0o750


def is_image_id(value):
    return isinstance(value, str) and IMAGE_ID_RE.fullmatch(value) is not None


def read_image_id(path, missing_code, policy):
    """Return one Image ID from a mode-configured evidence file."""
    if not isinstance(policy, IdentityPolicy):
        raise LauncherError(missing_code)
    if not isinstance(path, str) or path == "" or not os.path.isabs(path):
        raise LauncherError(missing_code)
    parent = os.path.dirname(path)
    try:
        require_safe_directory(
            parent, policy.dir_owner_uid, policy.dir_owner_gid, policy.dir_mode
        )
    except LauncherError:
        raise LauncherError(missing_code) from None
    try:
        st = os.lstat(path)
    except OSError:
        raise LauncherError(missing_code) from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise LauncherError(missing_code)
    if os.path.realpath(path) != path:
        raise LauncherError(missing_code)
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError:
        raise LauncherError(missing_code) from None
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise LauncherError(missing_code)
        if opened.st_uid != policy.owner_uid or opened.st_gid != policy.owner_gid:
            raise LauncherError(missing_code)
        if stat.S_IMODE(opened.st_mode) != policy.file_mode:
            raise LauncherError(missing_code)
        with os.fdopen(fd, "r", encoding="ascii") as handle:
            fd = None
            text = handle.read(128)
    except LauncherError:
        raise
    except (OSError, UnicodeDecodeError):
        raise LauncherError(missing_code) from None
    finally:
        if fd is not None:
            os.close(fd)
    if text.endswith("\n"):
        text = text[:-1]
    if not is_image_id(text):
        raise LauncherError(missing_code)
    return text


def load_mode_image_id(mode, identity_file, policy):
    from decode_launcher import MODE_OFFLINE, MODE_PRODUCTION

    basename = os.path.basename(identity_file) if isinstance(identity_file, str) else ""
    if mode == MODE_PRODUCTION:
        if identity_file == DEFAULT_CANDIDATE_FILE or basename == CANDIDATE_BASENAME:
            raise LauncherError(IMAGE_IDENTITY_UNAPPROVED)
        return read_image_id(identity_file, IMAGE_IDENTITY_UNAPPROVED, policy)
    if mode == MODE_OFFLINE:
        if identity_file == DEFAULT_PIN_FILE or basename == PIN_BASENAME:
            raise LauncherError(CANDIDATE_IDENTITY_MISSING)
        return read_image_id(identity_file, CANDIDATE_IDENTITY_MISSING, policy)
    raise LauncherError(IMAGE_IDENTITY_UNAPPROVED)
