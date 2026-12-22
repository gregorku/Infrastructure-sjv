"""Transactional meter registration, installation, removal and replacement.

Lock order follows the existing schema:
apartments.id ascending, then meters.id ascending, then installation rows.
Ingress already locks meters before open installations. Apartment child
inserts take the apartment row first (revision 0032).
AES is wrapped with sjv_keys before INSERT. This module never reads
meters.aes_key_enc and never writes aes_key_fingerprint.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

import psycopg

from sjv_keys.meter_key import (
    APP_KEK_PATH,
    METER_KEY_LENGTHS,
    MeterKeyError,
    encrypt_meter_key,
    load_kek,
)
from sjv_registry.audit import (
    require_actor,
    require_reason,
    require_request_id,
    write_audit,
)
from sjv_registry.errors import RegistryError
from sjv_registry.identity import (
    normalize_manufacturer_code,
    normalize_medium,
    normalize_nameplate_serial,
    normalize_optional_text,
    normalize_status,
    normalize_uint8,
    normalize_wmbus_id,
    resolve_meter_key,
)

NAMEPLATE_STREAM = "nameplate"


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
        return RegistryError("duplicate_identity")
    if sqlstate == "23P01":
        return RegistryError("overlapping_installation")
    if sqlstate == "42501":
        return RegistryError("permission_denied")
    if sqlstate in ("23514", "23503", "P0001"):
        return RegistryError("constraint_violation")
    return RegistryError("database_error")


def _wrap_aes(aes_key, kek_path):
    if aes_key is None:
        return None
    if not isinstance(aes_key, (bytes, bytearray)) or len(aes_key) not in METER_KEY_LENGTHS:
        raise RegistryError("invalid_aes_key")
    try:
        kek = load_kek(kek_path)
        return encrypt_meter_key(kek, bytes(aes_key))
    except MeterKeyError as exc:
        raise RegistryError(exc.code) from None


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
    locked = {}
    for meter_id in sorted({item for item in meter_ids if item is not None}):
        row = conn.execute(
            """
            SELECT id, status, manufacturer_code, wmbus_id
              FROM meters
             WHERE id = %s
             FOR UPDATE
            """,
            (meter_id,),
        ).fetchone()
        if row is None:
            raise RegistryError("meter_not_found")
        locked[meter_id] = {
            "id": row[0],
            "status": row[1],
            "manufacturer_code": row[2],
            "wmbus_id": row[3],
        }
    return locked


def _lock_installation(conn, installation_id):
    row = conn.execute(
        """
        SELECT id, meter_id, apartment_id, installed_at, removed_at,
               initial_value, final_value, reason, seal_number, location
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


def _meter_audit_after(meter_id, payload, aes_present):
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
        "nameplate_serial": payload["nameplate_serial"],
    }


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
    }
    payload["meter_key"] = resolve_meter_key(
        payload["manufacturer_code"],
        payload["wmbus_id"],
        payload["wmbus_version"],
        payload["wmbus_type"],
        meter_key,
    )
    require_request_id(request_id)
    require_reason(reason)
    require_actor(actor_kind, actor_id)
    wrapped = _wrap_aes(aes_key, kek_path)
    try:
        with conn.transaction():
            meter_id = conn.execute(
                """
                INSERT INTO meters (
                    manufacturer_code, wmbus_id, wmbus_version, wmbus_type,
                    meter_key, driver, model, medium, primary_register, unit,
                    aes_key_enc, dedup_window, max_flow_per_hour, status, note
                )
                VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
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
                    wrapped,
                    dedup_window,
                    max_flow_per_hour,
                    payload["status"],
                    payload["note"],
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
            after = _meter_audit_after(meter_id, payload, wrapped is not None)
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
):
    """Open a new installation. History of earlier installations stays."""
    installed_at = _require_aware(installed_at, "invalid_installed_at")
    initial_value = _require_numeric(initial_value, "invalid_initial_value")
    reason = require_reason(reason)
    require_request_id(request_id)
    require_actor(actor_kind, actor_id)
    location = normalize_optional_text(location, "invalid_location")
    seal_number = normalize_optional_text(seal_number, "invalid_seal_number")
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
            open_id = _open_installation_id(conn, meter_id)
            if open_id is not None:
                _lock_installation(conn, open_id)
                raise RegistryError("installation_already_open")
            installation_id = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, location, installed_at,
                    initial_value, reason, seal_number, created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    meter_id,
                    apartment_id,
                    location,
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
                    "status": meters[meter_id]["status"],
                },
                after={
                    "id": open_id,
                    "meter_id": meter_id,
                    "apartment_id": installation["apartment_id"],
                    "removed_at": removed_at,
                    "final_value": final_value,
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
):
    """Close the old installation and open the new one in one transaction."""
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
                    meter_id, apartment_id, location, installed_at,
                    initial_value, reason, seal_number, created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    new_meter_id,
                    apartment_id,
                    location,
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
                },
                after={
                    "id": open_id,
                    "meter_id": old_meter_id,
                    "removed_at": performed_at,
                    "final_value": final_value,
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
