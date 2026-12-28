"""MQTT ingest rejection writer for ``public.ingest_rejections``.

Library-only. No MQTT client, PUBACK, Application ACK, TX1, or TX2.
Hashes the exact topic and original payload bytes. Never stores the
payload, credentials, tokens, or AES keys.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone

from psycopg.errors import UniqueViolation
from psycopg.types.json import Json

from sjv_ingest.auth_resolve import (
    ESP_MQTT_ENDPOINT_CODE,
    AuthResolveError,
    InactiveDeviceError,
    UnknownDeviceError,
)
from sjv_ingest.tx import ingest_transaction
from sjv_ingest.wire_esp import WireParseError

MQTT_TRANSPORT = "mqtt"
MQTT_REJECTION_REASONS = frozenset(
    {
        "unparseable",
        "auth_failed",
        "endpoint_disabled",
        "payload_too_large",
    }
)
DETAIL_ALLOWED_KEYS = frozenset(
    {
        "delivery_sha256",
        "size_bytes",
        "device_code",
        "endpoint_code",
    }
)
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
_TELEGRAMS_TOPIC = re.compile(r"^sjv/v1/dev/([^/]+)/telegrams$")
_ADVISORY_NAMESPACE = "sjv.mqtt_rejection.v1|"

_ADVISORY_LOCK_SQL = """
SELECT pg_advisory_xact_lock(
  decode(
    substr(
      md5(%(lock_name)s),
      1,
      16
    ),
    'hex'
  )::bigint
)
"""

_LOOKUP_SQL = """
SELECT id, partition_month, reason, ingest_source_id, endpoint_id, device_id, detail
FROM ingest_rejections
WHERE transport = 'mqtt'
  AND detail->>'delivery_sha256' = %(delivery_sha256)s
  AND partition_month IN (%(current_month)s, %(previous_month)s)
ORDER BY partition_month ASC, id ASC
LIMIT 2
"""

_INSERT_SQL = """
INSERT INTO ingest_rejections (
    partition_month,
    received_at,
    ingest_source_id,
    endpoint_id,
    device_id,
    transport,
    reason,
    payload_id,
    payload_partition_month,
    fragment_set_id,
    detail
) VALUES (
    %(partition_month)s,
    %(received_at)s,
    %(ingest_source_id)s,
    %(endpoint_id)s,
    %(device_id)s,
    'mqtt',
    %(reason)s,
    NULL,
    NULL,
    NULL,
    %(detail)s
)
RETURNING id, partition_month
"""


class MqttRejectionError(ValueError):
    """Fail-closed writer input or persistence error."""


class PayloadTooLargeError(MqttRejectionError):
    """Endpoint size or batch limit exceeded before TX1."""


class EndpointLimitInvariantError(MqttRejectionError):
    """Endpoint limit is neither NULL nor a positive integer."""


@dataclass(frozen=True)
class MqttRejectionResult:
    """Durable MQTT rejection row, either inserted or reused."""

    rejection_id: int
    partition_month: date
    delivery_sha256: str
    reason: str
    created: bool


def mqtt_delivery_sha256(topic: str, raw: bytes) -> str:
    """SHA-256 of ``UTF-8(topic) || 0x00 || raw_payload_bytes`` as lowercase hex."""

    if not isinstance(topic, str):
        raise MqttRejectionError("topic must be a string")
    if not isinstance(raw, bytes):
        raise MqttRejectionError("raw payload must be bytes")
    digest = hashlib.sha256(topic.encode("utf-8") + b"\x00" + raw).hexdigest()
    if not _SHA256_HEX.fullmatch(digest):
        raise MqttRejectionError("delivery hash is not lowercase SHA-256 hex")
    return digest


def utc_partition_month(received_at: datetime) -> date:
    """UTC month start of ``received_at``."""

    moment = _require_aware_utc(received_at)
    return date(moment.year, moment.month, 1)


def previous_utc_month(month: date) -> date:
    if not isinstance(month, date) or month.day != 1:
        raise MqttRejectionError("partition month must be the first day of a month")
    if month.month == 1:
        return date(month.year - 1, 12, 1)
    return date(month.year, month.month - 1, 1)


def write_mqtt_rejection(
    conn,
    *,
    topic: str,
    raw: bytes,
    received_at: datetime,
    reason: str,
    ingest_source_id: int | None = None,
    endpoint_id: int | None = None,
    device_id: int | None = None,
    device_code: str | None = None,
) -> MqttRejectionResult:
    """Idempotently persist one MQTT rejection.

    Requires autocommit. Runs hash, namespaced advisory lock, current and
    previous UTC month lookup, and INSERT in one transaction. Does not
    create partitions. SQLSTATE 23505 is treated as success only when the
    matching delivery row is found afterwards.
    """

    if not getattr(conn, "autocommit", False):
        raise RuntimeError(
            "write_mqtt_rejection requires autocommit so the rejection commit is durable"
        )
    if reason not in MQTT_REJECTION_REASONS:
        raise MqttRejectionError(f"reason {reason!r} is not an MQTT pre-TX1 rejection")

    digest = mqtt_delivery_sha256(topic, raw)
    received_utc = _require_aware_utc(received_at)
    month = utc_partition_month(received_utc)
    prior = previous_utc_month(month)
    detail = _safe_detail(digest, raw, device_code)
    ids = {
        "ingest_source_id": _optional_positive_id(ingest_source_id, "ingest_source_id"),
        "endpoint_id": _optional_positive_id(endpoint_id, "endpoint_id"),
        "device_id": _optional_positive_id(device_id, "device_id"),
    }

    try:
        with ingest_transaction(conn):
            conn.execute(
                _ADVISORY_LOCK_SQL,
                {"lock_name": _ADVISORY_NAMESPACE + digest},
            )
            existing = _lookup_existing(conn, digest, month, prior)
            if existing is not None:
                return existing
            row = conn.execute(
                _INSERT_SQL,
                {
                    "partition_month": month,
                    "received_at": received_utc,
                    "reason": reason,
                    "detail": Json(detail),
                    **ids,
                },
            ).fetchone()
            if row is None:
                raise MqttRejectionError("rejection insert returned no row")
            return MqttRejectionResult(
                rejection_id=row[0],
                partition_month=row[1],
                delivery_sha256=digest,
                reason=reason,
                created=True,
            )
    except UniqueViolation:
        existing = _lookup_existing(conn, digest, month, prior)
        if existing is None:
            raise
        return existing


def resolve_safe_mqtt_rejection_identity(
    conn,
    device_code: str | None,
    *,
    topic: str | None = None,
) -> dict:
    """Return FKs only when each identity is unique. Lookup errors propagate.

    Device identity comes only from the authenticated ``device_code``.
    A mismatched topic device is never used as a trusted FK. Wire JSON is
    never consulted.
    """

    device_id = None
    ingest_source_id = None
    endpoint_id = _exactly_one_optional_id(
        conn.execute(
            """
            SELECT id
            FROM ingest_endpoints
            WHERE code = %s
            ORDER BY id
            LIMIT 2
            """,
            (ESP_MQTT_ENDPOINT_CODE,),
        ).fetchall()
    )
    # Authenticated device_code only. A foreign topic device is never bound.
    lookup_code = device_code if isinstance(device_code, str) and device_code else None
    if lookup_code is not None:
        device_id = _exactly_one_optional_id(
            conn.execute(
                """
                SELECT id
                FROM devices
                WHERE code = %s
                ORDER BY id
                LIMIT 2
                """,
                (lookup_code,),
            ).fetchall()
        )
        if device_id is not None:
            ingest_source_id = _exactly_one_optional_id(
                conn.execute(
                    """
                    SELECT id
                    FROM ingest_sources
                    WHERE kind = 'device'
                      AND device_id = %s
                    ORDER BY id
                    LIMIT 2
                    """,
                    (device_id,),
                ).fetchall()
            )
    return {
        "device_id": device_id,
        "ingest_source_id": ingest_source_id,
        "endpoint_id": endpoint_id,
    }


def load_mqtt_endpoint_limits(conn, endpoint_id: int) -> tuple[int | None, int | None]:
    """Load nullable endpoint limits. Missing endpoint fails closed."""

    if not isinstance(endpoint_id, int) or isinstance(endpoint_id, bool) or endpoint_id <= 0:
        raise MqttRejectionError("endpoint_id must be a positive integer")
    row = conn.execute(
        """
        SELECT max_payload_bytes, max_batch_items
        FROM ingest_endpoints
        WHERE id = %s
        """,
        (endpoint_id,),
    ).fetchone()
    if row is None:
        raise MqttRejectionError("endpoint limits could not be loaded")
    return row[0], row[1]


def interpret_endpoint_limit(value, name: str) -> int | None:
    """NULL means unlimited. Only a positive integer is an active limit.

    Zero and negative values have no CHECK constraint and no approved
    meaning. They are not treated as unlimited.
    """

    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise EndpointLimitInvariantError(
            f"{name} must be NULL or a positive integer; refusing to guess"
        )
    return value


def enforce_mqtt_payload_limit(conn, endpoint_id: int, raw: bytes) -> None:
    """Reject when raw MQTT payload bytes exceed a positive max_payload_bytes."""

    if not isinstance(raw, bytes):
        raise MqttRejectionError("raw payload must be bytes")
    max_payload_bytes, _max_batch_items = load_mqtt_endpoint_limits(conn, endpoint_id)
    limit = interpret_endpoint_limit(max_payload_bytes, "max_payload_bytes")
    if limit is not None and len(raw) > limit:
        raise PayloadTooLargeError("payload exceeds max_payload_bytes")


def enforce_mqtt_batch_limit(conn, endpoint_id: int, item_count: int) -> None:
    """Reject when parsed items exceed a positive max_batch_items."""

    if not isinstance(item_count, int) or isinstance(item_count, bool) or item_count < 0:
        raise MqttRejectionError("item_count must be a non-negative integer")
    _max_payload_bytes, max_batch_items = load_mqtt_endpoint_limits(conn, endpoint_id)
    limit = interpret_endpoint_limit(max_batch_items, "max_batch_items")
    if limit is not None and item_count > limit:
        raise PayloadTooLargeError("batch exceeds max_batch_items")


def classify_pre_tx1_mqtt_rejection(
    exc: BaseException,
    *,
    topic: object,
    device_code: object,
) -> str | None:
    """Map an existing pre-TX1 library error to an allowed rejection reason.

    Missing or non-canonical ``msg_key`` is not classified here; those
    deliveries keep their current ingest behaviour.
    """

    if isinstance(exc, WireParseError):
        return "unparseable"
    if isinstance(exc, PayloadTooLargeError):
        return "payload_too_large"
    from sjv_ingest.orchestrator import EmptyTelegramsBatchError

    if isinstance(exc, EmptyTelegramsBatchError):
        return "unparseable"
    if isinstance(exc, UnknownDeviceError):
        return None
    if isinstance(exc, InactiveDeviceError):
        return "auth_failed"
    if isinstance(exc, AuthResolveError):
        return _classify_auth_resolve_error(exc, topic=topic, device_code=device_code)
    return None


def persist_pre_tx1_mqtt_rejection(
    conn,
    *,
    topic: object,
    device_code: object,
    raw: object,
    received_at: datetime,
    exc: BaseException,
) -> MqttRejectionResult | None:
    """Write a classified pre-TX1 MQTT rejection. Unclassified errors stay unwritten."""

    reason = classify_pre_tx1_mqtt_rejection(exc, topic=topic, device_code=device_code)
    if reason is None:
        return None
    if not isinstance(topic, str) or not isinstance(raw, bytes):
        raise MqttRejectionError(
            "classified MQTT rejection requires a string topic and raw bytes"
        )
    identity = resolve_safe_mqtt_rejection_identity(
        conn,
        device_code if isinstance(device_code, str) else None,
        topic=topic,
    )
    code = device_code if isinstance(device_code, str) and device_code else None
    return write_mqtt_rejection(
        conn,
        topic=topic,
        raw=raw,
        received_at=received_at,
        reason=reason,
        ingest_source_id=identity["ingest_source_id"],
        endpoint_id=identity["endpoint_id"],
        device_id=identity["device_id"],
        device_code=code,
    )


def _classify_auth_resolve_error(
    exc: AuthResolveError, *, topic: object, device_code: object
) -> str | None:
    if not isinstance(topic, str) or not topic:
        return "unparseable"
    match = _TELEGRAMS_TOPIC.fullmatch(topic)
    if match is None:
        return "unparseable"
    if not isinstance(device_code, str) or not device_code:
        return "auth_failed"
    if match.group(1) != device_code:
        return "auth_failed"
    message = str(exc)
    if "endpoint" in message:
        return "endpoint_disabled"
    return "auth_failed"


def _lookup_existing(conn, digest: str, month: date, prior: date):
    rows = conn.execute(
        _LOOKUP_SQL,
        {
            "delivery_sha256": digest,
            "current_month": month,
            "previous_month": prior,
        },
    ).fetchall()
    if not rows:
        return None
    row = rows[0]
    return MqttRejectionResult(
        rejection_id=row[0],
        partition_month=row[1],
        delivery_sha256=digest,
        reason=row[2],
        created=False,
    )


def _safe_detail(digest: str, raw: bytes, device_code: str | None) -> dict:
    detail = {
        "delivery_sha256": digest,
        "size_bytes": len(raw),
        "endpoint_code": ESP_MQTT_ENDPOINT_CODE,
    }
    if isinstance(device_code, str) and device_code:
        detail["device_code"] = device_code
    extra = set(detail) - DETAIL_ALLOWED_KEYS
    if extra:
        raise MqttRejectionError(f"detail contains forbidden keys: {sorted(extra)}")
    return detail


def _require_aware_utc(received_at: datetime) -> datetime:
    if not isinstance(received_at, datetime):
        raise MqttRejectionError("received_at must be a datetime")
    if received_at.tzinfo is None or received_at.utcoffset() is None:
        raise MqttRejectionError("received_at must be timezone-aware")
    return received_at.astimezone(timezone.utc)


def _optional_positive_id(value: int | None, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise MqttRejectionError(f"{name} must be a positive integer when present")
    return value


def _exactly_one_optional_id(rows) -> int | None:
    if not rows or len(rows) != 1:
        return None
    value = rows[0][0]
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        return None
    return value
