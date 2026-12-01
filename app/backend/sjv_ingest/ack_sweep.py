"""ACK recovery candidate discovery and read-only sweep (T3-C.2a / T3-C.2b).

T3-C.2a: ``fetch_ack_candidates`` selects terminal ESP telegrams payloads.
T3-C.2b: discover existing ``ingest_payloads`` month partitions and call
``build_application_ack`` for each candidate. No TX1/TX2, no MQTT, no writes.

Callers that need a frozen multi-statement view should open their own
transaction (e.g. REPEATABLE READ). This module does not begin/commit/rollback.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime

import psycopg

from sjv_ingest.ack import ApplicationAck, ApplicationAckError
from sjv_ingest.ack_loader import DeliverySnapshotError, build_application_ack

logger = logging.getLogger("sjv_ingest.ack_sweep")

ESP_MQTT_ENDPOINT_CODE = "esp-mqtt"
_MESSAGE_KIND_TELEGRAMS = "raw_wmbus"
_NAMESPACE_MQTT = "mqtt"
_PAYLOAD_PARTITION_NAME = re.compile(r"^ingest_payloads_p(\d{6})$")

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

_LIST_PAYLOAD_PARTITIONS_SQL = """
SELECT c.relname
FROM pg_catalog.pg_inherits AS i
INNER JOIN pg_catalog.pg_class AS c
  ON c.oid = i.inhrelid
INNER JOIN pg_catalog.pg_class AS parent
  ON parent.oid = i.inhparent
INNER JOIN pg_catalog.pg_namespace AS n
  ON n.oid = parent.relnamespace
WHERE n.nspname = 'public'
  AND parent.relname = 'ingest_payloads'
  AND parent.relkind = 'p'
  AND c.relkind IN ('r', 'p')
  AND c.relname ~ '^ingest_payloads_p[0-9]{6}$'
ORDER BY c.relname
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


@dataclass
class AckSweepMetrics:
    """Aggregated read-only sweep counters (T3-C.2b)."""

    months: int = 0
    candidates: int = 0
    built: int = 0
    incomplete: int = 0
    candidate_errors: int = 0
    month_results: list[AckSweepMonthResult] = field(default_factory=list)


@dataclass(frozen=True)
class AckSweepMonthResult:
    """Per-month counters for one ``sweep_ack_month`` invocation."""

    partition_month: date
    candidates: int
    built: int
    incomplete: int
    candidate_errors: int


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
    remains the fail-closed authority.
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


def list_ack_sweep_months(conn) -> tuple[date, ...]:
    """Return existing ``ingest_payloads`` partition months ascending.

    Discovers direct children of ``public.ingest_payloads`` whose names match
    ``ingest_payloads_pYYYYMM``. No retention cutoff is applied — retention is
    a separate concern. Empty catalog → empty tuple.
    """

    rows = conn.execute(_LIST_PAYLOAD_PARTITIONS_SQL).fetchall()
    months: list[date] = []
    seen: set[date] = set()
    for (relname,) in rows:
        month = _partition_name_to_month(relname)
        if month is None or month in seen:
            continue
        seen.add(month)
        months.append(month)
    months.sort()
    return tuple(months)


def sweep_ack_month(
    conn,
    partition_month,
    *,
    batch_size=100,
) -> AckSweepMonthResult:
    """Build Application ACK for all candidates in one partition month.

    Read-only. Does not publish MQTT. Candidate-domain failures are counted and
    skipped; ``psycopg.Error`` propagates and aborts the month/run.
    """

    month = _require_partition_month(partition_month)
    size = _require_positive_int(batch_size, "batch_size")
    candidates = 0
    built = 0
    incomplete = 0
    candidate_errors = 0
    after: int | None = None

    while True:
        try:
            page = fetch_ack_candidates(
                conn,
                month,
                after_payload_id=after,
                batch_size=size,
            )
        except psycopg.Error:
            raise

        if not page:
            break

        for candidate in page:
            candidates += 1
            try:
                ack = build_application_ack(
                    conn,
                    candidate.payload_id,
                    candidate.partition_month,
                )
            except psycopg.Error:
                raise
            except (DeliverySnapshotError, ApplicationAckError) as exc:
                candidate_errors += 1
                logger.error(
                    "event=candidate_error payload_id=%s partition_month=%s "
                    "error_type=%s error=%s",
                    candidate.payload_id,
                    candidate.partition_month.isoformat(),
                    type(exc).__name__,
                    exc,
                )
                continue

            if ack is None:
                incomplete += 1
            elif isinstance(ack, ApplicationAck):
                built += 1
            else:
                candidate_errors += 1

        after = page[-1].payload_id
        if len(page) < size:
            break

    return AckSweepMonthResult(
        partition_month=month,
        candidates=candidates,
        built=built,
        incomplete=incomplete,
        candidate_errors=candidate_errors,
    )


def sweep_ack_run(conn, *, batch_size=100) -> AckSweepMetrics:
    """Sweep every existing ``ingest_payloads`` month partition ascending.

    Uses ``list_ack_sweep_months`` (not TX1 recovery hot-path months). Does not
    open or commit a transaction.
    """

    size = _require_positive_int(batch_size, "batch_size")
    metrics = AckSweepMetrics()
    try:
        months = list_ack_sweep_months(conn)
    except psycopg.Error:
        raise

    for month in months:
        month_result = sweep_ack_month(conn, month, batch_size=size)
        metrics.months += 1
        metrics.candidates += month_result.candidates
        metrics.built += month_result.built
        metrics.incomplete += month_result.incomplete
        metrics.candidate_errors += month_result.candidate_errors
        metrics.month_results.append(month_result)
    return metrics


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


def _partition_name_to_month(relname: object) -> date | None:
    if not isinstance(relname, str):
        return None
    match = _PAYLOAD_PARTITION_NAME.fullmatch(relname)
    if match is None:
        return None
    stamp = match.group(1)
    year = int(stamp[0:4])
    month = int(stamp[4:6])
    if month < 1 or month > 12:
        return None
    try:
        return date(year, month, 1)
    except ValueError:
        # e.g. year 0000 / out-of-range datetime.date years
        return None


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
