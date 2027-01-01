"""Isolated checks for R39 M1b meter_daily_recompute_requests queue."""

import threading
import time

import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv_t_md_recompute", "sjv_t_md_recompute_r"))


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


def enqueue(conn, meter_id, from_day, reason, role=None):
    if role is not None:
        conn.execute(f"SET ROLE {role}")
    try:
        return conn.execute(
            "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
            (meter_id, from_day, reason),
        ).fetchone()[0]
    finally:
        if role is not None:
            conn.execute("RESET ROLE")


def seed_meters(conn):
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode('ccddeeff0011aa01', 'hex'), 'cold_water', 'active')"
    )
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode('ccddeeff0011aa02', 'hex'), 'cold_water', 'active')"
    )
    meter_a = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode('ccddeeff0011aa01', 'hex')"
    ).fetchone()[0]
    meter_b = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode('ccddeeff0011aa02', 'hex')"
    ).fetchone()[0]
    return meter_a, meter_b


def active_rows(conn, meter_id):
    return conn.execute(
        """
        SELECT id, from_day::text, status, reason, reasons_seen
        FROM meter_daily_recompute_requests
        WHERE meter_id = %s
          AND status IN ('pending', 'in_progress', 'failed')
        ORDER BY id
        """,
        (meter_id,),
    ).fetchall()


def complete_active(conn, *meter_ids):
    conn.execute(
        """
        UPDATE meter_daily_recompute_requests
        SET status = 'completed', completed_at = now(),
            locked_by = NULL, locked_at = NULL
        WHERE meter_id = ANY(%s)
          AND status IN ('pending', 'in_progress', 'failed')
        """,
        (list(meter_ids),),
    )


def wait_for_lock_block(observer, waiter_pid, holder_pid, timeout_s=15.0):
    """Return True once waiter_pid is blocked by holder_pid (Lock wait)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        row = observer.execute(
            """
            SELECT
                %s = ANY(pg_blocking_pids(%s)) AS blocked_by_holder,
                wait_event_type,
                wait_event,
                state
            FROM pg_stat_activity
            WHERE pid = %s
            """,
            (holder_pid, waiter_pid, waiter_pid),
        ).fetchone()
        if row is not None and row[0] is True and row[1] == "Lock":
            return True
        time.sleep(0.05)
    return False


def main():
    meter_a = None
    meter_b = None
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != ("0043_decode_d5_allowlist",):
            fail(f"alembic version is {version}")
        print("PASS alembic head 0043_decode_d5_allowlist")

        exists = conn.execute(
            "SELECT 1 FROM pg_class "
            "WHERE relname = 'meter_daily_recompute_requests' AND relkind = 'r'"
        ).fetchone()
        if exists is None:
            fail("meter_daily_recompute_requests missing")
        print("PASS table exists")

        owner = conn.execute(
            "SELECT relowner::regrole::text FROM pg_class "
            "WHERE relname = 'meter_daily_recompute_requests'"
        ).fetchone()[0]
        if owner != "sjv_owner":
            fail(f"owner is {owner}")
        print("PASS owner sjv_owner")

        idx = conn.execute(
            """
            SELECT pg_get_indexdef(i.indexrelid)
            FROM pg_index AS i
            JOIN pg_class AS c ON c.oid = i.indexrelid
            WHERE c.relname = 'uq_meter_daily_recompute_requests_active_meter'
            """
        ).fetchone()
        if idx is None or "UNIQUE" not in idx[0]:
            fail(f"active unique index missing/wrong: {idx}")
        if "pending" not in idx[0] or "in_progress" not in idx[0] or "failed" not in idx[0]:
            fail(f"active unique predicate wrong: {idx[0]}")
        print("PASS partial unique index")

        fn = conn.execute(
            """
            SELECT p.prosecdef, r.rolname
            FROM pg_proc AS p
            JOIN pg_roles AS r ON r.oid = p.proowner
            WHERE p.proname = 'sjv_meter_daily_recompute_enqueue'
            """
        ).fetchone()
        if fn != (True, "sjv_owner"):
            fail(f"enqueue function owner/definer wrong: {fn}")
        print("PASS enqueue DEFINER owner")

        meter_a, meter_b = seed_meters(conn)

        rid = enqueue(conn, meter_a, "2026-12-01", "new_reading", role="sjv_worker")
        row = conn.execute(
            "SELECT meter_id, from_day::text, status, reason, reasons_seen, attempts, "
            "completed_at IS NULL "
            "FROM meter_daily_recompute_requests WHERE id = %s",
            (rid,),
        ).fetchone()
        if row != (
            meter_a,
            "2026-12-01",
            "pending",
            "new_reading",
            ["new_reading"],
            0,
            True,
        ):
            fail(f"new request row wrong: {row}")
        print("PASS insert new pending request")

        expect_sqlstate(
            conn,
            "sjv_worker",
            "SELECT public.sjv_meter_daily_recompute_enqueue(999999999, '2026-12-01'::date, 'x')",
            "23503",
        )
        print("PASS FK reject missing meter_id")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_recompute_requests (
                meter_id, from_day, reason, requested_at, status, attempts
            ) VALUES (%s, '2026-12-01', 'x', now(), 'bogus', 0)
            """,
            "23514",
            (meter_a,),
        )
        print("PASS reject invalid status")

        conn.execute(
            "INSERT INTO meters (meter_key, medium, status) "
            "VALUES (decode('ccddeeff0011aa03', 'hex'), 'cold_water', 'active')"
        )
        meter_status = conn.execute(
            "SELECT id FROM meters WHERE meter_key = decode('ccddeeff0011aa03', 'hex')"
        ).fetchone()[0]
        status_rid = conn.execute(
            """
            INSERT INTO meter_daily_recompute_requests (
                meter_id, from_day, reason, requested_at, status, attempts
            ) VALUES (%s, '2026-01-01', 'status_probe', now(), 'pending', 0)
            RETURNING id
            """,
            (meter_status,),
        ).fetchone()[0]
        for status in ("pending", "in_progress", "failed"):
            conn.execute(
                """
                UPDATE meter_daily_recompute_requests
                SET status = %s, completed_at = NULL, last_error = NULL,
                    locked_by = NULL, locked_at = NULL
                WHERE id = %s
                """,
                (status, status_rid),
            )
            got = conn.execute(
                "SELECT status, completed_at IS NULL "
                "FROM meter_daily_recompute_requests WHERE id = %s",
                (status_rid,),
            ).fetchone()
            if got != (status, True):
                fail(f"allowed status {status} rejected or inconsistent: {got}")
        conn.execute(
            """
            UPDATE meter_daily_recompute_requests
            SET status = 'completed', completed_at = now(),
                locked_by = NULL, locked_at = NULL
            WHERE id = %s
            """,
            (status_rid,),
        )
        got = conn.execute(
            "SELECT status, completed_at IS NOT NULL "
            "FROM meter_daily_recompute_requests WHERE id = %s",
            (status_rid,),
        ).fetchone()
        if got != ("completed", True):
            fail(f"completed status rejected or missing completed_at: {got}")
        print("PASS all four status values accepted")

        rid2 = enqueue(conn, meter_a, "2026-11-30", "late_arrival", role="sjv_worker")
        if rid2 != rid:
            fail(f"merge should keep same active id: {rid2} vs {rid}")
        merged = conn.execute(
            "SELECT from_day::text, status, reason, reasons_seen "
            "FROM meter_daily_recompute_requests WHERE id = %s",
            (rid,),
        ).fetchone()
        if merged[0] != "2026-11-30":
            fail(f"from_day LEAST failed: {merged}")
        if merged[1] != "pending":
            fail(f"status should stay pending: {merged}")
        if merged[2] != "late_arrival":
            fail(f"reason not updated: {merged}")
        if set(merged[3]) != {"new_reading", "late_arrival"}:
            fail(f"reasons_seen merge failed: {merged[3]}")
        if len(active_rows(conn, meter_a)) != 1:
            fail("more than one active request after merge")
        print("PASS merge LEAST(from_day) and reasons_seen")

        conn.execute(
            "UPDATE meter_daily_recompute_requests "
            "SET status = 'failed', last_error = 'boom' WHERE id = %s",
            (rid,),
        )
        enqueue(conn, meter_a, "2026-12-02", "manual", role="sjv_maintenance")
        failed_merge = conn.execute(
            "SELECT status, from_day::text, reason FROM meter_daily_recompute_requests "
            "WHERE id = %s",
            (rid,),
        ).fetchone()
        if failed_merge != ("pending", "2026-11-30", "manual"):
            fail(f"failed→pending merge wrong: {failed_merge}")
        print("PASS failed → pending on merge")

        conn.execute(
            "UPDATE meter_daily_recompute_requests "
            "SET status = 'in_progress', locked_by = 'worker-1', locked_at = now() "
            "WHERE id = %s",
            (rid,),
        )
        enqueue(conn, meter_a, "2026-11-29", "superseded", role="sjv_worker")
        inprog = conn.execute(
            "SELECT status, from_day::text, reason FROM meter_daily_recompute_requests "
            "WHERE id = %s",
            (rid,),
        ).fetchone()
        if inprog != ("in_progress", "2026-11-29", "superseded"):
            fail(f"in_progress merge wrong: {inprog}")
        print("PASS in_progress preserved on merge with earlier from_day")

        conn.execute(
            "UPDATE meter_daily_recompute_requests "
            "SET status = 'completed', completed_at = now(), locked_by = NULL, locked_at = NULL "
            "WHERE id = %s",
            (rid,),
        )
        new_id = enqueue(conn, meter_a, "2026-12-03", "new_reading", role="sjv_worker")
        if new_id == rid:
            fail("enqueue after completed must create a new row id")
        new_row = conn.execute(
            "SELECT status, from_day::text FROM meter_daily_recompute_requests WHERE id = %s",
            (new_id,),
        ).fetchone()
        if new_row != ("pending", "2026-12-03"):
            fail(f"new pending after completed wrong: {new_row}")
        actives = active_rows(conn, meter_a)
        if len(actives) != 1 or actives[0][0] != new_id:
            fail(f"active after completed wrong: {actives}")
        print("PASS completed not active; new pending created")

        # Privileges
        for role in ("sjv_readonly", "sjv_api", "sjv_maintenance", "sjv_worker"):
            with conn.transaction():
                conn.execute(f"SET LOCAL ROLE {role}")
                conn.execute(
                    "SELECT count(*) FROM meter_daily_recompute_requests"
                ).fetchone()
        print("PASS SELECT for readonly/api/maintenance/worker")

        dml = (
            "INSERT INTO meter_daily_recompute_requests ("
            "meter_id, from_day, reason, requested_at, status, attempts"
            f") VALUES ({meter_b}, '2026-12-01', 'x', now(), 'pending', 0)"
        )
        for role in (
            "sjv_collector",
            "sjv_api",
            "sjv_worker",
            "sjv_maintenance",
            "sjv_readonly",
        ):
            expect_sqlstate(conn, role, dml, "42501")
            expect_sqlstate(
                conn,
                role,
                "UPDATE meter_daily_recompute_requests SET attempts = attempts + 1",
                "42501",
            )
            expect_sqlstate(
                conn,
                role,
                "DELETE FROM meter_daily_recompute_requests",
                "42501",
            )
        print("PASS direct DML denied for application roles")

        expect_sqlstate(
            conn,
            "sjv_collector",
            "SELECT public.sjv_meter_daily_recompute_enqueue("
            f"{meter_b}, '2026-12-01'::date, 'x')",
            "42501",
        )
        expect_sqlstate(
            conn,
            "sjv_api",
            "SELECT public.sjv_meter_daily_recompute_enqueue("
            f"{meter_b}, '2026-12-01'::date, 'x')",
            "42501",
        )
        expect_sqlstate(
            conn,
            "sjv_readonly",
            "SELECT public.sjv_meter_daily_recompute_enqueue("
            f"{meter_b}, '2026-12-01'::date, 'x')",
            "42501",
        )
        print("PASS EXECUTE enqueue denied for collector/api/readonly")

        # Rollback must not leave partial enqueue
        with psycopg.connect(URL, autocommit=False) as tx:
            tx.execute("SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                       (meter_b, "2026-12-10", "rollback_probe"))
            tx.rollback()
        left = conn.execute(
            "SELECT count(*) FROM meter_daily_recompute_requests "
            "WHERE meter_id = %s AND reason = 'rollback_probe'",
            (meter_b,),
        ).fetchone()[0]
        if left != 0:
            fail(f"rollback left {left} enqueue rows")
        print("PASS rollback drops enqueue")

    if meter_a is None or meter_b is None:
        fail("meters were not seeded")

    # Concurrent enqueue same meter (two sessions)
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def concurrent_enqueue(day, reason):
        try:
            with psycopg.connect(URL, autocommit=False) as c:
                c.execute("SET ROLE sjv_worker")
                barrier.wait(timeout=30)
                rid_local = c.execute(
                    "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                    (meter_a, day, reason),
                ).fetchone()[0]
                c.commit()
                results.append(rid_local)
        except Exception as exc:  # noqa: BLE001 - surface in main thread
            errors.append(exc)

    with psycopg.connect(URL, autocommit=True) as conn:
        complete_active(conn, meter_a)

    t1 = threading.Thread(target=concurrent_enqueue, args=("2026-12-05", "race_a"))
    t2 = threading.Thread(target=concurrent_enqueue, args=("2026-12-01", "race_b"))
    t1.start()
    t2.start()
    t1.join(timeout=60)
    t2.join(timeout=60)
    if errors:
        fail(f"concurrent enqueue errors: {errors}")
    if len(results) != 2:
        fail(f"expected 2 concurrent results, got {results}")
    with psycopg.connect(URL, autocommit=True) as conn:
        actives = active_rows(conn, meter_a)
        if len(actives) != 1:
            fail(f"concurrent same-meter should leave one active: {actives}")
        if actives[0][1] != "2026-12-01":
            fail(f"concurrent LEAST from_day wrong: {actives}")
        if set(actives[0][4] or []) < {"race_a", "race_b"}:
            fail(f"concurrent reasons_seen incomplete: {actives}")
    print("PASS concurrent enqueues same meter merge to one active")

    barrier2 = threading.Barrier(2)
    done_at = {}

    def enqueue_other(meter_id, label):
        with psycopg.connect(URL, autocommit=False) as c:
            c.execute("SET ROLE sjv_worker")
            barrier2.wait(timeout=30)
            c.execute(
                "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                (meter_id, "2026-12-15", label),
            )
            c.commit()
            done_at[label] = time.monotonic()

    with psycopg.connect(URL, autocommit=True) as conn:
        complete_active(conn, meter_a, meter_b)

    ta = threading.Thread(target=enqueue_other, args=(meter_a, "m_a"))
    tb = threading.Thread(target=enqueue_other, args=(meter_b, "m_b"))
    ta.start()
    tb.start()
    ta.join(timeout=60)
    tb.join(timeout=60)
    if set(done_at) != {"m_a", "m_b"}:
        fail(f"cross-meter enqueue incomplete: {done_at}")
    with psycopg.connect(URL, autocommit=True) as conn:
        if len(active_rows(conn, meter_a)) != 1:
            fail("meter_a active missing after cross enqueue")
        if len(active_rows(conn, meter_b)) != 1:
            fail("meter_b active missing after cross enqueue")
    print("PASS concurrent enqueues different meters")

    # Meter independence: lock on A must not block enqueue for B.
    a_holds = threading.Event()
    a_release = threading.Event()
    b_done = threading.Event()
    indep = {"a_id": None, "b_id": None, "error": None, "b_while_a_held": False}

    def session_lock_a():
        try:
            with psycopg.connect(URL, autocommit=False) as a:
                a.execute("SELECT set_config('application_name', 'm1b_lock_a', false)")
                row = a.execute(
                    """
                    SELECT id FROM meter_daily_recompute_requests
                    WHERE meter_id = %s AND status = 'pending'
                    ORDER BY id
                    FOR UPDATE
                    LIMIT 1
                    """,
                    (meter_a,),
                ).fetchone()
                if row is None:
                    raise RuntimeError("no pending request for meter A lock")
                indep["a_id"] = row[0]
                a.execute(
                    "UPDATE meter_daily_recompute_requests "
                    "SET status = 'in_progress', locked_by = 'it-lock-a', locked_at = now() "
                    "WHERE id = %s",
                    (row[0],),
                )
                a_holds.set()
                if not a_release.wait(timeout=30):
                    raise RuntimeError("meter A lock release timeout")
                a.rollback()
        except Exception as exc:  # noqa: BLE001
            indep["error"] = exc
            a_holds.set()
            a_release.set()

    def session_enqueue_b():
        try:
            if not a_holds.wait(timeout=30):
                raise RuntimeError("meter A never held lock")
            with psycopg.connect(URL, autocommit=False) as b:
                b.execute("SET ROLE sjv_worker")
                b.execute("SELECT set_config('application_name', 'm1b_enq_b', false)")
                rid_b = b.execute(
                    "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                    (meter_b, "2026-12-16", "independent_b"),
                ).fetchone()[0]
                b.commit()
                indep["b_id"] = rid_b
                indep["b_while_a_held"] = a_holds.is_set() and not a_release.is_set()
        except Exception as exc:  # noqa: BLE001
            indep["error"] = exc
        finally:
            b_done.set()

    with psycopg.connect(URL, autocommit=True) as conn:
        complete_active(conn, meter_a, meter_b)
        enqueue(conn, meter_a, "2026-12-14", "seed_lock_a", role="sjv_worker")

    t_lock_a = threading.Thread(target=session_lock_a)
    t_enq_b = threading.Thread(target=session_enqueue_b)
    t_lock_a.start()
    if not a_holds.wait(timeout=30):
        fail("session A did not acquire FOR UPDATE on meter A")
    t_enq_b.start()
    if not b_done.wait(timeout=15):
        a_release.set()
        t_lock_a.join(timeout=30)
        t_enq_b.join(timeout=5)
        fail("enqueue for meter B blocked while meter A held lock (global lock?)")
    if indep["error"] is not None:
        a_release.set()
        t_lock_a.join(timeout=30)
        fail(f"meter independence scenario failed: {indep['error']}")
    if not indep["b_while_a_held"]:
        a_release.set()
        t_lock_a.join(timeout=30)
        fail("meter B enqueue did not finish while meter A lock was still held")
    a_release.set()
    t_lock_a.join(timeout=30)
    t_enq_b.join(timeout=5)
    with psycopg.connect(URL, autocommit=True) as conn:
        # A rolled back in_progress → pending again; B has its own active.
        act_a = active_rows(conn, meter_a)
        act_b = active_rows(conn, meter_b)
        if len(act_a) != 1 or act_a[0][0] != indep["a_id"]:
            fail(f"meter A active wrong after independence test: {act_a}")
        if len(act_b) != 1 or act_b[0][0] != indep["b_id"]:
            fail(f"meter B active wrong after independence test: {act_b}")
        if act_b[0][3] != "independent_b":
            fail(f"meter B reason wrong: {act_b}")
    print("PASS meter B enqueue completes while meter A request locked")

    # Scenario A: worker FOR UPDATE → prove writer Lock-waits → completed → new pending.
    worker_ready = threading.Event()
    writer_pid_ready = threading.Event()
    release_worker = threading.Event()
    writer_done = threading.Event()
    bags = {
        "worker_pid": None,
        "writer_pid": None,
        "worker_id": None,
        "writer_id": None,
        "error": None,
        "saw_lock_block": False,
    }

    def worker_hold():
        try:
            with psycopg.connect(URL, autocommit=False) as w:
                w.execute("SELECT set_config('application_name', 'm1b_worker', false)")
                bags["worker_pid"] = w.execute("SELECT pg_backend_pid()").fetchone()[0]
                row = w.execute(
                    """
                    SELECT id FROM meter_daily_recompute_requests
                    WHERE meter_id = %s AND status = 'pending'
                    ORDER BY id
                    FOR UPDATE
                    LIMIT 1
                    """,
                    (meter_a,),
                ).fetchone()
                if row is None:
                    raise RuntimeError("no pending request for worker hold")
                bags["worker_id"] = row[0]
                w.execute(
                    "UPDATE meter_daily_recompute_requests "
                    "SET status = 'in_progress', locked_by = 'it-worker', locked_at = now() "
                    "WHERE id = %s",
                    (row[0],),
                )
                worker_ready.set()
                if not release_worker.wait(timeout=30):
                    raise RuntimeError("release timeout")
                w.execute(
                    "UPDATE meter_daily_recompute_requests "
                    "SET status = 'completed', completed_at = now(), "
                    "locked_by = NULL, locked_at = NULL "
                    "WHERE id = %s",
                    (row[0],),
                )
                w.commit()
        except Exception as exc:  # noqa: BLE001
            bags["error"] = exc
            worker_ready.set()
            writer_pid_ready.set()
            release_worker.set()

    def writer_wait_enqueue():
        try:
            if not worker_ready.wait(timeout=30):
                raise RuntimeError("worker not ready")
            with psycopg.connect(URL, autocommit=False) as wr:
                wr.execute("SET ROLE sjv_worker")
                wr.execute(
                    "SELECT set_config('application_name', 'm1b_writer', false)"
                )
                bags["writer_pid"] = wr.execute("SELECT pg_backend_pid()").fetchone()[0]
                writer_pid_ready.set()
                new_rid = wr.execute(
                    "SELECT public.sjv_meter_daily_recompute_enqueue(%s, %s::date, %s)",
                    (meter_a, "2026-12-20", "during_worker"),
                ).fetchone()[0]
                wr.commit()
                bags["writer_id"] = new_rid
        except Exception as exc:  # noqa: BLE001
            bags["error"] = exc
        finally:
            writer_done.set()

    with psycopg.connect(URL, autocommit=True) as conn:
        complete_active(conn, meter_a)
        enqueue(conn, meter_a, "2026-12-18", "seed_for_worker", role="sjv_worker")

    tw = threading.Thread(target=worker_hold)
    twr = threading.Thread(target=writer_wait_enqueue)
    tw.start()
    if not worker_ready.wait(timeout=30):
        fail("worker did not take FOR UPDATE")
    twr.start()
    if not writer_pid_ready.wait(timeout=30):
        release_worker.set()
        tw.join(timeout=30)
        twr.join(timeout=5)
        fail("writer did not publish backend pid")
    if bags["worker_pid"] is None or bags["writer_pid"] is None:
        release_worker.set()
        fail(f"missing pids: {bags}")
    with psycopg.connect(URL, autocommit=True) as observer:
        if not wait_for_lock_block(
            observer, bags["writer_pid"], bags["worker_pid"], timeout_s=15.0
        ):
            release_worker.set()
            tw.join(timeout=30)
            twr.join(timeout=5)
            fail(
                "writer was not Lock-blocked by worker "
                f"(worker_pid={bags['worker_pid']}, writer_pid={bags['writer_pid']})"
            )
        bags["saw_lock_block"] = True
        if writer_done.is_set():
            release_worker.set()
            fail("writer finished before worker released the request lock")
    release_worker.set()
    tw.join(timeout=60)
    twr.join(timeout=60)
    if not writer_done.wait(timeout=5):
        fail("writer did not finish after worker commit")
    if bags["error"] is not None:
        fail(f"worker/writer scenario failed: {bags['error']}")
    if not bags["saw_lock_block"]:
        fail("lock-block proof missing")
    if bags["writer_id"] is None:
        fail("writer did not enqueue")
    if bags["writer_id"] == bags["worker_id"]:
        fail("writer must create a new request id after worker completed")
    with psycopg.connect(URL, autocommit=True) as conn:
        worker_row = conn.execute(
            "SELECT status, completed_at IS NOT NULL "
            "FROM meter_daily_recompute_requests WHERE id = %s",
            (bags["worker_id"],),
        ).fetchone()
        if worker_row != ("completed", True):
            fail(f"worker request not completed: {worker_row}")
        writer_row = conn.execute(
            "SELECT status, from_day::text, reason, reasons_seen "
            "FROM meter_daily_recompute_requests WHERE id = %s",
            (bags["writer_id"],),
        ).fetchone()
        if writer_row[0] != "pending":
            fail(f"writer request not pending: {writer_row}")
        if writer_row[1] != "2026-12-20":
            fail(f"writer from_day wrong: {writer_row}")
        if writer_row[2] != "during_worker":
            fail(f"writer reason wrong: {writer_row}")
        actives = active_rows(conn, meter_a)
        if len(actives) != 1 or actives[0][0] != bags["writer_id"]:
            fail(f"expected writer pending as sole active: {actives}")
    print("PASS worker FOR UPDATE blocks writer; completed yields new pending")
    print("PASS meter_daily_recompute M1b suite")


if __name__ == "__main__":
    main()
