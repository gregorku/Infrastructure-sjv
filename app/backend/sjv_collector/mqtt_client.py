"""Paho MQTT 2.2.0 adapter. The only MQTT client used by the collector."""

from __future__ import annotations

import json
import logging

from paho.mqtt.client import CallbackAPIVersion, Client, MQTT_ERR_SUCCESS
from paho.mqtt.enums import MQTTProtocolVersion

from sjv_collector.config import SUBSCRIBE_QOS, SUBSCRIBE_TOPIC, CollectorConfig

logger = logging.getLogger("sjv_collector.mqtt")

ACK_PUBLISH_QOS = 1
ACK_PUBLISH_TIMEOUT_S = 5.0


def build_client(config: CollectorConfig) -> Client:
    """Persistent MQTT 3.1.1 session with manual ACK. Protocol 5 remains open."""

    client = Client(
        CallbackAPIVersion.VERSION2,
        client_id=config.client_id,
        clean_session=False,
        protocol=MQTTProtocolVersion.MQTTv311,
        manual_ack=True,
        reconnect_on_failure=True,
    )
    client.username_pw_set(config.mqtt_username, config.mqtt_password)
    client.reconnect_delay_set(min_delay=1, max_delay=120)
    client.suppress_exceptions = False
    return client


def subscribe_telegrams(client: Client) -> tuple[int, int | None]:
    """Subscribe to telegrams. The caller must check the return code."""

    rc, mid = client.subscribe(SUBSCRIBE_TOPIC, qos=SUBSCRIBE_QOS)
    return int(rc), mid


def suback_grants_qos1(reason_code_list) -> bool:
    """Return True only when the broker granted QoS 1 for the single subscribe."""

    if not reason_code_list or len(reason_code_list) != 1:
        return False
    reason = reason_code_list[0]
    if getattr(reason, "is_failure", False):
        return False
    value = getattr(reason, "value", reason)
    try:
        granted = int(value)
    except (TypeError, ValueError):
        return False
    return granted == SUBSCRIBE_QOS


def send_puback(client: Client, mid: int, qos: int) -> bool:
    """Send Hop B PUBACK. Failure does not undo a durable TX1 COMMIT."""

    try:
        rc = client.ack(mid, qos)
    except Exception:
        logger.exception("event=mqtt_ack_error mid=%s qos=%s", mid, qos)
        return False
    if rc != MQTT_ERR_SUCCESS:
        logger.error("event=mqtt_ack_error mid=%s qos=%s rc=%s", mid, qos, rc)
        return False
    logger.info("event=mqtt_puback mid=%s qos=%s", mid, qos)
    return True


def application_ack_topic(device_code: str) -> str:
    """Return the approved Application ACK topic for one device code."""

    return f"sjv/v1/dev/{device_code}/ack"


def enqueue_application_ack(client: Client, device_code: str, application_ack):
    """Queue an Application ACK on the Paho client. Does not wait for PUBACK."""

    if not isinstance(device_code, str) or not device_code or any(
        token in device_code for token in ("/", "+", "#")
    ):
        logger.error("event=application_ack_invalid_device")
        return None
    if application_ack is None:
        return None
    try:
        payload = json.dumps(application_ack.to_wire(), separators=(",", ":"))
    except Exception:
        logger.exception("event=application_ack_wire_failed device=%s", device_code)
        return None
    topic = application_ack_topic(device_code)
    try:
        info = client.publish(
            topic,
            payload,
            qos=ACK_PUBLISH_QOS,
            retain=False,
        )
    except Exception:
        logger.exception("event=application_ack_publish_error topic=%s", topic)
        return None
    rc = getattr(info, "rc", info)
    if rc != MQTT_ERR_SUCCESS:
        logger.error("event=application_ack_publish_error topic=%s rc=%s", topic, rc)
        return None
    return info


def confirm_application_ack_publish(
    info,
    *,
    timeout: float = ACK_PUBLISH_TIMEOUT_S,
    topic: str | None = None,
) -> bool:
    """Wait for the broker QoS 1 confirmation of an already queued publish."""

    if info is None:
        return False
    try:
        info.wait_for_publish(timeout=timeout)
        published = bool(info.is_published())
    except Exception:
        logger.exception("event=application_ack_confirm_error topic=%s", topic)
        return False
    if not published:
        logger.error(
            "event=application_ack_confirm_timeout topic=%s timeout_s=%s",
            topic,
            timeout,
        )
        return False
    logger.info("event=application_ack_published topic=%s qos=%s", topic, ACK_PUBLISH_QOS)
    return True


def publish_application_ack(
    client: Client,
    device_code: str,
    application_ack,
    *,
    timeout: float = ACK_PUBLISH_TIMEOUT_S,
) -> bool:
    """Publish an already built Application ACK. Does not decide ACK statuses.

    Waits for the broker QoS 1 confirmation with a finite timeout so a worker
    cannot block indefinitely. Failure does not undo a durable TX2 COMMIT.
    """

    info = enqueue_application_ack(client, device_code, application_ack)
    if info is None:
        return False
    return confirm_application_ack_publish(
        info,
        timeout=timeout,
        topic=application_ack_topic(device_code),
    )
