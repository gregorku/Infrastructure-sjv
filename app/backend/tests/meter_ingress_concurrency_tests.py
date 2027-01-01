"""PostgreSQL: concurrent replacement vs ingress FOR SHARE (two connections)."""

from __future__ import annotations

import threading
import time

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.meter_ingress_filter import (
    IngressDecision,
    lookup_meter_for_ingress,
    lookup_meter_for_ingress_for_share,
)

URL = isolated_schema_url(("sjv_t_ing_conc", "sjv_t_ing_conc_r"))
HEAD = "0043_decode_d5_allowlist"
OLD_ID = "aa110001"
NEW_ID = "bb220002"
MANUF = "TST"


def fail(message):
    raise SystemExit(message)


def seed(conn):
    conn.execute(
        "INSERT INTO users (email, display_name, password_hash, status) "
        "VALUES ('conc@sjv.test', 'Conc', 'x', 'active')"
    )
    user_id = conn.execute(
        "SELECT id FROM users WHERE email = 'conc@sjv.test'"
    ).fetchone()[0]
    conn.execute("INSERT INTO buildings (name) VALUES ('Conc-B')")
    building_id = conn.execute(
        "SELECT id FROM buildings WHERE name = 'Conc-B'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
        (building_id,),
    )
    apartment_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s",
        (building_id,),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
        VALUES
          (decode('c100000000000001', 'hex'), 'cold_water', 'active', %s, 'TST'),
          (decode('c100000000000002', 'hex'), 'cold_water', 'active', %s, 'TST')
        """,
        (OLD_ID, NEW_ID),
    )
    old_meter = conn.execute(
        "SELECT id FROM meters WHERE wmbus_id = %s", (OLD_ID,)
    ).fetchone()[0]
    new_meter = conn.execute(
        "SELECT id FROM meters WHERE wmbus_id = %s", (NEW_ID,)
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        )
        VALUES (%s, %s, timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s)
        """,
        (old_meter, apartment_id, user_id),
    )
    # Persist a reading on A — history must survive replacement.
    radio = conn.execute(
        "INSERT INTO source_streams (code, kind) VALUES ('radio-conc', 'radio') RETURNING id"
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO meter_readings (
            meter_id, source_stream_id, source_key, source_kind,
            reading_kind, quality, primary_value, measured_at
        )
        VALUES (
            %s, %s, 'conc-a-1', 'radio', 'cumulative', 'valid', 42,
            timestamptz '2026-02-01 10:00:00+01'
        )
        """,
        (old_meter, radio),
    )
    conn.commit()
    old_inst = conn.execute(
        "SELECT id FROM meter_installations WHERE meter_id = %s AND removed_at IS NULL",
        (old_meter,),
    ).fetchone()[0]
    return {
        "user_id": user_id,
        "apartment_id": apartment_id,
        "old_meter": old_meter,
        "new_meter": new_meter,
        "old_inst": old_inst,
    }


def test_t1_holds_share_blocks_replacement_then_a_rejected_b_allowed(ids):
    """T1: FOR SHARE (telegram path). T2: replacement must wait, then A out / B in."""

    t1_locked = threading.Event()
    t1_release = threading.Event()
    t2_entered_update = threading.Event()
    errors: list[str] = []
    timing: dict[str, float] = {}

    def t1_worker():
        try:
            with psycopg.connect(URL, autocommit=True) as c1:
                c1.execute("BEGIN")
                verdict = lookup_meter_for_ingress_for_share(c1, MANUF, OLD_ID)
                if not verdict.allowed:
                    errors.append(f"T1 expected ALLOW before replace, got {verdict}")
                    t1_locked.set()
                    return
                t1_locked.set()
                if not t1_release.wait(timeout=15):
                    errors.append("T1 timed out waiting for release signal")
                c1.execute("COMMIT")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"T1: {exc}")
            t1_locked.set()

    def t2_worker():
        try:
            if not t1_locked.wait(timeout=10):
                errors.append("T2: T1 never locked")
                return
            with psycopg.connect(URL, autocommit=True) as c2:
                c2.execute("BEGIN")
                t0 = time.monotonic()
                t2_entered_update.set()
                # Conflicts with FOR SHARE on the open installation row.
                c2.execute(
                    """
                    UPDATE meter_installations
                       SET removed_at = timestamptz '2026-06-01 12:00:00+02',
                           final_value = 42
                     WHERE id = %s
                    """,
                    (ids["old_inst"],),
                )
                waited = time.monotonic() - t0
                timing["t2_update_wait_s"] = waited
                new_inst = c2.execute(
                    """
                    INSERT INTO meter_installations (
                        meter_id, apartment_id, installed_at, initial_value, reason, created_by
                    )
                    VALUES (
                        %s, %s, timestamptz '2026-06-01 12:00:00+02', 0, 'vymena', %s
                    )
                    RETURNING id
                    """,
                    (ids["new_meter"], ids["apartment_id"], ids["user_id"]),
                ).fetchone()[0]
                c2.execute(
                    """
                    INSERT INTO meter_replacement_events (
                        performed_at, performed_by, reason,
                        old_installation_id, new_installation_id, created_by
                    )
                    VALUES (
                        timestamptz '2026-06-01 12:00:00+02', 'Servis', 'vymena',
                        %s, %s, %s
                    )
                    """,
                    (ids["old_inst"], new_inst, ids["user_id"]),
                )
                c2.execute("COMMIT")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"T2: {exc}")

    th1 = threading.Thread(target=t1_worker, name="ingress-T1")
    th2 = threading.Thread(target=t2_worker, name="replace-T2")
    th1.start()
    if not t1_locked.wait(timeout=10):
        fail("T1 did not acquire FOR SHARE")
    th2.start()
    if not t2_entered_update.wait(timeout=10):
        fail("T2 never reached UPDATE")
    # Confirm T2 is waiting on a lock while T1 still holds FOR SHARE.
    blocked = False
    with psycopg.connect(URL) as probe:
        for _ in range(50):
            waiting = probe.execute(
                """
                SELECT count(*) FROM pg_locks
                 WHERE NOT granted AND relation = 'meter_installations'::regclass
                """
            ).fetchone()[0]
            if waiting >= 1:
                blocked = True
                break
            time.sleep(0.05)
    if not blocked:
        # Still require measurable wait after we hold ≥250ms before release.
        time.sleep(0.25)
    else:
        time.sleep(0.25)
    t1_release.set()
    th1.join(timeout=20)
    th2.join(timeout=20)
    if th1.is_alive() or th2.is_alive():
        fail("threads did not finish")
    if errors:
        fail("; ".join(errors))

    wait_s = timing.get("t2_update_wait_s", 0.0)
    # With a held FOR SHARE, UPDATE should have blocked ≥ ~200ms (our sleep before release).
    if wait_s < 0.15:
        fail(
            f"T2 UPDATE did not appear blocked by T1 FOR SHARE "
            f"(waited only {wait_s:.3f}s)"
        )
    print(f"PASS T2 blocked on T1 FOR SHARE ({wait_s:.3f}s)")

    with psycopg.connect(URL) as conn:
        old_v = lookup_meter_for_ingress(conn, MANUF, OLD_ID)
        new_v = lookup_meter_for_ingress(conn, MANUF, NEW_ID)
        if old_v.decision != IngressDecision.REJECT_NOT_CURRENT:
            fail(f"after replace A must be NOT_CURRENT: {old_v}")
        if not new_v.allowed:
            fail(f"after replace B must ALLOW: {new_v}")
        hist = conn.execute(
            "SELECT count(*) FROM meter_readings WHERE meter_id = %s",
            (ids["old_meter"],),
        ).fetchone()[0]
        if hist != 1:
            fail("history reading on A must remain")
        meters_a = conn.execute(
            "SELECT count(*) FROM meters WHERE id = %s", (ids["old_meter"],)
        ).fetchone()[0]
        if meters_a != 1:
            fail("meter A row must remain")
    print("PASS after T2: A rejected, B allowed, A history kept")


def test_post_replace_locked_lookup_rejects_a(ids):
    with psycopg.connect(URL) as conn:
        with conn.transaction():
            if (
                lookup_meter_for_ingress_for_share(conn, MANUF, OLD_ID).decision
                != IngressDecision.REJECT_NOT_CURRENT
            ):
                fail("locked lookup after replace must reject A")
            if not lookup_meter_for_ingress_for_share(conn, MANUF, NEW_ID).allowed:
                fail("locked lookup after replace must allow B")
    print("PASS post-replace FOR SHARE classification")


def main():
    with psycopg.connect(URL) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        ids = seed(conn)

    test_t1_holds_share_blocks_replacement_then_a_rejected_b_allowed(ids)
    test_post_replace_locked_lookup_rejects_a(ids)
    print("PASS meter_ingress_concurrency_tests")


if __name__ == "__main__":
    main()
