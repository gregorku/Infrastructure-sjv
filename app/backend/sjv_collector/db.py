"""Collector database connections. One connection belongs to one worker."""

from __future__ import annotations

import logging

import psycopg

logger = logging.getLogger("sjv_collector.db")


def connect_collector(database_url: str):
    """Open an autocommit connection and assume ``sjv_collector``."""

    conn = psycopg.connect(database_url, autocommit=True)
    try:
        ensure_collector_role(conn)
    except Exception:
        conn.close()
        raise
    return conn


def ensure_collector_role(conn) -> None:
    role = conn.execute("SELECT current_user").fetchone()[0]
    if role == "sjv_collector":
        _require_autocommit(conn)
        return
    conn.execute("SET ROLE sjv_collector")
    assumed = conn.execute("SELECT current_user").fetchone()[0]
    if assumed != "sjv_collector":
        raise PermissionError(f"could not assume sjv_collector (was {role})")
    _require_autocommit(conn)


def _require_autocommit(conn) -> None:
    if not getattr(conn, "autocommit", False):
        raise RuntimeError("collector connections require autocommit")


def connection_unusable(conn) -> bool:
    if conn is None:
        return True
    closed = getattr(conn, "closed", False)
    return bool(closed)


def close_quietly(conn) -> None:
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        logger.exception("event=db_close_failed")


def reconnect_collector(database_url: str, conn):
    close_quietly(conn)
    return connect_collector(database_url)
