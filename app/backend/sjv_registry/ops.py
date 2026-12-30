"""Transactional meter registration, installation, removal and replacement.

Lock order follows the existing schema:
apartments.id ascending, then meters.id ascending, then installation rows.
Ingress already locks meters before open installations. Apartment child
inserts take the apartment row first (revision 0032).
AES is wrapped with sjv_keys before the first meter_aes_keys insert.
This module never reads encrypted envelopes and never writes
aes_key_fingerprint. Replay of the same request_id compares a keyed
MAC of the AES key, not the stored envelope. A historical AES
registration whose identity cannot be verified after migration 0040
is request_id_conflict. The stored envelope is not decrypted for replay.
"""

from __future__ import annotations

import hmac
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

import psycopg

from sjv_keys.meter_key import (
    APP_KEK_PATH,
    METER_KEY_LENGTHS,
    REPLAY_MAC_LENGTH,
    MeterKeyError,
    encrypt_meter_key,
    load_kek,
    meter_aes_replay_mac,
)
from sjv_registry.audit import (
    require_actor,
    require_reason,
    require_request_id,
    write_audit,
)
from sjv_registry.errors import RegistryError
from sjv_registry.identity import (
    normalize_display_name,
    normalize_display_order,
    normalize_manufacturer_code,
    normalize_medium,
    normalize_nameplate_serial,
    normalize_optional_text,
    normalize_status,
    normalize_uint8,
    normalize_wmbus_id,
    resolve_meter_key,
)

_UNSET = object()

NAMEPLATE_STREAM = "nameplate"
REGISTER_LOCK_NAMESPACE = 83422029
_REGISTER_COMPARE_KEYS = (
    "manufacturer_code",
    "wmbus_id",
    "wmbus_version",
    "wmbus_type",
    "meter_key_hex",
    "driver",
    "model",
    "medium",
    "primary_register",
    "unit",
    "status",
    "aes_key_present",
    "aes_validity_certainty",
    "aes_valid_from",
    "nameplate_serial",
    "note",
    "dedup_window",
    "max_flow_per_hour",
)


def _require_aware(value, code):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise RegistryError(code)
    return value


def _require_numeric(value, code):
    if isinstance(value, bool) or value is None:
        raise RegistryError(code)
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError, ArithmeticError):
        raise RegistryError(code) from None
    if not number.is_finite():
        raise RegistryError(code)
    return number


def _require_optional_numeric(value, code):
    if value is None:
        return None
    return _require_numeric(value, code)


def _map_db_error(exc):
    sqlstate = getattr(exc, "sqlstate", None)
    if sqlstate == "23505":
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", "") or ""
        if "wmbus" in constraint:
            return RegistryError("duplicate_wmbus_id")
        if "meter_key" in constraint:
            return RegistryError("duplicate_meter_key")
        if "external" in constraint:
            return RegistryError("duplicate_nameplate_serial")
        if "meter_register_request_id" in constraint:
            return RegistryError("request_id_conflict")
        if "meter_aes_keys_open" in constraint:
            return RegistryError("aes_key_already_present")
        if "meter_aes" in constraint:
            return RegistryError("request_id_conflict")
        if "already has an AES key" in str(exc):
            return RegistryError("aes_key_already_present")
        if "open_apartment_display_order" in constraint:
            return RegistryError("duplicate_display_order")
        return RegistryError("duplicate_identity")
    if sqlstate == "23P01":
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", "") or ""
        if "meter_aes" in constraint:
            return RegistryError("overlapping_aes_key_interval")
        return RegistryError("overlapping_installation")
    if sqlstate == "42501":
        return RegistryError("permission_denied")
    if sqlstate == "P0002":
        return RegistryError("meter_not_found")
    if sqlstate in ("23514", "23503", "P0001"):
        message = str(exc)
        if "undocumented" in message:
            return RegistryError("undocumented_validity")
        if "valid_from must be after" in message:
            return RegistryError("invalid_aes_key_sequence")
        return RegistryError("constraint_violation")
    return RegistryError("database_error")


def _wrap_aes(aes_key, kek_path):
    wrapped, _replay_mac = _wrap_aes_and_mac(aes_key, kek_path)
    return wrapped


def _wrap_aes_and_mac(aes_key, kek_path):
    if aes_key is None:
        return None, None
    if not isinstance(aes_key, (bytes, bytearray)) or len(aes_key) not in METER_KEY_LENGTHS:
        raise RegistryError("invalid_aes_key")
    key = bytes(aes_key)
    try:
        kek = load_kek(kek_path)
        return encrypt_meter_key(kek, key), meter_aes_replay_mac(kek, key)
    except MeterKeyError as exc:
        raise RegistryError(exc.code) from None


def _aes_replay_mac(aes_key, kek_path):
    if aes_key is None:
        return None
    try:
        kek = load_kek(kek_path)
        return meter_aes_replay_mac(kek, bytes(aes_key))
    except MeterKeyError as exc:
        raise RegistryError(exc.code) from None


def _assert_replayed_aes_identity(conn, key_id, aes_key, kek_path):
    if isinstance(key_id, bool) or not isinstance(key_id, int) or key_id <= 0:
        raise RegistryError("request_id_conflict")
    try:
        stored = conn.execute(
            "SELECT public.sjv_meter_aes_key_replay_mac(%s)",
            (key_id,),
        ).fetchone()
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    if stored is None or stored[0] is None:
        raise RegistryError("request_id_conflict")
    stored_mac = bytes(stored[0])
    presented = _aes_replay_mac(aes_key, kek_path)
    if (
        presented is None
        or len(stored_mac) != REPLAY_MAC_LENGTH
        or len(presented) != REPLAY_MAC_LENGTH
        or not hmac.compare_digest(stored_mac, presented)
    ):
        raise RegistryError("request_id_conflict")


def _lock_apartments(conn, apartment_ids):
    for apartment_id in sorted({item for item in apartment_ids if item is not None}):
        row = conn.execute(
            """
            SELECT id, deleted_at
              FROM apartments
             WHERE id = %s
             FOR UPDATE
            """,
            (apartment_id,),
        ).fetchone()
        if row is None:
            raise RegistryError("apartment_not_found")
        if row[1] is not None:
            raise RegistryError("apartment_deleted")


def _lock_meters(conn, meter_ids):
    ids = []
    seen = set()
    for meter_id in meter_ids:
        if meter_id is None:
            continue
        if isinstance(meter_id, bool) or not isinstance(meter_id, int) or meter_id <= 0:
            raise RegistryError("meter_not_found")
        if meter_id not in seen:
            seen.add(meter_id)
            ids.append(meter_id)
    if not ids:
        return {}
    try:
        rows = conn.execute(
            """
            SELECT meter_id, status, manufacturer_code, wmbus_id
              FROM public.sjv_registry_lock_meters(%s)
            """,
            (ids,),
        ).fetchall()
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    locked = {}
    for row in rows:
        locked[row[0]] = {
            "id": row[0],
            "status": row[1],
            "manufacturer_code": row[2],
            "wmbus_id": row[3],
        }
    for meter_id in ids:
        if meter_id not in locked:
            raise RegistryError("meter_not_found")
    return locked


def _lock_installation(conn, installation_id):
    row = conn.execute(
        """
        SELECT id, meter_id, apartment_id, installed_at, removed_at,
               initial_value, final_value, reason, seal_number, location,
               display_name, display_order
          FROM meter_installations
         WHERE id = %s
         FOR UPDATE
        """,
        (installation_id,),
    ).fetchone()
    if row is None:
        raise RegistryError("installation_not_found")
    return {
        "id": row[0],
        "meter_id": row[1],
        "apartment_id": row[2],
        "installed_at": row[3],
        "removed_at": row[4],
        "initial_value": row[5],
        "final_value": row[6],
        "reason": row[7],
        "seal_number": row[8],
        "location": row[9],
        "display_name": row[10],
        "display_order": row[11],
    }


def _open_installation_preview(conn, meter_id):
    row = conn.execute(
        """
        SELECT id, apartment_id
          FROM meter_installations
         WHERE meter_id = %s
           AND removed_at IS NULL
        """,
        (meter_id,),
    ).fetchone()
    if row is None:
        return None
    return {"id": row[0], "apartment_id": row[1]}


def _open_installation_id(conn, meter_id):
    preview = _open_installation_preview(conn, meter_id)
    return None if preview is None else preview["id"]


def _nameplate_stream_id(conn):
    row = conn.execute(
        "SELECT id FROM source_streams WHERE code = %s",
        (NAMEPLATE_STREAM,),
    ).fetchone()
    if row is None:
        raise RegistryError("nameplate_stream_missing")
    return row[0]


def _normalize_dedup_window(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise RegistryError("invalid_dedup_window")
    if isinstance(value, timedelta):
        total = value.total_seconds()
        if value.microseconds or total != int(total):
            raise RegistryError("invalid_dedup_window")
        seconds = int(total)
    elif isinstance(value, int):
        seconds = value
    else:
        raise RegistryError("invalid_dedup_window")
    if seconds < 0:
        raise RegistryError("invalid_dedup_window")
    return seconds


def _canonical_max_flow(value):
    if value is None:
        return None
    number = _require_numeric(value, "invalid_max_flow_per_hour")
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0", "+0"):
        return "0"
    return text


def _require_aes_key(aes_key):
    if aes_key is None:
        return None
    if not isinstance(aes_key, (bytes, bytearray)) or len(aes_key) not in METER_KEY_LENGTHS:
        raise RegistryError("invalid_aes_key")
    return bytes(aes_key)


def _meter_audit_after(meter_id, payload, aes_present, aes_certainty, aes_valid_from):
    return {
        "id": meter_id,
        "manufacturer_code": payload["manufacturer_code"],
        "wmbus_id": payload["wmbus_id"],
        "wmbus_version": payload["wmbus_version"],
        "wmbus_type": payload["wmbus_type"],
        "meter_key_hex": payload["meter_key"].hex(),
        "driver": payload["driver"],
        "model": payload["model"],
        "medium": payload["medium"],
        "primary_register": payload["primary_register"],
        "unit": payload["unit"],
        "status": payload["status"],
        "aes_key_present": aes_present,
        "aes_validity_certainty": aes_certainty,
        "aes_valid_from": None if aes_valid_from is None else aes_valid_from.isoformat(),
        "nameplate_serial": payload["nameplate_serial"],
        "note": payload["note"],
        "dedup_window": payload["dedup_window"],
        "max_flow_per_hour": payload["max_flow_per_hour"],
    }


def _usable_meter_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _replay_registered_meter(
    conn, stored, payload, reason, actor_kind, actor_id, aes_present, aes_certainty, aes_valid_from
):
    after, stored_reason, stored_kind, stored_actor = stored
    if not isinstance(after, dict):
        raise RegistryError("request_id_conflict")
    meter_id = _usable_meter_id(after.get("id"))
    if meter_id is None:
        raise RegistryError("request_id_conflict")
    expected = _meter_audit_after(
        meter_id, payload, aes_present, aes_certainty, aes_valid_from
    )
    for key in _REGISTER_COMPARE_KEYS:
        if key not in after or after[key] != expected[key]:
            raise RegistryError("request_id_conflict")
    if stored_reason != reason or stored_kind != actor_kind or stored_actor != actor_id:
        raise RegistryError("request_id_conflict")
    row = conn.execute("SELECT id FROM meters WHERE id = %s", (meter_id,)).fetchone()
    if row is None:
        raise RegistryError("request_id_conflict")
    return meter_id


def register_meter(
    conn,
    *,
    manufacturer_code,
    wmbus_id,
    nameplate_serial,
    medium,
    request_id,
    reason,
    actor_kind="system",
    actor_id=None,
    wmbus_version=None,
    wmbus_type=None,
    meter_key=None,
    driver=None,
    model=None,
    primary_register=None,
    unit=None,
    aes_key=None,
    aes_valid_from=None,
    kek_path=APP_KEK_PATH,
    dedup_window=None,
    max_flow_per_hour=None,
    status="active",
    note=None,
):
    """Insert meters + nameplate serial + audit in one transaction."""
    payload = {
        "manufacturer_code": normalize_manufacturer_code(manufacturer_code),
        "wmbus_id": normalize_wmbus_id(wmbus_id),
        "nameplate_serial": normalize_nameplate_serial(nameplate_serial),
        "medium": normalize_medium(medium),
        "wmbus_version": normalize_uint8(wmbus_version, "invalid_wmbus_version"),
        "wmbus_type": normalize_uint8(wmbus_type, "invalid_wmbus_type"),
        "driver": normalize_optional_text(driver, "invalid_driver"),
        "model": normalize_optional_text(model, "invalid_model"),
        "primary_register": normalize_optional_text(
            primary_register, "invalid_primary_register"
        ),
        "unit": normalize_optional_text(unit, "invalid_unit"),
        "status": normalize_status(status),
        "note": normalize_optional_text(note, "invalid_note"),
        "dedup_window": _normalize_dedup_window(dedup_window),
        "max_flow_per_hour": _canonical_max_flow(max_flow_per_hour),
    }
    payload["meter_key"] = resolve_meter_key(
        payload["manufacturer_code"],
        payload["wmbus_id"],
        payload["wmbus_version"],
        payload["wmbus_type"],
        meter_key,
    )
    request_id = require_request_id(request_id)
    reason = require_reason(reason)
    actor_kind, actor_id = require_actor(actor_kind, actor_id)
    aes_key = _require_aes_key(aes_key)
    aes_present = aes_key is not None
    if aes_valid_from is not None:
        aes_valid_from = _require_aware(aes_valid_from, "invalid_aes_valid_from")
    if aes_key is None and aes_valid_from is not None:
        raise RegistryError("invalid_aes_valid_from")
    aes_certainty = None
    if aes_present:
        aes_certainty = "documented" if aes_valid_from is not None else "undocumented"
    stored_dedup = (
        None
        if payload["dedup_window"] is None
        else timedelta(seconds=payload["dedup_window"])
    )
    stored_flow = (
        None
        if payload["max_flow_per_hour"] is None
        else Decimal(payload["max_flow_per_hour"])
    )
    meter_id = None
    try:
        # Default psycopg isolation is READ COMMITTED. After waiting on the
        # request_id advisory lock, a later lookup therefore sees a commit that
        # finished while this transaction was blocked. The audit chain trigger
        # also requires READ COMMITTED.
        with conn.transaction():
            conn.execute(
                "SELECT pg_catalog.pg_advisory_xact_lock(%s, hashtext(%s))",
                (REGISTER_LOCK_NAMESPACE, request_id),
            )
            existing = conn.execute(
                """
                SELECT after, reason, actor_kind, actor_id
                  FROM audit_logs
                 WHERE action = 'meter.register'
                   AND request_id = %s
                """,
                (request_id,),
            ).fetchone()
            if existing is not None:
                meter_id = _replay_registered_meter(
                    conn,
                    existing,
                    payload,
                    reason,
                    actor_kind,
                    actor_id,
                    aes_present,
                    aes_certainty,
                    aes_valid_from,
                )
                if aes_present:
                    # Pre-0040 register audits have no meter.aes.insert row and
                    # migrated keys have replay_mac NULL. Identity cannot be
                    # proven without decrypting the historical envelope.
                    inserted = conn.execute(
                        """
                        SELECT after
                          FROM audit_logs
                         WHERE action = 'meter.aes.insert'
                           AND request_id = %s
                        """,
                        (request_id,),
                    ).fetchone()
                    after = None if inserted is None else inserted[0]
                    if (
                        not isinstance(after, dict)
                        or after.get("meter_id") != meter_id
                    ):
                        raise RegistryError("request_id_conflict")
                    _assert_replayed_aes_identity(
                        conn, after.get("id"), aes_key, kek_path
                    )
                return meter_id
            wrapped, replay_mac = _wrap_aes_and_mac(aes_key, kek_path)
            meter_id = conn.execute(
                """
                INSERT INTO meters (
                    manufacturer_code, wmbus_id, wmbus_version, wmbus_type,
                    meter_key, driver, model, medium, primary_register, unit,
                    dedup_window, max_flow_per_hour, status, note
                )
                VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
                RETURNING id
                """,
                (
                    payload["manufacturer_code"],
                    payload["wmbus_id"],
                    payload["wmbus_version"],
                    payload["wmbus_type"],
                    payload["meter_key"],
                    payload["driver"],
                    payload["model"],
                    payload["medium"],
                    payload["primary_register"],
                    payload["unit"],
                    stored_dedup,
                    stored_flow,
                    payload["status"],
                    payload["note"],
                ),
            ).fetchone()[0]
            key_id = None
            if wrapped is not None:
                key_id = conn.execute(
                    """
                    SELECT public.sjv_meter_aes_key_insert(%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        meter_id,
                        wrapped,
                        aes_valid_from,
                        aes_certainty,
                        "register",
                        replay_mac,
                    ),
                ).fetchone()[0]
            stream_id = _nameplate_stream_id(conn)
            external_id = conn.execute(
                """
                INSERT INTO meter_external_ids (
                    meter_id, source_stream_id, external_id
                )
                VALUES (%s, %s, %s)
                RETURNING id
                """,
                (meter_id, stream_id, payload["nameplate_serial"]),
            ).fetchone()[0]
            after = _meter_audit_after(
                meter_id, payload, aes_present, aes_certainty, aes_valid_from
            )
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.register",
                entity_type="meters",
                entity_id=meter_id,
                before=None,
                after=after,
                reason=reason,
                request_id=request_id,
            )
            if key_id is not None:
                write_audit(
                    conn,
                    actor_kind=actor_kind,
                    actor_id=actor_id,
                    action="meter.aes.insert",
                    entity_type="meter_aes_keys",
                    entity_id=key_id,
                    before=None,
                    after={
                        "id": key_id,
                        "meter_id": meter_id,
                        "aes_key_present": True,
                        "valid_from": None if aes_valid_from is None else aes_valid_from.isoformat(),
                        "valid_to": None,
                        "validity_certainty": aes_certainty,
                        "validity_origin": "register",
                    },
                    reason=reason,
                    request_id=request_id,
                )
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.nameplate.bind",
                entity_type="meter_external_ids",
                entity_id=external_id,
                before=None,
                after={
                    "id": external_id,
                    "meter_id": meter_id,
                    "source_stream": NAMEPLATE_STREAM,
                    "external_id": payload["nameplate_serial"],
                },
                reason=reason,
                request_id=request_id,
            )
    except RegistryError:
        raise
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    return meter_id


def install_meter(
    conn,
    *,
    meter_id,
    apartment_id,
    installed_at,
    initial_value,
    reason,
    request_id,
    actor_kind="system",
    actor_id=None,
    location=None,
    seal_number=None,
    created_by=None,
    display_name=None,
    display_order=None,
):
    """Open a new installation. History of earlier installations stays.

    ``initial_value`` may be None only on the first historical installation of
    a meter, when the original mounted reading is undocumented. None is stored
    as NULL and is not replaced by zero. Any later installation requires a
    finite number. A provided value is still validated as a finite number.
    Replacement keeps requiring a numeric initial_value.
    ``display_name`` and ``display_order`` name the measuring position.
    They are distinct from ``location``, which stays the physical place.
    """
    installed_at = _require_aware(installed_at, "invalid_installed_at")
    initial_value = _require_optional_numeric(initial_value, "invalid_initial_value")
    reason = require_reason(reason)
    require_request_id(request_id)
    require_actor(actor_kind, actor_id)
    location = normalize_optional_text(location, "invalid_location")
    seal_number = normalize_optional_text(seal_number, "invalid_seal_number")
    display_name = normalize_display_name(display_name)
    display_order = normalize_display_order(display_order)
    try:
        with conn.transaction():
            apartment_ids = [apartment_id]
            preview = _open_installation_preview(conn, meter_id)
            if preview is not None:
                apartment_ids.append(preview["apartment_id"])
            _lock_apartments(conn, apartment_ids)
            meters = _lock_meters(conn, (meter_id,))
            if meters[meter_id]["status"] != "active":
                raise RegistryError("meter_not_active")
            if initial_value is None:
                prior = conn.execute(
                    """
                    SELECT 1
                      FROM meter_installations
                     WHERE meter_id = %s
                     LIMIT 1
                    """,
                    (meter_id,),
                ).fetchone()
                if prior is not None:
                    raise RegistryError("invalid_initial_value")
            open_id = _open_installation_id(conn, meter_id)
            if open_id is not None:
                _lock_installation(conn, open_id)
                raise RegistryError("installation_already_open")
            installation_id = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, location, display_name, display_order,
                    installed_at, initial_value, reason, seal_number, created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    meter_id,
                    apartment_id,
                    location,
                    display_name,
                    display_order,
                    installed_at,
                    initial_value,
                    reason,
                    seal_number,
                    created_by if created_by is not None else actor_id,
                ),
            ).fetchone()[0]
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.install",
                entity_type="meter_installations",
                entity_id=installation_id,
                before=None,
                after={
                    "id": installation_id,
                    "meter_id": meter_id,
                    "apartment_id": apartment_id,
                    "installed_at": installed_at,
                    "initial_value": initial_value,
                    "reason": reason,
                    "location": location,
                    "display_name": display_name,
                    "display_order": display_order,
                    "seal_number": seal_number,
                },
                reason=reason,
                request_id=request_id,
            )
    except RegistryError:
        raise
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    return installation_id


def remove_meter(
    conn,
    *,
    meter_id,
    removed_at,
    final_value,
    reason,
    request_id,
    actor_kind="system",
    actor_id=None,
):
    """Close the open installation. The meters row and history stay."""
    removed_at = _require_aware(removed_at, "invalid_removed_at")
    final_value = _require_numeric(final_value, "invalid_final_value")
    reason = require_reason(reason)
    require_request_id(request_id)
    require_actor(actor_kind, actor_id)
    try:
        with conn.transaction():
            preview = _open_installation_preview(conn, meter_id)
            if preview is None:
                raise RegistryError("no_open_installation")
            _lock_apartments(conn, (preview["apartment_id"],))
            meters = _lock_meters(conn, (meter_id,))
            open_id = _open_installation_id(conn, meter_id)
            if open_id is None:
                raise RegistryError("no_open_installation")
            installation = _lock_installation(conn, open_id)
            if installation["apartment_id"] != preview["apartment_id"]:
                raise RegistryError("constraint_violation")
            if installation["removed_at"] is not None:
                raise RegistryError("no_open_installation")
            conn.execute(
                """
                UPDATE meter_installations
                   SET removed_at = %s,
                       final_value = %s
                 WHERE id = %s
                """,
                (removed_at, final_value, open_id),
            )
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.remove",
                entity_type="meter_installations",
                entity_id=open_id,
                before={
                    "id": open_id,
                    "meter_id": meter_id,
                    "apartment_id": installation["apartment_id"],
                    "installed_at": installation["installed_at"],
                    "removed_at": None,
                    "final_value": installation["final_value"],
                    "display_name": installation["display_name"],
                    "display_order": installation["display_order"],
                    "status": meters[meter_id]["status"],
                },
                after={
                    "id": open_id,
                    "meter_id": meter_id,
                    "apartment_id": installation["apartment_id"],
                    "removed_at": removed_at,
                    "final_value": final_value,
                    "display_name": installation["display_name"],
                    "display_order": installation["display_order"],
                },
                reason=reason,
                request_id=request_id,
            )
    except RegistryError:
        raise
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    return open_id


def replace_meter(
    conn,
    *,
    old_meter_id,
    new_meter_id,
    performed_at,
    performed_by,
    reason,
    final_value,
    initial_value,
    request_id,
    created_by,
    actor_kind="system",
    actor_id=None,
    location=None,
    seal_number=None,
    note=None,
    display_name=_UNSET,
    display_order=_UNSET,
):
    """Close the old installation and open the new one in one transaction.

    Replacement still requires a numeric ``final_value`` of the old meter and
    a numeric ``initial_value`` of the new meter. NULL is rejected here and by
    the existing replacement integrity trigger. The closed installation keeps
    its original display name and order. The new installation inherits those
    values unless the caller supplies an explicit replacement. A historical
    installation with a missing display name or order cannot silently create
    a new installation with incomplete designation; both values must then be
    supplied explicitly.
    """
    if old_meter_id == new_meter_id:
        raise RegistryError("replacement_same_meter")
    performed_at = _require_aware(performed_at, "invalid_performed_at")
    final_value = _require_numeric(final_value, "invalid_final_value")
    initial_value = _require_numeric(initial_value, "invalid_initial_value")
    reason = require_reason(reason)
    require_request_id(request_id)
    require_actor(actor_kind, actor_id)
    performed_by = normalize_optional_text(performed_by, "invalid_performed_by")
    if performed_by is None:
        raise RegistryError("invalid_performed_by")
    if isinstance(created_by, bool) or not isinstance(created_by, int):
        raise RegistryError("invalid_created_by")
    location = normalize_optional_text(location, "invalid_location")
    seal_number = normalize_optional_text(seal_number, "invalid_seal_number")
    note = normalize_optional_text(note, "invalid_note")
    if display_name is not _UNSET:
        display_name = normalize_display_name(display_name)
    if display_order is not _UNSET:
        display_order = normalize_display_order(display_order)
    try:
        with conn.transaction():
            old_preview = _open_installation_preview(conn, old_meter_id)
            if old_preview is None:
                raise RegistryError("no_open_installation")
            apartment_ids = [old_preview["apartment_id"]]
            new_preview = _open_installation_preview(conn, new_meter_id)
            if new_preview is not None:
                apartment_ids.append(new_preview["apartment_id"])
            _lock_apartments(conn, apartment_ids)
            meters = _lock_meters(conn, (old_meter_id, new_meter_id))
            if meters[new_meter_id]["status"] != "active":
                raise RegistryError("meter_not_active")
            open_id = _open_installation_id(conn, old_meter_id)
            if open_id is None or open_id != old_preview["id"]:
                raise RegistryError("no_open_installation")
            installation = _lock_installation(conn, open_id)
            if installation["removed_at"] is not None:
                raise RegistryError("no_open_installation")
            if installation["apartment_id"] != old_preview["apartment_id"]:
                raise RegistryError("constraint_violation")
            apartment_id = installation["apartment_id"]
            new_open_id = _open_installation_id(conn, new_meter_id)
            if new_open_id is not None:
                _lock_installation(conn, new_open_id)
                raise RegistryError("installation_already_open")
            new_display_name = (
                installation["display_name"]
                if display_name is _UNSET
                else display_name
            )
            new_display_order = (
                installation["display_order"]
                if display_order is _UNSET
                else display_order
            )
            if new_display_name is None:
                raise RegistryError("invalid_display_name")
            if new_display_order is None:
                raise RegistryError("invalid_display_order")
            conn.execute(
                """
                UPDATE meter_installations
                   SET removed_at = %s,
                       final_value = %s
                 WHERE id = %s
                """,
                (performed_at, final_value, open_id),
            )
            new_installation_id = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, location, display_name, display_order,
                    installed_at, initial_value, reason, seal_number, created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    new_meter_id,
                    apartment_id,
                    location,
                    new_display_name,
                    new_display_order,
                    performed_at,
                    initial_value,
                    reason,
                    seal_number,
                    created_by,
                ),
            ).fetchone()[0]
            event_id = conn.execute(
                """
                INSERT INTO meter_replacement_events (
                    performed_at, performed_by, reason,
                    old_installation_id, new_installation_id,
                    note, created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    performed_at,
                    performed_by,
                    reason,
                    open_id,
                    new_installation_id,
                    note,
                    created_by,
                ),
            ).fetchone()[0]
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.replace.close",
                entity_type="meter_installations",
                entity_id=open_id,
                before={
                    "id": open_id,
                    "meter_id": old_meter_id,
                    "removed_at": None,
                    "final_value": installation["final_value"],
                    "display_name": installation["display_name"],
                    "display_order": installation["display_order"],
                },
                after={
                    "id": open_id,
                    "meter_id": old_meter_id,
                    "removed_at": performed_at,
                    "final_value": final_value,
                    "display_name": installation["display_name"],
                    "display_order": installation["display_order"],
                },
                reason=reason,
                request_id=request_id,
            )
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.replace.open",
                entity_type="meter_installations",
                entity_id=new_installation_id,
                before=None,
                after={
                    "id": new_installation_id,
                    "meter_id": new_meter_id,
                    "apartment_id": apartment_id,
                    "installed_at": performed_at,
                    "initial_value": initial_value,
                    "reason": reason,
                    "location": location,
                    "display_name": new_display_name,
                    "display_order": new_display_order,
                    "seal_number": seal_number,
                },
                reason=reason,
                request_id=request_id,
            )
            write_audit(
                conn,
                actor_kind=actor_kind,
                actor_id=actor_id,
                action="meter.replace",
                entity_type="meter_replacement_events",
                entity_id=event_id,
                before=None,
                after={
                    "id": event_id,
                    "performed_at": performed_at,
                    "performed_by": performed_by,
                    "reason": reason,
                    "old_installation_id": open_id,
                    "new_installation_id": new_installation_id,
                    "old_meter_id": old_meter_id,
                    "new_meter_id": new_meter_id,
                    "old_display_name": installation["display_name"],
                    "old_display_order": installation["display_order"],
                    "new_display_name": new_display_name,
                    "new_display_order": new_display_order,
                },
                reason=reason,
                request_id=request_id,
            )
    except RegistryError:
        raise
    except psycopg.Error as exc:
        raise _map_db_error(exc) from None
    return {
        "old_installation_id": open_id,
        "new_installation_id": new_installation_id,
        "replacement_event_id": event_id,
    }
