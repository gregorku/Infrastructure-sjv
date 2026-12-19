"""Unit checks for the MQTT collector adapter. No broker and no database."""

from __future__ import annotations

import ast
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sjv_collector.config import SUBSCRIBE_QOS, SUBSCRIBE_TOPIC
from sjv_collector.delivery import (
    DeliveryJob,
    DeliveryOutcome,
    device_code_from_topic,
    process_delivery,
)
from sjv_collector.mqtt_client import build_client
from sjv_collector.config import CollectorConfig
from sjv_ingest.auth_resolve import AuthResolveError
from sjv_ingest.meter_ingress_filter import IngressFailClosedError
from sjv_ingest.mqtt_rejection import EndpointLimitInvariantError
from sjv_ingest.orchestrator import AcceptedTelegramsDelivery, EmptyTelegramsBatchError
from sjv_ingest.service import IngestRejected
from sjv_ingest.trusted_esp import TrustedEspAuth
from sjv_ingest.wire_esp import WireParseError


RECEIVED = datetime(2026, 12, 19, 16, 0, tzinfo=timezone.utc)
TOPIC = "sjv/v1/dev/ESP-SJV-001/telegrams"
RAW = b'{"v":1}'


def _job(**overrides):
    data = dict(topic=TOPIC, raw=RAW, mid=7, qos=1, received_at=RECEIVED)
    data.update(overrides)
    return DeliveryJob(**data)


def _accepted(*, payload_id):
    return AcceptedTelegramsDelivery(
        payload_id=payload_id,
        payload_partition_month=None if payload_id is None else RECEIVED.date().replace(day=1),
        device_code="ESP-SJV-001",
        auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
        item_indexes=() if payload_id is None else (0,),
        rejected=(),
    )


class FakeConn:
    def __init__(self, durable=True):
        self.durable = durable
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        return SimpleNamespace(fetchone=lambda: (1,) if self.durable else None)


class DeviceCodeTests(unittest.TestCase):
    def test_extracts_device_code(self):
        self.assertEqual(device_code_from_topic(TOPIC), "ESP-SJV-001")

    def test_rejects_other_leaf(self):
        self.assertEqual(device_code_from_topic("sjv/v1/dev/ESP-SJV-001/heartbeat"), "")


class PubackDecisionTests(unittest.TestCase):
    def test_tx1_commit_allows_puback(self):
        result = process_delivery(
            FakeConn(),
            _job(),
            accept=lambda *args, **kwargs: _accepted(payload_id=11),
            evaluate=lambda *args, **kwargs: None,
        )
        self.assertEqual(result.outcome, DeliveryOutcome.TX1_COMMITTED)
        self.assertTrue(result.puback_allowed)

    def test_classified_rejection_requires_durable_row(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        allowed = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        denied = process_delivery(FakeConn(durable=False), _job(), accept=boom)
        self.assertEqual(allowed.outcome, DeliveryOutcome.REJECTION_COMMITTED)
        self.assertTrue(allowed.puback_allowed)
        self.assertEqual(denied.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(denied.puback_allowed)

    def test_r7_all_reject_withholds_puback(self):
        result = process_delivery(
            FakeConn(),
            _job(),
            accept=lambda *args, **kwargs: _accepted(payload_id=None),
            evaluate=lambda conn, accepted: SimpleNamespace(application_ack=object()),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.R7_ALL_REJECT)
        self.assertFalse(result.puback_allowed)

    def test_fail_closed_errors_withhold_puback(self):
        errors = (
            IngressFailClosedError("allowlist"),
            IngestRejected(()),
            EndpointLimitInvariantError("limit"),
            RuntimeError("other"),
        )
        for exc in errors:
            def boom(*args, _exc=exc, **kwargs):
                raise _exc

            result = process_delivery(FakeConn(), _job(), accept=boom)
            self.assertFalse(result.puback_allowed, msg=type(exc).__name__)
            self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)

    def test_auth_error_is_classified_when_durable(self):
        def boom(*args, **kwargs):
            raise AuthResolveError("unknown device")

        result = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        self.assertTrue(result.puback_allowed)

    def test_empty_batch_is_classified_when_durable(self):
        def boom(*args, **kwargs):
            raise EmptyTelegramsBatchError("empty")

        result = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        self.assertTrue(result.puback_allowed)

    def test_passes_original_topic_and_raw(self):
        seen = {}

        def capture(conn, **kwargs):
            seen.update(kwargs)
            return _accepted(payload_id=4)

        process_delivery(FakeConn(), _job(), accept=capture)
        self.assertEqual(seen["topic"], TOPIC)
        self.assertEqual(seen["device_code"], "ESP-SJV-001")
        self.assertIs(seen["raw"], RAW)
        self.assertEqual(seen["received_at"], RECEIVED)

    def test_qos_other_than_one_is_fail_closed(self):
        result = process_delivery(FakeConn(), _job(qos=0))
        self.assertFalse(result.puback_allowed)


class CallbackAndClientTests(unittest.TestCase):
    def test_callback_source_has_no_database_imports(self):
        source = Path(__file__).resolve().parents[1] / "sjv_collector" / "runtime.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        on_message = None
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_on_message":
                on_message = node
        self.assertIsNotNone(on_message)
        text = ast.get_source_segment(source.read_text(encoding="utf-8"), on_message)
        self.assertIsNotNone(text)
        for forbidden in ("accept_telegrams_delivery", "psycopg", "process_delivery"):
            self.assertNotIn(forbidden, text)

    def test_client_uses_manual_ack_and_persistent_session(self):
        config = CollectorConfig(
            database_url="postgresql://example",
            mqtt_host="sjv-mosquitto",
            mqtt_port=1883,
            mqtt_username="sjv-collector",
            mqtt_password="unused",
            client_id="sjv-collector",
            worker_count=1,
            queue_size=2,
            heartbeat_path=None,
        )
        client = build_client(config)
        self.assertTrue(client._manual_ack)
        self.assertFalse(client._clean_session)
        self.assertEqual(client._client_id, b"sjv-collector")
        self.assertEqual(SUBSCRIBE_TOPIC, "sjv/v1/dev/+/telegrams")
        self.assertEqual(SUBSCRIBE_QOS, 1)


if __name__ == "__main__":
    unittest.main()
