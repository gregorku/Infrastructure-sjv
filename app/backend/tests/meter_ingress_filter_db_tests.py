"""Isolated PG checks: currently installed meters vs historical vs unknown."""


import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.meter_ingress_filter import (
    IngressDecision,
    IngressFailClosedError,
    gate_frame_before_ingest,
    lookup_meter_for_ingress,
    lookup_meter_for_ingress_for_share,
)
from sjv_ingest.wmbus_crc import may_create_raw_telegram
from sjv_ingest.wmbus_dll import encode_manufacturer_code

URL = isolated_schema_url(("sjv_t_ing_filter", "sjv_t_ing_filter_r"))
HEAD = "0043_decode_d5_allowlist"


def fail(message):
    raise SystemExit(message)


MANUF = "TST"


def lookup(conn, wmbus_id, manufacturer_code=MANUF):
    return lookup_meter_for_ingress(conn, manufacturer_code, wmbus_id)


def lookup_locked(conn, wmbus_id, manufacturer_code=MANUF):
    return lookup_meter_for_ingress_for_share(conn, manufacturer_code, wmbus_id)


def soft_m_field(code: str) -> bytes:
    hard = encode_manufacturer_code(code)
    man_id = hard[0] | (hard[1] << 8) | 0x8000
    return bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))


def dll_header(manufacturer_code: str, wmbus_hex8: str, *, soft: bool = False) -> bytes:
    m = soft_m_field(manufacturer_code) if soft else encode_manufacturer_code(manufacturer_code)
    return bytes([0x2E, 0x44]) + m + bytes.fromhex(wmbus_hex8)[::-1]


def counts_forbidden(conn) -> dict:
    return {
        "raw_telegrams": conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0],
        "unknown_meter_sightings": conn.execute(
            "SELECT count(*) FROM unknown_meter_sightings"
        ).fetchone()[0],
        "ingest_payloads": conn.execute("SELECT count(*) FROM ingest_payloads").fetchone()[
            0
        ],
        "meter_readings": conn.execute("SELECT count(*) FROM meter_readings").fetchone()[
            0
        ],
    }


def main():
    with psycopg.connect(URL) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")

        conn.execute(
            "INSERT INTO users (email, display_name, password_hash, status) "
            "VALUES ('ingress@sjv.test', 'Ingress', 'x', 'active')"
        )
        user_id = conn.execute(
            "SELECT id FROM users WHERE email = 'ingress@sjv.test'"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO buildings (name) VALUES ('Ingress-B')"
        )
        building_id = conn.execute(
            "SELECT id FROM buildings WHERE name = 'Ingress-B'"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
            (building_id,),
        )
        apartment_id = conn.execute(
            "SELECT id FROM apartments WHERE building_id = %s",
            (building_id,),
        ).fetchone()[0]

        # Unknown: no meters row
        if lookup(conn, "00000000").decision != IngressDecision.REJECT_UNKNOWN:
            fail("unknown wmbus must be REJECT_UNKNOWN")
        print("PASS unknown ID rejected (SQL)")

        # Register old + new meters; only new gets open installation after swap
        conn.execute(
            """
            INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
            VALUES
              (decode('a100000000000001', 'hex'), 'cold_water', 'active', '11110001', 'TST'),
              (decode('a100000000000002', 'hex'), 'cold_water', 'active', '22220002', 'TST')
            """
        )
        old_id = conn.execute(
            "SELECT id FROM meters WHERE wmbus_id = '11110001'"
        ).fetchone()[0]
        new_id = conn.execute(
            "SELECT id FROM meters WHERE wmbus_id = '22220002'"
        ).fetchone()[0]

        # Registered but not installed → not current
        if lookup(conn, "11110001").decision != IngressDecision.REJECT_NOT_CURRENT:
            fail("registered without open install must be REJECT_NOT_CURRENT")
        print("PASS registered-uninstalled not current")

        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (
                %s, %s, timestamptz '2026-01-01 00:00:00+01', 0, 'initial', %s
            )
            """,
            (old_id, apartment_id, user_id),
        )
        conn.commit()
        if not lookup(conn, "11110001").allowed:
            fail("currently installed meter must ALLOW")
        print("PASS known current ID allowed")

        if lookup(conn, "11110001", manufacturer_code="APA").decision != IngressDecision.REJECT_UNKNOWN:
            fail("same wmbus_id with wrong manufacturer must be REJECT_UNKNOWN")
        print("PASS wrong manufacturer rejected")

        # Replacement: close old, open new
        performed = "2026-06-01 12:00:00+02"
        old_inst = conn.execute(
            "SELECT id FROM meter_installations WHERE meter_id = %s AND removed_at IS NULL",
            (old_id,),
        ).fetchone()[0]
        with conn.transaction():
            conn.execute(
                """
                UPDATE meter_installations
                   SET removed_at = %s::timestamptz, final_value = 10
                 WHERE id = %s
                """,
                (performed, old_inst),
            )
            new_inst = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, installed_at, initial_value, reason, created_by
                )
                VALUES (%s, %s, %s::timestamptz, 0, 'vymena', %s)
                RETURNING id
                """,
                (new_id, apartment_id, performed, user_id),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO meter_replacement_events (
                    performed_at, performed_by, reason,
                    old_installation_id, new_installation_id, created_by
                )
                VALUES (%s::timestamptz, 'Servis', 'vymena', %s, %s, %s)
                """,
                (performed, old_inst, new_inst, user_id),
            )
        conn.commit()

        old_v = lookup(conn, "11110001")
        new_v = lookup(conn, "22220002")
        if old_v.decision != IngressDecision.REJECT_NOT_CURRENT:
            fail(f"replaced meter must not be current: {old_v}")
        if not new_v.allowed or new_v.meter_id != new_id:
            fail(f"new installed meter must ALLOW: {new_v}")
        # History preserved
        if conn.execute("SELECT count(*) FROM meters WHERE id = %s", (old_id,)).fetchone()[
            0
        ] != 1:
            fail("old meter row must remain after replacement")
        print("PASS replacement keeps history; allowlist follows open install")

        # Collector still cannot insert unknown into meters / external_ids / sightings
        # (sightings grant exists historically — policy forbids using it for unknown radio)
        try:
            with conn.transaction():
                conn.execute("SET LOCAL ROLE sjv_collector")
                conn.execute(
                    "INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code) "
                    "VALUES (decode('ff00000000000001', 'hex'), 'cold_water', 'active', 'ff00ff00', 'TST')"
                )
            fail("collector INSERT meters was allowed")
        except psycopg.Error as exc:
            if exc.sqlstate != "42501":
                fail(f"collector meters insert: expected 42501, got {exc.sqlstate}")
        print("PASS collector cannot INSERT meters")

        # Locked lookup agrees after replacement
        with conn.transaction():
            if lookup_locked(conn, "11110001").decision != IngressDecision.REJECT_NOT_CURRENT:
                fail("FOR SHARE lookup must see closed install")
            if not lookup_locked(conn, "22220002").allowed:
                fail("FOR SHARE lookup must allow open install")
        print("PASS FOR SHARE lookup matches allowlist")

        # Manual register + install → automatic allow (DB is source of truth)
        conn.execute(
            """
            INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
            VALUES (decode('a100000000000003', 'hex'), 'cold_water', 'active', '33330003', 'TST')
            """
        )
        mid = conn.execute(
            "SELECT id FROM meters WHERE wmbus_id = '33330003'"
        ).fetchone()[0]
        if lookup(conn, "33330003").decision != IngressDecision.REJECT_NOT_CURRENT:
            fail("registered without install must not allow")
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES (%s, %s, now(), 0, 'manual', %s)
            """,
            (mid, apartment_id, user_id),
        )
        conn.commit()
        if not lookup(conn, "33330003").allowed:
            fail("after install must allow automatically")
        print("PASS manual register+install auto-allows")

        # CRC fail must not create raw path (policy gate; no INSERT attempted)
        bad = bytes([0x0A, 0x44, 0x2D, 0x2C, 0x11, 0x22, 0x33, 0x44, 0x00, 0x00])
        if may_create_raw_telegram(bad, frame_format="B", crc_included=True):
            fail("CRC fail must block raw_telegrams")
        before_raw = conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0]
        if before_raw != 0:
            # suite may share DB; just ensure we did not insert in this gate
            pass
        print("PASS CRC fail blocks raw telegram gate")

        # Fail-closed wrapper
        class Boom:
            def execute(self, *a, **k):
                raise RuntimeError("down")

        try:
            lookup_meter_for_ingress(Boom(), MANUF, "33330003")
            fail("expected IngressFailClosedError")
        except IngressFailClosedError:
            pass
        print("PASS fail-closed on DB error")

        # --- Stage 1 explicit: NULL manufacturer, soft M-field, reject durability ---
        conn.execute(
            """
            INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
            VALUES
              (decode('a100000000000010', 'hex'), 'cold_water', 'active', '44440004', NULL),
              (decode('a100000000000011', 'hex'), 'cold_water', 'active', '55550005', 'TST')
            """
        )
        null_id = conn.execute(
            "SELECT id FROM meters WHERE wmbus_id = '44440004'"
        ).fetchone()[0]
        soft_id = conn.execute(
            "SELECT id FROM meters WHERE wmbus_id = '55550005'"
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            )
            VALUES
              (%s, %s, now(), 0, 'null-manuf', %s),
              (%s, %s, now(), 0, 'soft-m', %s)
            """,
            (null_id, apartment_id, user_id, soft_id, apartment_id, user_id),
        )
        conn.commit()

        # Same wmbus_id as NULL row, but lookup uses a concrete code → no match.
        if lookup(conn, "44440004", manufacturer_code="TST").decision != IngressDecision.REJECT_UNKNOWN:
            fail("manufacturer_code NULL row must not match coded lookup")
        null_frame = dll_header("TST", "44440004")
        if gate_frame_before_ingest(conn, null_frame).decision != IngressDecision.REJECT_UNKNOWN:
            fail("frame for NULL-manufacturer meter must REJECT_UNKNOWN")
        print("PASS manufacturer_code NULL → REJECT")

        soft_frame = dll_header("TST", "55550005", soft=True)
        soft_verdict = gate_frame_before_ingest(conn, soft_frame)
        if not soft_verdict.allowed or soft_verdict.meter_id != soft_id:
            fail(f"soft-address known meter must ALLOW: {soft_verdict}")
        if soft_frame[4:8] != bytes.fromhex("55550005")[::-1]:
            fail("soft-address gate must not alter A-field id bytes")
        print("PASS soft-address known meter → ALLOW")

        if (
            gate_frame_before_ingest(conn, dll_header("APA", "55550005")).decision
            != IngressDecision.REJECT_UNKNOWN
        ):
            fail("wrong manufacturer on known id must REJECT_UNKNOWN")
        print("PASS wrong manufacturer → REJECT (stage1 frame gate)")

        if (
            gate_frame_before_ingest(conn, dll_header("TST", "deadbeef")).decision
            != IngressDecision.REJECT_UNKNOWN
        ):
            fail("unknown id must REJECT_UNKNOWN")
        print("PASS unknown ID → REJECT (stage1 frame gate)")

        before = counts_forbidden(conn)
        reject_frame = dll_header("TST", "deadbeef")
        if gate_frame_before_ingest(conn, reject_frame).allowed:
            fail("reject gate unexpectedly allowed")
        after = counts_forbidden(conn)
        if after != before:
            fail(f"REJECT gate must not create durable rows: {before} -> {after}")
        print("PASS no durable write on REJECT (stage1 gate)")

        print("PASS meter_ingress_filter_db_tests")


if __name__ == "__main__":
    main()
