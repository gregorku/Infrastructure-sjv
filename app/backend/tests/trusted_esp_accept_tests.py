"""PostgreSQL integration tests for trusted_esp_accept (T2)."""

from __future__ import annotations

from datetime import date, datetime, timezone

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.ack import APPLICATION_ACK_STATUSES
from sjv_ingest.ack_loader import build_application_ack
from sjv_ingest.contract import Envelope, Frame, Item, SourceTime
from sjv_ingest.evaluator import evaluate_item
from sjv_ingest.service import IngestRejected, accept
from sjv_ingest.trusted_esp import (
    ESP_QUEUE_PROOF_BASIS,
    TrustedEspAuth,
    TrustedEspAcceptInput,
    trusted_esp_accept,
)
from sjv_ingest.tx import ingest_transaction

URL = isolated_schema_url(("sjv_t_trusted_esp", "sjv_t_trusted_esp_r"))

# All values: 16 lowercase hex, mutually unique, disjoint from o4b_tests
# (aaaaaaaaaaaaaaaa / bbbbbbbbbbbbbbbb / cccccccccccccccc / eeeeeeeeeeeeeeee).
#
# Main shared device (first-reg → already → rotation → … → ack):
MAIN_A = "f20000000000000a"  # registered once by test_first_registration
MAIN_B = "f20000000000000b"  # rotation / multi-V peer; never registered
# Isolated registration scenarios (own devices — must not reuse MAIN_*):
SP_A = "f200000000000010"  # admin_register on SJ014 device
SP_B = "f200000000000011"  # uplink / register_free under SJ014
FOREIGN_C = "f200000000000012"  # admin on foreign device for SJ015
ROLLBACK_V = "f200000000000013"  # register_free then forced INSERT fail


def fail(message):
    raise SystemExit(message)


def ensure_partitions(conn, month: date):
    """Create month partitions as the bootstrap/maintenance-capable role."""

    conn.execute("RESET ROLE")
    for parent in ("ingest_payloads", "ingest_payload_items", "ingest_receipts"):
        conn.execute(
            "SELECT sjv_create_month_partition(%s::regclass, %s)",
            (parent, month),
        )
    conn.execute("SET ROLE sjv_collector")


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


def frame_for(body):
    return Frame(original=body, frame_format="A", crc_included=True, rssi=-70)


def esp_item(
    index,
    body,
    *,
    instance=MAIN_A,
    boot=1,
    seq=1,
    uptime=100,
    rx_instance=None,
    rx_boot=None,
    namespace="mqtt",
    proof_basis=None,
    msg_key_override=None,
):
    key = msg_key_override if msg_key_override is not None else msg_key(instance, boot, seq)
    rx = instance if rx_instance is None else rx_instance
    boot_col = boot if rx_boot is None else rx_boot
    return Item(
        index=index,
        original=body,
        message_kind="raw_wmbus",
        msg_key=key,
        msg_key_namespace=namespace,
        proof_basis=proof_basis,
        source_time=SourceTime(
            rx_instance_id=rx,
            rx_boot=boot_col,
            rx_uptime_ms=uptime,
        ),
        frame=frame_for(body),
    )


def delivery(auth, body, items, received):
    # Fixtures use short non-wMBus bodies; meter ingress is covered elsewhere.
    return TrustedEspAcceptInput(
        auth=auth,
        server_received_at=received,
        original=body,
        items=items,
        enforce_meter_ingress=False,
    )


def item_basis(conn, payload_id, month, item_index=0):
    return conn.execute(
        """
        SELECT proof_basis, msg_key_namespace
        FROM ingest_payload_items
        WHERE payload_id = %s AND partition_month = %s AND item_index = %s
        """,
        (payload_id, month, item_index),
    ).fetchone()


def active_instances(conn, device_id):
    rows = bootstrap_sql(
        conn,
        """
        SELECT value, origin
        FROM device_external_ids
        WHERE device_id = %s AND kind = 'esp_instance' AND valid_to IS NULL
        ORDER BY value
        """,
        (device_id,),
    ).fetchall()
    return list(rows)


def admin_register(conn, device_id, value, origin="admin"):
    bootstrap_sql(
        conn,
        """
        INSERT INTO device_external_ids (
            device_id, kind, value, valid_from, valid_to, origin
        ) VALUES (%s, 'esp_instance', %s, now(), NULL, %s)
        """,
        (device_id, value, origin),
    )


def test_first_registration(conn, auth, received):
    body = b"first-reg"
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (esp_item(0, body, instance=MAIN_A, boot=1),),
            received,
        ),
    )
    basis, ns = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis != ESP_QUEUE_PROOF_BASIS:
        fail(f"first-reg basis={basis!r}")
    if ns != "mqtt":
        fail(f"first-reg namespace={ns!r}")
    rows = active_instances(conn, auth.device_id)
    if rows != [(MAIN_A, "collector")]:
        fail(f"first-reg DEI={rows!r}")
    print("PASS first registration")


def test_already_registered(conn, auth, received):
    body = b"already"
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (esp_item(0, body, instance=MAIN_A, boot=2, seq=2),),
            received,
        ),
    )
    basis, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis != ESP_QUEUE_PROOF_BASIS:
        fail(f"already-registered basis={basis!r}")
    rows = active_instances(conn, auth.device_id)
    if len(rows) != 1 or rows[0][0] != MAIN_A:
        fail(f"already-registered DEI changed: {rows!r}")
    print("PASS already registered instance")


def test_rotation_forbidden(conn, auth, received):
    before = active_instances(conn, auth.device_id)
    body = b"rotate"
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (esp_item(0, body, instance=MAIN_B, boot=1),),
            received,
        ),
    )
    basis, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis is not None:
        fail(f"rotation basis={basis!r}")
    after = active_instances(conn, auth.device_id)
    if after != before:
        fail(f"rotation changed DEI {before!r} -> {after!r}")
    print("PASS rotation A→B forbidden")


def test_multi_v_order(conn, auth, received):
    for label, items in (
        (
            "A,B",
            (
                esp_item(0, b"m0", instance=MAIN_A, boot=10, seq=1),
                esp_item(1, b"m1", instance=MAIN_B, boot=10, seq=1),
            ),
        ),
        (
            "B,A",
            (
                esp_item(0, b"m2", instance=MAIN_B, boot=11, seq=1),
                esp_item(1, b"m3", instance=MAIN_A, boot=11, seq=1),
            ),
        ),
    ):
        before = active_instances(conn, auth.device_id)
        stored = trusted_esp_accept(
            conn,
            delivery(auth, b"multi-" + label.encode(), items, received),
        )
        for idx in (0, 1):
            basis, _ = item_basis(
                conn, stored.payload_id, stored.payload_partition_month, idx
            )
            if basis is not None:
                fail(f"multi {label} item {idx} basis={basis!r}")
        after = active_instances(conn, auth.device_id)
        if after != before:
            fail(f"multi {label} DEI {before!r} -> {after!r}")
    print("PASS multi V order-independent")


def test_key_a_rx_b(conn, auth, received):
    before = active_instances(conn, auth.device_id)
    body = b"key-a-rx-b"
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (
                esp_item(
                    0,
                    body,
                    instance=MAIN_A,
                    boot=20,
                    rx_instance=MAIN_B,
                ),
            ),
            received,
        ),
    )
    basis, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis is not None:
        fail(f"key A rx B basis={basis!r}")
    if active_instances(conn, auth.device_id) != before:
        fail("key A rx B changed DEI")
    print("PASS msg_key A + rx B → no registration, NULL basis")


def test_p7_duplicates(conn, auth, received):
    body = b"p7"
    key = msg_key(MAIN_A, 30, 1)
    items = (
        esp_item(0, b"p7a", msg_key_override=key, instance=MAIN_A, boot=30, seq=1),
        esp_item(1, b"p7b", msg_key_override=key, instance=MAIN_A, boot=30, seq=1),
    )
    stored = trusted_esp_accept(conn, delivery(auth, body, items, received))
    for idx in (0, 1):
        basis, _ = item_basis(
            conn, stored.payload_id, stored.payload_partition_month, idx
        )
        if basis is not None:
            fail(f"P7 basis[{idx}]={basis!r}")
    evaluate_item(conn, stored.payload_id, stored.payload_partition_month, 0)
    evaluate_item(conn, stored.payload_id, stored.payload_partition_month, 1)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if ack is None:
        fail("P7 ACK incomplete after TX2")
    if len(ack.results) != 1:
        fail(f"P7 ACK results={ack.results!r}")
    if ack.results[0].status != "invalid":
        fail(f"P7 ACK status={ack.results[0].status!r}")
    if ack.results[0].msg_key != key:
        fail(f"P7 ACK msg_key={ack.results[0].msg_key!r}")
    print("PASS P7 duplicates → NULL basis + ACK invalid")


def test_invalid_p3_p6(conn, auth, received):
    body = b"bad-key"
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (
                esp_item(
                    0,
                    body,
                    msg_key_override="not-canonical",
                    rx_instance=MAIN_A,
                    rx_boot=1,
                ),
            ),
            received,
        ),
    )
    basis, ns = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis is not None or ns != "mqtt":
        fail(f"invalid P3 stored basis={basis!r} ns={ns!r}")
    print("PASS invalid msg_key stored with NULL basis")


def test_wire_namespace_and_proof_basis_ignored(conn, auth, received):
    body = b"wire-ns"
    # Item.proof_basis is plain str|None — forged wire value is constructible.
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (
                esp_item(
                    0,
                    body,
                    instance=MAIN_A,
                    boot=40,
                    namespace="https",
                    proof_basis="forged",
                ),
            ),
            received,
        ),
    )
    basis, ns = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    # D already has A active from first-reg tests → trusted path sets esp_queue_v1.
    if ns != "mqtt":
        fail(f"wire namespace leaked: {ns!r}")
    if basis == "forged":
        fail("forged wire proof_basis was stored")
    if basis != ESP_QUEUE_PROOF_BASIS:
        fail(f"expected trusted esp_queue_v1, got basis={basis!r}")
    print("PASS wire namespace/forged proof_basis ignored; stored mqtt + esp_queue_v1")


def test_savepoint_sj014_then_insert(conn, stamp, received):
    """Critical: expected register conflict → continue same TX1 with NULL basis."""

    d = create_device(conn, f"t2-sp-{stamp}")
    source_id, endpoint_id = create_mqtt_source(conn, f"t2-sp-src-{stamp}", d)
    admin_register(conn, d, SP_A)
    auth = TrustedEspAuth(d, source_id, endpoint_id)
    before = active_instances(conn, d)

    body = b"savepoint"
    item = esp_item(0, body, instance=SP_B, boot=1)

    # Drive the savepoint path explicitly inside one TX1 (same as production).
    from sjv_ingest.payloads import insert_items_with_proof_basis, insert_payload
    from sjv_ingest.trusted_esp import (
        _assert_trusted_auth_bindings,
        _require_collector,
        build_trusted_envelope,
        collect_v_set,
        has_p7_duplicate,
        plan_proof_basis,
    )

    items = (item,)
    v_set = collect_v_set(items)
    p7 = has_p7_duplicate(items)

    with ingest_transaction(conn):
        _require_collector(conn)
        _assert_trusted_auth_bindings(
            conn, auth.device_id, auth.ingest_source_id, auth.endpoint_id
        )
        # Force first-reg attempt for B while A is active → SJ014 inside savepoint.
        # Production _resolve_p4 skips register when active A≠B; this proves the
        # savepoint contract: after SJ014 the outer TX1 can still INSERT.
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT sjv_esp_instance_register_free(%s, %s)",
                    (d, SP_B),
                )
            fail("expected SJ014 from register_free A→B")
        except psycopg.Error as exc:
            if exc.sqlstate != "SJ014":
                fail(f"savepoint expected SJ014 got {exc.sqlstate}: {exc}")
        final_basis = plan_proof_basis(
            items, v_set=v_set, p7_duplicate=p7, p4_allows=False
        )
        envelope = build_trusted_envelope(
            auth, received, body, items, proof_basis_by_index=final_basis
        )
        payload_id, month = insert_payload(conn, envelope)
        insert_items_with_proof_basis(conn, envelope, payload_id, month)

    basis, _ = item_basis(conn, payload_id, month)
    if basis is not None:
        fail(f"savepoint path basis={basis!r}")
    if active_instances(conn, d) != before:
        fail("savepoint path changed DEI")

    # Also exercise production path: uplink B with active A → NULL, no DEI change.
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            b"savepoint-prod",
            (esp_item(0, b"savepoint-prod", instance=SP_B, boot=2),),
            received,
        ),
    )
    basis2, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis2 is not None:
        fail(f"prod rotation basis={basis2!r}")
    if active_instances(conn, d) != before:
        fail("prod rotation changed DEI")
    print("PASS savepoint SJ014 then INSERT NULL + COMMIT")


def test_savepoint_sj015_foreign(conn, stamp, received):
    d1 = create_device(conn, f"t2-f1-{stamp}")
    d2 = create_device(conn, f"t2-f2-{stamp}")
    source_id, endpoint_id = create_mqtt_source(conn, f"t2-f-src-{stamp}", d1)
    admin_register(conn, d2, FOREIGN_C)
    auth = TrustedEspAuth(d1, source_id, endpoint_id)
    before_d1 = active_instances(conn, d1)
    before_d2 = active_instances(conn, d2)

    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            b"foreign",
            (esp_item(0, b"foreign", instance=FOREIGN_C, boot=1),),
            received,
        ),
    )
    basis, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis is not None:
        fail(f"foreign V basis={basis!r}")
    if active_instances(conn, d1) != before_d1:
        fail("foreign V mutated d1")
    if active_instances(conn, d2) != before_d2:
        fail("foreign V mutated d2")
    print("PASS foreign active V → NULL, no takeover")


def test_register_rollback_on_insert_fail(conn, stamp, received):
    d = create_device(conn, f"t2-rb-{stamp}")
    source_id, endpoint_id = create_mqtt_source(conn, f"t2-rb-src-{stamp}", d)
    auth = TrustedEspAuth(d, source_id, endpoint_id)
    if active_instances(conn, d):
        fail("rollback fixture already has DEI")

    from sjv_ingest.trusted_esp import (
        build_trusted_envelope,
        _assert_trusted_auth_bindings,
        _require_collector,
    )

    body = b"rb"
    items = (esp_item(0, body, instance=ROLLBACK_V, boot=1),)
    envelope = build_trusted_envelope(auth, received, body, items)

    try:
        with ingest_transaction(conn):
            _require_collector(conn)
            _assert_trusted_auth_bindings(
                conn, auth.device_id, auth.ingest_source_id, auth.endpoint_id
            )
            with conn.transaction():
                conn.execute(
                    "SELECT sjv_esp_instance_register_free(%s, %s)",
                    (d, ROLLBACK_V),
                )
            # Force INSERT failure after successful register (bad endpoint FK).
            bad = Envelope(
                ingest_source_id=auth.ingest_source_id,
                transport="mqtt",
                server_received_at=received,
                original=body,
                items=(),
                endpoint_id=999999999,
                device_id=auth.device_id,
            )
            conn.execute(
                """
                INSERT INTO ingest_payloads (
                    partition_month, ingest_source_id, endpoint_id, device_id,
                    transport, received_at, content_kind, payload, payload_sha256,
                    size_bytes, origin
                ) VALUES (
                    date_trunc('month', %(received_at)s AT TIME ZONE 'UTC')::date,
                    %(ingest_source_id)s, %(endpoint_id)s, %(device_id)s,
                    %(transport)s, %(received_at)s, 'opaque', %(payload)s,
                    sha256(%(payload)s), %(size_bytes)s, 'received'
                )
                """,
                {
                    "received_at": bad.server_received_at,
                    "ingest_source_id": bad.ingest_source_id,
                    "endpoint_id": bad.endpoint_id,
                    "device_id": bad.device_id,
                    "transport": bad.transport,
                    "payload": bad.original,
                    "size_bytes": len(bad.original),
                },
            )
        fail("expected INSERT FK failure")
    except psycopg.Error:
        pass

    if active_instances(conn, d):
        fail("register was not rolled back with failed INSERT")
    print("PASS register rolled back when INSERT fails")


def test_trigger_abort_invalid_esp_queue_v1(conn, auth, received):
    """Direct INSERT esp_queue_v1 with P6 fail must abort; trusted path uses NULL."""

    body = b"trig"
    # Trusted path with mismatch → NULL (no trigger fire).
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (
                esp_item(
                    0,
                    body,
                    instance=MAIN_A,
                    boot=50,
                    rx_boot=51,
                ),
            ),
            received,
        ),
    )
    basis, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis is not None:
        fail(f"P6 mismatch basis={basis!r}")

    # Bootstrap payload then attempt bad esp_queue_v1 INSERT → trigger.
    payload_id, month = conn.execute(
        """
        INSERT INTO ingest_payloads (
            ingest_source_id, endpoint_id, device_id, transport, received_at,
            content_kind, payload, origin, partition_month
        ) VALUES (
            %s, %s, %s, 'mqtt', %s,
            'opaque', %s, 'received',
            date_trunc('month', %s AT TIME ZONE 'UTC')::date
        )
        RETURNING id, partition_month
        """,
        (
            auth.ingest_source_id,
            auth.endpoint_id,
            auth.device_id,
            received,
            b"trig-direct",
            received,
        ),
    ).fetchone()
    try:
        with ingest_transaction(conn):
            conn.execute(
                """
                INSERT INTO ingest_payload_items (
                    partition_month, payload_id, payload_partition_month, item_index,
                    original, message_kind, msg_key, msg_key_namespace, proof_basis,
                    identifier_proven, rx_instance_id, rx_boot, rx_uptime_ms
                ) VALUES (
                    %s, %s, %s, 0,
                    %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
                    false, %s, %s, 1
                )
                """,
                (
                    month,
                    payload_id,
                    month,
                    b"trig-direct",
                    msg_key(MAIN_A, 50),
                    MAIN_A,
                    51,  # rx_boot mismatch
                ),
            )
        fail("trigger should abort mismatched esp_queue_v1")
    except psycopg.Error as exc:
        if exc.sqlstate != "SJ001":
            fail(f"trigger expected SJ001 got {exc.sqlstate}: {exc}")
    print("PASS trigger abort on invalid esp_queue_v1")


def test_ack_after_tx2(conn, auth, received):
    body = b"ack-path"
    key = msg_key(MAIN_A, 60, 7)
    stored = trusted_esp_accept(
        conn,
        delivery(
            auth,
            body,
            (esp_item(0, body, instance=MAIN_A, boot=60, seq=7),),
            received,
        ),
    )
    evaluate_item(conn, stored.payload_id, stored.payload_partition_month, 0)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if ack is None:
        fail("ACK incomplete after TX2")
    if len(ack.results) != 1:
        fail(f"ACK results={ack.results!r}")
    if ack.results[0].msg_key != key:
        fail(f"ACK msg_key={ack.results[0].msg_key!r}, expected {key!r}")
    if ack.results[0].status not in APPLICATION_ACK_STATUSES:
        fail(f"ACK status outside whitelist: {ack.results[0].status!r}")
    print("PASS Application ACK after TX2")


def test_empty_envelope(conn, auth, received):
    stored = trusted_esp_accept(
        conn,
        delivery(auth, b"empty", (), received),
    )
    if stored.awaiting_evaluation:
        fail("empty trusted still awaiting evaluation")
    if stored.receipt_status != "invalid":
        fail(f"empty receipt_status={stored.receipt_status!r}")
    count = conn.execute(
        """
        SELECT count(*) FROM ingest_payload_items
        WHERE payload_id = %s AND partition_month = %s
        """,
        (stored.payload_id, stored.payload_partition_month),
    ).fetchone()[0]
    if count != 0:
        fail(f"empty envelope has items count={count}")
    print("PASS empty envelope matches accept()")


def test_accept_regression(conn, source_id, endpoint_id, device_id, received):
    stored = accept(
        Envelope(
            source_id,
            "mqtt",
            received,
            b"accept-reg",
            (
                esp_item(0, b"accept-reg", instance=MAIN_A, boot=70),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    basis, _ = item_basis(conn, stored.payload_id, stored.payload_partition_month)
    if basis is not None:
        fail(f"accept() basis={basis!r}")
    print("PASS accept() still stores NULL proof_basis")


def test_auth_bindings(conn, stamp, received):
    d1 = create_device(conn, f"t2-a1-{stamp}")
    d2 = create_device(conn, f"t2-a2-{stamp}")
    s1, e1 = create_mqtt_source(conn, f"t2-a-src1-{stamp}", d1)
    s2, _ = create_mqtt_source(conn, f"t2-a-src2-{stamp}", d2)

    try:
        trusted_esp_accept(
            conn,
            delivery(
                TrustedEspAuth(d1, s2, e1),
                b"bad-src",
                (esp_item(0, b"bad-src"),),
                received,
            ),
        )
        fail("mismatched ingest_source should reject")
    except IngestRejected:
        pass

    disabled = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_endpoints (code, transport, status)
        VALUES (%s, 'mqtt', 'disabled')
        RETURNING id
        """,
        (f"ep-dis-{stamp}",),
    ).fetchone()[0]
    try:
        trusted_esp_accept(
            conn,
            delivery(
                TrustedEspAuth(d1, s1, disabled),
                b"bad-ep",
                (esp_item(0, b"bad-ep"),),
                received,
            ),
        )
        fail("disabled endpoint should reject")
    except IngestRejected:
        pass

    https_ep = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_endpoints (code, transport, status)
        VALUES (%s, 'https', 'active')
        RETURNING id
        """,
        (f"ep-https-{stamp}",),
    ).fetchone()[0]
    try:
        trusted_esp_accept(
            conn,
            delivery(
                TrustedEspAuth(d1, s1, https_ep),
                b"https-ep",
                (esp_item(0, b"https-ep"),),
                received,
            ),
        )
        fail("https endpoint should reject")
    except IngestRejected:
        pass
    print("PASS TrustedEspAuth binding checks")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        stamp = datetime.now(timezone.utc).strftime("%H%M%S%f")
        conn.execute("SET ROLE sjv_collector")
        d1 = create_device(conn, f"t2-d1-{stamp}")
        source_id, endpoint_id = create_mqtt_source(conn, f"t2-src-{stamp}", d1)
        auth = TrustedEspAuth(d1, source_id, endpoint_id)
        received = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)

        ensure_partitions(conn, date(2026, 11, 1))
        test_first_registration(conn, auth, received)
        test_already_registered(conn, auth, received)
        test_rotation_forbidden(conn, auth, received)
        test_multi_v_order(conn, auth, received)
        test_key_a_rx_b(conn, auth, received)
        test_p7_duplicates(conn, auth, received)
        test_invalid_p3_p6(conn, auth, received)
        test_wire_namespace_and_proof_basis_ignored(conn, auth, received)
        test_savepoint_sj014_then_insert(conn, stamp, received)
        test_savepoint_sj015_foreign(conn, stamp, received)
        test_register_rollback_on_insert_fail(conn, stamp, received)
        test_trigger_abort_invalid_esp_queue_v1(conn, auth, received)
        test_ack_after_tx2(conn, auth, received)
        test_empty_envelope(conn, auth, received)
        test_accept_regression(conn, source_id, endpoint_id, d1, received)
        test_auth_bindings(conn, stamp, received)

    print("PASS trusted_esp_accept integration suite")


if __name__ == "__main__":
    main()
