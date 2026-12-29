"""Database session for the import CLI. Login must be sjv_api."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

import psycopg

from sjv_meter_import.errors import ImportError

ALLOWED_LOGIN = "sjv_api"
FORBIDDEN_LOGINS = frozenset(
    {
        "sjv_bootstrap",
        "sjv_owner",
        "sjv_collector",
        "sjv_worker",
        "sjv_maintenance",
        "sjv_readonly",
        "sjv_provision",
        "postgres",
        "pgbackrest",
    }
)


def normalize_database_url(url):
    if not isinstance(url, str) or url.strip() == "":
        raise ImportError("database_url_missing", "SJV_DATABASE_URL is required")
    return url.strip().replace("postgresql+psycopg://", "postgresql://", 1)


def load_database_url(*, url_file=None):
    if url_file:
        path = Path(url_file)
        if not path.is_file() or path.is_symlink():
            raise ImportError("database_url_missing", "database URL file is missing")
        mode = path.stat().st_mode & 0o777
        if mode not in (0o600, 0o400, 0o640):
            raise ImportError(
                "database_url_permissions",
                "database URL file mode must be 600, 400 or 640",
            )
        return normalize_database_url(path.read_text(encoding="utf-8"))
    return normalize_database_url(os.environ.get("SJV_DATABASE_URL", ""))


def login_name_from_url(url):
    parsed = urlparse(normalize_database_url(url))
    username = unquote(parsed.username or "")
    if username == "":
        raise ImportError("database_login_missing", "database URL must name sjv_api")
    return username


def require_api_login_url(url):
    username = login_name_from_url(url)
    if username in FORBIDDEN_LOGINS or username != ALLOWED_LOGIN:
        raise ImportError(
            "database_login_rejected",
            "import connections must log in as sjv_api",
        )
    return username


def require_api_session(conn, *, login_required=True):
    row = conn.execute(
        """
        SELECT session_user,
               current_user,
               COALESCE(login.rolsuper, false),
               COALESCE(current.rolsuper, false)
          FROM pg_roles AS current
          JOIN pg_roles AS login ON login.rolname = session_user
         WHERE current.rolname = current_user
        """
    ).fetchone()
    if row is None:
        raise ImportError("database_role_rejected", "database role cannot be verified")
    session_user, current_user, session_super, current_super = row
    if current_super:
        raise ImportError("database_role_rejected", "superuser sessions are rejected")
    if current_user != ALLOWED_LOGIN:
        raise ImportError("database_role_rejected", "current_user must be sjv_api")
    if login_required:
        if session_super:
            raise ImportError("database_role_rejected", "superuser sessions are rejected")
        if session_user != ALLOWED_LOGIN:
            raise ImportError("database_role_rejected", "session_user must be sjv_api")
        if session_user in FORBIDDEN_LOGINS:
            raise ImportError("database_role_rejected", "this login role is rejected")
    return session_user, current_user


def connect_api(url):
    """Open a non-autocommit connection that logged in as sjv_api."""

    require_api_login_url(url)
    conn = psycopg.connect(normalize_database_url(url), autocommit=False)
    try:
        require_api_session(conn, login_required=True)
    except Exception:
        conn.close()
        raise
    return conn
