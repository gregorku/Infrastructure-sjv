"""Isolated MQTT collector checks P1–P10, E2.4.2-C and E3 Application ACK.

Uses only the disposable Mosquitto and PostgreSQL started by
``isolated-mqtt-collector-test.sh``. Refuses production hosts, databases and
the live SJV broker.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

import psycopg
from paho.mqtt.client import CallbackAPIVersion, Client
from paho.mqtt.enums import MQTTProtocolVersion

import sjv_collector.delivery as delivery_mod
import sjv_collector.runtime as runtime_mod
import sjv_ingest.orchestrator as orchestrator_mod
from sjv_collector.config import CollectorConfig
from sjv_collector.db import connect_collector
from sjv_collector.delivery import DeliveryJob, process_delivery, rejection_is_durable
from sjv_collector.mqtt_client import build_client
from sjv_collector.runtime import CollectorRuntime, CollectorStartError
from sjv_ingest.meter_ingress_filter import (
    INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
    INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
    IngressFailClosedError,
)
from sjv_ingest.mqtt_rejection import mqtt_delivery_sha256, previous_utc_month, utc_partition_month
from sjv_ingest.wire_esp import WireParseError
from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code

HEAD = "0041_meter_installation_display"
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
ACK_TOPIC = f"sjv/v1/dev/{DEVICE}/ack"
INSTANCE = "9f3c51a07be2d410"
MANUF = "TST"
ALLOW_ID = f"{int(RUN[:6], 16) % 0xFFFFFF:06x}a1"[:8]
HISTORICAL_ID = f"{int(RUN[:6], 16) % 0xFFFFFF:06x}b2"[:8]
RETIRED_ID = f"{int(RUN[:6], 16) % 0xFFFFFF:06x}c3"[:8]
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


DEFAULT_B_PAYLOAD = b"\x10\x20"


def format_b_frame(wmbus_hex, payload=DEFAULT_B_PAYLOAD):
    if not isinstance(payload, (bytes, bytearray)) or len(payload) != 2:
        fail("format B test payload must stay 2 bytes")
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)[::-1]
    after_l = (
        bytes([0x44])
        + manufacturer
        + ident
        + bytes([0x01, 0x07, 0x78, 0x11])
        + bytes(payload)
    )
    data = bytes([len(after_l) + 2]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def e3_unique_payload(seq):
    """Two-byte payload unique to one E3 seq; keeps access_number 17 and frame length."""

    return bytes((0xE3, seq & 0xFF))


def e3_allow_frame(seq):
    return format_b_frame(ALLOW_ID, e3_unique_payload(seq))


def header_only_frame(wmbus_hex):
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)[::-1]
    return bytes([0x2E, 0x44]) + manufacturer + ident


def bad_crc_frame(wmbus_hex):
    frame = bytearray(format_b_frame(wmbus_hex))
    frame[-1] ^= 0xFF
    return bytes(frame)


def telegram_item(frame_hex, *, seq):
    return {
        "rx": {"instance": INSTANCE, "boot": 17, "uptime_ms": 1000},
        "fmt": "B",
        "crc": True,
        "frame": frame_hex,
        "rssi": -70,
        "msg_key": f"{INSTANCE}-17-{seq}",
    }


def valid_body(frame_hex, *, seq=1):
    return {
        "v": 1,
        "tx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 2000,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        },
        "items": [telegram_item(frame_hex, seq=seq)],
    }


def mixed_body(*, allow_seq, unknown_seq, allow_frame=None):
    frame = format_b_frame(ALLOW_ID) if allow_frame is None else allow_frame
    body = valid_body(frame.hex(), seq=allow_seq)
    body["items"].append(
        telegram_item(format_b_frame(UNKNOWN_ID).hex(), seq=unknown_seq)
    )
    return body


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


def _ensure_collector_role(conn):
    if conn.execute("SELECT current_user").fetchone()[0] != "sjv_collector":
        conn.execute("SET ROLE sjv_collector")


def receipt_count(conn):
    _ensure_collector_role(conn)
    return conn.execute("SELECT count(*) FROM ingest_receipts").fetchone()[0]


def receipt_status_for_key(conn, msg_key):
    _ensure_collector_role(conn)
    row = conn.execute(
        """
        SELECT r.status
        FROM ingest_receipts AS r
        INNER JOIN ingest_payload_items AS i
          ON i.payload_id = r.payload_id
         AND i.payload_partition_month = r.payload_partition_month
         AND i.item_index = r.item_index
        WHERE i.msg_key = %s
        ORDER BY r.id DESC
        LIMIT 1
        """,
        (msg_key,),
    ).fetchone()
    return None if row is None else row[0]


def key_outcome(conn, msg_key):
    _ensure_collector_role(conn)
    row = conn.execute(
        "SELECT outcome FROM ingest_message_keys WHERE msg_key = %s",
        (msg_key,),
    ).fetchone()
    return None if row is None else row[0]


def start_ack_listener():
    received = []
    subscribed = threading.Event()
    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=f"ack-listen-{RUN}-{uuid.uuid4().hex[:6]}",
        clean_session=True,
        protocol=MQTTProtocolVersion.MQTTv311,
    )
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)

    def on_connect(cli, userdata, flags, reason_code, properties):
        cli.subscribe(ACK_TOPIC, qos=1)

    def on_subscribe(cli, userdata, mid, reason_code_list, properties):
        subscribed.set()

    def on_message(cli, userdata, message):
        received.append(message)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.connect(MQTT_HOST, MQTT_PORT, 30)
    client.loop_start()
    wait_until(lambda: client.is_connected(), message="ACK listener connect")
    wait_until(subscribed.is_set, message="ACK listener subscribe")
    return client, received


def stop_ack_listener(client):
    client.disconnect()
    client.loop_stop()


def decode_ack(message):
    if message.topic != ACK_TOPIC:
        fail(f"Application ACK topic mismatch: {message.topic}")
    if int(message.qos) != 1:
        fail(f"Application ACK QoS mismatch: {message.qos}")
    if bool(message.retain):
        fail("Application ACK must not be retained")
    try:
        body = json.loads(bytes(message.payload).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        fail(f"Application ACK is not JSON: {exc}")
    if body.get("v") != 1 or not isinstance(body.get("results"), list):
        fail(f"Application ACK wire shape mismatch: {body}")
    return body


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
    listener, received = start_ack_listener()
    payloads = payload_count(conn)
    rejections = rejection_count(conn)
    receipts = receipt_count(conn)
    runtime = start_runtime(client_id=f"r7-{RUN}")
    raw = json.dumps(valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=77)).encode("utf-8")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw, client_id=f"r7-pub-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="R7 all-reject Application ACK")
        wait_until(lambda: bool(acks), timeout=15, message="R7 all-reject PUBACK after Application ACK")
        body = decode_ack(received[0])
        results = {row["msg_key"]: row["status"] for row in body["results"]}
        if results.get(f"{INSTANCE}-17-77") != "unknown_meter":
            fail(f"R7 all-reject ACK mismatch: {results}")
        names = [event[0] for event in runtime.events]
        if "application_ack" not in names or "puback" not in names:
            fail(f"R7 all-reject missing runtime events: {names}")
        if names.index("application_ack") > names.index("puback"):
            fail("R7 all-reject sent PUBACK before Application ACK")
        if payload_count(conn) != payloads:
            fail("R7 all-reject created TX1")
        if rejection_count(conn) != rejections:
            fail("R7 all-reject wrote ingest_rejections")
        if receipt_count(conn) != receipts:
            fail("R7 all-reject wrote receipts")
        if runtime.ingress_blocked:
            fail("R7 all-reject stopped ingress")
        publish(TOPIC, raw, client_id=f"r7-pub-repeat-{RUN}")
        wait_until(lambda: len(received) >= 2, timeout=15, message="R7 all-reject repeated Application ACK")
        if payload_count(conn) != payloads or rejection_count(conn) != rejections:
            fail("R7 all-reject redelivery wrote forbidden rows")
        if receipt_count(conn) != receipts:
            fail("R7 all-reject redelivery wrote receipts")
        if runtime.ingress_blocked:
            fail("R7 all-reject redelivery stopped ingress")
    finally:
        runtime._client.ack = original_ack
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS R7 all-reject published unknown_meter ACK, then PUBACK, and wrote no forbidden rows")


def test_e3_application_ack_after_tx2(conn):
    listener, received = start_ack_listener()
    before_receipts = receipt_count(conn)
    runtime = start_runtime(client_id=f"e3-ok-{RUN}")
    raw = json.dumps(valid_body(e3_allow_frame(501).hex(), seq=501)).encode("utf-8")
    msg_key = f"{INSTANCE}-17-501"
    original_tx2 = runtime_mod.finish_tx2
    tx2_done = threading.Event()

    def finish(conn_worker, result):
        evaluated = original_tx2(conn_worker, result)
        tx2_done.set()
        return evaluated

    runtime_mod.finish_tx2 = finish
    try:
        publish(TOPIC, raw, client_id=f"e3-ok-pub-{RUN}")
        wait_until(tx2_done.is_set, timeout=15, message="E3 TX2 finished")
        wait_until(lambda: receipt_count(conn) >= before_receipts + 1, message="E3 TX2 receipt")
        wait_until(lambda: len(received) >= 1, timeout=15, message="E3 Application ACK")
        if not tx2_done.is_set():
            fail("E3 published Application ACK before TX2 finished")
        body = decode_ack(received[0])
        results = {row["msg_key"]: row["status"] for row in body["results"]}
        if results.get(msg_key) != "accepted":
            fail(f"E3 expected accepted ACK, got {results}")
        names = [event[0] for event in runtime.events]
        if "tx2_finished" not in names or "application_ack" not in names:
            fail(f"E3 missing runtime events: {names}")
        if names.index("tx2_finished") > names.index("application_ack"):
            fail("E3 published Application ACK before TX2 finished")
    finally:
        runtime_mod.finish_tx2 = original_tx2
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 Application ACK published after TX2 on the approved topic")


def test_e3_none_ack_does_not_publish(conn):
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"e3-none-{RUN}")
    original_tx2 = runtime_mod.finish_tx2

    def finish_none(conn_worker, result):
        evaluated = original_tx2(conn_worker, result)
        return SimpleNamespace(
            application_ack=None,
            evaluations=evaluated.evaluations,
            accepted=evaluated.accepted,
        )

    runtime_mod.finish_tx2 = finish_none
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=502)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"e3-none-pub-{RUN}")
        wait_until(
            lambda: receipt_status_for_key(conn, f"{INSTANCE}-17-502") is not None,
            timeout=15,
            message="E3 None TX2 receipt",
        )
        time.sleep(1.5)
        if received:
            fail("E3 published Application ACK when builder result was None")
    finally:
        runtime_mod.finish_tx2 = original_tx2
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 None Application ACK was not published")


def test_e3_tx2_exception_does_not_publish(conn):
    listener, received = start_ack_listener()
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"e3-tx2fail-{RUN}")
    original_tx2 = runtime_mod.finish_tx2

    def boom(conn_worker, result):
        raise RuntimeError("forced TX2 failure")

    runtime_mod.finish_tx2 = boom
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=503)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"e3-tx2fail-pub-{RUN}")
        wait_until(lambda: payload_count(conn) >= before + 1, timeout=15, message="E3 TX2 fail TX1")
        time.sleep(1.5)
        if received:
            fail("E3 published Application ACK after TX2 exception")
        if receipt_status_for_key(conn, f"{INSTANCE}-17-503") is not None:
            fail("E3 TX2 exception still wrote a receipt")
    finally:
        runtime_mod.finish_tx2 = original_tx2
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 TX2 exception withheld Application ACK")


def test_e3_crc_error_maps_to_invalid(conn):
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"e3-crc-{RUN}")
    raw = json.dumps(valid_body(bad_crc_frame(ALLOW_ID).hex(), seq=504)).encode("utf-8")
    msg_key = f"{INSTANCE}-17-504"
    try:
        publish(TOPIC, raw, client_id=f"e3-crc-pub-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="E3 CRC ACK")
        body = decode_ack(received[0])
        results = {row["msg_key"]: row["status"] for row in body["results"]}
        if results.get(msg_key) != "invalid":
            fail(f"E3 crc_error must ACK invalid, got {results}")
        if receipt_status_for_key(conn, msg_key) != "crc_error":
            fail("E3 crc_error receipt was not stored as crc_error")
        if key_outcome(conn, msg_key) != "crc_error":
            fail("E3 crc_error R20 outcome was not stored as crc_error")
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 crc_error stayed internal and Application ACK used invalid")


def test_e3_redelivery_acks_original_outcome(conn):
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"e3-dup-{RUN}")
    raw = json.dumps(valid_body(e3_allow_frame(505).hex(), seq=505)).encode("utf-8")
    msg_key = f"{INSTANCE}-17-505"
    try:
        publish(TOPIC, raw, client_id=f"e3-dup-pub-1-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="E3 first ACK")
        first = decode_ack(received[0])
        first_status = {row["msg_key"]: row["status"] for row in first["results"]}.get(msg_key)
        outcome = key_outcome(conn, msg_key)
        if first_status != "accepted" or outcome != "accepted":
            fail(f"E3 first delivery ACK/outcome mismatch ack={first_status} outcome={outcome}")
        publish(TOPIC, raw, client_id=f"e3-dup-pub-2-{RUN}")
        wait_until(lambda: len(received) >= 2, timeout=15, message="E3 redelivery ACK")
        second = decode_ack(received[1])
        second_status = {row["msg_key"]: row["status"] for row in second["results"]}.get(msg_key)
        if second_status != outcome:
            fail(f"E3 redelivery ACK {second_status} != original keys.outcome {outcome}")
        if second_status == "duplicate_delivery":
            fail("E3 redelivery used receipt-only duplicate_delivery as ACK status")
        if receipt_status_for_key(conn, msg_key) != "duplicate_delivery":
            fail("E3 redelivery receipt was not duplicate_delivery")
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 repeated delivery ACKed the original keys.outcome")


def test_e3_radio_dedup_acks_duplicate(conn):
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"e3-radio-{RUN}")
    frame = e3_allow_frame(511)
    first_raw = json.dumps(valid_body(frame.hex(), seq=511)).encode("utf-8")
    second_raw = json.dumps(valid_body(frame.hex(), seq=512)).encode("utf-8")
    first_key = f"{INSTANCE}-17-511"
    second_key = f"{INSTANCE}-17-512"
    try:
        publish(TOPIC, first_raw, client_id=f"e3-radio-pub-1-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="E3 radio first ACK")
        first = decode_ack(received[0])
        first_status = {row["msg_key"]: row["status"] for row in first["results"]}.get(first_key)
        if first_status != "accepted" or key_outcome(conn, first_key) != "accepted":
            fail(f"E3 radio first delivery was not accepted: {first_status}")
        publish(TOPIC, second_raw, client_id=f"e3-radio-pub-2-{RUN}")
        wait_until(lambda: len(received) >= 2, timeout=15, message="E3 radio duplicate ACK")
        second = decode_ack(received[1])
        second_status = {row["msg_key"]: row["status"] for row in second["results"]}.get(second_key)
        if second_status != "duplicate":
            fail(f"E3 radio dedup expected ACK duplicate, got {second_status}")
        if receipt_status_for_key(conn, second_key) != "duplicate":
            fail("E3 radio dedup receipt was not duplicate")
        if key_outcome(conn, second_key) != "duplicate":
            fail("E3 radio dedup keys.outcome was not duplicate")
        if first_raw == second_raw:
            fail("E3 radio dedup must use a new MQTT body/msg_key")
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 radio dedup ACKed duplicate for the same frame and a new msg_key")


def test_e3_mixed_batch_includes_unknown_meter(conn):
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"e3-mix-{RUN}")
    raw = json.dumps(
        mixed_body(allow_seq=506, unknown_seq=507, allow_frame=e3_allow_frame(506))
    ).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"e3-mix-pub-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="E3 mixed ACK")
        body = decode_ack(received[0])
        results = {row["msg_key"]: row["status"] for row in body["results"]}
        if results.get(f"{INSTANCE}-17-506") != "accepted":
            fail(f"E3 mixed ALLOW ACK mismatch: {results}")
        if results.get(f"{INSTANCE}-17-507") != "unknown_meter":
            fail(f"E3 mixed reject ACK mismatch: {results}")
        _ensure_collector_role(conn)
        stored = conn.execute(
            """
            SELECT payload, payload_sha256, size_bytes
            FROM ingest_payloads
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        if stored is None:
            fail("E3 mixed batch did not store a payload")
        payload = bytes(stored[0])
        if bytes(stored[1]) != hashlib.sha256(payload).digest() or stored[2] != len(payload):
            fail("E3 mixed stored payload integrity mismatch")
        stored_text = payload.decode("utf-8")
        if format_b_frame(UNKNOWN_ID).hex() in stored_text or UNKNOWN_ID in stored_text:
            fail("E3 mixed stored envelope still contains the rejected telegram")
        if e3_allow_frame(506).hex() not in stored_text:
            fail("E3 mixed stored envelope lost the allowed frame including CRC")
        names = [event[0] for event in runtime.events]
        for required in ("tx1_committed", "puback", "tx2_finished", "application_ack"):
            if required not in names:
                fail(f"E3 mixed batch missing runtime event {required}: {names}")
        if not (
            names.index("tx1_committed")
            < names.index("puback")
            < names.index("tx2_finished")
            < names.index("application_ack")
        ):
            fail(f"E3 mixed batch operation order mismatch: {names}")
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 mixed batch included unknown_meter")


def test_e3_r7_all_reject_does_not_publish_ack(conn):
    listener, received = start_ack_listener()
    payloads = payload_count(conn)
    rejections = rejection_count(conn)
    runtime = start_runtime(client_id=f"e3-r7-{RUN}")
    raw = json.dumps(valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=508)).encode("utf-8")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw, client_id=f"e3-r7-pub-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="E3 R7 Application ACK")
        wait_until(lambda: bool(acks), timeout=15, message="E3 R7 PUBACK after Application ACK")
        body = decode_ack(received[0])
        results = {row["msg_key"]: row["status"] for row in body["results"]}
        if results.get(f"{INSTANCE}-17-508") != "unknown_meter":
            fail(f"E3 R7 all-reject ACK mismatch: {results}")
        names = [event[0] for event in runtime.events]
        if names.index("application_ack") > names.index("puback"):
            fail("E3 R7 all-reject sent PUBACK before Application ACK")
        if payload_count(conn) != payloads:
            fail("E3 R7 all-reject created TX1")
        if rejection_count(conn) != rejections:
            fail("E3 R7 all-reject wrote ingest_rejections")
        if runtime.ingress_blocked:
            fail("E3 R7 all-reject stopped ingress")
    finally:
        runtime._client.ack = original_ack
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 R7 all-reject published Application ACK before PUBACK")


def _body_without_msg_key(frame_hex, *, seq=1, msg_key=None, omit=False):
    body = valid_body(frame_hex, seq=seq)
    if omit:
        body["items"][0].pop("msg_key", None)
    else:
        body["items"][0]["msg_key"] = msg_key
    return body


def test_isolated_invalid_msg_key_puback_and_continue(conn):
    listener, received = start_ack_listener()
    payloads = payload_count(conn)
    rejections = rejection_count(conn)
    receipts = receipt_count(conn)
    runtime = start_runtime(client_id=f"iso-{RUN}")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    log_handler = logging.Handler()
    records = []

    def emit(record):
        records.append(record.getMessage())

    log_handler.emit = emit
    delivery_logger = logging.getLogger("sjv_collector.delivery")
    runtime_logger = logging.getLogger("sjv_collector.runtime")
    previous_delivery_level = delivery_logger.level
    previous_runtime_level = runtime_logger.level
    delivery_logger.setLevel(logging.INFO)
    runtime_logger.setLevel(logging.INFO)
    delivery_logger.addHandler(log_handler)
    runtime_logger.addHandler(log_handler)
    isolated_unknown = json.dumps(
        _body_without_msg_key(header_only_frame(UNKNOWN_ID).hex(), omit=True)
    ).encode("utf-8")
    isolated_allow = json.dumps(
        _body_without_msg_key(format_b_frame(ALLOW_ID).hex(), seq=801, msg_key="")
    ).encode("utf-8")
    isolated_space = json.dumps(
        _body_without_msg_key(format_b_frame(ALLOW_ID).hex(), seq=802, msg_key="   ")
    ).encode("utf-8")
    isolated_bad = json.dumps(
        _body_without_msg_key(
            header_only_frame(UNKNOWN_ID).hex(), seq=803, msg_key="not-canonical"
        )
    ).encode("utf-8")
    try:
        for index, raw in enumerate(
            (isolated_unknown, isolated_allow, isolated_space, isolated_bad)
        ):
            publish(TOPIC, raw, client_id=f"iso-pub-{index}-{RUN}")
        wait_until(lambda: len(acks) >= 4, timeout=15, message="isolated PUBACK")
        if received:
            fail("isolated items published Application ACK")
        if payload_count(conn) != payloads:
            fail("isolated items created TX1")
        if rejection_count(conn) != rejections:
            fail("isolated items wrote ingest_rejections")
        if receipt_count(conn) != receipts:
            fail("isolated items wrote receipts")
        if runtime.ingress_blocked:
            fail("isolated items stopped ingress")
        publish(TOPIC, isolated_unknown, client_id=f"iso-repeat-{RUN}")
        wait_until(lambda: len(acks) >= 5, timeout=15, message="isolated redelivery PUBACK")
        if received or payload_count(conn) != payloads or runtime.ingress_blocked:
            fail("isolated redelivery changed durable state or stopped ingress")
        mixed = valid_body(format_b_frame(ALLOW_ID).hex(), seq=804)
        mixed["items"].append(
            _body_without_msg_key(header_only_frame(UNKNOWN_ID).hex(), omit=True)["items"][0]
        )
        publish(TOPIC, json.dumps(mixed).encode("utf-8"), client_id=f"iso-mix-{RUN}")
        wait_until(lambda: len(received) >= 1, timeout=15, message="mixed isolated ACK")
        mixed_ack = decode_ack(received[0])
        mixed_keys = [row["msg_key"] for row in mixed_ack["results"]]
        if mixed_keys != [f"{INSTANCE}-17-804"]:
            fail(f"mixed ACK must contain only canonical keys: {mixed_keys}")
        _ensure_collector_role(conn)
        mixed_stored = conn.execute(
            """
            SELECT payload, payload_sha256, size_bytes
            FROM ingest_payloads
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        mixed_payload = bytes(mixed_stored[0])
        if (
            bytes(mixed_stored[1]) != hashlib.sha256(mixed_payload).digest()
            or mixed_stored[2] != len(mixed_payload)
        ):
            fail("mixed isolated stored payload integrity mismatch")
        mixed_text = mixed_payload.decode("utf-8")
        if header_only_frame(UNKNOWN_ID).hex() in mixed_text or UNKNOWN_ID in mixed_text:
            fail("mixed isolated stored envelope still contains the isolated telegram")
        reject_mix = valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=805)
        reject_mix["items"].append(
            _body_without_msg_key(header_only_frame(UNKNOWN_ID).hex(), omit=True)["items"][0]
        )
        publish(TOPIC, json.dumps(reject_mix).encode("utf-8"), client_id=f"iso-rejmix-{RUN}")
        wait_until(lambda: len(received) >= 2, timeout=15, message="reject mix ACK")
        reject_ack = decode_ack(received[1])
        reject_keys = [row["msg_key"] for row in reject_ack["results"]]
        if reject_keys != [f"{INSTANCE}-17-805"]:
            fail(f"reject mix ACK must omit isolated item: {reject_keys}")
        follow = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=806)).encode(
            "utf-8"
        )
        before_follow = payload_count(conn)
        publish(TOPIC, follow, client_id=f"iso-follow-{RUN}")
        wait_until(
            lambda: payload_count(conn) >= before_follow + 1,
            timeout=15,
            message="follow-up valid delivery",
        )
        if runtime.ingress_blocked:
            fail("follow-up delivery stopped ingress")
        joined = "\n".join(records)
        if "event=isolated_reject" not in joined:
            fail("isolated reject event missing from logs")
        if "REJECTED_RAW_WMBUS_MISSING_MSG_KEY" not in joined:
            fail("isolated reject reason_code missing from logs")
        for secret in (
            isolated_unknown.decode("utf-8"),
            UNKNOWN_ID,
            ALLOW_ID,
            f"{INSTANCE}-17-804",
        ):
            if secret in joined:
                fail("isolated reject log leaked payload or identity")
        names = [event[0] for event in runtime.events]
        if "isolated_reject" not in names:
            fail(f"runtime missing isolated_reject event: {names}")
    finally:
        delivery_logger.removeHandler(log_handler)
        runtime_logger.removeHandler(log_handler)
        delivery_logger.setLevel(previous_delivery_level)
        runtime_logger.setLevel(previous_runtime_level)
        runtime._client.ack = original_ack
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS isolated invalid msg_key PUBACK, no ACK, collector continued")


def test_e3_r7_all_reject_publish_failure_withholds_puback(conn):
    payloads = payload_count(conn)
    runtime = start_runtime(client_id=f"e3-r7-fail-{RUN}")
    original_enqueue = runtime_mod.enqueue_application_ack
    runtime_mod.enqueue_application_ack = lambda *args, **kwargs: None
    raw = json.dumps(valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=513)).encode("utf-8")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw, client_id=f"e3-r7-fail-pub-{RUN}")
        time.sleep(2)
        if acks:
            fail("E3 R7 publish failure still produced a PUBACK")
        if payload_count(conn) != payloads:
            fail("E3 R7 publish failure created TX1")
        if runtime.ingress_blocked:
            fail("E3 R7 publish failure stopped ingress")
    finally:
        runtime._client.ack = original_ack
        runtime_mod.enqueue_application_ack = original_enqueue
        stop_runtime(runtime)
    print("PASS E3 R7 all-reject withheld PUBACK after Application ACK publish failure")


def test_e3_pre_tx1_rejection_does_not_publish_ack(conn):
    listener, received = start_ack_listener()
    raw = b'{"e3-reject":true'
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)
    runtime = start_runtime(client_id=f"e3-rej-{RUN}")
    try:
        publish(TOPIC, raw, client_id=f"e3-rej-pub-{RUN}")
        wait_until(lambda: rejection_count(conn, digest) == before + 1, message="E3 rejection row")
        time.sleep(1.5)
        if received:
            fail("E3 pre-TX1 rejection published Application ACK")
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 pre-TX1 rejection published no Application ACK")


def test_e3_publish_failure_keeps_tx2(conn):
    before_receipts = receipt_count(conn)
    runtime = start_runtime(client_id=f"e3-pubfail-{RUN}")
    original_enqueue = runtime_mod.enqueue_application_ack
    runtime_mod.enqueue_application_ack = lambda *args, **kwargs: None
    raw = json.dumps(valid_body(e3_allow_frame(509).hex(), seq=509)).encode("utf-8")
    msg_key = f"{INSTANCE}-17-509"
    try:
        publish(TOPIC, raw, client_id=f"e3-pubfail-pub-{RUN}")
        wait_until(
            lambda: receipt_status_for_key(conn, msg_key) is not None,
            timeout=15,
            message="E3 publish-failure TX2 receipt",
        )
        if receipt_count(conn) < before_receipts + 1:
            fail("E3 publish failure rolled back TX2")
        if receipt_status_for_key(conn, msg_key) != "accepted":
            fail("E3 publish failure changed the committed TX2 receipt")
        if any(event[0] == "application_ack" for event in runtime.events):
            fail("E3 recorded a successful Application ACK after publish failure")
    finally:
        runtime_mod.enqueue_application_ack = original_enqueue
        stop_runtime(runtime)
    print("PASS E3 publish failure left TX2 committed")


def test_e3_fail_closed_race_can_publish_ack_after_tx2(conn):
    listener, received = start_ack_listener()
    before = payload_count(conn)
    raw_b = json.dumps(valid_body(e3_allow_frame(510).hex(), seq=510)).encode("utf-8")
    raw_a = json.dumps(valid_body(e3_allow_frame(511).hex(), seq=511)).encode("utf-8")
    b_entered = threading.Event()
    allow_b_tx1 = threading.Event()
    tx2_attempted = threading.Event()
    original_process = runtime_mod.process_delivery
    original_tx2 = runtime_mod.finish_tx2

    def process(conn_worker, job):
        if job.raw == raw_b:
            b_entered.set()
            if not allow_b_tx1.wait(15):
                fail("E3 worker B TX1 was not released")
            return original_process(conn_worker, job)
        if job.raw == raw_a:
            if not b_entered.wait(15):
                fail("E3 worker B did not enter process_delivery")

            def boom(*args, **kwargs):
                raise IngressFailClosedError("allowlist")

            return original_process(conn_worker, job, accept=boom)
        return original_process(conn_worker, job)

    def finish(conn_worker, result):
        tx2_attempted.set()
        return original_tx2(conn_worker, result)

    runtime_mod.process_delivery = process
    runtime_mod.finish_tx2 = finish
    runtime = start_runtime(client_id=f"e3-fcrace-{RUN}", worker_count=2, queue_size=4)
    hop_b = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: hop_b.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw_b, client_id=f"e3-fcrace-pub-b-{RUN}")
        wait_until(b_entered.is_set, timeout=10, message="E3 worker B in process_delivery")
        publish(TOPIC, raw_a, client_id=f"e3-fcrace-pub-a-{RUN}")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="E3 FAIL_CLOSED")
        allow_b_tx1.set()
        wait_until(lambda: payload_count(conn) == before + 1, timeout=15, message="E3 worker B TX1")
        wait_until(tx2_attempted.is_set, timeout=10, message="E3 worker B TX2")
        wait_until(
            lambda: receipt_status_for_key(conn, f"{INSTANCE}-17-510") is not None,
            timeout=15,
            message="E3 FAIL_CLOSED TX2 receipt",
        )
        if hop_b:
            fail("E3 FAIL_CLOSED race sent Hop B PUBACK")
        # MQTT may already be disconnected by FAIL_CLOSED; publish is best-effort.
        time.sleep(1.0)
        if received:
            body = decode_ack(received[0])
            results = {row["msg_key"]: row["status"] for row in body["results"]}
            if results.get(f"{INSTANCE}-17-510") != "accepted":
                fail(f"E3 FAIL_CLOSED Application ACK mismatch: {results}")
        if not runtime.ingress_blocked:
            fail("E3 FAIL_CLOSED ingress stop was not preserved")
    finally:
        allow_b_tx1.set()
        runtime_mod.process_delivery = original_process
        runtime_mod.finish_tx2 = original_tx2
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS E3 FAIL_CLOSED race kept TX2 and attempted Application ACK only if MQTT allowed")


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
    original_classify = runtime_mod.classify_ingress_delivery

    def boom(*args, **kwargs):
        raise WireParseError("older partition probe")

    def classify_without_writer(conn_worker, job):
        return original_classify(conn_worker, job, classify=boom)

    runtime_mod.classify_ingress_delivery = classify_without_writer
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
        runtime_mod.classify_ingress_delivery = original_classify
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
    hold = threading.Event()
    original = runtime_mod.classify_ingress_delivery
    acks = []

    def slow(conn_worker, job, **kwargs):
        if not hold.wait(40):
            fail("queue-full hold was not released")
        return original(conn_worker, job, **kwargs)

    runtime_mod.classify_ingress_delivery = slow
    runtime = start_runtime(
        client_id=f"qfull-{RUN}",
        worker_count=1,
        queue_size=1,
        ingress_queue_size=1,
    )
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
        runtime_mod.classify_ingress_delivery = original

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
    process_delivery_entered = threading.Event()
    process_delivery_finished = threading.Event()
    original = runtime_mod.process_delivery
    acks = []

    def slow(conn_worker, job, **kwargs):
        process_delivery_entered.set()
        if not hold.wait(40):
            fail("SIGTERM hold was not released")
        try:
            return original(conn_worker, job, **kwargs)
        finally:
            process_delivery_finished.set()

    runtime_mod.process_delivery = slow
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=220)).encode("utf-8")
    stopper = None
    try:
        publish(TOPIC, raw, client_id=f"term-pub-{RUN}")
        wait_until(
            process_delivery_entered.is_set,
            message="SIGTERM process_delivery entered",
        )
        if payload_count(conn) != before:
            fail("SIGTERM TX1 committed before process_delivery hold")
        if acks:
            fail("SIGTERM PUBACKed before TX1 completed")
        stopper = threading.Thread(target=runtime.stop, name="sigterm-stop")
        stopper.start()
        stopper.join(timeout=25)
        if stopper.is_alive():
            fail("SIGTERM stop path did not finish within the bounded wait")
        if acks:
            fail("SIGTERM path PUBACKed an unfinished job")
        if payload_count(conn) != before:
            fail("SIGTERM TX1 committed while process_delivery was held")
        hold.set()
        wait_until(
            process_delivery_finished.is_set,
            timeout=10,
            message="SIGTERM old worker finished",
        )
        wait_until(lambda: not runtime._has_inflight(), timeout=10, message="SIGTERM job release")
        if acks:
            fail("unfinished job received PUBACK after shutdown disconnect")
        wait_until(
            lambda: payload_count(conn) >= before + 1,
            timeout=10,
            message="SIGTERM first TX1",
        )
        if acks:
            fail("SIGTERM PUBACKed before redelivery")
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


def test_ingress_fail_closed_logs_safe_cause_diagnostics(conn):
    secret_id = "27282728"
    secret_payload = "SECRET_PAYLOAD"
    secret_url = "postgresql://sjv:secret@db/sjv"
    cause = psycopg.errors.InsufficientPrivilege(
        f"permission denied for {secret_id} {secret_payload} {secret_url}"
    )
    try:
        raise cause
    except psycopg.Error as original:
        try:
            raise IngressFailClosedError(
                "allowlist lookup failed",
                reason_code=INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
            ) from original
        except IngressFailClosedError as wrapped:
            lookup_error = wrapped
    locked_cause = psycopg.errors.UndefinedFunction("sjv_meter_ingress_lock missing")
    try:
        raise locked_cause
    except psycopg.Error as original:
        try:
            raise IngressFailClosedError(
                "allowlist locked lookup failed",
                reason_code=INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
            ) from original
        except IngressFailClosedError as wrapped:
            locked_error = wrapped

    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = Capture()
    logger = logging.getLogger("sjv_collector.delivery")
    logger.addHandler(handler)
    previous_level = logger.level
    logger.setLevel(logging.ERROR)
    job = DeliveryJob(
        topic=TOPIC,
        raw=b'{"v":1}',
        mid=41,
        qos=1,
        received_at=datetime.now(timezone.utc),
    )
    try:
        lookup_result = process_delivery(
            conn,
            job,
            accept=lambda *args, **kwargs: (_ for _ in ()).throw(lookup_error),
        )
        locked_result = process_delivery(
            conn,
            job,
            accept=lambda *args, **kwargs: (_ for _ in ()).throw(locked_error),
        )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)

    text = "\n".join(records)
    if lookup_result.outcome.value != "fail_closed" or lookup_result.puback_allowed:
        fail("lookup fail-closed result changed")
    if locked_result.outcome.value != "fail_closed" or locked_result.puback_allowed:
        fail("locked lookup fail-closed result changed")
    if "cause_type=InsufficientPrivilege" not in text or "sqlstate=42501" not in text:
        fail("lookup cause type or SQLSTATE was not logged")
    if "allowlist_phase=allowlist lookup failed" not in text:
        fail("lookup allowlist phase was not logged")
    if "reason_code=ALLOWLIST_LOOKUP_FAILED" not in text:
        fail("lookup reason_code was not logged")
    if "cause_type=UndefinedFunction" not in text or "sqlstate=42883" not in text:
        fail("locked lookup cause type or SQLSTATE was not logged")
    if "allowlist_phase=allowlist locked lookup failed" not in text:
        fail("locked lookup allowlist phase was not logged")
    if "reason_code=ALLOWLIST_LOCKED_LOOKUP_FAILED" not in text:
        fail("locked lookup reason_code was not logged")
    if "cause_present=True" not in text:
        fail("cause presence was not logged")
    if lookup_error.__cause__ is None or lookup_error.__cause__.sqlstate != "42501":
        fail("lookup cause or SQLSTATE was not preserved")
    if locked_error.__cause__ is None or locked_error.__cause__.sqlstate != "42883":
        fail("locked lookup cause or SQLSTATE was not preserved")
    for secret in (secret_id, secret_payload, secret_url, "postgresql://"):
        if secret in text:
            fail("fail-closed diagnostics leaked a sensitive value")
    print("PASS IngressFailClosedError logged safe cause diagnostics")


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
    raw_a = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=402)).encode("utf-8")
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


def _wait_ingress_idle(runtime, timeout=10):
    wait_until(
        lambda: runtime.ingress_jobs.qsize() == 0
        and not runtime._has_inflight(),
        timeout=timeout,
        message="ingress idle",
    )


def test_unauthorized_receiver_does_not_enter_main_queue(conn):
    unknown_topic = "sjv/v1/dev/unknown-receiver/telegrams"
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=601)).encode("utf-8")
    digest = mqtt_delivery_sha256(unknown_topic, raw)
    before_payloads = payload_count(conn)
    before_rejections = rejection_count(conn, digest)
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"unauth-{RUN}")
    try:
        publish(
            unknown_topic,
            raw,
            client_id=f"unauth-pub-{RUN}",
        )
        wait_until(
            lambda: any(event[0] == "puback" for event in runtime.events),
            timeout=10,
            message="unknown receiver PUBACK",
        )
        _wait_ingress_idle(runtime)
        if runtime.jobs.qsize() != 0:
            fail("unauthorized receiver entered runtime.jobs")
        if rejection_count(conn, digest) != before_rejections:
            fail("unknown receiver wrote ingest_rejections")
        if payload_count(conn) != before_payloads:
            fail("unknown receiver created ingest_payloads")
        if received:
            fail("unknown receiver published Application ACK")
        if any(event[0] == "application_ack" for event in runtime.events):
            fail("unknown receiver recorded Application ACK")
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
    print("PASS unknown receiver stayed off runtime.jobs without rejection")


def test_unknown_meter_does_not_enter_main_queue(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"unkmeter-{RUN}")
    raw = json.dumps(valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=602)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"unkmeter-pub-{RUN}")
        _wait_ingress_idle(runtime)
        if runtime.jobs.qsize() != 0:
            fail("unknown meter entered runtime.jobs")
        if payload_count(conn) != before:
            fail("unknown meter created ingest_payloads")
    finally:
        stop_runtime(runtime)
    print("PASS unknown meter stayed off runtime.jobs and created no payload")


def test_allowed_meter_enters_main_queue(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"allowq-{RUN}")
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=603)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"allowq-pub-{RUN}")
        wait_until(lambda: payload_count(conn) >= before + 1, timeout=15, message="allowed TX1")
    finally:
        stop_runtime(runtime)
    print("PASS allowed meter reached TX processing")


def test_mixed_batch_allowed_item_uses_main_queue(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"mixq-{RUN}")
    raw = json.dumps(mixed_body(allow_seq=604, unknown_seq=704)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"mixq-pub-{RUN}")
        wait_until(lambda: payload_count(conn) >= before + 1, timeout=15, message="mixed TX1")
    finally:
        stop_runtime(runtime)
    print("PASS mixed batch stored allowed item")


def test_missing_msg_key_does_not_enter_main_queue(conn):
    runtime = start_runtime(client_id=f"nomsg-{RUN}")
    body = valid_body(format_b_frame(ALLOW_ID).hex(), seq=605)
    body["items"][0].pop("msg_key", None)
    raw = json.dumps(body).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"nomsg-pub-{RUN}")
        _wait_ingress_idle(runtime)
        if runtime.jobs.qsize() != 0:
            fail("isolated msg_key batch entered runtime.jobs")
    finally:
        stop_runtime(runtime)
    print("PASS missing msg_key stayed off runtime.jobs")


def test_noncanonical_msg_key_does_not_enter_main_queue(conn):
    runtime = start_runtime(client_id=f"badkey-{RUN}")
    body = valid_body(format_b_frame(ALLOW_ID).hex(), seq=606)
    body["items"][0]["msg_key"] = "not-canonical"
    raw = json.dumps(body).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"badkey-pub-{RUN}")
        _wait_ingress_idle(runtime)
        if runtime.jobs.qsize() != 0:
            fail("noncanonical msg_key batch entered runtime.jobs")
    finally:
        stop_runtime(runtime)
    print("PASS noncanonical msg_key stayed off runtime.jobs")


def _assert_inactive_receiver_audit(
    conn, runtime, received, digest, raw, before_payloads, before_items, label
):
    wait_until(
        lambda: rejection_count(conn, digest) == 1,
        timeout=10,
        message=f"{label} auth_failed rejection",
    )
    wait_until(
        lambda: any(event[0] == "puback" for event in runtime.events),
        timeout=10,
        message=f"{label} PUBACK",
    )
    _wait_ingress_idle(runtime)
    if runtime.jobs.qsize() != 0:
        fail(f"{label} receiver entered runtime.jobs")
    row = bootstrap(
        conn,
        """
        SELECT reason, payload_id, detail
        FROM ingest_rejections
        WHERE detail->>'delivery_sha256' = %s
        """,
        (digest,),
    ).fetchone()
    if row is None or row[0] != "auth_failed":
        fail(f"{label} receiver must write auth_failed: {row!r}")
    if row[1] is not None:
        fail(f"{label} rejection stored payload_id")
    detail = row[2]
    blob = json.dumps(detail)
    frame_hex = format_b_frame(ALLOW_ID).hex()
    if raw.decode("latin1") in blob or raw.hex() in blob:
        fail(f"{label} rejection stored original payload")
    if ALLOW_ID in blob or frame_hex in blob:
        fail(f"{label} rejection stored telegram content")
    extra = set(detail) - {
        "delivery_sha256",
        "size_bytes",
        "device_code",
        "endpoint_code",
    }
    if extra:
        fail(f"{label} rejection stored unexpected detail keys {sorted(extra)}")
    if payload_count(conn) != before_payloads:
        fail(f"{label} receiver created ingest_payloads")
    if conn.execute("SELECT count(*) FROM ingest_payload_items").fetchone()[0] != before_items:
        fail(f"{label} receiver created ingest_payload_items")
    if received:
        fail(f"{label} receiver published Application ACK")
    if any(event[0] == "application_ack" for event in runtime.events):
        fail(f"{label} receiver recorded Application ACK")


def test_disabled_receiver_writes_auth_failed_without_payload(conn):
    bootstrap(conn, "UPDATE devices SET status = 'disabled' WHERE code = %s", (DEVICE,))
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=607)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before_payloads = payload_count(conn)
    before_items = conn.execute("SELECT count(*) FROM ingest_payload_items").fetchone()[0]
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"disabled-{RUN}")
    try:
        publish(TOPIC, raw, client_id=f"disabled-pub-{RUN}")
        _assert_inactive_receiver_audit(
            conn,
            runtime,
            received,
            digest,
            raw,
            before_payloads,
            before_items,
            "disabled",
        )
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
        bootstrap(conn, "UPDATE devices SET status = 'active' WHERE code = %s", (DEVICE,))
    print("PASS disabled receiver wrote auth_failed without payload or Application ACK")


def test_revoked_receiver_writes_auth_failed_without_payload(conn):
    bootstrap(conn, "UPDATE devices SET status = 'revoked' WHERE code = %s", (DEVICE,))
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=608)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before_payloads = payload_count(conn)
    before_items = conn.execute("SELECT count(*) FROM ingest_payload_items").fetchone()[0]
    listener, received = start_ack_listener()
    runtime = start_runtime(client_id=f"revoked-{RUN}")
    try:
        publish(TOPIC, raw, client_id=f"revoked-pub-{RUN}")
        _assert_inactive_receiver_audit(
            conn,
            runtime,
            received,
            digest,
            raw,
            before_payloads,
            before_items,
            "revoked",
        )
    finally:
        stop_runtime(runtime)
        stop_ack_listener(listener)
        bootstrap(conn, "UPDATE devices SET status = 'active' WHERE code = %s", (DEVICE,))
    print("PASS revoked receiver wrote auth_failed without payload or Application ACK")


def test_inactive_receiver_write_failure_fail_closed(conn):
    bootstrap(conn, "UPDATE devices SET status = 'disabled' WHERE code = %s", (DEVICE,))
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=609)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    original = orchestrator_mod.persist_pre_tx1_mqtt_rejection

    def boom(*args, **kwargs):
        raise RuntimeError("rejection write failed")

    orchestrator_mod.persist_pre_tx1_mqtt_rejection = boom
    runtime = start_runtime(client_id=f"inact-write-{RUN}")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw, client_id=f"inact-write-pub-{RUN}")
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="inactive write FAIL_CLOSED")
        if acks:
            fail("inactive receiver write failure produced a PUBACK")
        if rejection_count(conn, digest) != 0:
            fail("inactive receiver write failure stored a rejection")
        if not runtime.ingress_blocked:
            fail("inactive receiver write failure did not stop ingress")
    finally:
        orchestrator_mod.persist_pre_tx1_mqtt_rejection = original
        stop_runtime(runtime)
        bootstrap(conn, "UPDATE devices SET status = 'active' WHERE code = %s", (DEVICE,))
    print("PASS inactive receiver write failure stayed FAIL_CLOSED without PUBACK")


def test_inactive_receiver_verify_failure_fail_closed(conn):
    bootstrap(conn, "UPDATE devices SET status = 'disabled' WHERE code = %s", (DEVICE,))
    raw = json.dumps(valid_body(format_b_frame(ALLOW_ID).hex(), seq=610)).encode("utf-8")
    digest = mqtt_delivery_sha256(TOPIC, raw)
    before = rejection_count(conn, digest)
    original = delivery_mod.rejection_is_durable

    def boom(*args, **kwargs):
        raise psycopg.OperationalError("rejection verify failed")

    delivery_mod.rejection_is_durable = boom
    runtime = start_runtime(client_id=f"inact-verify-{RUN}")
    acks = []
    original_ack = runtime._client.ack
    runtime._client.ack = lambda mid, qos: acks.append(mid) or original_ack(mid, qos)
    try:
        publish(TOPIC, raw, client_id=f"inact-verify-pub-{RUN}")
        wait_until(
            lambda: rejection_count(conn, digest) == before + 1,
            message="inactive verify rejection row",
        )
        wait_until(lambda: runtime.ingress_blocked, timeout=10, message="inactive verify FAIL_CLOSED")
        if acks:
            fail("inactive receiver verify failure produced a PUBACK")
    finally:
        delivery_mod.rejection_is_durable = original
        stop_runtime(runtime)
        bootstrap(conn, "UPDATE devices SET status = 'active' WHERE code = %s", (DEVICE,))
    print("PASS inactive receiver verify failure stayed FAIL_CLOSED without PUBACK")


def _seed_blocked_meter(conn, wmbus_id, *, status, meter_key, close_installation):
    bootstrap(
        conn,
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
        VALUES (decode(%s, 'hex'), 'cold_water', %s, %s, 'TST')
        """,
        (meter_key, status, wmbus_id),
    )
    meter_id = bootstrap(
        conn, "SELECT id FROM meters WHERE wmbus_id = %s", (wmbus_id,)
    ).fetchone()[0]
    apartment_id = bootstrap(
        conn, "SELECT id FROM apartments WHERE unit_number = '1' ORDER BY id DESC LIMIT 1"
    ).fetchone()[0]
    user_id = bootstrap(
        conn, "SELECT id FROM users WHERE email = %s", (f"col-{RUN}@sjv.test",)
    ).fetchone()[0]
    bootstrap(
        conn,
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        ) VALUES (%s, %s, now(), 0, 'mqtt-collector-blocked', %s)
        """,
        (meter_id, apartment_id, user_id),
    )
    if close_installation:
        bootstrap(
            conn,
            """
            UPDATE meter_installations
               SET removed_at = now(), final_value = 0
             WHERE meter_id = %s AND removed_at IS NULL
            """,
            (meter_id,),
        )


def test_historical_meter_does_not_enter_main_queue(conn):
    _seed_blocked_meter(
        conn,
        HISTORICAL_ID,
        status="active",
        meter_key=f"c1{RUN}0000000002"[:16],
        close_installation=True,
    )
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"hist-{RUN}")
    raw = json.dumps(valid_body(format_b_frame(HISTORICAL_ID).hex(), seq=608)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"hist-pub-{RUN}")
        _wait_ingress_idle(runtime)
        if runtime.jobs.qsize() != 0:
            fail("historical meter entered runtime.jobs")
        if payload_count(conn) != before:
            fail("historical meter created ingest_payloads")
    finally:
        stop_runtime(runtime)
    print("PASS historical meter stayed off runtime.jobs and created no payload")


def test_retired_meter_does_not_enter_main_queue(conn):
    _seed_blocked_meter(
        conn,
        RETIRED_ID,
        status="retired",
        meter_key=f"c2{RUN}0000000003"[:16],
        close_installation=True,
    )
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"retired-{RUN}")
    raw = json.dumps(valid_body(format_b_frame(RETIRED_ID).hex(), seq=609)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"retired-pub-{RUN}")
        _wait_ingress_idle(runtime)
        if runtime.jobs.qsize() != 0:
            fail("retired meter entered runtime.jobs")
        if payload_count(conn) != before:
            fail("retired meter created ingest_payloads")
    finally:
        stop_runtime(runtime)
    print("PASS retired meter stayed off runtime.jobs and created no payload")


def test_rejected_meter_creates_no_ingest_payload(conn):
    before = payload_count(conn)
    runtime = start_runtime(client_id=f"nopayload-{RUN}")
    raw = json.dumps(valid_body(header_only_frame(UNKNOWN_ID).hex(), seq=610)).encode("utf-8")
    try:
        publish(TOPIC, raw, client_id=f"nopayload-pub-{RUN}")
        _wait_ingress_idle(runtime)
        if payload_count(conn) != before:
            fail("rejected meter created ingest_payloads")
        if runtime.jobs.qsize() != 0:
            fail("rejected meter entered runtime.jobs")
    finally:
        stop_runtime(runtime)
    print("PASS rejected meter created no ingest_payloads")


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
        test_isolated_invalid_msg_key_puback_and_continue(conn)
        test_older_partition_hash_withholds_puback(conn)
        test_rejection_verify_sql_error_fail_closed(conn)
        test_worker_db_unavailable_does_not_connect_mqtt()
        test_unexpected_worker_exit_stops_ingress(conn)
        test_subscribe_error_fails_startup()
        test_suback_lower_qos_fails_startup()
        test_suback_refused_fails_startup()
        test_full_queue_no_puback_redelivery(conn)
        test_sigterm_inflight_job_redelivers(conn)
        test_ingress_fail_closed_logs_safe_cause_diagnostics(conn)
        test_fail_closed_stops_ingress_and_skips_next_message(conn)
        test_fail_closed_race_inflight_tx1_skips_puback_but_runs_tx2(conn)
        test_unauthorized_receiver_does_not_enter_main_queue(conn)
        test_unknown_meter_does_not_enter_main_queue(conn)
        test_allowed_meter_enters_main_queue(conn)
        test_mixed_batch_allowed_item_uses_main_queue(conn)
        test_missing_msg_key_does_not_enter_main_queue(conn)
        test_noncanonical_msg_key_does_not_enter_main_queue(conn)
        test_disabled_receiver_writes_auth_failed_without_payload(conn)
        test_revoked_receiver_writes_auth_failed_without_payload(conn)
        test_inactive_receiver_write_failure_fail_closed(conn)
        test_inactive_receiver_verify_failure_fail_closed(conn)
        test_historical_meter_does_not_enter_main_queue(conn)
        test_retired_meter_does_not_enter_main_queue(conn)
        test_rejected_meter_creates_no_ingest_payload(conn)
        test_e3_application_ack_after_tx2(conn)
        test_e3_none_ack_does_not_publish(conn)
        test_e3_tx2_exception_does_not_publish(conn)
        test_e3_crc_error_maps_to_invalid(conn)
        test_e3_redelivery_acks_original_outcome(conn)
        test_e3_radio_dedup_acks_duplicate(conn)
        test_e3_mixed_batch_includes_unknown_meter(conn)
        test_e3_r7_all_reject_does_not_publish_ack(conn)
        test_e3_r7_all_reject_publish_failure_withholds_puback(conn)
        test_e3_pre_tx1_rejection_does_not_publish_ack(conn)
        test_e3_publish_failure_keeps_tx2(conn)
        test_e3_fail_closed_race_can_publish_ack_after_tx2(conn)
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

