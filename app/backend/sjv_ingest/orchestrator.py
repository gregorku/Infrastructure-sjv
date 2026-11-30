"""Pure ESP telegrams ingest orchestrator (T3-C.1).

Two callable phases so a future MQTT adapter can ``manual_ack`` (Hop B)
strictly between TX1 COMMIT and TX2. No MQTT, no PUBACK, no ACK publish.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sjv_ingest.ack import ApplicationAck
from sjv_ingest.ack_loader import build_application_ack
from sjv_ingest.auth_resolve import assert_topic_matches_device, resolve_trusted_auth
from sjv_ingest.evaluator import EvaluationResult, evaluate_item
from sjv_ingest.trusted_esp import (
    TrustedEspAcceptInput,
    TrustedEspAuth,
    trusted_esp_accept,
)
from sjv_ingest.wire_esp import parse_esp_telegrams_payload


class OrchestratorError(ValueError):
    """Orchestrator reject before or around TX1; not a successful accept."""


class EmptyTelegramsBatchError(OrchestratorError):
    """Non-empty ``items`` is required for the telegrams hot path (T3-C.1)."""


@dataclass(frozen=True)
class AcceptedTelegramsDelivery:
    """TX1 committed result for one ESP telegrams delivery (phase A).

    Existence of this object means ``trusted_esp_accept`` returned after a
    durable TX1 COMMIT. It is never constructed on pre-TX1 failure.
    """

    payload_id: int
    payload_partition_month: date
    device_code: str
    auth: TrustedEspAuth
    item_indexes: tuple[int, ...]

    @property
    def item_count(self) -> int:
        return len(self.item_indexes)

    @property
    def tx1_committed(self) -> bool:
        return True


@dataclass(frozen=True)
class EvaluatedTelegramsDelivery:
    """TX2 + Application ACK projection for one accepted delivery (phase B).

    ``application_ack`` is ``None`` when ``build_application_ack`` reports an
    incomplete delivery. Exceptions from TX2 or the ACK loader propagate and
    do not produce this success object with a fabricated ACK.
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
) -> AcceptedTelegramsDelivery:
    """Phase A: topic + auth + wire parse + TX1 only.

    Returns only after successful ``trusted_esp_accept`` (TX1 COMMIT).
    Does not call ``evaluate_item``, does not build or publish Application ACK,
    and does not touch MQTT.
    """

    if not isinstance(raw, bytes):
        raise OrchestratorError("raw payload must be bytes")

    assert_topic_matches_device(topic, device_code)
    auth = resolve_trusted_auth(conn, device_code)
    parsed = parse_esp_telegrams_payload(raw, received_at=received_at)

    if len(parsed.items) == 0:
        raise EmptyTelegramsBatchError(
            "ESP telegrams delivery must contain at least one item; "
            "empty batch is rejected before TX1"
        )

    delivery = TrustedEspAcceptInput(
        auth=auth,
        server_received_at=parsed.received_at,
        original=raw,
        items=parsed.items,
    )
    # trusted_esp_accept commits TX1 before returning. For non-empty items it
    # always returns awaiting_evaluation=True (False only on the empty path,
    # which is rejected above). Do not branch on AcceptResult after COMMIT —
    # a raise here would hide a durable payload from the caller.
    result = trusted_esp_accept(conn, delivery)

    item_indexes = tuple(item.index for item in parsed.items)
    return AcceptedTelegramsDelivery(
        payload_id=result.payload_id,
        payload_partition_month=result.payload_partition_month,
        device_code=device_code,
        auth=auth,
        item_indexes=item_indexes,
    )


def evaluate_accepted_telegrams_delivery(
    conn,
    accepted: AcceptedTelegramsDelivery,
) -> EvaluatedTelegramsDelivery:
    """Phase B: per-item TX2 then read-only Application ACK assembly.

    Each ``evaluate_item`` keeps its own transaction boundary. Hop B MQTT
    PUBACK belongs to the caller between phase A and B. This function never
    publishes Application ACK.
    """

    if not isinstance(accepted, AcceptedTelegramsDelivery):
        raise TypeError("accepted must be an AcceptedTelegramsDelivery")

    evaluations: list[EvaluationResult] = []
    for item_index in accepted.item_indexes:
        evaluations.append(
            evaluate_item(
                conn,
                accepted.payload_id,
                accepted.payload_partition_month,
                item_index,
            )
        )

    application_ack = build_application_ack(
        conn,
        accepted.payload_id,
        accepted.payload_partition_month,
    )
    return EvaluatedTelegramsDelivery(
        accepted=accepted,
        evaluations=tuple(evaluations),
        application_ack=application_ack,
    )
