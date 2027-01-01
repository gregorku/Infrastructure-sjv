"""PostgreSQL integration checks for Application ACK DB loader (R37-O1).

Runs as ``sjv_collector`` after bootstrap fixtures, same pattern as
``ingest_accept_tests``. Loader must only SELECT.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.ack import ApplicationAck, ApplicationAckError, AckResult
from sjv_ingest.ack_loader import (
    DeliverySnapshotError,
    build_application_ack,
    load_delivery_terminal_state,
)
from sjv_ingest.contract import Envelope, Item, SourceTime, Frame
from sjv_ingest.evaluator import evaluate_item
from sjv_ingest.service import accept

URL = isolated_schema_url(("sjv_t_ack_loader", "sjv_t_ack_loader_r"))

_INSTANCE = "9f3c51a07be2d410"
_TRACKED = (
    "ingest_payloads",
    "ingest_payload_items",
    "ingest_receipts",
    "ingest_message_keys",
)


def fail(message):
    raise SystemExit(message)


def esp_rx_time(**overrides):
    values = {
        "rx_instance_id": _INSTANCE,
        "rx_boot": 17,
        "rx_uptime_ms": 104233,
        "device_rx_unix_ms": 1_700_000_000_000,
    }
    values.update(overrides)
    return SourceTime(**values)


def esp_frame(**overrides):
    values = {
        "original": b"\x2a\x44",
        "frame_format": "A",
        "crc_included": True,
        "rssi": -72,
    }
    values.update(overrides)
    return Frame(**values)


def msg_key(seq, *, boot=17):
    return f"{_INSTANCE}-{boot}-{seq}"


def set_proof_basis(conn, payload_id, partition_month, proof_basis, item_indexes=None):
    previous = conn.execute("SELECT current_user").fetchone()[0]
    conn.execute("RESET ROLE")
    try:
        if item_indexes is None:
            conn.execute(
                """
                UPDATE ingest_payload_items
                SET proof_basis = %s
                WHERE payload_id = %s AND payload_partition_month = %s
                """,
                (proof_basis, payload_id, partition_month),
            )
        else:
            conn.execute(
                """
                UPDATE ingest_payload_items
                SET proof_basis = %s
                WHERE payload_id = %s AND payload_partition_month = %s
                  AND item_index = ANY(%s)
                """,
                (proof_basis, payload_id, partition_month, list(item_indexes)),
            )
    finally:
        if previous == "sjv_collector":
            conn.execute("SET ROLE sjv_collector")


def mark_esp_queue_v1(conn, payload_id, partition_month, item_indexes=None):
    set_proof_basis(
        conn, payload_id, partition_month, "esp_queue_v1", item_indexes=item_indexes
    )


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


def table_counts(conn):
    return {
        table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in _TRACKED
    }


def accept_and_evaluate(
    conn,
    source_id,
    endpoint_id,
    device_id,
    items,
    *,
    body,
    stamp,
    proof_indexes=None,
    transport="https",
):
    stored = accept(
        Envelope(
            source_id,
            transport,
            stamp,
            body,
            tuple(items),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    if proof_indexes is not False:
        mark_esp_queue_v1(
            conn,
            stored.payload_id,
            stored.payload_partition_month,
            item_indexes=proof_indexes,
        )
    results = []
    for item in items:
        results.append(
            evaluate_item(
                conn,
                stored.payload_id,
                stored.payload_partition_month,
                item.index,
            )
        )
    return stored, results


def assert_no_writes(conn, before, label):
    after = table_counts(conn)
    if after != before:
        fail(f"{label}: loader wrote to DB: {before} -> {after}")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        stamp = datetime.now(timezone.utc).strftime("%H%M%S%f")
        device_code = f"ackld-{stamp}"
        endpoint_code = f"ackld-ep-{stamp}"
        source_code = f"ackld-src-{stamp}"
        conn.execute(
            "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
            (device_code,),
        )
        conn.execute(
            "INSERT INTO ingest_endpoints (code, transport, status) "
            "VALUES (%s, 'https', 'active')",
            (endpoint_code,),
        )
        device_id = conn.execute(
            "SELECT id FROM devices WHERE code = %s", (device_code,)
        ).fetchone()[0]
        endpoint_id = conn.execute(
            "SELECT id FROM ingest_endpoints WHERE code = %s", (endpoint_code,)
        ).fetchone()[0]

        conn.execute("SET ROLE sjv_collector")
        try:
            conn.execute(
                "INSERT INTO ingest_sources (code, kind, device_id) "
                "SELECT %s, 'device', id FROM devices WHERE code = %s",
                (source_code, device_code),
            )
            source_id = conn.execute(
                "SELECT id FROM ingest_sources WHERE code = %s",
                (source_code,),
            ).fetchone()[0]

            ensure_partitions(conn, date(2026, 11, 1))
            _single_item_no_r20(conn, source_id, endpoint_id, device_id)
            _multi_item_all_receipts(conn, source_id, endpoint_id, device_id)
            _missing_receipt_returns_none(conn, source_id, endpoint_id, device_id)
            _r20_uses_keys_outcome(conn, source_id, endpoint_id, device_id)
            _r20_points_to_original_receipt(conn, source_id, endpoint_id, device_id)
            _content_mismatch_overrides_r20(conn, source_id, endpoint_id, device_id)
            _s3_duplicate_msg_key(conn, source_id, endpoint_id, device_id)
            _r20_not_loaded_without_proof_basis(conn, source_id, endpoint_id, device_id)
            _r20_item_index_zero_not_envelope_index(
                conn, source_id, endpoint_id, device_id
            )
            _dangling_r20_original_receipt(conn, source_id, endpoint_id, device_id)
            _r20_foreign_receipt_identity(conn, source_id, endpoint_id, device_id)
            _inconsistent_receipt_binding(conn, source_id, endpoint_id, device_id)
            _unknown_status_fail_closed(conn, source_id, endpoint_id, device_id)
            _missing_payload(conn)
            _empty_payload_no_empty_ack(conn, source_id, endpoint_id, device_id)
            _idempotent_rebuild(conn, source_id, endpoint_id, device_id)
        finally:
            conn.execute("RESET ROLE")
        print("PASS ack_loader_tests")


def _single_item_no_r20(conn, source_id, endpoint_id, device_id):
    key = msg_key(101)
    body = b"\x01ack-single"
    stored, _ = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc),
        proof_indexes=False,
    )
    before = table_counts(conn)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "single-item")
    if ack != ApplicationAck(results=(AckResult(msg_key=key, status="accepted"),)):
        fail(f"single-item ACK wrong: {ack}")
    print("PASS 1 single-item terminal receipt without R20")


def _multi_item_all_receipts(conn, source_id, endpoint_id, device_id):
    k0, k1 = msg_key(201), msg_key(202)
    body = b"\x02ack-multi"
    items = (
        Item(
            index=0,
            original=b"\x02a",
            message_kind="raw_wmbus",
            msg_key=k0,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(),
            frame=esp_frame(),
        ),
        Item(
            index=1,
            original=b"\x02b",
            message_kind="raw_wmbus",
            msg_key=k1,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(rx_uptime_ms=104234),
            frame=esp_frame(),
        ),
    )
    stored, _ = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        list(items),
        body=body,
        stamp=datetime(2026, 11, 30, 12, 1, tzinfo=timezone.utc),
        proof_indexes=False,
    )
    before = table_counts(conn)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "multi-item")
    if ack is None or {r.msg_key: r.status for r in ack.results} != {
        k0: "accepted",
        k1: "accepted",
    }:
        fail(f"multi-item ACK wrong: {ack}")
    print("PASS 2 multi-item all receipts")


def _missing_receipt_returns_none(conn, source_id, endpoint_id, device_id):
    k0, k1 = msg_key(301), msg_key(302)
    body = b"\x03ack-partial"
    items = (
        Item(
            index=0,
            original=b"\x03a",
            message_kind="raw_wmbus",
            msg_key=k0,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(),
            frame=esp_frame(),
        ),
        Item(
            index=1,
            original=b"\x03b",
            message_kind="raw_wmbus",
            msg_key=k1,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(rx_uptime_ms=104234),
            frame=esp_frame(),
        ),
    )
    stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 30, 12, 2, tzinfo=timezone.utc),
            body,
            items,
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    evaluate_item(conn, stored.payload_id, stored.payload_partition_month, 0)
    before = table_counts(conn)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "partial-tx2")
    if ack is not None:
        fail(f"partial TX2 must return None, got {ack}")
    snap = load_delivery_terminal_state(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if snap.items[0].receipt_status is None:
        fail(f"item 0 should have receipt: {snap}")
    if snap.items[1].receipt_status is not None:
        fail(f"item 1 should lack receipt: {snap}")
    print("PASS 3 missing TX2 receipt → None")


def _r20_uses_keys_outcome(conn, source_id, endpoint_id, device_id):
    key = msg_key(401)
    body = b"\x04ack-r20"
    stored, results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 3, tzinfo=timezone.utc),
    )
    if results[0].outcome != "accepted" or not results[0].first_delivery:
        fail(f"R20 first delivery fixture wrong: {results[0]}")
    before = table_counts(conn)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "r20-outcome")
    snap = load_delivery_terminal_state(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if snap.items[0].r20_outcome != "accepted":
        fail(f"R20 outcome not loaded: {snap.items[0]}")
    if ack != ApplicationAck(results=(AckResult(msg_key=key, status="accepted"),)):
        fail(f"R20 ACK wrong: {ack}")
    print("PASS 4 R20 uses ingest_message_keys.outcome")


def _r20_points_to_original_receipt(conn, source_id, endpoint_id, device_id):
    key = msg_key(501)
    body = b"\x05ack-dup"
    first, first_results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 4, tzinfo=timezone.utc),
    )
    original = first_results[0]
    second, second_results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 5, tzinfo=timezone.utc),
    )
    repeat = second_results[0]
    if repeat.receipt_status != "duplicate_delivery":
        fail(f"expected duplicate_delivery, got {repeat}")
    if (
        repeat.original_receipt_id != original.receipt_id
        or repeat.original_receipt_partition_month != original.receipt_partition_month
    ):
        fail(f"R20 original pointer wrong: {repeat} vs {original}")
    if repeat.receipt_id == original.receipt_id:
        fail("repeat delivery must have its own receipt id")

    before = table_counts(conn)
    ack = build_application_ack(
        conn, second.payload_id, second.payload_partition_month
    )
    assert_no_writes(conn, before, "r20-original")
    snap = load_delivery_terminal_state(
        conn, second.payload_id, second.payload_partition_month
    )
    if snap.items[0].receipt_status != "duplicate_delivery":
        fail(f"current receipt status wrong: {snap.items[0]}")
    if snap.items[0].r20_outcome != original.outcome:
        fail(f"ACK must use original outcome: {snap.items[0]}")
    if ack.results[0].status != original.outcome:
        fail(f"ACK status wrong: {ack}")
    # First delivery ACK still rebuildable and unchanged in DB.
    ack_first = build_application_ack(
        conn, first.payload_id, first.payload_partition_month
    )
    if ack_first.results[0].status != original.outcome:
        fail(f"first delivery ACK changed: {ack_first}")
    print("PASS 5 R20 points to original receipt; current is repeat")


def _content_mismatch_overrides_r20(conn, source_id, endpoint_id, device_id):
    key = msg_key(601)
    body = b"\x06ack-cm-a"
    accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 6, tzinfo=timezone.utc),
    )
    other = b"\x06ack-cm-b"
    second, results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=other,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=other,
        stamp=datetime(2026, 11, 30, 12, 7, tzinfo=timezone.utc),
    )
    if results[0].receipt_status != "content_mismatch":
        fail(f"expected content_mismatch: {results[0]}")
    before = table_counts(conn)
    ack = build_application_ack(
        conn, second.payload_id, second.payload_partition_month
    )
    assert_no_writes(conn, before, "content-mismatch")
    if ack.results[0].status != "content_mismatch":
        fail(f"content_mismatch must win over R20 outcome: {ack}")
    print("PASS 6 content_mismatch overrides R20 outcome")


def _s3_duplicate_msg_key(conn, source_id, endpoint_id, device_id):
    key = msg_key(701)
    body = b"\x07ack-s3"
    items = (
        Item(
            index=0,
            original=b"\x07a",
            message_kind="raw_wmbus",
            msg_key=key,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(),
            frame=esp_frame(),
        ),
        Item(
            index=1,
            original=b"\x07b",
            message_kind="raw_wmbus",
            msg_key=key,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(rx_uptime_ms=104234),
            frame=esp_frame(),
        ),
    )
    stored, results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        list(items),
        body=body,
        stamp=datetime(2026, 11, 30, 12, 8, tzinfo=timezone.utc),
    )
    if {r.receipt_status for r in results} != {"invalid"}:
        fail(f"S3 fixtures wrong: {results}")
    before = table_counts(conn)
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "s3")
    snap = load_delivery_terminal_state(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if any(item.r20_outcome is not None for item in snap.items):
        fail(f"S3 must not attach R20 outcome: {snap}")
    if ack != ApplicationAck(results=(AckResult(msg_key=key, status="invalid"),)):
        fail(f"S3 ACK wrong: {ack}")
    print("PASS 7 S3 duplicate msg_key → one invalid ACK")


def _r20_not_loaded_without_proof_basis(conn, source_id, endpoint_id, device_id):
    key = msg_key(801)
    # Seed an R20 row via a normal esp_queue_v1 delivery.
    seed_body = b"\x08ack-seed"
    accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=seed_body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=seed_body,
        stamp=datetime(2026, 11, 30, 12, 9, tzinfo=timezone.utc),
    )
    # Same key, NULL proof_basis → own receipt, must not read R20 into snapshot.
    body = b"\x08ack-null"
    stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 30, 12, 10, tzinfo=timezone.utc),
            body,
            (
                Item(
                    index=0,
                    original=body,
                    message_kind="raw_wmbus",
                    msg_key=key,
                    msg_key_namespace="mqtt",
                    source_time=esp_rx_time(),
                    frame=esp_frame(),
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    result = evaluate_item(
        conn, stored.payload_id, stored.payload_partition_month, 0
    )
    if result.receipt_status == "duplicate_delivery":
        fail("NULL proof_basis must not become duplicate_delivery")
    before = table_counts(conn)
    snap = load_delivery_terminal_state(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "null-basis")
    if snap.items[0].r20_outcome is not None:
        fail(f"R20 must not load without proof_basis: {snap.items[0]}")
    ack = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if ack.results[0].status != result.receipt_status:
        fail(f"NULL-basis ACK should use receipt status: {ack}")
    print("PASS 8 R20 not loaded without allowed proof_basis")


def _r20_item_index_zero_not_envelope_index(conn, source_id, endpoint_id, device_id):
    key = msg_key(901)
    body = b"\x09ack-idx"
    items = (
        Item(
            index=0,
            original=b"\x09pad",
            message_kind="raw_wmbus",
            msg_key=msg_key(900),
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(),
            frame=esp_frame(),
        ),
        Item(
            index=1,
            original=b"\x09pad2",
            message_kind="raw_wmbus",
            msg_key=msg_key(902),
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(rx_uptime_ms=104234),
            frame=esp_frame(),
        ),
        Item(
            index=2,
            original=body,
            message_kind="raw_wmbus",
            msg_key=key,
            msg_key_namespace="mqtt",
            source_time=esp_rx_time(rx_uptime_ms=104235),
            frame=esp_frame(),
        ),
    )
    stored, _ = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        list(items),
        body=body,
        stamp=datetime(2026, 11, 30, 12, 11, tzinfo=timezone.utc),
        proof_indexes=(2,),
    )
    r20 = conn.execute(
        """
        SELECT item_index, outcome
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt' AND msg_key = %s
        """,
        (source_id, key),
    ).fetchone()
    if r20 is None or r20[0] != 0:
        fail(f"R20 item_index must be 0, got {r20}")
    before = table_counts(conn)
    snap = load_delivery_terminal_state(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "r20-index")
    target = next(item for item in snap.items if item.item_index == 2)
    if target.r20_outcome != r20[1]:
        fail(f"envelope index 2 must load R20 via item_index 0: {target}")
    # Ensure we did not look up R20 with item_index=2 (no such row).
    wrong = conn.execute(
        """
        SELECT 1 FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key = %s AND item_index = 2
        """,
        (source_id, key),
    ).fetchone()
    if wrong is not None:
        fail("R20 must not use envelope item_index")
    print("PASS 9 R20 item_index=0 ≠ envelope item_index")


def _dangling_r20_original_receipt(conn, source_id, endpoint_id, device_id):
    """FK forbids a dangling R20 receipt pointer; loader fails closed on NULL."""

    key = msg_key(1001)
    body = b"\x0aack-dang"
    stored, results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 12, tzinfo=timezone.utc),
    )
    original_id = results[0].receipt_id
    original_month = results[0].receipt_partition_month
    dangling_id = original_id + 10_000_000
    if conn.execute(
        """
        SELECT 1 FROM ingest_receipts
        WHERE id = %s AND partition_month = %s
        """,
        (dangling_id, original_month),
    ).fetchone() is not None:
        fail("dangling receipt id fixture accidentally exists")

    # Prefer schema invariant: composite FK must reject a non-existent pointer.
    try:
        bootstrap_sql(
            conn,
            """
            UPDATE ingest_message_keys
            SET receipt_id = %s
            WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
              AND msg_key = %s AND item_index = 0
            """,
            (dangling_id, source_id, key),
        )
    except psycopg.Error as exc:
        if exc.sqlstate != "23503":
            fail(
                "dangling R20 UPDATE expected FK sqlstate 23503, "
                f"got {exc.sqlstate}: {exc}"
            )
    else:
        fail("FK fk_ingest_message_keys_receipt_id_ingest_receipts must reject dangling receipt_id")

    intact = conn.execute(
        """
        SELECT receipt_id, receipt_partition_month
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key),
    ).fetchone()
    if intact != (original_id, original_month):
        fail(f"rejected dangling UPDATE must leave R20 pointer intact: {intact}")

    # Schema allows NULL receipt_* (MATCH SIMPLE); loader must not treat that as OK.
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = NULL, receipt_partition_month = NULL
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key),
    )
    before = table_counts(conn)
    try:
        load_delivery_terminal_state(
            conn, stored.payload_id, stored.payload_partition_month
        )
    except DeliverySnapshotError as exc:
        if "missing original receipt pointer" not in str(exc):
            fail(f"unexpected NULL-pointer error: {exc}")
    else:
        fail("R20 with NULL original receipt pointer must raise")
    assert_no_writes(conn, before, "null-r20-pointer")

    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (original_id, original_month, source_id, key),
    )
    print("PASS 10 R20 dangling FK rejected; NULL pointer → exception")


def _r20_foreign_receipt_identity(conn, source_id, endpoint_id, device_id):
    """FK allows pointing R20 at another existing receipt; loader must not."""

    key_a = msg_key(1051)
    key_b = msg_key(1052)
    body_a = b"\x0aack-id-a"
    body_b = b"\x0aack-id-b"
    delivery_a, results_a = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body_a,
                message_kind="raw_wmbus",
                msg_key=key_a,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body_a,
        stamp=datetime(2026, 11, 30, 12, 12, 10, tzinfo=timezone.utc),
    )
    _delivery_b, results_b = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body_b,
                message_kind="raw_wmbus",
                msg_key=key_b,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(rx_uptime_ms=104234),
                frame=esp_frame(),
            )
        ],
        body=body_b,
        stamp=datetime(2026, 11, 30, 12, 12, 20, tzinfo=timezone.utc),
    )
    original_a = results_a[0]
    foreign_b = results_b[0]
    if (
        original_a.receipt_id == foreign_b.receipt_id
        and original_a.receipt_partition_month == foreign_b.receipt_partition_month
    ):
        fail("A and B must have distinct receipts")
    if key_a == key_b:
        fail("A and B must use distinct msg_key values")

    # Point R20(A) at an existing receipt that belongs to message B (FK OK).
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (
            foreign_b.receipt_id,
            foreign_b.receipt_partition_month,
            source_id,
            key_a,
        ),
    )
    pointed = conn.execute(
        """
        SELECT receipt_id, receipt_partition_month
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key_a),
    ).fetchone()
    if pointed != (foreign_b.receipt_id, foreign_b.receipt_partition_month):
        fail(f"FK should allow foreign receipt pointer, got {pointed}")

    before = table_counts(conn)
    try:
        load_delivery_terminal_state(
            conn, delivery_a.payload_id, delivery_a.payload_partition_month
        )
    except DeliverySnapshotError as exc:
        if "identity does not match" not in str(exc):
            fail(f"unexpected foreign-receipt error: {exc}")
    else:
        fail("R20 pointing at another message receipt must raise")
    assert_no_writes(conn, before, "foreign-r20-receipt")

    # Restore A, then verify a normal repeat delivery still uses A's original.
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (
            original_a.receipt_id,
            original_a.receipt_partition_month,
            source_id,
            key_a,
        ),
    )
    repeat, repeat_results = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body_a,
                message_kind="raw_wmbus",
                msg_key=key_a,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body_a,
        stamp=datetime(2026, 11, 30, 12, 12, 30, tzinfo=timezone.utc),
    )
    if repeat_results[0].receipt_status != "duplicate_delivery":
        fail(f"expected duplicate_delivery after restore: {repeat_results[0]}")
    before_repeat = table_counts(conn)
    ack = build_application_ack(
        conn, repeat.payload_id, repeat.payload_partition_month
    )
    assert_no_writes(conn, before_repeat, "foreign-r20-repeat")
    if ack.results[0].status != original_a.outcome:
        fail(f"repeat ACK must use original outcome: {ack}")
    snap = load_delivery_terminal_state(
        conn, repeat.payload_id, repeat.payload_partition_month
    )
    if snap.items[0].r20_outcome != original_a.outcome:
        fail(f"repeat snapshot R20 wrong: {snap.items[0]}")
    if snap.items[0].receipt_status != "duplicate_delivery":
        fail(f"repeat current receipt wrong: {snap.items[0]}")
    print("PASS 10b R20 foreign receipt identity → exception; valid repeat OK")


def _inconsistent_receipt_binding(conn, source_id, endpoint_id, device_id):
    key = msg_key(1101)
    body = b"\x0back-bind"
    stored, _ = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 13, tzinfo=timezone.utc),
        proof_indexes=False,
    )
    # Second receipt for the same TX1 identity (inconsistency).
    bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_receipts (
            partition_month, server_received_at, payload_id, payload_partition_month,
            content_hash, item_index, ingest_source_id, status
        ) VALUES (
            %s, %s, %s, %s, sha256(%s), 0, %s, 'accepted'
        )
        """,
        (
            stored.payload_partition_month,
            datetime(2026, 11, 30, 12, 13, 30, tzinfo=timezone.utc),
            stored.payload_id,
            stored.payload_partition_month,
            body,
            source_id,
        ),
    )
    before = table_counts(conn)
    try:
        load_delivery_terminal_state(
            conn, stored.payload_id, stored.payload_partition_month
        )
    except DeliverySnapshotError as exc:
        if "receipts" not in str(exc):
            fail(f"unexpected multi-receipt error: {exc}")
    else:
        fail("multiple receipts for one TX1 item must raise")
    # Counts may differ only if we wrote — we must not. before was after insert.
    after = table_counts(conn)
    if after != before:
        fail(f"multi-receipt load wrote: {before} -> {after}")
    print("PASS 11 inconsistent receipt/payload binding → exception")


def _unknown_status_fail_closed(conn, source_id, endpoint_id, device_id):
    key = msg_key(1201)
    body = b"\x0cack-badst"
    stored, _ = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 14, tzinfo=timezone.utc),
        proof_indexes=False,
    )
    # Bypass CHECK by dropping constraint temporarily as bootstrap.
    bootstrap_sql(
        conn,
        "ALTER TABLE ingest_receipts DROP CONSTRAINT ck_ingest_receipts_status",
    )
    try:
        bootstrap_sql(
            conn,
            """
            UPDATE ingest_receipts
            SET status = 'not_a_real_status'
            WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
            """,
            (stored.payload_id, stored.payload_partition_month),
        )
        before = table_counts(conn)
        try:
            load_delivery_terminal_state(
                conn, stored.payload_id, stored.payload_partition_month
            )
        except DeliverySnapshotError as exc:
            if "unknown or invalid receipt status" not in str(exc):
                fail(f"unexpected status error: {exc}")
        else:
            fail("unknown status must raise")
        assert_no_writes(conn, before, "bad-status")
    finally:
        bootstrap_sql(
            conn,
            """
            UPDATE ingest_receipts
            SET status = 'accepted'
            WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
            """,
            (stored.payload_id, stored.payload_partition_month),
        )
        bootstrap_sql(
            conn,
            """
            ALTER TABLE ingest_receipts ADD CONSTRAINT ck_ingest_receipts_status CHECK (
                status IN (
                    'new_telegram', 'duplicate', 'probable_duplicate', 'needs_review',
                    'duplicate_delivery', 'content_mismatch', 'uncertain', 'id_collision',
                    'suspect_replay', 'unknown_meter', 'unknown_device', 'crc_error',
                    'invalid', 'too_old', 'accepted', 'unresolved', 'conflict'
                )
            )
            """,
        )
    print("PASS 12 unknown receipt status → fail closed")


def _missing_payload(conn):
    before = table_counts(conn)
    try:
        load_delivery_terminal_state(
            conn, payload_id=9_999_999_999, partition_month=datetime(2026, 11, 1).date()
        )
    except DeliverySnapshotError as exc:
        if "stored payload was not found" not in str(exc):
            fail(f"unexpected missing-payload error: {exc}")
    else:
        fail("missing payload must raise DeliverySnapshotError")
    assert_no_writes(conn, before, "missing-payload")
    print("PASS 13 missing payload → DeliverySnapshotError")


def _empty_payload_no_empty_ack(conn, source_id, endpoint_id, device_id):
    body = b"\x0dack-empty"
    stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 30, 12, 15, tzinfo=timezone.utc),
            body,
            (),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    before = table_counts(conn)
    snap = load_delivery_terminal_state(
        conn, stored.payload_id, stored.payload_partition_month
    )
    if snap.items != ():
        fail(f"empty payload snapshot must have no items: {snap}")
    try:
        build_application_ack(
            conn, stored.payload_id, stored.payload_partition_month
        )
    except ApplicationAckError as exc:
        if "no items" not in str(exc):
            fail(f"unexpected empty ACK error: {exc}")
    else:
        fail("empty payload must not produce an empty Application ACK")
    assert_no_writes(conn, before, "empty-payload")
    print("PASS 14 empty payload → no empty ACK")


def _idempotent_rebuild(conn, source_id, endpoint_id, device_id):
    key = msg_key(1401)
    body = b"\x0eack-idem"
    stored, _ = accept_and_evaluate(
        conn,
        source_id,
        endpoint_id,
        device_id,
        [
            Item(
                index=0,
                original=body,
                message_kind="raw_wmbus",
                msg_key=key,
                msg_key_namespace="mqtt",
                source_time=esp_rx_time(),
                frame=esp_frame(),
            )
        ],
        body=body,
        stamp=datetime(2026, 11, 30, 12, 16, tzinfo=timezone.utc),
    )
    before = table_counts(conn)
    first = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    second = build_application_ack(
        conn, stored.payload_id, stored.payload_partition_month
    )
    assert_no_writes(conn, before, "idempotent")
    if first != second:
        fail(f"rebuild not idempotent: {first} vs {second}")
    if first.to_wire() != second.to_wire():
        fail("wire form not stable across rebuild")
    print("PASS 15 idempotent rebuild, no DB writes")


if __name__ == "__main__":
    main()
