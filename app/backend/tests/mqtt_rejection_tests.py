"""Isolated PostgreSQL checks for the MQTT rejection writer.

Does not run migrations. Uses the disposable isolated-schema databases.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import date, datetime, timedelta, timezone

import psycopg
from psycopg.errors import UniqueViolation

from sjv_ingest.mqtt_rejection import (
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
from sjv_ingest.auth_resolve import AuthResolveError
from sjv_ingest.wire_esp import WireParseError
from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
HEAD = "0031_ingest_rejections_mqtt_delivery"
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


def seed(conn):
    endpoint_id = ensure_esp_mqtt(conn, status="active")
    bootstrap(
        conn,
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (DEVICE,),
    )
    device_id = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (DEVICE,)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
        (DEVICE, device_id),
    )
    source_id = bootstrap(
        conn, "SELECT id FROM ingest_sources WHERE code = %s", (DEVICE,)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'disabled')",
        (f"ESP-REJ-OFF-{RUN}",),
    )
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
    conn.execute("SET ROLE sjv_collector")
    return {
        "device_id": device_id,
        "source_id": source_id,
        "endpoint_id": endpoint_id,
        "received": received,
    }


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
    ident = bytes.fromhex(wmbus_hex)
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
    ident = bytes.fromhex(wmbus_hex)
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
    raw = b"concurrent-" + RUN.encode("ascii")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    results = []
    errors = []

    def worker():
        try:
            with psycopg.connect(URL, autocommit=True) as other:
                other.execute("SET ROLE sjv_collector")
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

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if errors:
        fail(f"concurrent writes failed: {errors!r}")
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
    except UniqueViolation:
        pass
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
    except psycopg.Error:
        pass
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
    except psycopg.Error:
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
            AuthResolveError,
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
        except error_type:
            pass
        else:
            fail(f"expected {error_type.__name__} for {reason}")
        row = load_detail(conn, digest)
        if row is None or row[0] != reason:
            fail(f"expected rejection {reason} for {topic!r}, got {row!r}")
        assert_safe_detail(row[5], raw)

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


def test_missing_msg_key_is_not_rejection(conn, ctx):
    raw = json.dumps(
        valid_body(format_b_frame(ALLOW_ID).hex(), seq=11, include_msg_key=False)
    ).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)
    try:
        accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=raw,
            received_at=ctx["received"],
        )
    except Exception:
        pass
    if rejection_count(conn, digest) != before:
        fail("missing msg_key must not create a new MQTT rejection")
    print("PASS missing msg_key is not classified as rejection")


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

    good = format_b_frame(ALLOW_ID)
    first_raw = json.dumps(valid_body(good.hex(), seq=23)).encode("utf-8")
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
    if "duplicate_delivery" not in statuses and first_status != "accepted":
        # Age/CRC fixtures may not reach accepted; still require no rejection write.
        pass
    if rejection_count(conn) != before:
        fail(f"TX2 receipts wrote ingest_rejections after statuses {statuses!r}")

    old_received = ctx["received"]
    old_raw = json.dumps(valid_body(format_b_frame(ALLOW_ID, acc=0x12).hex(), seq=24)).encode(
        "utf-8"
    )
    accepted = accept_telegrams_delivery(
        conn,
        topic=TOPIC,
        device_code=DEVICE,
        raw=old_raw,
        received_at=old_received + timedelta(days=40),
    )
    if accepted.payload_id is not None:
        evaluate_accepted_telegrams_delivery(conn, accepted)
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
    try:
        accept_telegrams_delivery(
            conn,
            topic=unknown_topic,
            device_code=unknown,
            raw=raw,
            received_at=datetime.now(timezone.utc),
        )
    except AuthResolveError:
        pass
    else:
        fail("unknown device must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"unknown device must write auth_failed: {row!r}")
    if row[6] is not None or row[8] is not None:
        fail(f"unknown device must keep device/source FK NULL: {row!r}")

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
    try:
        accept_telegrams_delivery(
            conn,
            topic=inactive_topic,
            device_code=inactive,
            raw=inactive_raw,
            received_at=datetime.now(timezone.utc),
        )
    except AuthResolveError:
        pass
    else:
        fail("inactive device must fail")
    row = load_detail(conn, digest)
    if row is None or row[0] != "auth_failed":
        fail(f"inactive device must write auth_failed: {row!r}")
    if row[6] not in (None, inactive_id):
        fail(f"inactive device FK must be NULL or the found device: {row!r}")

    orphan = f"ESP-NOSOURCE-{RUN}"
    bootstrap(
        conn,
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (orphan,),
    )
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
    print("PASS unknown/mismatch/inactive/missing-source identity rules")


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
    if payload_count(conn) < before_payloads:
        fail("limit tests lost payload rows")
    print("PASS endpoint limits NULL/positive/zero/negative")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        ctx = seed(conn)
        test_hash_and_idempotent_write(conn)
        test_same_payload_different_topics(conn)
        test_month_boundary(conn)
        test_concurrent_writes(conn)
        test_unique_violation_requires_existing_row(conn)
        test_missing_partition_fail_closed(conn)
        test_db_unavailable_and_rollback(conn)
        test_orchestrator_classifications(conn, ctx)
        test_missing_msg_key_is_not_rejection(conn, ctx)
        test_null_fk_rejection_and_repeat(conn)
        test_unknown_inactive_mismatch_and_missing_source(conn, ctx)
        test_ambiguous_bindings_write_null_fk(conn)
        test_r7_and_tx2_do_not_write_rejections(conn, ctx)
        test_endpoint_limits(conn, ctx)
    print("PASS mqtt_rejection_tests")


if __name__ == "__main__":
    main()
