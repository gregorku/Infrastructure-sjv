"""Isolated checks for 0036 HCA lock order, grants and ingest provenance.

Prepared for the isolated harness. This file is not evidence of a PASS until
the isolated schema run executes it.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv_t_hca", "sjv_t_hca_r"))
HEAD = "0043_decode_d5_allowlist"
HCA_TABLES = (
    "meter_hca_telegram_frames",
    "meter_hca_telegram_snapshots",
    "meter_hca_monthly_history",
)
APP_ROLES = (
    "sjv_readonly",
    "sjv_api",
    "sjv_collector",
    "sjv_worker",
    "sjv_maintenance",
    "sjv_provision",
    "pgbackrest",
)
HCA_SEQUENCES = (
    "meter_hca_telegram_snapshots_id_seq",
    "meter_hca_monthly_history_id_seq",
)
BEGIN_WRITE = "public.sjv_hca_begin_telegram_write(bigint, date)"
CONNECT_TIMEOUT_S = 5
LOCK_TIMEOUT = "2s"
STATEMENT_TIMEOUT = "4s"


def fail(message):
    raise SystemExit(message)


def connect():
    return psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S, autocommit=True)


def expect_sqlstate(conn, role, statement, sqlstate, params=None):
    if role is None:
        conn.execute("RESET ROLE")
    setup_failed = False
    try:
        with conn.transaction():
            if role is not None:
                try:
                    conn.execute(f"SET LOCAL ROLE {role}")
                except psycopg.Error:
                    setup_failed = True
                    raise
                current = conn.execute("SELECT current_user").fetchone()
                if current is None or current[0] != role:
                    got = None if current is None else current[0]
                    fail(f"SET LOCAL ROLE {role} left current_user={got}")
            if params is None:
                conn.execute(statement)
            else:
                conn.execute(statement, params)
    except psycopg.Error as exc:
        if setup_failed:
            fail(f"SET LOCAL ROLE {role} failed with {exc.sqlstate}: {exc}")
        if exc.sqlstate != sqlstate:
            fail(f"statement as {role} raised {exc.sqlstate}, expected {sqlstate}: {exc}")
        return
    fail(f"statement as {role} was allowed")


def require_app_roles(conn):
    missing = conn.execute(
        """
        SELECT name
        FROM unnest(%s::text[]) AS name
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_roles WHERE rolname = name
        )
        ORDER BY name
        """,
        (list(APP_ROLES),),
    ).fetchall()
    if missing:
        fail("missing application roles: " + ", ".join(row[0] for row in missing))


def function_source(conn, signature):
    row = conn.execute(
        "SELECT pg_get_functiondef(%s::regprocedure)",
        (signature,),
    ).fetchone()
    if row is None:
        fail(f"missing function {signature}")
    return row[0]


def month_start(conn):
    return conn.execute(
        "SELECT date_trunc('month', now() AT TIME ZONE 'UTC')::date"
    ).fetchone()[0]


def radio_stream_id(conn):
    rows = conn.execute(
        "SELECT id FROM source_streams WHERE code = 'radio' AND kind = 'radio'"
    ).fetchall()
    if len(rows) != 1:
        fail(f"expected exactly one radio stream, got {rows}")
    return rows[0][0]


def seed_device_source(conn, stamp, suffix):
    conn.execute(
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (f"ESP-HCA-{stamp}-{suffix}",),
    )
    device_id = conn.execute(
        "SELECT id FROM devices WHERE code = %s",
        (f"ESP-HCA-{stamp}-{suffix}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
        (f"src-hca-{stamp}-{suffix}", device_id),
    )
    source_id = conn.execute(
        "SELECT id FROM ingest_sources WHERE code = %s",
        (f"src-hca-{stamp}-{suffix}",),
    ).fetchone()[0]
    return device_id, source_id


def insert_payload(conn, source_id, received, payload):
    month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (received,),
    ).fetchone()[0]
    row = conn.execute(
        """
        INSERT INTO ingest_payloads (
            partition_month, ingest_source_id, transport, received_at,
            content_kind, payload, origin
        ) VALUES (%s, %s, 'mqtt', %s, 'wmbus_frame', %s, 'received')
        RETURNING id, partition_month
        """,
        (month, source_id, received, payload),
    ).fetchone()
    return row[0], row[1]


def insert_receipt(
    conn,
    *,
    source_id,
    device_id,
    payload_id,
    payload_month,
    received,
    status,
    raw_id,
    raw_month,
    item_index,
    content_hash,
):
    conn.execute(
        """
        INSERT INTO ingest_receipts (
            partition_month, server_received_at, payload_id, payload_partition_month,
            content_hash, item_index, ingest_source_id, device_id, status,
            raw_telegram_id, raw_partition_month
        ) VALUES (
            %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s
        )
        """,
        (
            payload_month,
            received,
            payload_id,
            payload_month,
            content_hash,
            item_index,
            source_id,
            device_id,
            status,
            raw_id,
            raw_month,
        ),
    )


def seed_raw_telegram(conn, meter_id, meter_key, received):
    month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (received,),
    ).fetchone()[0]
    conn.execute("SELECT sjv_ensure_raw_telegram_partition(%s)", (month,))
    frame = b"hca-canonical-" + uuid.uuid4().bytes
    row = conn.execute(
        """
        INSERT INTO raw_telegrams (
            partition_month, meter_key, meter_id, access_number, ci_field,
            canonical_frame, frame_hash, normalizer_version, anchor_at,
            time_source, first_server_received_at, receipt_count, decode_status
        ) VALUES (
            %s, %s, %s, 17, 120,
            %s, sha256(%s), 'hca-test', %s,
            'boot_epoch', %s, 1, 'pending'
        )
        RETURNING id, partition_month, canonical_frame, frame_hash, normalizer_version,
                  access_number, anchor_at
        """,
        (month, meter_key, meter_id, frame, frame, received, received),
    ).fetchone()
    return {
        "raw_id": row[0],
        "raw_month": row[1],
        "canonical_frame": row[2],
        "frame_hash": row[3],
        "normalizer_version": row[4],
        "access_number": row[5],
        "anchor_at": row[6],
    }


def seed_meter(conn, stamp, suffix):
    meter_key = bytes.fromhex(uuid.uuid4().hex[:16])
    conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status, driver)
        VALUES (%s, 'heat_cost_allocator', 'active', 'sontex868')
        """,
        (meter_key,),
    )
    meter_id = conn.execute(
        "SELECT id FROM meters WHERE meter_key = %s",
        (meter_key,),
    ).fetchone()[0]
    return meter_id, meter_key


def seed_fixture(conn, *, receipt_status="accepted", extra_receipts=()):
    stamp = uuid.uuid4().hex[:10]
    received = datetime.now(timezone.utc)
    meter_id, meter_key = seed_meter(conn, stamp, "m")
    device_id, source_id = seed_device_source(conn, stamp, "a")
    payload_id, payload_month = insert_payload(
        conn, source_id, received, b"hca-payload-" + stamp.encode()
    )
    raw = seed_raw_telegram(conn, meter_id, meter_key, received)
    insert_receipt(
        conn,
        source_id=source_id,
        device_id=device_id,
        payload_id=payload_id,
        payload_month=payload_month,
        received=received,
        status=receipt_status,
        raw_id=raw["raw_id"],
        raw_month=raw["raw_month"],
        item_index=0,
        content_hash=b"\x11" * 32,
    )
    extras = []
    for index, extra in enumerate(extra_receipts, start=1):
        extra_device, extra_source = seed_device_source(conn, stamp, f"x{index}")
        extra_payload_id, extra_payload_month = insert_payload(
            conn,
            extra_source,
            received,
            b"hca-extra-" + stamp.encode() + bytes([index]),
        )
        insert_receipt(
            conn,
            source_id=extra_source,
            device_id=extra_device,
            payload_id=extra_payload_id,
            payload_month=extra_payload_month,
            received=received,
            status=extra["status"],
            raw_id=raw["raw_id"],
            raw_month=raw["raw_month"],
            item_index=0,
            content_hash=bytes([0x20 + index]) * 32,
        )
        extras.append({"source_id": extra_source, "status": extra["status"]})
    return {
        "meter_id": meter_id,
        "source_id": source_id,
        "radio_id": radio_stream_id(conn),
        "base_date": month_start(conn),
        "extras": extras,
        **raw,
    }


def insert_archive(conn, ctx, *, ingest_source_id=None, request_id=None):
    source_id = ctx["source_id"] if ingest_source_id is None else ingest_source_id
    request = request_id or f"hca-{uuid.uuid4().hex[:12]}"
    with conn.transaction():
        locked = conn.execute(
            """
            SELECT meter_id, canonical_frame, frame_hash, frame_normalizer_version,
                   access_number, telegram_anchor_at
            FROM sjv_hca_begin_telegram_write(%s, %s)
            """,
            (ctx["raw_id"], ctx["raw_month"]),
        ).fetchone()
        if locked is None or locked[0] != ctx["meter_id"]:
            fail(f"begin_telegram_write did not lock the seeded telegram: {locked}")
        conn.execute(
            """
            INSERT INTO meter_hca_telegram_frames (
                raw_telegram_id, raw_partition_month, meter_id, frame_hash,
                canonical_frame, frame_normalizer_version
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                ctx["raw_id"],
                ctx["raw_month"],
                ctx["meter_id"],
                ctx["frame_hash"],
                ctx["canonical_frame"],
                ctx["normalizer_version"],
            ),
        )
        snapshot_id = conn.execute(
            """
            INSERT INTO meter_hca_telegram_snapshots (
                meter_id, source_stream_id, ingest_source_id, raw_telegram_id,
                raw_partition_month, frame_hash, access_number, telegram_anchor_at,
                current_consumption_hca, base_date, decoder_version,
                hca_normalizer_version, frame_normalizer_version, driver,
                decoded_content_hash, decode_request_id
            ) VALUES (
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                10, %s, 'hca-decoder',
                'hca-normalizer', %s, 'sontex868',
                %s, %s
            )
            RETURNING id
            """,
            (
                ctx["meter_id"],
                ctx["radio_id"],
                source_id,
                ctx["raw_id"],
                ctx["raw_month"],
                ctx["frame_hash"],
                ctx["access_number"],
                ctx["anchor_at"],
                ctx["base_date"],
                ctx["normalizer_version"],
                b"\x33" * 32,
                request,
            ),
        ).fetchone()[0]
        for storage_nr in range(48, 66):
            conn.execute(
                """
                INSERT INTO meter_hca_monthly_history (
                    snapshot_id, meter_id, raw_telegram_id, raw_partition_month,
                    frame_hash, storage_nr, base_date, hca_value,
                    decoder_version, hca_normalizer_version
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'hca-decoder', 'hca-normalizer')
                """,
                (
                    snapshot_id,
                    ctx["meter_id"],
                    ctx["raw_id"],
                    ctx["raw_month"],
                    ctx["frame_hash"],
                    storage_nr,
                    ctx["base_date"],
                    storage_nr,
                ),
            )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    ctx["snapshot_id"] = snapshot_id
    ctx["history_id"] = conn.execute(
        """
        SELECT id FROM meter_hca_monthly_history
        WHERE snapshot_id = %s AND storage_nr = 48
        """,
        (snapshot_id,),
    ).fetchone()[0]
    return snapshot_id


def expect_archive_rejected(conn, ctx, *, ingest_source_id=None):
    try:
        insert_archive(conn, dict(ctx), ingest_source_id=ingest_source_id)
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"archive insert raised {exc.sqlstate}, expected 23514: {exc}")
        return
    fail("archive insert was allowed")


def scenario_head(conn):
    version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    if version != (HEAD,):
        fail(f"alembic version is {version}")
    print("PASS hca head")


def scenario_update_triggers_skip_row_lock(conn):
    snapshots = function_source(conn, "public.sjv_hca_snapshots_protect()")
    history = function_source(conn, "public.sjv_hca_history_protect()")
    frames = function_source(conn, "public.sjv_hca_frames_protect()")
    row_lock = function_source(conn, "public.sjv_hca_row_lock(bigint,bigint,date)")
    if "sjv_hca_lock_meter" not in row_lock or "sjv_hca_lock_telegram" not in row_lock:
        fail("sjv_hca_row_lock no longer takes meter then telegram locks")
    if snapshots.count("sjv_hca_row_lock") != 1:
        fail("snapshot protect must take row locks only on INSERT")
    if history.count("sjv_hca_row_lock") != 1:
        fail("history protect must take row locks only on INSERT")
    if frames.count("sjv_hca_row_lock") != 1:
        fail("frame protect must keep INSERT row locks")
    if "active-to-superseded" not in snapshots:
        fail("snapshot UPDATE no longer limits the allowed transition")
    if "limited to superseded_at" not in history:
        fail("history UPDATE no longer limits the allowed column")
    print("PASS hca UPDATE triggers skip reverse row locks")


def scenario_direct_dml_rejected(conn, ctx):
    require_app_roles(conn)
    statements = (
        (
            """
            INSERT INTO meter_hca_telegram_frames (
                raw_telegram_id, raw_partition_month, meter_id, frame_hash,
                canonical_frame, frame_normalizer_version
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                ctx["raw_id"],
                ctx["raw_month"],
                ctx["meter_id"],
                ctx["frame_hash"],
                ctx["canonical_frame"],
                ctx["normalizer_version"],
            ),
        ),
        (
            "UPDATE meter_hca_telegram_snapshots SET superseded_at = now() WHERE id = %s",
            (ctx["snapshot_id"],),
        ),
        (
            "DELETE FROM meter_hca_monthly_history WHERE id = %s",
            (ctx["history_id"],),
        ),
        (
            "UPDATE meter_hca_monthly_history SET superseded_at = now() WHERE id = %s",
            (ctx["history_id"],),
        ),
        (
            "DELETE FROM meter_hca_telegram_snapshots WHERE id = %s",
            (ctx["snapshot_id"],),
        ),
    )
    for role in APP_ROLES:
        for table in HCA_TABLES:
            for privilege in ("INSERT", "UPDATE", "DELETE"):
                allowed = conn.execute(
                    "SELECT has_table_privilege(%s, %s, %s)",
                    (role, f"public.{table}", privilege),
                ).fetchone()[0]
                if allowed:
                    fail(f"{role} has {privilege} on {table}")
        for sequence in HCA_SEQUENCES:
            for privilege in ("USAGE", "UPDATE"):
                allowed = conn.execute(
                    "SELECT has_sequence_privilege(%s, %s, %s)",
                    (role, f"public.{sequence}", privilege),
                ).fetchone()[0]
                if allowed:
                    fail(f"{role} has {privilege} on {sequence}")
        for statement, params in statements:
            expect_sqlstate(conn, role, statement, "42501", params)
        can_begin = conn.execute(
            "SELECT has_function_privilege(%s, %s, 'EXECUTE')",
            (role, BEGIN_WRITE),
        ).fetchone()[0]
        if role == "sjv_worker":
            if not can_begin:
                fail("sjv_worker lost EXECUTE on sjv_hca_begin_telegram_write")
        elif can_begin:
            fail(f"{role} has EXECUTE on sjv_hca_begin_telegram_write")
    for table in HCA_TABLES:
        worker_select = conn.execute(
            "SELECT has_table_privilege('sjv_worker', %s, 'SELECT')",
            (f"public.{table}",),
        ).fetchone()[0]
        if not worker_select:
            fail(f"sjv_worker lost SELECT on {table}")
    print("PASS hca direct DML rejected for application roles")


def update_while_meter_held(conn, meter_id, statement, params):
    holder = connect()
    try:
        holder.execute("BEGIN")
        holder.execute(
            "SELECT id FROM meters WHERE id = %s FOR UPDATE",
            (meter_id,),
        )
        try:
            with conn.transaction():
                conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
                conn.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
                conn.execute(statement, params)
            fail("immutable HCA UPDATE was allowed")
        except psycopg.Error as exc:
            if exc.sqlstate == "55P03":
                fail("HCA UPDATE waited on the meter lock after the target row lock")
            if exc.sqlstate != "23514":
                fail(f"HCA UPDATE raised {exc.sqlstate}, expected 23514: {exc}")
        holder.execute("ROLLBACK")
    finally:
        holder.close()


def scenario_snapshot_update_lock_order(conn, ctx):
    update_while_meter_held(
        conn,
        ctx["meter_id"],
        "UPDATE meter_hca_telegram_snapshots SET current_consumption_hca = 11 WHERE id = %s",
        (ctx["snapshot_id"],),
    )
    print("PASS hca snapshot UPDATE without reverse lock order")


def scenario_history_update_lock_order(conn, ctx):
    update_while_meter_held(
        conn,
        ctx["meter_id"],
        "UPDATE meter_hca_monthly_history SET hca_value = 99 WHERE id = %s",
        (ctx["history_id"],),
    )
    print("PASS hca history UPDATE without reverse lock order")


def scenario_founding_accepted_receipt(conn):
    ctx = seed_fixture(
        conn,
        extra_receipts=(
            {"status": "duplicate"},
            {"status": "duplicate_delivery"},
        ),
    )
    snapshot_id = insert_archive(conn, ctx)
    stored = conn.execute(
        """
        SELECT ingest_source_id, source_stream_id
        FROM meter_hca_telegram_snapshots
        WHERE id = %s
        """,
        (snapshot_id,),
    ).fetchone()
    if stored != (ctx["source_id"], ctx["radio_id"]):
        fail(f"snapshot provenance is {stored}, expected founding source and radio stream")
    print("PASS hca founding accepted receipt")
    return ctx


def scenario_duplicate_not_founding(conn):
    ctx = seed_fixture(conn, receipt_status="duplicate")
    expect_archive_rejected(conn, ctx)
    print("PASS hca duplicate is not founding provenance")


def scenario_duplicate_delivery_not_founding(conn):
    ctx = seed_fixture(conn, receipt_status="duplicate_delivery")
    expect_archive_rejected(conn, ctx)
    print("PASS hca duplicate_delivery is not founding provenance")


def scenario_ambiguous_provenance(conn):
    ctx = seed_fixture(conn, extra_receipts=({"status": "accepted"},))
    expect_archive_rejected(conn, ctx)
    print("PASS hca ambiguous accepted provenance rejected")


def scenario_duplicate_source_mismatch(conn):
    ctx = seed_fixture(conn, extra_receipts=({"status": "duplicate"},))
    expect_archive_rejected(conn, ctx, ingest_source_id=ctx["extras"][0]["source_id"])
    print("PASS hca ingest_source_id must match founding accepted receipt")


def main():
    with connect() as conn:
        scenario_head(conn)
        scenario_update_triggers_skip_row_lock(conn)
        archived = scenario_founding_accepted_receipt(conn)
        scenario_direct_dml_rejected(conn, archived)
        scenario_snapshot_update_lock_order(conn, archived)
        scenario_history_update_lock_order(conn, archived)
        scenario_duplicate_not_founding(conn)
        scenario_duplicate_delivery_not_founding(conn)
        scenario_ambiguous_provenance(conn)
        scenario_duplicate_source_mismatch(conn)
        print("PASS hca_storage_migration_tests")


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        fail(f"database error {exc.sqlstate}: {exc}")
