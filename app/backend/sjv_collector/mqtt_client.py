"""Paho MQTT 2.2.0 adapter. The only MQTT client used by the collector."""

from __future__ import annotations

import logging

from paho.mqtt.client import CallbackAPIVersion, Client, MQTT_ERR_SUCCESS
from paho.mqtt.enums import MQTTProtocolVersion

from sjv_collector.config import SUBSCRIBE_QOS, SUBSCRIBE_TOPIC, CollectorConfig

logger = logging.getLogger("sjv_collector.mqtt")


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
