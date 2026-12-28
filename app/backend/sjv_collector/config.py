"""Collector runtime settings. Secrets stay in the environment, never in logs."""

from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_MQTT_HOST = "sjv-mosquitto"
DEFAULT_MQTT_PORT = 1883
DEFAULT_WORKERS = 2
DEFAULT_QUEUE_SIZE = 8
DEFAULT_INGRESS_WORKERS = 1
DEFAULT_INGRESS_QUEUE_SIZE = 32
SUBSCRIBE_TOPIC = "sjv/v1/dev/+/telegrams"
SUBSCRIBE_QOS = 1


class CollectorConfigError(ValueError):
    """Collector cannot start with the supplied environment."""


@dataclass(frozen=True)
class CollectorConfig:
    database_url: str
    mqtt_host: str
    mqtt_port: int
    mqtt_username: str
    mqtt_password: str
    client_id: str
    worker_count: int
    queue_size: int
    heartbeat_path: str | None
    mqtt_keepalive: int = 60
    ingress_worker_count: int = DEFAULT_INGRESS_WORKERS
    ingress_queue_size: int = DEFAULT_INGRESS_QUEUE_SIZE


def _require_env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise CollectorConfigError(f"{name} is required")
    return value


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise CollectorConfigError(f"{name} must be a positive integer") from exc
    if value < 1:
        raise CollectorConfigError(f"{name} must be a positive integer")
    return value


def load_config() -> CollectorConfig:
    """Load collector settings. MQTT host defaults to the internal broker."""

    database_url = _require_env("SJV_DATABASE_URL").replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    username = _require_env("MQTT_COLLECTOR_USER")
    password = _require_env("MQTT_COLLECTOR_PASSWORD")
    client_id = os.environ.get("MQTT_CLIENT_ID") or username
    if not client_id:
        raise CollectorConfigError("MQTT client_id must be a stable non-empty value")
    host = os.environ.get("MQTT_HOST") or DEFAULT_MQTT_HOST
    port = _positive_int("MQTT_PORT", DEFAULT_MQTT_PORT)
    heartbeat = os.environ.get("COLLECTOR_HEARTBEAT_PATH") or None
    return CollectorConfig(
        database_url=database_url,
        mqtt_host=host,
        mqtt_port=port,
        mqtt_username=username,
        mqtt_password=password,
        client_id=client_id,
        worker_count=_positive_int("COLLECTOR_WORKERS", DEFAULT_WORKERS),
        queue_size=_positive_int("COLLECTOR_QUEUE_SIZE", DEFAULT_QUEUE_SIZE),
        heartbeat_path=heartbeat,
        ingress_worker_count=_positive_int(
            "COLLECTOR_INGRESS_WORKERS", DEFAULT_INGRESS_WORKERS
        ),
        ingress_queue_size=_positive_int(
            "COLLECTOR_INGRESS_QUEUE_SIZE", DEFAULT_INGRESS_QUEUE_SIZE
        ),
    )
