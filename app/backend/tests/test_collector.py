"""Unit checks for the MQTT collector adapter. No broker and no database."""

from __future__ import annotations

import ast
import threading
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sjv_collector.config import SUBSCRIBE_QOS, SUBSCRIBE_TOPIC, CollectorConfig
from sjv_collector.delivery import (
    DeliveryJob,
    DeliveryOutcome,
    DeliveryResult,
    device_code_from_topic,
    process_delivery,
    rejection_is_durable,
)
from sjv_collector.mqtt_client import build_client, suback_grants_qos1
from sjv_collector.runtime import CollectorRuntime, CollectorStartError
from sjv_ingest.auth_resolve import AuthResolveError
from sjv_ingest.meter_ingress_filter import IngressFailClosedError
from sjv_ingest.mqtt_rejection import (
    EndpointLimitInvariantError,
    previous_utc_month,
    utc_partition_month,
)
from sjv_ingest.orchestrator import AcceptedTelegramsDelivery, EmptyTelegramsBatchError
from sjv_ingest.service import IngestRejected
from sjv_ingest.trusted_esp import TrustedEspAuth
from sjv_ingest.wire_esp import WireParseError

import sjv_collector.runtime as runtime_mod


RECEIVED = datetime(2026, 12, 19, 16, 0, tzinfo=timezone.utc)
TOPIC = "sjv/v1/dev/ESP-SJV-001/telegrams"
RAW = b'{"v":1}'
CURRENT_MONTH = utc_partition_month(RECEIVED)
PREVIOUS_MONTH = previous_utc_month(CURRENT_MONTH)
OLDER_MONTH = date(2026, 10, 1)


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
    def __init__(self, durable=True, *, partition_month=CURRENT_MONTH, error=None):
        self.durable = durable
        self.partition_month = partition_month
        self.error = error
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        if self.error is not None:
            raise self.error
        if not self.durable:
            return SimpleNamespace(fetchone=lambda: None)
        if params is not None and self.partition_month not in params[1:]:
            return SimpleNamespace(fetchone=lambda: None)
        return SimpleNamespace(fetchone=lambda: (self.partition_month,))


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

    def test_rejection_hash_only_in_older_partition_withholds_puback(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        conn = FakeConn(durable=True, partition_month=OLDER_MONTH)
        result = process_delivery(conn, _job(), accept=boom)
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)
        sql, params = conn.queries[0]
        self.assertIn("partition_month", sql)
        self.assertEqual(params[1], CURRENT_MONTH)
        self.assertEqual(params[2], PREVIOUS_MONTH)

    def test_rejection_in_previous_month_is_durable(self):
        digest_conn = FakeConn(durable=True, partition_month=PREVIOUS_MONTH)
        self.assertTrue(rejection_is_durable(digest_conn, TOPIC, RAW, RECEIVED))

    def test_sql_error_during_rejection_verify_is_fail_closed(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        result = process_delivery(
            FakeConn(error=RuntimeError("sql verify failed")),
            _job(),
            accept=boom,
        )
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)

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


def _runtime():
    return CollectorRuntime(
        CollectorConfig(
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
    )


class RuntimeFailClosedTests(unittest.TestCase):
    def setUp(self):
        self.runtime = _runtime()
        self.runtime._accepting.set()
        self.acks = []
        self._original_puback = runtime_mod.send_puback
        runtime_mod.send_puback = lambda client, mid, qos: self.acks.append(mid) or True

    def tearDown(self):
        runtime_mod.send_puback = self._original_puback

    def _handle(self, accept, conn=None):
        original = runtime_mod.process_delivery

        def process(conn_worker, job):
            return original(conn_worker, job, accept=accept)

        runtime_mod.process_delivery = process
        try:
            return self.runtime._handle_job(conn or FakeConn(), _job())
        finally:
            runtime_mod.process_delivery = original

    def _assert_fail_closed_stopped(self):
        self.assertEqual(self.acks, [])
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())

    def test_ingress_fail_closed_error_stops_runtime(self):
        def boom(*args, **kwargs):
            raise IngressFailClosedError("allowlist")

        self._handle(boom)
        self._assert_fail_closed_stopped()

    def test_ingest_rejected_stops_runtime(self):
        def boom(*args, **kwargs):
            raise IngestRejected(())

        self._handle(boom)
        self._assert_fail_closed_stopped()

    def test_endpoint_limit_invariant_stops_runtime(self):
        def boom(*args, **kwargs):
            raise EndpointLimitInvariantError("limit")

        self._handle(boom)
        self._assert_fail_closed_stopped()

    def test_rejection_verify_error_stops_runtime(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        self._handle(boom, conn=FakeConn(error=RuntimeError("sql verify failed")))
        self._assert_fail_closed_stopped()

    def test_r7_all_reject_does_not_stop_runtime(self):
        def accept(*args, **kwargs):
            return _accepted(payload_id=None)

        original = runtime_mod.process_delivery

        def process(conn_worker, job):
            return original(
                conn_worker,
                job,
                accept=accept,
                evaluate=lambda conn, accepted: SimpleNamespace(application_ack=object()),
            )

        runtime_mod.process_delivery = process
        try:
            self.runtime._handle_job(FakeConn(), _job())
        finally:
            runtime_mod.process_delivery = original
        self.assertEqual(self.acks, [])
        self.assertFalse(self.runtime.ingress_blocked)
        self.assertTrue(self.runtime._accepting.is_set())

    def test_fail_closed_skips_later_job_without_puback(self):
        def boom(*args, **kwargs):
            raise IngressFailClosedError("allowlist")

        self._handle(boom)
        later = _job(mid=8)
        self.runtime._handle_job(FakeConn(), later)
        self.assertEqual(self.acks, [])
        self.assertTrue(self.runtime.ingress_blocked)

    def test_inflight_tx1_skips_puback_after_other_worker_fail_closed(self):
        self.runtime._client = SimpleNamespace(is_connected=lambda: True)
        b_entered = threading.Event()
        allow_b_tx1 = threading.Event()
        tx2_attempted = threading.Event()
        original_process = runtime_mod.process_delivery
        original_tx2 = runtime_mod.finish_tx2

        def process(conn_worker, job):
            if job.mid == 11:
                b_entered.set()
                if not allow_b_tx1.wait(5):
                    raise TimeoutError("worker B TX1 was not released")
                return DeliveryResult(
                    outcome=DeliveryOutcome.TX1_COMMITTED,
                    puback_allowed=True,
                    accepted=_accepted(payload_id=21),
                )
            if job.mid == 12:
                if not b_entered.wait(5):
                    raise TimeoutError("worker B did not enter process_delivery")
                return DeliveryResult(
                    outcome=DeliveryOutcome.FAIL_CLOSED,
                    puback_allowed=False,
                    error=IngressFailClosedError("allowlist"),
                )
            return original_process(conn_worker, job)

        def finish(conn_worker, result):
            tx2_attempted.set()
            return None

        runtime_mod.process_delivery = process
        runtime_mod.finish_tx2 = finish
        worker_b = threading.Thread(
            target=self.runtime._handle_job,
            args=(FakeConn(), _job(mid=11)),
        )
        worker_a = threading.Thread(
            target=self.runtime._handle_job,
            args=(FakeConn(), _job(mid=12)),
        )
        try:
            worker_b.start()
            self.assertTrue(b_entered.wait(5))
            worker_a.start()
            worker_a.join(5)
            self.assertFalse(worker_a.is_alive())
            self.assertTrue(self.runtime.ingress_blocked)
            allow_b_tx1.set()
            worker_b.join(5)
            self.assertFalse(worker_b.is_alive())
        finally:
            allow_b_tx1.set()
            runtime_mod.process_delivery = original_process
            runtime_mod.finish_tx2 = original_tx2
        self.assertEqual(self.acks, [])
        self.assertTrue(tx2_attempted.is_set())
        self.assertIn(("tx1_committed", 21), self.runtime.events)
        self.assertFalse(any(event[0] == "puback" for event in self.runtime.events))
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())

    def test_reconnect_does_not_resume_blocked_ingress(self):
        self.runtime._block_ingress(reason="test")
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())
        with self.assertRaises(CollectorStartError):
            self.runtime._start_mqtt()
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())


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

    def test_sigterm_handler_stops_runtime(self):
        source = (
            Path(__file__).resolve().parents[1] / "sjv_collector" / "runtime.py"
        ).read_text(encoding="utf-8")
        self.assertIn("signal.SIGTERM", source)
        self.assertIn("runtime.stop()", source)

    def test_runtime_waits_for_workers_and_suback(self):
        source = (
            Path(__file__).resolve().parents[1] / "sjv_collector" / "runtime.py"
        ).read_text(encoding="utf-8")
        self.assertIn("on_subscribe", source)
        self.assertIn("_wait_for_workers", source)
        self.assertIn("MQTT SUBACK QoS 1 was not received", source)
        self.assertNotIn("MQTT CONNACK was not received", source)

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
        self.assertFalse(client.suppress_exceptions)
        self.assertEqual(SUBSCRIBE_TOPIC, "sjv/v1/dev/+/telegrams")
        self.assertEqual(SUBSCRIBE_QOS, 1)

    def test_suback_requires_granted_qos1(self):
        self.assertTrue(suback_grants_qos1([SimpleNamespace(value=1, is_failure=False)]))
        self.assertFalse(suback_grants_qos1([SimpleNamespace(value=0, is_failure=False)]))
        self.assertFalse(suback_grants_qos1([SimpleNamespace(value=0x80, is_failure=True)]))
        self.assertFalse(suback_grants_qos1([]))


if __name__ == "__main__":
    unittest.main()
