"""Seed an isolated 0039 database for the 0040 AES envelope upgrade path.

Runs only inside the isolated harness after
``alembic upgrade 0039_install_initial_lock_all``. Throwaway AES/KEK
material stays in this process. Fixture rows survive 0040. This script
does not migrate, does not use the live database and does not create a
production KEK.
"""

from __future__ import annotations

import os
import pathlib
import tempfile

import psycopg

from isolated_database_url import isolated_schema_url
from psycopg.types.json import Json

from sjv_keys.meter_key import encrypt_meter_key
from sjv_registry.audit import json_ready
from sjv_registry.identity import derive_meter_key

URL = isolated_schema_url(("sjv_t_aes_mig", "sjv_t_aes_mig_r"))
HEAD = "0039_install_initial_lock_all"
AES_KEY = b"SJVMETERKEY12345"
KEK = bytes(range(32))
METER_WITH_KEY = "aes-mig-with-key"
METER_WITHOUT_KEY = "aes-mig-without-key"
HIST_WMBUS_ID = "a1b20003"
HIST_SERIAL = "SN-AES-MIG-HIST"
HIST_REQUEST_ID = "reg-aes-mig-hist"
HIST_REASON = "historical-register"


def fail(message):
    raise SystemExit(message)


def main():
    kek_dir = tempfile.TemporaryDirectory()
    kek_path = pathlib.Path(kek_dir.name) / "app-kek"
    kek_path.write_bytes(KEK)
    os.chmod(kek_path, 0o600)
    try:
        envelope = encrypt_meter_key(KEK, AES_KEY)
        hist_envelope = encrypt_meter_key(KEK, AES_KEY)
        hist_meter_key = derive_meter_key("KAM", HIST_WMBUS_ID, 0x1A, 0x07)
        with psycopg.connect(URL) as conn:
            version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if version != (HEAD,):
                fail(f"expected alembic head {HEAD}, got {version}")
            if conn.execute(
                """
                SELECT count(*)
                  FROM information_schema.columns
                 WHERE table_schema = 'public'
                   AND table_name = 'meters'
                   AND column_name = 'aes_key_enc'
                """
            ).fetchone()[0] != 1:
                fail("meters.aes_key_enc is missing at 0039")
            if conn.execute("SELECT to_regclass('public.meter_aes_keys')").fetchone()[0] is not None:
                fail("meter_aes_keys already exists at 0039")

            conn.execute(
                """
                INSERT INTO meters (
                    manufacturer_code, wmbus_id, meter_key, medium, status,
                    aes_key_enc, note
                )
                VALUES (
                    'KAM', 'A1B20001', decode('2d2cA1B20001', 'hex'),
                    'cold_water', 'active', %s, %s
                )
                """,
                (envelope, METER_WITH_KEY),
            )
            conn.execute(
                """
                INSERT INTO meters (
                    manufacturer_code, wmbus_id, meter_key, medium, status, note
                )
                VALUES (
                    'KAM', 'A1B20002', decode('2d2cA1B20002', 'hex'),
                    'cold_water', 'active', %s
                )
                """,
                (METER_WITHOUT_KEY,),
            )
            hist_meter_id = conn.execute(
                """
                INSERT INTO meters (
                    manufacturer_code, wmbus_id, wmbus_version, wmbus_type,
                    meter_key, medium, status, aes_key_enc
                )
                VALUES (
                    'KAM', %s, 26, 7, %s, 'cold_water', 'active', %s
                )
                RETURNING id
                """,
                (HIST_WMBUS_ID, hist_meter_key, hist_envelope),
            ).fetchone()[0]
            stream_id = conn.execute(
                "SELECT id FROM source_streams WHERE code = 'nameplate'"
            ).fetchone()
            if stream_id is None:
                fail("nameplate source_stream is missing")
            conn.execute(
                """
                INSERT INTO meter_external_ids (meter_id, source_stream_id, external_id)
                VALUES (%s, %s, %s)
                """,
                (hist_meter_id, stream_id[0], HIST_SERIAL),
            )
            # Pre-0040 register_meter wrote meters.aes_key_enc and a
            # meter.register audit without AES plaintext or meter.aes.insert.
            conn.execute(
                """
                INSERT INTO audit_logs (
                    actor_kind, actor_id, action, entity_type, entity_id,
                    before, after, reason, request_id
                )
                VALUES (
                    'system', NULL, 'meter.register', 'meters', %s,
                    NULL, %s, %s, %s
                )
                """,
                (
                    str(hist_meter_id),
                    Json(
                        json_ready(
                            {
                                "id": hist_meter_id,
                                "manufacturer_code": "KAM",
                                "wmbus_id": HIST_WMBUS_ID,
                                "wmbus_version": 26,
                                "wmbus_type": 7,
                                "meter_key_hex": hist_meter_key.hex(),
                                "driver": None,
                                "model": None,
                                "medium": "cold_water",
                                "primary_register": None,
                                "unit": None,
                                "status": "active",
                                "aes_key_present": True,
                                "nameplate_serial": HIST_SERIAL,
                                "note": None,
                                "dedup_window": None,
                                "max_flow_per_hour": None,
                            }
                        )
                    ),
                    HIST_REASON,
                    HIST_REQUEST_ID,
                ),
            )
            with_key = conn.execute(
                "SELECT id, aes_key_enc FROM meters WHERE note = %s",
                (METER_WITH_KEY,),
            ).fetchone()
            without_key = conn.execute(
                "SELECT id, aes_key_enc FROM meters WHERE note = %s",
                (METER_WITHOUT_KEY,),
            ).fetchone()
            if with_key is None or with_key[1] != envelope:
                fail("seeded envelope was not stored")
            if without_key is None or without_key[1] is not None:
                fail("no-key meter stored an AES envelope")
            if conn.execute(
                """
                SELECT count(*)
                  FROM audit_logs
                 WHERE action = 'meter.aes.insert'
                   AND request_id = %s
                """,
                (HIST_REQUEST_ID,),
            ).fetchone()[0] != 0:
                fail("historical register wrote a 0040 AES insert audit")

            conn.execute("DROP TABLE IF EXISTS public.sjv_aes_history_upgrade_fixture")
            conn.execute(
                """
                CREATE TABLE public.sjv_aes_history_upgrade_fixture (
                    meter_with_key bigint NOT NULL,
                    meter_without_key bigint NOT NULL,
                    envelope bytea NOT NULL,
                    hist_meter_id bigint NOT NULL,
                    hist_envelope bytea NOT NULL,
                    hist_request_id text NOT NULL,
                    hist_wmbus_id text NOT NULL,
                    hist_serial text NOT NULL,
                    hist_reason text NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO public.sjv_aes_history_upgrade_fixture (
                    meter_with_key, meter_without_key, envelope,
                    hist_meter_id, hist_envelope, hist_request_id,
                    hist_wmbus_id, hist_serial, hist_reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    with_key[0],
                    without_key[0],
                    envelope,
                    hist_meter_id,
                    hist_envelope,
                    HIST_REQUEST_ID,
                    HIST_WMBUS_ID,
                    HIST_SERIAL,
                    HIST_REASON,
                ),
            )
            conn.commit()
            print("PASS seeded 0039 AES upgrade fixture")
    finally:
        kek_dir.cleanup()


if __name__ == "__main__":
    main()
