"""Evaluate one item that was already durably stored by ``accept``.

The evaluator owns the receipt and message-key transaction.  It deliberately
does not send a transport response.  A CRC-valid known telegram is stored and,
when decode_status is pending, enqueued in the same TX2.
"""

from dataclasses import dataclass, replace
from datetime import date

from sjv_ingest.capture_time import estimate_capture_time
from sjv_ingest.esp_queue_immutable import esp_queue_immutable_v1
from sjv_ingest.restore import load_envelope
from sjv_ingest.telegram_persist import (
    apply_receipt_telegram_fields,
    attach_duplicate_delivery_raw,
    insert_dedup_candidates,
    persist_evaluated_telegram,
)
from sjv_ingest.tx import ingest_transaction
from sjv_ingest.validate import INVALID_ITEM_INDEX, ValidationIssue, validate


# Maps item ``message_kind`` → ``ingest_message_keys.message_kind``.
# Required by schema: keys.message_kind is NOT NULL with CHECK enum that uses
# ``telegram`` (not ``raw_wmbus``). This is not an O1 gate; see ``_allows_r20``.
_KEY_MESSAGE_KIND = {
    "raw_wmbus": "telegram",
    "decoded": "decoded",
    "event": "event",
    "heartbeat": "heartbeat",
    "import_row": "import_row",
}
_RECEIPT_MESSAGE_KINDS = frozenset(_KEY_MESSAGE_KIND)
_RECEIPT_TRANSPORTS = frozenset(
    ("mqtt", "https", "udp_dtls", "platform_api", "file_import")
)
_ESP_QUEUE_PROOF_BASIS = "esp_queue_v1"
_ESP_QUEUE_R20_ITEM_INDEX = 0

_ADVISORY_LOCK_SQL = """
SELECT pg_advisory_xact_lock(
  decode(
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
)
"""


@dataclass(frozen=True)
class EvaluationResult:
    """Committed result for one stored item.

    ``outcome`` is the outcome of the first evaluation.  On a duplicate
    delivery it remains the original outcome so a transport adapter can
    construct the same application result after the transaction commits.
    For ``content_mismatch``, ``receipt_status`` is ``content_mismatch`` while
    ``outcome`` remains the original R20 outcome (R37-O1 D1 vs D2).
    """

    payload_id: int
    payload_partition_month: date
    item_index: int
    receipt_id: int
    receipt_partition_month: date
    receipt_status: str
    first_delivery: bool
    outcome: str
    original_receipt_id: int | None
    original_receipt_partition_month: date | None


def evaluate_item(conn, payload_id, payload_partition_month, item_index):
    """Evaluate one stored item and commit receipt/dedup state atomically.

    The connection is expected to follow the same autocommit convention as
    ``accept``.  The timestamp is read from the stored payload; this function
    never substitutes ``now()`` or a client timestamp.

    Repeated evaluation of the same TX1 item
    ``(payload_id, payload_partition_month, item_index)`` returns the existing
    receipt result without writing again.

    R20 (``ingest_message_keys``) is opened only when the stored item has
    ``proof_basis = esp_queue_v1``, ``msg_key_namespace = mqtt``, and a valid
    identity, and the ``(namespace, msg_key)`` is not duplicated inside the
    envelope.  For that basis the R20 ``item_index`` is always 0; the receipt
    keeps the TX1 ``item.index``.

    ``ingest_message_keys.message_kind`` also requires a mapped kind (schema
    NOT NULL + CHECK); unmapped kinds cannot open R20 without a schema change.
    """

    if not isinstance(item_index, int) or isinstance(item_index, bool) or item_index < 0:
        raise ValueError("item_index must be a non-negative int, not bool")
    if not getattr(conn, "autocommit", False):
        raise RuntimeError("evaluate_item requires autocommit")
    with ingest_transaction(conn):
        _require_collector(conn)
        _lock_tx1_item(conn, payload_id, payload_partition_month, item_index)
        existing = _load_existing_receipt(
            conn, payload_id, payload_partition_month, item_index
        )
        if existing is not None:
            return _result_from_existing_receipt(
                conn, payload_id, payload_partition_month, item_index, existing
            )

        envelope = load_envelope(conn, payload_id, payload_partition_month)
        item = next(
            (candidate for candidate in envelope.items if candidate.index == item_index),
            None,
        )
        if item is None:
            raise LookupError("stored item was not found")

        duplicate_keys = _duplicate_msg_key_identities(envelope)
        identity = _identity(item.msg_key, item.msg_key_namespace)
        envelope_duplicate = identity is not None and identity in duplicate_keys

        # Validate only the selected item while retaining the stored envelope
        # metadata and authoritative server_received_at.
        selected = replace(envelope, items=(replace(item, index=0),))
        checked = validate(selected)
        item_issues = tuple(checked.issues)
        if not isinstance(item.index, int) or isinstance(item.index, bool) or item.index < 0:
            item_issues += (ValidationIssue(INVALID_ITEM_INDEX, None),)
        first_status = "accepted" if not item_issues else "invalid"
        outcome = first_status

        if envelope_duplicate:
            first_status = "invalid"
            outcome = first_status

        # R20 schema mapping applies only when the O1 gate would open R20.
        # Unmapped kind must not alter validation for NULL/unknown proof_basis.
        allows_r20 = _allows_r20(
            item.proof_basis, item.msg_key, item.msg_key_namespace
        )
        key_kind = _r20_message_kind(item.message_kind) if allows_r20 else None
        if allows_r20 and key_kind is None:
            first_status = "invalid"
            outcome = first_status

        persist_ready = (
            first_status == "accepted"
            and not envelope_duplicate
            and item.message_kind == "raw_wmbus"
        )
        preview = None
        if persist_ready:
            preview = persist_evaluated_telegram(
                conn, envelope, item, persist=False
            )
            if preview is None:
                persist_ready = False
            else:
                first_status = preview.receipt_status
                outcome = first_status
                persist_ready = preview.receipt_status == "accepted"

        receipt_id, receipt_month = _insert_receipt(
            conn,
            envelope,
            item,
            payload_id,
            payload_partition_month,
            first_status,
        )

        if envelope_duplicate or not allows_r20 or key_kind is None:
            if persist_ready:
                first_status, outcome = _persist_first_telegram(
                    conn, envelope, item, receipt_id, receipt_month
                )
            return _result_without_key(
                payload_id,
                payload_partition_month,
                item.index,
                receipt_id,
                receipt_month,
                first_status,
                outcome,
            )

        # Fail closed before R20 writes if the current item is not hashable.
        current_hash = esp_queue_immutable_v1(item)

        inserted = conn.execute(
            """
            INSERT INTO ingest_message_keys (
                ingest_source_id, msg_key_namespace, msg_key, item_index,
                message_kind, first_received_at, last_received_at,
                delivery_count, outcome, receipt_id, receipt_partition_month
            ) VALUES (
                %(ingest_source_id)s, %(msg_key_namespace)s, %(msg_key)s, %(item_index)s,
                %(message_kind)s, %(received_at)s, %(received_at)s,
                1, %(outcome)s, %(receipt_id)s, %(receipt_partition_month)s
            )
            ON CONFLICT (
                ingest_source_id, msg_key_namespace, msg_key, item_index
            )
            DO NOTHING
            RETURNING
                receipt_id,
                receipt_partition_month,
                delivery_count,
                outcome
            """,
            {
                "ingest_source_id": envelope.ingest_source_id,
                "msg_key_namespace": item.msg_key_namespace,
                "msg_key": item.msg_key,
                "item_index": _ESP_QUEUE_R20_ITEM_INDEX,
                "message_kind": key_kind,
                "received_at": envelope.server_received_at,
                "outcome": outcome,
                "receipt_id": receipt_id,
                "receipt_partition_month": receipt_month,
            },
        ).fetchone()

        if inserted is not None:
            original_receipt_id, original_receipt_month, _, original_outcome = inserted
            if persist_ready:
                first_status, outcome = _persist_first_telegram(
                    conn, envelope, item, receipt_id, receipt_month
                )
                original_outcome = outcome
                updated_key = conn.execute(
                    """
                    UPDATE ingest_message_keys
                    SET outcome = %(outcome)s
                    WHERE ingest_source_id = %(ingest_source_id)s
                      AND msg_key_namespace = %(msg_key_namespace)s
                      AND msg_key = %(msg_key)s
                      AND item_index = %(item_index)s
                    """,
                    {
                        "outcome": outcome,
                        "ingest_source_id": envelope.ingest_source_id,
                        "msg_key_namespace": item.msg_key_namespace,
                        "msg_key": item.msg_key,
                        "item_index": _ESP_QUEUE_R20_ITEM_INDEX,
                    },
                )
                _require_one_row(updated_key, "ingest_message_keys outcome update")
            return EvaluationResult(
                payload_id,
                payload_partition_month,
                item.index,
                receipt_id,
                receipt_month,
                first_status,
                True,
                original_outcome,
                original_receipt_id,
                original_receipt_month,
            )

        return _resolve_r20_conflict(
            conn,
            envelope,
            item,
            payload_id,
            payload_partition_month,
            receipt_id,
            receipt_month,
            current_hash,
        )


def _resolve_r20_conflict(
    conn,
    envelope,
    item,
    payload_id,
    payload_partition_month,
    receipt_id,
    receipt_month,
    current_hash,
):
    key = conn.execute(
        """
        SELECT
            receipt_id,
            receipt_partition_month,
            delivery_count,
            outcome
        FROM ingest_message_keys
        WHERE ingest_source_id = %(ingest_source_id)s
          AND msg_key_namespace = %(msg_key_namespace)s
          AND msg_key = %(msg_key)s
          AND item_index = %(item_index)s
        FOR UPDATE
        """,
        {
            "ingest_source_id": envelope.ingest_source_id,
            "msg_key_namespace": item.msg_key_namespace,
            "msg_key": item.msg_key,
            "item_index": _ESP_QUEUE_R20_ITEM_INDEX,
        },
    ).fetchone()
    if key is None:
        raise LookupError("existing R20 key was not found after conflict")

    original_receipt_id, original_receipt_month, _delivery_count, original_outcome = key
    if original_receipt_id is None or original_receipt_month is None:
        raise LookupError("original receipt for R20 key was not found")

    original_item = _load_item_for_r20(
        conn,
        ingest_source_id=envelope.ingest_source_id,
        msg_key_namespace=item.msg_key_namespace,
        msg_key=item.msg_key,
        receipt_id=original_receipt_id,
        receipt_partition_month=original_receipt_month,
    )
    original_hash = esp_queue_immutable_v1(original_item)

    if original_hash == current_hash:
        updated = conn.execute(
            """
            UPDATE ingest_message_keys
            SET
                last_received_at = GREATEST(
                    COALESCE(last_received_at, %(received_at)s),
                    %(received_at)s
                ),
                delivery_count = COALESCE(delivery_count, 1) + 1
            WHERE ingest_source_id = %(ingest_source_id)s
              AND msg_key_namespace = %(msg_key_namespace)s
              AND msg_key = %(msg_key)s
              AND item_index = %(item_index)s
            """,
            {
                "received_at": envelope.server_received_at,
                "ingest_source_id": envelope.ingest_source_id,
                "msg_key_namespace": item.msg_key_namespace,
                "msg_key": item.msg_key,
                "item_index": _ESP_QUEUE_R20_ITEM_INDEX,
            },
        )
        _require_one_row(updated, "ingest_message_keys delivery_count update")
        receipt_status = "duplicate_delivery"
    else:
        receipt_status = "content_mismatch"

    if receipt_status == "duplicate_delivery":
        original_raw = attach_duplicate_delivery_raw(
            conn, original_receipt_id, original_receipt_month
        )
        capture = estimate_capture_time(conn, envelope, item)
        updated_receipt = conn.execute(
            """
            UPDATE ingest_receipts
            SET status = %(status)s,
                raw_telegram_id = %(raw_telegram_id)s,
                raw_partition_month = %(raw_partition_month)s,
                captured_at_est = %(captured_at_est)s,
                time_source = %(time_source)s,
                time_uncertainty_ms = %(time_uncertainty_ms)s,
                time_flags = %(time_flags)s
            WHERE id = %(receipt_id)s
              AND partition_month = %(receipt_partition_month)s
            """,
            {
                "status": receipt_status,
                "raw_telegram_id": original_raw[0],
                "raw_partition_month": original_raw[1],
                "captured_at_est": capture.captured_at_est,
                "time_source": capture.time_source,
                "time_uncertainty_ms": capture.time_uncertainty_ms,
                "time_flags": list(capture.time_flags) if capture.time_flags else None,
                "receipt_id": receipt_id,
                "receipt_partition_month": receipt_month,
            },
        )
    else:
        updated_receipt = conn.execute(
            """
            UPDATE ingest_receipts
            SET status = %(status)s
            WHERE id = %(receipt_id)s
              AND partition_month = %(receipt_partition_month)s
            """,
            {
                "status": receipt_status,
                "receipt_id": receipt_id,
                "receipt_partition_month": receipt_month,
            },
        )
    _require_one_row(updated_receipt, "ingest_receipts status update")
    return EvaluationResult(
        payload_id,
        payload_partition_month,
        item.index,
        receipt_id,
        receipt_month,
        receipt_status,
        False,
        original_outcome,
        original_receipt_id,
        original_receipt_month,
    )


def _load_item_for_r20(
    conn,
    *,
    ingest_source_id,
    msg_key_namespace,
    msg_key,
    receipt_id,
    receipt_partition_month,
):
    """Load the original item bound to an R20 key; abort on any identity mismatch."""

    row = conn.execute(
        """
        SELECT
            payload_id,
            payload_partition_month,
            item_index,
            ingest_source_id,
            msg_key,
            msg_key_namespace
        FROM ingest_receipts
        WHERE id = %(receipt_id)s
          AND partition_month = %(receipt_partition_month)s
        """,
        {
            "receipt_id": receipt_id,
            "receipt_partition_month": receipt_partition_month,
        },
    ).fetchone()
    if row is None:
        raise LookupError("original receipt for R20 key was not found")

    (
        payload_id,
        payload_month,
        item_index,
        receipt_source_id,
        receipt_msg_key,
        receipt_namespace,
    ) = row

    if (
        receipt_source_id != ingest_source_id
        or receipt_namespace != msg_key_namespace
        or receipt_msg_key != msg_key
    ):
        raise LookupError("original receipt identity does not match R20 key")

    if payload_id is None or payload_month is None or item_index is None:
        raise LookupError("original receipt is missing payload binding")

    envelope = load_envelope(conn, payload_id, payload_month)
    if envelope.ingest_source_id != ingest_source_id:
        raise LookupError("original payload source does not match R20 key")

    item = next(
        (candidate for candidate in envelope.items if candidate.index == item_index),
        None,
    )
    if item is None:
        raise LookupError("original payload item for R20 key was not found")

    if item.msg_key != msg_key or item.msg_key_namespace != msg_key_namespace:
        raise LookupError("original payload item identity does not match R20 key")

    if item.proof_basis != _ESP_QUEUE_PROOF_BASIS:
        raise LookupError(
            "original payload item proof_basis is not esp_queue_v1"
        )

    return item


def _require_one_row(result, what):
    count = result.rowcount
    if count != 1:
        raise RuntimeError(f"{what} affected {count} rows; expected exactly 1")


def _duplicate_msg_key_identities(envelope):
    counts = {}
    for candidate in envelope.items:
        identity = _identity(candidate.msg_key, candidate.msg_key_namespace)
        if identity is None:
            continue
        counts[identity] = counts.get(identity, 0) + 1
    return frozenset(identity for identity, count in counts.items() if count > 1)


def _lock_tx1_item(conn, payload_id, payload_partition_month, item_index):
    conn.execute(
        _ADVISORY_LOCK_SQL,
        {
            "payload_id": payload_id,
            "payload_partition_month": payload_partition_month,
            "item_index": item_index,
        },
    )


def _load_existing_receipt(conn, payload_id, payload_partition_month, item_index):
    return conn.execute(
        """
        SELECT
            id,
            partition_month,
            status,
            ingest_source_id,
            msg_key,
            msg_key_namespace
        FROM ingest_receipts
        WHERE payload_id = %(payload_id)s
          AND payload_partition_month = %(payload_partition_month)s
          AND item_index = %(item_index)s
        """,
        {
            "payload_id": payload_id,
            "payload_partition_month": payload_partition_month,
            "item_index": item_index,
        },
    ).fetchone()


def _result_from_existing_receipt(
    conn, payload_id, payload_partition_month, item_index, receipt
):
    receipt_id, receipt_month, receipt_status, ingest_source_id, msg_key, msg_key_namespace = (
        receipt
    )
    stored = conn.execute(
        """
        SELECT proof_basis, msg_key, msg_key_namespace, message_kind
        FROM ingest_payload_items
        WHERE payload_id = %(payload_id)s
          AND payload_partition_month = %(payload_partition_month)s
          AND item_index = %(item_index)s
        """,
        {
            "payload_id": payload_id,
            "payload_partition_month": payload_partition_month,
            "item_index": item_index,
        },
    ).fetchone()
    if stored is None:
        raise LookupError("stored item was not found")
    proof_basis, item_msg_key, item_namespace, _message_kind = stored

    # Integrity first: disagreeing filled fields are permanent corruption, not a merge.
    envelope = load_envelope(conn, payload_id, payload_partition_month)
    if ingest_source_id != envelope.ingest_source_id:
        raise LookupError("receipt ingest_source_id does not match stored envelope")
    item_msg_key = _require_agreeing_optional(
        msg_key, item_msg_key, "msg_key"
    )
    item_namespace = _require_agreeing_optional(
        msg_key_namespace, item_namespace, "msg_key_namespace"
    )

    # S3 must be re-checked on short-circuit: never read R20 for in-envelope duplicates.
    identity = _identity(item_msg_key, item_namespace)
    if identity is not None and identity in _duplicate_msg_key_identities(envelope):
        return _result_without_key(
            payload_id,
            payload_partition_month,
            item_index,
            receipt_id,
            receipt_month,
            receipt_status,
            receipt_status,
        )

    if not _allows_r20(proof_basis, item_msg_key, item_namespace):
        return _result_without_key(
            payload_id,
            payload_partition_month,
            item_index,
            receipt_id,
            receipt_month,
            receipt_status,
            receipt_status,
        )

    key = conn.execute(
        """
        SELECT receipt_id, receipt_partition_month, outcome
        FROM ingest_message_keys
        WHERE ingest_source_id = %(ingest_source_id)s
          AND msg_key_namespace = %(msg_key_namespace)s
          AND msg_key = %(msg_key)s
          AND item_index = %(item_index)s
        """,
        {
            "ingest_source_id": ingest_source_id,
            "msg_key_namespace": item_namespace,
            "msg_key": item_msg_key,
            "item_index": _ESP_QUEUE_R20_ITEM_INDEX,
        },
    ).fetchone()
    if key is None:
        return _result_without_key(
            payload_id,
            payload_partition_month,
            item_index,
            receipt_id,
            receipt_month,
            receipt_status,
            receipt_status,
        )

    original_receipt_id, original_receipt_month, outcome = key
    if original_receipt_id is None or original_receipt_month is None:
        raise LookupError("original receipt for R20 key was not found")

    # Reuse the conflict-path integrity checks; short-circuit must not trust a
    # dangling or rewritten R20 pointer.
    _load_item_for_r20(
        conn,
        ingest_source_id=ingest_source_id,
        msg_key_namespace=item_namespace,
        msg_key=item_msg_key,
        receipt_id=original_receipt_id,
        receipt_partition_month=original_receipt_month,
    )

    first_delivery = (
        original_receipt_id == receipt_id
        and original_receipt_month == receipt_month
    )
    return EvaluationResult(
        payload_id,
        payload_partition_month,
        item_index,
        receipt_id,
        receipt_month,
        receipt_status,
        first_delivery,
        outcome,
        original_receipt_id,
        original_receipt_month,
    )


def _require_agreeing_optional(receipt_value, item_value, field_name):
    """Return the agreed optional identity field; abort if both are set and differ."""

    if (
        receipt_value is not None
        and item_value is not None
        and receipt_value != item_value
    ):
        raise LookupError(
            f"receipt and payload item {field_name} disagree"
        )
    if item_value is not None:
        return item_value
    return receipt_value


def _allows_r20(proof_basis, msg_key, msg_key_namespace):
    """O1 R20 gate: esp_queue_v1 + mqtt namespace + valid msg_key."""

    if proof_basis != _ESP_QUEUE_PROOF_BASIS:
        return False
    if msg_key_namespace != "mqtt":
        return False
    if _identity(msg_key, msg_key_namespace) is None:
        return False
    return True


def _r20_message_kind(message_kind):
    """Map item kind to ``ingest_message_keys.message_kind``, or None if unmappable."""

    return _KEY_MESSAGE_KIND.get(message_kind)


def _identity(msg_key, msg_key_namespace):
    if not isinstance(msg_key, str) or not msg_key.strip():
        return None
    if not isinstance(msg_key_namespace, str) or not msg_key_namespace.strip():
        return None
    return msg_key_namespace, msg_key


def _require_collector(conn):
    role = conn.execute("SELECT current_user").fetchone()[0]
    if role != "sjv_collector":
        raise PermissionError("evaluate_item runs only as sjv_collector")


def _persist_first_telegram(conn, envelope, item, receipt_id, receipt_month):
    persisted = persist_evaluated_telegram(conn, envelope, item, persist=True)
    if persisted is None:
        raise RuntimeError("telegram persist disappeared after CRC preview")
    apply_receipt_telegram_fields(conn, receipt_id, receipt_month, persisted)
    if persisted.dedup_candidates:
        insert_dedup_candidates(
            conn,
            receipt_id,
            receipt_month,
            persisted.dedup_candidates,
        )
    return persisted.receipt_status, persisted.receipt_status


def _insert_receipt(
    conn,
    envelope,
    item,
    payload_id,
    payload_partition_month,
    status,
):
    source_time = item.source_time
    frame = item.frame
    row = conn.execute(
        """
        INSERT INTO ingest_receipts (
            partition_month, server_received_at, payload_id, payload_partition_month,
            content_hash, item_index, ingest_source_id, endpoint_id, device_id,
            message_kind, msg_key, msg_key_namespace, external_message_id,
            transport, device_rx_unix_ms, rx_instance_id, rx_boot, rx_uptime_ms,
            age_ms, tx_at, tx_uptime_ms, rssi, frame_format, original_frame, status
        ) VALUES (
            date_trunc('month', %(received_at)s AT TIME ZONE 'UTC')::date,
            %(received_at)s, %(payload_id)s, %(payload_partition_month)s,
            sha256(%(original)s), %(item_index)s, %(ingest_source_id)s,
            %(endpoint_id)s, %(device_id)s, %(message_kind)s, %(msg_key)s,
            %(msg_key_namespace)s, %(external_message_id)s, %(transport)s,
            %(device_rx_unix_ms)s, %(rx_instance_id)s, %(rx_boot)s,
            %(rx_uptime_ms)s, %(age_ms)s, %(tx_at)s, %(tx_uptime_ms)s,
            %(rssi)s, %(frame_format)s, %(original_frame)s, %(status)s
        )
        RETURNING id, partition_month
        """,
        {
            "received_at": envelope.server_received_at,
            "payload_id": payload_id,
            "payload_partition_month": payload_partition_month,
            "original": item.original,
            "item_index": item.index,
            "ingest_source_id": envelope.ingest_source_id,
            "endpoint_id": envelope.endpoint_id,
            "device_id": envelope.device_id,
            "message_kind": (
                item.message_kind
                if item.message_kind in _RECEIPT_MESSAGE_KINDS
                else None
            ),
            "msg_key": item.msg_key,
            "msg_key_namespace": item.msg_key_namespace,
            "external_message_id": item.external_message_id,
            "transport": (
                envelope.transport
                if envelope.transport in _RECEIPT_TRANSPORTS
                else None
            ),
            "device_rx_unix_ms": None if source_time is None else source_time.device_rx_unix_ms,
            "rx_instance_id": None if source_time is None else source_time.rx_instance_id,
            "rx_boot": None if source_time is None else source_time.rx_boot,
            "rx_uptime_ms": None if source_time is None else source_time.rx_uptime_ms,
            "age_ms": None if source_time is None else source_time.age_ms,
            "tx_at": None if source_time is None else source_time.tx_at,
            "tx_uptime_ms": None if source_time is None else source_time.tx_uptime_ms,
            "rssi": None if frame is None else frame.rssi,
            "frame_format": None if frame is None else frame.frame_format,
            "original_frame": None if frame is None else frame.original,
            "status": status,
        },
    ).fetchone()
    return row[0], row[1]


def _result_without_key(
    payload_id,
    payload_partition_month,
    item_index,
    receipt_id,
    receipt_month,
    status,
    outcome,
):
    return EvaluationResult(
        payload_id,
        payload_partition_month,
        item_index,
        receipt_id,
        receipt_month,
        status,
        True,
        outcome,
        receipt_id,
        receipt_month,
    )
