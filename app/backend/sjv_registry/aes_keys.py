"""Rotate and document meter AES keys. Envelopes stay unread here."""

from __future__ import annotations

import psycopg

from sjv_keys.meter_key import APP_KEK_PATH, METER_KEY_LENGTHS
from sjv_registry.audit import require_actor, require_reason, require_request_id, write_audit
from sjv_registry.errors import RegistryError
from sjv_registry.ops import (
    _assert_replayed_aes_identity,
    _lock_meters,
    _map_db_error,
    _require_aes_key,
    _require_aware,
    _wrap_aes_and_mac,
)

ROTATE_LOCK_NAMESPACE = 83422030
DOCUMENT_LOCK_NAMESPACE = 83422031
_ZERO_KEYS = frozenset({bytes(length) for length in METER_KEY_LENGTHS})


def _aes_audit_after(key_id, meter_id, valid_from, valid_to, certainty, origin):
    return {
        "id": key_id,
        "meter_id": meter_id,
        "aes_key_present": True,
        "valid_from": None if valid_from is None else valid_from.isoformat(),
        "valid_to": None if valid_to is None else valid_to.isoformat(),
        "validity_certainty": certainty,
        "validity_origin": origin,
    }


def _iso(value):
    if value is None:
        return None
    return value.isoformat()


def _open_key_meta(conn, meter_id):
    row = conn.execute(
        """
        SELECT id, valid_from, valid_to, validity_certainty, validity_origin,
               previous_key_id
          FROM public.sjv_meter_aes_key_open_meta(%s)
        """,
        (meter_id,),
    ).fetchone()
    if row is None:
        raise RegistryError("aes_key_not_found")
    return {
        "id": row[0],
        "valid_from": row[1],
        "valid_to": row[2],
        "validity_certainty": row[3],
        "validity_origin": row[4],
        "previous_key_id": row[5],
    }


def rotate_meter_aes_key(
    conn,
    *,
    meter_id,
    aes_key,
    valid_from,
    request_id,
    reason,
    actor_kind="system",
    actor_id=None,
    kek_path=APP_KEK_PATH,
):
    """Close the current documented interval and insert the next key version."""
    if isinstance(meter_id, bool) or not isinstance(meter_id, int) or meter_id <= 0:
        raise RegistryError("meter_not_found")
    aes_key = _require_aes_key(aes_key)
    if aes_key is None or aes_key in _ZERO_KEYS:
        raise RegistryError("invalid_aes_key")
    valid_from = _require_aware(valid_from, "invalid_aes_valid_from")
    request_id = require_request_id(request_id)
    reason = require_reason(reason)
    actor_kind, actor_id = require_actor(actor_kind, actor_id)
    try:
        with conn.transaction():
            conn.execute(
                "SELECT pg_catalog.pg_advisory_xact_lock(%s, hashtext(%s))",
                (ROTATE_LOCK_NAMESPACE, request_id),
            )
            existing = conn.execute(
                """
                SELECT after, reason, actor_kind, actor_id
                  FROM audit_logs
                 WHERE action = 'meter.aes.rotate'
                   AND request_id = %s
                """,
                (request_id,),
            ).fetchone()
            if existing is not None:
                after, stored_reason, stored_kind, stored_actor = existing
                if (
                    not isinstance(after, dict)
                    or after.get("meter_id") != meter_id
                    or after.get("valid_from") != valid_from.isoformat()
                    or stored_reason != reason
                    or stored_kind != actor_kind
                    or stored_actor != actor_id
                ):
                    raise RegistryError("request_id_conflict")
                _assert_replayed_aes_identity(
                    conn, after.get("id"), aes_key, kek_path
                )
                return after["id"]
            _lock_meters(conn, (meter_id,))
            previous = _open_key_meta(conn, meter_id)
            wrapped, replay_mac = _wrap_aes_and_mac(aes_key, kek_path)
            key_id = conn.execute(
                "SELECT public.sjv_meter_aes_key_rotate(%s, %s, %s, %s)",
                (meter_id, wrapped, valid_from, replay_mac),
            ).fetchone()[0]
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.aes.rotate",
                entity_type="meter_aes_keys",
                entity_id=key_id,
                before={
                    "id": previous["id"],
                    "meter_id": meter_id,
                    "aes_key_present": True,
                    "valid_from": _iso(previous["valid_from"]),
                    "valid_to": _iso(previous["valid_to"]),
                    "validity_certainty": previous["validity_certainty"],
                    "validity_origin": previous["validity_origin"],
                },
                after={
                    "id": key_id,
                    "meter_id": meter_id,
                    "previous_key_id": previous["id"],
                    "previous_valid_from": _iso(previous["valid_from"]),
                    "previous_valid_to": valid_from.isoformat(),
                    "previous_validity_origin": previous["validity_origin"],
                    "aes_key_present": True,
                    "valid_from": valid_from.isoformat(),
                    "valid_to": None,
                    "validity_certainty": "documented",
                    "validity_origin": "rotate",
                },
                reason=reason,
                request_id=request_id,
            )
    except RegistryError:
        raise
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    return key_id


def document_meter_aes_validity(
    conn,
    *,
    meter_id,
    valid_from,
    request_id,
    reason,
    actor_kind="system",
    actor_id=None,
):
    """Record a documented start for an undocumented open key. Does not invent time."""
    if isinstance(meter_id, bool) or not isinstance(meter_id, int) or meter_id <= 0:
        raise RegistryError("meter_not_found")
    valid_from = _require_aware(valid_from, "invalid_aes_valid_from")
    request_id = require_request_id(request_id)
    reason = require_reason(reason)
    actor_kind, actor_id = require_actor(actor_kind, actor_id)
    try:
        with conn.transaction():
            conn.execute(
                "SELECT pg_catalog.pg_advisory_xact_lock(%s, hashtext(%s))",
                (DOCUMENT_LOCK_NAMESPACE, request_id),
            )
            existing = conn.execute(
                """
                SELECT after, reason, actor_kind, actor_id
                  FROM audit_logs
                 WHERE action = 'meter.aes.document_validity'
                   AND request_id = %s
                """,
                (request_id,),
            ).fetchone()
            if existing is not None:
                after, stored_reason, stored_kind, stored_actor = existing
                if (
                    not isinstance(after, dict)
                    or after.get("meter_id") != meter_id
                    or after.get("valid_from") != valid_from.isoformat()
                    or stored_reason != reason
                    or stored_kind != actor_kind
                    or stored_actor != actor_id
                ):
                    raise RegistryError("request_id_conflict")
                return after["id"]
            _lock_meters(conn, (meter_id,))
            key_id = conn.execute(
                "SELECT public.sjv_meter_aes_key_document_validity(%s, %s)",
                (meter_id, valid_from),
            ).fetchone()[0]
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.aes.document_validity",
                entity_type="meter_aes_keys",
                entity_id=key_id,
                before={
                    "id": key_id,
                    "meter_id": meter_id,
                    "aes_key_present": True,
                    "validity_certainty": "undocumented",
                },
                after=_aes_audit_after(
                    key_id, meter_id, valid_from, None, "documented", "documented"
                ),
                reason=reason,
                request_id=request_id,
            )
    except RegistryError:
        raise
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    return key_id
