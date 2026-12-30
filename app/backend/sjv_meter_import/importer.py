"""Two-phase meter import. Registry functions commit independently."""

from __future__ import annotations

import psycopg

from sjv_meter_import.db import require_api_session
from sjv_meter_import.errors import ImportError
from sjv_meter_import.keys import aes_key_for
from sjv_registry import RegistryError, install_meter, register_meter

ACTOR_KIND = "system"
ACTOR_ID = None
NAMEPLATE_STREAM = "nameplate"
IMPORT_STATUS = "active"
RECOVERY_INSTRUCTION = (
    "Do not rerun --apply and do not automatically repeat install_meter(). "
    "Inspect the leftover meter_id. If the stored identity matches the "
    "manifest and the meter still has no installation, an operator may run "
    "--recover-install for that leftover state only."
)
CONCURRENCY_NOTE = (
    "Preflight reads without locking rows that do not yet exist. Another "
    "session can insert the same wmbus_id or nameplate serial after preflight. "
    "The unique indexes and register_meter()/install_meter() remain the "
    "authority: a concurrent insert stops this import, it is not skipped. "
    "This tool does not bypass those database rules and does not wrap both "
    "library calls in one outer transaction, because each call commits on "
    "its own when no outer transaction is open."
)


def _text(value):
    if value is None:
        return None
    return str(value).strip()


def _lookup_apartments(conn, apartment_ids):
    rows = conn.execute(
        """
        SELECT id, deleted_at
          FROM apartments
         WHERE id = ANY(%s)
        """,
        (list(apartment_ids),),
    ).fetchall()
    found = {row[0]: row[1] for row in rows}
    problems = []
    for apartment_id in sorted(apartment_ids):
        if apartment_id not in found:
            problems.append(f"apartment_not_found: {apartment_id}")
        elif found[apartment_id] is not None:
            problems.append(f"apartment_deleted: {apartment_id}")
    return problems


def _meter_by_wmbus(conn, wmbus_id):
    return conn.execute(
        """
        SELECT id, btrim(manufacturer_code), btrim(wmbus_id), medium, status
          FROM meters
         WHERE wmbus_id = %s
        """,
        (wmbus_id,),
    ).fetchone()


def _meter_by_nameplate(conn, serial):
    return conn.execute(
        """
        SELECT e.meter_id, e.external_id
          FROM meter_external_ids AS e
          JOIN source_streams AS s ON s.id = e.source_stream_id
         WHERE s.code = %s
           AND e.external_id = %s
        """,
        (NAMEPLATE_STREAM, serial),
    ).fetchone()


def _installations(conn, meter_id):
    rows = conn.execute(
        """
        SELECT id, apartment_id, removed_at, initial_value, display_name, display_order
          FROM meter_installations
         WHERE meter_id = %s
         ORDER BY installed_at, id
        """,
        (meter_id,),
    ).fetchall()
    return [
        {
            "id": row[0],
            "apartment_id": row[1],
            "removed_at": row[2],
            "initial_value": row[3],
            "display_name": row[4],
            "display_order": row[5],
            "open": row[2] is None,
        }
        for row in rows
    ]


def _identity_state(conn, record):
    meter = _meter_by_wmbus(conn, record["wmbus_id"])
    nameplate = _meter_by_nameplate(conn, record["nameplate_serial"])
    if meter is None and nameplate is None:
        return {"kind": "absent"}
    if meter is None and nameplate is not None:
        return {
            "kind": "conflict",
            "code": "identity_conflict",
            "detail": (
                f"record {record['index']} nameplate serial already belongs "
                "to another meter"
            ),
        }
    meter_id, manufacturer, wmbus_id, medium, status = meter
    if (
        _text(manufacturer) != record["manufacturer_code"]
        or _text(wmbus_id) != record["wmbus_id"]
        or _text(medium) != record["medium"]
    ):
        return {
            "kind": "conflict",
            "code": "identity_conflict",
            "detail": (
                f"record {record['index']} stored identity does not match "
                "the manifest"
            ),
        }
    if nameplate is None:
        return {
            "kind": "conflict",
            "code": "identity_conflict",
            "detail": (
                f"record {record['index']} meter exists without the manifest "
                "nameplate serial"
            ),
        }
    if nameplate[0] != meter_id or _text(nameplate[1]) != record["nameplate_serial"]:
        return {
            "kind": "conflict",
            "code": "identity_conflict",
            "detail": (
                f"record {record['index']} stored nameplate serial differs "
                "from the manifest"
            ),
        }
    if status != IMPORT_STATUS:
        return {
            "kind": "conflict",
            "code": "meter_not_active",
            "detail": f"record {record['index']} meter is not active",
        }
    installations = _installations(conn, meter_id)
    open_rows = [item for item in installations if item["open"]]
    if open_rows:
        opened = open_rows[0]
        if opened["apartment_id"] != record["apartment_id"]:
            return {
                "kind": "conflict",
                "code": "installation_already_open",
                "detail": (
                    f"record {record['index']} already has an open installation "
                    "in another apartment"
                ),
                "meter_id": meter_id,
            }
        if (
            opened["display_name"] != record["display_name"]
            or opened["display_order"] != record["display_order"]
        ):
            return {
                "kind": "conflict",
                "code": "installation_display_mismatch",
                "detail": (
                    f"record {record['index']} open installation display "
                    "does not match the manifest"
                ),
                "meter_id": meter_id,
            }
        return {
            "kind": "installed",
            "meter_id": meter_id,
            "installation_id": opened["id"],
        }
    if installations == []:
        return {
            "kind": "registered_without_installation",
            "meter_id": meter_id,
        }
    return {
        "kind": "conflict",
        "code": "existing_installation_history",
        "detail": (
            f"record {record['index']} meter already has installation history"
        ),
        "meter_id": meter_id,
    }


def _aes_problems(records, keys):
    problems = []
    manifest_ids = {record["wmbus_id"] for record in records}
    unknown = sorted(set(keys) - manifest_ids)
    if unknown:
        problems.append(
            "aes_key_without_meter: AES key file contains W-MBus IDs that "
            "are not in the manifest"
        )
    for record in records:
        present = aes_key_for(record, keys) is not None
        record["aes_key_present"] = present
    return problems


def _self_occupied_order(state, holders):
    """True only when this matching installed meter is the sole open holder."""

    if state.get("kind") != "installed":
        return False
    meter_id = state.get("meter_id")
    return meter_id is not None and holders == [meter_id]


def _display_problems(conn, records):
    problems = []
    seen = {}
    for record in records:
        key = (record["apartment_id"], record["display_order"])
        previous = seen.get(key)
        if previous is not None:
            problems.append(
                "duplicate_display_order: "
                f"records {previous} and {record['index']} share apartment "
                f"{record['apartment_id']} display_order {record['display_order']}"
            )
        else:
            seen[key] = record["index"]
    apartment_ids = sorted({record["apartment_id"] for record in records})
    if apartment_ids:
        rows = conn.execute(
            """
            SELECT apartment_id, display_order, meter_id
              FROM meter_installations
             WHERE removed_at IS NULL
               AND display_order IS NOT NULL
               AND apartment_id = ANY(%s)
            """,
            (apartment_ids,),
        ).fetchall()
        occupied = {}
        for row in rows:
            occupied.setdefault((row[0], row[1]), []).append(row[2])
        for record in records:
            key = (record["apartment_id"], record["display_order"])
            holders = occupied.get(key, [])
            if not holders:
                continue
            # Occupancy is decided from stored identity and the open
            # installation, not from a preflight_state field that may be absent.
            state = _identity_state(conn, record)
            if _self_occupied_order(state, holders):
                continue
            problems.append(
                "duplicate_display_order: "
                f"record {record['index']} apartment {record['apartment_id']} "
                f"display_order {record['display_order']} is already open"
            )
    return problems


def preflight(conn, records, keys, *, recover=False):
    """Read-only check of every record. Raises before any write."""

    problems = _lookup_apartments(conn, {record["apartment_id"] for record in records})
    problems.extend(_aes_problems(records, keys))
    leftovers = []
    for record in records:
        state = _identity_state(conn, record)
        record["preflight_state"] = state["kind"]
        if state["kind"] == "absent":
            if recover:
                problems.append(
                    "recovery_not_needed: "
                    f"record {record['index']} is not a leftover registration"
                )
            continue
        if recover and state["kind"] == "registered_without_installation":
            leftovers.append(
                {
                    "index": record["index"],
                    "meter_id": state["meter_id"],
                    "wmbus_id": record["wmbus_id"],
                }
            )
            continue
        if recover and state["kind"] == "installed":
            problems.append(
                "recovery_state_conflict: "
                f"record {record['index']} is already installed"
            )
            continue
        if state["kind"] == "registered_without_installation":
            problems.append(
                "registered_without_installation: "
                f"record {record['index']} meter is registered and has no "
                "installation"
            )
            continue
        if state["kind"] == "installed":
            # Matching identity, apartment and display is an idempotent replay.
            continue
        problems.append(f"{state['code']}: {state['detail']}")
    problems.extend(_display_problems(conn, records))
    if problems:
        code = problems[0].split(":", 1)[0]
        raise ImportError(code, "; ".join(problems))
    return leftovers


def _register_kwargs(record, aes_key, kek_path):
    # Import date and installed_at are not AES validity starts.
    # A missing documented start stores the first key as undocumented.
    payload = {
        "manufacturer_code": record["manufacturer_code"],
        "wmbus_id": record["wmbus_id"],
        "nameplate_serial": record["nameplate_serial"],
        "medium": record["medium"],
        "request_id": record["register_request_id"],
        "reason": record["reason"],
        "actor_kind": ACTOR_KIND,
        "actor_id": ACTOR_ID,
        "wmbus_version": record["wmbus_version"],
        "wmbus_type": record["wmbus_type"],
        "driver": record["driver"],
        "model": record["model"],
        "primary_register": record["primary_register"],
        "unit": record["unit"],
        "aes_key": aes_key,
        "status": IMPORT_STATUS,
        "note": record["note"],
    }
    if kek_path is not None:
        payload["kek_path"] = kek_path
    return payload


def _install_kwargs(record, meter_id):
    return {
        "meter_id": meter_id,
        "apartment_id": record["apartment_id"],
        "installed_at": record["installed_at"],
        "initial_value": record["initial_value"],
        "reason": record["reason"],
        "request_id": record["install_request_id"],
        "actor_kind": ACTOR_KIND,
        "actor_id": ACTOR_ID,
        "location": record["location"],
        "seal_number": record["seal_number"],
        "display_name": record["display_name"],
        "display_order": record["display_order"],
    }


def _public_record(record):
    initial = record["initial_value"]
    return {
        "index": record["index"],
        "manufacturer_code": record["manufacturer_code"],
        "wmbus_id": record["wmbus_id"],
        "nameplate_serial": record["nameplate_serial"],
        "medium": record["medium"],
        "apartment_id": record["apartment_id"],
        "installed_at": record["installed_at"].isoformat(),
        "initial_value": None if initial is None else str(initial),
        "display_name": record["display_name"],
        "display_order": record["display_order"],
        "status": IMPORT_STATUS,
        "aes_key_present": bool(record.get("aes_key_present")),
        "register_request_id": record["register_request_id"],
        "install_request_id": record["install_request_id"],
        "preflight_state": record.get("preflight_state"),
    }


def _pending(records, completed):
    done = {item["index"] for item in completed}
    return [record["index"] for record in records if record["index"] not in done]


def _completed_writes(completed, *, recover=False):
    if recover:
        return len([item for item in completed if item.get("recovered")])
    return len([item for item in completed if not item.get("idempotent")])


def _exception_code(exc):
    if isinstance(exc, RegistryError):
        return exc.code
    if isinstance(exc, psycopg.Error):
        return "database_error"
    return "outcome_unknown"


def diagnostic_token(exc):
    """Return a log token that never includes exception text or secrets."""

    if isinstance(exc, RegistryError):
        return f"RegistryError:{exc.code}"
    if isinstance(exc, psycopg.Error):
        sqlstate = getattr(exc, "sqlstate", None) or "unknown"
        return f"psycopg:{sqlstate}"
    return type(exc).__name__


def _commit_proven_rolled_back(exc):
    """Library transactions roll back definite RegistryError codes.

    ``database_error`` and raw psycopg failures can hide a lost COMMIT or a
    broken connection. Those outcomes stay unknown.
    """

    return isinstance(exc, RegistryError) and exc.code != "database_error"


def _inspect_after_failure(conn, record):
    try:
        conn.rollback()
        return _identity_state(conn, record)
    except Exception:
        return None


def _unknown_failure(record, stage, *, meter_id=None, register_committed=None):
    failed = {
        "record": record["index"],
        "stage": stage,
        "outcome_unknown": True,
    }
    if meter_id is not None:
        failed["meter_id"] = meter_id
    if register_committed is True:
        failed["register_committed"] = True
    return failed


def _stop_write(result, records, completed, *, error, failed, recovery=None, recover=False):
    result["ok"] = False
    result["error"] = error
    result["failed"] = failed
    result["recovery"] = recovery
    result["completed"] = completed
    result["pending"] = _pending(records, completed)
    result["writes"] = _completed_writes(completed, recover=recover)
    return result


def _recovery_payload(record, meter_id):
    return {
        "needed": True,
        "state": "registered_without_installation",
        "record": record["index"],
        "meter_id": meter_id,
        "wmbus_id": record["wmbus_id"],
        "nameplate_serial": record["nameplate_serial"],
        "instruction": RECOVERY_INSTRUCTION,
    }


def _base_result(records, *, mode):
    return {
        "ok": True,
        "mode": mode,
        "phase": "preflight",
        "writes": 0,
        "records": [_public_record(record) for record in records],
        "completed": [],
        "pending": [record["index"] for record in records],
        "failed": None,
        "recovery": None,
        "concurrency": CONCURRENCY_NOTE,
        "transaction_limit": (
            "register_meter() and install_meter() each commit in their own "
            "conn.transaction(). This import is not one atomic transaction."
        ),
    }


def run_import(
    conn,
    records,
    *,
    keys=None,
    write=False,
    recover=False,
    kek_path=None,
    login_required=True,
):
    """Preflight every record, then optionally register and install.

    Dry-run never writes. Apply never wraps both library calls in one outer
    transaction. A failed install after a committed registration stops the
    import and returns an explicit recovery record. install_meter() is not
    retried automatically.
    """

    require_api_session(conn, login_required=login_required)
    key_map = {} if keys is None else dict(keys)
    leftovers = preflight(conn, records, key_map, recover=recover)
    # End the read transaction so each library call can commit on its own.
    conn.rollback()
    mode = "recover-install" if recover else ("apply" if write else "dry-run")
    result = _base_result(records, mode=mode)
    if recover:
        result["leftovers"] = leftovers
    if not write and not recover:
        return result

    completed = []
    result["phase"] = "write"
    for record in records:
        conn.rollback()
        state = _identity_state(conn, record)
        conn.rollback()
        if recover:
            if state["kind"] == "installed":
                return _stop_write(
                    result,
                    records,
                    completed,
                    error="recovery_state_conflict",
                    failed={
                        "record": record["index"],
                        "stage": "recover-precheck",
                        "state": "installed",
                    },
                    recover=True,
                )
            if state["kind"] != "registered_without_installation":
                result["ok"] = False
                result["error"] = state.get("code", "recovery_state_changed")
                result["failed"] = {
                    "record": record["index"],
                    "stage": "recover-precheck",
                    "state": state["kind"],
                }
                result["completed"] = completed
                result["pending"] = _pending(records, completed)
                result["writes"] = _completed_writes(completed, recover=True)
                return result
            meter_id = state["meter_id"]
            try:
                installation_id = install_meter(
                    conn, **_install_kwargs(record, meter_id)
                )
            except Exception as exc:
                return _install_failure(
                    conn,
                    records,
                    completed,
                    result,
                    record,
                    meter_id,
                    exc,
                    recover=True,
                )
            completed.append(
                {
                    "index": record["index"],
                    "meter_id": meter_id,
                    "installation_id": installation_id,
                    "wmbus_id": record["wmbus_id"],
                    "recovered": True,
                }
            )
            continue

        if state["kind"] == "installed":
            completed.append(
                {
                    "index": record["index"],
                    "meter_id": state["meter_id"],
                    "installation_id": state["installation_id"],
                    "wmbus_id": record["wmbus_id"],
                    "idempotent": True,
                }
            )
            continue

        if state["kind"] != "absent":
            result["ok"] = False
            result["error"] = (
                "registered_without_installation"
                if state["kind"] == "registered_without_installation"
                else state.get("code", "identity_conflict")
            )
            result["failed"] = {
                "record": record["index"],
                "stage": "write-precheck",
                "state": state["kind"],
            }
            if state["kind"] == "registered_without_installation":
                result["recovery"] = _recovery_payload(record, state["meter_id"])
            result["completed"] = completed
            result["pending"] = _pending(records, completed)
            result["writes"] = _completed_writes(completed)
            return result

        aes_key = aes_key_for(record, key_map)
        meter_id = None
        try:
            meter_id = register_meter(
                conn, **_register_kwargs(record, aes_key, kek_path)
            )
        except Exception as exc:
            return _register_failure(conn, records, completed, result, record, exc)
        try:
            installation_id = install_meter(conn, **_install_kwargs(record, meter_id))
        except Exception as exc:
            return _install_failure(
                conn,
                records,
                completed,
                result,
                record,
                meter_id,
                exc,
                recover=False,
            )
        completed.append(
            {
                "index": record["index"],
                "meter_id": meter_id,
                "installation_id": installation_id,
                "wmbus_id": record["wmbus_id"],
            }
        )
    result["completed"] = completed
    result["pending"] = []
    result["writes"] = _completed_writes(completed, recover=recover)
    result["phase"] = "complete"
    return result


def _register_failure(conn, records, completed, result, record, exc):
    result["diagnostic"] = diagnostic_token(exc)
    inspected = _inspect_after_failure(conn, record)
    if inspected is not None and inspected["kind"] == "registered_without_installation":
        meter_id = inspected["meter_id"]
        return _stop_write(
            result,
            records,
            completed,
            error=_exception_code(exc),
            failed={
                "record": record["index"],
                "stage": "register",
                "meter_id": meter_id,
                "register_committed": True,
            },
            recovery=_recovery_payload(record, meter_id),
        )
    if inspected is not None and inspected["kind"] == "absent" and _commit_proven_rolled_back(exc):
        return _stop_write(
            result,
            records,
            completed,
            error=_exception_code(exc),
            failed={
                "record": record["index"],
                "stage": "register",
                "register_committed": False,
                "install_committed": False,
            },
        )
    meter_id = None if inspected is None else inspected.get("meter_id")
    return _stop_write(
        result,
        records,
        completed,
        error="outcome_unknown",
        failed=_unknown_failure(record, "register", meter_id=meter_id),
    )


def _install_failure(conn, records, completed, result, record, meter_id, exc, *, recover):
    result["diagnostic"] = diagnostic_token(exc)
    inspected = _inspect_after_failure(conn, record)
    if (
        inspected is not None
        and inspected["kind"] == "registered_without_installation"
        and _commit_proven_rolled_back(exc)
    ):
        return _stop_write(
            result,
            records,
            completed,
            error=_exception_code(exc),
            failed={
                "record": record["index"],
                "stage": "install",
                "meter_id": meter_id,
                "register_committed": True,
                "install_committed": False,
            },
            recovery=_recovery_payload(record, meter_id),
            recover=recover,
        )
    if inspected is not None and inspected["kind"] == "installed":
        return _stop_write(
            result,
            records,
            completed,
            error="outcome_unknown",
            failed=_unknown_failure(
                record,
                "install",
                meter_id=meter_id,
                register_committed=True,
            ),
            recover=recover,
        )
    recovery = None
    known_meter = meter_id
    if inspected is not None and inspected.get("meter_id") is not None:
        known_meter = inspected["meter_id"]
    if inspected is not None and inspected["kind"] == "registered_without_installation":
        recovery = _recovery_payload(record, known_meter)
    elif meter_id is not None:
        recovery = _recovery_payload(record, meter_id)
    return _stop_write(
        result,
        records,
        completed,
        error="outcome_unknown",
        failed=_unknown_failure(
            record,
            "install",
            meter_id=known_meter,
            register_committed=True,
        ),
        recovery=recovery,
        recover=recover,
    )
