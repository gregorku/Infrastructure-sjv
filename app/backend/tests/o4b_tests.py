"""O4-B integration checks: registration, P4, proof_basis, uint ranges, privileges.

Uint64 integrity note
---------------------
``trusted_esp_accept`` is not in this repository yet. Strict rejection of
non-integral / out-of-range ``rx_boot``, ``rx_uptime_ms`` and
``device_rx_unix_ms`` MUST happen there before INSERT with
``proof_basis='esp_queue_v1'`` so PostgreSQL ``numeric(20,0)`` cannot round a
float. Until then the available gates are:

1. ``sjv_ingest.validate._source_time`` (types + uint32/uint64 ranges)
2. ``accept()`` BLOCKING on ``invalid_time``
3. DB CHECK constraints on items/receipts
4. ``esp_queue_immutable_v1`` when hashing (evaluator / restore path)
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from decimal import Decimal

import psycopg

from sjv_ingest.contract import Envelope, Frame, Item, SourceTime
from sjv_ingest.esp_queue_immutable import esp_queue_immutable_v1
from sjv_ingest.evaluator import evaluate_item
from sjv_ingest.restore import load_envelope
from sjv_ingest.service import IngestRejected, accept

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)

UINT32_MAX = 4294967295
UINT64_MAX = 18446744073709551615
INSTANCE_A = "aaaaaaaaaaaaaaaa"
INSTANCE_B = "bbbbbbbbbbbbbbbb"
INSTANCE_C = "cccccccccccccccc"
INSTANCE_ADMIN = "eeeeeeeeeeeeeeee"


def fail(message):
    raise SystemExit(message)


def bootstrap_sql(conn, sql, params=None):
    previous = conn.execute("SELECT current_user").fetchone()[0]
    conn.execute("RESET ROLE")
    try:
        if params is None:
            return conn.execute(sql)
        return conn.execute(sql, params)
    finally:
        if previous == "sjv_collector":
            conn.execute("SET ROLE sjv_collector")


def expect_sqlstate(conn, sql, params, expected, label):
    try:
        conn.execute(sql, params)
    except psycopg.Error as exc:
        if exc.sqlstate != expected:
            fail(f"{label}: expected {expected}, got {exc.sqlstate}: {exc}")
        return
    fail(f"{label}: expected sqlstate {expected}")


def msg_key(instance_id, boot, seq=1):
    return f"{instance_id}-{boot}-{seq}"


def create_device(conn, code):
    row = bootstrap_sql(
        conn,
        """
        INSERT INTO devices (code, kind, status)
        VALUES (%s, 'esp32', 'active')
        RETURNING id
        """,
        (code,),
    ).fetchone()
    return row[0]


def create_mqtt_source(conn, code, device_id):
    endpoint_id = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_endpoints (code, transport, status)
        VALUES (%s, 'mqtt', 'active')
        RETURNING id
        """,
        (f"ep-{code}",),
    ).fetchone()[0]
    source_id = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        RETURNING id
        """,
        (code, device_id),
    ).fetchone()[0]
    return source_id, endpoint_id


def insert_payload(
    conn,
    source_id,
    endpoint_id,
    device_id,
    body,
    received_at,
    *,
    transport="mqtt",
):
    row = conn.execute(
        """
        INSERT INTO ingest_payloads (
            ingest_source_id, endpoint_id, device_id, transport, received_at,
            content_kind, payload, origin, partition_month
        ) VALUES (
            %s, %s, %s, %s, %s,
            'opaque', %s, 'received',
            date_trunc('month', %s AT TIME ZONE 'UTC')::date
        )
        RETURNING id, partition_month
        """,
        (source_id, endpoint_id, device_id, transport, received_at, body, received_at),
    ).fetchone()
    return row[0], row[1]


def insert_esp_item(
    conn,
    payload_id,
    month,
    *,
    body,
    instance_id,
    boot,
    uptime_ms,
    seq=1,
    proof_basis="esp_queue_v1",
    device_rx_unix_ms=None,
    rx_instance_id=None,
    msg_key_override=None,
    namespace="mqtt",
    rx_boot=None,
):
    key = msg_key_override if msg_key_override is not None else msg_key(instance_id, boot, seq)
    rx_id = instance_id if rx_instance_id is None else rx_instance_id
    boot_col = boot if rx_boot is None else rx_boot
    return conn.execute(
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven,
            rx_instance_id, rx_boot, rx_uptime_ms, device_rx_unix_ms,
            frame_original, frame_format, crc_included, rssi
        ) VALUES (
            %s, %s, %s, 0,
            %s, 'raw_wmbus', %s, %s, %s,
            false,
            %s, %s, %s, %s,
            %s, 'A', true, -70
        )
        """,
        (
            month,
            payload_id,
            month,
            body,
            key,
            namespace,
            proof_basis,
            rx_id,
            boot_col,
            uptime_ms,
            device_rx_unix_ms,
            body,
        ),
    )


def active_esp(conn, device_id):
    return conn.execute(
        """
        SELECT value, origin FROM device_external_ids
        WHERE device_id = %s AND kind = 'esp_instance' AND valid_to IS NULL
        ORDER BY id
        """,
        (device_id,),
    ).fetchall()


def mark_esp_queue_v1(conn, payload_id, partition_month):
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_payload_items
        SET proof_basis = 'esp_queue_v1'
        WHERE payload_id = %s AND partition_month = %s
        """,
        (payload_id, partition_month),
    )


def receipt_rx_fields(conn, payload_id, partition_month):
    return conn.execute(
        """
        SELECT rx_boot, rx_uptime_ms, device_rx_unix_ms
        FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (payload_id, partition_month),
    ).fetchone()


def _as_py_int(value):
    if value is None:
        return None
    if isinstance(value, bool):
        fail(f"boolean leaked into receipt field: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            fail(f"non-integral receipt numeric: {value}")
        return int(value)
    fail(f"unexpected receipt type {type(value)!r}")


def test_registration_and_p4(conn, d1, d2):
    conn.execute("SELECT sjv_esp_instance_register_free(%s, %s)", (d1, INSTANCE_A))
    if active_esp(conn, d1) != [(INSTANCE_A, "collector")]:
        fail(f"first registration wrong: {active_esp(conn, d1)}")
    print("PASS first registration")

    conn.execute("SELECT sjv_esp_instance_register_free(%s, %s)", (d1, INSTANCE_A))
    if active_esp(conn, d1) != [(INSTANCE_A, "collector")]:
        fail("idempotent registration mutated rows")
    print("PASS idempotent repeated registration")

    expect_sqlstate(
        conn,
        "SELECT sjv_esp_instance_register_free(%s, %s)",
        (d1, INSTANCE_B),
        "SJ014",
        "rotation A→B",
    )
    if active_esp(conn, d1) != [(INSTANCE_A, "collector")]:
        fail("rotation attempt closed or changed binding")
    print("PASS rotation A→B forbidden (SJ014)")

    expect_sqlstate(
        conn,
        "SELECT sjv_esp_instance_register_free(%s, %s)",
        (d2, INSTANCE_A),
        "SJ015",
        "takeover by other device",
    )
    if active_esp(conn, d2):
        fail("takeover created a binding on d2")
    print("PASS takeover by other device forbidden (SJ015)")

    conn.execute("SELECT sjv_esp_p4_assert(%s, %s)", (d1, INSTANCE_A))
    print("PASS P4 correct binding")
    expect_sqlstate(
        conn, "SELECT sjv_esp_p4_assert(%s, %s)", (d1, INSTANCE_B), "SJ004", "P4 wrong"
    )
    expect_sqlstate(
        conn, "SELECT sjv_esp_p4_assert(%s, %s)", (d2, INSTANCE_A), "SJ004", "P4 unbound"
    )
    print("PASS P4 incorrect binding (SJ004)")


def test_proof_basis(conn, source_id, endpoint_id, d1, received):
    pid, month = insert_payload(
        conn, source_id, endpoint_id, d1, b"\x01-null-basis", received
    )
    insert_esp_item(
        conn,
        pid,
        month,
        body=b"\x01-null-basis",
        instance_id=INSTANCE_A,
        boot=1,
        uptime_ms=10,
        proof_basis=None,
    )
    print("PASS proof_basis NULL insert")

    pid2, month2 = insert_payload(
        conn, source_id, endpoint_id, d1, b"\x02-esp-basis", received
    )
    insert_esp_item(
        conn,
        pid2,
        month2,
        body=b"\x02-esp-basis",
        instance_id=INSTANCE_A,
        boot=2,
        uptime_ms=20,
        proof_basis="esp_queue_v1",
    )
    print("PASS proof_basis esp_queue_v1 insert")

    try:
        bootstrap_sql(
            conn,
            """
            UPDATE ingest_payload_items
            SET proof_basis = 'legacy_or_unknown',
                msg_key = 'x', msg_key_namespace = 'mqtt'
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (pid, month),
        )
    except psycopg.errors.CheckViolation as exc:
        if exc.sqlstate != "23514":
            fail(f"legacy_or_unknown wrong sqlstate: {exc.sqlstate}")
    else:
        fail("legacy_or_unknown was accepted")
    print("PASS legacy_or_unknown rejected (23514)")


def test_trigger_p3_p6_negatives(conn, source_id, endpoint_id, d1, received):
    """Negative BEFORE INSERT checks for esp_queue_v1 (SJ001 unless noted)."""

    pid, month = insert_payload(
        conn, source_id, endpoint_id, d1, b"\x10-trig", received
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, %s, 1
        )
        """,
        (month, pid, month, b"boot-mismatch", msg_key(INSTANCE_A, 5), INSTANCE_A, 6),
        "SJ001",
        "rx_boot mismatch",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 5, 1
        )
        """,
        (
            month,
            pid,
            month,
            b"inst-mismatch",
            msg_key(INSTANCE_A, 5),
            INSTANCE_B,
        ),
        "SJ001",
        "rx_instance_id mismatch",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 5, NULL
        )
        """,
        (month, pid, month, b"no-uptime", msg_key(INSTANCE_A, 5), INSTANCE_A),
        "SJ001",
        "missing rx_uptime_ms",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'https', 'esp_queue_v1',
            false, %s, 5, 1
        )
        """,
        (month, pid, month, b"bad-ns", msg_key(INSTANCE_A, 5), INSTANCE_A),
        "SJ001",
        "namespace not mqtt",
    )

    https_pid, https_month = insert_payload(
        conn,
        source_id,
        endpoint_id,
        d1,
        b"\x11-https",
        received,
        transport="https",
    )
    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 5, 1
        )
        """,
        (
            https_month,
            https_pid,
            https_month,
            b"bad-transport",
            msg_key(INSTANCE_A, 5),
            INSTANCE_A,
        ),
        "SJ001",
        "transport not mqtt",
    )

    null_dev_pid, null_dev_month = insert_payload(
        conn, source_id, endpoint_id, None, b"\x12-null-dev", received
    )
    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 5, 1
        )
        """,
        (
            null_dev_month,
            null_dev_pid,
            null_dev_month,
            b"null-device",
            msg_key(INSTANCE_A, 5),
            INSTANCE_A,
        ),
        "SJ001",
        "payload.device_id NULL",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 1, 1
        )
        """,
        (
            month,
            pid,
            month,
            b"lead-zero-boot",
            f"{INSTANCE_A}-01-1",
            INSTANCE_A,
        ),
        "SJ001",
        "boot leading zero",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 1, 1
        )
        """,
        (
            month,
            pid,
            month,
            b"lead-zero-seq",
            f"{INSTANCE_A}-1-01",
            INSTANCE_A,
        ),
        "SJ001",
        "seq leading zero",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, %s, 1
        )
        """,
        (
            month,
            pid,
            month,
            b"boot-overflow-key",
            f"{INSTANCE_A}-{UINT32_MAX + 1}-1",
            INSTANCE_A,
            UINT32_MAX,
        ),
        "SJ001",
        "boot exceeds uint32 in msg_key",
    )

    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false, %s, 1, 1
        )
        """,
        (
            month,
            pid,
            month,
            b"seq-overflow-key",
            f"{INSTANCE_A}-1-{UINT32_MAX + 1}",
            INSTANCE_A,
        ),
        "SJ001",
        "seq exceeds uint32 in msg_key",
    )
    print("PASS trigger P3–P6 negatives (SJ001)")


def test_uint_edges_and_hash(conn, source_id, endpoint_id, d1, received):
    for boot, label in ((0, "boot min"), (UINT32_MAX, "boot max")):
        p, m = insert_payload(
            conn, source_id, endpoint_id, d1, f"boot-{boot}".encode(), received
        )
        insert_esp_item(
            conn,
            p,
            m,
            body=f"boot-{boot}".encode(),
            instance_id=INSTANCE_A,
            boot=boot,
            uptime_ms=1,
        )
        print(f"PASS {label}")

    p, m = insert_payload(conn, source_id, endpoint_id, d1, b"boot-overflow", received)
    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', NULL,
            false, %s, %s, 1
        )
        """,
        (m, p, m, b"boot-overflow", msg_key(INSTANCE_A, 0), INSTANCE_A, UINT32_MAX + 1),
        "23514",
        "boot max+1",
    )
    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', NULL,
            false, %s, %s, 1
        )
        """,
        (m, p, m, b"boot-neg", msg_key(INSTANCE_A, 0), INSTANCE_A, -1),
        "23514",
        "boot negative",
    )
    print("PASS boot max+1 and negative rejected")

    p, m = insert_payload(conn, source_id, endpoint_id, d1, b"up-min", received)
    insert_esp_item(
        conn, p, m, body=b"up-min", instance_id=INSTANCE_A, boot=11, uptime_ms=0
    )
    print("PASS uptime min")
    p, m = insert_payload(conn, source_id, endpoint_id, d1, b"up-max", received)
    insert_esp_item(
        conn,
        p,
        m,
        body=b"up-max",
        instance_id=INSTANCE_A,
        boot=12,
        uptime_ms=UINT64_MAX,
    )
    print("PASS uptime max")

    p, m = insert_payload(conn, source_id, endpoint_id, d1, b"up-overflow", received)
    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', NULL,
            false, %s, 13, %s
        )
        """,
        (m, p, m, b"up-overflow", msg_key(INSTANCE_A, 13), INSTANCE_A, str(UINT64_MAX + 1)),
        "23514",
        "uptime max+1",
    )
    expect_sqlstate(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
        ) VALUES (
            %s, %s, %s, 0, %s, 'raw_wmbus', %s, 'mqtt', NULL,
            false, %s, 14, %s
        )
        """,
        (m, p, m, b"up-neg", msg_key(INSTANCE_A, 14), INSTANCE_A, -1),
        "23514",
        "uptime negative",
    )
    print("PASS uptime max+1 and negative rejected")

    for boot in (2147483648, UINT32_MAX):
        body = f"hash-boot-{boot}".encode()
        p, m = insert_payload(conn, source_id, endpoint_id, d1, body, received)
        insert_esp_item(
            conn,
            p,
            m,
            body=body,
            instance_id=INSTANCE_A,
            boot=boot,
            uptime_ms=100,
            seq=7,
            device_rx_unix_ms=1_700_000_000_000,
        )
        item = load_envelope(conn, p, m).items[0]
        if item.source_time.rx_boot != boot or not isinstance(item.source_time.rx_boot, int):
            fail(f"rx_boot restore mismatch: {item.source_time.rx_boot!r}")
        if len(esp_queue_immutable_v1(item)) != 32:
            fail("immutable digest length wrong")
        print(f"PASS hash round-trip rx_boot={boot}")

    for uptime, seq in ((9223372036854775808, 8), (UINT64_MAX, 9)):
        body = f"hash-up-{uptime}".encode()[:40]
        p, m = insert_payload(conn, source_id, endpoint_id, d1, body, received)
        insert_esp_item(
            conn,
            p,
            m,
            body=body,
            instance_id=INSTANCE_A,
            boot=20,
            uptime_ms=uptime,
            seq=seq,
            device_rx_unix_ms=UINT64_MAX,
        )
        raw = conn.execute(
            """
            SELECT rx_uptime_ms FROM ingest_payload_items
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (p, m),
        ).fetchone()[0]
        if not isinstance(raw, Decimal):
            fail(f"expected Decimal from DB, got {type(raw)}")
        item = load_envelope(conn, p, m).items[0]
        if item.source_time.rx_uptime_ms != uptime:
            fail(f"rx_uptime_ms restore mismatch: {item.source_time.rx_uptime_ms}")
        if item.source_time.device_rx_unix_ms != UINT64_MAX:
            fail("device_rx_unix_ms restore mismatch")
        if len(esp_queue_immutable_v1(item)) != 32:
            fail("immutable digest length wrong")
        print(f"PASS hash round-trip rx_uptime_ms={uptime}")


def test_evaluator_receipt_uint_edges(conn, source_id, endpoint_id, d1, received):
    """items → evaluate_item → receipts for max uint32/uint64 and ordinary/NULL."""

    body = b"\x20-eval-max"
    rx = SourceTime(
        rx_instance_id=INSTANCE_A,
        rx_boot=UINT32_MAX,
        rx_uptime_ms=UINT64_MAX,
        device_rx_unix_ms=UINT64_MAX,
    )
    stored = accept(
        Envelope(
            source_id,
            "mqtt",
            received,
            body,
            (
                Item(
                    index=0,
                    original=body,
                    message_kind="raw_wmbus",
                    msg_key=msg_key(INSTANCE_A, UINT32_MAX, 42),
                    msg_key_namespace="mqtt",
                    source_time=rx,
                    frame=Frame(
                        original=body, frame_format="A", crc_included=True, rssi=-70
                    ),
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=d1,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, stored.payload_id, stored.payload_partition_month)
    result = evaluate_item(
        conn, stored.payload_id, stored.payload_partition_month, 0
    )
    if result.receipt_status != "accepted":
        fail(f"max-uint evaluate wrong: {result}")
    row = receipt_rx_fields(conn, stored.payload_id, stored.payload_partition_month)
    if row is None:
        fail("max-uint receipt missing")
    boot, uptime, device_rx = (_as_py_int(row[0]), _as_py_int(row[1]), _as_py_int(row[2]))
    if (boot, uptime, device_rx) != (UINT32_MAX, UINT64_MAX, UINT64_MAX):
        fail(f"receipt uint edges wrong: {(boot, uptime, device_rx)}")
    # Raw numeric from DB for uptime/device_rx
    raw = conn.execute(
        """
        SELECT pg_typeof(rx_uptime_ms)::text, rx_uptime_ms, device_rx_unix_ms
        FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (stored.payload_id, stored.payload_partition_month),
    ).fetchone()
    if raw[0] != "numeric":
        fail(f"receipt rx_uptime_ms type is {raw[0]}")
    if int(raw[1]) != UINT64_MAX or int(raw[2]) != UINT64_MAX:
        fail(f"receipt raw numeric mismatch: {raw[1]!r} {raw[2]!r}")
    # Reload item and re-hash
    item = load_envelope(conn, stored.payload_id, stored.payload_partition_month).items[0]
    if (
        item.source_time.rx_boot != UINT32_MAX
        or item.source_time.rx_uptime_ms != UINT64_MAX
        or item.source_time.device_rx_unix_ms != UINT64_MAX
    ):
        fail("reload after evaluate lost uint edges")
    if len(esp_queue_immutable_v1(item)) != 32:
        fail("immutable digest after evaluate failed")
    print("PASS evaluate_item → receipts uint32/uint64 maxima")

    # Ordinary values unchanged
    body2 = b"\x21-eval-ord"
    stored2 = accept(
        Envelope(
            source_id,
            "mqtt",
            received,
            body2,
            (
                Item(
                    index=0,
                    original=body2,
                    message_kind="raw_wmbus",
                    msg_key=msg_key(INSTANCE_A, 17, 3),
                    msg_key_namespace="mqtt",
                    source_time=SourceTime(
                        rx_instance_id=INSTANCE_A,
                        rx_boot=17,
                        rx_uptime_ms=104233,
                        device_rx_unix_ms=1_700_000_000_000,
                    ),
                    frame=Frame(
                        original=body2, frame_format="A", crc_included=True, rssi=-70
                    ),
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=d1,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, stored2.payload_id, stored2.payload_partition_month)
    r2 = evaluate_item(conn, stored2.payload_id, stored2.payload_partition_month, 0)
    if r2.receipt_status != "accepted":
        fail(f"ordinary evaluate wrong: {r2}")
    ord_row = receipt_rx_fields(conn, stored2.payload_id, stored2.payload_partition_month)
    if (
        _as_py_int(ord_row[0]),
        _as_py_int(ord_row[1]),
        _as_py_int(ord_row[2]),
    ) != (17, 104233, 1_700_000_000_000):
        fail(f"ordinary receipt values wrong: {ord_row}")
    print("PASS evaluate_item ordinary rx values")

    # NULL source_time fields stay NULL on receipt
    body3 = b"\x22-eval-null"
    stored3 = accept(
        Envelope(
            source_id,
            "mqtt",
            received,
            body3,
            (
                Item(
                    index=0,
                    original=body3,
                    message_kind="raw_wmbus",
                    msg_key="plain-null-time",
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=d1,
        ),
        conn,
    )
    # NULL proof_basis → no R20; still writes receipt
    r3 = evaluate_item(conn, stored3.payload_id, stored3.payload_partition_month, 0)
    if r3.receipt_status != "accepted":
        fail(f"NULL-time evaluate wrong: {r3}")
    null_row = receipt_rx_fields(conn, stored3.payload_id, stored3.payload_partition_month)
    if null_row != (None, None, None):
        fail(f"NULL-time receipt should be NULL fields: {null_row}")
    again = evaluate_item(conn, stored3.payload_id, stored3.payload_partition_month, 0)
    if again.receipt_id != r3.receipt_id:
        fail("re-evaluate changed receipt id for NULL-time item")
    print("PASS evaluate_item NULL rx fields and idempotent re-evaluate")


def test_accept_rejects_bad_source_time(conn, source_id, endpoint_id, d1, received):
    """Available accept()/validate gate (trusted_esp_accept not implemented)."""

    for bad in (
        SourceTime(rx_instance_id=INSTANCE_A, rx_boot=17, rx_uptime_ms=1.5),
        SourceTime(rx_instance_id=INSTANCE_A, rx_boot=17, rx_uptime_ms=-1),
        SourceTime(rx_instance_id=INSTANCE_A, rx_boot=17, rx_uptime_ms=UINT64_MAX + 1),
        SourceTime(rx_instance_id=INSTANCE_A, rx_boot=True, rx_uptime_ms=1),
        SourceTime(
            rx_instance_id=INSTANCE_A,
            rx_boot=17,
            rx_uptime_ms=1,
            device_rx_unix_ms=True,
        ),
    ):
        try:
            accept(
                Envelope(
                    source_id,
                    "mqtt",
                    received,
                    b"bad-time",
                    (
                        Item(
                            index=0,
                            original=b"bad-time",
                            message_kind="raw_wmbus",
                            source_time=bad,
                        ),
                    ),
                    endpoint_id=endpoint_id,
                    device_id=d1,
                ),
                conn,
            )
        except IngestRejected as exc:
            if "invalid_time" not in str(exc):
                fail(f"bad source_time wrong rejection: {exc}")
        else:
            fail(f"accept stored invalid source_time: {bad!r}")
    print("PASS accept() rejects bool/float/negative/overflow source_time")


def test_privileges(conn, d1, d2):
    expect_sqlstate(
        conn,
        """
        INSERT INTO device_external_ids (
            device_id, kind, value, valid_from, valid_to, origin
        ) VALUES (%s, 'esp_instance', %s, now(), NULL, 'collector')
        """,
        (d2, INSTANCE_C),
        "42501",
        "collector INSERT device_external_ids",
    )
    expect_sqlstate(
        conn,
        "UPDATE device_external_ids SET origin = 'admin' WHERE device_id = %s",
        (d1,),
        "42501",
        "collector UPDATE device_external_ids",
    )
    expect_sqlstate(
        conn,
        "DELETE FROM device_external_ids WHERE device_id = %s",
        (d1,),
        "42501",
        "collector DELETE device_external_ids",
    )

    priv = conn.execute(
        """
        SELECT
          has_table_privilege('sjv_collector', 'device_external_ids', 'INSERT'),
          has_table_privilege('sjv_collector', 'device_external_ids', 'UPDATE'),
          has_table_privilege('sjv_collector', 'device_external_ids', 'DELETE'),
          has_function_privilege(
              'sjv_collector', 'sjv_esp_p4_assert(bigint, text)', 'EXECUTE'),
          has_function_privilege(
              'sjv_collector', 'sjv_esp_instance_register_free(bigint, text)', 'EXECUTE'),
          has_function_privilege(
              'sjv_api', 'sjv_esp_p4_assert(bigint, text)', 'EXECUTE'),
          has_function_privilege(
              'sjv_api', 'sjv_esp_instance_register_free(bigint, text)', 'EXECUTE'),
          has_function_privilege(
              'sjv_worker', 'sjv_esp_p4_assert(bigint, text)', 'EXECUTE'),
          has_function_privilege(
              'sjv_readonly', 'sjv_esp_p4_assert(bigint, text)', 'EXECUTE'),
          has_function_privilege(
              'sjv_maintenance', 'sjv_esp_instance_register_free(bigint, text)', 'EXECUTE')
        """
    ).fetchone()
    expected = (
        False,
        False,
        False,
        True,
        True,
        False,
        False,
        False,
        False,
        False,
    )
    if priv != expected:
        fail(f"privilege matrix wrong: {priv}")

    # PUBLIC grantee is oid 0 in aclexplode; must not retain EXECUTE after REVOKE.
    public_exec = conn.execute(
        """
        SELECT p.proname, count(*) FILTER (
            WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE'
        )
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        CROSS JOIN LATERAL aclexplode(
            COALESCE(p.proacl, acldefault('f', p.proowner))
        ) AS a
        WHERE n.nspname = 'public'
          AND p.proname IN ('sjv_esp_p4_assert', 'sjv_esp_instance_register_free')
        GROUP BY p.proname
        ORDER BY p.proname
        """
    ).fetchall()
    for name, cnt in public_exec:
        if cnt != 0:
            fail(f"PUBLIC still has EXECUTE on {name}: {cnt}")
    print("PASS EXECUTE/table privilege matrix")

    owners = conn.execute(
        """
        SELECT p.proname, r.rolname, p.prosecdef
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        JOIN pg_roles r ON r.oid = p.proowner
        WHERE n.nspname = 'public'
          AND p.proname IN (
              'sjv_esp_p4_assert',
              'sjv_esp_instance_register_free',
              'sjv_esp_payload_item_esp_queue_v1'
          )
        ORDER BY p.proname
        """
    ).fetchall()
    expected_owners = {
        "sjv_esp_instance_register_free": (True, "sjv_owner"),
        "sjv_esp_p4_assert": (True, "sjv_owner"),
        "sjv_esp_payload_item_esp_queue_v1": (False, "sjv_owner"),
    }
    for name, owner, secdef in owners:
        want_secdef, want_owner = expected_owners[name]
        if owner != want_owner or bool(secdef) != want_secdef:
            fail(f"function {name}: owner={owner} prosecdef={secdef}")
    print("PASS function owners and SECURITY attributes")


def test_concurrent_registration(conn, stamp):
    d_conc = create_device(conn, f"o4b-conc-{stamp}")
    barrier = threading.Barrier(2)

    def register_same(device_id, value, bag):
        try:
            with psycopg.connect(URL, autocommit=False) as c2:
                c2.execute("SET ROLE sjv_collector")
                barrier.wait(timeout=10)
                c2.execute(
                    "SELECT sjv_esp_instance_register_free(%s, %s)",
                    (device_id, value),
                )
                c2.commit()
                bag.append("ok")
        except Exception as exc:  # noqa: BLE001
            bag.append(exc)

    bags = ([], [])
    threads = [
        threading.Thread(target=register_same, args=(d_conc, INSTANCE_C, bags[0])),
        threading.Thread(target=register_same, args=(d_conc, INSTANCE_C, bags[1])),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    results = bags[0] + bags[1]
    if results.count("ok") != 2:
        fail(f"concurrent same D/V results: {results}")
    if active_esp(conn, d_conc) != [(INSTANCE_C, "collector")]:
        fail(f"concurrent same D/V final state: {active_esp(conn, d_conc)}")
    print("PASS concurrent registration same D/V")

    d_a = create_device(conn, f"o4b-race-a-{stamp}")
    d_b = create_device(conn, f"o4b-race-b-{stamp}")
    race_value = "dddddddddddddddd"
    race_bags = ([], [])
    race_barrier = threading.Barrier(2)

    def register_race(device_id, bag):
        try:
            with psycopg.connect(URL, autocommit=False) as c2:
                c2.execute("SET ROLE sjv_collector")
                race_barrier.wait(timeout=10)
                c2.execute(
                    "SELECT sjv_esp_instance_register_free(%s, %s)",
                    (device_id, race_value),
                )
                c2.commit()
                bag.append("ok")
        except psycopg.Error as exc:
            bag.append(exc.sqlstate or type(exc).__name__)
        except Exception as exc:  # noqa: BLE001
            bag.append(str(exc))

    threads = [
        threading.Thread(target=register_race, args=(d_a, race_bags[0])),
        threading.Thread(target=register_race, args=(d_b, race_bags[1])),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    race_results = race_bags[0] + race_bags[1]
    if race_results.count("ok") != 1:
        fail(f"concurrent two-device race expected 1 ok, got {race_results}")
    failures = [r for r in race_results if r != "ok"]
    if failures[0] not in ("SJ015", "23505", "23P01"):
        fail(f"concurrent two-device unexpected failure: {failures}")
    if (bool(active_esp(conn, d_a)) + bool(active_esp(conn, d_b))) != 1:
        fail(f"race final bindings a={active_esp(conn, d_a)} b={active_esp(conn, d_b)}")
    print("PASS concurrent registration same V by two devices")


def test_concurrent_p4_vs_admin(conn, stamp):
    """Two transactions: P4 assert vs admin close, lock order devices → active esp."""

    d_admin = create_device(conn, f"o4b-admin-{stamp}")
    conn.execute(
        "SELECT sjv_esp_instance_register_free(%s, %s)",
        (d_admin, INSTANCE_ADMIN),
    )
    if active_esp(conn, d_admin) != [(INSTANCE_ADMIN, "collector")]:
        fail("admin-race fixture registration failed")

    results = {"p4": None, "admin": None}
    barrier = threading.Barrier(2)

    def p4_tx():
        try:
            with psycopg.connect(URL, autocommit=False) as c:
                c.execute("SET ROLE sjv_collector")
                barrier.wait(timeout=10)
                try:
                    c.execute(
                        "SELECT sjv_esp_p4_assert(%s, %s)",
                        (d_admin, INSTANCE_ADMIN),
                    )
                    c.commit()
                    results["p4"] = "ok"
                except psycopg.Error as exc:
                    c.rollback()
                    results["p4"] = exc.sqlstate or type(exc).__name__
        except Exception as exc:  # noqa: BLE001
            results["p4"] = str(exc)

    def admin_tx():
        try:
            with psycopg.connect(URL, autocommit=False) as c:
                # Bootstrap / admin role — same lock order as DEFINER helpers.
                barrier.wait(timeout=10)
                c.execute(
                    "SELECT id FROM devices WHERE id = %s FOR UPDATE",
                    (d_admin,),
                )
                c.execute(
                    """
                    SELECT id FROM device_external_ids
                    WHERE device_id = %s
                      AND kind = 'esp_instance'
                      AND valid_to IS NULL
                    ORDER BY id
                    FOR UPDATE
                    """,
                    (d_admin,),
                )
                c.execute(
                    """
                    UPDATE device_external_ids
                    SET valid_to = now()
                    WHERE device_id = %s
                      AND kind = 'esp_instance'
                      AND valid_to IS NULL
                    """,
                    (d_admin,),
                )
                # Must not insert a replacement or rotate to another value.
                c.commit()
                results["admin"] = "ok"
        except Exception as exc:  # noqa: BLE001
            results["admin"] = str(exc)

    threads = [
        threading.Thread(target=p4_tx),
        threading.Thread(target=admin_tx),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    if results["admin"] != "ok":
        fail(f"admin close failed: {results}")
    # Outcome A: P4 saw active binding → ok, then admin closed.
    # Outcome B: admin closed first → P4 SJ004.
    if results["p4"] not in ("ok", "SJ004"):
        fail(f"unexpected P4 race result: {results}")
    final = active_esp(conn, d_admin)
    if final:
        fail(f"race left active binding (auto-repair?): {final}")
    # No foreign takeover / rotation residue.
    foreign = conn.execute(
        """
        SELECT device_id, value, valid_to IS NULL
        FROM device_external_ids
        WHERE kind = 'esp_instance' AND value = %s
        ORDER BY id
        """,
        (INSTANCE_ADMIN,),
    ).fetchall()
    if any(row[0] != d_admin for row in foreign):
        fail(f"identity takeover detected: {foreign}")
    if any(row[2] for row in foreign):
        fail(f"active residue after admin close: {foreign}")
    print(
        f"PASS concurrent P4 vs admin close "
        f"(p4={results['p4']}, admin={results['admin']}, final empty)"
    )

    # Re-register after close remains first-registration (no silent rotation).
    conn.execute(
        "SELECT sjv_esp_instance_register_free(%s, %s)",
        (d_admin, INSTANCE_ADMIN),
    )
    if active_esp(conn, d_admin) != [(INSTANCE_ADMIN, "collector")]:
        fail("re-register after concurrent admin close failed")
    print("PASS re-register after concurrent admin close")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != ("0006_esp_o4b",):
            fail(f"alembic version is {version}")
        print("PASS alembic head is 0006_esp_o4b")

        # Constraint names unique per table; definitions carry uint bounds.
        for table, names in (
            (
                "ingest_payload_items",
                (
                    "ck_ingest_payload_items_rx_boot",
                    "ck_ingest_payload_items_rx_uptime_ms",
                    "ck_ingest_payload_items_device_rx_unix_ms",
                ),
            ),
            (
                "ingest_receipts",
                (
                    "ck_ingest_receipts_rx_boot",
                    "ck_ingest_receipts_rx_uptime_ms",
                    "ck_ingest_receipts_device_rx_unix_ms",
                ),
            ),
        ):
            for conname in names:
                n = conn.execute(
                    """
                    SELECT count(*), min(pg_get_constraintdef(oid))
                    FROM pg_constraint
                    WHERE conrelid = %s::regclass AND conname = %s AND contype = 'c'
                    """,
                    (f"public.{table}", conname),
                ).fetchone()
                if n[0] != 1:
                    fail(f"{table}.{conname} count={n[0]}")
                if "4294967295" not in n[1] and "18446744073709551615" not in n[1]:
                    fail(f"{conname} missing uint bound: {n[1]}")
        print("PASS uint CHECK constraints unique with expected bounds")

        stamp = datetime.now(timezone.utc).strftime("%H%M%S%f")
        conn.execute("SET ROLE sjv_collector")

        d1 = create_device(conn, f"o4b-d1-{stamp}")
        d2 = create_device(conn, f"o4b-d2-{stamp}")
        source_id, endpoint_id = create_mqtt_source(conn, f"o4b-src-{stamp}", d1)
        create_mqtt_source(conn, f"o4b-src2-{stamp}", d2)
        received = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)

        test_registration_and_p4(conn, d1, d2)
        test_proof_basis(conn, source_id, endpoint_id, d1, received)
        test_trigger_p3_p6_negatives(conn, source_id, endpoint_id, d1, received)
        test_uint_edges_and_hash(conn, source_id, endpoint_id, d1, received)
        test_evaluator_receipt_uint_edges(conn, source_id, endpoint_id, d1, received)
        test_accept_rejects_bad_source_time(conn, source_id, endpoint_id, d1, received)
        test_privileges(conn, d1, d2)
        test_concurrent_registration(conn, stamp)
        test_concurrent_p4_vs_admin(conn, stamp)

        stored = accept(
            Envelope(
                source_id,
                "mqtt",
                received,
                b"accept-null",
                (
                    Item(
                        index=0,
                        original=b"accept-null",
                        message_kind="raw_wmbus",
                        msg_key=msg_key(INSTANCE_A, 99),
                        msg_key_namespace="mqtt",
                        source_time=SourceTime(
                            rx_instance_id=INSTANCE_A,
                            rx_boot=99,
                            rx_uptime_ms=1,
                        ),
                        frame=Frame(
                            original=b"accept-null",
                            frame_format="A",
                            crc_included=True,
                            rssi=-70,
                        ),
                    ),
                ),
                endpoint_id=endpoint_id,
                device_id=d1,
            ),
            conn,
        )
        basis = conn.execute(
            """
            SELECT proof_basis FROM ingest_payload_items
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (stored.payload_id, stored.payload_partition_month),
        ).fetchone()[0]
        if basis is not None:
            fail(f"accept() stored proof_basis={basis!r}")
        print("PASS accept() keeps proof_basis NULL")

    print("PASS O4-B integration suite")


if __name__ == "__main__":
    main()
