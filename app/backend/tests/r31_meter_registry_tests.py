"""Isolated checks for R31 buildings/apartments/installations/replacements/registry."""

import threading
import time

import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv_t_r31", "sjv_t_r31_r"))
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


def seed_base(conn):
    conn.execute(
        "INSERT INTO users (email, display_name, password_hash, status) "
        "VALUES ('admin@sjv.test', 'Admin', 'x', 'active')"
    )
    user_id = conn.execute(
        "SELECT id FROM users WHERE email = 'admin@sjv.test'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO buildings (name, street, city, postal_code) "
        "VALUES ('SJV', 'Test 1', 'Praha', '10000')"
    )
    building_id = conn.execute("SELECT id FROM buildings WHERE name = 'SJV'").fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor) VALUES (%s, '1', 1)",
        (building_id,),
    )
    apartment_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '1'",
        (building_id,),
    ).fetchone()[0]
    nameplate = conn.execute(
        "SELECT id FROM source_streams WHERE code = 'nameplate'"
    ).fetchone()
    if nameplate is None:
        fail("nameplate source_stream missing")
    nameplate_id = nameplate[0]
    radio = conn.execute(
        "INSERT INTO source_streams (code, kind) VALUES ('radio-r31', 'radio') RETURNING id"
    ).fetchone()[0]
    return {
        "user_id": user_id,
        "building_id": building_id,
        "apartment_id": apartment_id,
        "nameplate_id": nameplate_id,
        "radio_id": radio,
    }


def insert_meter(conn, key_hex, medium="cold_water", wmbus_id=None, aes=None, model=None):
    conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, model)
        VALUES (decode(%s, 'hex'), %s, 'active', %s, %s)
        """,
        (key_hex, medium, wmbus_id, model),
    )
    meter_id = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode(%s, 'hex')",
        (key_hex,),
    ).fetchone()[0]
    if aes is not None:
        conn.execute(
            """
            INSERT INTO meter_aes_keys (
                meter_id, aes_key_enc, validity_certainty, validity_origin
            )
            VALUES (%s, %s, 'undocumented', 'migrated')
            """,
            (meter_id, aes),
        )
    return meter_id


def insert_reading(conn, meter_id, stream_id, source_key, value=10.0):
    conn.execute(
        """
        INSERT INTO meter_readings (
            meter_id, source_stream_id, source_key, source_kind,
            reading_kind, quality, primary_value, measured_at
        )
        VALUES (
            %s, %s, %s, 'radio', 'cumulative', 'valid', %s,
            timestamptz '2026-11-01 10:00:00+01'
        )
        """,
        (meter_id, stream_id, source_key, value),
    )
    return conn.execute(
        "SELECT id FROM meter_readings WHERE source_key = %s",
        (source_key,),
    ).fetchone()[0]


def main():
    with psycopg.connect(URL) as conn:
        conn.execute("SELECT 1")
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        print(f"PASS alembic head {HEAD}")

        base = seed_base(conn)
        conn.commit()

        # Duplicate unmapped apartment unit in one building rejected.
        expect_sqlstate(
            conn,
            None,
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
            "23505",
            (base["building_id"],),
        )
        print("PASS duplicate unmapped apartment unit rejected")

        first_same = conn.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '01') RETURNING id",
            (base["building_id"],),
        ).fetchone()[0]
        conn.execute(
            "SELECT sjv_map_apartment_entrance(%s, '1275', 'r31', NULL)",
            (first_same,),
        )
        entrance_1276 = conn.execute(
            "SELECT id FROM building_entrances WHERE entrance_number = '1276'"
        ).fetchone()[0]
        second_same = conn.execute(
            """
            INSERT INTO apartments (building_id, entrance_id, unit_number)
            VALUES (%s, %s, '01')
            RETURNING id
            """,
            (base["building_id"], entrance_1276),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO apartment_entrance_map (apartment_id, entrance_number, mapped_by)
            VALUES (%s, '1276', 'r31')
            """,
            (second_same,),
        )
        if first_same == second_same:
            fail("same unit in two entrances shared apartments.id")
        print("PASS same unit_number allowed in different entrances")

        meter_a = insert_meter(conn, "aa00000000000001", wmbus_id="04806798")
        conn.execute(
            "INSERT INTO meter_external_ids (meter_id, source_stream_id, external_id) "
            "VALUES (%s, %s, 'SN-WATER-001')",
            (meter_a, base["nameplate_id"]),
        )
        conn.commit()
        print("PASS meter without AES key")

        # Duplicate nameplate serial
        meter_b = insert_meter(conn, "aa00000000000002")
        expect_sqlstate(
            conn,
            None,
            "INSERT INTO meter_external_ids (meter_id, source_stream_id, external_id) "
            "VALUES (%s, %s, 'SN-WATER-001')",
            "23505",
            (meter_b, base["nameplate_id"]),
        )
        print("PASS duplicate nameplate serial rejected")

        # Duplicate non-NULL wmbus_id (no separate verified-state column)
        idx = conn.execute(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = 'meters'
              AND indexname = 'uq_meters_wmbus_id'
            """
        ).fetchone()
        if idx is None:
            fail("uq_meters_wmbus_id missing")
        if "wmbus_id IS NOT NULL" not in idx[1]:
            fail(f"uq_meters_wmbus_id predicate unexpected: {idx[1]}")
        legacy = conn.execute(
            """
            SELECT 1 FROM pg_indexes
            WHERE schemaname = 'public' AND indexname = 'uq_meters_wmbus_id_verified'
            """
        ).fetchone()
        if legacy is not None:
            fail("legacy uq_meters_wmbus_id_verified must be renamed away")
        print("PASS uq_meters_wmbus_id present (no verified-state column)")

        expect_sqlstate(
            conn,
            None,
            "INSERT INTO meters (meter_key, medium, status, wmbus_id) "
            "VALUES (decode('aa00000000000003', 'hex'), 'cold_water', 'active', '04806798')",
            "23505",
        )
        print("PASS duplicate non-NULL wmbus_id rejected")

        # Ingest role cannot auto-register meters or external IDs
        expect_sqlstate(
            conn,
            "sjv_collector",
            "INSERT INTO meters (meter_key, medium, status, wmbus_id) "
            "VALUES (decode('aa00000000000099', 'hex'), 'cold_water', 'active', '99aabbcc')",
            "42501",
        )
        expect_sqlstate(
            conn,
            "sjv_collector",
            "INSERT INTO meter_external_ids (meter_id, source_stream_id, external_id) "
            "VALUES (%s, %s, 'AUTO-SN')",
            "42501",
            (meter_a, base["nameplate_id"]),
        )
        print("PASS sjv_collector cannot INSERT meters or meter_external_ids")

        # Heat meter without AES + reading (ingest projection path)
        heat = insert_meter(conn, "bb00000000000001", medium="heat")
        reading_old = insert_reading(conn, heat, base["radio_id"], "r31:heat-1", 100.0)
        conn.commit()
        if conn.execute(
            "SELECT count(*) FROM meter_aes_keys WHERE meter_id = %s", (heat,)
        ).fetchone()[0] != 0:
            fail("heat meter should have no AES key version")
        print("PASS heat meter without AES and reading stored")

        # Installations overlap rejected
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, location, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, 'koupelna',
                timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s
            )
            """,
            (meter_a, base["apartment_id"], base["user_id"]),
        )
        conn.commit()
        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, location, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, 'kuchyne',
                timestamptz '2026-06-01 00:00:00+01', 0, 'overlap', %s
            )
            """,
            "23P01",
            (meter_a, base["apartment_id"], base["user_id"]),
        )
        print("PASS overlapping installations rejected")

        # Valid replacement in one transaction
        meter_new = insert_meter(conn, "cc00000000000001", wmbus_id="11223344", model="V200")
        conn.execute(
            "INSERT INTO meter_external_ids (meter_id, source_stream_id, external_id) "
            "VALUES (%s, %s, 'SN-WATER-002')",
            (meter_new, base["nameplate_id"]),
        )
        # Give old meter a fake aes blob distinct from NULL
        fake_aes = bytes([1]) + bytes(12) + bytes(16) + bytes(16)
        conn.execute(
            """
            INSERT INTO meter_aes_keys (
                meter_id, aes_key_enc, validity_certainty, validity_origin
            )
            VALUES (%s, %s, 'undocumented', 'migrated')
            """,
            (meter_a, fake_aes),
        )
        old_inst = conn.execute(
            "SELECT id FROM meter_installations WHERE meter_id = %s AND removed_at IS NULL",
            (meter_a,),
        ).fetchone()[0]
        reading_a = insert_reading(conn, meter_a, base["radio_id"], "r31:water-old", 55.5)
        conn.commit()

        performed = "2026-12-01 12:00:00+01"
        try:
            with conn.transaction():
                conn.execute(
                    """
                    UPDATE meter_installations
                       SET removed_at = %s::timestamptz,
                           final_value = 55.5
                     WHERE id = %s
                    """,
                    (performed, old_inst),
                )
                new_inst = conn.execute(
                    """
                    INSERT INTO meter_installations (
                        meter_id, apartment_id, location, installed_at,
                        initial_value, reason, seal_number, created_by
                    )
                    VALUES (
                        %s, %s, 'koupelna', %s::timestamptz,
                        0, 'vymena-vadne', 'SEAL-2', %s
                    )
                    RETURNING id
                    """,
                    (meter_new, base["apartment_id"], performed, base["user_id"]),
                ).fetchone()[0]
                conn.execute(
                    """
                    INSERT INTO meter_replacement_events (
                        performed_at, performed_by, reason,
                        old_installation_id, new_installation_id, created_by
                    )
                    VALUES (
                        %s::timestamptz, 'Servis XY', 'vymena-vadne',
                        %s, %s, %s
                    )
                    """,
                    (performed, old_inst, new_inst, base["user_id"]),
                )
        except psycopg.Error as exc:
            fail(f"valid replacement failed: {exc}")
        conn.commit()
        print("PASS replacement in one transaction")

        # Old meter and readings remain; AES not transferred
        if conn.execute("SELECT count(*) FROM meters WHERE id = %s", (meter_a,)).fetchone()[0] != 1:
            fail("old meter missing")
        if conn.execute(
            "SELECT count(*) FROM meter_readings WHERE id = %s AND meter_id = %s",
            (reading_a, meter_a),
        ).fetchone()[0] != 1:
            fail("old reading missing or remapped")
        old_aes = conn.execute(
            "SELECT aes_key_enc FROM meter_aes_keys WHERE meter_id = %s AND valid_to IS NULL",
            (meter_a,),
        ).fetchone()
        new_aes = conn.execute(
            "SELECT aes_key_enc FROM meter_aes_keys WHERE meter_id = %s AND valid_to IS NULL",
            (meter_new,),
        ).fetchone()
        old_aes = None if old_aes is None else old_aes[0]
        new_aes = None if new_aes is None else new_aes[0]
        if old_aes != fake_aes:
            fail("old meter AES changed")
        if new_aes is not None:
            fail("new meter unexpectedly received AES")
        reading_new = insert_reading(conn, meter_new, base["radio_id"], "r31:water-new", 1.0)
        conn.commit()
        if conn.execute(
            "SELECT meter_id FROM meter_readings WHERE id = %s", (reading_new,)
        ).fetchone()[0] != meter_new:
            fail("new reading not under new meter_id")
        print("PASS history preserved; AES not transferred; new readings on new meter")

        # Invalid replacement leaves no partial write.
        # Deferred constraint triggers fire only on real COMMIT (not savepoints).
        triggers = conn.execute(
            """
            SELECT t.tgname, t.tgdeferrable, t.tginitdeferred
            FROM pg_trigger AS t
            JOIN pg_class AS c ON c.oid = t.tgrelid
            WHERE c.relname IN ('meter_replacement_events', 'meter_installations')
              AND t.tgname LIKE 'trg_meter_%replacement%'
            ORDER BY t.tgname
            """
        ).fetchall()
        if len(triggers) < 2:
            fail(f"replacement integrity triggers missing: {triggers}")
        print("PASS replacement integrity triggers present")

        meter_c = insert_meter(conn, "dd00000000000001")
        meter_d = insert_meter(conn, "dd00000000000002")
        conn.commit()
        before_inst = conn.execute("SELECT count(*) FROM meter_installations").fetchone()[0]
        before_ev = conn.execute("SELECT count(*) FROM meter_replacement_events").fetchone()[0]
        try:
            inst_c = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (
                    %s, %s, timestamptz '2026-02-01 00:00:00+01', 0, 'tmp', %s
                )
                RETURNING id
                """,
                (meter_c, base["apartment_id"], base["user_id"]),
            ).fetchone()[0]
            conn.execute(
                """
                UPDATE meter_installations
                   SET removed_at = timestamptz '2026-03-01 00:00:00+01',
                       final_value = 1
                 WHERE id = %s
                """,
                (inst_c,),
            )
            inst_d = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (
                    %s, %s, timestamptz '2026-03-01 00:00:00+01', 0, 'other-reason', %s
                )
                RETURNING id
                """,
                (meter_d, base["apartment_id"], base["user_id"]),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO meter_replacement_events (
                    performed_at, performed_by, reason,
                    old_installation_id, new_installation_id, created_by
                )
                VALUES (
                    timestamptz '2026-03-01 00:00:00+01', 'X', 'vymena-vadne',
                    %s, %s, %s
                )
                """,
                (inst_c, inst_d, base["user_id"]),
            )
            conn.commit()
        except psycopg.Error as exc:
            conn.rollback()
            if exc.sqlstate not in ("23514", "23P01", "P0001", "23503"):
                # check_violation / exclusion / raise_exception / fk
                fail(f"invalid replacement rejected with unexpected sqlstate {exc.sqlstate}: {exc}")
        else:
            fail("invalid replacement was committed")
        after_inst = conn.execute("SELECT count(*) FROM meter_installations").fetchone()[0]
        after_ev = conn.execute("SELECT count(*) FROM meter_replacement_events").fetchone()[0]
        if after_inst != before_inst or after_ev != before_ev:
            fail("invalid replacement left partial rows")
        print("PASS invalid replacement rolled back with no partial write")

        # sjv_api cannot DELETE installations
        expect_sqlstate(
            conn,
            "sjv_api",
            "DELETE FROM meter_installations WHERE id = %s",
            "42501",
            (old_inst,),
        )
        expect_sqlstate(
            conn,
            "sjv_api",
            "DELETE FROM meter_replacement_events",
            "42501",
        )
        print("PASS sjv_api has no DELETE on installations/replacements")

        # Verification meter_id immutable
        ver_id = conn.execute(
            """
            INSERT INTO meter_verifications (
                meter_id, verification_type, performed_at, result, provider, created_by
            )
            VALUES (%s, 'verification', date '2026-01-01', 'passed', 'Lab', %s)
            RETURNING id
            """,
            (meter_a, base["user_id"]),
        ).fetchone()[0]
        conn.commit()
        expect_sqlstate(
            conn,
            None,
            "UPDATE meter_verifications SET meter_id = %s WHERE id = %s",
            "23514",
            (meter_new, ver_id),
        )
        print("PASS meter_verifications.meter_id immutable")

        nullable = conn.execute(
            """
            SELECT is_nullable
              FROM information_schema.columns
             WHERE table_schema = 'public'
               AND table_name = 'meter_installations'
               AND column_name = 'initial_value'
            """
        ).fetchone()
        if nullable != ("YES",):
            fail(f"meter_installations.initial_value is not nullable: {nullable}")
        print("PASS meter_installations.initial_value is nullable")

        meter_null = insert_meter(conn, "ee00000000000001", wmbus_id="55667788")
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2018-01-01 00:00:00+01', NULL, 'historical', %s
            )
            """,
            (meter_null, base["apartment_id"], base["user_id"]),
        )
        conn.commit()
        stored_null = conn.execute(
            """
            SELECT initial_value, installed_at
              FROM meter_installations
             WHERE meter_id = %s
            """,
            (meter_null,),
        ).fetchone()
        if stored_null is None or stored_null[0] is not None:
            fail("SQL first installation did not keep NULL initial_value")
        print("PASS SQL first installation accepts NULL initial_value")

        meter_zero = insert_meter(conn, "ee00000000000002", wmbus_id="55667789")
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2023-01-01 00:00:00+01', 0, 'historical-zero', %s
            )
            """,
            (meter_zero, base["apartment_id"], base["user_id"]),
        )
        conn.commit()
        stored_zero = conn.execute(
            "SELECT initial_value FROM meter_installations WHERE meter_id = %s",
            (meter_zero,),
        ).fetchone()
        if stored_zero is None or stored_zero[0] != 0:
            fail("SQL first installation did not keep initial_value=0")
        print("PASS SQL first installation accepts initial_value=0")

        conn.execute(
            """
            UPDATE meter_installations
               SET removed_at = timestamptz '2026-01-15 00:00:00+01',
                   final_value = 3
             WHERE meter_id = %s
            """,
            (meter_null,),
        )
        conn.commit()
        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2026-02-01 00:00:00+01', NULL, 'second-null', %s
            )
            """,
            "23514",
            (meter_null, base["apartment_id"], base["user_id"]),
        )
        print("PASS SQL second installation with NULL initial_value rejected")

        apartment_b = conn.execute(
            """
            INSERT INTO apartments (building_id, unit_number, floor)
            VALUES (%s, '2', 1)
            RETURNING id
            """,
            (base["building_id"],),
        ).fetchone()[0]
        conn.commit()

        meter_conc = insert_meter(conn, "ee00000000000007", wmbus_id="5566778e")
        conn.commit()
        conc_ok = []
        conc_err = []
        conc_barrier = threading.Barrier(2)

        def concurrent_sql_first_null(apartment_id):
            try:
                with psycopg.connect(URL, autocommit=False) as other:
                    conc_barrier.wait(timeout=10)
                    other.execute(
                        """
                        INSERT INTO meter_installations (
                            meter_id, apartment_id, installed_at, initial_value, reason, created_by
                        )
                        VALUES (
                            %s, %s, timestamptz '2018-01-01 00:00:00+01', NULL, 'concurrent-null', %s
                        )
                        """,
                        (meter_conc, apartment_id, base["user_id"]),
                    )
                    other.commit()
                    conc_ok.append(True)
            except Exception as exc:
                conc_err.append(exc)

        conc_threads = [
            threading.Thread(
                target=concurrent_sql_first_null,
                args=(apartment_id,),
            )
            for apartment_id in (base["apartment_id"], apartment_b)
        ]
        for thread in conc_threads:
            thread.start()
        for thread in conc_threads:
            thread.join(timeout=20)
        conc_rows = conn.execute(
            """
            SELECT count(*), count(*) FILTER (WHERE initial_value IS NULL)
              FROM meter_installations
             WHERE meter_id = %s
            """,
            (meter_conc,),
        ).fetchone()
        if len(conc_ok) != 1 or len(conc_err) != 1:
            fail(
                "concurrent SQL first NULL installations were not serialized: "
                f"ok={len(conc_ok)} err={len(conc_err)}"
            )
        if conc_rows != (1, 1):
            fail(f"concurrent SQL first NULL installations left unexpected rows: {conc_rows}")
        if conc_rows[1] > 1:
            fail("concurrent SQL first NULL installations created more than one NULL row")
        print("PASS concurrent SQL NULL installations cannot bypass the first-install rule")

        meter_mix = insert_meter(conn, "ee00000000000008", wmbus_id="5566778f")
        conn.commit()
        holder = psycopg.connect(URL, autocommit=False)
        holder.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2024-01-01 00:00:00+01', 12, 'first-numeric', %s
            )
            """,
            (meter_mix, base["apartment_id"], base["user_id"]),
        )
        holder_pid = holder.info.backend_pid
        held_numeric = holder.execute(
            """
            SELECT initial_value
              FROM meter_installations
             WHERE meter_id = %s
            """,
            (meter_mix,),
        ).fetchone()
        if held_numeric != (12,):
            holder.rollback()
            holder.close()
            fail(f"open numeric first installation was not visible in its own transaction: {held_numeric}")
        mix_result = {}
        racer_pid = []
        racer_ready = threading.Event()

        def concurrent_sql_null_after_numeric():
            try:
                with psycopg.connect(
                    URL,
                    autocommit=False,
                    application_name="sjv_null_after_numeric",
                ) as racer:
                    racer_pid.append(racer.info.backend_pid)
                    racer_ready.set()
                    racer.execute(
                        """
                        INSERT INTO meter_installations (
                            meter_id, apartment_id, installed_at, initial_value, reason, created_by
                        )
                        VALUES (
                            %s, %s, timestamptz '2024-01-01 00:00:00+01', NULL, 'first-null-race', %s
                        )
                        """,
                        (meter_mix, apartment_b, base["user_id"]),
                    )
                    racer.commit()
                    mix_result["ok"] = True
            except psycopg.Error as exc:
                mix_result["sqlstate"] = exc.sqlstate
                mix_result["error"] = exc
            except Exception as exc:
                mix_result["error"] = exc
            finally:
                racer_ready.set()

        mix_thread = threading.Thread(target=concurrent_sql_null_after_numeric)
        mix_thread.start()
        if not racer_ready.wait(timeout=10) or not racer_pid:
            holder.rollback()
            holder.close()
            mix_thread.join(timeout=5)
            fail(f"NULL insert backend pid was not reported: {mix_result}")
        mix_blocked = False
        last_activity = None
        mix_deadline = time.monotonic() + 10
        with psycopg.connect(URL, autocommit=True) as probe:
            holder_activity = probe.execute(
                """
                SELECT state, xact_start IS NOT NULL
                  FROM pg_stat_activity
                 WHERE pid = %s
                """,
                (holder_pid,),
            ).fetchone()
            if holder_activity != ("idle in transaction", True):
                holder.rollback()
                holder.close()
                mix_thread.join(timeout=5)
                fail(
                    "numeric first installation did not keep its transaction open: "
                    f"{holder_activity}"
                )
            while time.monotonic() < mix_deadline:
                if "ok" in mix_result or "sqlstate" in mix_result or "error" in mix_result:
                    break
                last_activity = probe.execute(
                    """
                    SELECT state, wait_event_type, wait_event, pg_blocking_pids(pid)
                      FROM pg_stat_activity
                     WHERE pid = %s
                    """,
                    (racer_pid[0],),
                ).fetchone()
                if (
                    last_activity is not None
                    and last_activity[1] == "Lock"
                    and holder_pid in (last_activity[3] or [])
                ):
                    mix_blocked = True
                    break
                time.sleep(0.05)
        if mix_result.get("ok"):
            holder.rollback()
            holder.close()
            mix_thread.join(timeout=5)
            fail("NULL insert succeeded while the numeric first installation was still uncommitted")
        if "sqlstate" in mix_result or "error" in mix_result:
            holder.rollback()
            holder.close()
            mix_thread.join(timeout=5)
            fail(
                "NULL insert finished before the numeric first installation committed: "
                f"{mix_result}"
            )
        if not mix_blocked:
            holder.rollback()
            holder.close()
            mix_thread.join(timeout=5)
            fail(
                "NULL insert did not wait on the open numeric first installation: "
                f"result={mix_result} activity={last_activity}"
            )
        holder.commit()
        holder.close()
        mix_thread.join(timeout=10)
        if mix_thread.is_alive():
            fail("NULL insert after numeric first installation did not finish")
        if mix_result.get("sqlstate") != "23514":
            fail(
                "NULL insert after committed numeric first installation raised "
                f"{mix_result.get('sqlstate')}, expected 23514: {mix_result.get('error')}"
            )
        mix_rows = conn.execute(
            """
            SELECT count(*),
                   count(*) FILTER (WHERE initial_value IS NULL),
                   count(*) FILTER (WHERE initial_value = 12)
              FROM meter_installations
             WHERE meter_id = %s
            """,
            (meter_mix,),
        ).fetchone()
        if mix_rows != (1, 0, 1):
            fail(f"numeric-then-NULL race left unexpected rows: {mix_rows}")
        print("PASS concurrent SQL NULL insert waits and fails after numeric first installation")

        meter_null_then_num = insert_meter(conn, "ee00000000000009", wmbus_id="55667790")
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2019-01-01 00:00:00+01', NULL, 'first-null', %s
            )
            """,
            (meter_null_then_num, apartment_b, base["user_id"]),
        )
        conn.execute(
            """
            UPDATE meter_installations
               SET removed_at = timestamptz '2025-01-01 00:00:00+01',
                   final_value = 4
             WHERE meter_id = %s
            """,
            (meter_null_then_num,),
        )
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2025-02-01 00:00:00+01', 6, 'second-numeric', %s
            )
            """,
            (meter_null_then_num, apartment_b, base["user_id"]),
        )
        conn.commit()
        null_then_num_rows = conn.execute(
            """
            SELECT initial_value
              FROM meter_installations
             WHERE meter_id = %s
             ORDER BY installed_at
            """,
            (meter_null_then_num,),
        ).fetchall()
        if null_then_num_rows != [(None,), (6,)]:
            fail(f"NULL-then-numeric installations were not stored: {null_then_num_rows}")
        print("PASS SQL first NULL installation then numeric installation is allowed")

        meter_old_nf = insert_meter(conn, "ee00000000000003", wmbus_id="5566778a")
        meter_new_nf = insert_meter(conn, "ee00000000000004", wmbus_id="5566778b")
        conn.commit()
        before_inst = conn.execute("SELECT count(*) FROM meter_installations").fetchone()[0]
        before_ev = conn.execute("SELECT count(*) FROM meter_replacement_events").fetchone()[0]
        try:
            inst_old_nf = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (
                    %s, %s, timestamptz '2026-02-01 00:00:00+01', 4, 'tmp-nf', %s
                )
                RETURNING id
                """,
                (meter_old_nf, base["apartment_id"], base["user_id"]),
            ).fetchone()[0]
            conn.execute(
                """
                UPDATE meter_installations
                   SET removed_at = timestamptz '2026-04-01 00:00:00+01',
                       final_value = NULL
                 WHERE id = %s
                """,
                (inst_old_nf,),
            )
            inst_new_nf = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (
                    %s, %s, timestamptz '2026-04-01 00:00:00+01', 0, 'vymena-null-final', %s
                )
                RETURNING id
                """,
                (meter_new_nf, base["apartment_id"], base["user_id"]),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO meter_replacement_events (
                    performed_at, performed_by, reason,
                    old_installation_id, new_installation_id, created_by
                )
                VALUES (
                    timestamptz '2026-04-01 00:00:00+01', 'X', 'vymena-null-final',
                    %s, %s, %s
                )
                """,
                (inst_old_nf, inst_new_nf, base["user_id"]),
            )
            conn.commit()
        except psycopg.Error as exc:
            conn.rollback()
            if exc.sqlstate not in ("23514", "P0001"):
                fail(f"NULL final_value replacement raised unexpected sqlstate {exc.sqlstate}: {exc}")
        else:
            fail("replacement with NULL final_value was committed")
        after_inst = conn.execute("SELECT count(*) FROM meter_installations").fetchone()[0]
        after_ev = conn.execute("SELECT count(*) FROM meter_replacement_events").fetchone()[0]
        if after_inst != before_inst or after_ev != before_ev:
            fail("NULL final_value replacement left partial rows")
        print("PASS replacement integrity rejects NULL final_value")

        meter_old_ni = insert_meter(conn, "ee00000000000005", wmbus_id="5566778c")
        meter_new_ni = insert_meter(conn, "ee00000000000006", wmbus_id="5566778d")
        conn.commit()
        before_inst = conn.execute("SELECT count(*) FROM meter_installations").fetchone()[0]
        before_ev = conn.execute("SELECT count(*) FROM meter_replacement_events").fetchone()[0]
        try:
            inst_old_ni = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (
                    %s, %s, timestamptz '2026-02-01 00:00:00+01', 4, 'tmp-ni', %s
                )
                RETURNING id
                """,
                (meter_old_ni, base["apartment_id"], base["user_id"]),
            ).fetchone()[0]
            conn.execute(
                """
                UPDATE meter_installations
                   SET removed_at = timestamptz '2026-05-01 00:00:00+01',
                       final_value = 8
                 WHERE id = %s
                """,
                (inst_old_ni,),
            )
            inst_new_ni = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (
                    %s, %s, timestamptz '2026-05-01 00:00:00+01', NULL, 'vymena-null-initial', %s
                )
                RETURNING id
                """,
                (meter_new_ni, base["apartment_id"], base["user_id"]),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO meter_replacement_events (
                    performed_at, performed_by, reason,
                    old_installation_id, new_installation_id, created_by
                )
                VALUES (
                    timestamptz '2026-05-01 00:00:00+01', 'X', 'vymena-null-initial',
                    %s, %s, %s
                )
                """,
                (inst_old_ni, inst_new_ni, base["user_id"]),
            )
            conn.commit()
        except psycopg.Error as exc:
            conn.rollback()
            if exc.sqlstate not in ("23514", "P0001"):
                fail(f"NULL initial_value replacement raised unexpected sqlstate {exc.sqlstate}: {exc}")
        else:
            fail("replacement with NULL initial_value was committed")
        after_inst = conn.execute("SELECT count(*) FROM meter_installations").fetchone()[0]
        after_ev = conn.execute("SELECT count(*) FROM meter_replacement_events").fetchone()[0]
        if after_inst != before_inst or after_ev != before_ev:
            fail("NULL initial_value replacement left partial rows")
        print("PASS replacement integrity rejects NULL initial_value")

        trigger_src = conn.execute(
            "SELECT pg_get_functiondef('public.sjv_meter_replacement_integrity()'::regprocedure)"
        ).fetchone()[0]
        if "old installation final_value must not be NULL" not in trigger_src:
            fail("replacement trigger lost the NULL final_value check")
        if "new installation initial_value must not be NULL" not in trigger_src:
            fail("replacement trigger lost the NULL initial_value check")
        print("PASS replacement integrity trigger still rejects NULL")

        guard_src = conn.execute(
            "SELECT pg_get_functiondef('public.sjv_meter_installation_initial_value_guard()'::regprocedure)"
        ).fetchone()[0]
        if "FOR UPDATE OF m" not in guard_src:
            fail("initial_value guard does not lock the meter row")
        lock_at = guard_src.find("FOR UPDATE OF m")
        numeric_skip_at = guard_src.find("IF NEW.initial_value IS NOT NULL")
        if lock_at < 0 or numeric_skip_at < 0 or lock_at > numeric_skip_at:
            fail("initial_value guard does not lock the meter before skipping a numeric value")
        if "NULL initial_value is allowed only on the first installation of a meter" not in guard_src:
            fail("initial_value guard lost the first-installation check")
        install_triggers = conn.execute(
            """
            SELECT t.tgname
              FROM pg_trigger AS t
              JOIN pg_class AS c ON c.oid = t.tgrelid
             WHERE c.relname = 'meter_installations'
               AND NOT t.tgisinternal
             ORDER BY t.tgname
            """
        ).fetchall()
        trigger_names = [row[0] for row in install_triggers]
        if trigger_names != [
            "trg_meter_installations_apartment_lock",
            "trg_meter_installations_initial_value_guard",
            "trg_meter_installations_replacement_integrity",
        ]:
            fail(f"meter_installations triggers changed: {trigger_names}")
        print("PASS initial_value guard locks the meter and allows NULL only once")

        print("PASS r31_meter_registry_tests")


if __name__ == "__main__":
    main()
