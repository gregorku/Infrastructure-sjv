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
    """Authenticated MQTT client has no active ``devices`` row.

    Missing and inactive receivers are ordinary unauthorized deliveries.
    Duplicate active devices and invalid returned ids stay ``AuthResolveError``.
    """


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
    - exactly one active ``devices`` row with ``code = device_code``;
    - exactly one ``ingest_sources`` row with ``kind = 'device'`` for that device
      (``ingest_sources`` has no status column in the current schema);
    - exactly one active MQTT ``ingest_endpoints`` row with ``code = 'esp-mqtt'``.

    Missing or ambiguous bindings fail closed. No inserts or repairs.
    """

    if not isinstance(device_code, str) or not device_code:
        raise AuthResolveError("device_code must be a non-empty string")

    device_id = _exactly_one_id(
        conn.execute(
            """
            SELECT id
            FROM devices
            WHERE code = %s
              AND status = 'active'
            ORDER BY id
            LIMIT 2
            """,
            (device_code,),
        ).fetchall(),
        missing="active device not found for device_code",
        ambiguous="ambiguous active device for device_code",
        missing_error=UnknownDeviceError,
    )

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
