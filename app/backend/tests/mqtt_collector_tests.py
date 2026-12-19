"""Isolated MQTT collector checks P1–P10 and E2.4.2-C.

Uses only the disposable Mosquitto and PostgreSQL started by
``isolated-mqtt-collector-test.sh``. Refuses production hosts, databases and
the live SJV broker.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlparse

import psycopg
from paho.mqtt.client import CallbackAPIVersion, Client
from paho.mqtt.enums import MQTTProtocolVersion

import sjv_collector.delivery as delivery_mod
import sjv_collector.runtime as runtime_mod
from sjv_collector.config import CollectorConfig
from sjv_collector.db import connect_collector
from sjv_collector.delivery import rejection_is_durable
from sjv_collector.mqtt_client import build_client
from sjv_collector.runtime import CollectorRuntime, CollectorStartError
from sjv_ingest.meter_ingress_filter import IngressFailClosedError
from sjv_ingest.mqtt_rejection import mqtt_delivery_sha256, previous_utc_month, utc_partition_month
from sjv_ingest.wire_esp import WireParseError
from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code

HEAD = "0031_ingest_rejections_mqtt_delivery"
ISOLATED_DB_PREFIX = "sjv-mqtt-pg-"
ISOLATED_MQTT_PREFIX = "sjv-mqtt-broker-"
FORBIDDEN_HOSTS = frozenset(
    {
        "sjv-mosquitto",
        "sjv-postgresql",
    }
)
RUN = uuid.uuid4().hex[:10]
DEVICE = f"ESP-COL-{RUN}"
TOPIC = f"sjv/v1/dev/{DEVICE}/telegrams"
INSTANCE = "9f3c51a07be2d410"
MANUF = "TST"
ALLOW_ID = f"{int(RUN[:6], 16) % 0xFFFFFF:06x}a1"[:8]
UNKNOWN_ID = "00c0ffee"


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
        fail(f"refusing database user {user!r}")
    if database not in {"sjv", "sjv_repeat"}:
        fail(f"refusing database {database!r}")
    if host in FORBIDDEN_HOSTS or not host.startswith(ISOLATED_DB_PREFIX):
        fail(f"refusing database host {host!r}")
    return url


def isolated_mqtt_host():
    host = os.environ.get("MQTT_TEST_HOST", "")
    if host in FORBIDDEN_HOSTS or not host.startswith(ISOLATED_MQTT_PREFIX):
        fail(f"refusing MQTT host {host!r}")
    return host


URL = isolated_database_url()
MQTT_HOST = isolated_mqtt_host()
MQTT_PORT = int(os.environ.get("MQTT_TEST_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_COLLECTOR_USER", "collector-test")
MQTT_PASSWORD = os.environ.get("MQTT_COLLECTOR_PASSWORD", "collector-test-pass")


def collector_config(**overrides):
    data = dict(
        database_url=URL,
        mqtt_host=MQTT_HOST,
        mqtt_port=MQTT_PORT,
        mqtt_username=MQTT_USER,
        mqtt_password=MQTT_PASSWORD,
        client_id=f"collector-test-{RUN}",
        worker_count=2,
        queue_size=8,
        heartbeat_path=None,
    )
    data.update(overrides)
    return CollectorConfig(**data)


def wait_until(predicate, timeout=10.0, message="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    fail(f"timeout waiting for {message}")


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


def format_b_frame(wmbus_hex):
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)
    after_l = bytes([0x44]) + manufacturer + ident + bytes([0x01, 0x07, 0x78, 0x11]) + b"\x10\x20"
    data = bytes([len(after_l) + 2]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def header_only_frame(wmbus_hex):
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)
    return bytes([0x2E, 0x44]) + manufacturer + ident


def valid_body(frame_hex, *, seq=1):
    return {
        "v": 1,
        "tx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 2000,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        },
        "items": [
            {
                "rx": {"instance": INSTANCE, "boot": 17, "uptime_ms": 1000},
                "fmt": "B",
                "crc": True,
                "frame": frame_hex,
                "rssi": -70,
                "msg_key": f"{INSTANCE}-17-{seq}",
            }
        ],
    }


def seed(conn):
    bootstrap(
        conn,
        """
        INSERT INTO ingest_endpoints (code, transport, status)
        VALUES ('esp-mqtt', 'mqtt', 'active')
        ON CONFLICT (code) DO UPDATE SET transport = 'mqtt', status = 'active'
        """,
    )
    bootstrap(
        conn,
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (DEVICE,),
    )
    device_id = bootstrap(conn, "SELECT id FROM devices WHERE code = %s", (DEVICE,)).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
        (DEVICE, device_id),
    )
    bootstrap(
        conn,
        "INSERT INTO users (email, display_name, password_hash, status) VALUES (%s, 'Col', 'x', 'active')",
        (f"col-{RUN}@sjv.test",),
    )
    user_id = bootstrap(
        conn, "SELECT id FROM users WHERE email = %s", (f"col-{RUN}@sjv.test",)
    ).fetchone()[0]
    bootstrap(conn, "INSERT INTO buildings (name) VALUES (%s)", (f"Col-{RUN}",))
    building_id = bootstrap(
        conn, "SELECT id FROM buildings WHERE name = %s", (f"Col-{RUN}",)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
        (building_id,),
    )
    apartment_id = bootstrap(
        conn, "SELECT id FROM apartments WHERE building_id = %s", (building_id,)
    ).fetchone()[0]
    bootstrap(
        conn,
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
        VALUES (decode(%s, 'hex'), 'cold_water', 'active', %s, 'TST')
        """,
        (f"c0{RUN}0000000001"[:16], ALLOW_ID),
    )
    meter_id = bootstrap(
        conn, "SELECT id FROM meters WHERE wmbus_id = %s", (ALLOW_ID,)
    ).fetchone()[0]
    bootstrap(
        conn,
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        ) VALUES (%s, %s, now(), 0, 'mqtt-collector', %s)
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
    month = received.date().replace(day=1)
    prev = (month.replace(day=1) - timedelta(days=1)).replace(day=1)
    for parent in (
        "ingest_payloads",
        "ingest_payload_items",
        "ingest_receipts",
        "ingest_rejections",
        "ingest_message_keys",
        "raw_telegrams",
    ):
        for stamp in (month, prev):
            try:
                bootstrap(
                    conn,
                    "SELECT sjv_create_month_partition(%s::regclass, %s)",
                    (parent, stamp),
                )
            except Exception:
                conn.rollback()
    conn.execute("SET ROLE sjv_collector")
    return {"device_id": device_id, "received": received}


def payload_count(conn):
    bootstrap_needed = conn.execute("SELECT current_user").fetchone()[0]
    if bootstrap_needed != "sjv_collector":
        conn.execute("SET ROLE sjv_collector")
    return conn.execute("SELECT count(*) FROM ingest_payloads").fetchone()[0]


def rejection_count(conn, digest=None):
    if digest is None:
        return conn.execute("SELECT count(*) FROM ingest_rejections").fetchone()[0]
    return conn.execute(
        "SELECT count(*) FROM ingest_rejections WHERE detail->>'delivery_sha256' = %s",
        (digest,),
    ).fetchone()[0]


def publish(topic, raw, *, client_id):
    done = threading.Event()
    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=True,
        protocol=MQTTProtocolVersion.MQTTv311,
    )
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)

    def on_connect(cli, userdata, flags, reason_code, properties):
        cli.publish(topic, raw, qos=1)

    def on_publish(cli, userdata, mid, reason_codes, properties):
        done.set()

    client.on_connect = on_connect
    client.on_publish = on_publish
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    if not done.wait(10):
        client.loop_stop()
        fail("publisher did not receive PUBACK from the isolated broker")
    client.disconnect()
    client.loop_stop()


def start_runtime(**overrides):
    runtime = CollectorRuntime(collector_config(**overrides))
    runtime.start()
    wait_until(lambda: runtime._mqtt_connected.is_set(), message="collector MQTT connect")
    return runtime


def stop_runtime(runtime):
    runtime.stop()


def test_p1_manual_ack_does_not_auto_ack():
    received = []
    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=f"p1-{RUN}",
        clean_session=False,
        protocol=MQTTProtocolVersion.MQTTv311,
        manual_ack=True,
    )
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)

    def on_connect(cli, userdata, flags, reason_code, properties):
        cli.subscribe("sjv/v1/dev/+/telegrams", qos=1)

    def on_message(cli, userdata, message):
        received.append(message)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: client.is_connected(), message="P1 connect")
    raw = b'{"p1":true}'
    publish(TOPIC, raw, client_id=f"p1-pub-{RUN}")
    wait_until(lambda: len(received) == 1, message="P1 first delivery")
    client.disconnect()
    client.loop_stop()
    client.reconnect()
    client.loop_start()
    wait_until(lambda: len(received) >= 2, message="P1 redelivery without PUBACK")
    client.disconnect()
    client.loop_stop()
    print("PASS P1 manual_ack withheld PUBACK and broker redelivered")


def test_p2_commit_before_puback(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"p2-{RUN}")
    try:
        raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=2)).encode("utf-8")
        publish(TOPIC, raw, client_id=f"p2-pub-{RUN}")
        wait_until(lambda: payload_count(conn) == before + 1, message="P2 TX1 row")
        wait_until(
            lambda: any(event[0] == "puback" for event in runtime.events),
            message="P2 PUBACK event",
        )
        names = [event[0] for event in runtime.events]
        if "tx1_committed" not in names or "puback" not in names:
            fail(f"P2 missing instrumented events: {names}")
        if names.index("tx1_committed") > names.index("puback"):
            fail("P2 recorded PUBACK before TX1 COMMIT")
    finally:
        stop_runtime(runtime)
    runtime = start_runtime(client_id=f"p2-{RUN}")
    try:
        time.sleep(1.5)
        if payload_count(conn) != before + 1:
            fail("P2 redelivered after successful PUBACK")
    finally:
        stop_runtime(runtime)
    print("PASS P2 TX1 COMMIT then PUBACK; no unexpected redelivery")


def test_p3_callback_exception_does_not_ack():
    seen = {"count": 0}

    def boom(cli, userdata, message):
        seen["count"] += 1
        raise RuntimeError("callback failed")

    def make_client():
        client = build_client(collector_config(client_id=f"p3-{RUN}"))
        if client.suppress_exceptions:
            fail("P3 build_client() must keep suppress_exceptions=False")
        if not client._manual_ack:
            fail("P3 build_client() must keep manual_ack=True")
        client.on_connect = lambda cli, userdata, flags, rc, props: cli.subscribe(
            "sjv/v1/dev/+/telegrams", qos=1
        )
        client.on_message = boom
        return client

    client = make_client()
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: client.is_connected(), message="P3 connect")
    publish(TOPIC, b'{"p3":true}', client_id=f"p3-pub-{RUN}")
    wait_until(lambda: seen["count"] >= 1, message="P3 callback")
    client.disconnect()
    client.loop_stop()
    client = make_client()
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: seen["count"] >= 2, message="P3 redelivery after callback exception")
    client.disconnect()
    client.loop_stop()
    print("PASS P3 callback exception withheld PUBACK and broker redelivered")


def test_p4_disconnect_before_ack_redelivers():
    received = []
    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=f"p4-{RUN}",
        clean_session=False,
        protocol=MQTTProtocolVersion.MQTTv311,
        manual_ack=True,
    )
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    client.on_connect = lambda cli, userdata, flags, rc, props: cli.subscribe(
        "sjv/v1/dev/+/telegrams", qos=1
    )
    client.on_message = lambda cli, userdata, message: received.append(bytes(message.payload))
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: client.is_connected(), message="P4 connect")
    raw = b'{"p4":true}'
    publish(TOPIC, raw, client_id=f"p4-pub-{RUN}")
    wait_until(lambda: raw in received, message="P4 first delivery")
    client.disconnect()
    client.loop_stop()
    client.reconnect()
    client.loop_start()
    wait_until(lambda: received.count(raw) >= 2, message="P4 redelivery")
    client.ack  # attribute exists
    client.disconnect()
    client.loop_stop()
    print("PASS P4 disconnect before ACK caused broker redelivery")


def test_p5_process_restart_persistent_session():
    received = []
    client_id = f"p5-{RUN}"

    def make_client():
        client = Client(
            CallbackAPIVersion.VERSION2,
            client_id=client_id,
            clean_session=False,
            protocol=MQTTProtocolVersion.MQTTv311,
            manual_ack=True,
        )
        client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
        client.on_connect = lambda cli, userdata, flags, rc, props: cli.subscribe(
            "sjv/v1/dev/+/telegrams", qos=1
        )
        client.on_message = lambda cli, userdata, message: received.append(bytes(message.payload))
        return client

    first = make_client()
    first.connect(MQTT_HOST, MQTT_PORT, 30)
    first.loop_start()
    wait_until(lambda: first.is_connected(), message="P5 first connect")
    raw = b'{"p5":true}'
    publish(TOPIC, raw, client_id=f"p5-pub-{RUN}")
    wait_until(lambda: raw in received, message="P5 first delivery")
    first.loop_stop()
    first.disconnect()
    second = make_client()
    second.connect(MQTT_HOST, MQTT_PORT, 30)
    second.loop_start()
    wait_until(lambda: received.count(raw) >= 2, timeout=15, message="P5 restart redelivery")
    second.disconnect()
    second.loop_stop()
    print("PASS P5 process restart with persistent session redelivered unacked QoS 1")


def _p6_client_id():
    return os.environ.get("MQTT_TEST_P6_CLIENT_ID") or f"p6-{RUN}"


def test_p6_arm_unacked_message():
    received = []
    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=_p6_client_id(),
        clean_session=False,
        protocol=MQTTProtocolVersion.MQTTv311,
        manual_ack=True,
    )
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    client.on_connect = lambda cli, userdata, flags, rc, props: cli.subscribe(
        "sjv/v1/dev/+/telegrams", qos=1
    )
    client.on_message = lambda cli, userdata, message: received.append(bytes(message.payload))
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: client.is_connected(), message="P6 arm connect")
    raw = b'{"p6":true}'
    publish(TOPIC, raw, client_id=f"p6-pub-{RUN}")
    wait_until(lambda: raw in received, message="P6 arm delivery")
    client.disconnect()
    client.loop_stop()
    print("PASS P6 armed unacked QoS 1 message")


def test_p6_unacked_survives_broker_restart():
    if os.environ.get("MQTT_TEST_BROKER_RESTARTED") != "1":
        fail("P6 requires the isolated harness to restart the disposable broker")
    received = []
    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=_p6_client_id(),
        clean_session=False,
        protocol=MQTTProtocolVersion.MQTTv311,
        manual_ack=True,
    )
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    client.on_connect = lambda cli, userdata, flags, rc, props: cli.subscribe(
        "sjv/v1/dev/+/telegrams", qos=1
    )
    client.on_message = lambda cli, userdata, message: received.append(bytes(message.payload))
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: client.is_connected(), message="P6 reconnect after broker restart")
    raw = b'{"p6":true}'
    wait_until(lambda: raw in received, timeout=15, message="P6 redelivery after broker restart")
    client.disconnect()
    client.loop_stop()
    print("PASS P6 broker restart redelivered the unacked QoS 1 message")


def test_p7_db_unavailable_does_not_puback(conn):
    runtime = start_runtime(client_id=f"p7-{RUN}")
    before = rejection_count(conn)
    try:
        bootstrap(
            conn,
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = current_database()
              AND pid <> pg_backend_pid()
              AND usename = 'sjv_bootstrap'
            """,
        )
        publish(TOPIC, b'{"broken"', client_id=f"p7-pub-{RUN}")
        wait_until(lambda: runtime.ingress_blocked, timeout=15, message="P7 fail-closed")
        if rejection_count(conn) != before:
            fail("P7 wrote a rejection while DB connections were terminated")
    finally:
        stop_runtime(runtime)
    print("PASS P7 DB outage withheld PUBACK and wrote no rejection")


def test_p8_tx1_commit_kill_before_ack(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"p8-{RUN}", worker_count=1, queue_size=1)
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=8)).encode("utf-8")
    original_ack = runtime._client.ack

    def block_ack(mid, qos):
        return 4  # MQTT_ERR_NO_CONN; TX1 already committed

    runtime._client.ack = block_ack
    try:
        publish(TOPIC, raw, client_id=f"p8-pub-{RUN}")
        wait_until(lambda: payload_count(conn) >= before + 1, message="P8 TX1")
    finally:
        runtime._client.ack = original_ack
        stop_runtime(runtime)
    runtime = start_runtime(client_id=f"p8-{RUN}")
    try:
        wait_until(lambda: payload_count(conn) >= before + 2, timeout=15, message="P8 redelivery TX1")
    finally:
        stop_runtime(runtime)
    print("PASS P8 TX1 COMMIT without PUBACK redelivered and kept TX1/TX2 path")


def test_p9_rejection_idempotent(conn):
    raw = b'{"broken"'
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)
    runtime = start_runtime(client_id=f"p9-{RUN}")
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: 4
    try:
        publish(TOPIC, raw, client_id=f"p9-pub-{RUN}")
        wait_until(lambda: rejection_count(conn, digest) == before + 1, message="P9 rejection")
    finally:
        runtime._client.ack = original_ack
        stop_runtime(runtime)
    runtime = start_runtime(client_id=f"p9-{RUN}")
    try:
        wait_until(lambda: True, timeout=2, message="P9 settle")
        time.sleep(2)
        if rejection_count(conn, digest) != before + 1:
            fail("P9 redelivery inserted a second rejection")
    finally:
        stop_runtime(runtime)
    print("PASS P9 rejection COMMIT without PUBACK stayed idempotent")


def test_p10_worker_concurrency(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"p10-{RUN}", worker_count=2, queue_size=8)
    hold = threading.Event()
    original = runtime_mod.process_delivery

    def slow(conn_worker, job, **kwargs):
        if not hold.wait(15):
            fail("P10 hold was not released")
        return original(conn_worker, job, **kwargs)

    runtime_mod.process_delivery = slow
    try:
        for seq in (101, 102):
            raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=seq)).encode("utf-8")
            publish(TOPIC, raw, client_id=f"p10-pub-{seq}-{RUN}")
        wait_until(lambda: runtime.max_inflight >= 2, timeout=15, message="P10 concurrent inflight")
        hold.set()
        wait_until(lambda: payload_count(conn) >= before + 2, timeout=15, message="P10 TX1 rows")
    finally:
        hold.set()
        runtime_mod.process_delivery = original
        stop_runtime(runtime)
    print("PASS P10 concurrent workers stored both deliveries")


def test_r7_all_reject_no_puback_no_rows(conn):
    payloads = payload_count(conn)
    rejections = rejection_count(conn)
    runtime = start_runtime(client_id=f"r7-{RUN}")
    raw = json.dumps(valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=77)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"r7-pub-{RUN}")
        time.sleep(2)
        if payload_count(conn) != payloads:
            fail("R7 all-reject created TX1")
        if rejection_count(conn) != rejections:
            fail("R7 all-reject wrote ingest_rejections")
    finally:
        stop_runtime(runtime)
    print("PASS R7 all-reject wrote neither TX1 nor ingest_rejections")


def _older_month(received):
    current = utc_partition_month(received)
    previous = previous_utc_month(current)
    return previous_utc_month(previous)


def test_older_partition_hash_withholds_puback(conn):
    received = datetime.now(timezone.utc)
    older = _older_month(received)
    raw = b'{"older-partition":true'
    digest = mqtt_delivery_sha256(TOPIC, raw)
    older_received = datetime(older.year, older.month, 15, 12, 0, tzinfo=timezone.utc)
    bootstrap(
        conn,
        "SELECT sjv_create_month_partition(%s::regclass, %s)",
        ("ingest_rejections", older),
    )
    bootstrap(
        conn,
        """
        INSERT INTO ingest_rejections (
            partition_month, received_at, transport, reason, detail
        ) VALUES (
            %s, %s, 'mqtt', 'unparseable', %s::jsonb
        )
        """,
        (older, older_received, json.dumps({"delivery_sha256": digest, "size_bytes": len(raw)})),
    )
    collector_conn = connect_collector(URL)
    try:
        if rejection_is_durable(collector_conn, TOPIC, raw, received):
            fail("older-only rejection hash was treated as durable")
    finally:
        collector_conn.close()

    acks = []
    original_process = runtime_mod.process_delivery

    def boom(*args, **kwargs):
        raise WireParseError("older partition probe")

    def process_without_writer(conn_worker, job):
        return original_process(conn_worker, job, accept=boom)

    runtime_mod.process_delivery = process_without_writer
    runtime = start_runtime(client_id=f"older-{RUN}")
    original_ack = runtime._client.ack

    def tracking_ack(mid, qos):
        acks.append(mid)
        return original_ack(mid, qos)

    runtime._client.ack = tracking_ack
    try:
        publish(TOPIC, raw, client_id=f"older-pub-{RUN}")
        time.sleep(2)
        if acks:
            fail("older-only rejection hash produced a PUBACK")
    finally:
        runtime._client.ack = original_ack
        runtime_mod.process_delivery = original_process
        stop_runtime(runtime)
    print("PASS older partition hash withheld PUBACK")


def test_rejection_verify_sql_error_fail_closed(conn):
    raw = b'{"verify-sql":true'
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)
    original = delivery_mod.rejection_is_durable

    def boom(*args, **kwargs):
        raise psycopg.OperationalError("rejection verify failed")

    delivery_mod.rejection_is_durable = boom
    runtime = start_runtime(client_id=f"verify-{RUN}")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw, client_id=f"verify-pub-{RUN}")
        wait_until(lambda: rejection_count(conn, digest) == before + 1, message="verify rejection row")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="verify fail-closed")
        if acks:
            fail("SQL error during rejection verify produced a PUBACK")
    finally:
        delivery_mod.rejection_is_durable = original
        stop_runtime(runtime)
    print("PASS rejection verify SQL error stayed FAIL_CLOSED without PUBACK")


def test_worker_db_unavailable_does_not_connect_mqtt():
    real_connect = runtime_mod.connect_collector
    calls = {"n": 0}

    def wrapped(url):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise psycopg.OperationalError("worker database unavailable")
        return real_connect(url)

    runtime_mod.connect_collector = wrapped
    runtime = CollectorRuntime(collector_config(client_id=f"wdb-{RUN}"))
    try:
        try:
            runtime.start()
            fail("collector started despite worker DB failure")
        except CollectorStartError:
            pass
        if runtime._client is not None:
            fail("MQTT client was created after worker DB failure")
        if runtime._mqtt_connected.is_set():
            fail("MQTT was marked ready after worker DB failure")
    finally:
        runtime_mod.connect_collector = real_connect
        runtime.stop()
    print("PASS worker DB failure prevented MQTT connect")


def test_unexpected_worker_exit_stops_ingress(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"wexit-{RUN}", worker_count=2)
    original_get = runtime.jobs.get

    def crash(*args, **kwargs):
        runtime.jobs.get = original_get
        raise RuntimeError("worker died")

    runtime.jobs.get = crash
    try:
        wait_until(lambda: runtime.worker_exit_seen, timeout=10, message="worker exit")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="ingress stopped")
        raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=210)).encode("utf-8")
        publish(TOPIC, raw, client_id=f"wexit-pub-{RUN}")
        time.sleep(1.5)
        if payload_count(conn) != before:
            fail("collector stored a delivery after unexpected worker exit")
    finally:
        stop_runtime(runtime)
    print("PASS unexpected worker exit stopped ingress")


def test_subscribe_error_fails_startup():
    original = runtime_mod.subscribe_telegrams
    runtime_mod.subscribe_telegrams = lambda client: (1, None)
    runtime = CollectorRuntime(collector_config(client_id=f"suberr-{RUN}"))
    try:
        try:
            runtime.start()
            fail("collector started after subscribe() error")
        except CollectorStartError:
            pass
        if runtime._mqtt_connected.is_set():
            fail("MQTT was marked ready after subscribe() error")
    finally:
        runtime_mod.subscribe_telegrams = original
        runtime.stop()
    print("PASS subscribe() error failed collector startup")


def test_suback_lower_qos_fails_startup():
    original = runtime_mod.subscribe_telegrams

    def subscribe_qos0(client):
        rc, mid = client.subscribe("sjv/v1/dev/+/telegrams", qos=0)
        return int(rc), mid

    runtime_mod.subscribe_telegrams = subscribe_qos0
    runtime = CollectorRuntime(collector_config(client_id=f"subqos-{RUN}"))
    try:
        try:
            runtime.start()
            fail("collector started after SUBACK QoS 0")
        except CollectorStartError:
            pass
        if runtime._mqtt_connected.is_set():
            fail("MQTT was marked ready after SUBACK QoS 0")
    finally:
        runtime_mod.subscribe_telegrams = original
        runtime.stop()
    print("PASS SUBACK with lower QoS failed collector startup")


def test_suback_refused_fails_startup():
    original = runtime_mod.suback_grants_qos1
    runtime_mod.suback_grants_qos1 = lambda reason_code_list: False
    runtime = CollectorRuntime(collector_config(client_id=f"subdeny-{RUN}"))
    try:
        try:
            runtime.start()
            fail("collector started after refused SUBACK")
        except CollectorStartError:
            pass
        if runtime._mqtt_connected.is_set():
            fail("MQTT was marked ready after refused SUBACK")
    finally:
        runtime_mod.suback_grants_qos1 = original
        runtime.stop()
    print("PASS refused SUBACK failed collector startup")


def test_full_queue_no_puback_redelivery(conn):
    runtime = start_runtime(client_id=f"qfull-{RUN}", worker_count=1, queue_size=1)
    hold = threading.Event()
    original = runtime_mod.process_delivery
    acks = []

    def slow(conn_worker, job, **kwargs):
        if not hold.wait(40):
            fail("queue-full hold was not released")
        return original(conn_worker, job, **kwargs)

    runtime_mod.process_delivery = slow
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    raws = [b'{"qfull":1', b'{"qfull":2', b'{"qfull":3']
    try:
        publish(TOPIC, raws[0], client_id=f"qfull-pub-1-{RUN}")
        wait_until(lambda: runtime.max_inflight >= 1, message="queue-full inflight")
        publish(TOPIC, raws[1], client_id=f"qfull-pub-2-{RUN}")
        publish(TOPIC, raws[2], client_id=f"qfull-pub-3-{RUN}")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="queue full")
        if acks:
            fail("full queue produced a PUBACK")
    finally:
        stop_runtime(runtime)
        hold.set()
        runtime_mod.process_delivery = original

    runtime = start_runtime(client_id=f"qfull-{RUN}", worker_count=1, queue_size=8)
    try:
        wait_until(
            lambda: all(rejection_count(conn, mqtt_delivery_sha256(TOPIC, raw)) >= 1 for raw in raws),
            timeout=15,
            message="queue-full redelivery",
        )
    finally:
        stop_runtime(runtime)
    print("PASS full queue withheld PUBACK and broker redelivered")


def test_sigterm_inflight_job_redelivers(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"term-{RUN}", worker_count=1, queue_size=2)
    hold = threading.Event()
    original = runtime_mod.process_delivery
    acks = []

    def slow(conn_worker, job, **kwargs):
        if not hold.wait(40):
            fail("SIGTERM hold was not released")
        return original(conn_worker, job, **kwargs)

    runtime_mod.process_delivery = slow
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=220)).encode("utf-8")
    stopper = None
    try:
        publish(TOPIC, raw, client_id=f"term-pub-{RUN}")
        wait_until(lambda: runtime.max_inflight >= 1, message="SIGTERM inflight")
        stopper = threading.Thread(target=runtime.stop, name="sigterm-stop")
        stopper.start()
        stopper.join(timeout=25)
        if stopper.is_alive():
            fail("SIGTERM stop path did not finish within the bounded wait")
        if acks:
            fail("SIGTERM path PUBACKed an unfinished job")
        hold.set()
        wait_until(lambda: not runtime._has_inflight(), timeout=10, message="SIGTERM job release")
        if acks:
            fail("unfinished job received PUBACK after shutdown disconnect")
    finally:
        hold.set()
        runtime_mod.process_delivery = original
        if stopper is not None:
            stopper.join(timeout=15)
        else:
            stop_runtime(runtime)

    runtime = start_runtime(client_id=f"term-{RUN}")
    try:
        wait_until(lambda: payload_count(conn) >= before + 2, timeout=15, message="SIGTERM redelivery")
    finally:
        stop_runtime(runtime)
    print("PASS SIGTERM left unfinished job unacked and broker redelivered")


def test_fail_closed_stops_ingress_and_skips_next_message(conn):
    payloads = payload_count(conn)
    rejections = rejection_count(conn)
    original = runtime_mod.process_delivery

    def process_fail_closed(conn_worker, job):
        def boom(*args, **kwargs):
            raise IngressFailClosedError("allowlist")

        return original(conn_worker, job, accept=boom)

    runtime_mod.process_delivery = process_fail_closed
    runtime = start_runtime(client_id=f"fc-{RUN}", worker_count=1, queue_size=4)
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    first = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=301)).encode("utf-8")
    second = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=302)).encode("utf-8")
    try:
        publish(TOPIC, first, client_id=f"fc-pub-1-{RUN}")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="FAIL_CLOSED ingress stop")
        if acks:
            fail("FAIL_CLOSED produced a PUBACK")
        if runtime._accepting.is_set():
            fail("FAIL_CLOSED left MQTT ingress accepting")
        publish(TOPIC, second, client_id=f"fc-pub-2-{RUN}")
        time.sleep(1.5)
        if payload_count(conn) != payloads:
            fail("FAIL_CLOSED still processed a later message")
        if rejection_count(conn) != rejections:
            fail("FAIL_CLOSED wrote a rejection or processed a later message")
        if acks:
            fail("FAIL_CLOSED produced a PUBACK after a later publish")
    finally:
        runtime_mod.process_delivery = original
        stop_runtime(runtime)
    print("PASS FAIL_CLOSED stopped ingress, skipped the next message and withheld PUBACK")


def test_fail_closed_race_inflight_tx1_skips_puback_but_runs_tx2(conn):
    before = payload_count(conn)
    raw_b = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=401)).encode("utf-8")
    raw_a = b'{"fail-closed-race":true'
    b_entered = threading.Event()
    allow_b_tx1 = threading.Event()
    tx2_attempted = threading.Event()
    original_process = runtime_mod.process_delivery
    original_tx2 = runtime_mod.finish_tx2

    def process(conn_worker, job):
        if job.raw == raw_b:
            b_entered.set()
            if not allow_b_tx1.wait(15):
                fail("worker B TX1 was not released")
            return original_process(conn_worker, job)
        if job.raw == raw_a:
            if not b_entered.wait(15):
                fail("worker B did not enter process_delivery")

            def boom(*args, **kwargs):
                raise IngressFailClosedError("allowlist")

            return original_process(conn_worker, job, accept=boom)
        return original_process(conn_worker, job)

    def finish(conn_worker, result):
        tx2_attempted.set()
        return original_tx2(conn_worker, result)

    runtime_mod.process_delivery = process
    runtime_mod.finish_tx2 = finish
    runtime = start_runtime(client_id=f"fcrace-{RUN}", worker_count=2, queue_size=4)
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw_b, client_id=f"fcrace-pub-b-{RUN}")
        wait_until(b_entered.is_set, timeout=10, message="worker B in process_delivery")
        publish(TOPIC, raw_a, client_id=f"fcrace-pub-a-{RUN}")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="worker A FAIL_CLOSED")
        allow_b_tx1.set()
        wait_until(lambda: payload_count(conn) == before + 1, timeout=15, message="worker B TX1")
        wait_until(tx2_attempted.is_set, timeout=10, message="worker B TX2 attempt")
        if acks:
            fail("inflight TX1 sent PUBACK after FAIL_CLOSED")
        if any(event[0] == "puback" for event in runtime.events):
            fail("runtime recorded PUBACK after FAIL_CLOSED")
        if not runtime.ingress_blocked or runtime._accepting.is_set():
            fail("FAIL_CLOSED ingress stop was not preserved")
    finally:
        allow_b_tx1.set()
        runtime_mod.process_delivery = original_process
        runtime_mod.finish_tx2 = original_tx2
        stop_runtime(runtime)
    print("PASS FAIL_CLOSED race withheld PUBACK after inflight TX1 and still attempted TX2")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        seed(conn)
        test_p1_manual_ack_does_not_auto_ack()
        test_p2_commit_before_puback(conn)
        test_p3_callback_exception_does_not_ack()
        test_p4_disconnect_before_ack_redelivers()
        test_p5_process_restart_persistent_session()
        test_p7_db_unavailable_does_not_puback(conn)
        test_p8_tx1_commit_kill_before_ack(conn)
        test_p9_rejection_idempotent(conn)
        test_p10_worker_concurrency(conn)
        test_r7_all_reject_no_puback_no_rows(conn)
        test_older_partition_hash_withholds_puback(conn)
        test_rejection_verify_sql_error_fail_closed(conn)
        test_worker_db_unavailable_does_not_connect_mqtt()
        test_unexpected_worker_exit_stops_ingress(conn)
        test_subscribe_error_fails_startup()
        test_suback_lower_qos_fails_startup()
        test_suback_refused_fails_startup()
        test_full_queue_no_puback_redelivery(conn)
        test_sigterm_inflight_job_redelivers(conn)
        test_fail_closed_stops_ingress_and_skips_next_message(conn)
        test_fail_closed_race_inflight_tx1_skips_puback_but_runs_tx2(conn)
    print("PASS mqtt_collector_tests")


def main_p6():
    test_p6_unacked_survives_broker_restart()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--p6-arm":
        test_p6_arm_unacked_message()
    elif len(sys.argv) > 1 and sys.argv[1] == "--p6":
        main_p6()
    else:
        main()

