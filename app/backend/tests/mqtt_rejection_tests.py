"""Isolated PostgreSQL checks for the MQTT rejection writer.

Does not run migrations. Refuses any database that is not the disposable
isolated-schema target used by isolated-schema-test.sh.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote, urlparse

import psycopg
from psycopg import sql
from psycopg.errors import UniqueViolation

from sjv_ingest.capture_time import MAX_MESSAGE_AGE
from sjv_ingest.mqtt_rejection import (
    MqttRejectionError,
    enforce_mqtt_batch_limit,
    enforce_mqtt_payload_limit,
    load_mqtt_endpoint_limits,
    mqtt_delivery_sha256,
    previous_utc_month,
    utc_partition_month,
    write_mqtt_rejection,
)
from sjv_ingest.orchestrator import (
    EmptyTelegramsBatchError,
    accept_telegrams_delivery,
    evaluate_accepted_telegrams_delivery,
)
from sjv_ingest.recovery import recover_month
from sjv_ingest.restore import load_envelope
from sjv_ingest.auth_resolve import AuthResolveError, InactiveDeviceError, UnknownDeviceError
from sjv_ingest.wire_esp import WireParseError
from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code

HEAD = "0041_meter_installation_display"
ISOLATED_HOST_PREFIX = "sjv-alembic-pg-"
ISOLATED_DATABASES = frozenset(
    {
        "sjv_t_schema",
        "sjv_t_preflight",
        "sjv_t_rej_mig",
        "sjv_t_accept",
        "sjv_t_retention",
        "sjv_t_recovery",
        "sjv_t_ack_loader",
        "sjv_t_o4b",
        "sjv_t_trusted_esp",
        "sjv_t_auth_resolve",
        "sjv_t_ack_sweep",
        "sjv_t_src_time",
        "sjv_t_md_values",
        "sjv_t_md_recompute",
        "sjv_t_raw_daily",
        "sjv_t_raw_queue",
        "sjv_t_md_close",
        "sjv_t_r31",
        "sjv_t_registry",
        "sjv_t_entrances",
        "sjv_t_ing_filter",
        "sjv_t_ing_conc",
        "sjv_t_ing_ack",
        "sjv_t_mqtt_rej",
        "sjv_t_target",
        "sjv_t_schema_r",
        "sjv_t_preflight_r",
        "sjv_t_rej_mig_r",
        "sjv_t_accept_r",
        "sjv_t_retention_r",
        "sjv_t_recovery_r",
        "sjv_t_ack_loader_r",
        "sjv_t_o4b_r",
        "sjv_t_trusted_esp_r",
        "sjv_t_auth_resolve_r",
        "sjv_t_ack_sweep_r",
        "sjv_t_src_time_r",
        "sjv_t_md_values_r",
        "sjv_t_md_recompute_r",
        "sjv_t_raw_daily_r",
        "sjv_t_raw_queue_r",
        "sjv_t_md_close_r",
        "sjv_t_r31_r",
        "sjv_t_registry_r",
        "sjv_t_entrances_r",
        "sjv_t_ing_filter_r",
        "sjv_t_ing_conc_r",
        "sjv_t_ing_ack_r",
        "sjv_t_mqtt_rej_r",
        "sjv_t_target_r",
    }
)
SQLSTATE_INSUFFICIENT_PRIVILEGE = "42501"
SQLSTATE_SEQUENCE_LIMIT = "2200H"
SQLSTATE_RAISE_EXCEPTION = "P0001"
SQLSTATE_UNIQUE_VIOLATION = "23505"
SQLSTATE_NO_PARTITION = "23514"
JOIN_TIMEOUT_S = 30
RUN = uuid.uuid4().hex[:10]
DEVICE = f"ESP-REJ-{RUN}"
TOPIC = f"sjv/v1/dev/{DEVICE}/telegrams"
OTHER_DEVICE = f"ESP-REJ-B-{RUN}"
OTHER_TOPIC = f"sjv/v1/dev/{OTHER_DEVICE}/telegrams"
INSTANCE = "9f3c51a07be2d410"
MANUF = "TST"
ALLOW_ID = f"{int(RUN[:6], 16) % 0xFFFFFF:06x}a1"[:8]
UNKNOWN_ID = "00c0ffee"
SECRET_MARKERS = ("aes", "token", "password", "secret", "credential")


def fail(message):
    raise SystemExit(message)


def isolated_database_url():
    raw = os.environ.get("SJV_DATABASE_URL")
    if not raw:
        fail("SJV_DATABASE_URL is missing")
    url = raw.replace("postgresql+psycopg://", "postgresql://", 1)
    parsed = urlparse(url)
    user = unquote(parsed.username or "")
    host = parsed.hostname or ""
    database = unquote((parsed.path or "").lstrip("/"))
    if parsed.scheme != "postgresql":
        fail(f"refusing non-PostgreSQL URL scheme {parsed.scheme!r}")
    if user != "sjv_bootstrap":
        fail(f"refusing database user {user!r}; isolated tests require sjv_bootstrap")
    if database not in ISOLATED_DATABASES:
        fail(f"refusing database {database!r}; expected an isolated integration clone")
    if not host.startswith(ISOLATED_HOST_PREFIX) or host == ISOLATED_HOST_PREFIX:
        fail(
            "refusing database host "
            f"{host!r}; expected isolated container {ISOLATED_HOST_PREFIX}<run-id>"
        )
    if parsed.query or parsed.fragment:
        fail("refusing database URL with query or fragment")
    return url


URL = isolated_database_url()


def sqlstate_of(exc):
    state = getattr(exc, "sqlstate", None)
    if state:
        return state
    diag = getattr(exc, "diag", None)
    return getattr(diag, "sqlstate", None)


def require_sqlstate(exc, expected, *needles):
    state = sqlstate_of(exc)
    if state != expected:
        fail(f"expected SQLSTATE {expected}, got {state!r} from {exc!r}")
    text = str(exc).lower()
    for needle in needles:
        if needle.lower() not in text:
            fail(f"SQLSTATE {expected} is missing {needle!r}: {exc!r}")


def require_collector(conn):
    user = conn.execute("SELECT current_user").fetchone()[0]
    if user != "sjv_collector":
        fail(f"writer checks must run as sjv_collector, got {user}")


def require_isolated_database(conn):
    database, user, session_user = conn.execute(
        "SELECT current_database(), current_user, session_user"
    ).fetchone()
    if database not in ISOLATED_DATABASES:
        fail(f"connected database {database!r} is not an isolated schema target")
    if user != "sjv_bootstrap" or session_user != "sjv_bootstrap":
        fail(f"connected role is {user!r}/{session_user!r}, expected sjv_bootstrap")
    collector = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = 'sjv_collector'"
    ).fetchone()
    if collector is None:
        fail("isolated database is missing role sjv_collector")
    parent = conn.execute("SELECT to_regclass('public.ingest_rejections')").fetchone()[0]
    if parent is None:
        fail("isolated database is missing public.ingest_rejections")


def execute_guarded(conn, setup, cleanup, body):
    primary = None
    try:
        setup()
        body()
    except BaseException as exc:
        primary = exc
    cleanup_errors = []
    for action in cleanup:
        try:
            action()
        except Exception as exc:  # noqa: BLE001
            cleanup_errors.append(exc)
    try:
        conn.execute("RESET ROLE")
        conn.execute("SET ROLE sjv_collector")
    except Exception as exc:  # noqa: BLE001
        cleanup_errors.append(exc)
    if primary is not None:
        if cleanup_errors:
            print(
                f"CLEANUP ERRORS after primary failure: {cleanup_errors!r}",
                file=sys.stderr,
            )
        raise primary
    if cleanup_errors:
        fail(f"cleanup failed: {cleanup_errors!r}")


def bootstrap(conn, sql, params=None):
    previous = conn.execute("SELECT current_user").fetchone()[0]
    conn.execute("RESET ROLE")
    try:
        if params is None:
            return conn.execute(sql)
        return conn.execute(sql, params)
    finally:
        if previous == "sjv_collector":
            conn.execute("SET ROLE sjv_collector")


def month_start(moment=None):
    current = moment or datetime.now(timezone.utc)
    return date(current.year, current.month, 1)


def add_months(month, delta):
    year = month.year + (month.month - 1 + delta) // 12
    mon = (month.month - 1 + delta) % 12 + 1
    return date(year, mon, 1)


def ensure_partition(conn, month):
    bootstrap(
        conn,
        "SELECT sjv_create_month_partition('public.ingest_rejections'::regclass, %s)",
        (month,),
    )


def ensure_esp_mqtt(conn, *, status="active"):
    row = bootstrap(
        conn,
        "SELECT id FROM ingest_endpoints WHERE code = 'esp-mqtt'",
    ).fetchone()
    if row is None:
        return bootstrap(
            conn,
            """
            INSERT INTO ingest_endpoints (code, transport, status)
            VALUES ('esp-mqtt', 'mqtt', %s)
            RETURNING id
            """,
            (status,),
        ).fetchone()[0]
    bootstrap(
        conn,
        """
        UPDATE ingest_endpoints
        SET transport = 'mqtt', status = %s
        WHERE code = 'esp-mqtt'
        """,
        (status,),
    )
    return row[0]


def ensure_device(conn, code, *, status):
    rows = bootstrap(
        conn,
        "SELECT id, kind, status FROM devices WHERE code = %s ORDER BY id",
        (code,),
    ).fetchall()
    if len(rows) > 1:
        fail(f"device code {code!r} is not unique")
    if not rows:
        bootstrap(
            conn,
            "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', %s)",
            (code, status),
        )
        rows = bootstrap(
            conn,
            "SELECT id, kind, status FROM devices WHERE code = %s ORDER BY id",
            (code,),
        ).fetchall()
    if len(rows) != 1:
        fail(f"device {code!r} was not stored as exactly one row: {rows!r}")
    device_id, kind, actual_status = rows[0]
    if kind != "esp32" or actual_status != status:
        fail(
            f"existing device {code!r} has unexpected state "
            f"kind={kind!r} status={actual_status!r}"
        )
    return device_id


def ensure_device_source(conn, code, device_id):
    rows = bootstrap(
        conn,
        """
        SELECT id, kind, device_id
        FROM ingest_sources
        WHERE code = %s OR (kind = 'device' AND device_id = %s)
        ORDER BY id
        """,
        (code, device_id),
    ).fetchall()
    unique_ids = {row[0] for row in rows}
    if len(unique_ids) > 1:
        fail(f"device source for {code!r} is ambiguous: {rows!r}")
    if not rows:
        bootstrap(
            conn,
            "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
            (code, device_id),
        )
        rows = bootstrap(
            conn,
            """
            SELECT id, kind, device_id
            FROM ingest_sources
            WHERE code = %s
            ORDER BY id
            """,
            (code,),
        ).fetchall()
    if len(rows) != 1:
        fail(f"device source {code!r} was not stored as exactly one row: {rows!r}")
    source_id, kind, bound_device = rows[0]
    if kind != "device" or bound_device != device_id:
        fail(
            f"existing ingest_source {code!r} has unexpected binding "
            f"kind={kind!r} device_id={bound_device!r}"
        )
    return source_id


def seed(conn):
    endpoint_id = ensure_esp_mqtt(conn, status="active")
    device_id = ensure_device(conn, DEVICE, status="active")
    source_id = ensure_device_source(conn, DEVICE, device_id)
    ensure_device(conn, OTHER_DEVICE, status="active")
    ensure_device(conn, f"ESP-REJ-OFF-{RUN}", status="disabled")
    ensure_device(conn, f"ESP-REJ-REV-{RUN}", status="revoked")
    bootstrap(
        conn,
        "INSERT INTO users (email, display_name, password_hash, status) "
        "VALUES (%s, 'Rej', 'x', 'active')",
        (f"rej-{RUN}@sjv.test",),
    )
    user_id = bootstrap(
        conn, "SELECT id FROM users WHERE email = %s", (f"rej-{RUN}@sjv.test",)
    ).fetchone()[0]
    bootstrap(conn, "INSERT INTO buildings (name) VALUES (%s)", (f"Rej-{RUN}",))
    building_id = bootstrap(
        conn, "SELECT id FROM buildings WHERE name = %s", (f"Rej-{RUN}",)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
        (building_id,),
    )
    apartment_id = bootstrap(
        conn,
        "SELECT id FROM apartments WHERE building_id = %s",
        (building_id,),
    ).fetchone()[0]
    bootstrap(
        conn,
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
        VALUES (decode(%s, 'hex'), 'cold_water', 'active', %s, 'TST')
        """,
        (f"e2{RUN}0000000001"[:16], ALLOW_ID),
    )
    meter_id = bootstrap(
        conn, "SELECT id FROM meters WHERE wmbus_id = %s", (ALLOW_ID,)
    ).fetchone()[0]
    bootstrap(
        conn,
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        ) VALUES (%s, %s, now(), 0, 'mqtt-rejection', %s)
        """,
        (meter_id, apartment_id, user_id),
    )
    received = datetime.now(timezone.utc)
    bootstrap(
        conn,
        """
        INSERT INTO device_boots (
            device_id, instance_id, boot_counter, epoch_est, epoch_uncertainty_ms,
            first_seen_at, last_seen_at
        ) VALUES (%s, %s, 17, %s, 500, %s, %s)
        """,
        (device_id, INSTANCE, received - timedelta(seconds=30), received, received),
    )
    assert_seed_identities(conn, device_id, source_id)
    conn.execute("SET ROLE sjv_collector")
    return {
        "device_id": device_id,
        "source_id": source_id,
        "endpoint_id": endpoint_id,
        "received": received,
    }


def assert_seed_identities(conn, device_id, source_id):
    expected = (
        (DEVICE, "active"),
        (OTHER_DEVICE, "active"),
        (f"ESP-REJ-OFF-{RUN}", "disabled"),
        (f"ESP-REJ-REV-{RUN}", "revoked"),
    )
    for code, status in expected:
        rows = bootstrap(
            conn,
            "SELECT id, kind, status FROM devices WHERE code = %s ORDER BY id",
            (code,),
        ).fetchall()
        if len(rows) != 1 or rows[0][1] != "esp32" or rows[0][2] != status:
            fail(f"seed device {code!r} is not a unique expected identity: {rows!r}")
        if code == DEVICE and rows[0][0] != device_id:
            fail(f"seed DEVICE id mismatch: {rows!r} vs {device_id!r}")
    source_rows = bootstrap(
        conn,
        """
        SELECT id, kind, device_id
        FROM ingest_sources
        WHERE code = %s OR (kind = 'device' AND device_id = %s)
        ORDER BY id
        """,
        (DEVICE, device_id),
    ).fetchall()
    if len({row[0] for row in source_rows}) != 1 or source_rows[0][0] != source_id:
        fail(f"seed device source is not unique: {source_rows!r}")
    meters = bootstrap(
        conn, "SELECT id, status FROM meters WHERE wmbus_id = %s ORDER BY id", (ALLOW_ID,)
    ).fetchall()
    if len(meters) != 1 or meters[0][1] != "active":
        fail(f"seed meter {ALLOW_ID!r} is not a unique active identity: {meters!r}")
    boots = bootstrap(
        conn,
        """
        SELECT boot_counter
        FROM device_boots
        WHERE device_id = %s AND instance_id = %s AND boot_counter = 17
        """,
        (device_id, INSTANCE),
    ).fetchall()
    if len(boots) != 1:
        fail(f"seed boot identity is not unique: {boots!r}")


def rejection_count(conn, digest=None):
    if digest is None:
        return conn.execute("SELECT count(*) FROM ingest_rejections").fetchone()[0]
    return conn.execute(
        """
        SELECT count(*) FROM ingest_rejections
        WHERE detail->>'delivery_sha256' = %s
        """,
        (digest,),
    ).fetchone()[0]


def payload_count(conn):
    return conn.execute("SELECT count(*) FROM ingest_payloads").fetchone()[0]


def load_detail(conn, digest):
    row = conn.execute(
        """
        SELECT reason, transport, payload_id, payload_partition_month,
               fragment_set_id, detail, device_id, endpoint_id, ingest_source_id,
               partition_month
        FROM ingest_rejections
        WHERE detail->>'delivery_sha256' = %s
        ORDER BY id
        """,
        (digest,),
    ).fetchone()
    return row


def assert_safe_detail(detail, raw):
    if detail.get("delivery_sha256") is None:
        fail("detail missing delivery_sha256")
    blob = json.dumps(detail)
    if raw.decode("latin1") in blob or raw.hex() in blob:
        fail("raw payload leaked into detail")
    lowered = blob.lower()
    for marker in SECRET_MARKERS:
        if marker in lowered:
            fail(f"secret marker {marker!r} present in detail")
    extra = set(detail) - {
        "delivery_sha256",
        "size_bytes",
        "device_code",
        "endpoint_code",
    }
    if extra:
        fail(f"unexpected detail keys {sorted(extra)}")


def valid_body(frame_hex, *, seq=1, include_msg_key=True):
    item = {
        "rx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 1000,
        },
        "fmt": "B",
        "crc": True,
        "frame": frame_hex,
        "rssi": -70,
    }
    if include_msg_key:
        item["msg_key"] = f"{INSTANCE}-17-{seq}"
    return {
        "v": 1,
        "tx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 2000,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        },
        "items": [item],
    }


def format_b_frame(wmbus_hex, *, acc=0x11, payload=b"\x10\x20"):
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)[::-1]
    after_l = (
        bytes([0x44])
        + manufacturer
        + ident
        + bytes([0x01, 0x07, 0x78, acc])
        + payload
    )
    data = bytes([len(after_l) + 2]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def header_only_frame(wmbus_hex):
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)[::-1]
    return bytes([0x2E, 0x44]) + manufacturer + ident


def test_hash_and_idempotent_write(conn):
    raw = b'{"broken"'
    digest = mqtt_delivery_sha256(TOPIC, raw)
    first = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="unparseable",
        device_code=DEVICE,
    )
    second = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="unparseable",
        device_code=DEVICE,
    )
    if first.delivery_sha256 != digest or not first.created:
        fail(f"first write mismatch: {first!r}")
    if second.created or second.rejection_id != first.rejection_id:
        fail(f"repeat write must reuse the same row: {second!r}")
    if rejection_count(conn, digest) != 1:
        fail("repeat write inserted a second rejection")
    row = load_detail(conn, digest)
    if row[1] != "mqtt" or row[2] is not None or row[3] is not None or row[4] is not None:
        fail(f"mqtt rejection FKs/payload must stay constrained: {row!r}")
    assert_safe_detail(row[5], raw)
    print("PASS hash + idempotent write + safe detail")


def test_same_payload_different_topics(conn):
    raw = b"not-json"
    first = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="unparseable",
        device_code=DEVICE,
    )
    second = write_mqtt_rejection(
        conn,
        topic=OTHER_TOPIC,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="unparseable",
        device_code=OTHER_DEVICE,
    )
    if first.delivery_sha256 == second.delivery_sha256:
        fail("different topics must not share a delivery hash")
    if first.rejection_id == second.rejection_id:
        fail("different topics must not collapse into one rejection")
    print("PASS same payload on different topics")


def test_month_boundary(conn):
    now = datetime.now(timezone.utc)
    current = utc_partition_month(now)
    prior = previous_utc_month(current)
    ensure_partition(conn, prior)
    raw = b'{"v":0}'
    previous_received = datetime(prior.year, prior.month, 15, 12, 0, tzinfo=timezone.utc)
    first = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=previous_received,
        reason="unparseable",
        device_code=DEVICE,
    )
    retry = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=now,
        reason="unparseable",
        device_code=DEVICE,
    )
    if retry.created or retry.rejection_id != first.rejection_id:
        fail(f"month-boundary retry must reuse previous-month row: {retry!r}")
    if retry.partition_month != prior:
        fail(f"expected previous partition {prior}, got {retry.partition_month}")
    print("PASS month-boundary hash lookup")


def test_concurrent_writes(conn):
    require_collector(conn)
    raw = b"concurrent-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    results = []
    errors = []
    ready = threading.Barrier(2)

    def worker():
        try:
            with psycopg.connect(URL, autocommit=True) as other:
                other.execute("SET ROLE sjv_collector")
                user = other.execute("SELECT current_user").fetchone()[0]
                if user != "sjv_collector":
                    raise RuntimeError(f"concurrent writer role is {user}")
                ready.wait(timeout=10)
                results.append(
                    write_mqtt_rejection(
                        other,
                        topic=TOPIC,
                        raw=raw,
                        received_at=datetime.now(timezone.utc),
                        reason="unparseable",
                        device_code=DEVICE,
                    )
                )
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=worker, name=f"mqtt-rejection-writer-{index}", daemon=True)
        for index in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(JOIN_TIMEOUT_S)
    alive = [thread.name for thread in threads if thread.is_alive()]
    if alive:
        fail(
            "concurrent writes timed out after "
            f"{JOIN_TIMEOUT_S}s; alive={alive!r} results={results!r} errors={errors!r}"
        )
    # Barrier only starts both writers together.
    if errors:
        fail(f"concurrent writes failed: {errors!r}")
    if len(results) != 2:
        fail(f"concurrent writes did not both finish: {results!r}")
    if rejection_count(conn, digest) != 1:
        fail("concurrent writes created more than one rejection")
    ids = {row.rejection_id for row in results}
    if len(ids) != 1:
        fail(f"concurrent writes returned different ids: {results!r}")
    print("PASS concurrent writes")


def test_unique_violation_requires_existing_row(conn):
    raw = b"unique-probe-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    written = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="unparseable",
        device_code=DEVICE,
    )
    month = written.partition_month
    try:
        bootstrap(
            conn,
            """
            INSERT INTO ingest_rejections (
                partition_month, received_at, transport, reason, detail
            ) VALUES (
                %s, %s, 'mqtt', 'unparseable', %s::jsonb
            )
            """,
            (
                month,
                datetime.now(timezone.utc),
                json.dumps({"delivery_sha256": digest, "size_bytes": 1}),
            ),
        )
    except UniqueViolation as exc:
        require_sqlstate(exc, SQLSTATE_UNIQUE_VIOLATION)
    else:
        fail("direct duplicate INSERT must hit the 0031 unique index")
    reused = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="unparseable",
        device_code=DEVICE,
    )
    if reused.created or reused.rejection_id != written.rejection_id:
        fail("writer must treat an existing hash as idempotent success")
    print("PASS unique index remains the last concurrency guard")


def test_missing_partition_fail_closed(conn):
    raw = b"missing-partition"
    far = datetime(2099, 1, 15, 12, 0, tzinfo=timezone.utc)
    before = rejection_count(conn)
    try:
        write_mqtt_rejection(
            conn,
            topic=TOPIC,
            raw=raw,
            received_at=far,
            reason="unparseable",
            device_code=DEVICE,
        )
    except psycopg.Error as exc:
        require_sqlstate(exc, SQLSTATE_NO_PARTITION, "partition")
    else:
        fail("missing partition must fail closed")
    if rejection_count(conn) != before:
        fail("missing partition wrote a rejection")
    exists = bootstrap(
        conn,
        """
        SELECT 1
        FROM pg_class
        WHERE relname = 'ingest_rejections_p209901'
        """,
    ).fetchone()
    if exists:
        fail("writer created a missing partition")
    print("PASS missing partition fail-closed")


def test_db_unavailable_and_rollback(conn):
    raw = b"rollback-probe"
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)

    class Boom:
        autocommit = True

        def transaction(self):
            return conn.transaction()

        def execute(self, query, params=None):
            sql = query if isinstance(query, str) else str(query)
            if "INSERT INTO ingest_rejections" in sql:
                raise RuntimeError("forced insert failure")
            if params is None:
                return conn.execute(query)
            return conn.execute(query, params)

    try:
        write_mqtt_rejection(
            Boom(),
            topic=TOPIC,
            raw=raw,
            received_at=datetime.now(timezone.utc),
            reason="unparseable",
            device_code=DEVICE,
        )
    except RuntimeError:
        pass
    else:
        fail("insert failure must propagate")
    if rejection_count(conn, digest) != before:
        fail("failed insert left a rejection row")

    closed = psycopg.connect(URL, autocommit=True)
    closed.close()
    try:
        write_mqtt_rejection(
            closed,
            topic=TOPIC,
            raw=b"db-down",
            received_at=datetime.now(timezone.utc),
            reason="unparseable",
        )
    except (psycopg.InterfaceError, psycopg.OperationalError):
        pass
    else:
        fail("closed connection must fail")
    print("PASS DB unavailable and rollback")


def test_orchestrator_classifications(conn, ctx):
    before_payloads = payload_count(conn)

    cases = [
        (b"\xff\xfe not utf-8", TOPIC, DEVICE, WireParseError, "unparseable"),
        (b"{not-json", TOPIC, DEVICE, WireParseError, "unparseable"),
        (b'{"v":2,"tx":{},"items":[{}]}', TOPIC, DEVICE, WireParseError, "unparseable"),
        (
            json.dumps({**valid_body(format_b_frame(ALLOW_ID).hex()), "items": []}).encode(
                "utf-8"
            ),
            TOPIC,
            DEVICE,
            EmptyTelegramsBatchError,
            "unparseable",
        ),
        (
            b'{"v":1}',
            "sjv/v1/dev/ESP-REJ/readings",
            DEVICE,
            AuthResolveError,
            "unparseable",
        ),
        (
            json.dumps(valid_body(format_b_frame(ALLOW_ID).hex())).encode("utf-8"),
            f"sjv/v1/dev/{OTHER_DEVICE}/telegrams",
            DEVICE,
            AuthResolveError,
            "auth_failed",
        ),
        (
            json.dumps(valid_body(format_b_frame(ALLOW_ID).hex())).encode("utf-8"),
            f"sjv/v1/dev/ESP-REJ-OFF-{RUN}/telegrams",
            f"ESP-REJ-OFF-{RUN}",
            InactiveDeviceError,
            "auth_failed",
        ),
        (
            json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=2)).encode("utf-8"),
            f"sjv/v1/dev/ESP-REJ-REV-{RUN}/telegrams",
            f"ESP-REJ-REV-{RUN}",
            InactiveDeviceError,
            "auth_failed",
        ),
    ]
    for raw, topic, device_code, error_type, reason in cases:
        digest = mqtt_delivery_sha256(topic, raw) if isinstance(topic, str) else None
        try:
            accept_telegrams_delivery(
                conn,
                topic=topic,
                device_code=device_code,
                raw=raw,
                received_at=datetime.now(timezone.utc),
            )
        except error_type as exc:
            if error_type is InactiveDeviceError and isinstance(exc, UnknownDeviceError):
                fail("known inactive receiver was classified as UnknownDeviceError")
        else:
            fail(f"expected {error_type.__name__} for {reason}")
        row = load_detail(conn, digest)
        if row is None or row[0] != reason:
            fail(f"expected rejection {reason} for {topic!r}, got {row!r}")
        assert_safe_detail(row[5], raw)
        if row[2] is not None:
            fail("classified rejection stored payload_id")

    ensure_esp_mqtt(conn, status="disabled")
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=9)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    try:
        accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=raw,
            received_at=datetime.now(timezone.utc),
        )
    except AuthResolveError:
        pass
    else:
        fail("disabled endpoint must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "endpoint_disabled":
        fail(f"disabled endpoint must write endpoint_disabled: {row!r}")
    ensure_esp_mqtt(conn, status="active")

    parked = f"esp-mqtt-parked-{RUN}"
    bootstrap(
        conn,
        "UPDATE ingest_endpoints SET code = %s WHERE code = 'esp-mqtt'",
        (parked,),
    )
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=10)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    try:
        accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=raw,
            received_at=datetime.now(timezone.utc),
        )
    except AuthResolveError:
        pass
    else:
        fail("missing endpoint must fail")
    finally:
        bootstrap(
            conn,
            """
            UPDATE ingest_endpoints
            SET code = 'esp-mqtt', transport = 'mqtt', status = 'active'
            WHERE code = %s
            """,
            (parked,),
        )
    row = load_detail(conn, digest)
    if row is None or row[0] != "endpoint_disabled":
        fail(f"missing endpoint must write endpoint_disabled: {row!r}")

    if payload_count(conn) != before_payloads:
        fail("classified rejections must not create ingest_payloads")
    print("PASS orchestrator UTF-8/JSON/structure/auth/endpoint classifications")


def _forbidden_counts(conn):
    return {
        "ingest_payloads": payload_count(conn),
        "ingest_rejections": rejection_count(conn),
        "ingest_receipts": conn.execute("SELECT count(*) FROM ingest_receipts").fetchone()[0],
        "ingest_message_keys": conn.execute(
            "SELECT count(*) FROM ingest_message_keys"
        ).fetchone()[0],
        "unknown_meter_sightings": conn.execute(
            "SELECT count(*) FROM unknown_meter_sightings"
        ).fetchone()[0],
        "raw_telegrams": conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0],
    }


def test_missing_msg_key_is_not_rejection(conn, ctx):
    conn.execute("SET ROLE sjv_collector")
    require_collector(conn)
    before = _forbidden_counts(conn)
    cases = (
        (ALLOW_ID, False, None),
        (UNKNOWN_ID, False, None),
        (ALLOW_ID, True, ""),
        (UNKNOWN_ID, True, "   "),
        (ALLOW_ID, True, "not-canonical"),
    )
    for wmbus_id, include_key, override in cases:
        body = valid_body(
            format_b_frame(wmbus_id).hex(),
            seq=11,
            include_msg_key=include_key,
        )
        if override is not None:
            body["items"][0]["msg_key"] = override
        raw = json.dumps(body).encode("utf-8")
        accepted = accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=raw,
            received_at=ctx["received"],
        )
        if accepted.tx1_committed or accepted.rejected or accepted.isolated_count != 1:
            fail(f"invalid msg_key must isolate without TX1: {accepted!r}")
        evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
        if evaluated.application_ack is not None:
            fail("isolated item must not build Application ACK")
    mixed = valid_body(format_b_frame(ALLOW_ID).hex(), seq=12)
    mixed["items"].append(
        {
            **valid_body(format_b_frame(UNKNOWN_ID).hex(), seq=13, include_msg_key=False)[
                "items"
            ][0]
        }
    )
    mixed_raw = json.dumps(mixed).encode("utf-8")
    mixed_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=mixed_raw,
        received_at=ctx["received"],
    )
    if not mixed_accepted.tx1_committed or mixed_accepted.isolated_count != 1:
        fail(f"mixed batch must keep valid ALLOW item: {mixed_accepted!r}")
    mixed_eval = evaluate_accepted_telegrams_delivery(conn, mixed_accepted)
    ack_keys = (
        []
        if mixed_eval.application_ack is None
        else [row.msg_key for row in mixed_eval.application_ack.results]
    )
    if ack_keys != [f"{INSTANCE}-17-12"]:
        fail(f"ACK must contain only canonical keys: {ack_keys!r}")
    reject_mixed = valid_body(
        format_b_frame(UNKNOWN_ID).hex(), seq=14, include_msg_key=True
    )
    reject_mixed["items"].append(
        valid_body(format_b_frame(UNKNOWN_ID).hex(), seq=15, include_msg_key=False)[
            "items"
        ][0]
    )
    reject_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=json.dumps(reject_mixed).encode("utf-8"),
        received_at=ctx["received"],
    )
    if reject_accepted.tx1_committed or reject_accepted.isolated_count != 1:
        fail(f"reject mix must isolate only the invalid key: {reject_accepted!r}")
    reject_eval = evaluate_accepted_telegrams_delivery(conn, reject_accepted)
    reject_keys = [row.msg_key for row in reject_eval.application_ack.results]
    if reject_keys != [f"{INSTANCE}-17-14"]:
        fail(f"all-reject ACK must omit isolated item: {reject_keys!r}")
    after = _forbidden_counts(conn)
    if after["ingest_rejections"] != before["ingest_rejections"]:
        fail("isolated msg_key must not create ingest_rejections")
    if after["ingest_receipts"] != before["ingest_receipts"] + 1:
        fail("only the valid ALLOW item may create a receipt")
    if after["unknown_meter_sightings"] != before["unknown_meter_sightings"]:
        fail("isolated item must not write unknown_meter_sightings")
    print("PASS missing or non-canonical msg_key is isolated, not a rejection")


def _stored_payload(conn, payload_id, month):
    row = conn.execute(
        """
        SELECT payload, payload_sha256, size_bytes
        FROM ingest_payloads
        WHERE id = %s AND partition_month = %s
        """,
        (payload_id, month),
    ).fetchone()
    if row is None:
        fail(f"stored payload {payload_id} was not found")
    payload = bytes(row[0])
    digest = bytes(row[1])
    size_bytes = row[2]
    if digest != hashlib.sha256(payload).digest():
        fail("payload_sha256 does not match stored payload bytes")
    if size_bytes != len(payload):
        fail(f"size_bytes {size_bytes} != stored payload length {len(payload)}")
    return payload


def _item_frames(conn, payload_id, month):
    return conn.execute(
        """
        SELECT item_index, msg_key, original, frame_original
        FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s
        ORDER BY item_index
        """,
        (payload_id, month),
    ).fetchall()


def _assert_absent(blob, markers, where):
    text = blob.decode("utf-8", errors="replace") if isinstance(blob, (bytes, bytearray)) else str(blob)
    lowered = text.lower()
    for marker in markers:
        needle = marker.lower()
        if needle in lowered or needle.encode("ascii") in blob:
            fail(f"{where} still contains rejected or isolated marker {marker!r}")


def _receipt_frames(conn, payload_id, month):
    return conn.execute(
        """
        SELECT original_frame
        FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (payload_id, month),
    ).fetchall()


def test_safe_mqtt_envelope_after_ingress_filter(conn, ctx):
    conn.execute("SET ROLE sjv_collector")
    require_collector(conn)
    received = ctx["received"]
    def allow_frame_for(seq):
        return format_b_frame(ALLOW_ID, acc=seq & 0xFF, payload=bytes((0x90, seq & 0xFF)))

    def reject_frame_for(seq):
        return format_b_frame(UNKNOWN_ID, acc=seq & 0xFF, payload=bytes((0x91, seq & 0xFF)))

    allow_frame = allow_frame_for(901)
    reject_frame = reject_frame_for(903)
    isolated_frame = reject_frame_for(905)

    clean_raw = json.dumps(valid_body(allow_frame.hex(), seq=901)).encode("utf-8")
    clean = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=clean_raw,
        received_at=received,
    )
    if not clean.tx1_committed:
        fail("clean ALLOW batch must commit TX1")
    clean_payload = _stored_payload(conn, clean.payload_id, clean.payload_partition_month)
    if clean_payload != clean_raw:
        fail("clean ALLOW batch must keep original MQTT bytes")
    clean_items = _item_frames(conn, clean.payload_id, clean.payload_partition_month)
    if len(clean_items) != 1 or bytes(clean_items[0][3]) != allow_frame:
        fail("clean ALLOW frame including CRC was not stored unchanged")
    clean_eval = evaluate_accepted_telegrams_delivery(conn, clean)
    if not clean_eval.evaluations or clean_eval.evaluations[0].receipt_status != "accepted":
        fail(f"clean ALLOW TX2 failed: {clean_eval.evaluations!r}")

    mixed_allow = allow_frame_for(902)
    mixed_body = valid_body(mixed_allow.hex(), seq=902)
    mixed_body["items"].append(valid_body(reject_frame.hex(), seq=903)["items"][0])
    mixed_raw = json.dumps(mixed_body).encode("utf-8")
    before_mixed_payloads = payload_count(conn)
    mixed = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=mixed_raw,
        received_at=received,
    )
    if payload_count(conn) != before_mixed_payloads + 1 or mixed.item_count != 1:
        fail(f"ALLOW+REJECT must store one payload and one item: {mixed!r}")
    mixed_payload = _stored_payload(conn, mixed.payload_id, mixed.payload_partition_month)
    if mixed_payload == mixed_raw:
        fail("mixed batch stored the unfiltered MQTT body")
    stored_mixed = json.loads(mixed_payload.decode("utf-8"))
    if stored_mixed.get("v") != 1 or "tx" not in stored_mixed or len(stored_mixed["items"]) != 1:
        fail(f"safe envelope lost ESP fields: {stored_mixed!r}")
    if stored_mixed["items"][0]["frame"] != mixed_allow.hex():
        fail("allowed frame hex including CRC changed in the stored envelope")
    _assert_absent(
        mixed_payload,
        (reject_frame.hex(), UNKNOWN_ID, f"{INSTANCE}-17-903"),
        "mixed stored envelope",
    )
    mixed_items = _item_frames(conn, mixed.payload_id, mixed.payload_partition_month)
    if len(mixed_items) != 1 or mixed_items[0][0] != 0 or bytes(mixed_items[0][3]) != mixed_allow:
        fail(f"TX1 item CRC/index mismatch: {mixed_items!r}")
    mixed_eval = evaluate_accepted_telegrams_delivery(conn, mixed)
    mixed_ack = {row.msg_key: row.status for row in mixed_eval.application_ack.results}
    if mixed_ack != {f"{INSTANCE}-17-902": "accepted", f"{INSTANCE}-17-903": "unknown_meter"}:
        fail(f"ALLOW+REJECT ACK mismatch: {mixed_ack!r}")
    for frame in _receipt_frames(conn, mixed.payload_id, mixed.payload_partition_month):
        if frame[0] is not None and bytes(frame[0]) == reject_frame:
            fail("rejected frame stored on ingest_receipts")

    isolated_allow = allow_frame_for(904)
    isolated_mix = valid_body(isolated_allow.hex(), seq=904)
    isolated_item = valid_body(isolated_frame.hex(), seq=905, include_msg_key=False)["items"][0]
    isolated_mix["items"].append(isolated_item)
    isolated_raw = json.dumps(isolated_mix).encode("utf-8")
    isolated_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=isolated_raw,
        received_at=received,
    )
    if not isolated_accepted.tx1_committed or isolated_accepted.isolated_count != 1:
        fail(f"ALLOW+isolated must keep ALLOW item: {isolated_accepted!r}")
    isolated_payload = _stored_payload(
        conn,
        isolated_accepted.payload_id,
        isolated_accepted.payload_partition_month,
    )
    _assert_absent(
        isolated_payload,
        (isolated_frame.hex(), UNKNOWN_ID),
        "ALLOW+isolated stored envelope",
    )
    if len(_item_frames(conn, isolated_accepted.payload_id, isolated_accepted.payload_partition_month)) != 1:
        fail("isolated item entered ingest_payload_items")
    isolated_eval = evaluate_accepted_telegrams_delivery(conn, isolated_accepted)
    isolated_keys = [row.msg_key for row in isolated_eval.application_ack.results]
    if isolated_keys != [f"{INSTANCE}-17-904"]:
        fail(f"isolated mix ACK must omit the isolated item: {isolated_keys!r}")

    triple_allow = allow_frame_for(906)
    triple_reject = reject_frame_for(907)
    triple_isolated = reject_frame_for(908)
    triple = valid_body(triple_allow.hex(), seq=906)
    triple["items"].append(valid_body(triple_reject.hex(), seq=907)["items"][0])
    triple["items"].append(
        valid_body(triple_isolated.hex(), seq=908, include_msg_key=False)["items"][0]
    )
    triple_raw = json.dumps(triple).encode("utf-8")
    triple_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=triple_raw,
        received_at=received,
    )
    triple_eval = evaluate_accepted_telegrams_delivery(conn, triple_accepted)
    triple_ack = {row.msg_key: row.status for row in triple_eval.application_ack.results}
    if triple_ack != {
        f"{INSTANCE}-17-906": "accepted",
        f"{INSTANCE}-17-907": "unknown_meter",
    }:
        fail(f"triple mix ACK must contain only canonical keys: {triple_ack!r}")
    triple_payload = _stored_payload(
        conn, triple_accepted.payload_id, triple_accepted.payload_partition_month
    )
    triple_json = json.loads(triple_payload.decode("utf-8"))
    if len(triple_json["items"]) != 1 or triple_json["items"][0]["msg_key"] != f"{INSTANCE}-17-906":
        fail("triple mix envelope must contain only the allowed item")
    _assert_absent(
        triple_payload,
        (
            triple_reject.hex(),
            triple_isolated.hex(),
            UNKNOWN_ID,
            f"{INSTANCE}-17-907",
        ),
        "triple mix stored envelope",
    )

    recover_allow = allow_frame_for(909)
    recover_reject = reject_frame_for(910)
    recover_body = valid_body(recover_allow.hex(), seq=909)
    recover_body["items"].append(valid_body(recover_reject.hex(), seq=910)["items"][0])
    recover_raw = json.dumps(recover_body).encode("utf-8")
    recover_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=recover_raw,
        received_at=received,
    )
    loaded = load_envelope(
        conn, recover_accepted.payload_id, recover_accepted.payload_partition_month
    )
    if loaded.original != _stored_payload(
        conn, recover_accepted.payload_id, recover_accepted.payload_partition_month
    ):
        fail("restore.load_envelope did not return the stored safe envelope")
    if len(loaded.items) != 1 or loaded.items[0].frame.original != recover_allow:
        fail("restore did not load the allowed frame including CRC")
    _assert_absent(loaded.original, (recover_reject.hex(), UNKNOWN_ID), "restored envelope")
    recover_month(conn, recover_accepted.payload_partition_month, batch_size=50)
    recovered_receipts = conn.execute(
        """
        SELECT count(*) FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (recover_accepted.payload_id, recover_accepted.payload_partition_month),
    ).fetchone()[0]
    if recovered_receipts != 1:
        fail("recovery after TX1 without TX2 must finish only the allowed item")
    if len(_item_frames(conn, recover_accepted.payload_id, recover_accepted.payload_partition_month)) != 1:
        fail("recovery created an extra stored item")

    first_repeat = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=mixed_raw,
        received_at=received,
    )
    first_repeat_eval = evaluate_accepted_telegrams_delivery(conn, first_repeat)
    stored_repeat_items = _item_frames(
        conn, first_repeat.payload_id, first_repeat.payload_partition_month
    )
    keys_by_index = {row[0]: row[1] for row in stored_repeat_items}
    first_repeat_status = {
        keys_by_index[row.item_index]: row.receipt_status
        for row in first_repeat_eval.evaluations
    }
    if (
        len(stored_repeat_items) != 1
        or stored_repeat_items[0][0] != 0
        or stored_repeat_items[0][1] != f"{INSTANCE}-17-902"
    ):
        fail(
            "redelivery after ingress filter must keep one stored item "
            f"item_index=0 msg_key={INSTANCE}-17-902: {stored_repeat_items!r}"
        )
    if first_repeat_status.get(f"{INSTANCE}-17-902") != "duplicate_delivery":
        fail(f"redelivery must keep R20 duplicate rules: {first_repeat_status!r}")
    repeat_payload = _stored_payload(
        conn, first_repeat.payload_id, first_repeat.payload_partition_month
    )
    if hashlib.sha256(repeat_payload).digest() == hashlib.sha256(mixed_raw).digest():
        fail("stored envelope hash must describe stored bytes, not the unfiltered body")
    _assert_absent(repeat_payload, (reject_frame.hex(), UNKNOWN_ID), "redelivered envelope")
    key_row = conn.execute(
        """
        SELECT item_index, outcome
        FROM ingest_message_keys
        WHERE ingest_source_id = %s
          AND msg_key_namespace = 'mqtt'
          AND msg_key = %s
        """,
        (ctx["source_id"], f"{INSTANCE}-17-902"),
    ).fetchone()
    if key_row != (0, "accepted"):
        fail(f"R20 identity must stay (source, mqtt, msg_key, 0): {key_row!r}")

    isolated_only = valid_body(isolated_frame.hex(), seq=911, include_msg_key=False)
    isolated_only_raw = json.dumps(isolated_only).encode("utf-8")
    before_isolated = _forbidden_counts(conn)
    isolated_only_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=isolated_only_raw,
        received_at=received,
    )
    isolated_only_eval = evaluate_accepted_telegrams_delivery(conn, isolated_only_accepted)
    if isolated_only_accepted.tx1_committed or isolated_only_eval.application_ack is not None:
        fail("isolated-only batch must not TX1 or Application ACK")
    after_isolated = _forbidden_counts(conn)
    if after_isolated != before_isolated:
        fail(f"isolated-only wrote durable rows: {before_isolated} -> {after_isolated}")
    follow = json.dumps(valid_body(allow_frame_for(912).hex(), seq=912)).encode("utf-8")
    follow_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=follow,
        received_at=received,
    )
    if not follow_accepted.tx1_committed:
        fail("valid message after isolated-only batch was not processed")
    follow_payload = _stored_payload(
        conn, follow_accepted.payload_id, follow_accepted.payload_partition_month
    )
    if follow_payload != follow:
        fail("follow-up clean ALLOW batch must keep original MQTT bytes")
    evaluate_accepted_telegrams_delivery(conn, follow_accepted)

    after = _forbidden_counts(conn)
    if after["ingest_rejections"] != before_isolated["ingest_rejections"]:
        fail("safe envelope path wrote ingest_rejections")
    if after["unknown_meter_sightings"] != before_isolated["unknown_meter_sightings"]:
        fail("safe envelope path wrote unknown_meter_sightings")
    print("PASS safe MQTT envelope stores only allowed telegrams")


def assert_tx2_fixture_matches_implementation(conn, ctx, received_at, *, expect_too_old):
    meter = bootstrap(
        conn,
        """
        SELECT meters.id, meters.status, installations.id
        FROM meters
        JOIN meter_installations AS installations
          ON installations.meter_id = meters.id
         AND installations.removed_at IS NULL
        WHERE meters.wmbus_id = %s
        """,
        (ALLOW_ID,),
    ).fetchone()
    if meter is None or meter[1] != "active":
        fail(f"TX2 fixture meter is missing or inactive: {meter!r}")
    boot = bootstrap(
        conn,
        """
        SELECT epoch_est
        FROM device_boots
        WHERE device_id = %s AND instance_id = %s AND boot_counter = 17
        """,
        (ctx["device_id"], INSTANCE),
    ).fetchone()
    if boot is None:
        fail("TX2 fixture boot epoch is missing")
    captured = boot[0] + timedelta(milliseconds=1000)
    age = received_at - captured
    if expect_too_old:
        if age <= MAX_MESSAGE_AGE:
            fail(f"too_old fixture age {age} is not greater than {MAX_MESSAGE_AGE}")
    elif age > MAX_MESSAGE_AGE or captured - received_at > timedelta(minutes=5):
        fail(f"accepted fixture capture window is invalid: age={age}")
    month = date(received_at.year, received_at.month, 1)
    for parent in ("ingest_payloads", "ingest_receipts"):
        partition = bootstrap(
            conn,
            """
            SELECT 1
            FROM pg_class
            WHERE relname = %s
            """,
            (f"{parent}_p{month:%Y%m}",),
        ).fetchone()
        if partition is None:
            fail(f"missing {parent} partition for {month}")


def test_r7_and_tx2_do_not_write_rejections(conn, ctx):
    before = rejection_count(conn)
    unknown_raw = json.dumps(
        valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=21)
    ).encode("utf-8")
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=unknown_raw,
        received_at=ctx["received"],
    )
    if accepted.payload_id is not None:
        fail("unknown meter must not enter TX1")
    if rejection_count(conn) != before:
        fail("R7 unknown meter wrote ingest_rejections")

    crc_raw = json.dumps(
        valid_body(header_only_frame(ALLOW_ID).hex(), seq=22)
    ).encode("utf-8")
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=crc_raw,
        received_at=ctx["received"],
    )
    if accepted.payload_id is None:
        fail("known meter CRC path must reach TX1")
    evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
    if not evaluated.evaluations or evaluated.evaluations[0].receipt_status != "crc_error":
        fail(f"expected crc_error receipt, got {evaluated.evaluations!r}")
    if rejection_count(conn) != before:
        fail("TX2 crc_error wrote ingest_rejections")

    good = format_b_frame(
        ALLOW_ID,
        acc=23,
        payload=bytes((0x90, 23)),
    )
    first_raw = json.dumps(valid_body(good.hex(), seq=23)).encode("utf-8")
    assert_tx2_fixture_matches_implementation(
        conn, ctx, ctx["received"], expect_too_old=False
    )
    existing_key = bootstrap(
        conn,
        """
        SELECT 1
        FROM ingest_message_keys
        WHERE ingest_source_id = %s
          AND msg_key = %s
        """,
        (ctx["source_id"], f"{INSTANCE}-17-23"),
    ).fetchone()
    if existing_key:
        fail("TX2 first delivery msg_key is already present")
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=first_raw,
        received_at=ctx["received"],
    )
    evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
    if not evaluated.evaluations:
        fail("valid frame must produce a TX2 receipt")
    first_status = evaluated.evaluations[0].receipt_status
    if first_status != "accepted":
        fail(f"first CRC-valid delivery must be accepted, got {first_status!r}")
    second_raw = json.dumps(valid_body(good.hex(), seq=23)).encode("utf-8")
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=second_raw,
        received_at=ctx["received"],
    )
    evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
    statuses = {row.receipt_status for row in evaluated.evaluations}
    if statuses != {"duplicate_delivery"}:
        fail(f"repeat delivery must be duplicate_delivery, got {statuses!r}")
    if rejection_count(conn) != before:
        fail(f"TX2 receipts wrote ingest_rejections after statuses {statuses!r}")

    old_received = ctx["received"]
    too_old_received = old_received + timedelta(days=40)
    old_raw = json.dumps(valid_body(format_b_frame(ALLOW_ID, acc=0x12).hex(), seq=24)).encode(
        "utf-8"
    )
    assert_tx2_fixture_matches_implementation(
        conn, ctx, too_old_received, expect_too_old=True
    )
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=old_raw,
        received_at=too_old_received,
    )
    if accepted.payload_id is None:
        fail("too_old path must reach TX1 before TX2")
    evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
    if not evaluated.evaluations or evaluated.evaluations[0].receipt_status != "too_old":
        fail(f"expected too_old receipt, got {evaluated.evaluations!r}")
    if rejection_count(conn) != before:
        fail("TX2 too_old path wrote ingest_rejections")
    print("PASS R7 and TX2 receipts do not write ingest_rejections")


def restore_endpoint_limits(conn):
    bootstrap(
        conn,
        """
        UPDATE ingest_endpoints
        SET max_payload_bytes = NULL, max_batch_items = NULL
        WHERE code = 'esp-mqtt'
        """,
    )


def restore_rejection_grants(conn):
    bootstrap(conn, "GRANT SELECT, INSERT ON ingest_rejections TO sjv_collector")


def restore_endpoint_select(conn):
    bootstrap(conn, "REVOKE SELECT ON ingest_endpoints FROM sjv_collector")
    bootstrap(conn, "GRANT SELECT ON ingest_endpoints TO sjv_collector")


def cleanup_commit_fail_objects(conn):
    bootstrap(
        conn,
        "DROP TRIGGER IF EXISTS sjv_test_mqtt_enqueue_commit_fail ON ingest_rejections",
    )
    bootstrap(conn, "DROP TABLE IF EXISTS sjv_test_mqtt_commit_fail CASCADE")
    bootstrap(conn, "DROP FUNCTION IF EXISTS sjv_test_mqtt_enqueue_commit_fail()")
    bootstrap(conn, "DROP FUNCTION IF EXISTS sjv_test_mqtt_fail_commit()")


def cleanup_unmatched_23505_objects(conn):
    bootstrap(
        conn,
        "DROP TRIGGER IF EXISTS sjv_test_mqtt_raise_23505 ON ingest_rejections",
    )
    bootstrap(conn, "DROP FUNCTION IF EXISTS sjv_test_mqtt_raise_23505()")


def quote_catalog_sequence(schema, name):
    allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
    if (
        not schema
        or not name
        or any(ch not in allowed for ch in schema)
        or any(ch not in allowed for ch in name)
    ):
        fail(f"refusing unexpected sequence identifier {schema!r}.{name!r}")
    return sql.Identifier(schema, name)


def load_identity_sequence_state(conn):
    seq = bootstrap(
        conn,
        "SELECT pg_get_serial_sequence('public.ingest_rejections', 'id')",
    ).fetchone()[0]
    if not seq:
        fail("ingest_rejections identity sequence is missing")
    catalog = bootstrap(
        conn,
        """
        SELECT n.nspname, c.relname, s.seqstart
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_sequence AS s ON s.seqrelid = c.oid
        JOIN pg_depend AS d ON d.objid = c.oid
        JOIN pg_class AS tbl ON tbl.oid = d.refobjid
        JOIN pg_attribute AS a
          ON a.attrelid = tbl.oid
         AND a.attnum = d.refobjsubid
        WHERE c.oid = to_regclass(%s)
          AND c.relkind = 'S'
          AND tbl.oid = 'public.ingest_rejections'::regclass
          AND a.attname = 'id'
        """,
        (seq,),
    ).fetchone()
    if catalog is None:
        fail(f"could not resolve ingest_rejections identity sequence {seq!r}")
    schema, name, start_value = catalog
    quoted = quote_catalog_sequence(schema, name)
    state = bootstrap(
        conn,
        sql.SQL("SELECT last_value, is_called FROM {}").format(quoted),
    ).fetchone()
    if state is None or state[0] is None or state[1] is None:
        fail(f"could not read identity sequence state for {schema}.{name}")
    last_value, is_called = state
    return f"{schema}.{name}", (last_value, is_called, start_value)


def test_null_fk_rejection_and_repeat(conn):
    raw = b"null-fk-" + RUN.encode("ascii")
    topic = "sjv/v1/dev/ESP-UNKNOWN-" + RUN + "/telegrams"
    digest = mqtt_delivery_sha256(topic, raw)
    first = write_mqtt_rejection(
        conn,
        topic=topic,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="auth_failed",
    )
    second = write_mqtt_rejection(
        conn,
        topic=topic,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        reason="auth_failed",
    )
    row = load_detail(conn, digest)
    if row is None:
        fail("NULL FK rejection was not stored")
    if row[6] is not None or row[7] is not None or row[8] is not None:
        fail(f"expected NULL identity FKs, got {row!r}")
    if first.created is False or second.created or second.rejection_id != first.rejection_id:
        fail("NULL FK repeat must reuse the same hash row")
    if rejection_count(conn, digest) != 1:
        fail("NULL FK repeat inserted a second rejection")
    print("PASS rejection without device/source/endpoint FK + hash idempotence")


def test_unknown_inactive_mismatch_and_missing_source(conn, ctx):
    unknown = f"ESP-MISSING-{RUN}"
    unknown_topic = f"sjv/v1/dev/{unknown}/telegrams"
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=31)).encode("utf-8")
    digest = mqtt_delivery_sha256(unknown_topic, raw)
    before_payloads = payload_count(conn)
    try:
        accept_telegrams_delivery(
            conn,
            topic=unknown_topic,
            device_code=unknown,
            raw=raw,
            received_at=datetime.now(timezone.utc),
        )
    except UnknownDeviceError:
        pass
    except AuthResolveError:
        fail("unknown device must stay UnknownDeviceError")
    else:
        fail("unknown device must fail")
    row = load_detail(conn, digest)
    if row is not None:
        fail(f"unknown device must not write ingest_rejections: {row!r}")
    if payload_count(conn) != before_payloads:
        fail("unknown device created ingest_payloads")

    mismatch_raw = json.dumps(
        valid_body(format_b_frame(ALLOW_ID).hex(), seq=32)
    ).encode("utf-8")
    mismatch_topic = OTHER_TOPIC
    digest = mqtt_delivery_sha256(mismatch_topic, mismatch_raw)
    try:
        accept_telegrams_delivery(
            conn,
            topic=mismatch_topic,
            device_code=DEVICE,
            raw=mismatch_raw,
            received_at=datetime.now(timezone.utc),
        )
    except AuthResolveError:
        pass
    else:
        fail("topic mismatch must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"topic mismatch must write auth_failed: {row!r}")
    if row[6] == ctx["device_id"]:
        # Authenticated device may be filled; the foreign topic device must not.
        pass
    foreign = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (OTHER_DEVICE,)
    ).fetchone()
    if foreign and row[6] == foreign[0]:
        fail("topic mismatch filled the foreign topic device FK")

    inactive = f"ESP-REJ-OFF-{RUN}"
    inactive_topic = f"sjv/v1/dev/{inactive}/telegrams"
    inactive_raw = json.dumps(
        valid_body(format_b_frame(ALLOW_ID).hex(), seq=33)
    ).encode("utf-8")
    digest = mqtt_delivery_sha256(inactive_topic, inactive_raw)
    inactive_id = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (inactive,)
    ).fetchone()[0]
    before_payloads = payload_count(conn)
    before_items = conn.execute("SELECT count(*) FROM ingest_payload_items").fetchone()[0]
    before_raw = conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0]
    try:
        accept_telegrams_delivery(
            conn,
            topic=inactive_topic,
            device_code=inactive,
            raw=inactive_raw,
            received_at=datetime.now(timezone.utc),
        )
    except InactiveDeviceError as exc:
        if exc.status != "disabled":
            fail(f"disabled device status mismatch: {exc.status!r}")
    except UnknownDeviceError:
        fail("disabled device must not be UnknownDeviceError")
    else:
        fail("disabled device must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"disabled device must write auth_failed: {row!r}")
    assert_safe_detail(row[5], inactive_raw)
    blob = json.dumps(row[5])
    frame_hex = format_b_frame(ALLOW_ID).hex()
    if ALLOW_ID in blob or frame_hex in blob or "crc" in blob.lower():
        fail("disabled rejection detail stored telegram content")
    if row[2] is not None:
        fail("disabled rejection stored payload_id")
    if row[6] not in (None, inactive_id):
        fail(f"disabled device FK must be NULL or the found device: {row!r}")
    if payload_count(conn) != before_payloads:
        fail("disabled device created ingest_payloads")
    if conn.execute("SELECT count(*) FROM ingest_payload_items").fetchone()[0] != before_items:
        fail("disabled device created ingest_payload_items")
    if conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0] != before_raw:
        fail("disabled device created raw_telegrams")

    revoked = f"ESP-REJ-REV-{RUN}"
    revoked_topic = f"sjv/v1/dev/{revoked}/telegrams"
    revoked_raw = json.dumps(
        valid_body(format_b_frame(ALLOW_ID).hex(), seq=35)
    ).encode("utf-8")
    digest = mqtt_delivery_sha256(revoked_topic, revoked_raw)
    revoked_id = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (revoked,)
    ).fetchone()[0]
    try:
        accept_telegrams_delivery(
            conn,
            topic=revoked_topic,
            device_code=revoked,
            raw=revoked_raw,
            received_at=datetime.now(timezone.utc),
        )
    except InactiveDeviceError as exc:
        if exc.status != "revoked":
            fail(f"revoked device status mismatch: {exc.status!r}")
    except UnknownDeviceError:
        fail("revoked device must not be UnknownDeviceError")
    else:
        fail("revoked device must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"revoked device must write auth_failed: {row!r}")
    assert_safe_detail(row[5], revoked_raw)
    if row[6] not in (None, revoked_id):
        fail(f"revoked device FK must be NULL or the found device: {row!r}")
    if payload_count(conn) != before_payloads:
        fail("revoked device created ingest_payloads")

    orphan = f"ESP-NOSOURCE-{RUN}"
    ensure_device(conn, orphan, status="active")
    orphan_topic = f"sjv/v1/dev/{orphan}/telegrams"
    orphan_raw = json.dumps(
        valid_body(format_b_frame(ALLOW_ID).hex(), seq=34)
    ).encode("utf-8")
    digest = mqtt_delivery_sha256(orphan_topic, orphan_raw)
    orphan_id = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (orphan,)
    ).fetchone()[0]
    try:
        accept_telegrams_delivery(
            conn,
            topic=orphan_topic,
            device_code=orphan,
            raw=orphan_raw,
            received_at=datetime.now(timezone.utc),
        )
    except AuthResolveError:
        pass
    else:
        fail("missing ingest_source must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"missing ingest_source must write auth_failed: {row!r}")
    if row[8] is not None:
        fail(f"missing ingest_source must keep source FK NULL: {row!r}")
    if row[6] not in (None, orphan_id):
        fail(f"missing ingest_source device FK must be unique or NULL: {row!r}")
    print("PASS unknown/mismatch/disabled/revoked/missing-source identity rules")


def test_ambiguous_bindings_write_null_fk(conn):
    raw = b"ambiguous-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)

    class AmbiguousConn:
        autocommit = True

        def transaction(self):
            return conn.transaction()

        def execute(self, query, params=None):
            sql = query if isinstance(query, str) else str(query)
            if "FROM ingest_endpoints" in sql and "max_payload_bytes" not in sql:
                result = MagicRows([(1,), (2,)])
                return result
            if "FROM devices" in sql:
                return MagicRows([(11,), (12,)])
            if "FROM ingest_sources" in sql:
                return MagicRows([(21,), (22,)])
            if params is None:
                return conn.execute(query)
            return conn.execute(query, params)

    from sjv_ingest.mqtt_rejection import persist_pre_tx1_mqtt_rejection

    persist_pre_tx1_mqtt_rejection(
        AmbiguousConn(),
        topic=TOPIC,
        device_code=DEVICE,
        raw=raw,
        received_at=datetime.now(timezone.utc),
        exc=AuthResolveError("ambiguous active device for device_code"),
    )
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"ambiguous identity must still write rejection: {row!r}")
    if row[6] is not None or row[7] is not None or row[8] is not None:
        fail(f"ambiguous identity must keep FK NULL: {row!r}")
    print("PASS ambiguous bindings write rejection with NULL FK")


class MagicRows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


def test_endpoint_limits(conn, ctx):
    try:
        _test_endpoint_limits(conn, ctx)
    finally:
        restore_endpoint_limits(conn)
        conn.execute("SET ROLE sjv_collector")
    print("PASS endpoint limits NULL/positive/zero/negative")


def _test_endpoint_limits(conn, ctx):
    checks = bootstrap(
        conn,
        """
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.ingest_endpoints'::regclass
          AND pg_get_constraintdef(oid) ILIKE '%max_payload_bytes%'
        """,
    ).fetchall()
    batch_checks = bootstrap(
        conn,
        """
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.ingest_endpoints'::regclass
          AND pg_get_constraintdef(oid) ILIKE '%max_batch_items%'
        """,
    ).fetchall()
    if checks or batch_checks:
        fail(f"unexpected limit CHECK constraints: {checks!r} {batch_checks!r}")

    restore_endpoint_limits(conn)
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=41)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before_payloads = payload_count(conn)
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=raw,
        received_at=ctx["received"],
    )
    if accepted.payload_id is None:
        fail("NULL limits must not block a valid delivery")
    if rejection_count(conn, digest) != 0:
        fail("NULL limits wrote a rejection")

    bootstrap(
        conn,
        "UPDATE ingest_endpoints SET max_payload_bytes = %s WHERE code = 'esp-mqtt'",
        (len(raw),),
    )
    at_limit = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=raw,
        received_at=ctx["received"],
    )
    if at_limit.payload_id is None:
        fail("payload at max_payload_bytes must pass")

    over = raw + b" "
    over_digest = mqtt_delivery_sha256(TOPIC, over)
    try:
        accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=over,
            received_at=ctx["received"],
        )
    except Exception as exc:
        if type(exc).__name__ != "PayloadTooLargeError":
            fail(f"oversize payload must raise PayloadTooLargeError, got {exc!r}")
    else:
        fail("oversize payload must fail")
    row = load_detail(conn, over_digest)
    if row is None or row[0] != "payload_too_large":
        fail(f"oversize payload must write payload_too_large: {row!r}")

    restore_endpoint_limits(conn)
    bootstrap(
        conn,
        "UPDATE ingest_endpoints SET max_batch_items = 1 WHERE code = 'esp-mqtt'",
    )
    one = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=42)).encode("utf-8")
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=one,
        received_at=ctx["received"],
    )
    if accepted.payload_id is None:
        fail("batch at max_batch_items must pass")

    two_body = valid_body(format_b_frame(ALLOW_ID).hex(), seq=43)
    second = dict(two_body["items"][0])
    second["msg_key"] = f"{INSTANCE}-17-44"
    two_body["items"] = [two_body["items"][0], second]
    two = json.dumps(two_body).encode("utf-8")
    two_digest = mqtt_delivery_sha256(TOPIC, two)
    try:
        accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=two,
            received_at=ctx["received"],
        )
    except Exception as exc:
        if type(exc).__name__ != "PayloadTooLargeError":
            fail(f"oversize batch must raise PayloadTooLargeError, got {exc!r}")
    else:
        fail("oversize batch must fail")
    row = load_detail(conn, two_digest)
    if row is None or row[0] != "payload_too_large":
        fail(f"oversize batch must write payload_too_large: {row!r}")

    for bad in (0, -1):
        restore_endpoint_limits(conn)
        bootstrap(
            conn,
            """
            UPDATE ingest_endpoints
            SET max_payload_bytes = %s, max_batch_items = %s
            WHERE code = 'esp-mqtt'
            """,
            (bad, bad),
        )
        probe = json.dumps(
            valid_body(format_b_frame(ALLOW_ID).hex(), seq=50 + abs(bad))
        ).encode("utf-8")
        probe_digest = mqtt_delivery_sha256(TOPIC, probe)
        try:
            accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=probe,
                received_at=ctx["received"],
            )
        except Exception as exc:
            if type(exc).__name__ != "EndpointLimitInvariantError":
                fail(f"limit {bad} must fail closed without guessing, got {exc!r}")
        else:
            fail(f"limit {bad} must not be treated as unlimited")
        if rejection_count(conn, probe_digest) != 0:
            fail(f"limit {bad} must not invent payload_too_large")

    restore_endpoint_limits(conn)
    bootstrap(
        conn,
        "UPDATE ingest_endpoints SET max_payload_bytes = %s WHERE code = 'esp-mqtt'",
        (len(raw) + 8,),
    )
    under = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=61)).encode("utf-8")
    if len(under) >= len(raw) + 8:
        fail("under-limit payload fixture is not shorter than the positive limit")
    under_accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=under,
        received_at=ctx["received"],
    )
    if under_accepted.payload_id is None:
        fail("payload under a positive max_payload_bytes must pass")

    restore_endpoint_limits(conn)
    bootstrap(
        conn,
        "UPDATE ingest_endpoints SET max_batch_items = 2 WHERE code = 'esp-mqtt'",
    )
    one_under = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=62)).encode("utf-8")
    under_batch = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=one_under,
        received_at=ctx["received"],
    )
    if under_batch.payload_id is None:
        fail("batch under max_batch_items > 1 must pass")

    independent = (
        ("max_payload_bytes", 0, 71),
        ("max_payload_bytes", -1, 72),
        ("max_batch_items", 0, 73),
        ("max_batch_items", -1, 74),
    )
    for column, bad, seq in independent:
        restore_endpoint_limits(conn)
        if column == "max_payload_bytes":
            bootstrap(
                conn,
                "UPDATE ingest_endpoints SET max_payload_bytes = %s WHERE code = 'esp-mqtt'",
                (bad,),
            )
        else:
            bootstrap(
                conn,
                "UPDATE ingest_endpoints SET max_batch_items = %s WHERE code = 'esp-mqtt'",
                (bad,),
            )
        probe = json.dumps(
            valid_body(format_b_frame(ALLOW_ID).hex(), seq=seq)
        ).encode("utf-8")
        probe_digest = mqtt_delivery_sha256(TOPIC, probe)
        before_tx1 = payload_count(conn)
        try:
            accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=probe,
                received_at=ctx["received"],
            )
        except Exception as exc:
            if type(exc).__name__ != "EndpointLimitInvariantError":
                fail(f"{column}={bad} must fail closed without guessing, got {exc!r}")
        else:
            fail(f"{column}={bad} must not be treated as unlimited")
        if rejection_count(conn, probe_digest) != 0:
            fail(f"{column}={bad} must not invent ingest_rejections")
        if payload_count(conn) != before_tx1:
            fail(f"{column}={bad} started TX1")

    restore_endpoint_limits(conn)
    if payload_count(conn) < before_payloads:
        fail("limit tests lost payload rows")


def test_utc_month_boundary_explicit(conn):
    require_collector(conn)
    november = date(2026, 11, 1)
    december = date(2026, 12, 1)
    ensure_partition(conn, november)
    ensure_partition(conn, december)

    last_november = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc)
    first_december = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    raw = b"utc-boundary-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)

    written = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=last_november,
        reason="unparseable",
        device_code=DEVICE,
    )
    if written.partition_month != november:
        fail(f"2026-11-30T23:59:59Z must use partition {november}, got {written.partition_month}")
    retry = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=raw,
        received_at=first_december,
        reason="unparseable",
        device_code=DEVICE,
    )
    if retry.created or retry.rejection_id != written.rejection_id:
        fail(f"2026-12-01T00:00:00Z retry must reuse November row: {retry!r}")
    if retry.partition_month != november:
        fail(f"month-boundary lookup must return November partition, got {retry.partition_month}")
    if rejection_count(conn, digest) != 1:
        fail("UTC month-boundary retry inserted a second rejection")

    december_raw = b"utc-december-" + RUN.encode("ascii")
    december_row = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=december_raw,
        received_at=first_december,
        reason="unparseable",
        device_code=DEVICE,
    )
    if december_row.partition_month != december:
        fail(
            "2026-12-01T00:00:00Z must use partition "
            f"{december}, got {december_row.partition_month}"
        )

    plus_one = timezone(timedelta(hours=1))
    offset_to_november = datetime(2026, 12, 1, 0, 30, 0, tzinfo=plus_one)
    if offset_to_november.astimezone(timezone.utc) != datetime(
        2026, 11, 30, 23, 30, 0, tzinfo=timezone.utc
    ):
        fail("offset fixture does not convert into November UTC")
    offset_raw = b"utc-offset-nov-" + RUN.encode("ascii")
    offset_row = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=offset_raw,
        received_at=offset_to_november,
        reason="unparseable",
        device_code=DEVICE,
    )
    if offset_row.partition_month != november:
        fail(
            "non-zero offset that becomes November UTC must use "
            f"{november}, got {offset_row.partition_month}"
        )

    minus_one = timezone(timedelta(hours=-1))
    offset_to_december = datetime(2026, 11, 30, 23, 30, 0, tzinfo=minus_one)
    if offset_to_december.astimezone(timezone.utc) != datetime(
        2026, 12, 1, 0, 30, 0, tzinfo=timezone.utc
    ):
        fail("offset fixture does not convert into December UTC")
    offset_dec_raw = b"utc-offset-dec-" + RUN.encode("ascii")
    offset_dec_row = write_mqtt_rejection(
        conn,
        topic=TOPIC,
        raw=offset_dec_raw,
        received_at=offset_to_december,
        reason="unparseable",
        device_code=DEVICE,
    )
    if offset_dec_row.partition_month != december:
        fail(
            "non-zero offset that becomes December UTC must use "
            f"{december}, got {offset_dec_row.partition_month}"
        )
    print("PASS explicit UTC month boundary and offset conversion")


def test_commit_failure_rolls_back(conn):
    require_collector(conn)
    probe_raw = b"commit-probe-" + RUN.encode("ascii")
    fail_raw = b"commit-fail-" + RUN.encode("ascii")
    probe_digest = mqtt_delivery_sha256(TOPIC, probe_raw)
    fail_digest = mqtt_delivery_sha256(TOPIC, fail_raw)

    def setup():
        cleanup_commit_fail_objects(conn)
        bootstrap(
            conn,
            """
            CREATE TABLE sjv_test_mqtt_commit_fail (
                id bigserial PRIMARY KEY
            )
            """,
        )
        bootstrap(
            conn,
            """
            CREATE FUNCTION sjv_test_mqtt_enqueue_commit_fail()
            RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = public
            AS $$
            BEGIN
                INSERT INTO sjv_test_mqtt_commit_fail DEFAULT VALUES;
                RETURN NEW;
            END;
            $$
            """,
        )
        bootstrap(
            conn,
            """
            CREATE TRIGGER sjv_test_mqtt_enqueue_commit_fail
            AFTER INSERT ON ingest_rejections
            FOR EACH ROW
            EXECUTE FUNCTION sjv_test_mqtt_enqueue_commit_fail()
            """,
        )

    def body():
        require_collector(conn)
        written = write_mqtt_rejection(
            conn,
            topic=TOPIC,
            raw=probe_raw,
            received_at=datetime.now(timezone.utc),
            reason="unparseable",
            device_code=DEVICE,
        )
        if not written.created or rejection_count(conn, probe_digest) != 1:
            fail("enqueue-only INSERT/COMMIT must succeed before the deferred trigger exists")
        helper_rows = bootstrap(
            conn, "SELECT count(*) FROM sjv_test_mqtt_commit_fail"
        ).fetchone()[0]
        if helper_rows != 1:
            fail("enqueue-only INSERT did not commit the helper row")

        bootstrap(
            conn,
            "DROP TRIGGER IF EXISTS sjv_test_mqtt_enqueue_commit_fail ON ingest_rejections",
        )
        bootstrap(
            conn,
            """
            CREATE FUNCTION sjv_test_mqtt_fail_commit()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'forced mqtt rejection commit failure';
            END;
            $$
            """,
        )
        bootstrap(
            conn,
            """
            CREATE CONSTRAINT TRIGGER sjv_test_mqtt_fail_commit
            AFTER INSERT ON sjv_test_mqtt_commit_fail
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW
            EXECUTE FUNCTION sjv_test_mqtt_fail_commit()
            """,
        )
        deferred = bootstrap(
            conn,
            """
            SELECT t.tgdeferrable, t.tginitdeferred
            FROM pg_trigger AS t
            JOIN pg_class AS c ON c.oid = t.tgrelid
            WHERE t.tgname = 'sjv_test_mqtt_fail_commit'
              AND c.relname = 'sjv_test_mqtt_commit_fail'
              AND NOT t.tgisinternal
            """,
        ).fetchone()
        if deferred != (True, True):
            fail(f"commit helper trigger is not DEFERRABLE INITIALLY DEFERRED: {deferred!r}")
        bootstrap(
            conn,
            """
            CREATE TRIGGER sjv_test_mqtt_enqueue_commit_fail
            AFTER INSERT ON ingest_rejections
            FOR EACH ROW
            EXECUTE FUNCTION sjv_test_mqtt_enqueue_commit_fail()
            """,
        )
        require_collector(conn)
        try:
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=fail_raw,
                received_at=datetime.now(timezone.utc),
                reason="unparseable",
                device_code=DEVICE,
            )
        except psycopg.Error as exc:
            require_sqlstate(
                exc,
                SQLSTATE_RAISE_EXCEPTION,
                "forced mqtt rejection commit failure",
            )
        else:
            fail("COMMIT failure must not return writer success")
        if rejection_count(conn, fail_digest) != 0:
            fail("COMMIT failure left a rejection row")
        leftover = bootstrap(
            conn, "SELECT count(*) FROM sjv_test_mqtt_commit_fail"
        ).fetchone()[0]
        if leftover != 1:
            fail("COMMIT failure did not roll back the deferred helper row")

    execute_guarded(
        conn,
        setup,
        [lambda: cleanup_commit_fail_objects(conn)],
        body,
    )
    print("PASS COMMIT failure rolls back the rejection row")


def test_lookup_error_fail_closed(conn):
    require_collector(conn)
    raw = b"lookup-fail-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = bootstrap(conn, "SELECT count(*) FROM ingest_rejections").fetchone()[0]

    def setup():
        bootstrap(conn, "REVOKE SELECT ON ingest_rejections FROM sjv_collector")

    def body():
        require_collector(conn)
        try:
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=raw,
                received_at=datetime.now(timezone.utc),
                reason="unparseable",
                device_code=DEVICE,
            )
        except psycopg.Error as exc:
            require_sqlstate(
                exc,
                SQLSTATE_INSUFFICIENT_PRIVILEGE,
                "permission denied",
                "ingest_rejections",
            )
        else:
            fail("lookup privilege error must not return writer success")
        after = bootstrap(conn, "SELECT count(*) FROM ingest_rejections").fetchone()[0]
        if after != before:
            fail("lookup failure wrote a rejection")
        found = bootstrap(
            conn,
            """
            SELECT 1 FROM ingest_rejections
            WHERE detail->>'delivery_sha256' = %s
            """,
            (digest,),
        ).fetchone()
        if found:
            fail("lookup failure stored the delivery hash")

    execute_guarded(
        conn,
        setup,
        [lambda: restore_rejection_grants(conn)],
        body,
    )
    print("PASS lookup error fail-closed")


def test_identity_sequence_error_fail_closed(conn):
    require_collector(conn)
    raw = b"identity-fail-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)
    state = {"seq": None, "saved": None}

    def setup():
        seq, saved = load_identity_sequence_state(conn)
        state["seq"] = seq
        state["saved"] = saved
        bootstrap(conn, "SELECT setval(%s, 9223372036854775807, true)", (seq,))

    def restore_sequence():
        if state["seq"] is None or state["saved"] is None:
            return
        last_value, is_called, _start_value = state["saved"]
        bootstrap(
            conn,
            "SELECT setval(%s, %s, %s)",
            (state["seq"], last_value, is_called),
        )

    def body():
        require_collector(conn)
        try:
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=raw,
                received_at=datetime.now(timezone.utc),
                reason="unparseable",
                device_code=DEVICE,
            )
        except psycopg.Error as exc:
            require_sqlstate(exc, SQLSTATE_SEQUENCE_LIMIT, "nextval", "maximum")
        else:
            fail("identity sequence exhaustion must not return writer success")
        if rejection_count(conn, digest) != before:
            fail("identity sequence failure wrote a rejection")

    execute_guarded(conn, setup, [restore_sequence], body)
    print("PASS identity sequence error fail-closed")


def test_limit_select_error_does_not_bypass(conn, ctx):
    require_collector(conn)
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=81)).encode("utf-8")
    before_payloads = payload_count(conn)
    before_rejections = rejection_count(conn)

    def setup():
        restore_endpoint_limits(conn)
        bootstrap(conn, "REVOKE SELECT ON ingest_endpoints FROM sjv_collector")
        bootstrap(
            conn,
            """
            GRANT SELECT (id, code, transport, adapter, status, config, description)
            ON ingest_endpoints TO sjv_collector
            """,
        )

    def body():
        require_collector(conn)
        try:
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=raw,
                received_at=ctx["received"],
            )
        except Exception as exc:
            if type(exc).__name__ in {"PayloadTooLargeError", "EndpointLimitInvariantError"}:
                fail(f"limit SELECT failure was remapped: {exc!r}")
            require_sqlstate(exc, SQLSTATE_INSUFFICIENT_PRIVILEGE, "permission denied")
        else:
            fail(
                "limit SELECT failure must not succeed as unlimited: "
                f"{accepted!r}"
            )
        if payload_count(conn) != before_payloads:
            fail("limit SELECT failure started TX1")
        bootstrap_rejections = bootstrap(
            conn, "SELECT count(*) FROM ingest_rejections"
        ).fetchone()[0]
        if bootstrap_rejections != before_rejections:
            fail("limit SELECT failure wrote ingest_rejections")

    execute_guarded(
        conn,
        setup,
        [
            lambda: restore_endpoint_select(conn),
            lambda: restore_endpoint_limits(conn),
        ],
        body,
    )
    print("PASS endpoint limit SELECT error fail-closed")


def test_missing_endpoint_limit_load_fail_closed(conn):
    require_collector(conn)
    missing_id = bootstrap(
        conn, "SELECT COALESCE(MAX(id), 0) + 100000 FROM ingest_endpoints"
    ).fetchone()[0]
    raw = b"missing-endpoint-limit"
    try:
        load_mqtt_endpoint_limits(conn, missing_id)
    except MqttRejectionError:
        pass
    else:
        fail("missing endpoint must fail closed when loading limits")
    try:
        enforce_mqtt_payload_limit(conn, missing_id, raw)
    except MqttRejectionError:
        pass
    else:
        fail("missing endpoint must not treat payload limit as NULL")
    try:
        enforce_mqtt_batch_limit(conn, missing_id, 1)
    except MqttRejectionError:
        pass
    else:
        fail("missing endpoint must not treat batch limit as NULL")
    print("PASS missing endpoint limit load fail-closed")


def test_orchestrator_persist_failure(conn, ctx):
    require_collector(conn)
    raw = b"{persist-fail"
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before_payloads = payload_count(conn)
    before_rejections = rejection_count(conn, digest)

    def setup():
        bootstrap(conn, "REVOKE INSERT ON ingest_rejections FROM sjv_collector")

    def body():
        require_collector(conn)
        accepted = None
        try:
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=raw,
                received_at=ctx["received"],
            )
        except Exception as exc:
            if isinstance(exc, WireParseError):
                fail("persist failure was masked as the original parse error")
            require_sqlstate(
                exc,
                SQLSTATE_INSUFFICIENT_PRIVILEGE,
                "permission denied",
                "ingest_rejections",
            )
        else:
            fail(f"persist failure returned success: {accepted!r}")
        if accepted is not None:
            fail("persist failure returned AcceptedTelegramsDelivery")
        if payload_count(conn) != before_payloads:
            fail("persist failure started TX1")
        bootstrap_count = bootstrap(
            conn,
            """
            SELECT count(*) FROM ingest_rejections
            WHERE detail->>'delivery_sha256' = %s
            """,
            (digest,),
        ).fetchone()[0]
        if bootstrap_count != before_rejections:
            fail("persist failure still stored a rejection")

    execute_guarded(
        conn,
        setup,
        [lambda: restore_rejection_grants(conn)],
        body,
    )
    print("PASS orchestrator persist failure is not success and skips TX1")


def test_unique_violation_without_matching_hash(conn):
    require_collector(conn)
    raw = b"unique-miss-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)

    def setup():
        cleanup_unmatched_23505_objects(conn)
        bootstrap(
            conn,
            """
            CREATE FUNCTION sjv_test_mqtt_raise_23505()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE unique_violation USING MESSAGE = 'forced mqtt rejection 23505';
            END;
            $$
            """,
        )
        bootstrap(
            conn,
            """
            CREATE TRIGGER sjv_test_mqtt_raise_23505
            BEFORE INSERT ON ingest_rejections
            FOR EACH ROW
            EXECUTE FUNCTION sjv_test_mqtt_raise_23505()
            """,
        )

    def body():
        require_collector(conn)
        try:
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=raw,
                received_at=datetime.now(timezone.utc),
                reason="unparseable",
                device_code=DEVICE,
            )
        except UniqueViolation as exc:
            require_sqlstate(
                exc, SQLSTATE_UNIQUE_VIOLATION, "forced mqtt rejection 23505"
            )
        else:
            fail("23505 without a matching current/previous hash must propagate")
        if rejection_count(conn, digest) != before:
            fail("unmatched 23505 stored a rejection")

    execute_guarded(
        conn,
        setup,
        [lambda: cleanup_unmatched_23505_objects(conn)],
        body,
    )
    print("PASS unmatched 23505 is not treated as success")


def test_payload_identity_ignores_json_and_fills_known_fks(conn, ctx):
    require_collector(conn)
    foreign_id = ensure_device(conn, OTHER_DEVICE, status="active")
    body = valid_body(format_b_frame(ALLOW_ID).hex(), seq=91)
    body["items"] = []
    body["device_id"] = foreign_id
    body["device_code"] = OTHER_DEVICE
    body["ingest_source_id"] = 999999
    body["endpoint_id"] = 999998
    raw = json.dumps(body).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    try:
        accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=raw,
            received_at=ctx["received"],
        )
    except EmptyTelegramsBatchError:
        pass
    else:
        fail("empty batch with foreign JSON identity must fail before TX1")
    row = load_detail(conn, digest)
    if row is None or row[0] != "unparseable":
        fail(f"known-device empty batch must write unparseable: {row!r}")
    if row[6] != ctx["device_id"]:
        fail(f"device_id must come from authenticated device, got {row!r}")
    if row[7] != ctx["endpoint_id"]:
        fail(f"endpoint_id must come from esp-mqtt, got {row!r}")
    if row[8] != ctx["source_id"]:
        fail(f"ingest_source_id must come from authenticated device source, got {row!r}")
    if row[6] == foreign_id:
        fail("JSON device_id was stored as the rejection FK")
    detail = row[5]
    if detail.get("device_code") != DEVICE:
        fail(f"detail.device_code must stay the authenticated caller, got {detail!r}")
    if detail.get("device_code") == OTHER_DEVICE:
        fail("JSON device_code leaked into rejection detail")
    assert_safe_detail(detail, raw)
    print("PASS JSON identity ignored; known device FKs filled")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        require_isolated_database(conn)
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        ctx = seed(conn)
        require_collector(conn)
        test_hash_and_idempotent_write(conn)
        test_same_payload_different_topics(conn)
        test_month_boundary(conn)
        test_utc_month_boundary_explicit(conn)
        test_concurrent_writes(conn)
        test_unique_violation_requires_existing_row(conn)
        test_unique_violation_without_matching_hash(conn)
        test_missing_partition_fail_closed(conn)
        test_db_unavailable_and_rollback(conn)
        test_commit_failure_rolls_back(conn)
        test_lookup_error_fail_closed(conn)
        test_identity_sequence_error_fail_closed(conn)
        test_orchestrator_classifications(conn, ctx)
        test_missing_msg_key_is_not_rejection(conn, ctx)
        test_safe_mqtt_envelope_after_ingress_filter(conn, ctx)
        test_null_fk_rejection_and_repeat(conn)
        test_unknown_inactive_mismatch_and_missing_source(conn, ctx)
        test_payload_identity_ignores_json_and_fills_known_fks(conn, ctx)
        test_ambiguous_bindings_write_null_fk(conn)
        test_r7_and_tx2_do_not_write_rejections(conn, ctx)
        test_endpoint_limits(conn, ctx)
        test_limit_select_error_does_not_bypass(conn, ctx)
        test_missing_endpoint_limit_load_fail_closed(conn)
        test_orchestrator_persist_failure(conn, ctx)
    print("PASS mqtt_rejection_tests")


if __name__ == "__main__":
    main()
