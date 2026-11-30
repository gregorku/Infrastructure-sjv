"""Load a DeliverySnapshot for one TX1 delivery and build Application ACK.

Read-only. Does not INSERT/UPDATE/DELETE, does not publish MQTT, and does not
decide ACK statuses — that stays in ``decide_application_ack``.

R20 eligibility follows the evaluator O1 gate (``proof_basis = esp_queue_v1``,
``msg_key_namespace = mqtt``, valid identity). R20 ``item_index`` is always 0;
TX1 ``ingest_payload_items.item_index`` is the envelope position and is never
used as the R20 key component.
"""

from __future__ import annotations

from datetime import date

from sjv_ingest.ack import (
    DeliveryItemSnapshot,
    DeliverySnapshot,
    decide_application_ack,
)
from sjv_ingest.evaluator import (
    _ESP_QUEUE_R20_ITEM_INDEX,
    _allows_r20,
    _identity,
    _load_item_for_r20,
)

# ``ingest_receipts.status`` CHECK enum (metadata + migration 0005).
# Presence of a receipt row means TX2 for that TX1 item has committed; there is
# no non-terminal receipt status in the schema. Unknown strings fail closed.
_RECEIPT_STATUSES = frozenset(
    (
        "new_telegram",
        "duplicate",
        "probable_duplicate",
        "needs_review",
        "duplicate_delivery",
        "content_mismatch",
        "uncertain",
        "id_collision",
        "suspect_replay",
        "unknown_meter",
        "unknown_device",
        "crc_error",
        "invalid",
        "too_old",
        "accepted",
        "unresolved",
        "conflict",
    )
)

_ITEMS_WITH_RECEIPTS_SQL = """
WITH payload AS (
    SELECT id, partition_month, ingest_source_id
    FROM ingest_payloads
    WHERE id = %(payload_id)s
      AND partition_month = %(partition_month)s
),
items AS (
    SELECT
        i.item_index,
        i.msg_key,
        i.msg_key_namespace,
        i.proof_basis,
        p.ingest_source_id,
        i.payload_id,
        i.payload_partition_month
    FROM ingest_payload_items AS i
    INNER JOIN payload AS p
        ON i.payload_id = p.id
       AND i.payload_partition_month = p.partition_month
),
receipt_agg AS (
    SELECT
        r.payload_id,
        r.payload_partition_month,
        r.item_index,
        count(*)::integer AS receipt_count,
        min(r.id) AS receipt_id,
        min(r.partition_month) AS receipt_partition_month,
        min(r.status) AS receipt_status,
        min(r.payload_id) AS bound_payload_id,
        min(r.payload_partition_month) AS bound_payload_partition_month,
        min(r.item_index) AS bound_item_index
    FROM ingest_receipts AS r
    INNER JOIN payload AS p
        ON r.payload_id = p.id
       AND r.payload_partition_month = p.partition_month
    GROUP BY r.payload_id, r.payload_partition_month, r.item_index
)
SELECT
    i.item_index,
    i.msg_key,
    i.msg_key_namespace,
    i.proof_basis,
    i.ingest_source_id,
    i.payload_id,
    i.payload_partition_month,
    ra.receipt_count,
    ra.receipt_id,
    ra.receipt_partition_month,
    ra.receipt_status,
    ra.bound_payload_id,
    ra.bound_payload_partition_month,
    ra.bound_item_index
FROM items AS i
LEFT JOIN receipt_agg AS ra
    ON ra.payload_id = i.payload_id
   AND ra.payload_partition_month = i.payload_partition_month
   AND ra.item_index = i.item_index
ORDER BY i.item_index
"""

_R20_SQL = """
SELECT outcome, receipt_id, receipt_partition_month
FROM ingest_message_keys
WHERE ingest_source_id = %(ingest_source_id)s
  AND msg_key_namespace = %(msg_key_namespace)s
  AND msg_key = %(msg_key)s
  AND item_index = %(item_index)s
"""


class DeliverySnapshotError(LookupError):
    """Stored delivery state is missing, inconsistent, or not ACK-loadable."""


def load_delivery_terminal_state(conn, payload_id, partition_month) -> DeliverySnapshot:
    """Load the terminal TX2 projection of one TX1 delivery.

    Identity is ``(payload_id, partition_month)`` matching ``ingest_payloads``.
    Returns a ``DeliverySnapshot`` for ``decide_application_ack``. Items without
    a committed receipt have ``receipt_status=None`` (incomplete TX2).

    Raises:
        LookupError / DeliverySnapshotError: payload missing, inconsistent
            receipt binding, multiple receipts for one TX1 item, R20 original
            receipt missing/mismatched identity (via ``_load_item_for_r20``),
            unknown receipt status, or missing ``msg_key`` /
            ``msg_key_namespace`` on an item.

    This function only SELECTs. It does not open or commit a transaction and
    does not change isolation; callers that need a frozen multi-statement view
    should hold their own transaction (e.g. REPEATABLE READ) around the call.
    The items+receipts projection is one statement so those rows are consistent
    with each other under default READ COMMITTED.
    """

    payload = conn.execute(
        """
        SELECT ingest_source_id
        FROM ingest_payloads
        WHERE id = %(payload_id)s AND partition_month = %(partition_month)s
        """,
        {"payload_id": payload_id, "partition_month": partition_month},
    ).fetchone()
    if payload is None:
        raise DeliverySnapshotError(
            f"stored payload was not found: "
            f"payload_id={payload_id!r} partition_month={partition_month!r}"
        )

    rows = conn.execute(
        _ITEMS_WITH_RECEIPTS_SQL,
        {"payload_id": payload_id, "partition_month": partition_month},
    ).fetchall()

    duplicate_identities = _duplicate_msg_key_identities(rows)
    snapshots: list[DeliveryItemSnapshot] = []
    for row in rows:
        snapshots.append(
            _item_snapshot(conn, row, duplicate_identities=duplicate_identities)
        )
    return DeliverySnapshot(items=tuple(snapshots))


def build_application_ack(conn, payload_id, partition_month):
    """Load delivery state and decide Application ACK for one TX1 delivery.

    Returns ``ApplicationAck`` when every item has a terminal receipt, or
    ``None`` when any item still lacks TX2 (incomplete delivery). Does not
    publish or write. Decision priorities stay in ``decide_application_ack``.
    """

    snapshot = load_delivery_terminal_state(conn, payload_id, partition_month)
    return decide_application_ack(snapshot)


def _item_snapshot(conn, row, *, duplicate_identities):
    (
        item_index,
        msg_key,
        msg_key_namespace,
        proof_basis,
        ingest_source_id,
        payload_id,
        payload_partition_month,
        receipt_count,
        _receipt_id,
        receipt_partition_month,
        receipt_status,
        bound_payload_id,
        bound_payload_partition_month,
        bound_item_index,
    ) = row

    if not isinstance(msg_key, str) or not msg_key.strip():
        raise DeliverySnapshotError(
            f"item_index={item_index} has no usable msg_key for application ACK"
        )
    if not isinstance(msg_key_namespace, str) or not msg_key_namespace.strip():
        raise DeliverySnapshotError(
            f"item_index={item_index} has no usable msg_key_namespace "
            "for application ACK"
        )

    status = _receipt_status_or_none(
        item_index=item_index,
        receipt_count=receipt_count,
        receipt_status=receipt_status,
        receipt_partition_month=receipt_partition_month,
        payload_id=payload_id,
        payload_partition_month=payload_partition_month,
        bound_payload_id=bound_payload_id,
        bound_payload_partition_month=bound_payload_partition_month,
        bound_item_index=bound_item_index,
    )

    r20_outcome = None
    identity = _identity(msg_key, msg_key_namespace)
    # S3: never attach R20 outcome for in-envelope duplicate identities.
    # Evaluator also skips R20 for S3; ACK still aggregates invalid via decide.
    if (
        status is not None
        and identity is not None
        and identity not in duplicate_identities
        and _allows_r20(proof_basis, msg_key, msg_key_namespace)
    ):
        r20_outcome = _load_r20_outcome(
            conn,
            ingest_source_id=ingest_source_id,
            msg_key_namespace=msg_key_namespace,
            msg_key=msg_key,
        )

    return DeliveryItemSnapshot(
        item_index=item_index,
        msg_key=msg_key,
        msg_key_namespace=msg_key_namespace,
        receipt_status=status,
        r20_outcome=r20_outcome,
    )


def _receipt_status_or_none(
    *,
    item_index,
    receipt_count,
    receipt_status,
    receipt_partition_month,
    payload_id,
    payload_partition_month,
    bound_payload_id,
    bound_payload_partition_month,
    bound_item_index,
):
    if receipt_count is None or receipt_count == 0:
        return None
    if receipt_count != 1:
        raise DeliverySnapshotError(
            f"item_index={item_index} has {receipt_count} receipts for "
            f"(payload_id={payload_id}, partition_month={payload_partition_month}); "
            "expected exactly one"
        )
    if (
        bound_payload_id != payload_id
        or bound_payload_partition_month != payload_partition_month
        or bound_item_index != item_index
    ):
        raise DeliverySnapshotError(
            f"receipt binding disagrees with payload item "
            f"item_index={item_index}: "
            f"bound=({bound_payload_id!r}, {bound_payload_partition_month!r}, "
            f"{bound_item_index!r})"
        )
    if receipt_partition_month != payload_partition_month:
        raise DeliverySnapshotError(
            f"receipt partition_month {receipt_partition_month!r} does not match "
            f"payload_partition_month {payload_partition_month!r} "
            f"for item_index={item_index}"
        )
    if receipt_status not in _RECEIPT_STATUSES:
        raise DeliverySnapshotError(
            f"unknown or invalid receipt status {receipt_status!r} "
            f"for item_index={item_index}"
        )
    return receipt_status


def _load_r20_outcome(conn, *, ingest_source_id, msg_key_namespace, msg_key):
    key = conn.execute(
        _R20_SQL,
        {
            "ingest_source_id": ingest_source_id,
            "msg_key_namespace": msg_key_namespace,
            "msg_key": msg_key,
            "item_index": _ESP_QUEUE_R20_ITEM_INDEX,
        },
    ).fetchone()
    if key is None:
        return None

    outcome, original_receipt_id, original_receipt_month = key
    if original_receipt_id is None or original_receipt_month is None:
        raise DeliverySnapshotError(
            "R20 key is missing original receipt pointer for "
            f"({msg_key_namespace!r}, {msg_key!r})"
        )
    if not isinstance(original_receipt_month, date):
        raise DeliverySnapshotError(
            "R20 receipt_partition_month has unexpected type "
            f"{type(original_receipt_month)!r}"
        )

    # Same identity rule as evaluate_item short-circuit / conflict path.
    try:
        _load_item_for_r20(
            conn,
            ingest_source_id=ingest_source_id,
            msg_key_namespace=msg_key_namespace,
            msg_key=msg_key,
            receipt_id=original_receipt_id,
            receipt_partition_month=original_receipt_month,
        )
    except LookupError as exc:
        raise DeliverySnapshotError(
            "R20 original receipt identity does not match key "
            f"({msg_key_namespace!r}, {msg_key!r}): {exc}"
        ) from exc

    if outcome is None:
        raise DeliverySnapshotError(
            f"R20 key has NULL outcome for ({msg_key_namespace!r}, {msg_key!r})"
        )
    return outcome


def _duplicate_msg_key_identities(rows):
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        # SELECT order: item_index, msg_key, msg_key_namespace, ...
        identity = _identity(row[1], row[2])
        if identity is None:
            continue
        counts[identity] = counts.get(identity, 0) + 1
    return frozenset(
        identity for identity, count in counts.items() if count > 1
    )
