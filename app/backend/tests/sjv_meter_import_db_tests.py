"""Isolated PostgreSQL checks for the meter import tool.

Writes run as current_user sjv_api. Bootstrap seeds apartments only.
Throwaway AES material stays in this process and is never printed.
"""

from __future__ import annotations

import io
import json
import logging
import os
import pathlib
import tempfile
from datetime import datetime, timezone

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_meter_import.errors import ImportError
from sjv_meter_import import importer as importer_mod
from sjv_meter_import.importer import run_import
from sjv_meter_import.keys import load_aes_keys
from sjv_meter_import.manifest import load_manifest
from sjv_registry import RegistryError, register_meter

URL = isolated_schema_url(("sjv_t_meter_import", "sjv_t_meter_import_r"))
HEAD = "0043_decode_d5_allowlist"
AES_KEY = b"SJVMETERKEY12345"
KEK = bytes(range(32))


def fail(message):
    raise SystemExit(message)


def _json_safe_scalar(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return None


def recover_install_diagnostic(result):
    """Return only safe recover-install fields. Missing items become None."""

    source = result if isinstance(result, dict) else {}
    allowed_failed = (
        "record",
        "stage",
        "state",
        "meter_id",
        "register_committed",
        "install_committed",
        "outcome_unknown",
    )
    allowed_recovery = (
        "needed",
        "state",
        "record",
        "meter_id",
        "wmbus_id",
        "nameplate_serial",
        "instruction",
    )
    payload = {}
    for key in ("ok", "mode", "phase", "error", "failed", "diagnostic", "recovery"):
        if key not in source:
            payload[key] = None
            continue
        value = source[key]
        if key in {"failed", "recovery"}:
            if value is None:
                payload[key] = None
            elif isinstance(value, dict):
                allowed = allowed_failed if key == "failed" else allowed_recovery
                payload[key] = {
                    item: _json_safe_scalar(value[item])
                    for item in allowed
                    if item in value
                }
            else:
                payload[key] = None
            continue
        payload[key] = _json_safe_scalar(value)
    return payload


def become(conn, role):
    if role is None:
        conn.execute("RESET ROLE")
    else:
        conn.execute(f"SET ROLE {role}")
    conn.commit()
    current = conn.execute("SELECT current_user").fetchone()[0]
    expected = "sjv_bootstrap" if role is None else role
    if current != expected:
        fail(f"expected current_user {expected}, got {current}")
    conn.commit()


def seed(conn):
    suffix = datetime.now(timezone.utc).strftime("%H%M%S%f")
    conn.execute(
        "INSERT INTO buildings (name, street, city, postal_code) VALUES (%s, 'T', 'Praha', '10000')",
        (f"IMP-{suffix}",),
    )
    building_id = conn.execute(
        "SELECT id FROM buildings WHERE name = %s",
        (f"IMP-{suffix}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor) VALUES (%s, '1', 1)",
        (building_id,),
    )
    apartment_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '1'",
        (building_id,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor) VALUES (%s, '2', 1)",
        (building_id,),
    )
    apartment_b = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '2'",
        (building_id,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor, deleted_at) "
        "VALUES (%s, '9', 1, now())",
        (building_id,),
    )
    deleted_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '9'",
        (building_id,),
    ).fetchone()[0]
    return {
        "apartment_id": apartment_id,
        "apartment_b": apartment_b,
        "deleted_apartment_id": deleted_id,
        "suffix": suffix,
    }


def counts(conn):
    return {
        "meters": conn.execute("SELECT count(*) FROM meters").fetchone()[0],
        "installations": conn.execute(
            "SELECT count(*) FROM meter_installations"
        ).fetchone()[0],
        "assignments": conn.execute(
            "SELECT count(*) FROM meter_source_assignments"
        ).fetchone()[0],
        "audit": conn.execute("SELECT count(*) FROM audit_logs").fetchone()[0],
    }


def write_manifest(directory, records):
    path = pathlib.Path(directory) / "manifest.json"
    path.write_text(json.dumps({"meters": records}), encoding="utf-8")
    return path


def record(base, **overrides):
    payload = {
        "manufacturer_code": "AAA",
        "wmbus_id": "00aa0001",
        "nameplate_serial": f"IMP-{base['suffix']}-1",
        "medium": "cold_water",
        "apartment_id": base["apartment_id"],
        "installed_at": "2027-01-01T00:00:00+01:00",
        "initial_value": None,
        "reason": "import-first-install",
        "display_name": "studená voda",
        "display_order": 1,
    }
    payload.update(overrides)
    if "display_order" not in overrides:
        payload["display_order"] = int(str(payload["wmbus_id"])[-4:], 16) % 32000 + 1
    if "display_name" not in overrides:
        payload["display_name"] = f"pozice {payload['wmbus_id']}"
    return payload


def expect_import(code, function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except ImportError as exc:
        if AES_KEY.hex() in str(exc) or AES_KEY.decode() in str(exc):
            fail("import error leaked key material")
        if exc.code != code:
            fail(f"expected {code}, got {exc.code}")
        return
    fail(f"expected import error {code}")


def main():
    kek_dir = tempfile.TemporaryDirectory()
    kek_path = pathlib.Path(kek_dir.name) / "app-kek"
    kek_path.write_bytes(KEK)
    os.chmod(kek_path, 0o600)
    log_stream = io.StringIO()
    handler = logging.StreamHandler(log_stream)
    logger = logging.getLogger("sjv_meter_import")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        with tempfile.TemporaryDirectory() as directory:
            with psycopg.connect(URL) as conn:
                version = conn.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchone()
                if version != (HEAD,):
                    fail(f"expected alembic head {HEAD}, got {version}")

                base = seed(conn)
                conn.commit()
                become(conn, "sjv_api")

                dry_path = write_manifest(directory, [record(base)])
                dry_records = load_manifest(dry_path)
                before = counts(conn)
                dry = run_import(
                    conn,
                    dry_records,
                    write=False,
                    login_required=False,
                )
                conn.commit()
                after = counts(conn)
                if not dry["ok"] or dry["mode"] != "dry-run" or dry["writes"] != 0:
                    fail("dry-run did not stay read-only")
                if after != before:
                    fail("dry-run wrote registry rows")
                public = dry["records"][0]
                if public.get("display_name") != dry_records[0]["display_name"]:
                    fail("dry-run omitted display_name")
                if public.get("display_order") != dry_records[0]["display_order"]:
                    fail("dry-run omitted display_order")
                print("PASS dry-run writes nothing")

                bad_apartment = load_manifest(
                    write_manifest(
                        directory,
                        [record(base, apartment_id=base["deleted_apartment_id"])],
                    )
                )
                expect_import(
                    "apartment_deleted",
                    run_import,
                    conn,
                    bad_apartment,
                    write=True,
                    login_required=False,
                )
                missing_apartment = load_manifest(
                    write_manifest(
                        directory,
                        [record(base, wmbus_id="00aa0009", apartment_id=999999999)],
                    )
                )
                expect_import(
                    "apartment_not_found",
                    run_import,
                    conn,
                    missing_apartment,
                    write=True,
                    login_required=False,
                )
                if counts(conn) != before:
                    fail("invalid apartment_id wrote registry rows")
                print("PASS invalid apartment_id rejected")

                duplicate_order_before = counts(conn)
                duplicate_order_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0011",
                                nameplate_serial=f"IMP-{base['suffix']}-11",
                                display_order=7,
                            ),
                            record(
                                base,
                                wmbus_id="00aa0012",
                                nameplate_serial=f"IMP-{base['suffix']}-12",
                                display_order=7,
                            ),
                        ],
                    )
                )
                expect_import(
                    "duplicate_display_order",
                    run_import,
                    conn,
                    duplicate_order_records,
                    write=True,
                    login_required=False,
                )
                if counts(conn) != duplicate_order_before:
                    fail("duplicate manifest display_order wrote registry rows")
                print("PASS two manifest items with the same apartment order are rejected before write")

                applied = run_import(
                    conn,
                    dry_records,
                    write=True,
                    kek_path=str(kek_path),
                    login_required=False,
                )
                if not applied["ok"] or applied["writes"] != 1:
                    fail("first import apply failed")
                stored_null = conn.execute(
                    """
                    SELECT initial_value
                      FROM meter_installations
                     WHERE id = %s
                    """,
                    (applied["completed"][0]["installation_id"],),
                ).fetchone()
                if stored_null is None or stored_null[0] is not None:
                    fail("NULL initial_value was not stored for the first installation")
                stored_display = conn.execute(
                    """
                    SELECT display_name, display_order
                      FROM meter_installations
                     WHERE id = %s
                    """,
                    (applied["completed"][0]["installation_id"],),
                ).fetchone()
                if stored_display != (
                    dry_records[0]["display_name"],
                    dry_records[0]["display_order"],
                ):
                    fail("import did not store display_name and display_order")
                print("PASS first import stores display_name and display_order")
                print("PASS NULL initial_value allowed for first installation")

                zero_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0002",
                                nameplate_serial=f"IMP-{base['suffix']}-2",
                                medium="hot_water",
                                initial_value=0,
                                reason="import-zero",
                            )
                        ],
                    )
                )
                zero = run_import(
                    conn,
                    zero_records,
                    write=True,
                    kek_path=str(kek_path),
                    login_required=False,
                )
                stored_zero = conn.execute(
                    "SELECT initial_value FROM meter_installations WHERE id = %s",
                    (zero["completed"][0]["installation_id"],),
                ).fetchone()
                if stored_zero is None or stored_zero[0] != 0:
                    fail("initial_value 0 was not stored as zero")
                print("PASS initial_value=0 kept as zero")

                repeat_same_before = counts(conn)
                repeated_same = run_import(
                    conn,
                    dry_records,
                    write=True,
                    login_required=False,
                )
                if (
                    not repeated_same.get("ok")
                    or repeated_same.get("writes") != 0
                    or [item.get("index") for item in repeated_same.get("completed", [])]
                    != [1]
                ):
                    fail("repeated import of the same manifest was not idempotent")
                if counts(conn) != repeat_same_before:
                    fail("repeated import of the same manifest wrote registry rows")
                repeated_display = conn.execute(
                    """
                    SELECT display_name, display_order
                      FROM meter_installations
                     WHERE id = %s
                    """,
                    (applied["completed"][0]["installation_id"],),
                ).fetchone()
                if repeated_display != (
                    dry_records[0]["display_name"],
                    dry_records[0]["display_order"],
                ):
                    fail("idempotent import changed display_name or display_order")
                print("PASS repeated import of the same manifest is idempotent")

                own_order_before = counts(conn)
                own_order = run_import(
                    conn,
                    dry_records,
                    write=False,
                    login_required=False,
                )
                if not own_order.get("ok") or own_order.get("writes") != 0:
                    fail("already installed meter was rejected for its own occupied order")
                if counts(conn) != own_order_before:
                    fail("own-order dry-run wrote registry rows")
                print("PASS already installed meter is not rejected for its own occupied order")

                occupied_before = counts(conn)
                occupied_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0013",
                                nameplate_serial=f"IMP-{base['suffix']}-13",
                                display_order=dry_records[0]["display_order"],
                            )
                        ],
                    )
                )
                expect_import(
                    "duplicate_display_order",
                    run_import,
                    conn,
                    occupied_records,
                    write=True,
                    login_required=False,
                )
                if counts(conn) != occupied_before:
                    fail("occupied display_order collision wrote registry rows")
                print("PASS another open record with the same apartment order is rejected")

                mismatch_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                display_name="jiny nazev",
                                display_order=dry_records[0]["display_order"],
                            )
                        ],
                    )
                )
                expect_import(
                    "installation_display_mismatch",
                    run_import,
                    conn,
                    mismatch_records,
                    write=True,
                    login_required=False,
                )
                print("PASS conflicting installation display is rejected")

                aes_path = pathlib.Path(directory) / "aes-keys.json"
                aes_path.write_text(
                    json.dumps(
                        {
                            "keys": [
                                {
                                    "wmbus_id": "00aa0003",
                                    "aes_key_hex": AES_KEY.hex(),
                                }
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                os.chmod(aes_path, 0o600)
                keys = load_aes_keys(aes_path)
                aes_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0003",
                                nameplate_serial=f"IMP-{base['suffix']}-3",
                                medium="heat",
                                initial_value=1.5,
                                reason="import-aes",
                            )
                        ],
                    )
                )
                logger.info("event=import_apply aes_key_present=%s", True)
                aes_result = run_import(
                    conn,
                    aes_records,
                    keys=keys,
                    write=True,
                    kek_path=str(kek_path),
                    login_required=False,
                )
                if not aes_result["ok"]:
                    fail("AES import apply failed")
                logged = log_stream.getvalue() + json.dumps(aes_result)
                if AES_KEY.hex() in logged or AES_KEY.decode() in logged:
                    fail("AES key reached a log or result")
                become(conn, None)
                imported_aes = conn.execute(
                    """
                    SELECT k.aes_key_enc, k.validity_certainty, k.valid_from
                      FROM meter_aes_keys AS k
                      JOIN meters AS m ON m.id = k.meter_id
                     WHERE m.wmbus_id = '00aa0003'
                       AND k.valid_to IS NULL
                    """
                ).fetchone()
                if imported_aes is None or imported_aes[0] is None:
                    fail("import did not store the AES envelope in meter_aes_keys")
                if imported_aes[1] != "undocumented" or imported_aes[2] is not None:
                    fail("import invented an AES validity start")
                become(conn, "sjv_api")
                print("PASS AES key stayed out of logs")

                become(conn, None)
                assignments = conn.execute(
                    "SELECT count(*) FROM meter_source_assignments"
                ).fetchone()[0]
                if assignments != before["assignments"]:
                    fail("import created meter_source_assignments")
                print("PASS import never creates meter_source_assignments")

                become(conn, "sjv_api")
                register_meter(
                    conn,
                    manufacturer_code="AAA",
                    wmbus_id="00aa0004",
                    nameplate_serial=f"IMP-{base['suffix']}-4",
                    medium="cold_water",
                    request_id=f"reg-leftover-{base['suffix']}",
                    reason="leftover-register",
                    actor_kind="system",
                    actor_id=None,
                )
                leftover_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0004",
                                nameplate_serial=f"IMP-{base['suffix']}-4",
                            )
                        ],
                    )
                )
                expect_import(
                    "registered_without_installation",
                    run_import,
                    conn,
                    leftover_records,
                    write=True,
                    login_required=False,
                )
                print("PASS registered meter without installation is rejected")
                leftover_installs = conn.execute(
                    """
                    SELECT count(*)
                      FROM meter_installations AS i
                      JOIN meters AS m ON m.id = i.meter_id
                     WHERE m.wmbus_id = %s
                    """,
                    ("00aa0004",),
                ).fetchone()[0]
                if leftover_installs != 0:
                    fail("apply completed a leftover registration")
                recovered = run_import(
                    conn,
                    leftover_records,
                    write=True,
                    recover=True,
                    kek_path=str(kek_path),
                    login_required=False,
                )
                if not recovered.get("ok") or recovered.get("mode") != "recover-install":
                    diagnostic = json.dumps(
                        recover_install_diagnostic(recovered),
                        ensure_ascii=True,
                    )
                    if (
                        AES_KEY.hex() in diagnostic
                        or AES_KEY.decode() in diagnostic
                        or KEK.hex() in diagnostic
                    ):
                        fail("recover-install diagnostic leaked key material")
                    fail(
                        "recover-install did not complete the leftover meter: "
                        + diagnostic
                    )
                recovered_count = conn.execute(
                    """
                    SELECT count(*)
                      FROM meter_installations AS i
                      JOIN meters AS m ON m.id = i.meter_id
                     WHERE m.wmbus_id = %s
                    """,
                    ("00aa0004",),
                ).fetchone()[0]
                if recovered_count != 1:
                    fail("recover-install did not create exactly one installation")
                recovered_display = conn.execute(
                    """
                    SELECT i.display_name, i.display_order
                      FROM meter_installations AS i
                      JOIN meters AS m ON m.id = i.meter_id
                     WHERE m.wmbus_id = %s
                       AND i.removed_at IS NULL
                    """,
                    ("00aa0004",),
                ).fetchone()
                if recovered_display != (
                    leftover_records[0]["display_name"],
                    leftover_records[0]["display_order"],
                ):
                    fail("recover-install did not keep display_name and display_order")
                print("PASS recover-install creates exactly one installation")
                print("PASS recover-install keeps display_name and display_order")
                recover_again_before = conn.execute(
                    "SELECT count(*) FROM meter_installations"
                ).fetchone()[0]
                expect_import(
                    "recovery_state_conflict",
                    run_import,
                    conn,
                    leftover_records,
                    write=True,
                    recover=True,
                    login_required=False,
                )
                recovered_again_count = conn.execute(
                    """
                    SELECT count(*)
                      FROM meter_installations AS i
                      JOIN meters AS m ON m.id = i.meter_id
                     WHERE m.wmbus_id = %s
                    """,
                    ("00aa0004",),
                ).fetchone()[0]
                recover_again_after = conn.execute(
                    "SELECT count(*) FROM meter_installations"
                ).fetchone()[0]
                if recovered_again_count != 1 or recover_again_after != recover_again_before:
                    fail("repeated recover-install created another installation")
                print("PASS recovery rejects an already installed meter")

                register_meter(
                    conn,
                    manufacturer_code="AAA",
                    wmbus_id="00aa000b",
                    nameplate_serial=f"IMP-{base['suffix']}-b",
                    medium="cold_water",
                    request_id=f"reg-mismatch-{base['suffix']}",
                    reason="leftover-mismatch",
                    actor_kind="system",
                    actor_id=None,
                )
                mismatch_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa000b",
                                nameplate_serial=f"IMP-{base['suffix']}-WRONG",
                            )
                        ],
                    )
                )
                expect_import(
                    "identity_conflict",
                    run_import,
                    conn,
                    mismatch_records,
                    write=True,
                    recover=True,
                    login_required=False,
                )
                print("PASS recover-install rejects identity mismatch")

                other_meter = register_meter(
                    conn,
                    manufacturer_code="AAA",
                    wmbus_id="00aa000c",
                    nameplate_serial=f"IMP-{base['suffix']}-c",
                    medium="cold_water",
                    request_id=f"reg-otherapt-{base['suffix']}",
                    reason="other-apartment",
                    actor_kind="system",
                    actor_id=None,
                )
                importer_mod.install_meter(
                    conn,
                    meter_id=other_meter,
                    apartment_id=base["apartment_b"],
                    installed_at=load_manifest(
                        write_manifest(
                            directory,
                            [record(base, wmbus_id="00aa000c")],
                        )
                    )[0]["installed_at"],
                    initial_value=None,
                    reason="other-apartment",
                    request_id=f"inst-otherapt-{base['suffix']}",
                    actor_kind="system",
                    actor_id=None,
                    display_name="jiny byt",
                    display_order=1,
                )
                other_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa000c",
                                nameplate_serial=f"IMP-{base['suffix']}-c",
                                apartment_id=base["apartment_id"],
                            )
                        ],
                    )
                )
                expect_import(
                    "installation_already_open",
                    run_import,
                    conn,
                    other_records,
                    write=True,
                    recover=True,
                    login_required=False,
                )
                print("PASS recover-install rejects installation in another apartment")

                mixed_before = counts(conn)
                mixed_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa000b",
                                nameplate_serial=f"IMP-{base['suffix']}-b",
                            ),
                            record(
                                base,
                                wmbus_id="00aa0004",
                                nameplate_serial=f"IMP-{base['suffix']}-4",
                            ),
                        ],
                    )
                )
                expect_import(
                    "recovery_state_conflict",
                    run_import,
                    conn,
                    mixed_records,
                    write=True,
                    recover=True,
                    login_required=False,
                )
                if counts(conn) != mixed_before:
                    fail("mixed recovery manifest wrote before rejection")
                leftover_b = conn.execute(
                    """
                    SELECT count(*)
                      FROM meter_installations AS i
                      JOIN meters AS m ON m.id = i.meter_id
                     WHERE m.wmbus_id = %s
                    """,
                    ("00aa000b",),
                ).fetchone()[0]
                if leftover_b != 0:
                    fail("mixed recovery installed the leftover meter")
                print("PASS mixed recovery manifest rejected before write")

                retired_path = write_manifest(
                    directory,
                    [
                        record(
                            base,
                            wmbus_id="00aa0005",
                            nameplate_serial=f"IMP-{base['suffix']}-5",
                            status="retired",
                        )
                    ],
                )
                retired_before = counts(conn)
                try:
                    load_manifest(retired_path)
                    fail("retired manifest was accepted")
                except ImportError as exc:
                    if exc.code != "invalid_status":
                        fail(f"expected invalid_status, got {exc.code}")
                if counts(conn) != retired_before:
                    fail("retired manifest wrote registry rows")
                print("PASS retired manifest rejected before write")

                fail_install_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0006",
                                nameplate_serial=f"IMP-{base['suffix']}-6",
                            )
                        ],
                    )
                )
                original_install = importer_mod.install_meter

                def fail_install(*args, **kwargs):
                    raise RegistryError("apartment_deleted")

                importer_mod.install_meter = fail_install
                try:
                    failed_install = run_import(
                        conn,
                        fail_install_records,
                        write=True,
                        kek_path=str(kek_path),
                        login_required=False,
                    )
                finally:
                    importer_mod.install_meter = original_install
                if failed_install.get("ok"):
                    fail("failed install was reported as success")
                failed = failed_install.get("failed") or {}
                recovery = failed_install.get("recovery") or {}
                if failed.get("stage") != "install":
                    fail("failed install stage was not identified")
                if failed.get("register_committed") is not True:
                    fail("failed install did not record committed registration")
                if failed.get("install_committed") is not False:
                    fail("failed install claimed an installation commit")
                if recovery.get("state") != "registered_without_installation":
                    fail("failed install did not return recovery state")
                if recovery.get("meter_id") != failed.get("meter_id"):
                    fail("recovery meter_id does not match failed install")
                leftover_open = conn.execute(
                    """
                    SELECT count(*)
                      FROM meter_installations
                     WHERE meter_id = %s
                    """,
                    (failed["meter_id"],),
                ).fetchone()[0]
                if leftover_open != 0:
                    fail("failed install still created an installation")
                print("PASS failed install after registration is identified")

                unknown_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa000d",
                                nameplate_serial=f"IMP-{base['suffix']}-d",
                            )
                        ],
                    )
                )

                def fail_install_unknown(*args, **kwargs):
                    raise RegistryError("database_error")

                importer_mod.install_meter = fail_install_unknown
                try:
                    unknown = run_import(
                        conn,
                        unknown_records,
                        write=True,
                        kek_path=str(kek_path),
                        login_required=False,
                    )
                finally:
                    importer_mod.install_meter = original_install
                if unknown.get("ok") or unknown.get("error") != "outcome_unknown":
                    fail("uncertain install failure was not outcome_unknown")
                unknown_failed = unknown.get("failed") or {}
                if unknown_failed.get("meter_id") is None:
                    fail("outcome_unknown omitted a known meter_id")
                if "install_committed" in unknown_failed:
                    fail("outcome_unknown claimed install_committed")
                if unknown_failed.get("register_committed") is not True:
                    fail("successful registration before unknown install was not recorded")
                print("PASS uncertain database failure is outcome_unknown")

                secret_blob = AES_KEY.hex() + " db-secret-password"
                original_register = importer_mod.register_meter

                def boom_register(*args, **kwargs):
                    raise RuntimeError(secret_blob)

                unexpected_register_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa000e",
                                nameplate_serial=f"IMP-{base['suffix']}-e",
                            )
                        ],
                    )
                )
                importer_mod.register_meter = boom_register
                try:
                    unexpected_register = run_import(
                        conn,
                        unexpected_register_records,
                        write=True,
                        kek_path=str(kek_path),
                        login_required=False,
                    )
                finally:
                    importer_mod.register_meter = original_register
                if unexpected_register.get("ok") or unexpected_register.get("error") != "outcome_unknown":
                    fail("unexpected register exception was not outcome_unknown")
                unexpected_register_failed = unexpected_register.get("failed") or {}
                if "register_committed" in unexpected_register_failed:
                    fail("unexpected register exception claimed a rollback")
                leaked = json.dumps(unexpected_register) + log_stream.getvalue()
                if AES_KEY.hex() in leaked or "db-secret-password" in leaked or secret_blob in leaked:
                    fail("unexpected register exception leaked a secret")
                created = conn.execute(
                    "SELECT id FROM meters WHERE wmbus_id = %s",
                    ("00aa000e",),
                ).fetchone()
                if created is not None:
                    fail("unexpected register exception still created a meter")
                print("PASS unexpected register exception returns a safe result")

                def boom_install(*args, **kwargs):
                    raise RuntimeError(secret_blob)

                unexpected_install_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa000f",
                                nameplate_serial=f"IMP-{base['suffix']}-f",
                            )
                        ],
                    )
                )
                importer_mod.install_meter = boom_install
                try:
                    unexpected_install = run_import(
                        conn,
                        unexpected_install_records,
                        write=True,
                        kek_path=str(kek_path),
                        login_required=False,
                    )
                finally:
                    importer_mod.install_meter = original_install
                if unexpected_install.get("ok") or unexpected_install.get("error") != "outcome_unknown":
                    fail("unexpected install exception was not outcome_unknown")
                unexpected_install_failed = unexpected_install.get("failed") or {}
                if unexpected_install_failed.get("meter_id") is None:
                    fail("unexpected install exception omitted a known meter_id")
                if "install_committed" in unexpected_install_failed:
                    fail("unexpected install exception claimed a rollback")
                leaked_install = json.dumps(unexpected_install) + log_stream.getvalue()
                if (
                    AES_KEY.hex() in leaked_install
                    or "db-secret-password" in leaked_install
                    or secret_blob in leaked_install
                ):
                    fail("unexpected install exception leaked a secret")
                print("PASS unexpected install exception returns a safe result")

                mid_records = load_manifest(
                    write_manifest(
                        directory,
                        [
                            record(
                                base,
                                wmbus_id="00aa0007",
                                nameplate_serial=f"IMP-{base['suffix']}-7",
                            ),
                            record(
                                base,
                                wmbus_id="00aa0008",
                                nameplate_serial=f"IMP-{base['suffix']}-8",
                            ),
                            record(
                                base,
                                wmbus_id="00aa000a",
                                nameplate_serial=f"IMP-{base['suffix']}-9",
                            ),
                        ],
                    )
                )
                install_calls = {"count": 0}

                def fail_second_install(*args, **kwargs):
                    install_calls["count"] += 1
                    if install_calls["count"] == 2:
                        raise RegistryError("apartment_deleted")
                    return original_install(*args, **kwargs)

                importer_mod.install_meter = fail_second_install
                try:
                    mid = run_import(
                        conn,
                        mid_records,
                        write=True,
                        kek_path=str(kek_path),
                        login_required=False,
                    )
                finally:
                    importer_mod.install_meter = original_install
                if mid.get("ok"):
                    fail("mid-import failure was reported as success")
                if [item["index"] for item in mid.get("completed", [])] != [1]:
                    fail(f"mid-import completed unexpected records: {mid.get('completed')}")
                if mid.get("pending") != [2, 3]:
                    fail(f"mid-import pending unexpected: {mid.get('pending')}")
                if (mid.get("failed") or {}).get("record") != 2:
                    fail("mid-import failed record was not 2")
                if (mid.get("failed") or {}).get("stage") != "install":
                    fail("mid-import failure stage was not install")
                third = conn.execute(
                    "SELECT id FROM meters WHERE wmbus_id = %s",
                    ("00aa000a",),
                ).fetchone()
                if third is not None:
                    fail("mid-import continued after the first write failure")
                print("PASS mid-import failure has an unambiguous result")

                repeat_before = conn.execute(
                    "SELECT count(*) FROM meter_installations"
                ).fetchone()[0]
                repeated_end = run_import(
                    conn,
                    dry_records,
                    write=True,
                    login_required=False,
                )
                repeat_after = conn.execute(
                    "SELECT count(*) FROM meter_installations"
                ).fetchone()[0]
                if not repeated_end.get("ok") or repeated_end.get("writes") != 0:
                    fail("repeated import was not an idempotent success")
                if repeat_after != repeat_before:
                    fail("repeated import created a second installation")
                print("PASS repeated import does not create a second installation")

                aes_blob = json.dumps(aes_result) + log_stream.getvalue()
                if AES_KEY.hex() in aes_blob or AES_KEY.decode() in aes_blob:
                    fail("AES key reached a log or result")
                print("PASS AES key stayed out of logs and results")
                print("PASS sjv_meter_import_db_tests")
    finally:
        logger.removeHandler(handler)
        kek_dir.cleanup()


if __name__ == "__main__":
    main()
