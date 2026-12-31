"""Strict radio ingress filter for SJV-owned meters.

Only currently installed, active, pre-registered meters may enter the normal
ingest path. Unknown foreign W-MBus traffic is rejected before an ingest
envelope is created and MUST NOT create permanent per-meter rows (R7).

Identity match is manufacturer (DLL M-field → EN 13757 code) **and** canonical
A-field ``wmbus_id`` (reverse of received ``frame[4:8]``). Meters with NULL
``manufacturer_code`` never match radio ingress.

Historical meters remain in ``meters`` after replacement; receive permission
follows an open ``meter_installations`` row (``removed_at IS NULL``), not mere
registration.

ESP/receiver manufacturer allowlist only reduces uplink volume; this server
filter is authoritative. MUST NOT rely on ``unknown_meter_sightings`` for
unknown radio IDs.

Allowlist is always derived live from the database (no long-lived cache).
Database errors are fail-closed.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum

from sjv_ingest.ack import AckResult, ApplicationAck, APPLICATION_ACK_STATUSES
from sjv_ingest.contract import Item
from sjv_ingest.esp_queue_msg_key import parse_esp_queue_msg_key
from sjv_ingest.wmbus_dll import (
    canonical_wmbus_id_from_a_field,
    extract_wmbus_dll_identity,
)


class IngressDecision(str, Enum):
    ALLOW = "allow"
    REJECT_UNKNOWN = "reject_unknown"
    REJECT_NOT_CURRENT = "reject_not_current"
    REJECT_RETIRED = "reject_retired"


# Wire ACK literal for all ingress rejects (existing contract; drains ESP queue).
INGRESS_REJECT_ACK_STATUS = "unknown_meter"

assert INGRESS_REJECT_ACK_STATUS in APPLICATION_ACK_STATUSES


@dataclass(frozen=True)
class MeterIngressVerdict:
    decision: IngressDecision
    meter_id: int | None = None

    @property
    def allowed(self) -> bool:
        return self.decision is IngressDecision.ALLOW


@dataclass(frozen=True)
class RejectedIngressItem:
    """One telegram rejected before TX1; identified by queue ``msg_key``."""

    msg_key: str
    decision: IngressDecision


@dataclass
class AggregatedRejectStats:
    """Counters only — no W-MBus ID, frame, or meter_key."""

    unknown: int = 0
    not_current: int = 0
    retired: int = 0
    isolated: int = 0

    def record(self, decision: IngressDecision) -> None:
        if decision is IngressDecision.REJECT_UNKNOWN:
            self.unknown += 1
        elif decision is IngressDecision.REJECT_NOT_CURRENT:
            self.not_current += 1
        elif decision is IngressDecision.REJECT_RETIRED:
            self.retired += 1

    def record_isolated(self) -> None:
        self.isolated += 1

    @property
    def total_rejected(self) -> int:
        return self.unknown + self.not_current + self.retired


INGRESS_FAIL_CLOSED_UNCLASSIFIED = "UNCLASSIFIED"
INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED = "ALLOWLIST_LOOKUP_FAILED"
INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED = "ALLOWLIST_LOCKED_LOOKUP_FAILED"
INGRESS_FAIL_CLOSED_REJECTED_RAW_WMBUS_MISSING_MSG_KEY = (
    "REJECTED_RAW_WMBUS_MISSING_MSG_KEY"
)
ISOLATED_REJECT_REASON_CODE = INGRESS_FAIL_CLOSED_REJECTED_RAW_WMBUS_MISSING_MSG_KEY
INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED = (
    "ALLOWLIST_RACE_RETRIES_EXHAUSTED"
)
INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2 = "METER_ROW_DISAPPEARED_TX2"
INGRESS_FAIL_CLOSED_REASON_CODES = frozenset(
    {
        INGRESS_FAIL_CLOSED_UNCLASSIFIED,
        INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
        INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
        INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED,
        INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2,
    }
)


class IngressFailClosedError(RuntimeError):
    """Current allowlist cannot be read; must not accept telegrams."""

    def __init__(
        self,
        *args: object,
        reason_code: str = INGRESS_FAIL_CLOSED_UNCLASSIFIED,
    ) -> None:
        super().__init__(*args)
        if (
            isinstance(reason_code, str)
            and reason_code in INGRESS_FAIL_CLOSED_REASON_CODES
        ):
            self.reason_code = reason_code
        else:
            self.reason_code = INGRESS_FAIL_CLOSED_UNCLASSIFIED


class IngressStaleAllowError(Exception):
    """TX1 re-check failed after pre-classify (concurrent replacement)."""

    def __init__(self, rejected: tuple[RejectedIngressItem, ...]):
        self.rejected = rejected
        super().__init__(f"ingress allowlist raced for {len(rejected)} item(s)")


# Live lookup (no lock). Bind: manufacturer_code char(3), wmbus_id char(8).
SQL_METER_BY_IDENTITY_FOR_INGRESS = """
SELECT
    m.id,
    m.status,
    EXISTS (
        SELECT 1
          FROM meter_installations AS i
         WHERE i.meter_id = m.id
           AND i.removed_at IS NULL
    ) AS has_open_installation
  FROM meters AS m
 WHERE m.manufacturer_code = %s
   AND m.wmbus_id = %s
"""

# Locked lookup uses sjv_meter_ingress_lock: collector has no UPDATE on meters
# or meter_installations, and PostgreSQL requires UPDATE privilege for FOR SHARE.
SQL_METER_INGRESS_LOCK = """
SELECT meter_id, status, has_open_installation
  FROM sjv_meter_ingress_lock(%s, %s)
"""

# Permanent tables that MUST NOT receive unknown-radio writes under this policy.
FORBIDDEN_UNKNOWN_RADIO_TARGETS = frozenset(
    {
        "raw_telegrams",
        "meters",
        "meter_external_ids",
        "unknown_meter_sightings",
        "telegram_dedup_keys",
        "decode_queue",
        "decoded_observations",
        "meter_readings",
        "ingest_payloads",
        "ingest_payload_items",
        "ingest_receipts",
        "ingest_rejections",
        "ingest_message_keys",
    }
)


def classify_registered_meter(
    *,
    meter_id: int | None,
    status: str | None,
    has_open_installation: bool,
) -> MeterIngressVerdict:
    """Classify a lookup result (None meter_id ⇒ unknown / not registered)."""
    if meter_id is None:
        return MeterIngressVerdict(IngressDecision.REJECT_UNKNOWN)
    if status == "retired":
        return MeterIngressVerdict(IngressDecision.REJECT_RETIRED, meter_id=meter_id)
    if not has_open_installation:
        return MeterIngressVerdict(
            IngressDecision.REJECT_NOT_CURRENT, meter_id=meter_id
        )
    if status != "active":
        return MeterIngressVerdict(
            IngressDecision.REJECT_NOT_CURRENT, meter_id=meter_id
        )
    return MeterIngressVerdict(IngressDecision.ALLOW, meter_id=meter_id)


def classify_wmbus_row(row: tuple | None) -> MeterIngressVerdict:
    """Map a SQL_METER_BY_IDENTITY_FOR_INGRESS row to a verdict."""
    if row is None:
        return classify_registered_meter(
            meter_id=None, status=None, has_open_installation=False
        )
    meter_id, status, has_open = row[0], row[1], bool(row[2])
    return classify_registered_meter(
        meter_id=meter_id,
        status=status,
        has_open_installation=has_open,
    )


def _identity_key(manufacturer_code: str, wmbus_id: str) -> str:
    return f"{manufacturer_code}:{wmbus_id}"


@dataclass
class InMemoryMeterRegistry:
    """Test double: registered meters and open installations."""

    meters: dict[str, dict] = field(default_factory=dict)

    def register(
        self,
        wmbus_id: str,
        *,
        meter_id: int,
        status: str = "active",
        manufacturer_code: str = "TST",
    ) -> None:
        key = _identity_key(manufacturer_code, wmbus_id)
        self.meters[key] = {
            "id": meter_id,
            "status": status,
            "open_install": False,
            "manufacturer_code": manufacturer_code,
            "wmbus_id": wmbus_id,
        }

    def set_open_installation(
        self,
        wmbus_id: str,
        open_install: bool,
        *,
        manufacturer_code: str = "TST",
    ) -> None:
        self.meters[_identity_key(manufacturer_code, wmbus_id)][
            "open_install"
        ] = open_install

    def replace(
        self,
        *,
        old_wmbus_id: str,
        new_wmbus_id: str,
        new_meter_id: int,
        manufacturer_code: str = "TST",
        new_manufacturer_code: str | None = None,
    ) -> None:
        """End old open install; register+install new meter (history kept)."""
        old_key = _identity_key(manufacturer_code, old_wmbus_id)
        if old_key in self.meters:
            self.meters[old_key]["open_install"] = False
        new_code = (
            manufacturer_code
            if new_manufacturer_code is None
            else new_manufacturer_code
        )
        self.register(
            new_wmbus_id,
            meter_id=new_meter_id,
            status="active",
            manufacturer_code=new_code,
        )
        self.set_open_installation(
            new_wmbus_id, True, manufacturer_code=new_code
        )

    def lookup(
        self, manufacturer_code: str, wmbus_id: str
    ) -> MeterIngressVerdict:
        row = self.meters.get(_identity_key(manufacturer_code, wmbus_id))
        if row is None:
            return classify_wmbus_row(None)
        return classify_registered_meter(
            meter_id=row["id"],
            status=row["status"],
            has_open_installation=row["open_install"],
        )


def decide_before_ingest(
    registry: InMemoryMeterRegistry,
    manufacturer_code: str,
    wmbus_id: str,
    stats: AggregatedRejectStats | None = None,
) -> MeterIngressVerdict:
    """Authoritative pre-ingest gate: no envelope / no permanent unknown rows."""
    verdict = registry.lookup(manufacturer_code, wmbus_id)
    if not verdict.allowed and stats is not None:
        stats.record(verdict.decision)
    return verdict


def lookup_meter_for_ingress(
    conn, manufacturer_code: str, wmbus_id: str
) -> MeterIngressVerdict:
    """Live DB gate (no lock). Fail-closed on database errors."""
    try:
        row = conn.execute(
            SQL_METER_BY_IDENTITY_FOR_INGRESS,
            (manufacturer_code, wmbus_id),
        ).fetchone()
    except Exception as exc:  # noqa: BLE001 — any DB failure is fail-closed
        raise IngressFailClosedError(
            "allowlist lookup failed",
            reason_code=INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
        ) from exc
    return classify_wmbus_row(row)


def lookup_meter_for_ingress_for_share(
    conn, manufacturer_code: str, wmbus_id: str
) -> MeterIngressVerdict:
    """Live DB gate with FOR SHARE (call inside an open write transaction).

    The lock is taken by ``sjv_meter_ingress_lock`` so ``sjv_collector`` does
    not need UPDATE on ``meters`` or ``meter_installations``.
    """
    try:
        row = conn.execute(
            SQL_METER_INGRESS_LOCK,
            (manufacturer_code, wmbus_id),
        ).fetchone()
    except Exception as exc:  # noqa: BLE001
        raise IngressFailClosedError(
            "allowlist locked lookup failed",
            reason_code=INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
        ) from exc
    return classify_wmbus_row(row)


def extract_wmbus_id_from_frame(frame: bytes | None) -> str | None:
    """Pull canonical 8-hex W-MBus ID from DLL A-field (bytes 4..7 after L,C,M).

    Uses the same reverse-of-wire conversion as ``extract_wmbus_dll_identity``.
    Manufacturer decoding is not required for this helper.
    """
    if frame is None or len(frame) < 8:
        return None
    return canonical_wmbus_id_from_a_field(frame[4:8])


def frame_bytes_from_item(item: Item) -> bytes | None:
    if item.frame is not None and item.frame.original is not None:
        return item.frame.original
    return item.original


def gate_frame_before_ingest(
    conn,
    frame: bytes | None,
    stats: AggregatedRejectStats | None = None,
    *,
    locked: bool = False,
) -> MeterIngressVerdict:
    """Pre-TX1 radio gate: M-field + A-field ID, classify, aggregate rejects."""
    identity = extract_wmbus_dll_identity(frame)
    if identity is None:
        verdict = MeterIngressVerdict(IngressDecision.REJECT_UNKNOWN)
    elif locked:
        verdict = lookup_meter_for_ingress_for_share(
            conn, identity.manufacturer_code, identity.wmbus_id
        )
    else:
        verdict = lookup_meter_for_ingress(
            conn, identity.manufacturer_code, identity.wmbus_id
        )
    if not verdict.allowed and stats is not None:
        stats.record(verdict.decision)
    return verdict


def has_canonical_esp_msg_key(msg_key: object) -> bool:
    """Return True only for the R37 canonical ESP queue ``msg_key``."""

    try:
        parse_esp_queue_msg_key(msg_key)
    except (TypeError, ValueError):
        return False
    return True


def partition_items_for_ingress(
    conn,
    items: tuple[Item, ...],
    stats: AggregatedRejectStats | None = None,
    *,
    locked: bool = False,
) -> tuple[tuple[Item, ...], tuple[RejectedIngressItem, ...]]:
    """Split items into TX1-eligible vs pre-TX1 rejects (fail-closed).

    An item without a canonical ``msg_key`` is isolated: it enters neither TX1
    nor the Application ACK reject list. One isolated item does not abort the
    rest of the batch. Allowlist lookup errors remain fail-closed.
    """
    allowed: list[Item] = []
    rejected: list[RejectedIngressItem] = []
    for item in items:
        if not has_canonical_esp_msg_key(item.msg_key):
            if stats is not None:
                stats.record_isolated()
            continue
        if item.message_kind != "raw_wmbus":
            allowed.append(item)
            continue
        verdict = gate_frame_before_ingest(
            conn, frame_bytes_from_item(item), stats, locked=locked
        )
        if verdict.allowed:
            allowed.append(item)
            continue
        rejected.append(
            RejectedIngressItem(msg_key=item.msg_key, decision=verdict.decision)
        )
    return tuple(allowed), tuple(rejected)


def renumber_items_for_tx1(items: tuple[Item, ...]) -> tuple[Item, ...]:
    """TX1 requires contiguous item_index 0..n-1."""
    return tuple(replace(item, index=i) for i, item in enumerate(items))


def assert_items_still_allowed_locked(
    conn,
    items: tuple[Item, ...],
    stats: AggregatedRejectStats | None = None,
) -> None:
    """Re-check inside TX1; raise IngressStaleAllowError if any lost eligibility."""
    locked_stats = stats if stats is not None else AggregatedRejectStats()
    _allowed, rejected = partition_items_for_ingress(
        conn, items, locked_stats, locked=True
    )
    if locked_stats.isolated:
        raise IngressFailClosedError(
            "TX1 item lacks canonical msg_key during locked re-check",
        )
    if rejected:
        raise IngressStaleAllowError(rejected)


def application_ack_for_ingress_rejects(
    rejected: tuple[RejectedIngressItem, ...],
) -> ApplicationAck:
    """Build wire ACK that terminates ESP queue items without TX1 storage."""
    if not rejected:
        raise ValueError("rejected tuple must be non-empty")
    results: list[AckResult] = []
    seen: set[str] = set()
    for row in rejected:
        parse_esp_queue_msg_key(row.msg_key)  # R37 canonical form
        if row.msg_key in seen:
            continue
        seen.add(row.msg_key)
        results.append(
            AckResult(msg_key=row.msg_key, status=INGRESS_REJECT_ACK_STATUS)
        )
    return ApplicationAck(results=tuple(results))


def merge_application_ack_with_ingress_rejects(
    base: ApplicationAck | None,
    rejected: tuple[RejectedIngressItem, ...],
) -> ApplicationAck | None:
    """Merge TX2 ACK with pre-TX1 ingress rejects (same wire shape)."""
    if not rejected:
        return base
    reject_ack = application_ack_for_ingress_rejects(rejected)
    if base is None:
        return reject_ack
    # Prefer TX2 status if the same msg_key somehow appears in both.
    base_keys = {row.msg_key for row in base.results}
    extra = tuple(r for r in reject_ack.results if r.msg_key not in base_keys)
    return ApplicationAck(results=base.results + extra)
