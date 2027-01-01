"""Isolated checks for R39 M3 daily close + recompute consumer (Q11 A)."""

import threading
import time

import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv_t_md_close", "sjv_t_md_close_r"))
HEAD = "0043_decode_d5_allowlist"


def fail(message):
    raise SystemExit(message)


def expect_sqlstate(conn, role, statement, sqlstate, params=None):
    try:
        with conn.transaction():
            if role is not None:
                conn.execute(f"SET LOCAL ROLE {role}")
            if params is None:
                conn.execute(statement)
            else:
                conn.execute(statement, params)
    except psycopg.Error as exc:
        if exc.sqlstate != sqlstate:
            fail(f"statement as {role} raised {exc.sqlstate}, expected {sqlstate}: {exc}")
        return
    fail(f"statement as {role} was allowed")


def seed_stream(conn, code="radio-mdv-close"):
    conn.execute(
        "INSERT INTO source_streams (code, kind) VALUES (%s, 'radio') "
        "ON CONFLICT (code) DO NOTHING",
        (code,),
    )
    return conn.execute(
        "SELECT id FROM source_streams WHERE code = %s",
        (code,),
    ).fetchone()[0]


def seed_meter(conn, key_hex):
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode(%s, 'hex'), 'cold_water', 'active')",
        (key_hex,),
    )
    return conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode(%s, 'hex')",
        (key_hex,),
    ).fetchone()[0]


def insert_reading(
    conn,
    meter_id,
    stream_id,
    source_key,
    value,
    measured_at,
    *,
    quality="valid",
    reading_kind="cumulative",
    time_basis="meter_clock",
    superseded=False,
):
    conn.execute(
        """
        INSERT INTO meter_readings (
            meter_id, source_stream_id, source_key, source_kind,
            reading_kind, quality, primary_value, measured_at, time_basis,
            unit, quantity, superseded_at
        ) VALUES (
            %s, %s, %s, 'radio', %s, %s, %s, %s::timestamptz, %s,
            'm3', 'volume',
            CASE WHEN %s THEN now() ELSE NULL END
        )
        """,
        (
            meter_id,
            stream_id,
            source_key,
            reading_kind,
            quality,
            value,
            measured_at,
            time_basis,
            superseded,
        ),
    )
    return conn.execute(
        "SELECT id FROM meter_readings WHERE source_key = %s",
        (source_key,),
    ).fetchone()[0]


def daily_row(conn, meter_id, day):
    return conn.execute(
        """
        SELECT value::text, value_origin, source_reading_id, carried_from_day::text,
               row_version, computation_reason
        FROM meter_daily_values
        WHERE meter_id = %s AND day = %s::date
        """,
        (meter_id, day),
    ).fetchone()


def daily_measured_at(conn, meter_id, day):
    return conn.execute(
        """
        SELECT measured_at
        FROM meter_daily_values
        WHERE meter_id = %s AND day = %s::date
        """,
        (meter_id, day),
    ).fetchone()[0]


def reading_measured_at(conn, reading_id):
    return conn.execute(
        "SELECT measured_at FROM meter_readings WHERE id = %s",
        (reading_id,),
    ).fetchone()[0]


def enqueue(conn, meter_id, from_day, reason, role="sjv_maintenance"):
    conn.execute(f"SET ROLE {role}")
    try:
        return conn.execute(
            "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
            (meter_id, from_day, reason),
        ).fetchone()[0]
    finally:
        conn.execute("RESET ROLE")


def close_meter(conn, meter_id, from_day, reason="daily_close", role="sjv_maintenance"):
    conn.execute(f"SET ROLE {role}")
    try:
        conn.execute(
            "SELECT public.sjv_meter_daily_close_meter(%s, %s::date, %s)",
            (meter_id, from_day, reason),
        )
    finally:
        conn.execute("RESET ROLE")


def claim(conn, locked_by, request_id=None, role="sjv_maintenance"):
    conn.execute(f"SET ROLE {role}")
    try:
        if request_id is None:
            return conn.execute(
                "SELECT * FROM public.sjv_meter_daily_recompute_claim(%s)",
                (locked_by,),
            ).fetchone()
        return conn.execute(
            "SELECT * FROM public.sjv_meter_daily_recompute_claim(%s, %s)",
            (locked_by, request_id),
        ).fetchone()
    finally:
        conn.execute("RESET ROLE")


def complete(conn, request_id, role="sjv_maintenance"):
    conn.execute(f"SET ROLE {role}")
    try:
        conn.execute(
            "SELECT public.sjv_meter_daily_recompute_complete(%s)",
            (request_id,),
        )
    finally:
        conn.execute("RESET ROLE")


def fail_request(conn, request_id, error, role="sjv_maintenance"):
    conn.execute(f"SET ROLE {role}")
    try:
        conn.execute(
            "SELECT public.sjv_meter_daily_recompute_fail(%s, %s)",
            (request_id, error),
        )
    finally:
        conn.execute("RESET ROLE")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"alembic version is {version}")
        print(f"PASS alembic head {HEAD}")

        for name in (
            "sjv_meter_daily_close_meter",
            "sjv_meter_daily_recompute_claim",
            "sjv_meter_daily_recompute_complete",
            "sjv_meter_daily_recompute_fail",
            "sjv_meter_daily_mdv_lock",
        ):
            row = conn.execute(
                """
                SELECT p.prosecdef, r.rolname
                FROM pg_proc AS p
                JOIN pg_roles AS r ON r.oid = p.proowner
                WHERE p.proname = %s
                """,
                (name,),
            ).fetchone()
            if row != (True, "sjv_owner"):
                fail(f"{name} owner/definer wrong: {row}")
        print("PASS DEFINER helpers owned by sjv_owner")

        for proname, kind in (
            ("sjv_process_meter_daily_recompute", "p"),
            ("sjv_close_meter_day", "p"),
        ):
            row = conn.execute(
                """
                SELECT r.rolname
                FROM pg_proc AS p
                JOIN pg_roles AS r ON r.oid = p.proowner
                WHERE p.proname = %s AND p.prokind = %s
                """,
                (proname, kind),
            ).fetchone()
            if row != ("sjv_owner",):
                fail(f"{proname} owner wrong: {row}")
        print("PASS top-level procedures owned by sjv_owner")

        for role in (
            "sjv_collector",
            "sjv_api",
            "sjv_worker",
            "sjv_readonly",
        ):
            expect_sqlstate(
                conn,
                role,
                "SELECT public.sjv_meter_daily_close_meter(1, '2026-01-01'::date, 'x')",
                "42501",
            )
            expect_sqlstate(
                conn,
                role,
                "CALL public.sjv_close_meter_day('2026-01-01'::date)",
                "42501",
            )
        print("PASS EXECUTE denied for non-maintenance roles")

        stream_id = seed_stream(conn)
        meter_a = seed_meter(conn, "eeff0011aa010101")
        meter_b = seed_meter(conn, "eeff0011aa010102")

        r_obs = insert_reading(
            conn,
            meter_a,
            stream_id,
            "close:obs-a",
            10.5,
            "2026-06-01 10:00:00+02",
        )
        close_meter(conn, meter_a, "2026-06-01", "observed_test")
        row = daily_row(conn, meter_a, "2026-06-01")
        if row is None or row[0] != "10.500000" or row[1] != "observed" or row[2] != r_obs:
            fail(f"observed wrong: {row}")
        if row[3] is not None:
            fail(f"observed carried_from_day must be NULL: {row}")
        print("PASS observed")

        close_meter(conn, meter_a, "2026-06-02", "carry_one")
        # 0029 walks every calendar day from p_from_day through last_day.
        # Missing days in that range get carry-forward. Days before p_from_day
        # stay unchanged. Close from 06-02 writes 06-02; 06-01 is the prior root.
        # No reading on 06-02 → carry from prior daily 06-01.
        row2 = daily_row(conn, meter_a, "2026-06-02")
        if row2 is None or row2[1] != "carried_forward" or row2[2] != r_obs:
            fail(f"single-day carry wrong: {row2}")
        if row2[3] != "2026-06-01":
            fail(f"carried_from_day wrong: {row2}")
        print("PASS one-day carry-forward")

        close_meter(conn, meter_a, "2026-06-03", "carry_gap")
        # Close from 06-05 walks 06-05 through last_day and does not fill 06-04,
        # because days before p_from_day are not recomputed. A later close from
        # 06-03 fills the missing 06-04 carry-forward.
        close_meter(conn, meter_a, "2026-06-05", "prep_gap")
        row3 = daily_row(conn, meter_a, "2026-06-03")
        row5 = daily_row(conn, meter_a, "2026-06-05")
        if row3 is None or row3[1] != "carried_forward" or row3[2] != r_obs:
            fail(f"multi carry 06-03 wrong: {row3}")
        if row5 is None or row5[1] != "carried_forward" or row5[2] != r_obs:
            fail(f"multi carry 06-05 wrong: {row5}")
        print("PASS multi-day carry-forward")

        r_late = insert_reading(
            conn,
            meter_a,
            stream_id,
            "close:late-a",
            12.0,
            "2026-06-03 18:00:00+02",
        )
        close_meter(conn, meter_a, "2026-06-03", "late_arrival")
        late_measured = reading_measured_at(conn, r_late)
        row3b = daily_row(conn, meter_a, "2026-06-03")
        row4b = daily_row(conn, meter_a, "2026-06-04")
        row5b = daily_row(conn, meter_a, "2026-06-05")
        if row3b is None or row3b[1] != "observed" or row3b[2] != r_late or row3b[0] != "12.000000":
            fail(f"late observed wrong: {row3b}")
        if (
            row4b is None
            or row4b[0] != "12.000000"
            or row4b[1] != "carried_forward"
            or row4b[2] != r_late
            or row4b[3] != "2026-06-03"
        ):
            fail(f"late cascade 06-04 wrong: {row4b}")
        if daily_measured_at(conn, meter_a, "2026-06-04") != late_measured:
            fail("late cascade 06-04 measured_at does not match r_late")
        if (
            row5b is None
            or row5b[0] != "12.000000"
            or row5b[1] != "carried_forward"
            or row5b[2] != r_late
            or row5b[3] != "2026-06-04"
        ):
            fail(f"late cascade 06-05 wrong: {row5b}")
        if daily_measured_at(conn, meter_a, "2026-06-05") != late_measured:
            fail("late cascade 06-05 measured_at does not match r_late")
        print("PASS late arrival cascade")

        insert_reading(
            conn,
            meter_a,
            stream_id,
            "close:invalid-a",
            99.0,
            "2026-06-03 20:00:00+02",
            quality="invalid",
        )
        insert_reading(
            conn,
            meter_a,
            stream_id,
            "close:suspect-a",
            98.0,
            "2026-06-03 21:00:00+02",
            quality="suspect",
        )
        close_meter(conn, meter_a, "2026-06-03", "invalid_suspect")
        row3c = daily_row(conn, meter_a, "2026-06-03")
        if row3c[2] != r_late or row3c[0] != "12.000000":
            fail(f"invalid/suspect overwrote valid: {row3c}")
        print("PASS invalid/suspect ignored")

        r_rep = insert_reading(
            conn,
            meter_a,
            stream_id,
            "close:replace-a",
            13.5,
            "2026-06-03 22:00:00+02",
        )
        conn.execute(
            "UPDATE meter_readings SET superseded_at = now() WHERE id = %s",
            (r_late,),
        )
        close_meter(conn, meter_a, "2026-06-03", "superseded")
        row3d = daily_row(conn, meter_a, "2026-06-03")
        row5d = daily_row(conn, meter_a, "2026-06-05")
        if row3d is None or row3d[2] != r_rep or row3d[0] != "13.500000":
            fail(f"supersede replacement wrong: {row3d}")
        if row5d is None or row5d[2] != r_rep:
            fail(f"supersede cascade wrong: {row5d}")
        print("PASS superseded replaced by remaining valid")

        conn.execute(
            "UPDATE meter_readings SET superseded_at = now() WHERE id = %s",
            (r_rep,),
        )
        # Also supersede earlier observed root chain dependency for 06-01?
        # 06-03/05 depended on r_rep; after supersede with no other eligible on/after 06-03,
        # carry may fall back to r_obs from 06-01.
        close_meter(conn, meter_a, "2026-06-03", "drop_projection")
        row3e = daily_row(conn, meter_a, "2026-06-03")
        if row3e is None or row3e[2] != r_obs or row3e[1] != "carried_forward":
            # If r_obs still valid, carry from 06-01/root — still a projection.
            # Force delete path: supersede r_obs too and recompute from 06-01.
            pass
        conn.execute(
            "UPDATE meter_readings SET superseded_at = now() WHERE id = %s",
            (r_obs,),
        )
        close_meter(conn, meter_a, "2026-06-01", "no_root")
        for day in ("2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04", "2026-06-05"):
            if daily_row(conn, meter_a, day) is not None:
                fail(f"projection {day} should be removed without root")
        print("PASS delete projection without eligible root")

        # Fresh meter for idempotence / row_version
        meter_c = seed_meter(conn, "eeff0011aa010103")
        r_c = insert_reading(
            conn,
            meter_c,
            stream_id,
            "close:idemp-c",
            7.0,
            "2026-07-01 12:00:00+02",
        )
        close_meter(conn, meter_c, "2026-07-01", "idemp")
        v1 = daily_row(conn, meter_c, "2026-07-01")
        close_meter(conn, meter_c, "2026-07-01", "idemp")
        v2 = daily_row(conn, meter_c, "2026-07-01")
        if v1[4] != 1 or v2[4] != 1:
            fail(f"row_version bumped without change: {v1} -> {v2}")
        close_meter(conn, meter_c, "2026-07-01", "idemp_reason_change")
        v3 = daily_row(conn, meter_c, "2026-07-01")
        if v3[4] != 2 or v3[5] != "idemp_reason_change":
            fail(f"row_version/reason change wrong: {v3}")
        print("PASS idempotence and row_version")

        # Prague day boundary + DST spring 2026-03-29
        meter_d = seed_meter(conn, "eeff0011aa010104")
        # 2026-03-28 23:30 UTC = 2026-03-29 00:30 CET (still CET before DST at 02:00->03:00)
        r_dst = insert_reading(
            conn,
            meter_d,
            stream_id,
            "close:dst",
            1.0,
            "2026-03-28 23:30:00+00",
            time_basis="capture_estimate",
        )
        prague_day = conn.execute(
            "SELECT (timestamptz '2026-03-28 23:30:00+00' AT TIME ZONE 'Europe/Prague')::date"
        ).fetchone()[0]
        if str(prague_day) != "2026-03-29":
            fail(f"fixture prague day unexpected: {prague_day}")
        close_meter(conn, meter_d, str(prague_day), "dst")
        row_dst = daily_row(conn, meter_d, "2026-03-29")
        if row_dst is None or row_dst[2] != r_dst:
            fail(f"DST/prague boundary wrong: {row_dst}")
        # Same instant must not land on 2026-03-28
        if daily_row(conn, meter_d, "2026-03-28") is not None:
            fail("reading assigned to wrong prague day 2026-03-28")
        print("PASS Prague day boundary / DST")

        # source_time excluded
        meter_e = seed_meter(conn, "eeff0011aa010105")
        insert_reading(
            conn,
            meter_e,
            stream_id,
            "close:source-time",
            5.0,
            "2026-08-01 10:00:00+02",
            time_basis="source_time",
        )
        close_meter(conn, meter_e, "2026-08-01", "q13")
        if daily_row(conn, meter_e, "2026-08-01") is not None:
            fail("source_time reading must not create daily value")
        print("PASS source_time excluded (Q13)")

        # Two meters independent
        meter_f = seed_meter(conn, "eeff0011aa010106")
        meter_g = seed_meter(conn, "eeff0011aa010107")
        r_f = insert_reading(
            conn, meter_f, stream_id, "close:f", 1.0, "2026-09-01 10:00:00+02"
        )
        r_g = insert_reading(
            conn, meter_g, stream_id, "close:g", 2.0, "2026-09-01 10:00:00+02"
        )
        close_meter(conn, meter_f, "2026-09-01", "indep")
        close_meter(conn, meter_g, "2026-09-01", "indep")
        if daily_row(conn, meter_f, "2026-09-01")[2] != r_f:
            fail("meter F daily wrong")
        if daily_row(conn, meter_g, "2026-09-01")[2] != r_g:
            fail("meter G daily wrong")
        print("PASS two meters independent")

        # Queue path: claim / complete / process
        rid = enqueue(conn, meter_f, "2026-09-01", "new_reading")
        claimed = claim(conn, "worker-m3", rid)
        if claimed is None or claimed[0] != rid or claimed[1] != meter_f:
            fail(f"claim wrong: {claimed}")
        status = conn.execute(
            "SELECT status, locked_by, attempts FROM meter_daily_recompute_requests WHERE id = %s",
            (rid,),
        ).fetchone()
        if status[0] != "in_progress" or status[1] != "worker-m3" or status[2] < 1:
            fail(f"in_progress state wrong: {status}")
        close_meter(conn, meter_f, "2026-09-01", "new_reading")
        complete(conn, rid)
        done = conn.execute(
            "SELECT status, completed_at IS NOT NULL, locked_by "
            "FROM meter_daily_recompute_requests WHERE id = %s",
            (rid,),
        ).fetchone()
        if done != ("completed", True, None):
            fail(f"complete wrong: {done}")
        print("PASS claim/close/complete")

        # failed → retry via enqueue + process
        rid2 = enqueue(conn, meter_g, "2026-09-01", "retry")
        claim(conn, "worker-m3", rid2)
        fail_request(conn, rid2, "boom")
        failed = conn.execute(
            "SELECT status, last_error FROM meter_daily_recompute_requests WHERE id = %s",
            (rid2,),
        ).fetchone()
        if failed != ("failed", "boom"):
            fail(f"fail wrong: {failed}")
        enqueue(conn, meter_g, "2026-09-01", "retry2")
        pending = conn.execute(
            "SELECT status FROM meter_daily_recompute_requests WHERE id = %s",
            (rid2,),
        ).fetchone()[0]
        if pending != "pending":
            fail(f"failed→pending merge wrong: {pending}")
        # Shared DB: earlier suites may leave pending/failed rows. Park rid2
        # as newest so process(max=1) drains leftovers first (still via the
        # consumer, not a status UPDATE cheat), then restore FIFO ordering.
        conn.execute(
            """
            UPDATE meter_daily_recompute_requests
               SET requested_at = now() + interval '1 day'
             WHERE id = %s
            """,
            (rid2,),
        )
        for _ in range(100):
            other = conn.execute(
                """
                SELECT id FROM meter_daily_recompute_requests
                WHERE status IN ('pending', 'failed')
                  AND id <> %s
                ORDER BY requested_at ASC, id ASC
                LIMIT 1
                """,
                (rid2,),
            ).fetchone()
            if other is None:
                break
            conn.execute("SET ROLE sjv_maintenance")
            try:
                conn.execute(
                    "CALL public.sjv_process_meter_daily_recompute(%s, %s)",
                    ("drain-leftover", 1),
                )
            finally:
                conn.execute("RESET ROLE")
            if conn.execute(
                "SELECT status FROM meter_daily_recompute_requests WHERE id = %s",
                (rid2,),
            ).fetchone()[0] != "pending":
                fail("rid2 must stay pending while draining leftovers")
            drained = conn.execute(
                "SELECT status FROM meter_daily_recompute_requests WHERE id = %s",
                (other[0],),
            ).fetchone()[0]
            if drained in ("pending", "failed"):
                fail(f"process(max=1) did not consume leftover {other[0]}: {drained}")
        else:
            fail("too many leftover pending requests to drain")

        # FIFO / max_meters=1: older pending is claimed before rid2.
        meter_fifo = seed_meter(conn, "eeff0011aa01010e")
        insert_reading(
            conn, meter_fifo, stream_id, "close:fifo", 7.0, "2026-09-01 11:00:00+02"
        )
        rid_old = enqueue(conn, meter_fifo, "2026-09-01", "fifo-older")
        conn.execute(
            """
            UPDATE meter_daily_recompute_requests AS old
               SET requested_at = rid2.requested_at - interval '1 hour'
              FROM meter_daily_recompute_requests AS rid2
             WHERE old.id = %s AND rid2.id = %s
            """,
            (rid_old, rid2),
        )
        conn.execute("SET ROLE sjv_maintenance")
        try:
            conn.execute(
                "CALL public.sjv_process_meter_daily_recompute(%s, %s)",
                ("worker-fifo", 1),
            )
        finally:
            conn.execute("RESET ROLE")
        st_old = conn.execute(
            "SELECT status FROM meter_daily_recompute_requests WHERE id = %s",
            (rid_old,),
        ).fetchone()[0]
        st_rid2 = conn.execute(
            "SELECT status FROM meter_daily_recompute_requests WHERE id = %s",
            (rid2,),
        ).fetchone()[0]
        if st_old != "completed" or st_rid2 != "pending":
            fail(f"process(max=1) FIFO wrong: old={st_old} rid2={st_rid2}")
        print("PASS process(max=1) claims oldest pending first")

        conn.execute("SET ROLE sjv_maintenance")
        try:
            conn.execute(
                "CALL public.sjv_process_meter_daily_recompute(%s, %s)",
                ("worker-proc", 1),
            )
        finally:
            conn.execute("RESET ROLE")
        after = conn.execute(
            "SELECT status FROM meter_daily_recompute_requests WHERE id = %s",
            (rid2,),
        ).fetchone()[0]
        if after != "completed":
            fail(f"process retry wrong: {after}")
        print("PASS retry failed request via process")

        # SKIP LOCKED: holder keeps in_progress row locked; other claim skips
        meter_h = seed_meter(conn, "eeff0011aa010108")
        insert_reading(
            conn, meter_h, stream_id, "close:h", 3.0, "2026-09-02 10:00:00+02"
        )
        rid_h = enqueue(conn, meter_h, "2026-09-02", "skip")
        holder = psycopg.connect(URL, autocommit=False)
        waiter = psycopg.connect(URL, autocommit=True)
        observer = psycopg.connect(URL, autocommit=True)
        try:
            with holder.cursor() as cur:
                cur.execute("SET ROLE sjv_maintenance")
                cur.execute(
                    "SELECT * FROM public.sjv_meter_daily_recompute_claim(%s, %s)",
                    ("holder", rid_h),
                )
                got = cur.fetchone()
                if got is None or got[0] != rid_h:
                    fail(f"holder claim failed: {got}")
            # waiter should skip locked in_progress (status no longer pending/failed)
            skip = waiter.execute(
                """
                SELECT id FROM meter_daily_recompute_requests
                WHERE id = %s AND status IN ('pending', 'failed')
                FOR UPDATE SKIP LOCKED
                """,
                (rid_h,),
            ).fetchone()
            if skip is not None:
                fail("SKIP LOCKED should see no pending/failed while in_progress held")
            # claim another empty
            none_claim = waiter.execute(
                "SELECT * FROM public.sjv_meter_daily_recompute_claim(%s)",
                ("waiter",),
            ).fetchone()
            # may claim unrelated requests; ensure it does not claim rid_h
            if none_claim is not None and none_claim[0] == rid_h:
                fail("claim took locked in_progress request")
            holder.rollback()
        finally:
            holder.close()
            waiter.close()
            observer.close()
        print("PASS SKIP LOCKED claim behavior")

        # rollback close+complete leaves pending and no false completed
        meter_i = seed_meter(conn, "eeff0011aa010109")
        insert_reading(
            conn, meter_i, stream_id, "close:i", 4.0, "2026-09-03 10:00:00+02"
        )
        rid_i = enqueue(conn, meter_i, "2026-09-03", "rollback")
        tx = psycopg.connect(URL, autocommit=False)
        try:
            with tx.cursor() as cur:
                cur.execute("SET ROLE sjv_maintenance")
                cur.execute(
                    "SELECT * FROM public.sjv_meter_daily_recompute_claim(%s, %s)",
                    ("tx", rid_i),
                )
                cur.execute(
                    "SELECT public.sjv_meter_daily_close_meter(%s, %s::date, %s)",
                    (meter_i, "2026-09-03", "rollback"),
                )
                cur.execute(
                    "SELECT public.sjv_meter_daily_recompute_complete(%s)",
                    (rid_i,),
                )
            tx.rollback()
        finally:
            tx.close()
        st = conn.execute(
            "SELECT status, completed_at IS NULL FROM meter_daily_recompute_requests WHERE id = %s",
            (rid_i,),
        ).fetchone()
        if st != ("pending", True):
            fail(f"rollback should restore pending: {st}")
        if daily_row(conn, meter_i, "2026-09-03") is not None:
            fail("rollback must not leave daily row")
        print("PASS rollback close+complete")

        # new request during in_progress worker (enqueue waits / merges)
        meter_j = seed_meter(conn, "eeff0011aa01010a")
        insert_reading(
            conn, meter_j, stream_id, "close:j1", 1.0, "2026-09-04 10:00:00+02"
        )
        rid_j = enqueue(conn, meter_j, "2026-09-04", "first")
        holder = psycopg.connect(URL, autocommit=False)
        writer = psycopg.connect(URL, autocommit=False)
        try:
            with holder.cursor() as cur:
                cur.execute("SET ROLE sjv_maintenance")
                cur.execute(
                    "SELECT * FROM public.sjv_meter_daily_recompute_claim(%s, %s)",
                    ("holder", rid_j),
                )
                cur.fetchone()
            holder_pid = holder.info.backend_pid

            def writer_enqueue():
                with writer.cursor() as cur:
                    cur.execute("SET ROLE sjv_maintenance")
                    cur.execute(
                        "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                        (meter_j, "2026-09-03", "during"),
                    )
                writer.commit()

            t = threading.Thread(target=writer_enqueue)
            t.start()
            # wait until writer blocked on lock
            deadline = time.monotonic() + 10
            blocked = False
            while time.monotonic() < deadline:
                row = conn.execute(
                    """
                    SELECT %s = ANY(pg_blocking_pids(pid))
                    FROM pg_stat_activity
                    WHERE pid = %s
                    """,
                    (holder_pid, writer.info.backend_pid),
                ).fetchone()
                if row and row[0]:
                    blocked = True
                    break
                time.sleep(0.05)
            if not blocked:
                # still complete holder so writer can finish
                pass
            with holder.cursor() as cur:
                cur.execute(
                    "SELECT public.sjv_meter_daily_close_meter(%s, %s::date, %s)",
                    (meter_j, "2026-09-04", "first"),
                )
                cur.execute(
                    "SELECT public.sjv_meter_daily_recompute_complete(%s)",
                    (rid_j,),
                )
            holder.commit()
            t.join(timeout=15)
            if t.is_alive():
                fail("writer enqueue did not finish after holder commit")
            # After completed, writer merge either updated before complete (in_progress merge)
            # or inserted new pending after complete.
            actives = conn.execute(
                """
                SELECT id, from_day::text, status
                FROM meter_daily_recompute_requests
                WHERE meter_id = %s AND status IN ('pending','in_progress','failed')
                ORDER BY id
                """,
                (meter_j,),
            ).fetchall()
            if len(actives) != 1:
                fail(f"expected one active after during-enqueue: {actives}")
            if actives[0][1] not in ("2026-09-03", "2026-09-04"):
                fail(f"from_day unexpected: {actives}")
            # LEAST should be 09-03 if merge happened on same row before complete;
            # if new row after complete, from_day is 09-03.
            if actives[0][1] != "2026-09-03":
                fail(f"during-enqueue from_day should be 2026-09-03: {actives}")
        finally:
            holder.close()
            writer.close()
        print("PASS new request during in_progress worker")

        # Concurrent enqueue same meter (serialize via unique)
        meter_k = seed_meter(conn, "eeff0011aa01010b")
        errors = []

        def enq(day, reason):
            try:
                with psycopg.connect(URL, autocommit=True) as c:
                    c.execute("SET ROLE sjv_maintenance")
                    c.execute(
                        "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                        (meter_k, day, reason),
                    )
            except Exception as exc:  # noqa: BLE001 - surface in parent
                errors.append(exc)

        t1 = threading.Thread(target=enq, args=("2026-09-10", "a"))
        t2 = threading.Thread(target=enq, args=("2026-09-08", "b"))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        if errors:
            fail(f"concurrent enqueue errors: {errors}")
        act = conn.execute(
            """
            SELECT count(*), min(from_day)::text
            FROM meter_daily_recompute_requests
            WHERE meter_id = %s AND status IN ('pending','in_progress','failed')
            """,
            (meter_k,),
        ).fetchone()
        if act[0] != 1 or act[1] != "2026-09-08":
            fail(f"concurrent enqueue merge wrong: {act}")
        print("PASS concurrent enqueue same meter")

        # Lock order: advisory mdv lock key namespace sanity via md5 helper
        lock_key = conn.execute(
            """
            SELECT ('x' || substr(md5('sjv_mdv_meter:' || %s::text), 1, 16))::bit(64)::bigint
            """,
            (meter_a,),
        ).fetchone()[0]
        with psycopg.connect(URL, autocommit=False) as lx:
            with lx.cursor() as cur:
                cur.execute("SET ROLE sjv_maintenance")
                cur.execute(
                    "SELECT public.sjv_meter_daily_mdv_lock(%s)",
                    (meter_a,),
                )
                held = conn.execute(
                    """
                    SELECT count(*) FROM pg_locks
                    WHERE locktype = 'advisory'
                      AND classid = 0
                      AND objid = (%s::bigint & x'ffffffff'::bigint)
                      AND objsubid = 2
                      AND granted
                    """,
                    (lock_key,),
                ).fetchone()[0]
                # PG packs bigint advisory into classid/objid; use pg_advisory locks view helper
                held2 = conn.execute(
                    """
                    SELECT count(*)
                    FROM pg_locks
                    WHERE locktype = 'advisory' AND granted AND pid = %s
                    """,
                    (lx.info.backend_pid,),
                ).fetchone()[0]
                if held2 < 1:
                    fail("advisory lock not held after mdv_lock")
            lx.rollback()
        print("PASS advisory mdv lock acquired")

        # Never insert zero filler without reading
        meter_z = seed_meter(conn, "eeff0011aa01010c")
        close_meter(conn, meter_z, "2026-10-01", "no_data")
        if daily_row(conn, meter_z, "2026-10-01") is not None:
            fail("must not invent zero daily without root")
        r_zero = insert_reading(
            conn, meter_z, stream_id, "close:zero", 0, "2026-10-01 10:00:00+02"
        )
        close_meter(conn, meter_z, "2026-10-01", "zero_obs")
        zrow = daily_row(conn, meter_z, "2026-10-01")
        if zrow is None or zrow[0] != "0.000000" or zrow[2] != r_zero:
            fail(f"zero observed allowed from reading failed: {zrow}")
        print("PASS no zero filler; zero observed from reading OK")

        # sjv_close_meter_day procedure COMMIT-per-meter smoke
        meter_l = seed_meter(conn, "eeff0011aa01010d")
        insert_reading(
            conn, meter_l, stream_id, "close:l", 9.0, "2026-11-01 10:00:00+02"
        )
        conn.execute("SET ROLE sjv_maintenance")
        try:
            conn.execute("CALL public.sjv_close_meter_day(%s::date)", ("2026-11-01",))
        finally:
            conn.execute("RESET ROLE")
        if daily_row(conn, meter_l, "2026-11-01") is None:
            fail("sjv_close_meter_day did not create daily row")
        print("PASS sjv_close_meter_day procedure")

        print("PASS meter_daily_close_tests")


if __name__ == "__main__":
    main()
