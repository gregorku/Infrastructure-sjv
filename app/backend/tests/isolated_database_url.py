"""Refuse production or unidentified database URLs before any SQL.

Isolated schema harness URLs use host sjv-alembic-pg-<32-hex-run-id> and user
sjv_bootstrap. MQTT collector harness URLs use host sjv-mqtt-pg-<10-hex-run-id>.
"""

from __future__ import annotations

import os
import re
from urllib.parse import unquote, urlparse

SCHEMA_HOST_PREFIX = "sjv-alembic-pg-"
MQTT_HOST_PREFIX = "sjv-mqtt-pg-"
SCHEMA_RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MQTT_RUN_ID_RE = re.compile(r"^[0-9a-f]{10}$")
FORBIDDEN_HOSTS = frozenset(
    {
        "sjv-postgresql",
        "sjv-mosquitto",
        "localhost",
        "127.0.0.1",
        "::1",
    }
)
FORBIDDEN_DATABASES = frozenset({"postgres", "template0", "template1"})


def fail(message):
    raise SystemExit(message)


def isolated_database_url(
    allowed_databases,
    *,
    host_prefix=SCHEMA_HOST_PREFIX,
    run_id_re=SCHEMA_RUN_ID_RE,
    raw=None,
):
    if raw is None:
        raw = os.environ.get("SJV_DATABASE_URL")
    if raw is None or str(raw).strip() == "":
        fail("SJV_DATABASE_URL is missing")
    url = str(raw).replace("postgresql+psycopg://", "postgresql://", 1)
    parsed = urlparse(url)
    user = unquote(parsed.username or "")
    host = (parsed.hostname or "").lower()
    database = unquote((parsed.path or "").lstrip("/"))
    allowed = frozenset(allowed_databases)
    if parsed.scheme != "postgresql":
        fail(f"refusing non-PostgreSQL URL scheme {parsed.scheme!r}")
    if user != "sjv_bootstrap":
        fail(f"refusing database user {user!r}; isolated tests require sjv_bootstrap")
    if not host:
        fail("refusing database URL without a host")
    if host in FORBIDDEN_HOSTS:
        fail(f"refusing production or local database host {host!r}")
    if not host.startswith(host_prefix) or host == host_prefix:
        fail(
            "refusing database host "
            f"{host!r}; expected isolated container {host_prefix}<run-id>"
        )
    run_id = host[len(host_prefix) :]
    if not run_id_re.fullmatch(run_id):
        fail(f"refusing database host {host!r}; run-id is not isolated")
    if parsed.port not in (None, 5432):
        fail(f"refusing database port {parsed.port!r}")
    if parsed.query or parsed.fragment:
        fail("refusing database URL with query or fragment")
    if database in FORBIDDEN_DATABASES or database not in allowed:
        fail(
            f"refusing database {database!r}; expected an isolated test database"
        )
    return url


def isolated_schema_url(allowed_databases, raw=None):
    return isolated_database_url(
        allowed_databases,
        host_prefix=SCHEMA_HOST_PREFIX,
        run_id_re=SCHEMA_RUN_ID_RE,
        raw=raw,
    )


def isolated_mqtt_url(allowed_databases, raw=None):
    return isolated_database_url(
        allowed_databases,
        host_prefix=MQTT_HOST_PREFIX,
        run_id_re=MQTT_RUN_ID_RE,
        raw=raw,
    )
