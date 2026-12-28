"""One MQTT telegrams delivery: TX1/rejection, PUBACK decision, then TX2.

This module does not import Paho. The caller supplies ``ack`` after a durable
COMMIT. Application ACK is assembled and returned, never published.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

import psycopg

from sjv_ingest.auth_resolve import AuthResolveError, InactiveDeviceError, UnknownDeviceError
from sjv_ingest.meter_ingress_filter import (
    INGRESS_FAIL_CLOSED_REASON_CODES,
    INGRESS_FAIL_CLOSED_UNCLASSIFIED,
    ISOLATED_REJECT_REASON_CODE,
    IngressFailClosedError,
    RejectedIngressItem,
)
from sjv_ingest.mqtt_rejection import (
    EndpointLimitInvariantError,
    PayloadTooLargeError,
    mqtt_delivery_sha256,
    previous_utc_month,
    utc_partition_month,
)
from sjv_ingest.orchestrator import (
    AcceptedTelegramsDelivery,
    ClassifiedTelegramsDelivery,
    EmptyTelegramsBatchError,
    EvaluatedTelegramsDelivery,
    accept_telegrams_delivery,
    classify_telegrams_delivery,
    evaluate_accepted_telegrams_delivery,
)
from sjv_ingest.service import IngestRejected
from sjv_ingest.wire_esp import WireParseError, stored_telegrams_payload

logger = logging.getLogger("sjv_collector.delivery")

_TELEGRAMS_TOPIC = re.compile(r"^sjv/v1/dev/([^/]+)/telegrams$")
CLASSIFIED_PRE_TX1 = (
    AuthResolveError,
    WireParseError,
    EmptyTelegramsBatchError,
    PayloadTooLargeError,
)
FAIL_CLOSED = (
    IngressFailClosedError,
    IngestRejected,
    EndpointLimitInvariantError,
)
ALLOWLIST_FAIL_CLOSED_PHASES = frozenset(
    {
        "allowlist lookup failed",
        "allowlist locked lookup failed",
    }
)
_SQLSTATE_RE = re.compile(r"^[0-9A-Z]{5}$")


class DeliveryOutcome(Enum):
    TX1_COMMITTED = "tx1_committed"
    REJECTION_COMMITTED = "rejection_committed"
    R7_ALL_REJECT = "r7_all_reject"
    UNAUTHORIZED_DEVICE = "unauthorized_device"
    ISOLATED_REJECT = "isolated_reject"
    FAIL_CLOSED = "fail_closed"
    FORWARD_TX = "forward_tx"


@dataclass(frozen=True)
class DeliveryJob:
    topic: str
    raw: bytes
    mid: int
    qos: int
    received_at: datetime
    connection_generation: int = 0
    delivery_id: int = 0


@dataclass(frozen=True)
class TxDeliveryJob:
    """TX-phase handoff. Contains only allowed frames plus reject metadata.

    ``raw`` is the allowed-only envelope. Rejected telegram frames from the
    original MQTT payload are not present. ``rejected`` keeps Application ACK
    metadata for those omitted items.
    """

    topic: str
    raw: bytes
    mid: int
    qos: int
    received_at: datetime
    connection_generation: int = 0
    delivery_id: int = 0
    rejected: tuple[RejectedIngressItem, ...] = ()
    isolated_count: int = 0
    batch_item_count: int = 0
    allowed_msg_keys: tuple[str, ...] = ()
    allowed_original_indexes: tuple[int, ...] = ()


@dataclass(frozen=True)
class DeliveryResult:
    outcome: DeliveryOutcome
    puback_allowed: bool
    accepted: AcceptedTelegramsDelivery | None = None
    evaluated: EvaluatedTelegramsDelivery | None = None
    error: BaseException | None = None
    tx_job: TxDeliveryJob | None = None


def allowlist_fail_closed_phase(exc: BaseException) -> str | None:
    """Return a known allowlist phase, never a free-form exception message."""

    message = str(exc)
    if message in ALLOWLIST_FAIL_CLOSED_PHASES:
        return message
    return None


def ingress_fail_closed_reason_code(exc: IngressFailClosedError) -> str:
    """Return a known constant reason_code, never free-form exception text."""

    reason_code = getattr(exc, "reason_code", INGRESS_FAIL_CLOSED_UNCLASSIFIED)
    if (
        isinstance(reason_code, str)
        and reason_code in INGRESS_FAIL_CLOSED_REASON_CODES
    ):
        return reason_code
    return INGRESS_FAIL_CLOSED_UNCLASSIFIED


def ingress_fail_closed_diagnostics(exc: IngressFailClosedError) -> dict[str, object]:
    """Safe fields from IngressFailClosedError.__cause__. No SQL, IDs or secrets."""

    cause = exc.__cause__
    sqlstate = None
    cause_type = None
    if cause is not None:
        cause_type = type(cause).__name__
        if isinstance(cause, psycopg.Error):
            raw_state = getattr(cause, "sqlstate", None)
            if isinstance(raw_state, str) and _SQLSTATE_RE.fullmatch(raw_state):
                sqlstate = raw_state
    return {
        "cause_present": cause is not None,
        "cause_type": cause_type,
        "sqlstate": sqlstate,
        "allowlist_phase": allowlist_fail_closed_phase(exc),
        "reason_code": ingress_fail_closed_reason_code(exc),
    }


def _log_fail_closed(job: DeliveryJob | TxDeliveryJob, exc: BaseException) -> None:
    if isinstance(exc, IngressFailClosedError):
        diag = ingress_fail_closed_diagnostics(exc)
        logger.error(
            "event=fail_closed topic=%s mid=%s error=%s cause_present=%s "
            "cause_type=%s sqlstate=%s allowlist_phase=%s reason_code=%s",
            job.topic,
            job.mid,
            type(exc).__name__,
            diag["cause_present"],
            diag["cause_type"],
            diag["sqlstate"],
            diag["allowlist_phase"],
            diag["reason_code"],
        )
        return
    logger.error(
        "event=fail_closed topic=%s mid=%s error=%s",
        job.topic,
        job.mid,
        type(exc).__name__,
    )


def device_code_from_topic(topic: str) -> str:
    """Return the topic device segment. Dynsec ``%u`` is the P2 broker check."""

    if not isinstance(topic, str):
        return ""
    match = _TELEGRAMS_TOPIC.fullmatch(topic)
    if match is None:
        return ""
    return match.group(1)


def _job_precheck(job: DeliveryJob | TxDeliveryJob) -> DeliveryResult | None:
    if job.qos != 1:
        return DeliveryResult(
            outcome=DeliveryOutcome.FAIL_CLOSED,
            puback_allowed=False,
            error=ValueError("telegrams collector accepts QoS 1 only"),
        )
    if not isinstance(job.raw, bytes):
        return DeliveryResult(
            outcome=DeliveryOutcome.FAIL_CLOSED,
            puback_allowed=False,
            error=TypeError("raw payload must be bytes"),
        )
    return None


def _classify_exception_result(
    conn, job: DeliveryJob | TxDeliveryJob, exc: BaseException
) -> DeliveryResult:
    if isinstance(exc, UnknownDeviceError):
        return _unauthorized_device_delivery(job, exc)
    # Known disabled/revoked receivers are InactiveDeviceError, a classified
    # AuthResolveError. Completely unknown receivers stay UnknownDeviceError
    # and write no ingest_rejections row.
    if isinstance(exc, InactiveDeviceError) or isinstance(exc, CLASSIFIED_PRE_TX1):
        # Orchestrator writes the rejection and re-raises only after COMMIT.
        try:
            durable = rejection_is_durable(conn, job.topic, job.raw, job.received_at)
        except Exception as verify_exc:
            logger.exception(
                "event=rejection_verify_failed topic=%s mid=%s error=%s",
                job.topic,
                job.mid,
                type(verify_exc).__name__,
            )
            return DeliveryResult(
                outcome=DeliveryOutcome.FAIL_CLOSED,
                puback_allowed=False,
                error=verify_exc,
            )
        if not durable:
            logger.error(
                "event=rejection_not_durable topic=%s mid=%s error=%s",
                job.topic,
                job.mid,
                type(exc).__name__,
            )
            return DeliveryResult(
                outcome=DeliveryOutcome.FAIL_CLOSED,
                puback_allowed=False,
                error=exc,
            )
        logger.info(
            "event=rejection_committed topic=%s mid=%s reason=%s",
            job.topic,
            job.mid,
            type(exc).__name__,
        )
        return DeliveryResult(
            outcome=DeliveryOutcome.REJECTION_COMMITTED,
            puback_allowed=True,
            error=exc,
        )
    if isinstance(exc, FAIL_CLOSED):
        _log_fail_closed(job, exc)
        return DeliveryResult(
            outcome=DeliveryOutcome.FAIL_CLOSED,
            puback_allowed=False,
            error=exc,
        )
    if isinstance(exc, psycopg.Error):
        logger.error(
            "event=db_error topic=%s mid=%s sqlstate=%s",
            job.topic,
            job.mid,
            getattr(exc, "sqlstate", None),
        )
        return DeliveryResult(
            outcome=DeliveryOutcome.FAIL_CLOSED,
            puback_allowed=False,
            error=exc,
        )
    logger.exception("event=unclassified_error topic=%s mid=%s", job.topic, job.mid)
    return DeliveryResult(
        outcome=DeliveryOutcome.FAIL_CLOSED,
        puback_allowed=False,
        error=exc,
    )


def _uncommitted_batch_result(
    conn,
    job: DeliveryJob | TxDeliveryJob,
    accepted: AcceptedTelegramsDelivery,
    *,
    evaluate=evaluate_accepted_telegrams_delivery,
) -> DeliveryResult:
    _log_isolated_reject(job, accepted)
    if accepted.isolated_count and not accepted.rejected:
        logger.info(
            "event=isolated_reject topic=%s mid=%s reason_code=%s "
            "batch_items=%s isolated_items=%s",
            job.topic,
            job.mid,
            ISOLATED_REJECT_REASON_CODE,
            accepted.batch_item_count,
            accepted.isolated_count,
        )
        return DeliveryResult(
            outcome=DeliveryOutcome.ISOLATED_REJECT,
            puback_allowed=True,
            accepted=accepted,
        )
    evaluated = None
    try:
        evaluated = evaluate(conn, accepted)
    except Exception as exc:
        logger.exception(
            "event=r7_all_reject_ack_build_failed topic=%s mid=%s",
            job.topic,
            job.mid,
        )
        return DeliveryResult(
            outcome=DeliveryOutcome.R7_ALL_REJECT,
            puback_allowed=False,
            accepted=accepted,
            error=exc,
        )
    logger.info(
        "event=r7_all_reject topic=%s mid=%s ack_built=%s",
        job.topic,
        job.mid,
        evaluated.application_ack is not None,
    )
    return DeliveryResult(
        outcome=DeliveryOutcome.R7_ALL_REJECT,
        puback_allowed=evaluated.application_ack is not None,
        accepted=accepted,
        evaluated=evaluated,
    )


def classify_ingress_delivery(
    conn,
    job: DeliveryJob,
    *,
    classify=classify_telegrams_delivery,
    evaluate=evaluate_accepted_telegrams_delivery,
) -> DeliveryResult:
    """Authorize one delivery before the TX queue. Does not run TX1 or PUBACK."""

    precheck = _job_precheck(job)
    if precheck is not None:
        return precheck

    device_code = device_code_from_topic(job.topic)
    try:
        classified = classify(
            conn,
            topic=job.topic,
            device_code=device_code,
            raw=job.raw,
            received_at=job.received_at,
        )
    except Exception as exc:
        return _classify_exception_result(conn, job, exc)

    accepted = classified.as_uncommitted_accept()
    if classified.has_allowed_items:
        logger.info(
            "event=ingress_forward topic=%s mid=%s allowed_items=%s "
            "rejected_items=%s isolated_items=%s",
            job.topic,
            job.mid,
            len(classified.allowed),
            len(classified.rejected),
            classified.isolated_count,
        )
        try:
            tx_job = build_tx_delivery(job, classified)
        except Exception as exc:
            logger.exception(
                "event=tx_handoff_failed topic=%s mid=%s error=%s",
                job.topic,
                job.mid,
                type(exc).__name__,
            )
            return DeliveryResult(
                outcome=DeliveryOutcome.FAIL_CLOSED,
                puback_allowed=False,
                error=exc,
            )
        return DeliveryResult(
            outcome=DeliveryOutcome.FORWARD_TX,
            puback_allowed=False,
            accepted=accepted,
            tx_job=tx_job,
        )
    return _uncommitted_batch_result(conn, job, accepted, evaluate=evaluate)


def build_tx_delivery(
    job: DeliveryJob,
    classified: ClassifiedTelegramsDelivery,
) -> TxDeliveryJob:
    """Build a TX handoff that contains only allowed frames.

    Original MQTT bytes may be reused only when every parsed item is allowed.
    A mixed batch stores a safe envelope copied from allowed item objects;
    frame hex including CRC is not rewritten.
    """

    allowed_indexes = tuple(item.index for item in classified.allowed)
    filtered = stored_telegrams_payload(
        classified.raw,
        allowed_indexes,
        parsed_item_count=len(classified.parsed.items),
    )
    allowed_keys = tuple(
        item.msg_key for item in classified.allowed if item.msg_key is not None
    )
    return TxDeliveryJob(
        topic=job.topic,
        raw=filtered,
        mid=job.mid,
        qos=job.qos,
        received_at=job.received_at,
        connection_generation=job.connection_generation,
        delivery_id=job.delivery_id,
        rejected=classified.rejected,
        isolated_count=classified.isolated_count,
        batch_item_count=len(classified.parsed.items),
        allowed_msg_keys=allowed_keys,
        allowed_original_indexes=allowed_indexes,
    )


def process_delivery(
    conn,
    job: DeliveryJob | TxDeliveryJob,
    *,
    accept=accept_telegrams_delivery,
    evaluate=evaluate_accepted_telegrams_delivery,
) -> DeliveryResult:
    """Run existing ingest for one delivery. Does not send MQTT PUBACK."""

    precheck = _job_precheck(job)
    if precheck is not None:
        return precheck

    device_code = device_code_from_topic(job.topic)
    accept_kwargs = {
        "topic": job.topic,
        "device_code": device_code,
        "raw": job.raw,
        "received_at": job.received_at,
    }
    if isinstance(job, TxDeliveryJob):
        accept_kwargs["ingress_rejected"] = job.rejected
        accept_kwargs["ingress_isolated"] = job.isolated_count
        if job.batch_item_count:
            accept_kwargs["ingress_batch_item_count"] = job.batch_item_count
    try:
        accepted = accept(conn, **accept_kwargs)
    except Exception as exc:
        return _classify_exception_result(conn, job, exc)

    _log_isolated_reject(job, accepted)

    if not accepted.tx1_committed:
        return _uncommitted_batch_result(conn, job, accepted, evaluate=evaluate)

    logger.info(
        "event=tx1_committed topic=%s mid=%s payload_id=%s",
        job.topic,
        job.mid,
        accepted.payload_id,
    )
    return DeliveryResult(
        outcome=DeliveryOutcome.TX1_COMMITTED,
        puback_allowed=True,
        accepted=accepted,
    )


def _log_isolated_reject(
    job: DeliveryJob | TxDeliveryJob, accepted: AcceptedTelegramsDelivery
) -> None:
    """Safe isolation diagnostics. Never logs payload, W-MBus ID, or msg_key."""

    if accepted.isolated_count <= 0:
        return
    if not accepted.tx1_committed and not accepted.rejected:
        return
    logger.info(
        "event=isolated_reject topic=%s mid=%s reason_code=%s "
        "batch_items=%s isolated_items=%s",
        job.topic,
        job.mid,
        ISOLATED_REJECT_REASON_CODE,
        accepted.batch_item_count,
        accepted.isolated_count,
    )


def _unauthorized_device_delivery(
    job: DeliveryJob | TxDeliveryJob, exc: UnknownDeviceError
) -> DeliveryResult:
    logger.info(
        "event=unauthorized_device topic=%s mid=%s error=%s",
        job.topic,
        job.mid,
        type(exc).__name__,
    )
    return DeliveryResult(
        outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
        puback_allowed=True,
        error=exc,
    )


def rejection_is_durable(conn, topic: str, raw: bytes, received_at: datetime) -> bool:
    """Confirm the MQTT rejection row exists in the writer's idempotency window.

    The writer treats a hash as already stored when it exists in the UTC month
    of ``received_at`` or the previous UTC month. A match only in an older
    partition is not durable for this delivery.
    """

    digest = mqtt_delivery_sha256(topic, raw)
    month = utc_partition_month(received_at)
    prior = previous_utc_month(month)
    row = conn.execute(
        """
        SELECT partition_month
        FROM ingest_rejections
        WHERE transport = 'mqtt'
          AND detail->>'delivery_sha256' = %s
          AND partition_month IN (%s, %s)
        ORDER BY partition_month ASC, id ASC
        LIMIT 1
        """,
        (digest, month, prior),
    ).fetchone()
    return row is not None


def finish_tx2(
    conn,
    result: DeliveryResult,
    *,
    evaluate=evaluate_accepted_telegrams_delivery,
) -> EvaluatedTelegramsDelivery | None:
    """Run TX2 after a durable TX1. Application ACK stays unpublished."""

    if result.accepted is None or not result.accepted.tx1_committed:
        return result.evaluated
    evaluated = evaluate(conn, result.accepted)
    logger.info(
        "event=tx2_finished payload_id=%s ack_built=%s",
        result.accepted.payload_id,
        evaluated.application_ack is not None,
    )
    return evaluated
