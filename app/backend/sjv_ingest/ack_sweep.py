"""ACK recovery candidate discovery (T3-C.2a).

Read-only selection of terminal ESP telegrams payloads for later
``build_application_ack`` (T3-C.2b). No TX1/TX2, no ACK build, no MQTT.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

ESP_MQTT_ENDPOINT_CODE = "esp-mqtt"
_MESSAGE_KIND_TELEGRAMS = "raw_wmbus"
_NAMESPACE_MQTT = "mqtt"

_CANDIDATES_SQL = """
SELECT
  p.id AS payload_id,
  p.partition_month,
  p.device_id,
  d.code AS device_code,
  p.ingest_source_id,
  p.endpoint_id,
  p.received_at
FROM ingest_payloads AS p
INNER JOIN ingest_endpoints AS e
  ON e.id = p.endpoint_id
 AND e.code = %(endpoint_code)s
 AND e.transport = 'mqtt'
INNER JOIN ingest_sources AS s
  ON s.id = p.ingest_source_id
 AND s.kind = 'device'
 AND s.device_id = p.device_id
INNER JOIN devices AS d
  ON d.id = p.device_id
WHERE p.partition_month = %(partition_month)s
  AND p.transport = 'mqtt'
  AND p.device_id IS NOT NULL
  AND EXISTS (
    SELECT 1
    FROM ingest_payload_items AS i
    WHERE i.payload_id = p.id
      AND i.payload_partition_month = p.partition_month
  )
  AND NOT EXISTS (
    SELECT 1
    FROM ingest_payload_items AS i
    WHERE i.payload_id = p.id
      AND i.payload_partition_month = p.partition_month
      AND i.message_kind IS DISTINCT FROM %(message_kind)s
  )
  AND NOT EXISTS (
    SELECT 1
    FROM ingest_payload_items AS i
    WHERE i.payload_id = p.id
      AND i.payload_partition_month = p.partition_month
      AND i.msg_key_namespace IS DISTINCT FROM %(msg_key_namespace)s
  )
  AND NOT EXISTS (
    SELECT 1
    FROM ingest_payload_items AS i
    WHERE i.payload_id = p.id
      AND i.payload_partition_month = p.partition_month
      AND NOT EXISTS (
        SELECT 1
        FROM ingest_receipts AS r
        WHERE r.payload_id = i.payload_id
          AND r.payload_partition_month = i.payload_partition_month
          AND r.item_index = i.item_index
          AND r.partition_month = i.partition_month
      )
  )
  AND (
    %(after_payload_id)s::bigint IS NULL
    OR p.id > %(after_payload_id)s::bigint
  )
ORDER BY p.id
LIMIT %(batch_size)s
"""


@dataclass(frozen=True)
class AckSweepCandidate:
    """One terminal ESP telegrams delivery identity for ACK rebuild."""

    payload_id: int
    partition_month: date
    device_id: int
    device_code: str
    ingest_source_id: int
    endpoint_id: int
    received_at: datetime


def fetch_ack_candidates(
    conn,
    partition_month,
    *,
    after_payload_id=None,
    batch_size=100,
) -> tuple[AckSweepCandidate, ...]:
    """Return a read-only page of ACK-rebuild candidates for one month.

    Identity is always ``(payload_id, partition_month)``. Completeness is
    ``NOT EXISTS`` unfinished items (at least one matching receipt each).
    Duplicate receipts for one item are not collapsed here; ``build_application_ack``
    remains the fail-closed authority (T3-C.2b).
    """

    month = _require_partition_month(partition_month)
    size = _require_positive_int(batch_size, "batch_size")
    after = _require_optional_nonnegative_int(after_payload_id, "after_payload_id")

    rows = conn.execute(
        _CANDIDATES_SQL,
        {
            "endpoint_code": ESP_MQTT_ENDPOINT_CODE,
            "partition_month": month,
            "message_kind": _MESSAGE_KIND_TELEGRAMS,
            "msg_key_namespace": _NAMESPACE_MQTT,
            "after_payload_id": after,
            "batch_size": size,
        },
    ).fetchall()
    return tuple(_candidate_from_row(row) for row in rows)


def _candidate_from_row(row) -> AckSweepCandidate:
    (
        payload_id,
        partition_month,
        device_id,
        device_code,
        ingest_source_id,
        endpoint_id,
        received_at,
    ) = row
    return AckSweepCandidate(
        payload_id=payload_id,
        partition_month=partition_month,
        device_id=device_id,
        device_code=device_code,
        ingest_source_id=ingest_source_id,
        endpoint_id=endpoint_id,
        received_at=received_at,
    )


def _require_partition_month(value) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError("partition_month must be a datetime.date (first of month)")
    if value.day != 1:
        raise ValueError(
            f"partition_month must be the first day of a month, got {value.isoformat()}"
        )
    return value


def _require_positive_int(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be a positive int, not bool")
    if value < 1:
        raise ValueError(f"{name} must be >= 1")
    return value


def _require_optional_nonnegative_int(value, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be a non-negative int or None, not bool")
    if value < 0:
        raise ValueError(f"{name} must be >= 0")
    return value
