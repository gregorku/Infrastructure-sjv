"""Pure ESP telegrams ingest orchestrator (T3-C.1).

Callable phases so a MQTT adapter can classify before TX1 and ``manual_ack``
(Hop B) strictly between TX1 COMMIT and TX2. No MQTT, no PUBACK, no ACK publish.
``classify_telegrams_delivery`` authorizes, parses and partitions without TX1.

Pre-TX1 meter ingress filter (authoritative allowlist) runs after wire parse.
Rejected ``raw_wmbus`` items are not stored. Rejects with a canonical
``msg_key`` are merged into Application ACK as ``unknown_meter``. Items
without a canonical ``msg_key`` are isolated: no TX1, no Application ACK.
A mixed batch stores a safe envelope that contains only items that entered
TX1. The unfiltered MQTT body stays in memory only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sjv_ingest.ack import ApplicationAck
from sjv_ingest.ack_loader import build_application_ack
from sjv_ingest.contract import Item
from sjv_ingest.auth_resolve import (
    AuthResolveError,
    InactiveDeviceError,
    UnknownDeviceError,
    assert_topic_matches_device,
    resolve_trusted_auth,
)
from sjv_ingest.evaluator import EvaluationResult, evaluate_item
from sjv_ingest.meter_ingress_filter import (
    AggregatedRejectStats,
    INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED,
    IngressFailClosedError,
    IngressStaleAllowError,
    RejectedIngressItem,
    merge_application_ack_with_ingress_rejects,
    partition_items_for_ingress,
    renumber_items_for_tx1,
)
from sjv_ingest.mqtt_rejection import (
    EndpointLimitInvariantError,
    PayloadTooLargeError,
    enforce_mqtt_batch_limit,
    enforce_mqtt_payload_limit,
    persist_pre_tx1_mqtt_rejection,
)
from sjv_ingest.trusted_esp import (
    TrustedEspAcceptInput,
    TrustedEspAuth,
    trusted_esp_accept,
)
from sjv_ingest.wire_esp import (
    ParsedEspWire,
    WireParseError,
    parse_esp_telegrams_payload,
    stored_telegrams_payload,
)


class OrchestratorError(ValueError):
    """Orchestrator reject before or around TX1; not a successful accept."""


class EmptyTelegramsBatchError(OrchestratorError):
    """Non-empty ``items`` is required for the telegrams hot path (T3-C.1)."""


@dataclass(frozen=True)
class AcceptedTelegramsDelivery:
    """TX1 committed result for one ESP telegrams delivery (phase A).

    ``payload_id`` is ``None`` when every item was rejected by the ingress
    filter before TX1 (no durable envelope). ``rejected`` always lists
    pre-TX1 ingress rejects that must appear in Application ACK.
    """

    payload_id: int | None
    payload_partition_month: date | None
    device_code: str
    auth: TrustedEspAuth
    item_indexes: tuple[int, ...]
    rejected: tuple[RejectedIngressItem, ...] = ()
    isolated_count: int = 0
    batch_item_count: int = 0

    @property
    def item_count(self) -> int:
        return len(self.item_indexes)

    @property
    def tx1_committed(self) -> bool:
        return self.payload_id is not None


@dataclass(frozen=True)
class EvaluatedTelegramsDelivery:
    """TX2 + Application ACK projection for one accepted delivery (phase B).

    ``application_ack`` is ``None`` when ``build_application_ack`` reports an
    incomplete delivery and there are no ingress rejects to ACK. Exceptions
    from TX2 or the ACK loader propagate.
    """

    accepted: AcceptedTelegramsDelivery
    evaluations: tuple[EvaluationResult, ...]
    application_ack: ApplicationAck | None


@dataclass(frozen=True)
class ClassifiedTelegramsDelivery:
    """Pre-TX1 classification of one ESP telegrams delivery.

    ``allowed`` items may enter the collector TX queue. Rejected and isolated
    items stay out of TX1. This object does not COMMIT TX1.
    """

    device_code: str
    auth: TrustedEspAuth
    parsed: ParsedEspWire
    raw: bytes
    allowed: tuple[Item, ...]
    rejected: tuple[RejectedIngressItem, ...]
    isolated_count: int

    @property
    def has_allowed_items(self) -> bool:
        return bool(self.allowed)

    def as_uncommitted_accept(self) -> AcceptedTelegramsDelivery:
        return AcceptedTelegramsDelivery(
            payload_id=None,
            payload_partition_month=None,
            device_code=self.device_code,
            auth=self.auth,
            item_indexes=tuple(item.index for item in self.allowed),
            rejected=self.rejected,
            isolated_count=self.isolated_count,
            batch_item_count=len(self.parsed.items),
        )


def classify_telegrams_delivery(
    conn,
    *,
    topic: str,
    device_code: str,
    raw: bytes,
    received_at: datetime,
    reject_stats: AggregatedRejectStats | None = None,
) -> ClassifiedTelegramsDelivery:
    """Authorize, parse and partition one delivery. Does not run TX1."""

    if not isinstance(raw, bytes):
        raise OrchestratorError("raw payload must be bytes")

    try:
        assert_topic_matches_device(topic, device_code)
        auth = resolve_trusted_auth(conn, device_code)
        if auth.endpoint_id is None:
            raise AuthResolveError("active esp-mqtt endpoint not found")
        enforce_mqtt_payload_limit(conn, auth.endpoint_id, raw)
        parsed = parse_esp_telegrams_payload(raw, received_at=received_at)

        if len(parsed.items) == 0:
            raise EmptyTelegramsBatchError(
                "ESP telegrams delivery must contain at least one item; "
                "empty batch is rejected before TX1"
            )
        enforce_mqtt_batch_limit(conn, auth.endpoint_id, len(parsed.items))
    except EndpointLimitInvariantError:
        raise
    except UnknownDeviceError:
        raise
    except InactiveDeviceError as exc:
        persist_pre_tx1_mqtt_rejection(
            conn,
            topic=topic,
            device_code=device_code,
            raw=raw,
            received_at=received_at,
            exc=exc,
        )
        raise
    except (
        AuthResolveError,
        WireParseError,
        EmptyTelegramsBatchError,
        PayloadTooLargeError,
    ) as exc:
        persist_pre_tx1_mqtt_rejection(
            conn,
            topic=topic,
            device_code=device_code,
            raw=raw,
            received_at=received_at,
            exc=exc,
        )
        raise

    stats = reject_stats if reject_stats is not None else AggregatedRejectStats()
    allowed, rejected = partition_items_for_ingress(conn, parsed.items, stats)
    return ClassifiedTelegramsDelivery(
        device_code=device_code,
        auth=auth,
        parsed=parsed,
        raw=raw,
        allowed=allowed,
        rejected=rejected,
        isolated_count=stats.isolated,
    )


def _merge_rejected_items(
    prior: tuple[RejectedIngressItem, ...],
    current: tuple[RejectedIngressItem, ...],
) -> tuple[RejectedIngressItem, ...]:
    """Keep ingress reject metadata and later TX1 re-check rejects, unique by msg_key."""

    merged: list[RejectedIngressItem] = []
    seen: set[str] = set()
    for row in tuple(prior) + tuple(current):
        if row.msg_key in seen:
            continue
        seen.add(row.msg_key)
        merged.append(row)
    return tuple(merged)


def accept_telegrams_delivery(
    conn,
    *,
    topic: str,
    device_code: str,
    raw: bytes,
    received_at: datetime,
    reject_stats: AggregatedRejectStats | None = None,
    ingress_rejected: tuple[RejectedIngressItem, ...] = (),
    ingress_isolated: int = 0,
    ingress_batch_item_count: int | None = None,
) -> AcceptedTelegramsDelivery:
    """Phase A: topic + auth + wire parse + ingress filter + TX1 for ALLOW only.

    Returns after TX1 COMMIT when at least one item is allowed, or immediately
    with ``payload_id=None`` when the whole batch is ingress-rejected.
    Does not call ``evaluate_item``, does not build or publish Application ACK,
    and does not touch MQTT.

    ``raw`` is the TX envelope. After ingress filtering it contains only
    previously allowed frames. ``ingress_rejected`` keeps reject metadata that
    is no longer present in that envelope so Application ACK can still list it.

    Database allowlist errors raise ``IngressFailClosedError`` (fail-closed).
    The allowlist is re-checked here; items that lost ALLOW after ingress
    classification are not stored.
    """

    classified = classify_telegrams_delivery(
        conn,
        topic=topic,
        device_code=device_code,
        raw=raw,
        received_at=received_at,
        reject_stats=reject_stats,
    )
    auth = classified.auth
    parsed = classified.parsed
    allowed = classified.allowed
    rejected = _merge_rejected_items(ingress_rejected, classified.rejected)
    stats = reject_stats if reject_stats is not None else AggregatedRejectStats()
    stats.isolated = ingress_isolated + classified.isolated_count
    batch_item_count = (
        ingress_batch_item_count
        if ingress_batch_item_count is not None
        else len(parsed.items)
    )

    # Concurrent replacement may invalidate ALLOW between classify and TX1.
    # Retry a few times: move raced items into rejected and TX1 the rest.
    for _ in range(3):
        if not allowed:
            return AcceptedTelegramsDelivery(
                payload_id=None,
                payload_partition_month=None,
                device_code=device_code,
                auth=auth,
                item_indexes=(),
                rejected=rejected,
                isolated_count=stats.isolated,
                batch_item_count=batch_item_count,
            )

        renumbered = renumber_items_for_tx1(allowed)
        stored_original = stored_telegrams_payload(
            raw,
            tuple(item.index for item in allowed),
            parsed_item_count=len(parsed.items),
        )
        delivery = TrustedEspAcceptInput(
            auth=auth,
            server_received_at=parsed.received_at,
            original=stored_original,
            items=renumbered,
        )
        try:
            result = trusted_esp_accept(conn, delivery)
        except IngressStaleAllowError as exc:
            rejected = _merge_rejected_items(rejected, exc.rejected)
            raced_keys = {row.msg_key for row in exc.rejected}
            allowed = tuple(
                item
                for item in allowed
                if item.msg_key not in raced_keys
            )
            continue
        except IngressFailClosedError:
            raise

        return AcceptedTelegramsDelivery(
            payload_id=result.payload_id,
            payload_partition_month=result.payload_partition_month,
            device_code=device_code,
            auth=auth,
            item_indexes=tuple(item.index for item in renumbered),
            rejected=rejected,
            isolated_count=stats.isolated,
            batch_item_count=batch_item_count,
        )

    raise IngressFailClosedError(
        "ingress allowlist raced repeatedly; fail-closed without TX1",
        reason_code=INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED,
    )


def evaluate_accepted_telegrams_delivery(
    conn,
    accepted: AcceptedTelegramsDelivery,
) -> EvaluatedTelegramsDelivery:
    """Phase B: per-item TX2 then Application ACK (TX2 + ingress rejects).

    Each ``evaluate_item`` keeps its own transaction boundary. Hop B MQTT
    PUBACK belongs to the caller between phase A and B. This function never
    publishes Application ACK.
    """

    if not isinstance(accepted, AcceptedTelegramsDelivery):
        raise TypeError("accepted must be an AcceptedTelegramsDelivery")

    evaluations: list[EvaluationResult] = []
    base_ack: ApplicationAck | None = None

    if accepted.payload_id is not None:
        assert accepted.payload_partition_month is not None
        for item_index in accepted.item_indexes:
            evaluations.append(
                evaluate_item(
                    conn,
                    accepted.payload_id,
                    accepted.payload_partition_month,
                    item_index,
                )
            )
        base_ack = build_application_ack(
            conn,
            accepted.payload_id,
            accepted.payload_partition_month,
        )

    application_ack = merge_application_ack_with_ingress_rejects(
        base_ack, accepted.rejected
    )
    return EvaluatedTelegramsDelivery(
        accepted=accepted,
        evaluations=tuple(evaluations),
        application_ack=application_ack,
    )
