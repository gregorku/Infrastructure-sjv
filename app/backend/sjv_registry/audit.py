"""Append-only audit rows for registry operations. AES and KEK stay out."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from psycopg.types.json import Json

from sjv_registry.errors import RegistryError

_SECRET_KEYS = frozenset(
    {
        "aes",
        "aes_key",
        "aes_key_enc",
        "aes_key_fingerprint",
        "kek",
        "meter_aes",
        "plaintext",
        "replay_mac",
        "aes_replay_mac",
    }
)


def require_request_id(request_id):
    if not isinstance(request_id, str) or request_id.strip() == "":
        raise RegistryError("invalid_request_id")
    return request_id.strip()


def require_reason(reason):
    if not isinstance(reason, str) or reason.strip() == "":
        raise RegistryError("invalid_reason")
    return reason.strip()


def require_actor(actor_kind, actor_id):
    if actor_kind not in ("user", "device", "system"):
        raise RegistryError("invalid_actor")
    if actor_kind == "user" and (isinstance(actor_id, bool) or not isinstance(actor_id, int)):
        raise RegistryError("invalid_actor")
    if actor_id is not None and (isinstance(actor_id, bool) or not isinstance(actor_id, int)):
        raise RegistryError("invalid_actor")
    return actor_kind, actor_id


def json_ready(value):
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if str(key).lower() in _SECRET_KEYS:
                raise RegistryError("audit_contains_secret")
            cleaned[str(key)] = json_ready(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, timedelta):
        # psycopg returns PostgreSQL interval as timedelta. Store whole seconds
        # so the audit JSON does not depend on interval text rendering.
        total = value.total_seconds()
        if value.microseconds or total != int(total):
            raise RegistryError("invalid_interval")
        return int(total)
    if isinstance(value, (bytes, bytearray)):
        raise RegistryError("audit_contains_secret")
    return value


def write_audit(
    conn,
    *,
    actor_kind,
    actor_id,
    action,
    entity_type,
    entity_id,
    before,
    after,
    reason,
    request_id,
):
    actor_kind, actor_id = require_actor(actor_kind, actor_id)
    request_id = require_request_id(request_id)
    reason = require_reason(reason)
    if not isinstance(action, str) or action.strip() == "":
        raise RegistryError("invalid_action")
    conn.execute(
        """
        INSERT INTO audit_logs (
            actor_kind, actor_id, action, entity_type, entity_id,
            before, after, reason, request_id
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            actor_kind,
            actor_id,
            action.strip(),
            entity_type,
            str(entity_id),
            None if before is None else Json(json_ready(before)),
            None if after is None else Json(json_ready(after)),
            reason,
            request_id,
        ),
    )
