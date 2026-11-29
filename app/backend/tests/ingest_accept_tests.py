"""Isolated checks for storing one envelope. The connection starts as the
bootstrap superuser only to create a device and an endpoint. ``accept``
itself runs as ``sjv_collector``.
"""

import os
import threading
from datetime import datetime, timezone

import psycopg

from sjv_ingest.contract import Envelope, Fragment, Frame, Item, SourceTime
from sjv_ingest.restore import load_envelope
from sjv_ingest.evaluator import _ADVISORY_LOCK_SQL, evaluate_item
from sjv_ingest.service import IngestRejected, accept

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
UNTOUCHED = (
    "telegram_dedup_keys",
    "raw_telegrams",
    "decode_queue",
    "ingest_fragment_sets",
    "ingest_fragments",
    "meter_readings",
)


def fail(message):
    raise SystemExit(message)


class Recording:
    def __init__(self, conn, fail_on_receipt=False, fail_on_second_item=False):
        self._conn = conn
        self._fail_on_receipt = fail_on_receipt
        self._fail_on_second_item = fail_on_second_item
        self.statements = []
        self.transactions = 0
        self.item_inserts = 0

    @property
    def autocommit(self):
        return self._conn.autocommit

    def execute(self, query, params=None):
        self.statements.append(query)
        if self._fail_on_receipt and "INTO ingest_receipts" in query:
            raise RuntimeError("forced receipt failure")
        if self._fail_on_second_item and "INTO ingest_payload_items" in query:
            self.item_inserts += 1
            if self.item_inserts == 2:
                raise RuntimeError("forced item failure")
        if params is None:
            return self._conn.execute(query)
        return self._conn.execute(query, params)

    def transaction(self):
        self.transactions += 1
        return self._conn.transaction()


def envelope(source_id, endpoint_id, device_id, original, items):
    return Envelope(
        ingest_source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        transport="https",
        server_received_at=datetime.now(timezone.utc),
        original=original,
        items=items,
    )


def one_item(original, **overrides):
    values = {"index": 0, "original": original, "message_kind": "raw_wmbus"}
    values.update(overrides)
    return (Item(**values),)


def set_proof_basis(conn, payload_id, partition_month, proof_basis, item_indexes=None):
    """Write stored ``proof_basis`` as bootstrap (collector cannot UPDATE items)."""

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
    """Simulate trusted TX1 storing ``proof_basis = esp_queue_v1``."""

    set_proof_basis(
        conn, payload_id, partition_month, "esp_queue_v1", item_indexes=item_indexes
    )


def esp_rx_time(**overrides):
    """Required ``SourceTime`` fields for a hashable ``esp_queue_v1`` item."""

    values = {
        "rx_instance_id": "9f3c51a07be2d410",
        "rx_boot": 17,
        "rx_uptime_ms": 104233,
        "device_rx_unix_ms": 1_700_000_000_000,
    }
    values.update(overrides)
    return SourceTime(**values)


def esp_frame(**overrides):
    """Optional frame fields included in ``esp_queue_immutable_v1``."""

    values = {
        "original": b"\x2a\x44",
        "frame_format": "A",
        "crc_included": True,
        "rssi": -72,
    }
    values.update(overrides)
    return Frame(**values)


def bootstrap_sql(conn, sql, params=None):
    """Run SQL as bootstrap (collector cannot UPDATE/DELETE some rows)."""

    previous = conn.execute("SELECT current_user").fetchone()[0]
    conn.execute("RESET ROLE")
    try:
        if params is None:
            return conn.execute(sql)
        return conn.execute(sql, params)
    finally:
        if previous == "sjv_collector":
            conn.execute("SET ROLE sjv_collector")


def payload_count(conn, original):
    return conn.execute(
        "SELECT count(*) FROM ingest_payloads WHERE payload = %s",
        (original,),
    ).fetchone()[0]


def receipt_count(conn, payload_id, payload_month):
    return conn.execute(
        """
        SELECT count(*) FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (payload_id, payload_month),
    ).fetchone()[0]


def counts(conn):
    found = {}
    for table in UNTOUCHED:
        found[table] = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    return found


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        stamp = datetime.now(timezone.utc).strftime("%H%M%S%f")
        device_code = f"stepb-{stamp}"
        endpoint_code = f"stepb-ep-{stamp}"
        source_code = f"stepb-src-{stamp}"
        conn.execute(
            "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
            (device_code,),
        )
        conn.execute(
            "INSERT INTO ingest_endpoints (code, transport, status) VALUES (%s, 'https', 'active')",
            (endpoint_code,),
        )
        device_id = conn.execute(
            "SELECT id FROM devices WHERE code = %s",
            (device_code,),
        ).fetchone()[0]
        endpoint_id = conn.execute(
            "SELECT id FROM ingest_endpoints WHERE code = %s",
            (endpoint_code,),
        ).fetchone()[0]
        before = counts(conn)
        bootstrap_user = conn.execute("SELECT current_user").fetchone()[0]
        if bootstrap_user == "sjv_collector":
            print("SKIP non-collector role test: test URL is sjv_collector")

        conn.execute("SET ROLE sjv_collector")
        if conn.execute("SELECT current_user").fetchone()[0] != "sjv_collector":
            fail("main test connection did not assume sjv_collector")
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
            _valid(conn, source_id, endpoint_id, device_id)
            _round_trip(conn, source_id, endpoint_id, device_id)
            _evaluate(conn, source_id, endpoint_id, device_id)
            _boolean_is_not_proof(conn, source_id, endpoint_id, device_id)
            _item_failure(conn, source_id, endpoint_id, device_id)
            _empty(conn, source_id, endpoint_id, device_id)
            _unknown_format(conn, source_id, endpoint_id, device_id)
            _unknown_kind(conn, source_id, endpoint_id, device_id)
            _rejected(conn, endpoint_id, device_id)
            _rollback(conn, source_id, endpoint_id, device_id)
            _repeat(conn, source_id, endpoint_id, device_id)
        finally:
            conn.execute("RESET ROLE")
        if conn.execute("SELECT current_user").fetchone()[0] != "sjv_bootstrap":
            fail("role was not reset")
        after = counts(conn)
        if after != before:
            fail(f"untouched tables changed: {before} -> {after}")
        print("PASS collector role reset and untouched tables")


def _valid(conn, source_id, endpoint_id, device_id):
    original = b"\x00step-b-valid\xff"
    body = b"\x01item\xfe"
    recorder = Recording(conn)
    result = accept(
        envelope(source_id, endpoint_id, device_id, original, one_item(body)),
        recorder,
    )
    if any("INTO ingest_receipts" in sql for sql in recorder.statements):
        fail("valid envelope inserted a receipt")
    if recorder.transactions != 1:
        fail(f"valid envelope used {recorder.transactions} transactions")
    if not result.awaiting_evaluation or result.receipt_id is not None or result.receipt_status is not None:
        fail(f"valid result is not waiting for evaluation: {result}")
    row = conn.execute(
        """
        SELECT payload, ingest_source_id, endpoint_id, device_id, origin, content_kind,
               payload_sha256 = sha256(payload), size_bytes
        FROM ingest_payloads
        WHERE id = %s AND partition_month = %s
        """,
        (result.payload_id, result.payload_partition_month),
    ).fetchone()
    expected = (original, source_id, endpoint_id, device_id, "received", "opaque", True, len(original))
    if row != expected:
        fail(f"stored valid envelope differs: {row}")
    if receipt_count(conn, result.payload_id, result.payload_partition_month) != 0:
        fail("valid envelope created a receipt")
    if payload_count(conn, original) != 1:
        fail("valid payload was not stored once")
    item = conn.execute(
        """
        SELECT item_index, original, message_kind, msg_key, proof_basis
        FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (result.payload_id, result.payload_partition_month),
    ).fetchone()
    if item != (0, body, "raw_wmbus", None, None):
        fail(f"stored item differs from the envelope bytes: {item}")
    if body == original:
        fail("item bytes were not stored separately from the envelope")
    print("PASS valid envelope stores the payload and waits for evaluation")


def _round_trip(conn, source_id, endpoint_id, device_id):
    received_at = datetime(2026, 11, 21, 8, 30, tzinfo=timezone.utc)
    sent_at = datetime(2026, 11, 21, 8, 29, tzinfo=timezone.utc)
    original = b"\x00envelope\xff"
    first = b"\x00item-a\xff"
    second = b"\xffitem-b\x00"
    stored = Envelope(
        ingest_source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        transport="https",
        server_received_at=received_at,
        original=original,
        items=(
            Item(
                index=0,
                original=first,
                message_kind="vendor_private",
                msg_key="plain-text",
                msg_key_namespace="https",
                identifier_proven=True,
                source_time=SourceTime(tx_instance_id="9f3c51a07be2d410", tx_boot=17, tx_at=sent_at),
                frame=Frame(original=b"\x2a\x44\xff", frame_format="Z", crc_included=False, rssi=-80),
            ),
            Item(
                index=1,
                original=second,
                message_kind="raw_wmbus",
                fragment=Fragment(group_key="group", fragment_index=1, source_message_ref="ref"),
                external_message_id="ext-1",
            ),
        ),
    )
    before = conn.execute(
        """
        SELECT
            (SELECT count(*) FROM ingest_receipts),
            (SELECT count(*) FROM raw_telegrams),
            (SELECT count(*) FROM ingest_message_keys)
        """
    ).fetchone()
    result = accept(stored, conn)
    if not result.awaiting_evaluation or result.receipt_status is not None:
        fail(f"multi-item result is not waiting: {result}")
    loaded = load_envelope(conn, result.payload_id, result.payload_partition_month)
    expected = Envelope(
        ingest_source_id=source_id,
        endpoint_id=endpoint_id,
        device_id=device_id,
        transport="https",
        server_received_at=received_at,
        original=original,
        items=(
            Item(
                index=0,
                original=first,
                message_kind="vendor_private",
                msg_key="plain-text",
                msg_key_namespace="https",
                identifier_proven=True,
                source_time=SourceTime(tx_instance_id="9f3c51a07be2d410", tx_boot=17, tx_at=sent_at),
                frame=Frame(original=b"\x2a\x44\xff", frame_format="Z", crc_included=False, rssi=-80),
            ),
            Item(
                index=1,
                original=second,
                message_kind="raw_wmbus",
                fragment=Fragment(group_key="group", fragment_index=1, source_message_ref="ref"),
                external_message_id="ext-1",
            ),
        ),
    )
    if loaded != expected:
        fail(f"reloaded envelope differs: {loaded}")
    after = conn.execute(
        """
        SELECT
            (SELECT count(*) FROM ingest_receipts),
            (SELECT count(*) FROM raw_telegrams),
            (SELECT count(*) FROM ingest_message_keys)
        """
    ).fetchone()
    if after != before:
        fail(f"reload created rows: {before} -> {after}")
    try:
        accept(
            envelope(source_id, endpoint_id, device_id, b"\x05later", ()),
            Recording(conn, fail_on_receipt=True),
        )
    except RuntimeError:
        pass
    else:
        fail("later receipt failure returned a result")
    again = load_envelope(conn, result.payload_id, result.payload_partition_month)
    if again != expected:
        fail("later evaluation failure changed the stored envelope")
    print("PASS stored items reload in order and survive a later failure")


def _evaluate(conn, source_id, endpoint_id, device_id):
    received_at = datetime(2026, 11, 21, 9, 0, tzinfo=timezone.utc)
    body = b"\x0a-evaluator"
    rx = esp_rx_time()
    frame = esp_frame()
    stored = accept(
        Envelope(
            source_id,
            "https",
            received_at,
            body,
            (
                Item(
                    index=0,
                    original=body,
                    message_kind="raw_wmbus",
                    msg_key="evaluator-key",
                    msg_key_namespace="mqtt",
                    source_time=rx,
                    frame=frame,
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, stored.payload_id, stored.payload_partition_month)
    _evaluate_invalid_item_indexes(conn, stored)
    first = evaluate_item(conn, stored.payload_id, stored.payload_partition_month, 0)
    if (
        first.receipt_status != "accepted"
        or not first.first_delivery
        or first.outcome != "accepted"
        or first.original_receipt_id != first.receipt_id
    ):
        fail(f"first evaluation result is wrong: {first}")
    with psycopg.connect(URL, autocommit=True) as bootstrap:
        current_user = bootstrap.execute("SELECT current_user").fetchone()[0]
        if current_user == "sjv_collector":
            print("SKIP evaluator rejects a non-collector role: test URL is sjv_collector")
        else:
            try:
                evaluate_item(bootstrap, stored.payload_id, stored.payload_partition_month, 0)
            except PermissionError:
                pass
            else:
                fail("evaluator accepted a non-collector role")
    _evaluate_selected_item(conn, source_id, endpoint_id, device_id)
    row = conn.execute(
        """
        SELECT first_received_at, last_received_at, delivery_count, outcome,
               receipt_id, receipt_partition_month, message_kind
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'evaluator-key' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()
    expected = (
        received_at,
        received_at,
        1,
        "accepted",
        first.receipt_id,
        first.receipt_partition_month,
        "telegram",
    )
    if row != expected:
        fail(f"first dedup row is wrong: {row}")

    older = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc),
            body,
            (
                Item(
                    index=0,
                    original=body,
                    message_kind="raw_wmbus",
                    msg_key="evaluator-key",
                    msg_key_namespace="mqtt",
                    source_time=rx,
                    frame=frame,
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, older.payload_id, older.payload_partition_month)
    duplicate = evaluate_item(conn, older.payload_id, older.payload_partition_month, 0)
    if (
        duplicate.receipt_status != "duplicate_delivery"
        or duplicate.first_delivery
        or duplicate.outcome != "accepted"
        or duplicate.original_receipt_id != first.receipt_id
    ):
        fail(f"duplicate evaluation result is wrong: {duplicate}")
    if _ack_projection(first) != _ack_projection(duplicate):
        fail(
            "repeated delivery cannot reconstruct the original ACK result: "
            f"{_ack_projection(first)} != {_ack_projection(duplicate)}"
        )
    row = conn.execute(
        """
        SELECT first_received_at, last_received_at, delivery_count, outcome,
               receipt_id, receipt_partition_month
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'evaluator-key' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()
    if row != (
        received_at,
        received_at,
        2,
        "accepted",
        first.receipt_id,
        first.receipt_partition_month,
    ):
        fail(f"duplicate changed original key state: {row}")
    statuses = conn.execute(
        """
        SELECT status FROM ingest_receipts
        WHERE id IN (%s, %s)
        ORDER BY id
        """,
        (first.receipt_id, duplicate.receipt_id),
    ).fetchall()
    if [status[0] for status in statuses] != ["accepted", "duplicate_delivery"]:
        fail(f"receipt statuses are wrong: {statuses}")
    print("PASS evaluator stores first and duplicate delivery state")

    _evaluate_rollbacks(conn, source_id, endpoint_id, device_id)
    _evaluate_null_history(conn, source_id, endpoint_id, device_id)
    _evaluate_tx1_idempotence(conn, source_id, endpoint_id, device_id)
    _evaluate_repeat_after_duplicate(conn, source_id, endpoint_id, device_id)
    _evaluate_concurrent(conn, source_id, endpoint_id, device_id)
    _evaluate_concurrent_same_tx1(conn, source_id, endpoint_id, device_id)
    _evaluate_advisory_lock_sql(conn)
    _proof_basis_gate(conn, source_id, endpoint_id, device_id)
    _o1_immutable_and_s3(conn, source_id, endpoint_id, device_id)


def _evaluate_invalid_item_indexes(conn, stored):
    before = conn.execute(
        """
        SELECT
            (SELECT count(*) FROM ingest_receipts),
            (SELECT count(*) FROM ingest_message_keys)
        """
    ).fetchone()
    for invalid in (True, False, 1.0, -1, "1", None):
        try:
            evaluate_item(
                conn,
                stored.payload_id,
                stored.payload_partition_month,
                invalid,
            )
        except ValueError:
            pass
        else:
            fail(f"invalid item_index was accepted: {invalid!r}")
    after = conn.execute(
        """
        SELECT
            (SELECT count(*) FROM ingest_receipts),
            (SELECT count(*) FROM ingest_message_keys)
        """
    ).fetchone()
    if after != before:
        fail(f"invalid item_index changed database state: {before} -> {after}")
    print("PASS evaluator rejects invalid item_index before database work")


def _ack_projection(result):
    """The current ACK-relevant result; transport serialization is separate."""

    return (
        result.outcome,
        result.original_receipt_id,
        result.original_receipt_partition_month,
    )


class _FailingConnection:
    def __init__(self, conn, needle):
        self._conn = conn
        self._needle = needle

    @property
    def autocommit(self):
        return self._conn.autocommit

    def execute(self, query, params=None):
        if self._needle in query:
            raise RuntimeError(f"forced failure: {self._needle}")
        if params is None:
            return self._conn.execute(query)
        return self._conn.execute(query, params)

    def transaction(self):
        return self._conn.transaction()


class _MessageKeysProbe:
    """Record any SQL that touches ``ingest_message_keys`` (read or write)."""

    def __init__(self, conn):
        self._conn = conn
        self.touched_message_keys = []

    @property
    def autocommit(self):
        return self._conn.autocommit

    def execute(self, query, params=None):
        if "ingest_message_keys" in query:
            self.touched_message_keys.append(query)
        if params is None:
            return self._conn.execute(query)
        return self._conn.execute(query, params)

    def transaction(self):
        return self._conn.transaction()


def _new_evaluation_payload(
    conn,
    source_id,
    endpoint_id,
    device_id,
    key,
    stamp,
    body,
    *,
    source_time=None,
    frame=None,
    msg_key_namespace="mqtt",
):
    if source_time is None:
        source_time = esp_rx_time()
    if frame is None:
        frame = esp_frame()
    stored = accept(
        Envelope(
            source_id,
            "https",
            stamp,
            body,
            (
                Item(
                    index=0,
                    original=body,
                    message_kind="raw_wmbus",
                    msg_key=key,
                    msg_key_namespace=msg_key_namespace,
                    source_time=source_time,
                    frame=frame,
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, stored.payload_id, stored.payload_partition_month)
    return stored


def _evaluate_rollbacks(conn, source_id, endpoint_id, device_id):
    receipt_payload = _new_evaluation_payload(
        conn, source_id, endpoint_id, device_id, "rollback-receipt",
        datetime(2026, 11, 21, 11, 0, tzinfo=timezone.utc), b"\x0e-receipt",
    )
    try:
        evaluate_item(
            _FailingConnection(conn, "INSERT INTO ingest_receipts"),
            receipt_payload.payload_id,
            receipt_payload.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("receipt failure was not raised")
    if conn.execute(
        """
        SELECT count(*) FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (receipt_payload.payload_id, receipt_payload.payload_partition_month),
    ).fetchone()[0] != 0:
        fail("receipt rollback left a receipt")
    if conn.execute(
        """
        SELECT count(*) FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key = 'rollback-receipt'
        """,
        (source_id,),
    ).fetchone()[0] != 0:
        fail("receipt rollback left a dedup key")

    upsert_payload = _new_evaluation_payload(
        conn, source_id, endpoint_id, device_id, "rollback-upsert",
        datetime(2026, 11, 21, 11, 1, tzinfo=timezone.utc), b"\x0f-upsert",
    )
    try:
        evaluate_item(
            _FailingConnection(conn, "INSERT INTO ingest_message_keys"),
            upsert_payload.payload_id,
            upsert_payload.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("upsert failure was not raised")
    if conn.execute(
        """
        SELECT count(*) FROM ingest_receipts
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (upsert_payload.payload_id, upsert_payload.payload_partition_month),
    ).fetchone()[0] != 0:
        fail("upsert rollback did not remove its receipt")
    print("PASS evaluator rolls back receipt and dedup changes together")


def _evaluate_null_history(conn, source_id, endpoint_id, device_id):
    body = b"\x10-null-same"
    first_payload = _new_evaluation_payload(
        conn, source_id, endpoint_id, device_id, "null-history",
        datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc), body,
    )
    first = evaluate_item(conn, first_payload.payload_id, first_payload.payload_partition_month, 0)
    conn.execute(
        """
        UPDATE ingest_message_keys
        SET last_received_at = NULL, delivery_count = NULL
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'null-history' AND item_index = 0
        """,
        (source_id,),
    )
    second_payload = _new_evaluation_payload(
        conn, source_id, endpoint_id, device_id, "null-history",
        datetime(2026, 11, 21, 12, 1, tzinfo=timezone.utc), body,
    )
    second = evaluate_item(conn, second_payload.payload_id, second_payload.payload_partition_month, 0)
    row = conn.execute(
        """
        SELECT first_received_at, last_received_at, delivery_count, receipt_id
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'null-history' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()
    if row != (
        datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc),
        datetime(2026, 11, 21, 12, 1, tzinfo=timezone.utc),
        2,
        first.receipt_id,
    ):
        fail(f"NULL historical fields were not handled safely: {row}")
    if second.receipt_status != "duplicate_delivery":
        fail(f"NULL historical key did not produce a duplicate receipt: {second}")
    print("PASS evaluator handles NULL historical dedup fields conservatively")


def _receipt_count_for_item(conn, payload_id, payload_partition_month, item_index):
    return conn.execute(
        """
        SELECT count(*) FROM ingest_receipts
        WHERE payload_id = %s
          AND payload_partition_month = %s
          AND item_index = %s
        """,
        (payload_id, payload_partition_month, item_index),
    ).fetchone()[0]


def _evaluate_tx1_idempotence(conn, source_id, endpoint_id, device_id):
    keyed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        "tx1-idempotent",
        datetime(2026, 11, 22, 8, 0, tzinfo=timezone.utc),
        b"\x20-tx1-keyed",
    )
    first = evaluate_item(conn, keyed.payload_id, keyed.payload_partition_month, 0)
    second = evaluate_item(conn, keyed.payload_id, keyed.payload_partition_month, 0)
    if second != first:
        fail(f"repeated keyed TX1 evaluate changed result: {first} -> {second}")
    if _receipt_count_for_item(
        conn, keyed.payload_id, keyed.payload_partition_month, 0
    ) != 1:
        fail("repeated keyed TX1 evaluate created another receipt")
    keyed_count = conn.execute(
        """
        SELECT delivery_count FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'tx1-idempotent' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()[0]
    if keyed_count != 1:
        fail(f"repeated keyed TX1 evaluate changed delivery_count: {keyed_count}")

    unkeyed = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 22, 8, 5, tzinfo=timezone.utc),
            b"\x21-tx1-unkeyed",
            (Item(index=0, original=b"\x21-tx1-unkeyed", message_kind="raw_wmbus"),),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    first_unkeyed = evaluate_item(
        conn, unkeyed.payload_id, unkeyed.payload_partition_month, 0
    )
    second_unkeyed = evaluate_item(
        conn, unkeyed.payload_id, unkeyed.payload_partition_month, 0
    )
    if second_unkeyed != first_unkeyed:
        fail(
            "repeated unkeyed TX1 evaluate changed result: "
            f"{first_unkeyed} -> {second_unkeyed}"
        )
    if _receipt_count_for_item(
        conn, unkeyed.payload_id, unkeyed.payload_partition_month, 0
    ) != 1:
        fail("repeated unkeyed TX1 evaluate created another receipt")
    print("PASS evaluator is idempotent for the same TX1 item")


def _evaluate_repeat_after_duplicate(conn, source_id, endpoint_id, device_id):
    key = "tx1-after-duplicate"
    body = b"\x22-payload-same"
    payload_a = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        key,
        datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc),
        body,
    )
    result_a = evaluate_item(conn, payload_a.payload_id, payload_a.payload_partition_month, 0)
    payload_b = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        key,
        datetime(2026, 11, 22, 9, 1, tzinfo=timezone.utc),
        body,
    )
    result_b = evaluate_item(conn, payload_b.payload_id, payload_b.payload_partition_month, 0)
    if (
        result_b.receipt_status != "duplicate_delivery"
        or result_b.first_delivery
        or result_b.outcome != result_a.outcome
        or result_b.original_receipt_id != result_a.receipt_id
        or result_b.receipt_id == result_a.receipt_id
    ):
        fail(f"payload B duplicate result is wrong: {result_b}")
    before = conn.execute(
        """
        SELECT delivery_count FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key),
    ).fetchone()[0]
    repeated_b = evaluate_item(
        conn, payload_b.payload_id, payload_b.payload_partition_month, 0
    )
    if repeated_b != result_b:
        fail(f"repeated evaluate of payload B changed result: {result_b} -> {repeated_b}")
    if _receipt_count_for_item(
        conn, payload_b.payload_id, payload_b.payload_partition_month, 0
    ) != 1:
        fail("repeated evaluate of payload B created another receipt")
    after = conn.execute(
        """
        SELECT delivery_count FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key),
    ).fetchone()[0]
    if after != before or after != 2:
        fail(f"repeated evaluate of payload B changed delivery_count: {before} -> {after}")
    print("PASS repeated evaluate of duplicate_delivery TX1 item returns the same result")


def _evaluate_selected_item(conn, source_id, endpoint_id, device_id):
    first_body = b"\x14-invalid-other-item"
    selected_body = b"\x15-selected-item"
    stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 21, 12, 30, tzinfo=timezone.utc),
            b"\x16-selected-envelope",
            (
                Item(index=0, original=first_body, message_kind="not-a-kind"),
                Item(
                    index=1,
                    original=selected_body,
                    message_kind="raw_wmbus",
                    msg_key="selected-index",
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
    mark_esp_queue_v1(conn, stored.payload_id, stored.payload_partition_month, (1,))
    result = evaluate_item(conn, stored.payload_id, stored.payload_partition_month, 1)
    if result.receipt_status != "accepted" or not result.first_delivery:
        fail(f"selected valid item was affected by another item: {result}")
    receipt = conn.execute(
        """
        SELECT item_index, status FROM ingest_receipts
        WHERE id = %s AND partition_month = %s
        """,
        (result.receipt_id, result.receipt_partition_month),
    ).fetchone()
    if receipt != (1, "accepted"):
        fail(f"original item index was not preserved in receipt: {receipt}")
    key = conn.execute(
        """
        SELECT item_index FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'selected-index'
        """,
        (source_id,),
    ).fetchone()
    if key != (0,):
        fail(f"esp_queue_v1 R20 item_index must be 0, got: {key}")
    print("PASS evaluator validates only the selected item and preserves its index")


class _BarrierConnection:
    def __init__(self, conn, barrier, wait_needle="INSERT INTO ingest_message_keys"):
        self._conn = conn
        self._barrier = barrier
        self._wait_needle = wait_needle

    @property
    def autocommit(self):
        return self._conn.autocommit

    def execute(self, query, params=None):
        if self._wait_needle in query:
            self._barrier.wait(timeout=10)
        if params is None:
            return self._conn.execute(query)
        return self._conn.execute(query, params)

    def transaction(self):
        return self._conn.transaction()


def _evaluate_concurrent(conn, source_id, endpoint_id, device_id):
    body = b"\x0c-concurrent-same"
    rx = esp_rx_time()
    frame = esp_frame()
    payloads = []
    for _ in range(2):
        result = accept(
            Envelope(
                source_id,
                "https",
                datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc),
                body,
                (
                    Item(
                        index=0,
                        original=body,
                        message_kind="raw_wmbus",
                        msg_key="concurrent-key",
                        msg_key_namespace="mqtt",
                        source_time=rx,
                        frame=frame,
                    ),
                ),
                endpoint_id=endpoint_id,
                device_id=device_id,
            ),
            conn,
        )
        mark_esp_queue_v1(conn, result.payload_id, result.payload_partition_month)
        payloads.append((result.payload_id, result.payload_partition_month))

    barrier = threading.Barrier(2)
    results = []
    errors = []

    def run(payload):
        try:
            with psycopg.connect(URL, autocommit=True) as other:
                other_user = other.execute("SELECT current_user").fetchone()[0]
                other.execute("SET ROLE sjv_collector")
                if other.execute("SELECT current_user").fetchone()[0] != "sjv_collector":
                    raise AssertionError(f"concurrent connection role is {other_user}")
                results.append(evaluate_item(_BarrierConnection(other, barrier), *payload, 0))
                other.execute("RESET ROLE")
        except Exception as exc:  # pragma: no cover - reported by the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(payload,)) for payload in payloads]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    if errors or len(results) != 2 or any(thread.is_alive() for thread in threads):
        fail(f"concurrent evaluation failed: {errors}, results={results}")
    row = conn.execute(
        """
        SELECT delivery_count, first_received_at, last_received_at
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'concurrent-key' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()
    if row != (2, datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc),
               datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)):
        fail(f"concurrent upsert lost an update: {row}")
    if sum(result.first_delivery for result in results) != 1:
        fail(f"concurrent first-delivery count is wrong: {results}")
    if sum(not result.first_delivery for result in results) != 1:
        fail(f"concurrent duplicate-delivery count is wrong: {results}")
    first = next(result for result in results if result.first_delivery)
    duplicate = next(result for result in results if not result.first_delivery)
    if first.receipt_status != "accepted" or duplicate.receipt_status != "duplicate_delivery":
        fail(f"concurrent receipt statuses are wrong: {results}")
    if {result.outcome for result in results} != {"accepted"}:
        fail(f"concurrent outcomes differ: {results}")
    if (
        first.original_receipt_id != first.receipt_id
        or first.original_receipt_partition_month != first.receipt_partition_month
    ):
        fail(f"first concurrent result does not reference itself: {first}")
    if (
        duplicate.original_receipt_id != first.receipt_id
        or duplicate.original_receipt_partition_month != first.receipt_partition_month
    ):
        fail(f"duplicate concurrent result does not reference the first receipt: {duplicate}")
    if len({result.receipt_id for result in results}) != 2:
        fail(f"concurrent deliveries did not get separate receipts: {results}")
    key = conn.execute(
        """
        SELECT receipt_id, receipt_partition_month
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'concurrent-key' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()
    if key != (first.original_receipt_id, first.original_receipt_partition_month):
        fail(f"dedup key does not point to the first concurrent receipt: {key}")
    if key != (first.receipt_id, first.receipt_partition_month):
        fail(f"first concurrent receipt reference is wrong: {key}")
    print("PASS concurrent evaluator upserts serialize without lost delivery")
    _evaluate_concurrent_duplicates(conn, source_id, endpoint_id, device_id)


def _evaluate_concurrent_duplicates(conn, source_id, endpoint_id, device_id):
    key = "concurrent-duplicate"
    body = b"\x12-seed"
    seed = _new_evaluation_payload(
        conn, source_id, endpoint_id, device_id, key,
        datetime(2026, 11, 21, 10, 30, tzinfo=timezone.utc), body,
    )
    original = evaluate_item(conn, seed.payload_id, seed.payload_partition_month, 0)
    deliveries = []
    timestamps = (
        datetime(2026, 11, 21, 10, 29, tzinfo=timezone.utc),
        datetime(2026, 11, 21, 10, 31, tzinfo=timezone.utc),
        datetime(2026, 11, 21, 10, 30, 30, tzinfo=timezone.utc),
    )
    for stamp in timestamps:
        payload = _new_evaluation_payload(
            conn, source_id, endpoint_id, device_id, key, stamp, body,
        )
        deliveries.append((payload.payload_id, payload.payload_partition_month))

    barrier = threading.Barrier(len(deliveries))
    results = []
    errors = []

    def run(payload):
        try:
            with psycopg.connect(URL, autocommit=True) as other:
                other_user = other.execute("SELECT current_user").fetchone()[0]
                other.execute("SET ROLE sjv_collector")
                if other.execute("SELECT current_user").fetchone()[0] != "sjv_collector":
                    raise AssertionError(f"duplicate connection role is {other_user}")
                results.append(evaluate_item(_BarrierConnection(other, barrier), *payload, 0))
                other.execute("RESET ROLE")
        except Exception as exc:  # pragma: no cover - reported by the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(payload,)) for payload in deliveries]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    if errors or len(results) != len(deliveries) or any(thread.is_alive() for thread in threads):
        fail(f"concurrent duplicate evaluation failed: {errors}, results={results}")
    if any(result.first_delivery for result in results):
        fail(f"concurrent duplicate was reported as first delivery: {results}")
    if any(result.receipt_status != "duplicate_delivery" for result in results):
        fail(f"concurrent duplicate receipt status is wrong: {results}")
    if any(result.outcome != original.outcome for result in results):
        fail(f"concurrent duplicate outcome changed: {results}")
    if any(result.original_receipt_id != original.receipt_id for result in results):
        fail(f"concurrent duplicate receipt reference changed: {results}")
    row = conn.execute(
        """
        SELECT delivery_count, last_received_at, receipt_id, receipt_partition_month,
               outcome
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key),
    ).fetchone()
    if row != (
        4,
        max(timestamps),
        original.receipt_id,
        original.receipt_partition_month,
        original.outcome,
    ):
        fail(f"concurrent duplicate update is wrong: {row}")
    receipt_ids = {result.receipt_id for result in results}
    if len(receipt_ids) != len(deliveries):
        fail(f"concurrent duplicate receipts were merged: {results}")
    print("PASS concurrent duplicate deliveries preserve outcome and count")


def _run_concurrent_evaluate(payloads, wait_needle, item_indexes=None):
    if item_indexes is None:
        item_indexes = (0,) * len(payloads)
    barrier = threading.Barrier(len(payloads))
    results = []
    errors = []

    def run(payload, item_index):
        try:
            with psycopg.connect(URL, autocommit=True) as other:
                other.execute("SET ROLE sjv_collector")
                if other.execute("SELECT current_user").fetchone()[0] != "sjv_collector":
                    raise AssertionError("concurrent connection is not sjv_collector")
                wrapped = _BarrierConnection(other, barrier, wait_needle=wait_needle)
                results.append(evaluate_item(wrapped, *payload, item_index))
                other.execute("RESET ROLE")
        except Exception as exc:  # pragma: no cover - reported by the test
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(payload, item_index))
        for payload, item_index in zip(payloads, item_indexes)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    if errors or len(results) != len(payloads) or any(thread.is_alive() for thread in threads):
        fail(f"concurrent TX1 evaluation failed: {errors}, results={results}")
    return results


def _evaluate_concurrent_same_tx1(conn, source_id, endpoint_id, device_id):
    keyed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        "tx1-concurrent-key",
        datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc),
        b"\x24-tx1-concurrent-keyed",
    )
    keyed_payload = (keyed.payload_id, keyed.payload_partition_month)
    keyed_results = _run_concurrent_evaluate(
        (keyed_payload, keyed_payload),
        wait_needle="pg_advisory_xact_lock",
    )
    if len({result.receipt_id for result in keyed_results}) != 1:
        fail(f"concurrent keyed TX1 created multiple receipts: {keyed_results}")
    if _receipt_count_for_item(conn, *keyed_payload, 0) != 1:
        fail("concurrent keyed TX1 left more than one receipt")
    if keyed_results[0] != keyed_results[1]:
        fail(f"concurrent keyed TX1 results differ: {keyed_results}")
    keyed_count = conn.execute(
        """
        SELECT delivery_count FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = 'tx1-concurrent-key' AND item_index = 0
        """,
        (source_id,),
    ).fetchone()[0]
    if keyed_count != 1:
        fail(f"concurrent keyed TX1 changed delivery_count: {keyed_count}")

    unkeyed = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 22, 10, 5, tzinfo=timezone.utc),
            b"\x25-tx1-concurrent-unkeyed",
            (
                Item(
                    index=0,
                    original=b"\x25-tx1-concurrent-unkeyed",
                    message_kind="raw_wmbus",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    unkeyed_payload = (unkeyed.payload_id, unkeyed.payload_partition_month)
    unkeyed_results = _run_concurrent_evaluate(
        (unkeyed_payload, unkeyed_payload),
        wait_needle="pg_advisory_xact_lock",
    )
    if len({result.receipt_id for result in unkeyed_results}) != 1:
        fail(f"concurrent unkeyed TX1 created multiple receipts: {unkeyed_results}")
    if _receipt_count_for_item(conn, *unkeyed_payload, 0) != 1:
        fail("concurrent unkeyed TX1 left more than one receipt")

    multi = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 22, 10, 10, tzinfo=timezone.utc),
            b"\x26-tx1-parallel-items",
            (
                Item(
                    index=0,
                    original=b"\x26-item-0",
                    message_kind="raw_wmbus",
                    msg_key="tx1-parallel-0",
                    msg_key_namespace="https",
                ),
                Item(
                    index=1,
                    original=b"\x26-item-1",
                    message_kind="raw_wmbus",
                    msg_key="tx1-parallel-1",
                    msg_key_namespace="https",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    multi_payload = (multi.payload_id, multi.payload_partition_month)
    parallel = _run_concurrent_evaluate(
        (multi_payload, multi_payload),
        wait_needle="pg_advisory_xact_lock",
        item_indexes=(0, 1),
    )
    if {result.item_index for result in parallel} != {0, 1}:
        fail(f"parallel item indexes were not both evaluated: {parallel}")
    if len({result.receipt_id for result in parallel}) != 2:
        fail(f"parallel item indexes did not get separate receipts: {parallel}")
    print("PASS concurrent evaluators serialize the same TX1 item and keep indexes parallel")


def _evaluate_advisory_lock_sql(conn):
    params = {
        "payload_id": 1,
        "payload_partition_month": datetime(2026, 11, 1, tzinfo=timezone.utc).date(),
        "item_index": 0,
    }
    key = conn.execute(
        """
        SELECT decode(
          substr(
            md5(
              'sjv.evaluate_item.v1|'
              || %(payload_id)s::text || '|'
              || to_char(%(payload_partition_month)s::date, 'YYYY-MM-DD') || '|'
              || %(item_index)s::text
            ),
            1,
            16
          ),
          'hex'
        )::bigint
        """,
        params,
    ).fetchone()[0]
    if not isinstance(key, int):
        fail(f"advisory lock key is not bigint-compatible: {key!r}")
    with conn.transaction():
        conn.execute(_ADVISORY_LOCK_SQL, params)
        again = conn.execute(
            """
            SELECT decode(
              substr(
                md5(
                  'sjv.evaluate_item.v1|'
                  || %(payload_id)s::text || '|'
                  || to_char(%(payload_partition_month)s::date, 'YYYY-MM-DD') || '|'
                  || %(item_index)s::text
                ),
                1,
                16
              ),
              'hex'
            )::bigint
            """,
            params,
        ).fetchone()[0]
        if again != key:
            fail(f"advisory lock key is not stable: {key} -> {again}")
    print("PASS evaluate_item advisory lock SQL converts md5 to bigint on PostgreSQL")


def _key_row(conn, source_id, namespace, key):
    return conn.execute(
        """
        SELECT delivery_count, outcome, receipt_id, item_index
        FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = %s
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, namespace, key),
    ).fetchone()


def _proof_basis_gate(conn, source_id, endpoint_id, device_id):
    # esp_queue_v1 + new key → R20 with item_index 0
    proved = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        "gate-esp-new",
        datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc),
        b"\x30-esp-new",
    )
    proved_result = evaluate_item(
        conn, proved.payload_id, proved.payload_partition_month, 0
    )
    if proved_result.receipt_status != "accepted" or not proved_result.first_delivery:
        fail(f"esp_queue_v1 new key result wrong: {proved_result}")
    if _key_row(conn, source_id, "mqtt", "gate-esp-new") != (
        1,
        "accepted",
        proved_result.receipt_id,
        0,
    ):
        fail("esp_queue_v1 new key did not create R20 item_index=0")
    print("PASS esp_queue_v1 opens R20 for a new mqtt key")

    # NULL + non-empty msg_key → receipt, no R20
    null_key = "gate-null-key"
    keys_before = conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (null_key,),
    ).fetchone()[0]
    null_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 23, 8, 5, tzinfo=timezone.utc),
            b"\x31-null-key",
            (
                Item(
                    index=0,
                    original=b"\x31-null-key",
                    message_kind="raw_wmbus",
                    msg_key=null_key,
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    null_result = evaluate_item(
        conn, null_stored.payload_id, null_stored.payload_partition_month, 0
    )
    if null_result.receipt_status != "accepted" or not null_result.first_delivery:
        fail(f"NULL basis result wrong: {null_result}")
    if null_result.receipt_status == "duplicate_delivery":
        fail("NULL basis must not be duplicate_delivery")
    keys_after = conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (null_key,),
    ).fetchone()[0]
    if keys_after != keys_before:
        fail("NULL basis opened or changed R20")
    print("PASS NULL proof_basis with msg_key creates receipt without R20")

    # NULL + existing R20 → own receipt, R20 untouched, not duplicate_delivery
    shared = "gate-shared-key"
    seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        shared,
        datetime(2026, 11, 23, 8, 10, tzinfo=timezone.utc),
        b"\x32-seed-proven",
    )
    seed_result = evaluate_item(conn, seed.payload_id, seed.payload_partition_month, 0)
    seed_row = _key_row(conn, source_id, "mqtt", shared)
    null_clash = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 23, 8, 11, tzinfo=timezone.utc),
            b"\x33-null-clash",
            (
                Item(
                    index=0,
                    original=b"\x33-null-clash",
                    message_kind="raw_wmbus",
                    msg_key=shared,
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    clash_result = evaluate_item(
        conn, null_clash.payload_id, null_clash.payload_partition_month, 0
    )
    if clash_result.receipt_status == "duplicate_delivery":
        fail(f"NULL with existing R20 became duplicate_delivery: {clash_result}")
    if clash_result.receipt_status != "accepted" or not clash_result.first_delivery:
        fail(f"NULL with existing R20 should be first_delivery accepted: {clash_result}")
    if clash_result.receipt_id == seed_result.receipt_id:
        fail("NULL clash reused proven receipt id")
    if _key_row(conn, source_id, "mqtt", shared) != seed_row:
        fail("NULL clash mutated existing R20")
    print("PASS NULL with existing R20 keeps its own receipt and leaves R20 alone")

    # repeated NULL evaluate → short-circuit, still no R20 for this key-only path
    again = evaluate_item(
        conn, null_stored.payload_id, null_stored.payload_partition_month, 0
    )
    if again != null_result:
        fail(f"repeated NULL evaluate changed result: {null_result} -> {again}")
    if _receipt_count_for_item(
        conn, null_stored.payload_id, null_stored.payload_partition_month, 0
    ) != 1:
        fail("repeated NULL evaluate created another receipt")
    if conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (null_key,),
    ).fetchone()[0] != keys_before:
        fail("repeated NULL evaluate created R20")
    print("PASS repeated NULL evaluate short-circuits without R20")

    # R20 item_index = 0 while TX1 item.index = 2
    batch = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 23, 8, 20, tzinfo=timezone.utc),
            b"\x34-batch",
            (
                Item(index=0, original=b"\x34-a", message_kind="raw_wmbus"),
                Item(index=1, original=b"\x34-b", message_kind="raw_wmbus"),
                Item(
                    index=2,
                    original=b"\x34-c",
                    message_kind="raw_wmbus",
                    msg_key="gate-batch-2",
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
    mark_esp_queue_v1(conn, batch.payload_id, batch.payload_partition_month, (2,))
    batch_result = evaluate_item(conn, batch.payload_id, batch.payload_partition_month, 2)
    receipt = conn.execute(
        """
        SELECT item_index, status FROM ingest_receipts
        WHERE id = %s AND partition_month = %s
        """,
        (batch_result.receipt_id, batch_result.receipt_partition_month),
    ).fetchone()
    if receipt != (2, "accepted"):
        fail(f"receipt TX1 index not preserved: {receipt}")
    if _key_row(conn, source_id, "mqtt", "gate-batch-2") != (
        1,
        "accepted",
        batch_result.receipt_id,
        0,
    ):
        fail("R20 item_index was not 0 for TX1 index 2")
    print("PASS esp_queue_v1 R20 uses item_index 0 when TX1 index is 2")

    # invalid namespace even with esp_queue_v1 → no R20
    bad_ns = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 23, 8, 25, tzinfo=timezone.utc),
            b"\x35-bad-ns",
            (
                Item(
                    index=0,
                    original=b"\x35-bad-ns",
                    message_kind="raw_wmbus",
                    msg_key="gate-bad-ns",
                    msg_key_namespace="https",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, bad_ns.payload_id, bad_ns.payload_partition_month)
    before_bad = conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = 'gate-bad-ns'"
    ).fetchone()[0]
    bad_result = evaluate_item(conn, bad_ns.payload_id, bad_ns.payload_partition_month, 0)
    if bad_result.receipt_status != "accepted" or not bad_result.first_delivery:
        fail(f"invalid namespace result wrong: {bad_result}")
    if conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = 'gate-bad-ns'"
    ).fetchone()[0] != before_bad:
        fail("esp_queue_v1 with non-mqtt namespace opened R20")
    print("PASS esp_queue_v1 with non-mqtt namespace does not open R20")

    # unknown proof_basis → own receipt, no R20 create/read/write; existing R20 untouched
    unknown_key = "gate-unknown-basis"
    unknown_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        unknown_key,
        datetime(2026, 11, 23, 8, 35, tzinfo=timezone.utc),
        b"\x37-unknown-seed",
    )
    unknown_seed_result = evaluate_item(
        conn, unknown_seed.payload_id, unknown_seed.payload_partition_month, 0
    )
    unknown_seed_row = _key_row(conn, source_id, "mqtt", unknown_key)
    if unknown_seed_row is None:
        fail("unknown-basis fixture failed to seed R20")
    unknown_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 23, 8, 36, tzinfo=timezone.utc),
            b"\x38-unknown-basis",
            (
                Item(
                    index=0,
                    original=b"\x38-unknown-basis",
                    message_kind="raw_wmbus",
                    msg_key=unknown_key,
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    set_proof_basis(
        conn,
        unknown_stored.payload_id,
        unknown_stored.payload_partition_month,
        "legacy_or_unknown",
    )
    stored_basis = conn.execute(
        """
        SELECT proof_basis FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (unknown_stored.payload_id, unknown_stored.payload_partition_month),
    ).fetchone()[0]
    if stored_basis != "legacy_or_unknown":
        fail(f"unknown proof_basis was not stored: {stored_basis!r}")
    probe = _MessageKeysProbe(conn)
    unknown_result = evaluate_item(
        probe, unknown_stored.payload_id, unknown_stored.payload_partition_month, 0
    )
    if probe.touched_message_keys:
        fail(
            "unknown proof_basis touched ingest_message_keys: "
            f"{probe.touched_message_keys}"
        )
    if unknown_result.receipt_status != "accepted" or not unknown_result.first_delivery:
        fail(f"unknown proof_basis result wrong: {unknown_result}")
    if unknown_result.receipt_status == "duplicate_delivery":
        fail("unknown proof_basis must not be duplicate_delivery")
    if unknown_result.receipt_id == unknown_seed_result.receipt_id:
        fail("unknown proof_basis reused proven receipt id")
    if _key_row(conn, source_id, "mqtt", unknown_key) != unknown_seed_row:
        fail("unknown proof_basis mutated existing R20")
    if _receipt_count_for_item(
        conn, unknown_stored.payload_id, unknown_stored.payload_partition_month, 0
    ) != 1:
        fail("unknown proof_basis did not leave exactly one receipt")
    again_probe = _MessageKeysProbe(conn)
    unknown_again = evaluate_item(
        again_probe,
        unknown_stored.payload_id,
        unknown_stored.payload_partition_month,
        0,
    )
    if again_probe.touched_message_keys:
        fail(
            "unknown proof_basis short-circuit touched ingest_message_keys: "
            f"{again_probe.touched_message_keys}"
        )
    if unknown_again != unknown_result:
        fail(
            "repeated unknown proof_basis evaluate changed result: "
            f"{unknown_result} -> {unknown_again}"
        )
    if _key_row(conn, source_id, "mqtt", unknown_key) != unknown_seed_row:
        fail("repeated unknown proof_basis evaluate mutated R20")
    print("PASS unknown proof_basis creates own receipt without touching R20")

    # partial TX2 rollback (fail on R20 insert) then recover → final R20+receipt
    rollback_payload = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        "gate-tx2-rollback",
        datetime(2026, 11, 23, 8, 30, tzinfo=timezone.utc),
        b"\x36-tx2-rollback",
    )
    try:
        evaluate_item(
            _FailingConnection(conn, "INSERT INTO ingest_message_keys"),
            rollback_payload.payload_id,
            rollback_payload.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("forced R20 failure was not raised")
    if _receipt_count_for_item(
        conn, rollback_payload.payload_id, rollback_payload.payload_partition_month, 0
    ) != 0:
        fail("partial TX2 left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", "gate-tx2-rollback") is not None:
        fail("partial TX2 left an R20 row after rollback")
    recovered = evaluate_item(
        conn,
        rollback_payload.payload_id,
        rollback_payload.payload_partition_month,
        0,
    )
    if recovered.receipt_status != "accepted" or not recovered.first_delivery:
        fail(f"recovery after TX2 rollback wrong: {recovered}")
    if _key_row(conn, source_id, "mqtt", "gate-tx2-rollback") != (
        1,
        "accepted",
        recovered.receipt_id,
        0,
    ):
        fail("recovery after TX2 rollback did not create R20")
    print("PASS TX2 rollback then re-evaluate recovers receipt and R20 together")


def _o1_immutable_and_s3(conn, source_id, endpoint_id, device_id):
    """O1: immutable hash compare, S3 in-envelope duplicates, abort on missing original."""

    # 1–4: first R20, same content → duplicate_delivery, +1 count, outcome unchanged
    key = "o1-dup"
    body = b"\x40-o1-same"
    first_payload = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        key,
        datetime(2026, 11, 24, 8, 0, tzinfo=timezone.utc),
        body,
    )
    first = evaluate_item(conn, first_payload.payload_id, first_payload.payload_partition_month, 0)
    if first.receipt_status != "accepted" or not first.first_delivery:
        fail(f"O1 first result wrong: {first}")
    if _key_row(conn, source_id, "mqtt", key) != (1, "accepted", first.receipt_id, 0):
        fail("O1 first did not create R20")
    print("PASS O1 first esp_queue_v1 item creates R20")

    second_payload = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        key,
        datetime(2026, 11, 24, 8, 1, tzinfo=timezone.utc),
        body,
    )
    second = evaluate_item(
        conn, second_payload.payload_id, second_payload.payload_partition_month, 0
    )
    if (
        second.receipt_status != "duplicate_delivery"
        or second.first_delivery
        or second.outcome != "accepted"
        or second.original_receipt_id != first.receipt_id
    ):
        fail(f"O1 same-content duplicate wrong: {second}")
    if _key_row(conn, source_id, "mqtt", key) != (2, "accepted", first.receipt_id, 0):
        fail("O1 same-content did not bump delivery_count by 1 / keep outcome")
    print("PASS O1 same immutable content → duplicate_delivery, +1 count, outcome kept")

    # 5,7,8: changed original → content_mismatch, R20 untouched
    mismatch_payload = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        key,
        datetime(2026, 11, 24, 8, 2, tzinfo=timezone.utc),
        b"\x41-o1-changed-original",
    )
    before_mismatch = _key_row(conn, source_id, "mqtt", key)
    mismatch = evaluate_item(
        conn, mismatch_payload.payload_id, mismatch_payload.payload_partition_month, 0
    )
    if (
        mismatch.receipt_status != "content_mismatch"
        or mismatch.first_delivery
        or mismatch.outcome != "accepted"
        or mismatch.original_receipt_id != first.receipt_id
    ):
        fail(f"O1 original mismatch wrong: {mismatch}")
    if _key_row(conn, source_id, "mqtt", key) != before_mismatch:
        fail("O1 content_mismatch mutated R20")
    outcome_in_keys = conn.execute(
        """
        SELECT outcome FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, key),
    ).fetchone()[0]
    if outcome_in_keys != "accepted":
        fail(f"O1 content_mismatch wrote outcome: {outcome_in_keys}")
    print("PASS O1 changed original → content_mismatch without R20 change")

    # 6: each other immutable field change → content_mismatch
    field_key = "o1-fields"
    base_body = b"\x42-o1-fields"
    base_rx = esp_rx_time()
    base_frame = esp_frame()
    seed_fields = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        field_key,
        datetime(2026, 11, 24, 8, 10, tzinfo=timezone.utc),
        base_body,
        source_time=base_rx,
        frame=base_frame,
    )
    seed_result = evaluate_item(
        conn, seed_fields.payload_id, seed_fields.payload_partition_month, 0
    )
    seed_row = _key_row(conn, source_id, "mqtt", field_key)
    variants = (
        ("frame.original", esp_rx_time(), esp_frame(original=b"\x99\x88")),
        ("frame_format", esp_rx_time(), esp_frame(frame_format="B")),
        ("crc_included", esp_rx_time(), esp_frame(crc_included=False)),
        ("rssi", esp_rx_time(), esp_frame(rssi=-40)),
        (
            "rx_instance_id",
            esp_rx_time(rx_instance_id="abcdef0123456789"),
            esp_frame(),
        ),
        ("rx_boot", esp_rx_time(rx_boot=99), esp_frame()),
        ("rx_uptime_ms", esp_rx_time(rx_uptime_ms=1), esp_frame()),
        (
            "device_rx_unix_ms",
            esp_rx_time(device_rx_unix_ms=1_800_000_000_000),
            esp_frame(),
        ),
    )
    for label, source_time, frame in variants:
        stamp = datetime(2026, 11, 24, 8, 11, tzinfo=timezone.utc)
        variant = _new_evaluation_payload(
            conn,
            source_id,
            endpoint_id,
            device_id,
            field_key,
            stamp,
            base_body,
            source_time=source_time,
            frame=frame,
        )
        result = evaluate_item(
            conn, variant.payload_id, variant.payload_partition_month, 0
        )
        if result.receipt_status != "content_mismatch":
            fail(f"O1 field {label} did not content_mismatch: {result}")
        if _key_row(conn, source_id, "mqtt", field_key) != seed_row:
            fail(f"O1 field {label} mutated R20")
        if result.outcome != seed_result.outcome:
            fail(f"O1 field {label} changed outcome projection: {result}")
    print("PASS O1 each other immutable field change → content_mismatch")

    # 9: missing original receipt → TX2 rollback
    miss_receipt_key = "o1-miss-receipt"
    miss_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        miss_receipt_key,
        datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        b"\x43-miss-receipt",
    )
    miss_first = evaluate_item(
        conn, miss_seed.payload_id, miss_seed.payload_partition_month, 0
    )
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = NULL, receipt_partition_month = NULL
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, miss_receipt_key),
    )
    orphan = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        miss_receipt_key,
        datetime(2026, 11, 24, 9, 1, tzinfo=timezone.utc),
        b"\x43-miss-receipt",
    )
    try:
        evaluate_item(conn, orphan.payload_id, orphan.payload_partition_month, 0)
    except LookupError:
        pass
    else:
        fail("missing original receipt did not abort TX2")
    if _receipt_count_for_item(conn, orphan.payload_id, orphan.payload_partition_month, 0) != 0:
        fail("missing original receipt left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", miss_receipt_key) != (1, "accepted", None, 0):
        fail("missing original receipt mutated R20 delivery_count")
    # restore pointer and finish the aborted delivery so later recovery is clean
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (
            miss_first.receipt_id,
            miss_first.receipt_partition_month,
            source_id,
            miss_receipt_key,
        ),
    )
    orphan_done = evaluate_item(
        conn, orphan.payload_id, orphan.payload_partition_month, 0
    )
    if orphan_done.receipt_status != "duplicate_delivery":
        fail(f"miss-receipt cleanup evaluate wrong: {orphan_done}")
    print("PASS O1 missing original receipt rolls back TX2")

    # 10: missing original payload item → TX2 rollback
    miss_item_key = "o1-miss-item"
    miss_item_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        miss_item_key,
        datetime(2026, 11, 24, 9, 10, tzinfo=timezone.utc),
        b"\x44-miss-item",
    )
    miss_item_first = evaluate_item(
        conn, miss_item_seed.payload_id, miss_item_seed.payload_partition_month, 0
    )
    bootstrap_sql(
        conn,
        """
        DELETE FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (miss_item_seed.payload_id, miss_item_seed.payload_partition_month),
    )
    miss_item_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        miss_item_key,
        datetime(2026, 11, 24, 9, 11, tzinfo=timezone.utc),
        b"\x44-miss-item",
    )
    try:
        evaluate_item(
            conn, miss_item_next.payload_id, miss_item_next.payload_partition_month, 0
        )
    except LookupError:
        pass
    else:
        fail("missing original payload item did not abort TX2")
    if _receipt_count_for_item(
        conn, miss_item_next.payload_id, miss_item_next.payload_partition_month, 0
    ) != 0:
        fail("missing original payload item left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", miss_item_key) != (
        1,
        "accepted",
        miss_item_first.receipt_id,
        0,
    ):
        fail("missing original payload item mutated R20")
    # Restore deleted original item and finish aborted delivery for later recovery.
    rx = esp_rx_time()
    frame = esp_frame()
    bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, msg_key, msg_key_namespace, proof_basis,
            identifier_proven,
            rx_instance_id, rx_boot, rx_uptime_ms, device_rx_unix_ms,
            frame_original, frame_format, crc_included, rssi
        ) VALUES (
            %s, %s, %s, 0,
            %s, 'raw_wmbus', %s, 'mqtt', 'esp_queue_v1',
            false,
            %s, %s, %s, %s,
            %s, %s, %s, %s
        )
        """,
        (
            miss_item_seed.payload_partition_month,
            miss_item_seed.payload_id,
            miss_item_seed.payload_partition_month,
            b"\x44-miss-item",
            miss_item_key,
            rx.rx_instance_id,
            rx.rx_boot,
            rx.rx_uptime_ms,
            rx.device_rx_unix_ms,
            frame.original,
            frame.frame_format,
            frame.crc_included,
            frame.rssi,
        ),
    )
    miss_item_done = evaluate_item(
        conn, miss_item_next.payload_id, miss_item_next.payload_partition_month, 0
    )
    if miss_item_done.receipt_status != "duplicate_delivery":
        fail(f"miss-item cleanup evaluate wrong: {miss_item_done}")
    print("PASS O1 missing original payload item rolls back TX2")

    # 11: original hash ValueError → TX2 rollback
    hash_err_key = "o1-hash-err"
    hash_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        hash_err_key,
        datetime(2026, 11, 24, 9, 20, tzinfo=timezone.utc),
        b"\x45-hash-err",
    )
    hash_first = evaluate_item(
        conn, hash_seed.payload_id, hash_seed.payload_partition_month, 0
    )
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_payload_items
        SET rx_instance_id = 'NOT-HEX'
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (hash_seed.payload_id, hash_seed.payload_partition_month),
    )
    hash_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        hash_err_key,
        datetime(2026, 11, 24, 9, 21, tzinfo=timezone.utc),
        b"\x45-hash-err",
    )
    try:
        evaluate_item(conn, hash_next.payload_id, hash_next.payload_partition_month, 0)
    except ValueError:
        pass
    else:
        fail("original hash error did not abort TX2")
    if _receipt_count_for_item(
        conn, hash_next.payload_id, hash_next.payload_partition_month, 0
    ) != 0:
        fail("original hash error left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", hash_err_key) != (
        1,
        "accepted",
        hash_first.receipt_id,
        0,
    ):
        fail("original hash error mutated R20")
    # Restore valid rx_instance_id and finish aborted delivery for later recovery.
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_payload_items
        SET rx_instance_id = %s
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (
            esp_rx_time().rx_instance_id,
            hash_seed.payload_id,
            hash_seed.payload_partition_month,
        ),
    )
    hash_done = evaluate_item(
        conn, hash_next.payload_id, hash_next.payload_partition_month, 0
    )
    if hash_done.receipt_status != "duplicate_delivery":
        fail(f"hash-err cleanup evaluate wrong: {hash_done}")
    print("PASS O1 original hash error rolls back TX2")

    # 12: NULL proof_basis never reads/writes R20 (probe)
    null_probe_key = "o1-null-probe"
    null_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        null_probe_key,
        datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc),
        b"\x46-null-seed",
    )
    null_seed_result = evaluate_item(
        conn, null_seed.payload_id, null_seed.payload_partition_month, 0
    )
    null_seed_row = _key_row(conn, source_id, "mqtt", null_probe_key)
    null_clash = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 10, 1, tzinfo=timezone.utc),
            b"\x46-null-clash",
            (
                Item(
                    index=0,
                    original=b"\x46-null-clash",
                    message_kind="raw_wmbus",
                    msg_key=null_probe_key,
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
    probe = _MessageKeysProbe(conn)
    null_result = evaluate_item(
        probe, null_clash.payload_id, null_clash.payload_partition_month, 0
    )
    if probe.touched_message_keys:
        fail(f"NULL proof_basis touched R20: {probe.touched_message_keys}")
    if null_result.receipt_status != "accepted" or not null_result.first_delivery:
        fail(f"NULL proof_basis result wrong: {null_result}")
    if _key_row(conn, source_id, "mqtt", null_probe_key) != null_seed_row:
        fail("NULL proof_basis mutated existing R20")
    if null_result.receipt_id == null_seed_result.receipt_id:
        fail("NULL proof_basis reused proven receipt")
    print("PASS O1 NULL proof_basis never reads or changes R20")

    # 13: unknown proof_basis never reads/writes R20
    unknown_key = "o1-unknown-probe"
    unknown_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        unknown_key,
        datetime(2026, 11, 24, 10, 10, tzinfo=timezone.utc),
        b"\x47-unknown-seed",
    )
    evaluate_item(conn, unknown_seed.payload_id, unknown_seed.payload_partition_month, 0)
    unknown_row = _key_row(conn, source_id, "mqtt", unknown_key)
    unknown_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 10, 11, tzinfo=timezone.utc),
            b"\x47-unknown",
            (
                Item(
                    index=0,
                    original=b"\x47-unknown",
                    message_kind="raw_wmbus",
                    msg_key=unknown_key,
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
    set_proof_basis(
        conn,
        unknown_stored.payload_id,
        unknown_stored.payload_partition_month,
        "not_a_known_basis",
    )
    unknown_probe = _MessageKeysProbe(conn)
    unknown_result = evaluate_item(
        unknown_probe,
        unknown_stored.payload_id,
        unknown_stored.payload_partition_month,
        0,
    )
    if unknown_probe.touched_message_keys:
        fail(f"unknown proof_basis touched R20: {unknown_probe.touched_message_keys}")
    if unknown_result.receipt_status != "accepted":
        fail(f"unknown proof_basis result wrong: {unknown_result}")
    if _key_row(conn, source_id, "mqtt", unknown_key) != unknown_row:
        fail("unknown proof_basis mutated R20")
    print("PASS O1 unknown proof_basis never reads or changes R20")

    # 14: S3 duplicate (namespace,msg_key) in one envelope → both invalid, no R20
    s3_key = "o1-s3-dup"
    keys_before = conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (s3_key,),
    ).fetchone()[0]
    s3_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 11, 0, tzinfo=timezone.utc),
            b"\x48-s3",
            (
                Item(
                    index=0,
                    original=b"\x48-a",
                    message_kind="raw_wmbus",
                    msg_key=s3_key,
                    msg_key_namespace="mqtt",
                    source_time=esp_rx_time(),
                    frame=esp_frame(),
                ),
                Item(
                    index=1,
                    original=b"\x48-b",
                    message_kind="raw_wmbus",
                    msg_key=s3_key,
                    msg_key_namespace="mqtt",
                    source_time=esp_rx_time(rx_boot=18),
                    frame=esp_frame(),
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, s3_stored.payload_id, s3_stored.payload_partition_month)
    s3_a = evaluate_item(conn, s3_stored.payload_id, s3_stored.payload_partition_month, 0)
    s3_b = evaluate_item(conn, s3_stored.payload_id, s3_stored.payload_partition_month, 1)
    if s3_a.receipt_status != "invalid" or s3_b.receipt_status != "invalid":
        fail(f"S3 statuses wrong: {s3_a}, {s3_b}")
    if conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (s3_key,),
    ).fetchone()[0] != keys_before:
        fail("S3 opened or changed R20")
    print("PASS O1 in-envelope duplicate msg_key → both invalid, no R20")

    # S3 short-circuit: re-evaluate both TX1 items without reading/changing R20
    s3_probe_a = _MessageKeysProbe(conn)
    s3_a_again = evaluate_item(
        s3_probe_a, s3_stored.payload_id, s3_stored.payload_partition_month, 0
    )
    s3_probe_b = _MessageKeysProbe(conn)
    s3_b_again = evaluate_item(
        s3_probe_b, s3_stored.payload_id, s3_stored.payload_partition_month, 1
    )
    if s3_probe_a.touched_message_keys or s3_probe_b.touched_message_keys:
        fail(
            "S3 re-evaluate touched R20: "
            f"{s3_probe_a.touched_message_keys} / {s3_probe_b.touched_message_keys}"
        )
    if s3_a_again != s3_a or s3_b_again != s3_b:
        fail(f"S3 re-evaluate not idempotent: {s3_a_again}, {s3_b_again}")
    if s3_a_again.receipt_status != "invalid" or s3_b_again.receipt_status != "invalid":
        fail(f"S3 re-evaluate status wrong: {s3_a_again}, {s3_b_again}")
    if conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (s3_key,),
    ).fetchone()[0] != keys_before:
        fail("S3 re-evaluate opened or changed R20")
    if _receipt_count_for_item(
        conn, s3_stored.payload_id, s3_stored.payload_partition_month, 0
    ) != 1 or _receipt_count_for_item(
        conn, s3_stored.payload_id, s3_stored.payload_partition_month, 1
    ) != 1:
        fail("S3 re-evaluate created extra receipts")
    print("PASS O1 S3 re-evaluate stays invalid and does not touch R20")

    # Integrity: receipt identity must match R20 key
    bind_key = "o1-bind-mismatch"
    bind_body = b"\x50-bind"
    bind_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        bind_key,
        datetime(2026, 11, 24, 11, 20, tzinfo=timezone.utc),
        bind_body,
    )
    bind_first = evaluate_item(
        conn, bind_seed.payload_id, bind_seed.payload_partition_month, 0
    )
    bind_row = _key_row(conn, source_id, "mqtt", bind_key)
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET msg_key = %s
        WHERE id = %s AND partition_month = %s
        """,
        (bind_key + "-tampered", bind_first.receipt_id, bind_first.receipt_partition_month),
    )
    bind_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        bind_key,
        datetime(2026, 11, 24, 11, 21, tzinfo=timezone.utc),
        bind_body,
    )
    try:
        evaluate_item(conn, bind_next.payload_id, bind_next.payload_partition_month, 0)
    except LookupError:
        pass
    else:
        fail("receipt/R20 identity mismatch did not abort TX2")
    if _receipt_count_for_item(
        conn, bind_next.payload_id, bind_next.payload_partition_month, 0
    ) != 0:
        fail("receipt/R20 identity mismatch left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", bind_key) != bind_row:
        fail("receipt/R20 identity mismatch mutated R20")
    # Restore receipt identity and finish aborted delivery for suite isolation.
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET msg_key = %s
        WHERE id = %s AND partition_month = %s
        """,
        (bind_key, bind_first.receipt_id, bind_first.receipt_partition_month),
    )
    bind_done = evaluate_item(
        conn, bind_next.payload_id, bind_next.payload_partition_month, 0
    )
    if bind_done.receipt_status != "duplicate_delivery":
        fail(f"bind-mismatch cleanup evaluate wrong: {bind_done}")
    print("PASS O1 mismatched receipt identity aborts TX2")

    # Integrity: payload item identity must match R20 key
    item_bind_key = "o1-item-bind"
    item_bind_body = b"\x51-item-bind"
    item_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        item_bind_key,
        datetime(2026, 11, 24, 11, 30, tzinfo=timezone.utc),
        item_bind_body,
    )
    item_first = evaluate_item(
        conn, item_seed.payload_id, item_seed.payload_partition_month, 0
    )
    item_row = _key_row(conn, source_id, "mqtt", item_bind_key)
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_payload_items
        SET msg_key = %s
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (
            item_bind_key + "-tampered",
            item_seed.payload_id,
            item_seed.payload_partition_month,
        ),
    )
    item_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        item_bind_key,
        datetime(2026, 11, 24, 11, 31, tzinfo=timezone.utc),
        item_bind_body,
    )
    try:
        evaluate_item(conn, item_next.payload_id, item_next.payload_partition_month, 0)
    except LookupError:
        pass
    else:
        fail("item/R20 identity mismatch did not abort TX2")
    if _receipt_count_for_item(
        conn, item_next.payload_id, item_next.payload_partition_month, 0
    ) != 0:
        fail("item/R20 identity mismatch left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", item_bind_key) != item_row:
        fail("item/R20 identity mismatch mutated R20")
    # Restore original item identity and finish aborted delivery for suite isolation.
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_payload_items
        SET msg_key = %s
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (
            item_bind_key,
            item_seed.payload_id,
            item_seed.payload_partition_month,
        ),
    )
    item_done = evaluate_item(
        conn, item_next.payload_id, item_next.payload_partition_month, 0
    )
    if item_done.receipt_status != "duplicate_delivery":
        fail(f"item-bind cleanup evaluate wrong: {item_done}")
    _ = item_first
    print("PASS O1 mismatched payload item identity aborts TX2")

    # UPDATE rowcount guard: force zero-row receipt status update → TX2 rollback
    class _ZeroReceiptStatusUpdate:
        def __init__(self, conn):
            self._conn = conn

        @property
        def autocommit(self):
            return self._conn.autocommit

        def execute(self, query, params=None):
            if (
                "UPDATE ingest_receipts" in query
                and "SET status" in query
            ):
                return self._conn.execute(
                    "UPDATE ingest_receipts SET status = status WHERE FALSE"
                )
            if params is None:
                return self._conn.execute(query)
            return self._conn.execute(query, params)

        def transaction(self):
            return self._conn.transaction()

    zero_key = "o1-zero-update"
    zero_body = b"\x52-zero-update"
    zero_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        zero_key,
        datetime(2026, 11, 24, 11, 40, tzinfo=timezone.utc),
        zero_body,
    )
    zero_first = evaluate_item(
        conn, zero_seed.payload_id, zero_seed.payload_partition_month, 0
    )
    zero_row = _key_row(conn, source_id, "mqtt", zero_key)
    zero_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        zero_key,
        datetime(2026, 11, 24, 11, 41, tzinfo=timezone.utc),
        zero_body,
    )
    try:
        evaluate_item(
            _ZeroReceiptStatusUpdate(conn),
            zero_next.payload_id,
            zero_next.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("zero-row receipt UPDATE did not abort TX2")
    if _receipt_count_for_item(
        conn, zero_next.payload_id, zero_next.payload_partition_month, 0
    ) != 0:
        fail("zero-row receipt UPDATE left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", zero_key) != zero_row:
        fail("zero-row receipt UPDATE mutated R20 (partial commit)")
    if zero_first.receipt_status != "accepted":
        fail("zero-row fixture corrupted original receipt")
    zero_next_done = evaluate_item(
        conn, zero_next.payload_id, zero_next.payload_partition_month, 0
    )
    if zero_next_done.receipt_status != "duplicate_delivery":
        fail(f"zero-row receipt cleanup evaluate wrong: {zero_next_done}")
    zero_row = _key_row(conn, source_id, "mqtt", zero_key)
    print("PASS O1 zero-row receipt UPDATE rolls back TX2 including R20 bump")

    class _ZeroKeysUpdate:
        def __init__(self, conn):
            self._conn = conn

        @property
        def autocommit(self):
            return self._conn.autocommit

        def execute(self, query, params=None):
            if "UPDATE ingest_message_keys" in query:
                return self._conn.execute(
                    "UPDATE ingest_message_keys SET delivery_count = delivery_count WHERE FALSE"
                )
            if params is None:
                return self._conn.execute(query)
            return self._conn.execute(query, params)

        def transaction(self):
            return self._conn.transaction()

    zero_keys_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        zero_key,
        datetime(2026, 11, 24, 11, 42, tzinfo=timezone.utc),
        zero_body,
    )
    try:
        evaluate_item(
            _ZeroKeysUpdate(conn),
            zero_keys_next.payload_id,
            zero_keys_next.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("zero-row keys UPDATE did not abort TX2")
    if _receipt_count_for_item(
        conn, zero_keys_next.payload_id, zero_keys_next.payload_partition_month, 0
    ) != 0:
        fail("zero-row keys UPDATE left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", zero_key) != zero_row:
        fail("zero-row keys UPDATE mutated R20")
    zero_keys_done = evaluate_item(
        conn, zero_keys_next.payload_id, zero_keys_next.payload_partition_month, 0
    )
    if zero_keys_done.receipt_status != "duplicate_delivery":
        fail(f"zero-row keys cleanup evaluate wrong: {zero_keys_done}")
    print("PASS O1 zero-row keys UPDATE rolls back TX2 including new receipt")

    # Unmapped message_kind + esp_queue_v1 → invalid, no R20 (schema + O1 path)
    bad_kind_key = "o1-bad-kind"
    bad_kind_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 11, 50, tzinfo=timezone.utc),
            b"\x53-bad-kind",
            (
                Item(
                    index=0,
                    original=b"\x53-bad-kind",
                    message_kind="not-a-kind",
                    msg_key=bad_kind_key,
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
    mark_esp_queue_v1(
        conn, bad_kind_stored.payload_id, bad_kind_stored.payload_partition_month
    )
    bad_kind_before = conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (bad_kind_key,),
    ).fetchone()[0]
    bad_kind_result = evaluate_item(
        conn, bad_kind_stored.payload_id, bad_kind_stored.payload_partition_month, 0
    )
    if bad_kind_result.receipt_status != "invalid":
        fail(f"esp unmapped message_kind result wrong: {bad_kind_result}")
    if conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (bad_kind_key,),
    ).fetchone()[0] != bad_kind_before:
        fail("esp unmapped message_kind opened R20 despite schema enum")
    print("PASS O1 esp_queue_v1 unmapped message_kind → invalid, no R20")

    # NULL proof_basis + unmapped kind: mapping must not open R20; status from validate
    null_kind_key = "o1-null-bad-kind"
    null_kind_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 11, 51, tzinfo=timezone.utc),
            b"\x53-null-bad-kind",
            (
                Item(
                    index=0,
                    original=b"\x53-null-bad-kind",
                    message_kind="not-a-kind",
                    msg_key=null_kind_key,
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    null_kind_before = conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (null_kind_key,),
    ).fetchone()[0]
    null_kind_probe = _MessageKeysProbe(conn)
    null_kind_result = evaluate_item(
        null_kind_probe,
        null_kind_stored.payload_id,
        null_kind_stored.payload_partition_month,
        0,
    )
    if null_kind_probe.touched_message_keys:
        fail(f"NULL basis unmapped kind touched R20: {null_kind_probe.touched_message_keys}")
    if null_kind_result.receipt_status != "invalid":
        fail(f"NULL basis unmapped kind should stay validate-invalid: {null_kind_result}")
    if conn.execute(
        "SELECT count(*) FROM ingest_message_keys WHERE msg_key = %s",
        (null_kind_key,),
    ).fetchone()[0] != null_kind_before:
        fail("NULL basis unmapped kind opened R20")
    print("PASS O1 NULL proof_basis unmapped kind → validate invalid, no R20")

    # NULL proof_basis + valid kind + mqtt key: mapping must not force invalid
    null_ok_key = "o1-null-ok-kind"
    null_ok_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 11, 52, tzinfo=timezone.utc),
            b"\x53-null-ok-kind",
            (
                Item(
                    index=0,
                    original=b"\x53-null-ok-kind",
                    message_kind="raw_wmbus",
                    msg_key=null_ok_key,
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    null_ok_result = evaluate_item(
        conn, null_ok_stored.payload_id, null_ok_stored.payload_partition_month, 0
    )
    if null_ok_result.receipt_status != "accepted" or not null_ok_result.first_delivery:
        fail(f"NULL basis valid kind wrongly altered by mapping: {null_ok_result}")
    if _key_row(conn, source_id, "mqtt", null_ok_key) is not None:
        fail("NULL basis valid kind opened R20")
    print("PASS O1 NULL proof_basis valid kind stays accepted without R20")

    # unknown proof_basis + unmapped kind: mapping must not open R20
    unk_kind_key = "o1-unk-bad-kind"
    unk_kind_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 11, 53, tzinfo=timezone.utc),
            b"\x53-unk-bad-kind",
            (
                Item(
                    index=0,
                    original=b"\x53-unk-bad-kind",
                    message_kind="not-a-kind",
                    msg_key=unk_kind_key,
                    msg_key_namespace="mqtt",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    set_proof_basis(
        conn,
        unk_kind_stored.payload_id,
        unk_kind_stored.payload_partition_month,
        "legacy_or_unknown",
    )
    unk_kind_probe = _MessageKeysProbe(conn)
    unk_kind_result = evaluate_item(
        unk_kind_probe,
        unk_kind_stored.payload_id,
        unk_kind_stored.payload_partition_month,
        0,
    )
    if unk_kind_probe.touched_message_keys:
        fail(f"unknown basis unmapped kind touched R20: {unk_kind_probe.touched_message_keys}")
    if unk_kind_result.receipt_status != "invalid":
        fail(f"unknown basis unmapped kind result wrong: {unk_kind_result}")
    print("PASS O1 unknown proof_basis unmapped kind → validate invalid, no R20")

    # Original item proof_basis must remain esp_queue_v1 for R20 conflict path
    basis_key = "o1-orig-basis"
    basis_body = b"\x54-orig-basis"
    basis_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        basis_key,
        datetime(2026, 11, 24, 11, 54, tzinfo=timezone.utc),
        basis_body,
    )
    basis_first = evaluate_item(
        conn, basis_seed.payload_id, basis_seed.payload_partition_month, 0
    )
    basis_row = _key_row(conn, source_id, "mqtt", basis_key)
    set_proof_basis(
        conn,
        basis_seed.payload_id,
        basis_seed.payload_partition_month,
        None,
    )
    stored_basis = conn.execute(
        """
        SELECT proof_basis FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s AND item_index = 0
        """,
        (basis_seed.payload_id, basis_seed.payload_partition_month),
    ).fetchone()[0]
    if stored_basis is not None:
        fail(f"failed to clear original proof_basis: {stored_basis!r}")
    basis_next = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        basis_key,
        datetime(2026, 11, 24, 11, 55, tzinfo=timezone.utc),
        basis_body,
    )
    try:
        evaluate_item(conn, basis_next.payload_id, basis_next.payload_partition_month, 0)
    except LookupError as exc:
        if "proof_basis" not in str(exc):
            fail(f"wrong LookupError for cleared original proof_basis: {exc}")
    else:
        fail("cleared original proof_basis did not abort TX2")
    if _receipt_count_for_item(
        conn, basis_next.payload_id, basis_next.payload_partition_month, 0
    ) != 0:
        fail("cleared original proof_basis left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", basis_key) != basis_row:
        fail("cleared original proof_basis mutated R20")
    # also reject wrong non-NULL basis
    set_proof_basis(
        conn,
        basis_seed.payload_id,
        basis_seed.payload_partition_month,
        "legacy_or_unknown",
    )
    basis_wrong = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        basis_key,
        datetime(2026, 11, 24, 11, 56, tzinfo=timezone.utc),
        basis_body,
    )
    try:
        evaluate_item(
            conn, basis_wrong.payload_id, basis_wrong.payload_partition_month, 0
        )
    except LookupError:
        pass
    else:
        fail("wrong original proof_basis did not abort TX2")
    if _receipt_count_for_item(
        conn, basis_wrong.payload_id, basis_wrong.payload_partition_month, 0
    ) != 0:
        fail("wrong original proof_basis left a receipt after rollback")
    if _key_row(conn, source_id, "mqtt", basis_key) != basis_row:
        fail("wrong original proof_basis mutated R20")
    if basis_first.receipt_status != "accepted":
        fail("original-basis fixture corrupted first receipt")
    mark_esp_queue_v1(conn, basis_seed.payload_id, basis_seed.payload_partition_month)
    for leftover in (basis_next, basis_wrong):
        done = evaluate_item(
            conn, leftover.payload_id, leftover.payload_partition_month, 0
        )
        if done.receipt_status != "duplicate_delivery":
            fail(f"original-basis cleanup evaluate wrong: {done}")
    print("PASS O1 missing/wrong original proof_basis aborts TX2")

    # Short-circuit integrity: disagreeing receipt vs item / broken R20 pointer
    sc_key = "o1-sc-integrity"
    sc_body = b"\x55-sc-integrity"
    sc_seed = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        sc_key,
        datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc),
        sc_body,
    )
    sc_first = evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    sc_row = _key_row(conn, source_id, "mqtt", sc_key)
    if sc_row != (1, "accepted", sc_first.receipt_id, 0):
        fail(f"short-circuit integrity fixture R20 wrong: {sc_row}")

    # repeated TX1 must not bump delivery_count
    sc_again = evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    if sc_again != sc_first:
        fail(f"short-circuit re-evaluate changed result: {sc_first} -> {sc_again}")
    if _key_row(conn, source_id, "mqtt", sc_key) != sc_row:
        fail("short-circuit re-evaluate changed delivery_count")
    if _receipt_count_for_item(
        conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0
    ) != 1:
        fail("short-circuit re-evaluate created another receipt")
    print("PASS O1 short-circuit repeated TX1 keeps delivery_count")

    # receipt msg_key disagrees with payload item
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET msg_key = %s
        WHERE id = %s AND partition_month = %s
        """,
        (sc_key + "-receipt-tamper", sc_first.receipt_id, sc_first.receipt_partition_month),
    )
    try:
        evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    except LookupError as exc:
        if "msg_key" not in str(exc):
            fail(f"short-circuit msg_key mismatch wrong error: {exc}")
    else:
        fail("short-circuit msg_key mismatch did not abort")
    if _key_row(conn, source_id, "mqtt", sc_key) != sc_row:
        fail("short-circuit msg_key mismatch mutated R20")
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET msg_key = %s
        WHERE id = %s AND partition_month = %s
        """,
        (sc_key, sc_first.receipt_id, sc_first.receipt_partition_month),
    )
    print("PASS O1 short-circuit disagrees on msg_key aborts TX2")

    # receipt namespace disagrees with payload item
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET msg_key_namespace = 'https'
        WHERE id = %s AND partition_month = %s
        """,
        (sc_first.receipt_id, sc_first.receipt_partition_month),
    )
    try:
        evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    except LookupError as exc:
        if "msg_key_namespace" not in str(exc):
            fail(f"short-circuit namespace mismatch wrong error: {exc}")
    else:
        fail("short-circuit namespace mismatch did not abort")
    if _key_row(conn, source_id, "mqtt", sc_key) != sc_row:
        fail("short-circuit namespace mismatch mutated R20")
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET msg_key_namespace = 'mqtt'
        WHERE id = %s AND partition_month = %s
        """,
        (sc_first.receipt_id, sc_first.receipt_partition_month),
    )
    print("PASS O1 short-circuit disagrees on namespace aborts TX2")

    # receipt source disagrees with envelope
    # uq_ingest_sources_device: one device-kind source per device → use a separate device.
    other_device_code = f"o1-sc-other-dev-{sc_key}"
    bootstrap_sql(
        conn,
        """
        INSERT INTO devices (code, kind, status)
        VALUES (%s, 'esp32', 'active')
        """,
        (other_device_code,),
    )
    other_device_id = conn.execute(
        "SELECT id FROM devices WHERE code = %s",
        (other_device_code,),
    ).fetchone()[0]
    other_source = conn.execute(
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        RETURNING id
        """,
        (f"o1-sc-other-src-{sc_key}", other_device_id),
    ).fetchone()[0]
    if other_source == source_id:
        fail("short-circuit source fixture did not create a distinct ingest_source")
    payload_source = conn.execute(
        """
        SELECT ingest_source_id FROM ingest_payloads
        WHERE id = %s AND partition_month = %s
        """,
        (sc_seed.payload_id, sc_seed.payload_partition_month),
    ).fetchone()[0]
    if payload_source != source_id:
        fail("short-circuit fixture lost envelope source binding")
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET ingest_source_id = %s
        WHERE id = %s AND partition_month = %s
        """,
        (other_source, sc_first.receipt_id, sc_first.receipt_partition_month),
    )
    try:
        evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    except LookupError as exc:
        if "ingest_source_id" not in str(exc):
            fail(f"short-circuit source mismatch wrong error: {exc}")
    else:
        fail("short-circuit source mismatch did not abort")
    if _key_row(conn, source_id, "mqtt", sc_key) != sc_row:
        fail("short-circuit source mismatch mutated R20")
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_receipts
        SET ingest_source_id = %s
        WHERE id = %s AND partition_month = %s
        """,
        (source_id, sc_first.receipt_id, sc_first.receipt_partition_month),
    )
    print("PASS O1 short-circuit disagrees on source id aborts TX2")

    # R20 points at missing original receipt
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = NULL, receipt_partition_month = NULL
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (source_id, sc_key),
    )
    try:
        evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    except LookupError as exc:
        if "original receipt" not in str(exc):
            fail(f"short-circuit missing original receipt wrong error: {exc}")
    else:
        fail("short-circuit missing original receipt did not abort")
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (
            sc_first.receipt_id,
            sc_first.receipt_partition_month,
            source_id,
            sc_key,
        ),
    )
    print("PASS O1 short-circuit missing original receipt aborts TX2")

    # R20 points at a foreign receipt with a different identity
    decoy = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        "o1-sc-decoy",
        datetime(2026, 11, 24, 12, 1, tzinfo=timezone.utc),
        b"\x55-sc-decoy",
    )
    decoy_result = evaluate_item(conn, decoy.payload_id, decoy.payload_partition_month, 0)
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (
            decoy_result.receipt_id,
            decoy_result.receipt_partition_month,
            source_id,
            sc_key,
        ),
    )
    try:
        evaluate_item(conn, sc_seed.payload_id, sc_seed.payload_partition_month, 0)
    except LookupError as exc:
        if "does not match R20" not in str(exc):
            fail(f"short-circuit wrong-original-receipt wrong error: {exc}")
    else:
        fail("short-circuit R20 pointing at foreign receipt did not abort")
    if _key_row(conn, source_id, "mqtt", sc_key)[0] != 1:
        fail("short-circuit foreign receipt path mutated delivery_count")
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_message_keys
        SET receipt_id = %s, receipt_partition_month = %s
        WHERE ingest_source_id = %s AND msg_key_namespace = 'mqtt'
          AND msg_key = %s AND item_index = 0
        """,
        (
            sc_first.receipt_id,
            sc_first.receipt_partition_month,
            source_id,
            sc_key,
        ),
    )
    print("PASS O1 short-circuit R20 foreign receipt identity aborts TX2")

    # Current TX1 still allows R20; original (seed) item loses esp_queue_v1 → abort
    sc_dup = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        sc_key,
        datetime(2026, 11, 24, 12, 2, tzinfo=timezone.utc),
        sc_body,
    )
    sc_dup_result = evaluate_item(conn, sc_dup.payload_id, sc_dup.payload_partition_month, 0)
    if sc_dup_result.receipt_status != "duplicate_delivery":
        fail(f"short-circuit proof fixture duplicate wrong: {sc_dup_result}")
    before_dup_count = _key_row(conn, source_id, "mqtt", sc_key)[0]
    set_proof_basis(conn, sc_seed.payload_id, sc_seed.payload_partition_month, None)
    try:
        evaluate_item(conn, sc_dup.payload_id, sc_dup.payload_partition_month, 0)
    except LookupError as exc:
        if "proof_basis" not in str(exc):
            fail(f"short-circuit bad original proof_basis wrong error: {exc}")
    else:
        fail("short-circuit bad original proof_basis did not abort")
    if _key_row(conn, source_id, "mqtt", sc_key)[0] != before_dup_count:
        fail("short-circuit bad original proof_basis mutated delivery_count")
    mark_esp_queue_v1(conn, sc_seed.payload_id, sc_seed.payload_partition_month)
    print("PASS O1 short-circuit bad original proof_basis aborts TX2")

    # 15: same msg_key text in different namespace is not S3
    ns_stored = accept(
        Envelope(
            source_id,
            "https",
            datetime(2026, 11, 24, 11, 10, tzinfo=timezone.utc),
            b"\x49-ns",
            (
                Item(
                    index=0,
                    original=b"\x49-mqtt",
                    message_kind="raw_wmbus",
                    msg_key="o1-ns-shared",
                    msg_key_namespace="mqtt",
                    source_time=esp_rx_time(),
                    frame=esp_frame(),
                ),
                Item(
                    index=1,
                    original=b"\x49-https",
                    message_kind="raw_wmbus",
                    msg_key="o1-ns-shared",
                    msg_key_namespace="https",
                ),
            ),
            endpoint_id=endpoint_id,
            device_id=device_id,
        ),
        conn,
    )
    mark_esp_queue_v1(conn, ns_stored.payload_id, ns_stored.payload_partition_month, (0,))
    ns_mqtt = evaluate_item(conn, ns_stored.payload_id, ns_stored.payload_partition_month, 0)
    ns_https = evaluate_item(conn, ns_stored.payload_id, ns_stored.payload_partition_month, 1)
    if ns_mqtt.receipt_status != "accepted" or not ns_mqtt.first_delivery:
        fail(f"namespace-sensitive mqtt item wrong: {ns_mqtt}")
    if ns_https.receipt_status != "accepted":
        fail(f"namespace-sensitive https item wrong: {ns_https}")
    if _key_row(conn, source_id, "mqtt", "o1-ns-shared") != (
        1,
        "accepted",
        ns_mqtt.receipt_id,
        0,
    ):
        fail("namespace-sensitive path did not create mqtt R20")
    if conn.execute(
        """
        SELECT count(*) FROM ingest_message_keys
        WHERE ingest_source_id = %s AND msg_key = 'o1-ns-shared'
          AND msg_key_namespace = 'https'
        """,
        (source_id,),
    ).fetchone()[0] != 0:
        fail("https namespace opened R20")
    print("PASS O1 same msg_key in different namespace is not an in-envelope duplicate")

    # 16: repeated evaluate of same TX1 duplicate_delivery item
    repeat_key = "o1-tx1-repeat"
    repeat_body = b"\x4a-repeat"
    r1 = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        repeat_key,
        datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc),
        repeat_body,
    )
    r1_result = evaluate_item(conn, r1.payload_id, r1.payload_partition_month, 0)
    r2 = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        repeat_key,
        datetime(2026, 11, 24, 12, 1, tzinfo=timezone.utc),
        repeat_body,
    )
    r2_result = evaluate_item(conn, r2.payload_id, r2.payload_partition_month, 0)
    before_count = _key_row(conn, source_id, "mqtt", repeat_key)[0]
    r2_again = evaluate_item(conn, r2.payload_id, r2.payload_partition_month, 0)
    if r2_again != r2_result:
        fail(f"repeated TX1 evaluate changed result: {r2_result} -> {r2_again}")
    if _receipt_count_for_item(conn, r2.payload_id, r2.payload_partition_month, 0) != 1:
        fail("repeated TX1 evaluate created another receipt")
    if _key_row(conn, source_id, "mqtt", repeat_key)[0] != before_count:
        fail("repeated TX1 evaluate bumped delivery_count")
    if r1_result.receipt_status != "accepted" or r2_result.receipt_status != "duplicate_delivery":
        fail(f"repeat fixture statuses wrong: {r1_result}, {r2_result}")
    print("PASS O1 repeated TX1 evaluate does not add receipt or delivery_count")

    # 17: concurrent same ESP items keep counts and content decision
    conc_key = "o1-conc-same"
    conc_body = b"\x4b-conc"
    conc_payloads = []
    for offset in (0, 1):
        payload = _new_evaluation_payload(
            conn,
            source_id,
            endpoint_id,
            device_id,
            conc_key,
            datetime(2026, 11, 24, 12, 10 + offset, tzinfo=timezone.utc),
            conc_body,
        )
        conc_payloads.append((payload.payload_id, payload.payload_partition_month))
    barrier = threading.Barrier(2)
    conc_results = []
    conc_errors = []

    def _conc_run(payload):
        try:
            with psycopg.connect(URL, autocommit=True) as other:
                other.execute("SET ROLE sjv_collector")
                conc_results.append(
                    evaluate_item(_BarrierConnection(other, barrier), *payload, 0)
                )
                other.execute("RESET ROLE")
        except Exception as exc:  # pragma: no cover
            conc_errors.append(exc)

    threads = [threading.Thread(target=_conc_run, args=(p,)) for p in conc_payloads]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    if conc_errors or len(conc_results) != 2 or any(t.is_alive() for t in threads):
        fail(f"O1 concurrent same-content failed: {conc_errors}, {conc_results}")
    if sum(r.first_delivery for r in conc_results) != 1:
        fail(f"O1 concurrent first_delivery count wrong: {conc_results}")
    if sum(r.receipt_status == "duplicate_delivery" for r in conc_results) != 1:
        fail(f"O1 concurrent statuses wrong: {conc_results}")
    if _key_row(conn, source_id, "mqtt", conc_key)[0] != 2:
        fail(f"O1 concurrent delivery_count wrong: {_key_row(conn, source_id, 'mqtt', conc_key)}")
    print("PASS O1 concurrent same ESP items keep counts and content decision")

    # 18: recovery after interrupted TX2 matches normal evaluate
    rec_key = "o1-recovery"
    rec_body = b"\x4c-recovery"
    rec_payload = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        rec_key,
        datetime(2026, 11, 24, 13, 0, tzinfo=timezone.utc),
        rec_body,
    )
    try:
        evaluate_item(
            _FailingConnection(conn, "INSERT INTO ingest_message_keys"),
            rec_payload.payload_id,
            rec_payload.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("O1 recovery fixture did not fail on R20 insert")
    if _receipt_count_for_item(
        conn, rec_payload.payload_id, rec_payload.payload_partition_month, 0
    ) != 0:
        fail("O1 interrupted TX2 left a receipt")
    recovered = evaluate_item(
        conn, rec_payload.payload_id, rec_payload.payload_partition_month, 0
    )
    normal = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        "o1-recovery-normal",
        datetime(2026, 11, 24, 13, 1, tzinfo=timezone.utc),
        rec_body,
    )
    normal_result = evaluate_item(
        conn, normal.payload_id, normal.payload_partition_month, 0
    )
    if recovered.receipt_status != normal_result.receipt_status:
        fail(f"O1 recovery status differs: {recovered} vs {normal_result}")
    if recovered.first_delivery != normal_result.first_delivery:
        fail(f"O1 recovery first_delivery differs: {recovered} vs {normal_result}")
    if _key_row(conn, source_id, "mqtt", rec_key) != (
        1,
        "accepted",
        recovered.receipt_id,
        0,
    ):
        fail("O1 recovery R20 wrong")
    # interrupted conflict path: seed R20 then fail during conflict UPDATE
    rec2_key = "o1-recovery-dup"
    seed2 = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        rec2_key,
        datetime(2026, 11, 24, 13, 2, tzinfo=timezone.utc),
        b"\x4d-rec2",
    )
    seed2_result = evaluate_item(conn, seed2.payload_id, seed2.payload_partition_month, 0)
    dup_interrupted = _new_evaluation_payload(
        conn,
        source_id,
        endpoint_id,
        device_id,
        rec2_key,
        datetime(2026, 11, 24, 13, 3, tzinfo=timezone.utc),
        b"\x4d-rec2",
    )
    try:
        evaluate_item(
            _FailingConnection(conn, "UPDATE ingest_message_keys"),
            dup_interrupted.payload_id,
            dup_interrupted.payload_partition_month,
            0,
        )
    except RuntimeError:
        pass
    else:
        fail("O1 interrupted duplicate path did not fail")
    if _receipt_count_for_item(
        conn, dup_interrupted.payload_id, dup_interrupted.payload_partition_month, 0
    ) != 0:
        fail("O1 interrupted duplicate left a receipt")
    if _key_row(conn, source_id, "mqtt", rec2_key) != (
        1,
        "accepted",
        seed2_result.receipt_id,
        0,
    ):
        fail("O1 interrupted duplicate mutated R20")
    recovered_dup = evaluate_item(
        conn, dup_interrupted.payload_id, dup_interrupted.payload_partition_month, 0
    )
    if recovered_dup.receipt_status != "duplicate_delivery" or recovered_dup.outcome != "accepted":
        fail(f"O1 recovered duplicate wrong: {recovered_dup}")
    if _key_row(conn, source_id, "mqtt", rec2_key) != (
        2,
        "accepted",
        seed2_result.receipt_id,
        0,
    ):
        fail("O1 recovered duplicate R20 wrong")
    print("PASS O1 recovery after interrupted TX2 matches normal evaluation")


def _boolean_is_not_proof(conn, source_id, endpoint_id, device_id):
    original = b"\x09boolean-flag"
    body = b"\x09item"
    keys_before = conn.execute("SELECT count(*) FROM ingest_message_keys").fetchone()[0]
    result = accept(
        envelope(
            source_id,
            endpoint_id,
            device_id,
            original,
            one_item(
                body,
                msg_key="9f3c51a07be2d410-17-104233",
                msg_key_namespace="https",
                identifier_proven=True,
            ),
        ),
        conn,
    )
    row = conn.execute(
        """
        SELECT identifier_proven, msg_key, msg_key_namespace, proof_basis
        FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (result.payload_id, result.payload_partition_month),
    ).fetchone()
    keys_after = conn.execute("SELECT count(*) FROM ingest_message_keys").fetchone()[0]
    if row != (True, "9f3c51a07be2d410-17-104233", "https", None) or keys_after != keys_before:
        fail(f"boolean flag was stored as a proof: {row}, keys {keys_before} -> {keys_after}")
    print("PASS identifier_proven does not set proof_basis")


def _item_failure(conn, source_id, endpoint_id, device_id):
    original = b"\x08two-items"
    first = b"\x08item-a"
    second = b"\x08item-b"
    items = (
        Item(index=0, original=first, message_kind="raw_wmbus"),
        Item(index=1, original=second, message_kind="raw_wmbus"),
    )
    try:
        accept(
            envelope(source_id, endpoint_id, device_id, original, items),
            Recording(conn, fail_on_second_item=True),
        )
    except RuntimeError as exc:
        if str(exc) != "forced item failure":
            fail(f"unexpected item failure: {exc}")
    else:
        fail("item failure returned a result")
    if payload_count(conn, original) != 0:
        fail("failed item insert left the payload stored")
    left = conn.execute(
        "SELECT count(*) FROM ingest_payload_items WHERE original = %s",
        (first,),
    ).fetchone()[0]
    if left != 0:
        fail("failed item insert left an item without its payload")
    print("PASS item insert failure rolls back the payload")


def _empty(conn, source_id, endpoint_id, device_id):
    original = b"\x02empty-envelope\x00"
    recorder = Recording(conn)
    result = accept(envelope(source_id, endpoint_id, device_id, original, ()), recorder)
    payload_at = next(i for i, sql in enumerate(recorder.statements) if "INTO ingest_payloads" in sql)
    receipt_at = next(i for i, sql in enumerate(recorder.statements) if "INTO ingest_receipts" in sql)
    if any("INTO ingest_payload_items" in sql for sql in recorder.statements):
        fail("empty envelope stored an item")
    if payload_at >= receipt_at or recorder.transactions != 2:
        fail("empty envelope did not commit the payload before its receipt")
    if result.awaiting_evaluation or result.receipt_status != "invalid":
        fail(f"empty result is {result}")
    row = conn.execute(
        """
        SELECT payloads.payload, receipts.status, receipts.item_index, receipts.msg_key,
               receipts.message_kind, receipts.payload_id, receipts.payload_partition_month,
               receipts.content_hash = sha256(payloads.payload)
        FROM ingest_payloads AS payloads
        JOIN ingest_receipts AS receipts
          ON receipts.payload_id = payloads.id
         AND receipts.payload_partition_month = payloads.partition_month
        WHERE payloads.id = %s AND payloads.partition_month = %s
        """,
        (result.payload_id, result.payload_partition_month),
    ).fetchone()
    expected = (
        original,
        "invalid",
        -1,
        None,
        None,
        result.payload_id,
        result.payload_partition_month,
        True,
    )
    if row != expected:
        fail(f"empty envelope storage differs: {row}")
    if receipt_count(conn, result.payload_id, result.payload_partition_month) != 1:
        fail("empty envelope did not store exactly one receipt")
    print("PASS empty envelope commits an invalid receipt with item_index -1")


def _unknown_format(conn, source_id, endpoint_id, device_id):
    original = b"\xff\xfe unknown-format \x00"
    frame = b"\x2a\x44\xff"
    result = accept(
        envelope(
            source_id,
            endpoint_id,
            device_id,
            original,
            one_item(original, frame=Frame(original=frame, frame_format="Z")),
        ),
        conn,
    )
    stored = conn.execute(
        "SELECT payload FROM ingest_payloads WHERE id = %s AND partition_month = %s",
        (result.payload_id, result.payload_partition_month),
    ).fetchone()[0]
    if stored != original or not result.awaiting_evaluation:
        fail("unknown format did not keep the original bytes")
    if receipt_count(conn, result.payload_id, result.payload_partition_month) != 0:
        fail("unknown format wrote a receipt before evaluation")
    print("PASS unknown frame format keeps the original bytes")


def _unknown_kind(conn, source_id, endpoint_id, device_id):
    original = b"\x03unknown-kind\xff"
    result = accept(
        envelope(
            source_id,
            endpoint_id,
            device_id,
            original,
            one_item(original, message_kind="vendor_private"),
        ),
        conn,
    )
    stored = conn.execute(
        "SELECT payload FROM ingest_payloads WHERE id = %s AND partition_month = %s",
        (result.payload_id, result.payload_partition_month),
    ).fetchone()[0]
    if stored != original or not result.awaiting_evaluation:
        fail("unknown message_kind lost the payload")
    if receipt_count(conn, result.payload_id, result.payload_partition_month) != 0:
        fail("unknown message_kind was written into a receipt")
    kind = conn.execute(
        """
        SELECT original, message_kind
        FROM ingest_payload_items
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (result.payload_id, result.payload_partition_month),
    ).fetchone()
    if kind != (original, "vendor_private"):
        fail(f"unknown message_kind was not kept on the item: {kind}")
    print("PASS unknown message_kind keeps the payload")


def _rejected(conn, endpoint_id, device_id):
    original = b"\x04missing-source"
    try:
        accept(envelope(None, endpoint_id, device_id, original, one_item(original)), conn)
    except IngestRejected as exc:
        if "missing_ingest_source" not in str(exc):
            fail(f"rejection did not name the missing source: {exc}")
    else:
        fail("missing source was stored")
    if payload_count(conn, original) != 0:
        fail("rejected envelope was stored")
    print("PASS blocking validation stores nothing")


def _rollback(conn, source_id, endpoint_id, device_id):
    original = b"\x05rollback-payload"
    try:
        accept(
            envelope(source_id, endpoint_id, device_id, original, ()),
            Recording(conn, fail_on_receipt=True),
        )
    except RuntimeError as exc:
        if str(exc) != "forced receipt failure":
            fail(f"unexpected rollback error: {exc}")
    else:
        fail("receipt failure returned a result")
    if payload_count(conn, original) != 1:
        fail("evaluation rollback removed the payload")
    receipt_rows = conn.execute(
        "SELECT count(*) FROM ingest_receipts WHERE content_hash = sha256(%s)",
        (original,),
    ).fetchone()[0]
    if receipt_rows != 0:
        fail("rolled back receipt stayed stored")
    print("PASS evaluation failure keeps the payload and returns no result")


def _repeat(conn, source_id, endpoint_id, device_id):
    first = b"\x06repeat-same"
    second = b"\x07repeat-other"
    accept(envelope(source_id, endpoint_id, device_id, first, one_item(first)), conn)
    accept(envelope(source_id, endpoint_id, device_id, first, one_item(first)), conn)
    accept(envelope(source_id, endpoint_id, device_id, second, one_item(second)), conn)
    if payload_count(conn, first) != 2 or payload_count(conn, second) != 1:
        fail("repeated delivery merged payloads by hash")
    stored = conn.execute(
        "SELECT count(*) FROM ingest_payloads WHERE payload = %s",
        (first,),
    ).fetchone()[0]
    if stored != 2:
        fail("repeated accept rewrote the first payload")
    print("PASS repeated delivery stores a new payload and does not merge by hash")


if __name__ == "__main__":
    main()
