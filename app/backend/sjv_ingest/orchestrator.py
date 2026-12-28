"""Pure ESP telegrams ingest orchestrator (T3-C.1).

Two callable phases so a future MQTT adapter can ``manual_ack`` (Hop B)
strictly between TX1 COMMIT and TX2. No MQTT, no PUBACK, no ACK publish.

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
from sjv_ingest.auth_resolve import (
    AuthResolveError,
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


def accept_telegrams_delivery(
    conn,
    *,
    topic: str,
    device_code: str,
    raw: bytes,
    received_at: datetime,
    reject_stats: AggregatedRejectStats | None = None,
) -> AcceptedTelegramsDelivery:
    """Phase A: topic + auth + wire parse + ingress filter + TX1 for ALLOW only.

    Returns after TX1 COMMIT when at least one item is allowed, or immediately
    with ``payload_id=None`` when the whole batch is ingress-rejected.
    Does not call ``evaluate_item``, does not build or publish Application ACK,
    and does not touch MQTT.

    Database allowlist errors raise ``IngressFailClosedError`` (fail-closed).
    """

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
                batch_item_count=len(parsed.items),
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
            rejected = rejected + exc.rejected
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
            batch_item_count=len(parsed.items),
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
