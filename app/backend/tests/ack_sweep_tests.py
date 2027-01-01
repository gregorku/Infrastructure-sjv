"""PostgreSQL integration tests for ACK sweep (T3-C.2a / T3-C.2b).

Fixtures and month partitions use ``bootstrap_sql`` (login ``sjv_bootstrap``).
Candidate discovery and sweep APIs run as ``sjv_collector``, matching production.
Runs only inside the isolated-schema harness on empty disposable databases.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timezone

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.ack_sweep import (
    fetch_ack_candidates,
    list_ack_sweep_months,
    sweep_ack_month,
    sweep_ack_run,
)
from sjv_ingest.recovery import default_hot_path_months

URL = isolated_schema_url(("sjv_t_ack_sweep", "sjv_t_ack_sweep_r"))
RUN = uuid.uuid4().hex[:12]
MONTH = date(2026, 11, 1)
OTHER_MONTH = date(2026, 10, 1)
OLD_MONTH = date(2026, 8, 1)
INSTANCE = "9f3c51a07be2d410"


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


def ensure_partitions(conn, month: date):
    for parent in ("ingest_payloads", "ingest_payload_items", "ingest_receipts"):
        bootstrap_sql(
            conn,
            "SELECT sjv_create_month_partition(%s::regclass, %s)",
            (parent, month),
        )


def ensure_esp_mqtt(conn, *, status="active", transport="mqtt"):
    row = bootstrap_sql(
        conn,
        """
        SELECT id, transport, status
        FROM ingest_endpoints
        WHERE code = 'esp-mqtt'
        """,
    ).fetchone()
    if row is None:
        return bootstrap_sql(
            conn,
            """
            INSERT INTO ingest_endpoints (code, transport, status)
            VALUES ('esp-mqtt', %s, %s)
            RETURNING id
            """,
            (transport, status),
        ).fetchone()[0]
    endpoint_id, current_transport, current_status = row
    if current_transport != transport or current_status != status:
        bootstrap_sql(
            conn,
            """
            UPDATE ingest_endpoints
            SET transport = %s, status = %s
            WHERE id = %s
            """,
            (transport, status, endpoint_id),
        )
    return endpoint_id


def create_device(conn, code, *, status="active"):
    return bootstrap_sql(
        conn,
        """
        INSERT INTO devices (code, kind, status)
        VALUES (%s, 'esp32', %s)
        RETURNING id
        """,
        (code, status),
    ).fetchone()[0]


def create_source(conn, code, device_id):
    return bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        RETURNING id
        """,
        (code, device_id),
    ).fetchone()[0]


def create_endpoint(conn, code, *, transport="mqtt", status="active"):
    return bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_endpoints (code, transport, status)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (code, transport, status),
    ).fetchone()[0]


def insert_payload(
    conn,
    *,
    source_id,
    endpoint_id,
    device_id,
    received_at,
    transport="mqtt",
    payload_bytes=None,
    payload_id=None,
):
    if payload_bytes is None:
        payload_bytes = b'{"v":1,"items":[]}'
    digest = hashlib.sha256(payload_bytes).digest()
    month = date(received_at.year, received_at.month, 1)
    if payload_id is None:
        row = bootstrap_sql(
            conn,
            """
            INSERT INTO ingest_payloads (
                partition_month, ingest_source_id, endpoint_id, device_id,
                transport, received_at, content_kind, payload, payload_sha256,
                size_bytes, origin
            ) VALUES (
                %s, %s, %s, %s,
                %s, %s, 'opaque', %s, %s,
                %s, 'received'
            )
            RETURNING id, partition_month
            """,
            (
                month,
                source_id,
                endpoint_id,
                device_id,
                transport,
                received_at,
                payload_bytes,
                digest,
                len(payload_bytes),
            ),
        ).fetchone()
        return row[0], row[1]
    row = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_payloads (
            id, partition_month, ingest_source_id, endpoint_id, device_id,
            transport, received_at, content_kind, payload, payload_sha256,
            size_bytes, origin
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, 'opaque', %s, %s,
            %s, 'received'
        )
        RETURNING id, partition_month
        """,
        (
            payload_id,
            month,
            source_id,
            endpoint_id,
            device_id,
            transport,
            received_at,
            payload_bytes,
            digest,
            len(payload_bytes),
        ),
    ).fetchone()
    return row[0], row[1]


def insert_item(
    conn,
    *,
    payload_id,
    partition_month,
    item_index,
    message_kind="raw_wmbus",
    msg_key_namespace="mqtt",
    msg_key=None,
    proof_basis=None,
    original=b"\x2a\x44",
):
    if msg_key is None:
        msg_key = f"{INSTANCE}-17-{100000 + item_index}"
    bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven
        ) VALUES (
            %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            false
        )
        """,
        (
            partition_month,
            payload_id,
            partition_month,
            item_index,
            original,
            message_kind,
            msg_key,
            msg_key_namespace,
            proof_basis,
        ),
    )


def insert_receipt(
    conn,
    *,
    payload_id,
    partition_month,
    item_index,
    source_id,
    endpoint_id,
    device_id,
    received_at,
    status="accepted",
):
    body = f"receipt-{payload_id}-{item_index}".encode()
    digest = hashlib.sha256(body).digest()
    return bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_receipts (
            partition_month, server_received_at, payload_id, payload_partition_month,
            content_hash, item_index, ingest_source_id, endpoint_id, device_id,
            message_kind, msg_key, msg_key_namespace, transport, status
        ) VALUES (
            %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            'raw_wmbus', %s, 'mqtt', 'mqtt', %s
        )
        RETURNING id
        """,
        (
            partition_month,
            received_at,
            payload_id,
            partition_month,
            digest,
            item_index,
            source_id,
            endpoint_id,
            device_id,
            f"{INSTANCE}-17-{100000 + item_index}",
            status,
        ),
    ).fetchone()[0]


def complete_telegram(
    conn,
    *,
    source_id,
    endpoint_id,
    device_id,
    received_at,
    item_count=1,
    proof_basis=None,
    payload_id=None,
    transport="mqtt",
):
    pid, month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=received_at,
        transport=transport,
        payload_id=payload_id,
    )
    for index in range(item_count):
        insert_item(
            conn,
            payload_id=pid,
            partition_month=month,
            item_index=index,
            proof_basis=proof_basis,
        )
        insert_receipt(
            conn,
            payload_id=pid,
            partition_month=month,
            item_index=index,
            source_id=source_id,
            endpoint_id=endpoint_id,
            device_id=device_id,
            received_at=received_at,
        )
    return pid, month


def ids(page):
    return [row.payload_id for row in page]


def _table_counts(conn):
    """Row counts as the current role (expected: ``sjv_collector``)."""

    return {
        name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        for name in (
            "ingest_payloads",
            "ingest_payload_items",
            "ingest_receipts",
        )
    }


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        # Production path under test is sjv_collector. Fixture helpers use
        # bootstrap_sql (RESET ROLE → sjv_bootstrap → restore collector).
        conn.execute("SET ROLE sjv_collector")
        try:
            _run_suite(conn)
        finally:
            conn.execute("RESET ROLE")
        print("PASS ack_sweep_tests")


def _run_suite(conn):
    ensure_partitions(conn, MONTH)
    ensure_partitions(conn, OTHER_MONTH)
    endpoint_id = ensure_esp_mqtt(conn, status="active")

    device_id = create_device(conn, f"acksw-{RUN}-a")
    source_id = create_source(conn, f"acksw-src-{RUN}-a", device_id)
    received = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)

    # Valid complete telegram (proof_basis NULL).
    good_id, good_month = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=received,
        proof_basis=None,
    )
    if good_month != MONTH:
        fail(f"expected month {MONTH}, got {good_month}")

    page = fetch_ack_candidates(conn, MONTH, batch_size=100)
    if good_id not in ids(page):
        fail("valid trusted ESP telegram missing from candidates")
    hit = next(row for row in page if row.payload_id == good_id)
    if hit.partition_month != MONTH:
        fail("candidate partition_month mismatch")
    if hit.device_id != device_id or hit.ingest_source_id != source_id:
        fail("candidate identity mismatch")
    if hit.endpoint_id != endpoint_id:
        fail("candidate endpoint_id mismatch")
    if hit.device_code != f"acksw-{RUN}-a":
        fail(f"device_code wrong: {hit.device_code}")
    print("PASS valid complete telegram candidate")

    # Disabled endpoint still discoverable.
    ensure_esp_mqtt(conn, status="disabled")
    page = fetch_ack_candidates(conn, MONTH, batch_size=100)
    if good_id not in ids(page):
        fail("disabled esp-mqtt hid historical candidate")
    ensure_esp_mqtt(conn, status="active")
    print("PASS disabled endpoint still finds candidate")

    # Disabled device still discoverable.
    bootstrap_sql(
        conn,
        "UPDATE devices SET status = 'disabled' WHERE id = %s",
        (device_id,),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=100)
    if good_id not in ids(page):
        fail("disabled device hid historical candidate")
    bootstrap_sql(
        conn,
        "UPDATE devices SET status = 'active' WHERE id = %s",
        (device_id,),
    )
    print("PASS disabled device still finds candidate")

    # Foreign endpoint excluded.
    other_ep = create_endpoint(conn, f"acksw-other-{RUN}", transport="mqtt")
    foreign_ep_id, _ = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=other_ep,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 0, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if foreign_ep_id in ids(page):
        fail("non esp-mqtt endpoint included")
    print("PASS foreign endpoint excluded")

    # Wrong transport excluded (https endpoint + https transport).
    https_ep = create_endpoint(
        conn, f"acksw-https-{RUN}", transport="https", status="active"
    )
    https_id, _ = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=https_ep,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 5, tzinfo=timezone.utc),
        transport="https",
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if https_id in ids(page):
        fail("https transport included")
    print("PASS non-mqtt transport excluded")

    # Source/device binding mismatch excluded.
    other_dev = create_device(conn, f"acksw-{RUN}-b")
    mismatched_source = create_source(conn, f"acksw-src-{RUN}-b", other_dev)
    bad_bind_id, bad_bind_month = insert_payload(
        conn,
        source_id=mismatched_source,
        endpoint_id=endpoint_id,
        device_id=device_id,  # payload device ≠ source.device_id
        received_at=datetime(2026, 11, 9, 13, 10, tzinfo=timezone.utc),
    )
    insert_item(
        conn,
        payload_id=bad_bind_id,
        partition_month=bad_bind_month,
        item_index=0,
    )
    insert_receipt(
        conn,
        payload_id=bad_bind_id,
        partition_month=bad_bind_month,
        item_index=0,
        source_id=mismatched_source,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 10, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if bad_bind_id in ids(page):
        fail("mismatched source/device binding included")
    print("PASS mismatched source/device excluded")

    # Empty items excluded.
    empty_id, empty_month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 15, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if empty_id in ids(page):
        fail("empty payload included")
    print("PASS empty payload excluded")

    # Mixed message_kind excluded.
    mixed_id, mixed_month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 20, tzinfo=timezone.utc),
    )
    insert_item(
        conn,
        payload_id=mixed_id,
        partition_month=mixed_month,
        item_index=0,
        message_kind="raw_wmbus",
    )
    insert_item(
        conn,
        payload_id=mixed_id,
        partition_month=mixed_month,
        item_index=1,
        message_kind="event",
        msg_key=f"{INSTANCE}-17-200001",
    )
    insert_receipt(
        conn,
        payload_id=mixed_id,
        partition_month=mixed_month,
        item_index=0,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 20, tzinfo=timezone.utc),
    )
    insert_receipt(
        conn,
        payload_id=mixed_id,
        partition_month=mixed_month,
        item_index=1,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 20, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if mixed_id in ids(page):
        fail("mixed message_kind included")
    print("PASS mixed message_kind excluded")

    # Non-mqtt namespace excluded.
    ns_id, ns_month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 25, tzinfo=timezone.utc),
    )
    insert_item(
        conn,
        payload_id=ns_id,
        partition_month=ns_month,
        item_index=0,
        msg_key_namespace="https",
    )
    insert_receipt(
        conn,
        payload_id=ns_id,
        partition_month=ns_month,
        item_index=0,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 25, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if ns_id in ids(page):
        fail("non-mqtt namespace included")
    print("PASS non-mqtt namespace excluded")

    # Missing one receipt excluded.
    miss_id, miss_month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 30, tzinfo=timezone.utc),
    )
    insert_item(
        conn,
        payload_id=miss_id,
        partition_month=miss_month,
        item_index=0,
    )
    insert_item(
        conn,
        payload_id=miss_id,
        partition_month=miss_month,
        item_index=1,
        msg_key=f"{INSTANCE}-17-100001",
    )
    insert_receipt(
        conn,
        payload_id=miss_id,
        partition_month=miss_month,
        item_index=0,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 30, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if miss_id in ids(page):
        fail("incomplete receipts included")
    print("PASS missing receipt excluded")

    # Duplicate receipts: SQL must not collapse/hide — may still appear.
    dup_id, dup_month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 35, tzinfo=timezone.utc),
    )
    insert_item(
        conn,
        payload_id=dup_id,
        partition_month=dup_month,
        item_index=0,
    )
    insert_receipt(
        conn,
        payload_id=dup_id,
        partition_month=dup_month,
        item_index=0,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 35, tzinfo=timezone.utc),
    )
    insert_receipt(
        conn,
        payload_id=dup_id,
        partition_month=dup_month,
        item_index=0,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 36, tzinfo=timezone.utc),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if dup_id not in ids(page):
        fail(
            "duplicate-receipt payload must remain visible to SQL "
            "(builder fail-closed is T3-C.2b)"
        )
    print("PASS duplicate receipts not masked by SQL")

    # proof_basis may be set after TX1; SQL must not require it.
    # INSERT with NULL then UPDATE avoids O4-B BEFORE INSERT trigger path.
    proven_id, proven_month = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 13, 40, tzinfo=timezone.utc),
        proof_basis=None,
    )
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_payload_items
        SET proof_basis = 'esp_queue_v1'
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (proven_id, proven_month),
    )
    page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    if proven_id not in ids(page):
        fail("esp_queue_v1 proof_basis excluded incorrectly")
    print("PASS proof_basis NULL and esp_queue_v1 both allowed")

    # Keyset pagination without duplicates/skips among known ids.
    known = sorted(
        {
            good_id,
            dup_id,
            proven_id,
        }
    )
    seen: list[int] = []
    after = None
    while True:
        page = fetch_ack_candidates(
            conn, MONTH, after_payload_id=after, batch_size=1
        )
        if not page:
            break
        if len(page) != 1:
            fail("batch_size=1 returned multiple rows")
        seen.append(page[0].payload_id)
        after = page[0].payload_id
        if len(seen) > 50:
            fail("pagination did not terminate")
    if seen != sorted(seen):
        fail(f"keyset order not ascending: {seen}")
    if len(seen) != len(set(seen)):
        fail(f"keyset duplicated ids: {seen}")
    for payload_id in known:
        if payload_id not in seen:
            fail(f"keyset skipped known id {payload_id}")
    print("PASS keyset pagination")

    # Same payload_id in two months — filter by partition_month.
    shared_id = 900000 + (int(RUN[:6], 16) % 10000)
    oct_received = datetime(2026, 10, 15, 10, 0, tzinfo=timezone.utc)
    nov_received = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc)
    pid_oct, month_oct = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=oct_received,
        payload_id=shared_id,
    )
    pid_nov, month_nov = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=nov_received,
        payload_id=shared_id,
    )
    if pid_oct != shared_id or pid_nov != shared_id:
        fail("OVERRIDING SYSTEM VALUE did not keep shared payload_id")
    if month_oct != OTHER_MONTH or month_nov != MONTH:
        fail("shared-id months wrong")
    oct_page = fetch_ack_candidates(conn, OTHER_MONTH, batch_size=1000)
    nov_page = fetch_ack_candidates(conn, MONTH, batch_size=1000)
    oct_hits = [row for row in oct_page if row.payload_id == shared_id]
    nov_hits = [row for row in nov_page if row.payload_id == shared_id]
    if len(oct_hits) != 1 or oct_hits[0].partition_month != OTHER_MONTH:
        fail("October shared id missing or wrong month")
    if len(nov_hits) != 1 or nov_hits[0].partition_month != MONTH:
        fail("November shared id missing or wrong month")
    if any(row.partition_month != OTHER_MONTH for row in oct_page):
        fail("October page leaked other partition_month")
    print("PASS same payload_id across months")

    # Read-only: fetch does not change table counts (as sjv_collector).
    before = _table_counts(conn)
    fetch_ack_candidates(conn, MONTH, batch_size=1000)
    after = _table_counts(conn)
    if before != after:
        fail(f"fetch_ack_candidates wrote to DB: {before} -> {after}")
    print("PASS no DB writes")

    # --- T3-C.2b orchestration ---
    ensure_partitions(conn, OLD_MONTH)
    old_received = datetime(2026, 8, 12, 9, 0, tzinfo=timezone.utc)
    old_id, old_month = complete_telegram(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=old_received,
    )
    if old_month != OLD_MONTH:
        fail(f"old-month payload landed in {old_month}")

    months = list_ack_sweep_months(conn)
    for required in (OLD_MONTH, OTHER_MONTH, MONTH):
        if required not in months:
            fail(f"list_ack_sweep_months missing {required}: {months}")
    if list(months) != sorted(months):
        fail(f"months not chronological: {months}")
    hot = default_hot_path_months(datetime(2026, 11, 15, tzinfo=timezone.utc))
    if set(months) <= set(hot):
        fail("sweep months collapsed to recovery hot-path window")
    print("PASS list_ack_sweep_months discovers old partitions")

    # Incomplete TX2 skipped by sweep_ack_month.
    miss_build_id, miss_build_month = insert_payload(
        conn,
        source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        received_at=datetime(2026, 11, 9, 14, 0, tzinfo=timezone.utc),
    )
    insert_item(
        conn,
        payload_id=miss_build_id,
        partition_month=miss_build_month,
        item_index=0,
    )
    # no receipt → not a candidate for fetch; ensure incomplete path via
    # a candidate that fetch includes then builder returns None is hard
    # because fetch already filters incomplete. Count incomplete via race
    # is not forced here; instead verify missing never enters candidates.
    if miss_build_id in ids(fetch_ack_candidates(conn, MONTH, batch_size=10000)):
        fail("incomplete item must not be a candidate")

    # Duplicate receipts → candidate_errors in sweep_ack_month.
    month_before = sweep_ack_month(conn, MONTH, batch_size=2)
    if month_before.candidate_errors < 1:
        fail("expected duplicate-receipt candidate_error in November sweep")
    if month_before.built < 1:
        fail("expected at least one built ACK in November")
    print("PASS sweep_ack_month keyset + domain errors")

    before_run = _table_counts(conn)
    metrics = sweep_ack_run(conn, batch_size=2)
    if metrics.months < 3:
        fail(f"expected >=3 months swept, got {metrics.months}")
    if metrics.built < 1:
        fail("sweep_ack_run built no ACK")
    swept_months = [row.partition_month for row in metrics.month_results]
    if swept_months != sorted(swept_months):
        fail(f"month_results not chronological: {swept_months}")
    if OLD_MONTH not in swept_months:
        fail("old month outside hot-path not swept")
    # old complete telegram should contribute to built across run
    old_month_result = next(
        row for row in metrics.month_results if row.partition_month == OLD_MONTH
    )
    if old_month_result.built < 1:
        fail("old-month complete telegram not built")
    after_run = _table_counts(conn)
    if before_run != after_run:
        fail(f"sweep_ack_run wrote to DB: {before_run} -> {after_run}")
    print("PASS sweep_ack_run multi-month read-only")


if __name__ == "__main__":
    main()
