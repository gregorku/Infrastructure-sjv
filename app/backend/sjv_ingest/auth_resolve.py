"""Resolve authenticated ESP device_code → TrustedEspAuth (library-only).

Identity comes only from the authenticated device_code and database bindings.
Wire JSON is never consulted. No inserts or schema repairs.
"""

from __future__ import annotations

import re

from sjv_ingest.trusted_esp import TrustedEspAuth

ESP_MQTT_ENDPOINT_CODE = "esp-mqtt"

_TELEGRAMS_TOPIC = re.compile(r"^sjv/v1/dev/([^/]+)/telegrams$")


class AuthResolveError(ValueError):
    """Fail-closed identity / topic binding failure before trusted accept."""


class UnknownDeviceError(AuthResolveError):
    """Authenticated MQTT client has no ``devices`` row for ``device_code``.

    Completely unknown receivers stay ordinary unauthorized deliveries.
    Known ``disabled`` or ``revoked`` receivers are ``InactiveDeviceError``.
    Duplicate devices and invalid returned ids stay ``AuthResolveError``.
    """


INACTIVE_DEVICE_STATUSES = frozenset({"disabled", "revoked"})


class InactiveDeviceError(AuthResolveError):
    """Known receiver exists but is disabled or revoked.

    ``status`` is the ``devices.status`` that blocked ingest. This is not
    ``UnknownDeviceError`` and is not an endpoint-status error.
    """

    def __init__(self, message: str, *, status: str):
        super().__init__(message)
        self.status = status


def assert_topic_matches_device(topic: str, device_code: str) -> str:
    """Require ``sjv/v1/dev/{device_code}/telegrams`` with exact code match.

    Returns the extracted device code (identical to ``device_code``).
    """

    if not isinstance(topic, str) or not topic:
        raise AuthResolveError("topic must be a non-empty string")
    if not isinstance(device_code, str) or not device_code:
        raise AuthResolveError("device_code must be a non-empty string")

    match = _TELEGRAMS_TOPIC.fullmatch(topic)
    if match is None:
        raise AuthResolveError("topic is not an allowed ESP telegrams topic")
    extracted = match.group(1)
    if extracted != device_code:
        raise AuthResolveError("topic device_code does not match authenticated identity")
    return extracted


def resolve_trusted_auth(conn, device_code: str) -> TrustedEspAuth:
    """Load TrustedEspAuth for an authenticated active device_code.

    Requires:
    - exactly one ``devices`` row with ``code = device_code`` and
      ``status = 'active'``. A missing row is ``UnknownDeviceError``. A known
      ``disabled`` or ``revoked`` row is ``InactiveDeviceError``;
    - exactly one ``ingest_sources`` row with ``kind = 'device'`` for that device
      (``ingest_sources`` has no status column in the current schema);
    - exactly one active MQTT ``ingest_endpoints`` row with ``code = 'esp-mqtt'``.

    Missing or ambiguous bindings fail closed. No inserts or repairs.
    Receiver status is distinct from endpoint status and from a database error.
    """

    if not isinstance(device_code, str) or not device_code:
        raise AuthResolveError("device_code must be a non-empty string")

    device_id = _active_device_id(conn, device_code)

    ingest_source_id = _exactly_one_id(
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
        ).fetchall(),
        missing="device ingest_source not found",
        ambiguous="ambiguous device ingest_source",
    )

    endpoint_id = _exactly_one_id(
        conn.execute(
            """
            SELECT id
            FROM ingest_endpoints
            WHERE code = %s
              AND transport = 'mqtt'
              AND status = 'active'
            ORDER BY id
            LIMIT 2
            """,
            (ESP_MQTT_ENDPOINT_CODE,),
        ).fetchall(),
        missing="active esp-mqtt endpoint not found",
        ambiguous="ambiguous active esp-mqtt endpoint",
    )

    return TrustedEspAuth(
        device_id=device_id,
        ingest_source_id=ingest_source_id,
        endpoint_id=endpoint_id,
    )


def _active_device_id(conn, device_code: str) -> int:
    """Return the unique active device id, distinguishing missing and inactive."""

    rows = conn.execute(
        """
        SELECT id, status
        FROM devices
        WHERE code = %s
        ORDER BY id
        LIMIT 2
        """,
        (device_code,),
    ).fetchall()
    if not rows:
        raise UnknownDeviceError("device not found for device_code")
    if len(rows) > 1:
        raise AuthResolveError("ambiguous device for device_code")
    device_id, status = rows[0][0], rows[0][1]
    if not isinstance(device_id, int) or isinstance(device_id, bool) or device_id <= 0:
        raise AuthResolveError("device id is not a positive integer")
    if not isinstance(status, str):
        raise AuthResolveError("device status is not a string")
    if status == "active":
        return device_id
    if status in INACTIVE_DEVICE_STATUSES:
        raise InactiveDeviceError(
            f"{status} device is not allowed for device_code",
            status=status,
        )
    raise AuthResolveError("device status is not allowed for device_code")


def _exactly_one_id(
    rows,
    *,
    missing: str,
    ambiguous: str,
    missing_error: type[AuthResolveError] = AuthResolveError,
) -> int:
    if not rows:
        raise missing_error(missing)
    if len(rows) > 1:
        raise AuthResolveError(ambiguous)
    value = rows[0][0]
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise AuthResolveError(missing)
    return value
