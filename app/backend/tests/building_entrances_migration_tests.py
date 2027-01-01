"""Isolated checks for migration 0032_building_entrances."""

from __future__ import annotations

import threading
import time
import uuid

import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv_t_entrances", "sjv_t_entrances_r"))
HEAD = "0043_decode_d5_allowlist"
FUNCTIONS = (
    "sjv_lock_building_entrances",
    "sjv_apartments_identity_protect",
    "sjv_apartments_map_match",
    "sjv_apartment_entrance_map_protect",
    "sjv_apartment_entrance_map_match",
    "sjv_building_entrances_protect",
    "sjv_apartments_mark_entrance_assigned",
    "sjv_apartment_child_lock",
    "sjv_map_apartment_entrance",
    "sjv_apartments_unit_uniqueness",
    "sjv_apartments_map_required",
)
APP_ROLES = (
    "sjv_readonly",
    "sjv_api",
    "sjv_collector",
    "sjv_worker",
    "sjv_maintenance",
)
JOIN_TIMEOUT_S = 10
LOCK_WAIT_TIMEOUT_S = 4
CONNECT_TIMEOUT_S = 5
LOCK_TIMEOUT = "5s"
STATEMENT_TIMEOUT = "8s"


def fail(message):
    raise SystemExit(message)


def connect_worker():
    return psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S)


def expect_sqlstate(
    conn, role, statement, sqlstate, params=None, immediate_constraints=False
):
    try:
        # SET LOCAL ROLE survives RELEASE SAVEPOINT. Restore the login role
        # in the outer transaction: RESET ROLE inside the nested savepoint
        # would be undone by ROLLBACK TO SAVEPOINT after the expected error.
        if role is None:
            conn.execute("RESET ROLE")
        with conn.transaction():
            if role is not None:
                conn.execute(f"SET LOCAL ROLE {role}")
            if params is None:
                conn.execute(statement)
            else:
                conn.execute(statement, params)
            if immediate_constraints:
                # Nested transactions use savepoints. Deferred constraint
                # triggers fire at commit, not at savepoint release.
                conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != sqlstate:
            fail(f"statement as {role} raised {exc.sqlstate}, expected {sqlstate}: {exc}")
        return
    fail(f"statement as {role} was allowed")


def seed_apartment(conn, unit_number="1"):
    stamp = uuid.uuid4().hex[:10]
    building_id = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Ent-{stamp}",),
    ).fetchone()[0]
    apartment_id = conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, %s) RETURNING id",
        (building_id, unit_number),
    ).fetchone()[0]
    return building_id, apartment_id


def prepare_worker(conn):
    # deadlock_timeout is SUSET. The isolated harness logs in as superuser
    # sjv_bootstrap; sjv_owner is NOSUPERUSER, so this must run before SET ROLE.
    conn.execute("SET deadlock_timeout = '200ms'")
    conn.execute("SET ROLE sjv_owner")
    conn.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
    conn.execute(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")


def join_threads(threads, label):
    for thread in threads:
        thread.join(timeout=JOIN_TIMEOUT_S)
    alive = [thread.name for thread in threads if thread.is_alive()]
    if alive:
        fail(f"{label}: threads did not finish within {JOIN_TIMEOUT_S}s: {', '.join(alive)}")


def wait_until_pid(pid_box, ready_event, label):
    if not ready_event.wait(timeout=LOCK_WAIT_TIMEOUT_S):
        fail(f"{label}: backend pid was not reported")
    if not pid_box:
        fail(f"{label}: worker ended before reporting a backend pid")
    return pid_box[0]


def wait_for_event(event, label, message, timeout=JOIN_TIMEOUT_S):
    if not event.wait(timeout=timeout):
        fail(f"{label}: {message}")


def finish_workers(release_event, threads, label, suppress_errors=False):
    cleanup_error = None
    try:
        if release_event is not None:
            release_event.set()
        started = tuple(thread for thread in threads if thread.ident is not None)
        if started:
            join_threads(started, label)
    except BaseException as exc:  # noqa: BLE001
        cleanup_error = exc
    if cleanup_error is not None and not suppress_errors:
        raise cleanup_error
    return cleanup_error


def release_blocker(blocker):
    try:
        blocker.rollback()
    except psycopg.Error:
        pass
    blocker.close()


def fetch_row_tid(probe, relation, row_id):
    if relation == "public.apartments":
        statement = "SELECT ctid::text FROM public.apartments WHERE id = %s"
    elif relation == "public.building_entrances":
        statement = "SELECT ctid::text FROM public.building_entrances WHERE id = %s"
    else:
        return None
    row = probe.execute(statement, (row_id,)).fetchone()
    if row is None:
        return None
    return row[0]


def parse_tid(tid_text):
    block, offset = tid_text.strip("()").split(",", 1)
    return int(block), int(offset)


def tuple_wait_matches_row(probe, waiter_pid, relation, row_tid):
    tuple_waits = probe.execute(
        """
        SELECT page, tuple
          FROM pg_locks
         WHERE pid = %s
           AND NOT granted
           AND locktype = 'tuple'
           AND relation = %s::regclass
        """,
        (waiter_pid, relation),
    ).fetchall()
    if not tuple_waits or row_tid is None:
        return None
    row_page, row_tuple = parse_tid(row_tid)
    return any(page == row_page and item == row_tuple for page, item in tuple_waits)


def lock_wait_diagnostics(probe, waiter_pid, holder_pid, relation, holder_mode, row_id):
    waiter = probe.execute(
        """
        SELECT pid, state, wait_event_type, wait_event, pg_blocking_pids(pid),
               backend_xid::text
          FROM pg_stat_activity
         WHERE pid = %s
        """,
        (waiter_pid,),
    ).fetchone()
    holder = probe.execute(
        """
        SELECT pid, state, wait_event_type, wait_event, backend_xid::text
          FROM pg_stat_activity
         WHERE pid = %s
        """,
        (holder_pid,),
    ).fetchone()
    waiter_locks = probe.execute(
        """
        SELECT locktype, mode, granted, relation::regclass::text,
               transactionid::text, page, tuple
          FROM pg_locks
         WHERE pid = %s
         ORDER BY granted, locktype, mode
        """,
        (waiter_pid,),
    ).fetchall()
    holder_locks = probe.execute(
        """
        SELECT locktype, mode, granted, relation::regclass::text
          FROM pg_locks
         WHERE pid = %s
           AND relation = %s::regclass
         ORDER BY granted, locktype, mode
        """,
        (holder_pid, relation),
    ).fetchall()
    return (
        f"waiter_pid={waiter_pid} waiter={waiter} waiter_locks={waiter_locks} "
        f"holder_pid={holder_pid} holder={holder} holder_locks={holder_locks} "
        f"relation={relation} holder_mode={holder_mode} row_id={row_id}"
    )


def wait_for_blocked_by(
    label,
    waiter_pid,
    holder_pid,
    relation,
    holder_mode,
    row_id=None,
):
    if waiter_pid is None or holder_pid is None:
        fail(f"{label}: missing waiter or holder backend pid")
    deadline = time.monotonic() + LOCK_WAIT_TIMEOUT_S
    last = None
    with psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S) as probe:
        row_tid = fetch_row_tid(probe, relation, row_id) if row_id is not None else None
        while time.monotonic() < deadline:
            last = probe.execute(
                """
                SELECT
                    a.wait_event_type,
                    a.wait_event,
                    a.state,
                    %s = ANY(pg_blocking_pids(a.pid)) AS blocked_by_holder,
                    EXISTS (
                        SELECT 1
                          FROM pg_locks waiting
                         WHERE waiting.pid = a.pid
                           AND NOT waiting.granted
                           AND waiting.locktype = 'transactionid'
                    ) AS waiter_transactionid_wait,
                    EXISTS (
                        SELECT 1
                          FROM pg_locks waiting
                         WHERE waiting.pid = a.pid
                           AND NOT waiting.granted
                           AND waiting.locktype = 'tuple'
                    ) AS waiter_tuple_wait,
                    EXISTS (
                        SELECT 1
                          FROM pg_locks held
                         WHERE held.pid = %s
                           AND held.granted
                           AND held.locktype = 'relation'
                           AND held.relation = %s::regclass
                           AND held.mode = %s
                    ) AS holder_has_expected_mode,
                    (
                        SELECT waiting.transactionid::text
                          FROM pg_locks waiting
                         WHERE waiting.pid = a.pid
                           AND NOT waiting.granted
                           AND waiting.locktype = 'transactionid'
                         LIMIT 1
                    ) AS waiter_transactionid,
                    (
                        SELECT holder.backend_xid::text
                          FROM pg_stat_activity holder
                         WHERE holder.pid = %s
                    ) AS holder_xid
                  FROM pg_stat_activity a
                 WHERE a.pid = %s
                """,
                (
                    holder_pid,
                    holder_pid,
                    relation,
                    holder_mode,
                    holder_pid,
                    waiter_pid,
                ),
            ).fetchone()
            waiting_transactionid = last is not None and (
                last[4] is True or last[1] == "transactionid"
            )
            waiting_tuple = last is not None and (last[5] is True or last[1] == "tuple")
            xid_ok = True
            if waiting_transactionid:
                xid_ok = (
                    last[7] is not None
                    and last[8] is not None
                    and last[7] == last[8]
                )
            tuple_ok = True
            if waiting_tuple:
                tuple_ok = (
                    row_tid is not None
                    and tuple_wait_matches_row(probe, waiter_pid, relation, row_tid) is True
                )
            if (
                last is not None
                and last[0] == "Lock"
                and last[3] is True
                and last[6] is True
                and (waiting_transactionid or waiting_tuple)
                and xid_ok
                and tuple_ok
            ):
                return
            time.sleep(0.05)
        diagnostics = lock_wait_diagnostics(
            probe, waiter_pid, holder_pid, relation, holder_mode, row_id
        )
    fail(
        f"{label}: waiter pid {waiter_pid} was not blocked by holder pid {holder_pid} "
        f"on {relation} mode {holder_mode} within {LOCK_WAIT_TIMEOUT_S}s; "
        f"last={last}; {diagnostics}"
    )


def insert_assigned_apartment(
    conn, building_id, entrance_number, unit_number, mapped_by="test"
):
    apartment_id = conn.execute(
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (building_id, entrance_id(conn, entrance_number), unit_number),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
        VALUES (%s, %s, %s)
        """,
        (apartment_id, entrance_number, mapped_by),
    )
    return apartment_id


def entrance_id(conn, number):
    row = conn.execute(
        "SELECT id FROM building_entrances WHERE entrance_number = %s",
        (number,),
    ).fetchone()
    if row is None:
        fail(f"missing entrance {number}")
    return row[0]


def scenario_structure(conn):
    version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    if version != (HEAD,):
        fail(f"alembic version is {version}")
    rows = conn.execute(
        "SELECT entrance_number FROM building_entrances ORDER BY entrance_number"
    ).fetchall()
    if [row[0] for row in rows] != ["1275", "1276"]:
        fail(f"seeded entrances are {rows}")
    nullable = conn.execute(
        """
        SELECT is_nullable
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'apartments'
           AND column_name = 'entrance_id'
        """
    ).fetchone()
    if nullable != ("YES",):
        fail(f"apartments.entrance_id nullable flag is {nullable}")
    building_col = conn.execute(
        """
        SELECT is_nullable
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'apartments'
           AND column_name = 'building_id'
        """
    ).fetchone()
    if building_col != ("NO",):
        fail("apartments.building_id must remain NOT NULL")
    indexes = {
        row[0]
        for row in conn.execute(
            """
            SELECT c.relname
              FROM pg_index i
              JOIN pg_class c ON c.oid = i.indexrelid
              JOIN pg_class t ON t.oid = i.indrelid
             WHERE t.relname = 'apartments' AND i.indisunique
            """
        )
    }
    if "uq_apartments_building_unit" in indexes:
        fail("building-wide apartments unique index is still present")
    if "uq_apartments_building_unit_unmapped" not in indexes:
        fail("unmapped apartments unique index is missing")
    if "uq_apartments_entrance_unit_partial" not in indexes:
        fail("partial entrance unique index is missing")
    unmapped_pred = conn.execute(
        """
        SELECT pg_get_expr(i.indpred, i.indrelid)
          FROM pg_index i
          JOIN pg_class c ON c.oid = i.indexrelid
         WHERE c.relname = 'uq_apartments_building_unit_unmapped'
        """
    ).fetchone()
    if unmapped_pred is None or "entrance_id IS NULL" not in unmapped_pred[0]:
        fail(f"unmapped unique predicate is {unmapped_pred}")
    trigger = conn.execute(
        """
        SELECT t.tgname
          FROM pg_trigger t
          JOIN pg_class c ON c.oid = t.tgrelid
         WHERE c.relname = 'apartments'
           AND t.tgname = 'trg_apartments_unit_uniqueness'
           AND NOT t.tgisinternal
        """
    ).fetchone()
    if trigger is None:
        fail("trg_apartments_unit_uniqueness is missing")
    required = {
        row[0]
        for row in conn.execute(
            """
            SELECT t.tgname
              FROM pg_trigger t
              JOIN pg_class c ON c.oid = t.tgrelid
             WHERE t.tgname IN (
                    'trg_apartments_map_required',
                    'trg_apartment_entrance_map_required'
             )
               AND NOT t.tgisinternal
               AND t.tgdeferrable
               AND t.tginitdeferred
            """
        )
    }
    if required != {
        "trg_apartments_map_required",
        "trg_apartment_entrance_map_required",
    }:
        fail(f"required map constraint triggers are {sorted(required)}")
    print("PASS structure and prep-phase columns")


def scenario_functions(conn):
    rows = conn.execute(
        """
        SELECT p.proname, r.rolname, p.prosecdef, p.proconfig
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
          JOIN pg_roles r ON r.oid = p.proowner
         WHERE n.nspname = 'public'
           AND p.proname = ANY(%s)
        """,
        (list(FUNCTIONS),),
    ).fetchall()
    found = {row[0] for row in rows}
    missing = [name for name in FUNCTIONS if name not in found]
    if missing:
        fail("missing functions: " + ", ".join(missing))
    for name, owner, prosecdef, proconfig in rows:
        if owner != "sjv_owner":
            fail(f"{name} owner is {owner}")
        if not prosecdef:
            fail(f"{name} is not SECURITY DEFINER")
        if not proconfig or "search_path=public, pg_temp" not in proconfig:
            fail(f"{name} search_path is {proconfig}")
        public_exec = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1
                  FROM pg_proc p
                  JOIN pg_namespace n ON n.oid = p.pronamespace
                  CROSS JOIN LATERAL aclexplode(
                      COALESCE(p.proacl, acldefault('f', p.proowner))
                  ) AS acl
                 WHERE n.nspname = 'public'
                   AND p.proname = %s
                   AND acl.grantee = 0
                   AND acl.privilege_type = 'EXECUTE'
            )
            """,
            (name,),
        ).fetchone()[0]
        if public_exec:
            fail(f"{name} ACL grants EXECUTE to PUBLIC")
    map_grantees = {
        row[0]
        for row in conn.execute(
            """
            SELECT COALESCE(r.rolname, 'PUBLIC')
              FROM pg_proc p
              JOIN pg_namespace n ON n.oid = p.pronamespace
              CROSS JOIN LATERAL aclexplode(
                  COALESCE(p.proacl, acldefault('f', p.proowner))
              ) AS acl
              LEFT JOIN pg_roles r ON r.oid = acl.grantee
             WHERE n.nspname = 'public'
               AND p.proname = 'sjv_map_apartment_entrance'
               AND pg_get_function_identity_arguments(p.oid)
                   = 'bigint, text, text, text'
               AND acl.privilege_type = 'EXECUTE'
            """
        )
    }
    unexpected = sorted(map_grantees - {"sjv_owner"})
    if unexpected:
        fail(
            "sjv_map_apartment_entrance EXECUTE granted to: "
            + ", ".join(unexpected)
        )
    print("PASS SECURITY DEFINER owner, search_path and grants")


def scenario_uniques(conn):
    expect_sqlstate(
        conn,
        None,
        "INSERT INTO building_entrances (entrance_number) VALUES ('1275')",
        "23505",
    )
    building_id, apartment_id = seed_apartment(conn, "01")
    kept = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if kept != "01":
        fail(f"unit_number text was not preserved: {kept!r}")
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'test', 'keep 01')",
        (apartment_id,),
    )
    other_building = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Ent-other-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    other_id = conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '01') RETURNING id",
        (other_building,),
    ).fetchone()[0]
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1276', 'test', NULL)",
        (other_id,),
    )
    same_entrance = conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '02') RETURNING id",
        (other_building,),
    ).fetchone()[0]
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'test', NULL)",
        (same_entrance,),
    )
    first_building = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Ent-dup-a-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    second_building = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Ent-dup-b-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    first = conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '07') RETURNING id",
        (first_building,),
    ).fetchone()[0]
    conn.execute("SELECT sjv_map_apartment_entrance(%s, '1275', 'test', NULL)", (first,))
    second = conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '07') RETURNING id",
        (second_building,),
    ).fetchone()[0]
    expect_sqlstate(
        conn,
        None,
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'test', NULL)",
        "23505",
        (second,),
    )
    print("PASS entrance uniqueness, text 01 and partial apartment unique")


def scenario_prep_model(conn):
    building_id, apartment_id = seed_apartment(conn, "1")
    row = conn.execute(
        "SELECT id, building_id, entrance_id, unit_number FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()
    if row != (apartment_id, building_id, None, "1"):
        fail(f"prep-phase apartment changed: {row}")
    expect_sqlstate(
        conn,
        None,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
        "23505",
        (building_id,),
    )
    conn.execute(
        "UPDATE apartments SET building_id = %s WHERE id = %s",
        (building_id, apartment_id),
    )
    print("PASS original building_id model remains usable")


def scenario_mapping(conn):
    user_id = conn.execute(
        """
        INSERT INTO users (email, display_name, password_hash, status)
        VALUES (%s, 'Map', 'x', 'active')
        RETURNING id
        """,
        (f"map-{uuid.uuid4().hex[:8]}@sjv.test",),
    ).fetchone()[0]
    _, apartment_id = seed_apartment(conn, "1")
    meter_id = conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status)
        VALUES (decode(%s, 'hex'), 'cold_water', 'active')
        RETURNING id
        """,
        (uuid.uuid4().hex[:16],),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        )
        VALUES (%s, %s, timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s)
        """,
        (meter_id, apartment_id, user_id),
    )
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'auditor', 'historical')",
        (apartment_id,),
    )
    mapped = conn.execute(
        """
        SELECT a.id, a.entrance_id, a.unit_number, m.entrance_number, i.apartment_id
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
          JOIN meter_installations i ON i.apartment_id = a.id
         WHERE a.id = %s
        """,
        (apartment_id,),
    ).fetchone()
    if mapped[0] != apartment_id or mapped[2] != "1" or mapped[3] != "1275" or mapped[4] != apartment_id:
        fail(f"historical mapping changed identity: {mapped}")
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET entrance_id = %s WHERE id = %s",
        "23514",
        (entrance_id(conn, "1276"), apartment_id),
    )
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET unit_number = '02' WHERE id = %s",
        "23514",
        (apartment_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET id = id + 100000 WHERE id = %s",
        "23514",
        (apartment_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartment_entrance_map SET note = 'nope' WHERE apartment_id = %s",
        "23514",
        (apartment_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "DELETE FROM apartment_entrance_map WHERE apartment_id = %s",
        "23514",
        (apartment_id,),
    )
    print("PASS audited mapping, identity freeze and append-only map")


def scenario_deferred_and_future_insert(conn):
    building_id, bare_id = seed_apartment(conn, "11")
    bare = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (bare_id,),
    ).fetchone()[0]
    if bare is not None:
        fail("apartment insert without entrance_id filled entrance_id")

    eid = entrance_id(conn, "1276")
    try:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO apartments (building_id, entrance_id, unit_number)
                VALUES (%s, %s, '12')
                """,
                (building_id, eid),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"apartment insert with entrance_id and no map raised {exc.sqlstate}: {exc}")
    else:
        fail("apartment insert with entrance_id and no map was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    leftover_unmapped_assign = conn.execute(
        """
        SELECT count(*) FROM apartments
         WHERE building_id = %s AND unit_number = '12'
        """,
        (building_id,),
    ).fetchone()[0]
    if leftover_unmapped_assign:
        fail("apartment insert with entrance_id and no map left a row")

    with conn.transaction():
        new_id = conn.execute(
            """
            INSERT INTO apartments (building_id, entrance_id, unit_number)
            VALUES (%s, %s, '13')
            RETURNING id
            """,
            (building_id, eid),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
            VALUES (%s, '1276', 'future')
            """,
            (new_id,),
        )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    matched = conn.execute(
        """
        SELECT a.entrance_id, m.entrance_number
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (new_id,),
    ).fetchone()
    if matched != (eid, "1276"):
        fail(f"insert with entrance_id and matching map left {matched}")

    insert_number = f"ins-{uuid.uuid4().hex[:8]}"
    insert_entrance = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (insert_number,),
    ).fetchone()[0]
    insert_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (insert_entrance,),
    ).fetchone()[0]
    if insert_flag:
        fail("unused insert entrance already had has_apartment_assignment")
    with conn.transaction():
        insert_id = conn.execute(
            """
            INSERT INTO apartments (building_id, entrance_id, unit_number)
            VALUES (%s, %s, '13b')
            RETURNING id
            """,
            (building_id, insert_entrance),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
            VALUES (%s, %s, 'insert-flag')
            """,
            (insert_id, insert_number),
        )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    insert_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (insert_entrance,),
    ).fetchone()[0]
    if not insert_flag:
        fail("apartment insert with a valid entrance did not publish has_apartment_assignment")

    later_number = f"lat-{uuid.uuid4().hex[:8]}"
    later_entrance = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (later_number,),
    ).fetchone()[0]
    later_id = conn.execute(
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, '13c')
        RETURNING id
        """,
        (building_id, later_entrance),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
        VALUES (%s, %s, 'later-match')
        """,
        (later_id, later_number),
    )
    later_state = conn.execute(
        """
        SELECT a.entrance_id, m.entrance_number
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (later_id,),
    ).fetchone()
    if later_state != (later_entrance, later_number):
        fail(f"later matching map left {later_state}")
    later_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (later_entrance,),
    ).fetchone()[0]
    if not later_flag:
        fail("later matching map left has_apartment_assignment false")

    mismatch_id = conn.execute(
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, '13d')
        RETURNING id
        """,
        (building_id, later_entrance),
    ).fetchone()[0]
    expect_sqlstate(
        conn,
        None,
        """
        INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
        VALUES (%s, '1275', 'later-mismatch')
        """,
        "23514",
        (mismatch_id,),
    )
    mismatch_map = conn.execute(
        "SELECT count(*) FROM apartment_entrance_map WHERE apartment_id = %s",
        (mismatch_id,),
    ).fetchone()[0]
    mismatch_entrance = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (mismatch_id,),
    ).fetchone()[0]
    if mismatch_map or mismatch_entrance != later_entrance:
        fail("mismatched later map changed apartment assignment or left a map row")
    conn.execute(
        """
        INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
        VALUES (%s, %s, 'later-match-repair')
        """,
        (mismatch_id, later_number),
    )
    _, lone_id = seed_apartment(conn, "14")
    try:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
                VALUES (%s, '1275', 'lone')
                """,
                (lone_id,),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"standalone map insert raised {exc.sqlstate}: {exc}")
    else:
        fail("standalone map insert without entrance_id was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")

    _, paired_id = seed_apartment(conn, "15")
    paired_entrance = entrance_id(conn, "1275")
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
            VALUES (%s, '1275', 'paired')
            """,
            (paired_id,),
        )
        conn.execute(
            "UPDATE apartments SET entrance_id = %s WHERE id = %s",
            (paired_entrance, paired_id),
        )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    paired = conn.execute(
        """
        SELECT a.entrance_id, m.entrance_number
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (paired_id,),
    ).fetchone()
    if paired != (paired_entrance, "1275"):
        fail(f"historical map-then-assign left {paired}")

    rollback_number = f"rb-{uuid.uuid4().hex[:8]}"
    rollback_entrance = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (rollback_number,),
    ).fetchone()[0]
    rollback_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (rollback_entrance,),
    ).fetchone()[0]
    if rollback_flag:
        fail("unused rollback entrance already had has_apartment_assignment")
    rollback_unit = "16"
    try:
        with conn.transaction():
            failed_id = conn.execute(
                """
                INSERT INTO apartments (building_id, entrance_id, unit_number)
                VALUES (%s, %s, %s)
                RETURNING id
                """,
                (building_id, rollback_entrance, rollback_unit),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
                VALUES (%s, '1275', 'rollback')
                """,
                (failed_id,),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"mismatched future insert raised {exc.sqlstate}: {exc}")
    else:
        fail("mismatched apartment insert and map were committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    leftover = conn.execute(
        """
        SELECT count(*) FROM apartments
         WHERE building_id = %s AND unit_number = %s
        """,
        (building_id, rollback_unit),
    ).fetchone()[0]
    leftover_map = conn.execute(
        "SELECT count(*) FROM apartment_entrance_map WHERE mapped_by = 'rollback'"
    ).fetchone()[0]
    rollback_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (rollback_entrance,),
    ).fetchone()[0]
    if leftover or leftover_map or rollback_flag:
        fail("failed future insert left apartment, map or assignment flag")

    deleted_entrance = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (f"del-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    deleted_number = conn.execute(
        "SELECT entrance_number FROM building_entrances WHERE id = %s",
        (deleted_entrance,),
    ).fetchone()[0]
    conn.execute(
        "UPDATE building_entrances SET deleted_at = now() WHERE id = %s",
        (deleted_entrance,),
    )
    try:
        with conn.transaction():
            deleted_apt = conn.execute(
                """
                INSERT INTO apartments (building_id, entrance_id, unit_number)
                VALUES (%s, %s, '17')
                RETURNING id
                """,
                (building_id, deleted_entrance),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
                VALUES (%s, %s, 'deleted-entrance')
                """,
                (deleted_apt, deleted_number),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"deleted entrance insert raised {exc.sqlstate}: {exc}")
    else:
        fail("apartment insert with deleted entrance and map was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    leftover_deleted = conn.execute(
        """
        SELECT count(*) FROM apartments
         WHERE building_id = %s AND unit_number = '17'
        """,
        (building_id,),
    ).fetchone()[0]
    if leftover_deleted:
        fail("deleted entrance insert left an apartment row")
    print("PASS deferred map match and future insert mechanism")


def scenario_entrance_soft_delete(conn):
    unused_id = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (f"free-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    conn.execute(
        "UPDATE building_entrances SET deleted_at = now() WHERE id = %s",
        (unused_id,),
    )
    unused_deleted = conn.execute(
        """
        SELECT deleted_at IS NOT NULL, has_apartment_assignment
          FROM building_entrances
         WHERE id = %s
        """,
        (unused_id,),
    ).fetchone()
    if unused_deleted != (True, False):
        fail(f"soft delete of an unused entrance left {unused_deleted}")

    bare_id = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (f"flag-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    expect_sqlstate(
        conn,
        None,
        "UPDATE building_entrances SET has_apartment_assignment = true WHERE id = %s",
        "23514",
        (bare_id,),
    )
    bare_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (bare_id,),
    ).fetchone()[0]
    if bare_flag:
        fail("direct assignment flag write without an apartment left the flag true")

    _, apartment_id = seed_apartment(conn, "66")
    assigned_id = entrance_id(conn, "1275")
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'soft-delete', NULL)",
        (apartment_id,),
    )
    assigned_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (assigned_id,),
    ).fetchone()[0]
    if not assigned_flag:
        fail("mapping did not publish has_apartment_assignment on the entrance")
    expect_sqlstate(
        conn,
        None,
        "UPDATE building_entrances SET has_apartment_assignment = false WHERE id = %s",
        "23514",
        (assigned_id,),
    )
    cleared_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (assigned_id,),
    ).fetchone()[0]
    if not cleared_flag:
        fail("rejected flag clear changed has_apartment_assignment")
    before = conn.execute(
        "SELECT deleted_at FROM building_entrances WHERE id = %s",
        (assigned_id,),
    ).fetchone()[0]
    expect_sqlstate(
        conn,
        None,
        "UPDATE building_entrances SET deleted_at = now() WHERE id = %s",
        "23514",
        (assigned_id,),
    )
    after = conn.execute(
        "SELECT deleted_at FROM building_entrances WHERE id = %s",
        (assigned_id,),
    ).fetchone()[0]
    if after != before:
        fail(f"rejected entrance soft delete changed deleted_at from {before} to {after}")
    print("PASS entrance soft delete blocked while apartments are assigned")


def seed_unused_entrance_and_apartment(conn, unit_number):
    entrance_number = f"race-{uuid.uuid4().hex[:8]}"
    entrance_row_id = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (entrance_number,),
    ).fetchone()[0]
    _, apartment_id = seed_apartment(conn, unit_number)
    conn.commit()
    return entrance_row_id, entrance_number, apartment_id


def entrance_assignment_state(conn, entrance_row_id, apartment_id):
    entrance = conn.execute(
        "SELECT deleted_at IS NOT NULL FROM building_entrances WHERE id = %s",
        (entrance_row_id,),
    ).fetchone()[0]
    apartment = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    mapped = conn.execute(
        "SELECT count(*) FROM apartment_entrance_map WHERE apartment_id = %s",
        (apartment_id,),
    ).fetchone()[0]
    assigned = conn.execute(
        "SELECT count(*) FROM apartments WHERE entrance_id = %s",
        (entrance_row_id,),
    ).fetchone()[0]
    return entrance, apartment, mapped, assigned


def run_mapping_first_then_soft_delete(conn):
    label = "mapping-then-soft-delete"
    entrance_row_id, entrance_number, apartment_id = seed_unused_entrance_and_apartment(
        conn, "67"
    )
    mapped = threading.Event()
    release_map = threading.Event()
    delete_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    holder_pid = []
    waiter_pid = []
    errors = []
    delete_state = []

    def mapper():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, %s, 'race-map', NULL)",
                    (apartment_id, entrance_number),
                )
                mapped.set()
                if not release_map.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: mapping transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} mapping worker: {exc}")
        finally:
            holder_ready.set()
            mapped.set()

    def deleter():
        try:
            if not mapped.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: soft delete never saw the mapping lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                delete_started.set()
                try:
                    other.execute(
                        "UPDATE building_entrances SET deleted_at = now() WHERE id = %s",
                        (entrance_row_id,),
                    )
                    other.commit()
                    delete_state.append("deleted")
                except psycopg.Error as exc:
                    other.rollback()
                    delete_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} soft delete worker: {exc}")
        finally:
            waiter_ready.set()
            delete_started.set()

    map_thread = threading.Thread(target=mapper, name=f"{label}-map")
    delete_thread = threading.Thread(target=deleter, name=f"{label}-delete")
    failed = False
    try:
        map_thread.start()
        wait_for_event(mapped, label, "mapping did not acquire entrance locks")
        delete_thread.start()
        wait_for_event(delete_started, label, "soft delete did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.building_entrances",
            "RowShareLock",
            entrance_row_id,
        )
        if delete_state:
            fail(f"{label}: soft delete finished while mapping still held the entrance lock")
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_map,
            (map_thread, delete_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if delete_state != ["23514"]:
        fail(f"{label}: soft delete after mapping ended as {delete_state}")
    deleted, assigned_entrance, mapped_count, assigned_count = entrance_assignment_state(
        conn, entrance_row_id, apartment_id
    )
    assigned_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (entrance_row_id,),
    ).fetchone()[0]
    if (
        deleted
        or assigned_entrance != entrance_row_id
        or mapped_count != 1
        or assigned_count != 1
        or not assigned_flag
    ):
        fail(
            f"{label} left deleted={deleted} entrance_id={assigned_entrance} "
            f"map={mapped_count} assigned={assigned_count} flag={assigned_flag}"
        )


def run_soft_delete_first_then_mapping(conn):
    label = "soft-delete-then-mapping"
    entrance_row_id, entrance_number, apartment_id = seed_unused_entrance_and_apartment(
        conn, "68"
    )
    deleted = threading.Event()
    release_delete = threading.Event()
    map_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    holder_pid = []
    waiter_pid = []
    errors = []
    map_state = []

    def deleter():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                other.execute(
                    "UPDATE building_entrances SET deleted_at = now() WHERE id = %s",
                    (entrance_row_id,),
                )
                deleted.set()
                if not release_delete.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: soft delete transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} soft delete worker: {exc}")
        finally:
            holder_ready.set()
            deleted.set()

    def mapper():
        try:
            if not deleted.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: mapping never saw the soft delete lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                map_started.set()
                try:
                    other.execute(
                        "SELECT sjv_map_apartment_entrance(%s, %s, 'race-delete', NULL)",
                        (apartment_id, entrance_number),
                    )
                    other.commit()
                    map_state.append("mapped")
                except psycopg.Error as exc:
                    other.rollback()
                    map_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} mapping worker: {exc}")
        finally:
            waiter_ready.set()
            map_started.set()

    delete_thread = threading.Thread(target=deleter, name=f"{label}-delete")
    map_thread = threading.Thread(target=mapper, name=f"{label}-map")
    failed = False
    try:
        delete_thread.start()
        wait_for_event(deleted, label, "soft delete did not acquire the entrance lock")
        map_thread.start()
        wait_for_event(map_started, label, "mapping did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.building_entrances",
            "RowExclusiveLock",
            entrance_row_id,
        )
        if map_state:
            fail(f"{label}: mapping finished while soft delete still held the entrance lock")
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_delete,
            (delete_thread, map_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if map_state != ["23514"]:
        fail(f"{label}: mapping after soft delete ended as {map_state}")
    is_deleted, assigned_entrance, mapped_count, assigned_count = entrance_assignment_state(
        conn, entrance_row_id, apartment_id
    )
    assigned_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (entrance_row_id,),
    ).fetchone()[0]
    if (
        not is_deleted
        or assigned_entrance is not None
        or mapped_count != 0
        or assigned_count != 0
        or assigned_flag
    ):
        fail(
            f"{label} left deleted={is_deleted} entrance_id={assigned_entrance} "
            f"map={mapped_count} assigned={assigned_count} flag={assigned_flag}"
        )


def scenario_entrance_soft_delete_concurrency(conn):
    run_mapping_first_then_soft_delete(conn)
    run_soft_delete_first_then_mapping(conn)
    print("PASS entrance soft delete serializes with apartment mapping")


def scenario_direct_entrance_update(conn):
    _, bare_id = seed_apartment(conn, "61")
    bare_entrance = entrance_id(conn, "1275")
    try:
        with conn.transaction():
            conn.execute(
                "UPDATE apartments SET entrance_id = %s WHERE id = %s",
                (bare_entrance, bare_id),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"direct UPDATE without map raised {exc.sqlstate}: {exc}")
    else:
        fail("direct UPDATE without map was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    bare = conn.execute(
        """
        SELECT a.entrance_id, m.apartment_id
          FROM apartments a
          LEFT JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (bare_id,),
    ).fetchone()
    if bare != (None, None):
        fail(f"direct UPDATE without map left {bare}")

    _, wrong_id = seed_apartment(conn, "62")
    try:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
                VALUES (%s, '1275', 'direct')
                """,
                (wrong_id,),
            )
            conn.execute(
                "UPDATE apartments SET entrance_id = %s WHERE id = %s",
                (entrance_id(conn, "1276"), wrong_id),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"direct UPDATE to the wrong entrance raised {exc.sqlstate}: {exc}")
    else:
        fail("direct UPDATE assigned an entrance other than the map")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    wrong = conn.execute(
        """
        SELECT a.entrance_id, m.apartment_id
          FROM apartments a
          LEFT JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (wrong_id,),
    ).fetchone()
    if wrong != (None, None):
        fail(f"failed direct UPDATE left state {wrong}")

    _, ok_id = seed_apartment(conn, "63")
    ok_number = f"upd-{uuid.uuid4().hex[:8]}"
    correct = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (ok_number,),
    ).fetchone()[0]
    before_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (correct,),
    ).fetchone()[0]
    if before_flag:
        fail("unused direct UPDATE entrance already had has_apartment_assignment")
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
            VALUES (%s, %s, 'direct-ok')
            """,
            (ok_id, ok_number),
        )
        conn.execute(
            "UPDATE apartments SET entrance_id = %s WHERE id = %s",
            (correct, ok_id),
        )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    filled = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (ok_id,),
    ).fetchone()[0]
    update_flag = conn.execute(
        "SELECT has_apartment_assignment FROM building_entrances WHERE id = %s",
        (correct,),
    ).fetchone()[0]
    if filled != correct:
        fail("direct UPDATE with matching map did not fill entrance_id")
    if not update_flag:
        fail("direct UPDATE with matching map did not publish has_apartment_assignment")
    print("PASS direct UPDATE accepts an optional matching map")


def scenario_grants(conn):
    _, apartment_id = seed_apartment(conn, "21")
    expect_sqlstate(
        conn,
        "sjv_api",
        "UPDATE apartments SET entrance_id = 1 WHERE id = %s",
        "42501",
        (apartment_id,),
    )
    expect_sqlstate(
        conn,
        "sjv_api",
        "UPDATE apartments SET unit_number = '22' WHERE id = %s",
        "42501",
        (apartment_id,),
    )
    expect_sqlstate(
        conn,
        "sjv_api",
        "UPDATE apartments SET building_id = building_id WHERE id = %s",
        "42501",
        (apartment_id,),
    )
    expect_sqlstate(
        conn,
        "sjv_api",
        "UPDATE building_entrances SET has_apartment_assignment = false "
        "WHERE entrance_number = '1275'",
        "42501",
    )
    for role in APP_ROLES:
        expect_sqlstate(
            conn,
            role,
            "SELECT apartment_id FROM apartment_entrance_map",
            "42501",
        )
        expect_sqlstate(
            conn,
            role,
            "INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by) "
            "VALUES (%s, '1275', 'role')",
            "42501",
            (apartment_id,),
        )
    for role in APP_ROLES:
        role_exec = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1
                  FROM pg_proc p
                  JOIN pg_namespace n ON n.oid = p.pronamespace
                  CROSS JOIN LATERAL aclexplode(
                      COALESCE(p.proacl, acldefault('f', p.proowner))
                  ) AS acl
                  JOIN pg_roles r ON r.oid = acl.grantee
                 WHERE n.nspname = 'public'
                   AND p.proname = 'sjv_map_apartment_entrance'
                   AND pg_get_function_identity_arguments(p.oid)
                       = 'bigint, text, text, text'
                   AND acl.privilege_type = 'EXECUTE'
                   AND r.rolname = %s
            )
            """,
            (role,),
        ).fetchone()[0]
        if role_exec:
            fail(f"sjv_map_apartment_entrance EXECUTE granted to {role}")
        expect_sqlstate(
            conn,
            role,
            "SELECT sjv_map_apartment_entrance(%s, '1275', 'role', NULL)",
            "42501",
            (apartment_id,),
        )
    with conn.transaction():
        conn.execute("SET LOCAL ROLE sjv_owner")
        conn.execute(
            "SELECT sjv_map_apartment_entrance(%s, '1275', 'owner', NULL)",
            (apartment_id,),
        )
    with conn.transaction():
        conn.execute("SET LOCAL ROLE sjv_api")
        conn.execute(
            "UPDATE apartments SET note = 'api-ok' WHERE id = %s",
            (apartment_id,),
        )
        conn.execute("SELECT entrance_number FROM building_entrances")
        conn.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES ("
            "(SELECT building_id FROM apartments WHERE id = %s), '23')",
            (apartment_id,),
        )
    print("PASS role grants")


def scenario_concurrent_mapping(conn):
    _, apartment_id = seed_apartment(conn, "31")
    conn.commit()
    results = []
    errors = []
    first_done = threading.Event()
    second_done = threading.Event()
    done_events = {"1275": first_done, "1276": second_done}

    def worker(entrance):
        try:
            with connect_worker() as other:
                prepare_worker(other)
                try:
                    other.execute(
                        "SELECT sjv_map_apartment_entrance(%s, %s, 'concurrent', NULL)",
                        (apartment_id, entrance),
                    )
                    other.commit()
                    results.append("ok")
                except psycopg.Error as exc:
                    other.rollback()
                    if exc.sqlstate == "40P01":
                        errors.append(f"deadlock while mapping entrance {entrance}")
                    results.append("fail")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"worker {entrance}: {exc}")
            results.append("fail")
        finally:
            done_events[entrance].set()

    first = threading.Thread(target=worker, args=("1275",), name="map-1275")
    second = threading.Thread(target=worker, args=("1276",), name="map-1276")
    failed = False
    try:
        first.start()
        second.start()
        wait_for_event(
            first_done, "concurrent mapping", "first mapping worker did not finish"
        )
        wait_for_event(
            second_done, "concurrent mapping", "second mapping worker did not finish"
        )
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(None, (first, second), "concurrent mapping", suppress_errors=failed)
    if errors:
        fail("concurrent mapping errors: " + "; ".join(errors))
    if sorted(results) != ["fail", "ok"]:
        fail(f"concurrent mapping results {results}")
    count = conn.execute(
        "SELECT count(*) FROM apartment_entrance_map WHERE apartment_id = %s",
        (apartment_id,),
    ).fetchone()[0]
    filled = conn.execute(
        "SELECT entrance_id IS NOT NULL FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if count != 1 or not filled:
        fail("concurrent mapping left an inconsistent apartment")
    print("PASS concurrent mapping")


def scenario_opposite_apartment_mapping(conn):
    _, first_id = seed_apartment(conn, "32")
    _, second_id = seed_apartment(conn, "33")
    low_id, high_id = sorted((first_id, second_id))
    conn.commit()
    first_mapped = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()
    first_pid = []
    second_pid = []
    first_ready = threading.Event()
    second_ready = threading.Event()
    errors = []
    outcomes = {}

    def first_worker():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                first_pid.append(other.info.backend_pid)
                first_ready.set()
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, '1275', 'opp-a', NULL)",
                    (low_id,),
                )
                first_mapped.set()
                if not release_first.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append("first mapping transaction timed out waiting for release")
                    other.rollback()
                    return
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, '1276', 'opp-a', NULL)",
                    (high_id,),
                )
                other.commit()
                outcomes["first"] = "ok"
        except psycopg.Error as exc:
            errors.append(f"first mapping sqlstate {exc.sqlstate}: {exc}")
            outcomes["first"] = "fail"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"first mapping: {exc}")
            outcomes["first"] = "fail"
        finally:
            first_ready.set()
            first_mapped.set()

    def second_worker():
        try:
            if not first_mapped.wait(timeout=JOIN_TIMEOUT_S):
                errors.append("second mapping never saw the first apartment lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                second_pid.append(other.info.backend_pid)
                second_ready.set()
                second_started.set()
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, '1276', 'opp-b', NULL)",
                    (high_id,),
                )
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, '1275', 'opp-b', NULL)",
                    (low_id,),
                )
                other.commit()
                outcomes["second"] = "ok"
        except psycopg.Error as exc:
            if exc.sqlstate == "40P01":
                errors.append("deadlock during opposite-order apartment mapping")
            outcomes["second"] = f"fail:{exc.sqlstate}"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"second mapping: {exc}")
            outcomes["second"] = "fail"
        finally:
            second_ready.set()
            second_started.set()

    first = threading.Thread(target=first_worker, name="map-low-then-high")
    second = threading.Thread(target=second_worker, name="map-high-then-low")
    failed = False
    try:
        first.start()
        wait_for_event(
            first_mapped,
            "opposite-order mapping",
            "first mapping did not complete the first apartment",
        )
        second.start()
        wait_for_event(
            second_started,
            "opposite-order mapping",
            "second mapping did not start",
        )
        holder_pid = wait_until_pid(first_pid, first_ready, "opposite-order mapping")
        waiter_pid = wait_until_pid(second_pid, second_ready, "opposite-order mapping")
        blocked = False
        deadline = time.monotonic() + LOCK_WAIT_TIMEOUT_S
        last = None
        with psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S) as probe:
            while time.monotonic() < deadline:
                last = probe.execute(
                    """
                    SELECT
                        a.wait_event_type,
                        %s = ANY(pg_blocking_pids(a.pid)) AS blocked_by_holder,
                        EXISTS (
                            SELECT 1
                              FROM pg_locks waiting
                             WHERE waiting.pid = a.pid
                               AND NOT waiting.granted
                               AND waiting.locktype = 'advisory'
                        ) AS waiter_advisory_wait,
                        EXISTS (
                            SELECT 1
                              FROM pg_locks held
                             WHERE held.pid = %s
                               AND held.granted
                               AND held.locktype = 'advisory'
                        ) AS holder_has_advisory
                      FROM pg_stat_activity a
                     WHERE a.pid = %s
                    """,
                    (holder_pid, holder_pid, waiter_pid),
                ).fetchone()
                if (
                    last is not None
                    and last[0] == "Lock"
                    and last[1] is True
                    and last[2] is True
                    and last[3] is True
                ):
                    blocked = True
                    break
                time.sleep(0.05)
            if not blocked:
                fail(
                    "opposite-order mapping did not serialize on the mapping lock; "
                    f"waiter_pid={waiter_pid} holder_pid={holder_pid} last={last}"
                )
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_first,
            (first, second),
            "opposite-order mapping",
            suppress_errors=failed,
        )
    if errors:
        fail("opposite-order mapping errors: " + "; ".join(errors))
    if outcomes.get("first") != "ok":
        fail(f"first opposite-order mapping ended as {outcomes.get('first')}")
    if outcomes.get("second") not in ("ok", "fail:23514"):
        fail(f"second opposite-order mapping ended as {outcomes.get('second')}")
    rows = conn.execute(
        """
        SELECT a.id, e.entrance_number, m.entrance_number
          FROM apartments a
          JOIN building_entrances e ON e.id = a.entrance_id
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id IN (%s, %s)
         ORDER BY a.id
        """,
        (low_id, high_id),
    ).fetchall()
    if len(rows) != 2:
        fail(f"opposite-order mapping left incomplete rows {rows}")
    if rows[0][1] != rows[0][2] or rows[1][1] != rows[1][2]:
        fail(f"opposite-order mapping mismatched map and entrance {rows}")
    print("PASS opposite-order apartment mapping")


def scenario_opposite_entrance_lock_order(conn):
    first_number = f"oa-{uuid.uuid4().hex[:8]}"
    second_number = f"ob-{uuid.uuid4().hex[:8]}"
    first_entrance = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (first_number,),
    ).fetchone()[0]
    second_entrance = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (second_number,),
    ).fetchone()[0]
    _, first_apartment = seed_apartment(conn, "73")
    _, second_apartment = seed_apartment(conn, "74")
    conn.commit()

    maps_ready = threading.Event()
    release_updates = threading.Event()
    ready_count = []
    ready_lock = threading.Lock()
    errors = []
    outcomes = {}

    def worker(label, apartment_id, map_number, entrance_row_id):
        try:
            with connect_worker() as other:
                prepare_worker(other)
                try:
                    with other.transaction():
                        other.execute(
                            """
                            INSERT INTO apartment_entrance_map (
                                apartment_id, entrance_number, mapped_by
                            )
                            VALUES (%s, %s, %s)
                            """,
                            (apartment_id, map_number, label),
                        )
                        with ready_lock:
                            ready_count.append(label)
                            if len(ready_count) == 2:
                                maps_ready.set()
                        if not release_updates.wait(timeout=JOIN_TIMEOUT_S):
                            raise RuntimeError(f"{label}: opposite entrance update was not released")
                        other.execute(
                            "UPDATE apartments SET entrance_id = %s WHERE id = %s",
                            (entrance_row_id, apartment_id),
                        )
                        other.execute("SET CONSTRAINTS ALL IMMEDIATE")
                    outcomes[label] = "committed"
                except psycopg.Error as exc:
                    other.rollback()
                    if exc.sqlstate == "40P01":
                        errors.append(f"{label}: deadlock 40P01")
                    outcomes[label] = exc.sqlstate
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label}: {exc}")
            outcomes[label] = "fail"

    first = threading.Thread(
        target=worker,
        args=("opp-ent-a", first_apartment, first_number, second_entrance),
        name="opp-ent-a",
    )
    second = threading.Thread(
        target=worker,
        args=("opp-ent-b", second_apartment, second_number, first_entrance),
        name="opp-ent-b",
    )
    failed = False
    try:
        first.start()
        second.start()
        wait_for_event(
            maps_ready,
            "opposite entrance order",
            "both map inserts did not finish",
        )
        release_updates.set()
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_updates,
            (first, second),
            "opposite entrance order",
            suppress_errors=failed,
        )
    if errors:
        fail("opposite entrance order errors: " + "; ".join(errors))
    if outcomes.get("opp-ent-a") != "23514" or outcomes.get("opp-ent-b") != "23514":
        fail(f"opposite entrance order ended as {outcomes}")
    leftover = conn.execute(
        """
        SELECT a.id, a.entrance_id, m.apartment_id
          FROM apartments a
          LEFT JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id IN (%s, %s)
         ORDER BY a.id
        """,
        (first_apartment, second_apartment),
    ).fetchall()
    if len(leftover) != 2 or any(row[1] is not None or row[2] is not None for row in leftover):
        fail(f"opposite entrance order left apartment state {leftover}")
    flags = conn.execute(
        """
        SELECT id, has_apartment_assignment
          FROM building_entrances
         WHERE id IN (%s, %s)
         ORDER BY id
        """,
        (first_entrance, second_entrance),
    ).fetchall()
    if flags != [(min(first_entrance, second_entrance), False), (max(first_entrance, second_entrance), False)]:
        fail(f"opposite entrance order left assignment flags {flags}")
    print("PASS opposite-order entrance locks")


def seed_historical_mapping_race(conn, unit_number):
    entrance_number = f"rn-{uuid.uuid4().hex[:8]}"
    renamed_number = f"rr-{uuid.uuid4().hex[:8]}"
    entrance_row_id = conn.execute(
        """
        INSERT INTO building_entrances (entrance_number)
        VALUES (%s)
        RETURNING id
        """,
        (entrance_number,),
    ).fetchone()[0]
    _, apartment_id = seed_apartment(conn, unit_number)
    bare = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if bare is not None:
        fail("historical mapping race apartment already had entrance_id")
    conn.commit()
    return entrance_row_id, entrance_number, renamed_number, apartment_id


def historical_mapping_state(conn, apartment_id, entrance_row_id):
    return conn.execute(
        """
        SELECT a.entrance_id, m.entrance_number, e.entrance_number,
               e.has_apartment_assignment, e.deleted_at
          FROM apartments a
          JOIN building_entrances e ON e.id = %s
          LEFT JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (entrance_row_id, apartment_id),
    ).fetchone()


def run_assign_first_then_rename(conn):
    label = "assign-then-rename"
    entrance_row_id, entrance_number, renamed_number, apartment_id = (
        seed_historical_mapping_race(conn, "75")
    )
    mapped = threading.Event()
    release_assign = threading.Event()
    rename_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    holder_pid = []
    waiter_pid = []
    errors = []
    assign_state = []
    rename_state = []

    def assigner():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                other.execute(
                    """
                    INSERT INTO apartment_entrance_map (
                        apartment_id, entrance_number, mapped_by
                    )
                    VALUES (%s, %s, 'race-assign')
                    """,
                    (apartment_id, entrance_number),
                )
                mapped.set()
                if not release_assign.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: assign transaction timed out waiting for release")
                    other.rollback()
                    return
                other.execute(
                    "UPDATE apartments SET entrance_id = %s WHERE id = %s",
                    (entrance_row_id, apartment_id),
                )
                other.commit()
                assign_state.append("ok")
        except psycopg.Error as exc:
            if exc.sqlstate == "40P01":
                errors.append(f"{label}: assign deadlock 40P01")
            assign_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} assign worker: {exc}")
        finally:
            holder_ready.set()
            mapped.set()

    def renamer():
        try:
            if not mapped.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: rename never saw the mapping lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                rename_started.set()
                try:
                    other.execute(
                        "UPDATE building_entrances SET entrance_number = %s WHERE id = %s",
                        (renamed_number, entrance_row_id),
                    )
                    other.commit()
                    rename_state.append("ok")
                except psycopg.Error as exc:
                    other.rollback()
                    if exc.sqlstate == "40P01":
                        errors.append(f"{label}: rename deadlock 40P01")
                    rename_state.append(exc.sqlstate)
        except Exception as extra:  # noqa: BLE001
            errors.append(f"{label} rename worker: {extra}")
        finally:
            waiter_ready.set()
            rename_started.set()

    assign_thread = threading.Thread(target=assigner, name=f"{label}-assign")
    rename_thread = threading.Thread(target=renamer, name=f"{label}-rename")
    failed = False
    try:
        assign_thread.start()
        wait_for_event(mapped, label, "historical map insert did not acquire entrance locks")
        rename_thread.start()
        wait_for_event(rename_started, label, "entrance rename did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.building_entrances",
            "RowShareLock",
            entrance_row_id,
        )
        if rename_state:
            fail(f"{label}: rename finished while assignment still held the entrance lock")
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_assign,
            (assign_thread, rename_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if assign_state != ["ok"]:
        fail(f"{label}: assignment ended as {assign_state}")
    if rename_state not in (["23514"], ["23503"]):
        fail(f"{label}: rename after assignment ended as {rename_state}")
    state = historical_mapping_state(conn, apartment_id, entrance_row_id)
    if state != (entrance_row_id, entrance_number, entrance_number, True, None):
        fail(f"{label} left {state}")


def run_rename_first_then_assign(conn):
    label = "rename-then-assign"
    entrance_row_id, entrance_number, renamed_number, apartment_id = (
        seed_historical_mapping_race(conn, "76")
    )
    renamed = threading.Event()
    release_rename = threading.Event()
    assign_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    holder_pid = []
    waiter_pid = []
    errors = []
    assign_state = []
    rename_state = []

    def renamer():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                other.execute(
                    "UPDATE building_entrances SET entrance_number = %s WHERE id = %s",
                    (renamed_number, entrance_row_id),
                )
                renamed.set()
                if not release_rename.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: rename transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
                rename_state.append("ok")
        except psycopg.Error as exc:
            if exc.sqlstate == "40P01":
                errors.append(f"{label}: rename deadlock 40P01")
            rename_state.append(exc.sqlstate)
        except Exception as extra:  # noqa: BLE001
            errors.append(f"{label} rename worker: {extra}")
        finally:
            holder_ready.set()
            renamed.set()

    def assigner():
        try:
            if not renamed.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: assignment never saw the rename lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                assign_started.set()
                try:
                    other.execute(
                        """
                        INSERT INTO apartment_entrance_map (
                            apartment_id, entrance_number, mapped_by
                        )
                        VALUES (%s, %s, 'race-rename')
                        """,
                        (apartment_id, entrance_number),
                    )
                    other.execute(
                        "UPDATE apartments SET entrance_id = %s WHERE id = %s",
                        (entrance_row_id, apartment_id),
                    )
                    other.commit()
                    assign_state.append("ok")
                except psycopg.Error as exc:
                    other.rollback()
                    if exc.sqlstate == "40P01":
                        errors.append(f"{label}: assign deadlock 40P01")
                    assign_state.append(exc.sqlstate)
        except Exception as extra:  # noqa: BLE001
            errors.append(f"{label} assign worker: {extra}")
        finally:
            waiter_ready.set()
            assign_started.set()

    rename_thread = threading.Thread(target=renamer, name=f"{label}-rename")
    assign_thread = threading.Thread(target=assigner, name=f"{label}-assign")
    failed = False
    try:
        rename_thread.start()
        wait_for_event(renamed, label, "entrance rename did not acquire the entrance lock")
        assign_thread.start()
        wait_for_event(assign_started, label, "historical assignment did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.building_entrances",
            "RowExclusiveLock",
            entrance_row_id,
        )
        if assign_state:
            fail(f"{label}: assignment finished while rename still held the entrance lock")
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_rename,
            (rename_thread, assign_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if rename_state != ["ok"]:
        fail(f"{label}: rename ended as {rename_state}")
    if assign_state not in (["23514"], ["23503"]):
        fail(f"{label}: assignment after rename ended as {assign_state}")
    state = historical_mapping_state(conn, apartment_id, entrance_row_id)
    if state != (None, None, renamed_number, False, None):
        fail(f"{label} left {state}")


def scenario_apartment_identity_vs_entrance_rename(conn):
    run_assign_first_then_rename(conn)
    run_rename_first_then_assign(conn)
    print("PASS apartment identity serializes with entrance rename")


def scenario_lock_order(conn):
    _, apartment_id = seed_apartment(conn, "41")
    conn.commit()
    blocker = psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S)
    waiter_done = []
    waiter_pid = []
    waiter_ready = threading.Event()
    errors = []
    thread = None

    def waiter():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                started = time.monotonic()
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, '1275', 'lock', NULL)",
                    (apartment_id,),
                )
                other.commit()
                waiter_done.append(time.monotonic() - started)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"apartment lock wait: {exc}")
        finally:
            waiter_ready.set()

    failed = False
    try:
        blocker.execute("BEGIN")
        blocker.execute(
            "SELECT id FROM apartments WHERE id = %s FOR UPDATE",
            (apartment_id,),
        )
        thread = threading.Thread(target=waiter, name="map-wait-apartment")
        thread.start()
        wait_for_blocked_by(
            "apartment lock wait",
            wait_until_pid(waiter_pid, waiter_ready, "apartment lock wait"),
            blocker.info.backend_pid,
            "public.apartments",
            "RowShareLock",
            apartment_id,
        )
        if waiter_done:
            fail("mapping did not wait for the apartment row lock")
        blocker.commit()
    except BaseException:
        failed = True
        raise
    finally:
        cleanup_error = None
        try:
            release_blocker(blocker)
        except BaseException as exc:  # noqa: BLE001
            cleanup_error = exc
        if thread is not None:
            join_error = finish_workers(
                None, (thread,), "apartment lock wait", suppress_errors=True
            )
            if cleanup_error is None:
                cleanup_error = join_error
        if cleanup_error is not None and not failed:
            raise cleanup_error
    if errors:
        fail("apartment lock wait errors: " + "; ".join(errors))
    if not waiter_done:
        fail("mapping did not finish after the apartment lock was released")
    print("PASS mapping waits on apartments FOR UPDATE")


def scenario_entrance_lock_order(conn):
    _, apartment_id = seed_apartment(conn, "51")
    conn.commit()
    blocker = psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S)
    waiter_done = []
    waiter_pid = []
    waiter_ready = threading.Event()
    errors = []
    thread = None
    locked_entrance_id = entrance_id(conn, "1276")

    def waiter():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                started = time.monotonic()
                other.execute(
                    "SELECT sjv_map_apartment_entrance(%s, '1276', 'lock-entrance', NULL)",
                    (apartment_id,),
                )
                other.commit()
                waiter_done.append(time.monotonic() - started)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"entrance lock wait: {exc}")
        finally:
            waiter_ready.set()

    failed = False
    try:
        blocker.execute("BEGIN")
        blocker.execute(
            "SELECT id FROM building_entrances WHERE entrance_number = '1276' FOR UPDATE"
        )
        thread = threading.Thread(target=waiter, name="map-wait-entrance")
        thread.start()
        wait_for_blocked_by(
            "entrance lock wait",
            wait_until_pid(waiter_pid, waiter_ready, "entrance lock wait"),
            blocker.info.backend_pid,
            "public.building_entrances",
            "RowShareLock",
            locked_entrance_id,
        )
        if waiter_done:
            fail("mapping did not wait for the entrance row lock")
        blocker.commit()
    except BaseException:
        failed = True
        raise
    finally:
        cleanup_error = None
        try:
            release_blocker(blocker)
        except BaseException as exc:  # noqa: BLE001
            cleanup_error = exc
        if thread is not None:
            join_error = finish_workers(
                None, (thread,), "entrance lock wait", suppress_errors=True
            )
            if cleanup_error is None:
                cleanup_error = join_error
        if cleanup_error is not None and not failed:
            raise cleanup_error
    if errors:
        fail("entrance lock wait errors: " + "; ".join(errors))
    if not waiter_done:
        fail("mapping did not finish after the entrance lock was released")
    mapped = conn.execute(
        """
        SELECT e.entrance_number
          FROM apartments a
          JOIN building_entrances e ON e.id = a.entrance_id
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (apartment_id,),
    ).fetchone()
    if mapped != ("1276",):
        fail(f"mapping after entrance lock used {mapped}")
    print("PASS mapping waits on building_entrances FOR UPDATE")


def insert_installation(conn, meter_id, apartment_id, user_id):
    conn.execute(
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        )
        VALUES (%s, %s, timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s)
        """,
        (meter_id, apartment_id, user_id),
    )


def insert_member(conn, apartment_id, user_id):
    conn.execute(
        """
        INSERT INTO apartment_members (
            apartment_id, user_id, relation, valid_from, created_by
        )
        VALUES (%s, %s, 'owner', date '2026-01-01', %s)
        """,
        (apartment_id, user_id, user_id),
    )


def seed_unit_freeze_base(conn, unit_number):
    user_id = conn.execute(
        """
        INSERT INTO users (email, display_name, password_hash, status)
        VALUES (%s, 'Unit', 'x', 'active')
        RETURNING id
        """,
        (f"unit-{uuid.uuid4().hex[:8]}@sjv.test",),
    ).fetchone()[0]
    _, apartment_id = seed_apartment(conn, unit_number)
    meter_id = conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status)
        VALUES (decode(%s, 'hex'), 'cold_water', 'active')
        RETURNING id
        """,
        (uuid.uuid4().hex[:16],),
    ).fetchone()[0]
    conn.commit()
    return user_id, apartment_id, meter_id


def run_child_first_then_unit_update(conn, label, apartment_id, inserter):
    child_locked = threading.Event()
    release_child = threading.Event()
    update_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    errors = []
    update_state = []
    holder_pid = []
    waiter_pid = []

    def child_worker():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                inserter(other)
                child_locked.set()
                if not release_child.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: child transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} child worker: {exc}")
        finally:
            holder_ready.set()
            child_locked.set()

    def updater():
        try:
            if not child_locked.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: unit_number update never saw the child lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                update_started.set()
                try:
                    other.execute(
                        "UPDATE apartments SET unit_number = '99' WHERE id = %s",
                        (apartment_id,),
                    )
                    other.commit()
                    update_state.append("updated")
                except psycopg.Error as exc:
                    other.rollback()
                    update_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} unit_number worker: {exc}")
        finally:
            waiter_ready.set()
            update_started.set()

    child_thread = threading.Thread(target=child_worker, name=f"{label}-child")
    update_thread = threading.Thread(target=updater, name=f"{label}-update")
    failed = False
    try:
        child_thread.start()
        wait_for_event(child_locked, label, "child insert did not acquire the apartment lock")
        update_thread.start()
        wait_for_event(update_started, label, "unit_number update did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.apartments",
            "RowShareLock",
            apartment_id,
        )
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_child,
            (child_thread, update_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if update_state != ["23514"]:
        fail(f"{label}: unit_number update after child insert ended as {update_state}")


def run_unit_update_first_then_child(conn, label, apartment_id, new_unit, inserter):
    update_locked = threading.Event()
    release_update = threading.Event()
    child_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    errors = []
    child_state = []
    holder_pid = []
    waiter_pid = []

    def updater():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                other.execute(
                    "UPDATE apartments SET unit_number = %s WHERE id = %s",
                    (new_unit, apartment_id),
                )
                update_locked.set()
                if not release_update.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: unit_number transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} unit_number worker: {exc}")
        finally:
            holder_ready.set()
            update_locked.set()

    def child_worker():
        try:
            if not update_locked.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: child insert never saw the unit_number lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                child_started.set()
                try:
                    inserter(other)
                    other.commit()
                    child_state.append("inserted")
                except psycopg.Error as exc:
                    other.rollback()
                    child_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} child worker: {exc}")
        finally:
            waiter_ready.set()
            child_started.set()

    update_thread = threading.Thread(target=updater, name=f"{label}-update")
    child_thread = threading.Thread(target=child_worker, name=f"{label}-child")
    failed = False
    try:
        update_thread.start()
        wait_for_event(
            update_locked, label, "unit_number update did not acquire the apartment lock"
        )
        child_thread.start()
        wait_for_event(child_started, label, "child insert did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.apartments",
            "RowExclusiveLock",
            apartment_id,
        )
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_update,
            (update_thread, child_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if child_state != ["inserted"]:
        fail(f"{label}: child insert after unit_number change ended as {child_state}")


def scenario_unit_number_concurrency(conn):
    user_id, apartment_id, meter_id = seed_unit_freeze_base(conn, "71")
    run_child_first_then_unit_update(
        conn,
        "installation-then-unit",
        apartment_id,
        lambda other: insert_installation(other, meter_id, apartment_id, user_id),
    )
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    installed = conn.execute(
        "SELECT count(*) FROM meter_installations WHERE apartment_id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if current != "71" or installed != 1:
        fail(f"installation-then-unit left unit_number={current!r} installations={installed}")

    user_id, apartment_id, meter_id = seed_unit_freeze_base(conn, "73")
    run_unit_update_first_then_child(
        conn,
        "unit-then-installation",
        apartment_id,
        "74",
        lambda other: insert_installation(other, meter_id, apartment_id, user_id),
    )
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    installed = conn.execute(
        "SELECT count(*) FROM meter_installations WHERE apartment_id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if current != "74" or installed != 1:
        fail(f"unit-then-installation left unit_number={current!r} installations={installed}")
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET unit_number = '75' WHERE id = %s",
        "23514",
        (apartment_id,),
    )

    user_id, apartment_id, _ = seed_unit_freeze_base(conn, "81")
    run_child_first_then_unit_update(
        conn,
        "member-then-unit",
        apartment_id,
        lambda other: insert_member(other, apartment_id, user_id),
    )
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    members = conn.execute(
        "SELECT count(*) FROM apartment_members WHERE apartment_id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if current != "81" or members != 1:
        fail(f"member-then-unit left unit_number={current!r} members={members}")

    user_id, apartment_id, _ = seed_unit_freeze_base(conn, "83")
    run_unit_update_first_then_child(
        conn,
        "unit-then-member",
        apartment_id,
        "84",
        lambda other: insert_member(other, apartment_id, user_id),
    )
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (apartment_id,),
    ).fetchone()[0]
    members = conn.execute(
        "SELECT count(*) FROM apartment_members WHERE apartment_id = %s",
        (apartment_id,),
    ).fetchone()[0]
    if current != "84" or members != 1:
        fail(f"unit-then-member left unit_number={current!r} members={members}")
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET unit_number = '85' WHERE id = %s",
        "23514",
        (apartment_id,),
    )
    print("PASS unit_number freeze against concurrent installations and members")


def move_installation(conn, installation_id, apartment_id):
    conn.execute(
        "UPDATE meter_installations SET apartment_id = %s WHERE id = %s",
        (apartment_id, installation_id),
    )


def move_member(conn, member_id, apartment_id):
    conn.execute(
        "UPDATE apartment_members SET apartment_id = %s WHERE id = %s",
        (apartment_id, member_id),
    )


def run_move_first_then_unit_update(label, target_id, mover):
    move_locked = threading.Event()
    release_move = threading.Event()
    update_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    errors = []
    update_state = []
    holder_pid = []
    waiter_pid = []

    def mover_worker():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                mover(other)
                move_locked.set()
                if not release_move.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: move transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} move worker: {exc}")
        finally:
            holder_ready.set()
            move_locked.set()

    def updater():
        try:
            if not move_locked.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: unit_number update never saw the move lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                update_started.set()
                try:
                    other.execute(
                        "UPDATE apartments SET unit_number = '99' WHERE id = %s",
                        (target_id,),
                    )
                    other.commit()
                    update_state.append("updated")
                except psycopg.Error as exc:
                    other.rollback()
                    update_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} unit_number worker: {exc}")
        finally:
            waiter_ready.set()
            update_started.set()

    move_thread = threading.Thread(target=mover_worker, name=f"{label}-move")
    update_thread = threading.Thread(target=updater, name=f"{label}-update")
    failed = False
    try:
        move_thread.start()
        wait_for_event(move_locked, label, "move did not acquire apartment locks")
        update_thread.start()
        wait_for_event(update_started, label, "unit_number update did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.apartments",
            "RowShareLock",
            target_id,
        )
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_move,
            (move_thread, update_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if update_state != ["23514"]:
        fail(f"{label}: unit_number update after move ended as {update_state}")


def run_unit_update_first_then_move(label, target_id, new_unit, mover):
    update_locked = threading.Event()
    release_update = threading.Event()
    move_started = threading.Event()
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    errors = []
    move_state = []
    holder_pid = []
    waiter_pid = []

    def updater():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                holder_ready.set()
                other.execute(
                    "UPDATE apartments SET unit_number = %s WHERE id = %s",
                    (new_unit, target_id),
                )
                update_locked.set()
                if not release_update.wait(timeout=JOIN_TIMEOUT_S):
                    errors.append(f"{label}: unit_number transaction timed out waiting for release")
                    other.rollback()
                    return
                other.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} unit_number worker: {exc}")
        finally:
            holder_ready.set()
            update_locked.set()

    def mover_worker():
        try:
            if not update_locked.wait(timeout=JOIN_TIMEOUT_S):
                errors.append(f"{label}: move never saw the unit_number lock")
                return
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                move_started.set()
                try:
                    mover(other)
                    other.commit()
                    move_state.append("moved")
                except psycopg.Error as exc:
                    other.rollback()
                    move_state.append(exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} move worker: {exc}")
        finally:
            waiter_ready.set()
            move_started.set()

    update_thread = threading.Thread(target=updater, name=f"{label}-update")
    move_thread = threading.Thread(target=mover_worker, name=f"{label}-move")
    failed = False
    try:
        update_thread.start()
        wait_for_event(
            update_locked, label, "unit_number update did not acquire the apartment lock"
        )
        move_thread.start()
        wait_for_event(move_started, label, "move did not start")
        wait_for_blocked_by(
            label,
            wait_until_pid(waiter_pid, waiter_ready, label),
            wait_until_pid(holder_pid, holder_ready, label),
            "public.apartments",
            "RowExclusiveLock",
            target_id,
        )
    except BaseException:
        failed = True
        raise
    finally:
        finish_workers(
            release_update,
            (update_thread, move_thread),
            label,
            suppress_errors=failed,
        )
    if errors:
        fail(f"{label} errors: " + "; ".join(errors))
    if move_state != ["moved"]:
        fail(f"{label}: move after unit_number change ended as {move_state}")


def scenario_apartment_move_concurrency(conn):
    user_id, source_id, meter_id = seed_unit_freeze_base(conn, "91")
    _, target_id = seed_apartment(conn, "92")
    insert_installation(conn, meter_id, source_id, user_id)
    installation_id = conn.execute(
        "SELECT id FROM meter_installations WHERE meter_id = %s",
        (meter_id,),
    ).fetchone()[0]
    conn.commit()
    run_move_first_then_unit_update(
        "installation-move-then-unit",
        target_id,
        lambda other: move_installation(other, installation_id, target_id),
    )
    moved = conn.execute(
        "SELECT apartment_id FROM meter_installations WHERE id = %s",
        (installation_id,),
    ).fetchone()[0]
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (target_id,),
    ).fetchone()[0]
    if moved != target_id or current != "92":
        fail(f"installation-move-then-unit left apartment_id={moved} unit_number={current!r}")

    user_id, source_id, meter_id = seed_unit_freeze_base(conn, "93")
    _, target_id = seed_apartment(conn, "94")
    insert_installation(conn, meter_id, source_id, user_id)
    installation_id = conn.execute(
        "SELECT id FROM meter_installations WHERE meter_id = %s",
        (meter_id,),
    ).fetchone()[0]
    conn.commit()
    run_unit_update_first_then_move(
        "unit-then-installation-move",
        target_id,
        "95",
        lambda other: move_installation(other, installation_id, target_id),
    )
    moved = conn.execute(
        "SELECT apartment_id FROM meter_installations WHERE id = %s",
        (installation_id,),
    ).fetchone()[0]
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (target_id,),
    ).fetchone()[0]
    if moved != target_id or current != "95":
        fail(f"unit-then-installation-move left apartment_id={moved} unit_number={current!r}")
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET unit_number = '96' WHERE id = %s",
        "23514",
        (target_id,),
    )

    user_id, source_id, _ = seed_unit_freeze_base(conn, "97")
    _, target_id = seed_apartment(conn, "98")
    insert_member(conn, source_id, user_id)
    member_id = conn.execute(
        "SELECT id FROM apartment_members WHERE apartment_id = %s AND user_id = %s",
        (source_id, user_id),
    ).fetchone()[0]
    conn.commit()
    run_move_first_then_unit_update(
        "member-move-then-unit",
        target_id,
        lambda other: move_member(other, member_id, target_id),
    )
    moved = conn.execute(
        "SELECT apartment_id FROM apartment_members WHERE id = %s",
        (member_id,),
    ).fetchone()[0]
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (target_id,),
    ).fetchone()[0]
    if moved != target_id or current != "98":
        fail(f"member-move-then-unit left apartment_id={moved} unit_number={current!r}")

    user_id, source_id, _ = seed_unit_freeze_base(conn, "81")
    _, target_id = seed_apartment(conn, "82")
    insert_member(conn, source_id, user_id)
    member_id = conn.execute(
        "SELECT id FROM apartment_members WHERE apartment_id = %s AND user_id = %s",
        (source_id, user_id),
    ).fetchone()[0]
    conn.commit()
    run_unit_update_first_then_move(
        "unit-then-member-move",
        target_id,
        "83",
        lambda other: move_member(other, member_id, target_id),
    )
    moved = conn.execute(
        "SELECT apartment_id FROM apartment_members WHERE id = %s",
        (member_id,),
    ).fetchone()[0]
    current = conn.execute(
        "SELECT unit_number FROM apartments WHERE id = %s",
        (target_id,),
    ).fetchone()[0]
    if moved != target_id or current != "83":
        fail(f"unit-then-member-move left apartment_id={moved} unit_number={current!r}")
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartments SET unit_number = '84' WHERE id = %s",
        "23514",
        (target_id,),
    )
    print("PASS apartment_id moves serialize with unit_number changes")


def apartment_rows(conn, building_id, unit_number):
    return conn.execute(
        """
        SELECT id, entrance_id, unit_number, deleted_at
          FROM apartments
         WHERE building_id = %s AND unit_number = %s
         ORDER BY id
        """,
        (building_id, unit_number),
    ).fetchall()


def scenario_unit_uniqueness_by_entrance(conn):
    building_id, unmapped_id = seed_apartment(conn, "U01")
    expect_sqlstate(
        conn,
        None,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U01')",
        "23505",
        (building_id,),
    )
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U1')",
        (building_id,),
    )
    expect_sqlstate(
        conn,
        None,
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, 'U01')
        """,
        "23505",
        (building_id, entrance_id(conn, "1275")),
    )

    mixed_building, mixed_id = seed_apartment(conn, "U02")
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'test', 'mixed')",
        (mixed_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U02')",
        "23505",
        (mixed_building,),
    )

    same_building = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Hornicka-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    first_same = conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'H01') RETURNING id",
        (same_building,),
    ).fetchone()[0]
    conn.execute(
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'test', '1275/H01')",
        (first_same,),
    )
    second_same = conn.execute(
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, 'H01')
        RETURNING id
        """,
        (same_building, entrance_id(conn, "1276")),
    ).fetchone()[0]
    if first_same == second_same:
        fail("same unit in two entrances shared apartments.id")
    conn.execute(
        """
        INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by, note)
        VALUES (%s, '1276', 'test', '1276/H01')
        """,
        (second_same,),
    )
    expect_sqlstate(
        conn,
        None,
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, 'H01')
        """,
        "23505",
        (same_building, entrance_id(conn, "1275")),
    )

    soft_building, soft_id = seed_apartment(conn, "U03")
    conn.execute(
        "UPDATE apartments SET deleted_at = now() WHERE id = %s",
        (soft_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U03')",
        "23505",
        (soft_building,),
    )

    api_building, api_unmapped = seed_apartment(conn, "U04")
    expect_sqlstate(
        conn,
        "sjv_api",
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U04')",
        "23505",
        (api_building,),
    )
    with conn.transaction():
        conn.execute("SET LOCAL ROLE sjv_owner")
        created_id = conn.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U05') RETURNING id",
            (api_building,),
        ).fetchone()[0]
        conn.execute(
            "SELECT sjv_map_apartment_entrance(%s, '1275', 'owner', 'one-tx')",
            (created_id,),
        )
    mapped = conn.execute(
        """
        SELECT a.id, a.entrance_id, m.entrance_number
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (created_id,),
    ).fetchone()
    if mapped is None or mapped[0] != created_id or mapped[2] != "1275":
        fail(f"one-transaction create and map left {mapped}")
    expect_sqlstate(
        conn,
        "sjv_api",
        "SELECT sjv_map_apartment_entrance(%s, '1276', 'api', NULL)",
        "42501",
        (api_unmapped,),
    )
    expect_sqlstate(
        conn,
        "sjv_api",
        """
        INSERT INTO apartments (building_id, entrance_id, unit_number)
        VALUES (%s, %s, 'U06')
        """,
        "23514",
        (api_building, entrance_id(conn, "1275")),
        immediate_constraints=True,
    )
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    leftover_api = conn.execute(
        """
        SELECT count(*) FROM apartments
         WHERE building_id = %s AND unit_number = 'U06'
        """,
        (api_building,),
    ).fetchone()[0]
    if leftover_api:
        fail("sjv_api insert with entrance_id and no map left a row")
    with conn.transaction():
        conn.execute("SET LOCAL ROLE sjv_api")
        conn.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U07')",
            (api_building,),
        )
    expect_sqlstate(
        conn,
        "sjv_api",
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'U07')",
        "23505",
        (api_building,),
    )

    user_id = conn.execute(
        """
        INSERT INTO users (email, display_name, password_hash, status)
        VALUES (%s, 'UnitKeep', 'x', 'active')
        RETURNING id
        """,
        (f"keep-{uuid.uuid4().hex[:8]}@sjv.test",),
    ).fetchone()[0]
    meter_a = conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status)
        VALUES (decode(%s, 'hex'), 'cold_water', 'active')
        RETURNING id
        """,
        (uuid.uuid4().hex[:16],),
    ).fetchone()[0]
    meter_b = conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status)
        VALUES (decode(%s, 'hex'), 'cold_water', 'active')
        RETURNING id
        """,
        (uuid.uuid4().hex[:16],),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        )
        VALUES
            (%s, %s, timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s),
            (%s, %s, timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s)
        """,
        (meter_a, first_same, user_id, meter_b, second_same, user_id),
    )
    kept = conn.execute(
        """
        SELECT i.apartment_id, a.unit_number, e.entrance_number
          FROM meter_installations i
          JOIN apartments a ON a.id = i.apartment_id
          JOIN building_entrances e ON e.id = a.entrance_id
         WHERE i.meter_id IN (%s, %s)
         ORDER BY e.entrance_number
        """,
        (meter_a, meter_b),
    ).fetchall()
    if kept != [(first_same, "H01", "1275"), (second_same, "H01", "1276")]:
        fail(f"installations lost apartment identity: {kept}")
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartment_entrance_map SET note = 'nope' WHERE apartment_id = %s",
        "23514",
        (first_same,),
    )
    expect_sqlstate(
        conn,
        None,
        "DELETE FROM apartment_entrance_map WHERE apartment_id = %s",
        "23514",
        (second_same,),
    )
    print("PASS apartment unit uniqueness by entrance")


def unit_lock_key(conn, building_id, unit_number):
    return conn.execute(
        "SELECT sjv_apartments_unit_lock_key(%s, %s)",
        (building_id, unit_number),
    ).fetchone()[0]


def wait_for_advisory_blocked(label, waiter_pid, holder_pid, lock_key):
    deadline = time.monotonic() + LOCK_WAIT_TIMEOUT_S
    last = None
    with psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S) as probe:
        while time.monotonic() < deadline:
            last = probe.execute(
                """
                SELECT
                    a.wait_event_type,
                    %s = ANY(pg_blocking_pids(a.pid)) AS blocked_by_holder,
                    EXISTS (
                        SELECT 1
                          FROM pg_locks waiting
                         WHERE waiting.pid = a.pid
                           AND NOT waiting.granted
                           AND waiting.locktype = 'advisory'
                           AND waiting.objsubid = 1
                           AND ((waiting.classid::bigint << 32) | waiting.objid::bigint)
                               = %s
                    ) AS waiter_advisory_wait,
                    EXISTS (
                        SELECT 1
                          FROM pg_locks held
                         WHERE held.pid = %s
                           AND held.granted
                           AND held.locktype = 'advisory'
                           AND held.objsubid = 1
                           AND ((held.classid::bigint << 32) | held.objid::bigint)
                               = %s
                    ) AS holder_has_advisory
                  FROM pg_stat_activity a
                 WHERE a.pid = %s
                """,
                (holder_pid, lock_key, holder_pid, lock_key, waiter_pid),
            ).fetchone()
            if (
                last is not None
                and last[0] == "Lock"
                and last[1] is True
                and last[2] is True
                and last[3] is True
            ):
                return
            time.sleep(0.05)
    fail(
        f"{label}: waiter pid {waiter_pid} was not blocked by holder pid {holder_pid} "
        f"on advisory lock {lock_key}; last={last}"
    )


def scenario_required_audit_map(conn):
    building_id, bare_id = seed_apartment(conn, "M01")
    bare = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (bare_id,),
    ).fetchone()
    if bare != (None,):
        fail(f"unmapped insert filled entrance_id: {bare}")

    try:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO apartments (building_id, entrance_id, unit_number)
                VALUES (%s, %s, 'M02')
                """,
                (building_id, entrance_id(conn, "1275")),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"insert with entrance_id and no map raised {exc.sqlstate}: {exc}")
    else:
        fail("insert with entrance_id and no map was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")

    with conn.transaction():
        assigned_id = insert_assigned_apartment(
            conn, building_id, "1275", "M03", "owner-map"
        )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    assigned = conn.execute(
        """
        SELECT a.entrance_id, m.entrance_number
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
         WHERE a.id = %s
        """,
        (assigned_id,),
    ).fetchone()
    if assigned != (entrance_id(conn, "1275"), "1275"):
        fail(f"insert with entrance_id and matching map left {assigned}")

    with conn.transaction():
        mapped_id = conn.execute(
            """
            INSERT INTO apartments (building_id, unit_number)
            VALUES (%s, 'M04')
            RETURNING id
            """,
            (building_id,),
        ).fetchone()[0]
        conn.execute(
            "SELECT sjv_map_apartment_entrance(%s, '1276', 'owner-fn', NULL)",
            (mapped_id,),
        )
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    mapped = conn.execute(
        """
        SELECT m.entrance_number
          FROM apartment_entrance_map m
         WHERE m.apartment_id = %s
        """,
        (mapped_id,),
    ).fetchone()
    if mapped != ("1276",):
        fail(f"unmapped insert plus mapping function left {mapped}")

    mismatch_building, mismatch_id = seed_apartment(conn, "M05")
    try:
        with conn.transaction():
            conn.execute(
                """
                INSERT INTO apartments (building_id, entrance_id, unit_number)
                VALUES (%s, %s, 'M06')
                """,
                (mismatch_building, entrance_id(conn, "1275")),
            )
            mismatch_apt = conn.execute(
                """
                SELECT id FROM apartments
                 WHERE building_id = %s AND unit_number = 'M06'
                """,
                (mismatch_building,),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
                VALUES (%s, '1276', 'mismatch')
                """,
                (mismatch_apt,),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"mismatched entrance_number raised {exc.sqlstate}: {exc}")
    else:
        fail("mismatched entrance_number was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")

    _, update_id = seed_apartment(conn, "M07")
    try:
        with conn.transaction():
            conn.execute(
                "UPDATE apartments SET entrance_id = %s WHERE id = %s",
                (entrance_id(conn, "1275"), update_id),
            )
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.Error as exc:
        if exc.sqlstate != "23514":
            fail(f"UPDATE assignment without map raised {exc.sqlstate}: {exc}")
    else:
        fail("UPDATE assignment without map was committed")
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    update_state = conn.execute(
        "SELECT entrance_id FROM apartments WHERE id = %s",
        (update_id,),
    ).fetchone()
    if update_state != (None,):
        fail(f"failed UPDATE assignment left {update_state}")

    expect_sqlstate(
        conn,
        "sjv_api",
        """
        INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
        VALUES (%s, '1275', 'api')
        """,
        "42501",
        (bare_id,),
    )
    expect_sqlstate(
        conn,
        "sjv_api",
        "SELECT sjv_map_apartment_entrance(%s, '1275', 'api', NULL)",
        "42501",
        (bare_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "UPDATE apartment_entrance_map SET note = 'nope' WHERE apartment_id = %s",
        "23514",
        (assigned_id,),
    )
    expect_sqlstate(
        conn,
        None,
        "DELETE FROM apartment_entrance_map WHERE apartment_id = %s",
        "23514",
        (assigned_id,),
    )
    print("PASS required audit map")


def scenario_unit_uniqueness_concurrency(conn):
    unmapped_building = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Conc-unmapped-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    conn.commit()
    unmapped_key = unit_lock_key(conn, unmapped_building, "C01")

    def hold_unmapped(other):
        other.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'C01')",
            (unmapped_building,),
        )

    def wait_unmapped(other):
        other.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'C01')",
            (unmapped_building,),
        )

    # The helper needs the lock key before waiting. Store it on the outcomes dict
    # after setup by wrapping the call.
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    release_holder = threading.Event()
    holder_pid = []
    waiter_pid = []
    outcomes = {}
    errors = []

    def holder_worker():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                hold_unmapped(other)
                holder_ready.set()
                wait_for_event(release_holder, "unmapped lock", "holder was not released")
                other.commit()
                outcomes["holder"] = ("ok", None)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"holder: {exc}")
            outcomes["holder"] = ("fail", getattr(exc, "sqlstate", None))
            holder_ready.set()

    def waiter_worker():
        try:
            wait_for_event(holder_ready, "unmapped lock", "holder did not insert")
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                try:
                    wait_unmapped(other)
                    other.commit()
                    outcomes["waiter"] = ("ok", None)
                except psycopg.Error as exc:
                    other.rollback()
                    outcomes["waiter"] = ("fail", exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"waiter: {exc}")
            outcomes["waiter"] = ("fail", None)
            waiter_ready.set()

    holder = threading.Thread(target=holder_worker, name="unmapped-holder")
    waiter = threading.Thread(target=waiter_worker, name="unmapped-waiter")
    failed = False
    try:
        holder.start()
        wait_for_event(holder_ready, "unmapped lock", "holder did not insert")
        waiter.start()
        wait_for_advisory_blocked(
            "unmapped lock",
            wait_until_pid(waiter_pid, waiter_ready, "unmapped lock"),
            wait_until_pid(holder_pid, holder_ready, "unmapped lock"),
            unmapped_key,
        )
    except BaseException:
        failed = True
        raise
    finally:
        release_holder.set()
        finish_workers(None, (holder, waiter), "unmapped lock", suppress_errors=failed)
    if errors:
        fail("unmapped lock errors: " + "; ".join(errors))
    if outcomes.get("holder") != ("ok", None) or outcomes.get("waiter") != ("fail", "23505"):
        fail(f"unmapped lock race ended as {outcomes}")
    if len(apartment_rows(conn, unmapped_building, "C01")) != 1:
        fail("unmapped lock race left more than one apartment")

    mapped_building = conn.execute(
        "INSERT INTO buildings (name) VALUES (%s) RETURNING id",
        (f"Conc-mapped-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    conn.commit()
    mapped_key = unit_lock_key(conn, mapped_building, "C02")
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    release_holder = threading.Event()
    holder_pid = []
    waiter_pid = []
    outcomes = {}
    errors = []

    def hold_1275(other):
        insert_assigned_apartment(other, mapped_building, "1275", "C02", "hold-1275")

    def wait_1276(other):
        insert_assigned_apartment(other, mapped_building, "1276", "C02", "wait-1276")

    def mapped_holder():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                hold_1275(other)
                holder_ready.set()
                wait_for_event(release_holder, "mapped lock", "holder was not released")
                other.commit()
                outcomes["holder"] = ("ok", None)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"holder: {exc}")
            outcomes["holder"] = ("fail", getattr(exc, "sqlstate", None))
            holder_ready.set()

    def mapped_waiter():
        try:
            wait_for_event(holder_ready, "mapped lock", "holder did not insert")
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                try:
                    wait_1276(other)
                    other.commit()
                    outcomes["waiter"] = ("ok", None)
                except psycopg.Error as exc:
                    other.rollback()
                    outcomes["waiter"] = ("fail", exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"waiter: {exc}")
            outcomes["waiter"] = ("fail", None)
            waiter_ready.set()

    holder = threading.Thread(target=mapped_holder, name="mapped-holder")
    waiter = threading.Thread(target=mapped_waiter, name="mapped-waiter")
    failed = False
    try:
        holder.start()
        wait_for_event(holder_ready, "mapped lock", "holder did not insert")
        waiter.start()
        wait_for_advisory_blocked(
            "mapped lock",
            wait_until_pid(waiter_pid, waiter_ready, "mapped lock"),
            wait_until_pid(holder_pid, holder_ready, "mapped lock"),
            mapped_key,
        )
    except BaseException:
        failed = True
        raise
    finally:
        release_holder.set()
        finish_workers(None, (holder, waiter), "mapped lock", suppress_errors=failed)
    if errors:
        fail("mapped lock errors: " + "; ".join(errors))
    if outcomes.get("holder") != ("ok", None) or outcomes.get("waiter") != ("ok", None):
        fail(f"mapped different-entrance race ended as {outcomes}")
    mapped_rows = apartment_rows(conn, mapped_building, "C02")
    mapped_maps = conn.execute(
        """
        SELECT e.entrance_number
          FROM apartments a
          JOIN apartment_entrance_map m ON m.apartment_id = a.id
          JOIN building_entrances e ON e.id = a.entrance_id
         WHERE a.building_id = %s AND a.unit_number = 'C02'
         ORDER BY e.entrance_number
        """,
        (mapped_building,),
    ).fetchall()
    if (
        len(mapped_rows) != 2
        or mapped_rows[0][0] == mapped_rows[1][0]
        or mapped_maps != [("1275",), ("1276",)]
    ):
        fail(f"mapped different-entrance race left apartments={mapped_rows} maps={mapped_maps}")

    race_building, race_id = seed_apartment(conn, "C03")
    conn.commit()
    race_key = unit_lock_key(conn, race_building, "C03")
    holder_ready = threading.Event()
    waiter_ready = threading.Event()
    release_holder = threading.Event()
    holder_pid = []
    waiter_pid = []
    outcomes = {}
    errors = []

    def hold_map(other):
        other.execute(
            "SELECT sjv_map_apartment_entrance(%s, '1275', 'concurrent', NULL)",
            (race_id,),
        )

    def wait_colliding(other):
        other.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, 'C03')",
            (race_building,),
        )

    def map_holder():
        try:
            with connect_worker() as other:
                prepare_worker(other)
                holder_pid.append(other.info.backend_pid)
                hold_map(other)
                holder_ready.set()
                wait_for_event(release_holder, "map lock", "holder was not released")
                other.commit()
                outcomes["holder"] = ("ok", None)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"holder: {exc}")
            outcomes["holder"] = ("fail", getattr(exc, "sqlstate", None))
            holder_ready.set()

    def map_waiter():
        try:
            wait_for_event(holder_ready, "map lock", "mapping did not take the lock")
            with connect_worker() as other:
                prepare_worker(other)
                waiter_pid.append(other.info.backend_pid)
                waiter_ready.set()
                try:
                    wait_colliding(other)
                    other.commit()
                    outcomes["waiter"] = ("ok", None)
                except psycopg.Error as exc:
                    other.rollback()
                    outcomes["waiter"] = ("fail", exc.sqlstate)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"waiter: {exc}")
            outcomes["waiter"] = ("fail", None)
            waiter_ready.set()

    holder = threading.Thread(target=map_holder, name="map-holder")
    waiter = threading.Thread(target=map_waiter, name="map-waiter")
    failed = False
    try:
        holder.start()
        wait_for_event(holder_ready, "map lock", "mapping did not take the lock")
        waiter.start()
        wait_for_advisory_blocked(
            "map lock",
            wait_until_pid(waiter_pid, waiter_ready, "map lock"),
            wait_until_pid(holder_pid, holder_ready, "map lock"),
            race_key,
        )
    except BaseException:
        failed = True
        raise
    finally:
        release_holder.set()
        finish_workers(None, (holder, waiter), "map lock", suppress_errors=failed)
    if errors:
        fail("map lock errors: " + "; ".join(errors))
    if outcomes.get("holder") != ("ok", None) or outcomes.get("waiter") != ("fail", "23505"):
        fail(f"map versus unmapped insert ended as {outcomes}")
    race_rows = apartment_rows(conn, race_building, "C03")
    if len(race_rows) != 1 or race_rows[0][0] != race_id or race_rows[0][1] is None:
        fail(f"map versus unmapped insert left {race_rows}")
    map_row = conn.execute(
        "SELECT entrance_number FROM apartment_entrance_map WHERE apartment_id = %s",
        (race_id,),
    ).fetchone()
    if map_row != ("1275",):
        fail(f"map versus unmapped insert map row is {map_row}")
    print("PASS apartment unit uniqueness concurrency")


def main():
    with psycopg.connect(URL, connect_timeout=CONNECT_TIMEOUT_S) as conn:
        scenario_structure(conn)
        scenario_functions(conn)
        scenario_uniques(conn)
        scenario_prep_model(conn)
        scenario_mapping(conn)
        scenario_deferred_and_future_insert(conn)
        scenario_entrance_soft_delete(conn)
        scenario_direct_entrance_update(conn)
        scenario_grants(conn)
        conn.commit()
        scenario_concurrent_mapping(conn)
        scenario_opposite_apartment_mapping(conn)
        scenario_opposite_entrance_lock_order(conn)
        scenario_apartment_identity_vs_entrance_rename(conn)
        scenario_lock_order(conn)
        scenario_entrance_lock_order(conn)
        scenario_entrance_soft_delete_concurrency(conn)
        scenario_unit_number_concurrency(conn)
        scenario_apartment_move_concurrency(conn)
        scenario_required_audit_map(conn)
        scenario_unit_uniqueness_by_entrance(conn)
        conn.commit()
        scenario_unit_uniqueness_concurrency(conn)
        print("PASS building_entrances_migration_tests")


if __name__ == "__main__":
    main()
