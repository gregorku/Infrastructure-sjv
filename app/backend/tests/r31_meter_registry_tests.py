"""Isolated checks for R31 buildings/apartments/installations/replacements/registry."""

import os

import psycopg

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
HEAD = "0035_apartment_unit_by_entrance"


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
        INSERT INTO meters (meter_key, medium, status, wmbus_id, aes_key_enc, model)
        VALUES (decode(%s, 'hex'), %s, 'active', %s, %s, %s)
        """,
        (key_hex, medium, wmbus_id, aes, model),
    )
    return conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode(%s, 'hex')",
        (key_hex,),
    ).fetchone()[0]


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
            "SELECT aes_key_enc FROM meters WHERE id = %s", (heat,)
        ).fetchone()[0] is not None:
            fail("heat meter should have NULL aes_key_enc")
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
            "UPDATE meters SET aes_key_enc = %s WHERE id = %s",
            (fake_aes, meter_a),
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
            "SELECT aes_key_enc FROM meters WHERE id = %s", (meter_a,)
        ).fetchone()[0]
        new_aes = conn.execute(
            "SELECT aes_key_enc FROM meters WHERE id = %s", (meter_new,)
        ).fetchone()[0]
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

        print("PASS r31_meter_registry_tests")


if __name__ == "__main__":
    main()
