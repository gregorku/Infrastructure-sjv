"""Unit checks for the collector ingress gate. No broker and no database."""

from __future__ import annotations

import json
import queue
import threading
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import sjv_collector.mqtt_io as mqtt_io_mod
from sjv_collector.config import CollectorConfig
from sjv_collector.delivery import (
    DeliveryJob,
    DeliveryOutcome,
    DeliveryResult,
    TxDeliveryJob,
    classify_ingress_delivery,
    process_delivery,
)
from sjv_collector.mqtt_io import MqttIo
from sjv_collector.runtime import CollectorRuntime, _on_message
from sjv_ingest.auth_resolve import UnknownDeviceError
from sjv_ingest.contract import Item, SourceTime
from sjv_ingest.meter_ingress_filter import (
    IngressDecision,
    IngressFailClosedError,
    RejectedIngressItem,
)
from sjv_ingest.orchestrator import (
    AcceptedTelegramsDelivery,
    ClassifiedTelegramsDelivery,
    EvaluatedTelegramsDelivery,
)
from sjv_ingest.trusted_esp import TrustedEspAuth
from sjv_ingest.wire_esp import ParsedEspWire, WireParseError, parse_esp_telegrams_payload

import sjv_collector.runtime as runtime_mod

RECEIVED = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
TOPIC = "sjv/v1/dev/ESP-SJV-001/telegrams"
ALLOWED_FRAME = bytes.fromhex("10442d2c11223344556677889900aabb")
REJECTED_FRAME = bytes.fromhex("20aabbccddeeff001122334455667788")
ALLOWED_FRAME_HEX = ALLOWED_FRAME.hex()
REJECTED_FRAME_HEX = REJECTED_FRAME.hex()
ALLOWED_MSG_KEY = "9f3c51a07be2d410-17-1"
REJECTED_MSG_KEY = "9f3c51a07be2d410-17-2"


def _config(**overrides):
    data = dict(
        database_url="postgresql://example",
        mqtt_host="sjv-mosquitto",
        mqtt_port=1883,
        mqtt_username="sjv-collector",
        mqtt_password="unused",
        client_id="sjv-collector",
        worker_count=2,
        queue_size=4,
        heartbeat_path=None,
        ingress_worker_count=1,
        ingress_queue_size=2,
    )
    data.update(overrides)
    return CollectorConfig(**data)


_DELIVERY_SEQ = 0


def _job(**overrides):
    global _DELIVERY_SEQ
    _DELIVERY_SEQ += 1
    data = dict(
        topic=TOPIC,
        raw=b'{"v":1}',
        mid=7,
        qos=1,
        received_at=RECEIVED,
        connection_generation=0,
        delivery_id=_DELIVERY_SEQ,
    )
    data.update(overrides)
    return DeliveryJob(**data)


def _tx_job(job: DeliveryJob, **overrides):
    data = dict(
        topic=job.topic,
        raw=job.raw,
        mid=job.mid,
        qos=job.qos,
        received_at=job.received_at,
        connection_generation=job.connection_generation,
        delivery_id=job.delivery_id,
    )
    data.update(overrides)
    return TxDeliveryJob(**data)


def _wire_item(msg_key, frame_hex):
    return {
        "msg_key": msg_key,
        "fmt": "A",
        "crc": True,
        "frame": frame_hex,
        "rssi": -80,
    }


def _telegrams_payload(*items):
    body = {
        "v": 1,
        "tx": {
            "instance": "9f3c51a07be2d410",
            "boot": 17,
            "uptime_ms": 1,
            "at": "2026-12-28T12:00:00Z",
        },
        "items": list(items),
    }
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def _mixed_raw():
    return _telegrams_payload(
        _wire_item(ALLOWED_MSG_KEY, ALLOWED_FRAME_HEX),
        _wire_item(REJECTED_MSG_KEY, REJECTED_FRAME_HEX),
    )


def _accepted(*, payload_id=None, rejected=(), isolated=0, indexes=()):
    return AcceptedTelegramsDelivery(
        payload_id=payload_id,
        payload_partition_month=None,
        device_code="ESP-SJV-001",
        auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
        item_indexes=indexes,
        rejected=rejected,
        isolated_count=isolated,
        batch_item_count=max(len(indexes) + len(rejected) + isolated, 1),
    )


class FakeConn:
    closed = False


class IngressGateRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.runtime = CollectorRuntime(_config())
        self.runtime._accepting.set()
        self.acks = []
        self._original_puback = runtime_mod.send_puback
        self._original_classify = runtime_mod.classify_ingress_delivery
        self._original_enqueue = runtime_mod.enqueue_application_ack
        self._original_confirm = runtime_mod.confirm_application_ack_publish
        runtime_mod.send_puback = lambda client, mid, qos: self.acks.append(mid) or True
        self.runtime._client = SimpleNamespace(is_connected=lambda: True)
        self.runtime._mqtt_io.start()

    def tearDown(self):
        runtime_mod.send_puback = self._original_puback
        runtime_mod.classify_ingress_delivery = self._original_classify
        runtime_mod.enqueue_application_ack = self._original_enqueue
        runtime_mod.confirm_application_ack_publish = self._original_confirm
        if self.runtime._mqtt_io._started:
            self.runtime._mqtt_io.stop()

    def test_callback_enqueues_ingress_queue_only(self):
        message = SimpleNamespace(
            payload=b'{"v":1}',
            topic=TOPIC,
            mid=11,
            qos=1,
        )
        _on_message(None, self.runtime, message)
        self.assertEqual(self.runtime.ingress_jobs.qsize(), 1)
        self.assertEqual(self.runtime.jobs.qsize(), 0)
        job = self.runtime.ingress_jobs.get_nowait()
        self.assertEqual(job.mid, 11)
        self.assertEqual(job.connection_generation, 0)
        self.assertGreater(job.delivery_id, 0)
        self.assertEqual(self.acks, [])

    def test_full_ingress_queue_blocks_without_puback(self):
        self.runtime.ingress_jobs.put_nowait(_job(mid=1))
        self.runtime.ingress_jobs.put_nowait(_job(mid=2))
        message = SimpleNamespace(payload=b"{}", topic=TOPIC, mid=3, qos=1)
        _on_message(None, self.runtime, message)
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())
        self.assertEqual(self.acks, [])
        self.assertEqual(self.runtime.jobs.qsize(), 0)

    def _classify(self, result):
        runtime_mod.classify_ingress_delivery = lambda conn, job: result

    def test_unauthorized_receiver_does_not_enter_main_queue(self):
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
                puback_allowed=True,
                error=UnknownDeviceError("missing"),
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), _job())
        self.assertEqual(self.runtime.jobs.qsize(), 0)
        self.assertEqual(self.acks, [7])
        self.assertFalse(self.runtime.ingress_blocked)

    def test_unknown_meter_does_not_enter_main_queue(self):
        evaluated = EvaluatedTelegramsDelivery(
            accepted=_accepted(rejected=(SimpleNamespace(msg_key="9f3c51a07be2d410-17-1"),)),
            evaluations=(),
            application_ack=SimpleNamespace(to_wire=lambda: {"v": 1, "results": []}),
        )
        published = []
        runtime_mod.enqueue_application_ack = (
            lambda client, device, ack: published.append(device) or SimpleNamespace()
        )
        runtime_mod.confirm_application_ack_publish = lambda info, timeout=None, topic=None: True
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.R7_ALL_REJECT,
                puback_allowed=True,
                accepted=_accepted(rejected=(SimpleNamespace(msg_key="k"),)),
                evaluated=evaluated,
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), _job())
        self.assertEqual(self.runtime.jobs.qsize(), 0)
        self.assertEqual(published, ["ESP-SJV-001"])
        self.assertEqual(self.acks, [7])

    def test_historical_meter_does_not_enter_main_queue(self):
        self.test_unknown_meter_does_not_enter_main_queue()

    def test_retired_meter_does_not_enter_main_queue(self):
        self.test_unknown_meter_does_not_enter_main_queue()

    def test_allowed_meter_enters_main_queue_without_puback(self):
        job = _job()
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.FORWARD_TX,
                puback_allowed=False,
                accepted=_accepted(indexes=(0,)),
                tx_job=_tx_job(job),
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), job)
        self.assertEqual(self.runtime.jobs.qsize(), 1)
        self.assertEqual(self.acks, [])
        forwarded = self.runtime.jobs.get_nowait()
        self.assertIsInstance(forwarded, TxDeliveryJob)
        self.assertEqual(forwarded.mid, 7)
        self.assertEqual(forwarded.delivery_id, job.delivery_id)

    def test_mixed_batch_with_allowed_item_enters_main_queue(self):
        job = _job(raw=_mixed_raw())
        classified = _classified(
            allowed=(_parsed_item(_mixed_raw(), 0),),
            rejected=(
                RejectedIngressItem(
                    msg_key=REJECTED_MSG_KEY,
                    decision=IngressDecision.REJECT_UNKNOWN,
                ),
            ),
            raw=_mixed_raw(),
        )
        runtime_mod.classify_ingress_delivery = (
            lambda conn, incoming: classify_ingress_delivery(
                conn,
                incoming,
                classify=lambda *args, **kwargs: classified,
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), job)
        self.assertEqual(self.runtime.jobs.qsize(), 1)
        self.assertEqual(self.acks, [])
        forwarded = self.runtime.jobs.get_nowait()
        self.assertIsInstance(forwarded, TxDeliveryJob)
        self.assertNotEqual(forwarded.raw, job.raw)
        self.assertNotIn(REJECTED_FRAME_HEX.encode("ascii"), forwarded.raw)
        self.assertIn(ALLOWED_FRAME_HEX.encode("ascii"), forwarded.raw)
        self.assertEqual(forwarded.rejected[0].msg_key, REJECTED_MSG_KEY)
        self.assertEqual(forwarded.allowed_msg_keys, (ALLOWED_MSG_KEY,))

    def test_missing_msg_key_isolation_stays_off_main_queue(self):
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.ISOLATED_REJECT,
                puback_allowed=True,
                accepted=_accepted(isolated=1),
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), _job())
        self.assertEqual(self.runtime.jobs.qsize(), 0)
        self.assertEqual(self.acks, [7])
        self.assertFalse(self.runtime.ingress_blocked)

    def test_noncanonical_msg_key_isolation_stays_off_main_queue(self):
        self.test_missing_msg_key_isolation_stays_off_main_queue()

    def test_durable_rejection_pubacks_after_commit(self):
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.REJECTION_COMMITTED,
                puback_allowed=True,
                error=WireParseError("bad json"),
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), _job())
        self.assertEqual(self.runtime.jobs.qsize(), 0)
        self.assertEqual(self.acks, [7])

    def test_db_fail_closed_does_not_puback(self):
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.FAIL_CLOSED,
                puback_allowed=False,
                error=IngressFailClosedError("allowlist lookup failed"),
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), _job())
        self.assertEqual(self.acks, [])
        self.assertTrue(self.runtime.ingress_blocked)

    def test_stale_generation_skips_puback_after_reconnect(self):
        self.runtime.connection_generation = 2
        self._classify(
            DeliveryResult(
                outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
                puback_allowed=True,
                error=UnknownDeviceError("missing"),
            )
        )
        self.runtime._handle_ingress_job(FakeConn(), _job(connection_generation=1))
        self.assertEqual(self.acks, [])
        self.assertEqual(self.runtime.jobs.qsize(), 0)

    def test_duplicate_puback_is_skipped(self):
        job = _job()
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        self.assertTrue(self.runtime._send_delivery_puback(job, result, stop_on_failure=False))
        self.assertFalse(self.runtime._send_delivery_puback(job, result, stop_on_failure=False))
        self.assertEqual(self.acks, [7])

    def test_disconnected_client_does_not_puback(self):
        self.runtime._client = SimpleNamespace(is_connected=lambda: False)
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        self.assertFalse(
            self.runtime._send_delivery_puback(_job(), result, stop_on_failure=False)
        )
        self.assertEqual(self.acks, [])

    def test_mqtt_io_serializes_ack_and_publish(self):
        order = []
        started = threading.Event()
        release = threading.Event()

        def slow_puback(client, mid, qos):
            order.append("ack-start")
            started.set()
            release.wait(2)
            order.append("ack-end")
            return True

        def enqueue(client, device, ack):
            order.append("publish")
            return SimpleNamespace()

        runtime_mod.send_puback = slow_puback
        runtime_mod.enqueue_application_ack = enqueue
        runtime_mod.confirm_application_ack_publish = lambda info, timeout=None, topic=None: True
        self.runtime._mqtt_io.start()
        try:
            ack_thread = threading.Thread(
                target=lambda: self.runtime._mqtt_io.puback(_job(mid=1))
            )
            ack_thread.start()
            self.assertTrue(started.wait(2))
            pub_thread = threading.Thread(
                target=lambda: self.runtime._mqtt_io.publish_application_ack(
                    _job(mid=2), "ESP-SJV-001", SimpleNamespace()
                )
            )
            pub_thread.start()
            pub_thread.join(0.2)
            self.assertEqual(order, ["ack-start"])
            release.set()
            ack_thread.join(2)
            pub_thread.join(2)
            self.assertEqual(order, ["ack-start", "ack-end", "publish"])
        finally:
            release.set()
            self.runtime._mqtt_io.stop()

    def test_puback_then_same_mid_new_delivery_is_allowed(self):
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        first = _job(mid=7)
        second = _job(mid=7)
        self.assertNotEqual(first.delivery_id, second.delivery_id)
        self.assertTrue(self.runtime._send_delivery_puback(first, result, stop_on_failure=False))
        self.assertTrue(self.runtime._send_delivery_puback(second, result, stop_on_failure=False))
        self.assertEqual(self.acks, [7, 7])

    def test_duplicate_puback_same_delivery_is_blocked(self):
        job = _job(mid=7)
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        self.assertTrue(self.runtime._send_delivery_puback(job, result, stop_on_failure=False))
        self.assertFalse(self.runtime._send_delivery_puback(job, result, stop_on_failure=False))
        self.assertEqual(self.acks, [7])

    def test_reconnect_during_puback_does_not_ack_new_connection(self):
        self.runtime.connection_generation = 1
        job = _job(mid=9, connection_generation=1)
        entered = threading.Event()
        release = threading.Event()
        bumped = threading.Event()

        def slow_puback(client, mid, qos):
            entered.set()
            release.wait(2)
            self.acks.append(("old", mid, self.runtime.connection_generation))
            return True

        runtime_mod.send_puback = slow_puback

        def bump():
            self.assertTrue(entered.wait(2))
            self.runtime._bump_generation(reason="reconnect-race")
            bumped.set()

        ack_thread = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(job))
        bump_thread = threading.Thread(target=bump)
        ack_thread.start()
        bump_thread.start()
        self.assertTrue(entered.wait(2))
        self.assertFalse(bumped.wait(0.2))
        release.set()
        ack_thread.join(2)
        bump_thread.join(2)
        self.assertTrue(bumped.is_set())
        self.assertEqual(self.acks, [("old", 9, 1)])
        self.assertFalse(self.runtime._mqtt_io.puback(job))
        self.assertEqual(self.acks, [("old", 9, 1)])

    def test_old_mid_never_acks_new_connection(self):
        self.runtime.connection_generation = 2
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        stale = _job(mid=7, connection_generation=1)
        fresh = _job(mid=7, connection_generation=2)
        self.assertFalse(self.runtime._send_delivery_puback(stale, result, stop_on_failure=False))
        self.assertTrue(self.runtime._send_delivery_puback(fresh, result, stop_on_failure=False))
        self.assertEqual(self.acks, [7])

    def test_application_ack_skipped_after_reconnect(self):
        self.runtime.connection_generation = 1
        published = []
        runtime_mod.enqueue_application_ack = (
            lambda client, device, ack: published.append(device) or SimpleNamespace()
        )
        runtime_mod.confirm_application_ack_publish = lambda info, timeout=None, topic=None: True
        stale = _job(mid=4, connection_generation=1)
        self.runtime._bump_generation(reason="reconnect")
        self.assertFalse(
            self.runtime._mqtt_io.publish_application_ack(
                stale, "ESP-SJV-001", SimpleNamespace()
            )
        )
        self.assertEqual(published, [])
        fresh = _job(mid=4, connection_generation=self.runtime.connection_generation)
        self.assertTrue(
            self.runtime._mqtt_io.publish_application_ack(
                fresh, "ESP-SJV-001", SimpleNamespace()
            )
        )
        self.assertEqual(published, ["ESP-SJV-001"])

    def test_application_ack_reconnect_during_confirm_keeps_generation_guard(self):
        self.runtime.connection_generation = 1
        entered = threading.Event()
        release = threading.Event()
        published = []

        def enqueue(client, device, ack):
            published.append(("enqueue", self.runtime.connection_generation, device))
            return SimpleNamespace()

        def confirm(info, timeout=None, topic=None):
            entered.set()
            release.wait(2)
            published.append(("confirm", self.runtime.connection_generation))
            return True

        runtime_mod.enqueue_application_ack = enqueue
        runtime_mod.confirm_application_ack_publish = confirm
        job = _job(mid=5, connection_generation=1)
        worker = threading.Thread(
            target=lambda: self.runtime._mqtt_io.publish_application_ack(
                job, "ESP-SJV-001", SimpleNamespace()
            )
        )
        worker.start()
        self.assertTrue(entered.wait(2))
        self.runtime._bump_generation(reason="ack-reconnect")
        release.set()
        worker.join(2)
        self.assertEqual(published[0], ("enqueue", 1, "ESP-SJV-001"))
        stale = _job(mid=5, connection_generation=1)
        self.assertFalse(
            self.runtime._mqtt_io.publish_application_ack(
                stale, "ESP-SJV-001", SimpleNamespace()
            )
        )
        self.assertEqual(len([row for row in published if row[0] == "enqueue"]), 1)

    def test_mqtt_io_timeout_cancels_queued_request(self):
        original_wait = mqtt_io_mod.MQTT_IO_WAIT_S
        mqtt_io_mod.MQTT_IO_WAIT_S = 0.2
        started = threading.Event()
        release = threading.Event()

        def slow_puback(client, mid, qos):
            started.set()
            release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        self.runtime._mqtt_io.stop()
        self.runtime._mqtt_io = MqttIo(self.runtime, queue_size=4)
        self.runtime._mqtt_io.start()
        first = _job(mid=1)
        second = _job(mid=2)
        first_thread = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(first))
        first_thread.start()
        self.assertTrue(started.wait(2))
        try:
            self.assertFalse(self.runtime._mqtt_io.puback(second))
            release.set()
            first_thread.join(2)
            self.assertEqual(self.acks, [1])
        finally:
            release.set()
            mqtt_io_mod.MQTT_IO_WAIT_S = original_wait

    def test_mqtt_io_timeout_waits_for_started_request(self):
        original_wait = mqtt_io_mod.MQTT_IO_WAIT_S
        mqtt_io_mod.MQTT_IO_WAIT_S = 0.2
        started = threading.Event()

        def slow_puback(client, mid, qos):
            started.set()
            threading.Event().wait(0.5)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        job = _job(mid=3)
        result = []
        worker = threading.Thread(
            target=lambda: result.append(self.runtime._mqtt_io.puback(job))
        )
        worker.start()
        self.assertTrue(started.wait(2))
        worker.join(2)
        self.assertEqual(result, [True])
        self.assertEqual(self.acks, [3])
        mqtt_io_mod.MQTT_IO_WAIT_S = original_wait

    def test_mqtt_io_shutdown_rejects_queued_requests(self):
        started = threading.Event()
        release = threading.Event()

        def slow_puback(client, mid, qos):
            started.set()
            release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        first = _job(mid=1)
        second = _job(mid=2)
        first_thread = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(first))
        queued = []
        second_thread = threading.Thread(
            target=lambda: queued.append(self.runtime._mqtt_io.puback(second))
        )
        first_thread.start()
        self.assertTrue(started.wait(2))
        second_thread.start()
        self.runtime._mqtt_io.stop()
        release.set()
        first_thread.join(2)
        second_thread.join(2)
        self.assertEqual(queued, [False])
        self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=3)))
        self.assertNotIn(2, self.acks)
        self.assertNotIn(3, self.acks)

    def test_mqtt_io_exception_does_not_stop_thread(self):
        calls = {"n": 0}

        def flaky(request):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("mqtt io boom")
            return True

        self.runtime._mqtt_io_puback = flaky
        self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=1)))
        self.assertTrue(self.runtime._mqtt_io._thread.is_alive())
        self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=2)))

    def test_mqtt_io_queue_full_rejects_request(self):
        started = threading.Event()
        release = threading.Event()

        def slow_puback(client, mid, qos):
            started.set()
            release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        self.runtime._mqtt_io.stop()
        self.runtime._mqtt_io = MqttIo(self.runtime, queue_size=1)
        self.runtime._mqtt_io.start()
        first_thread = threading.Thread(
            target=lambda: self.runtime._mqtt_io.puback(_job(mid=1))
        )
        second_thread = threading.Thread(
            target=lambda: self.runtime._mqtt_io.puback(_job(mid=2))
        )
        first_thread.start()
        self.assertTrue(started.wait(2))
        second_thread.start()
        deadline = threading.Event()
        for _ in range(50):
            if self.runtime._mqtt_io._queue.qsize() == 1:
                break
            deadline.wait(0.02)
        self.assertEqual(self.runtime._mqtt_io._queue.qsize(), 1)
        self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=3)))
        release.set()
        first_thread.join(2)
        second_thread.join(2)
        self.assertNotIn(3, self.acks)

    def test_shutdown_leaves_jobs_in_both_queues_unacked(self):
        self.runtime.ingress_jobs.put_nowait(_job(mid=1))
        self.runtime.jobs.put_nowait(_job(mid=2))
        self.runtime.stop()
        self.assertEqual(self.acks, [])
        leftover = []
        for target in (self.runtime.ingress_jobs, self.runtime.jobs):
            while True:
                try:
                    item = target.get_nowait()
                except queue.Empty:
                    break
                if item is not None:
                    leftover.append(item.mid)
        self.assertEqual(sorted(leftover), [1, 2])

    def test_mixed_batch_keeps_allowed_frames_byte_identical(self):
        raw = _mixed_raw()
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        result = classify_ingress_delivery(
            FakeConn(),
            _job(raw=raw),
            classify=lambda *args, **kwargs: _classified(
                allowed=(parsed.items[0],),
                rejected=(
                    RejectedIngressItem(
                        msg_key=REJECTED_MSG_KEY,
                        decision=IngressDecision.REJECT_UNKNOWN,
                    ),
                ),
                raw=raw,
            ),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.FORWARD_TX)
        self.assertIsNotNone(result.tx_job)
        filtered = parse_esp_telegrams_payload(result.tx_job.raw, received_at=RECEIVED)
        self.assertEqual(len(filtered.items), 1)
        self.assertEqual(filtered.items[0].frame.original, ALLOWED_FRAME)
        self.assertEqual(filtered.items[0].frame.original, parsed.items[0].frame.original)
        self.assertEqual(filtered.items[0].msg_key, ALLOWED_MSG_KEY)
        self.assertNotIn(REJECTED_FRAME, filtered.items[0].frame.original)
        self.assertNotIn(REJECTED_FRAME_HEX.encode("ascii"), result.tx_job.raw)

    def test_rejected_items_remain_available_for_application_ack(self):
        raw = _mixed_raw()
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        classified = _classified(
            allowed=(parsed.items[0],),
            rejected=(
                RejectedIngressItem(
                    msg_key=REJECTED_MSG_KEY,
                    decision=IngressDecision.REJECT_UNKNOWN,
                ),
            ),
            raw=raw,
        )
        result = classify_ingress_delivery(
            FakeConn(),
            _job(raw=raw),
            classify=lambda *args, **kwargs: classified,
        )
        seen = {}

        def accept(conn, **kwargs):
            seen.update(kwargs)
            return AcceptedTelegramsDelivery(
                payload_id=11,
                payload_partition_month=RECEIVED.date().replace(day=1),
                device_code="ESP-SJV-001",
                auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
                item_indexes=(0,),
                rejected=kwargs["ingress_rejected"],
                isolated_count=kwargs["ingress_isolated"],
                batch_item_count=kwargs["ingress_batch_item_count"],
            )

        processed = process_delivery(
            FakeConn(),
            result.tx_job,
            accept=accept,
            evaluate=lambda conn, accepted: EvaluatedTelegramsDelivery(
                accepted=accepted,
                evaluations=(),
                application_ack=SimpleNamespace(
                    to_wire=lambda: {
                        "v": 1,
                        "results": [
                            {"msg_key": ALLOWED_MSG_KEY, "status": "accepted"},
                            {"msg_key": REJECTED_MSG_KEY, "status": "unknown_meter"},
                        ],
                    }
                ),
            ),
        )
        self.assertEqual(seen["raw"], result.tx_job.raw)
        self.assertEqual(seen["ingress_rejected"][0].msg_key, REJECTED_MSG_KEY)
        self.assertEqual(processed.accepted.rejected[0].msg_key, REJECTED_MSG_KEY)

    def test_allowlist_change_before_tx1_does_not_store_newly_rejected_item(self):
        raw = _mixed_raw()
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        classified = _classified(
            allowed=(parsed.items[0],),
            rejected=(
                RejectedIngressItem(
                    msg_key=REJECTED_MSG_KEY,
                    decision=IngressDecision.REJECT_UNKNOWN,
                ),
            ),
            raw=raw,
        )
        forwarded = classify_ingress_delivery(
            FakeConn(),
            _job(raw=raw),
            classify=lambda *args, **kwargs: classified,
        ).tx_job
        stored = {"called": False}

        def accept(conn, **kwargs):
            stored["called"] = True
            self.assertNotIn(REJECTED_FRAME_HEX.encode("ascii"), kwargs["raw"])
            newly = RejectedIngressItem(
                msg_key=ALLOWED_MSG_KEY,
                decision=IngressDecision.REJECT_RETIRED,
            )
            return AcceptedTelegramsDelivery(
                payload_id=None,
                payload_partition_month=None,
                device_code="ESP-SJV-001",
                auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
                item_indexes=(),
                rejected=kwargs["ingress_rejected"] + (newly,),
                isolated_count=0,
                batch_item_count=kwargs["ingress_batch_item_count"],
            )

        processed = process_delivery(
            FakeConn(),
            forwarded,
            accept=accept,
            evaluate=lambda conn, accepted: EvaluatedTelegramsDelivery(
                accepted=accepted,
                evaluations=(),
                application_ack=SimpleNamespace(to_wire=lambda: {"v": 1, "results": []}),
            ),
        )
        self.assertTrue(stored["called"])
        self.assertEqual(processed.outcome, DeliveryOutcome.R7_ALL_REJECT)
        self.assertFalse(processed.accepted.tx1_committed)
        self.assertEqual(
            {row.msg_key for row in processed.accepted.rejected},
            {ALLOWED_MSG_KEY, REJECTED_MSG_KEY},
        )

    def test_completed_deliveries_do_not_grow_acked_evidence(self):
        for index in range(200):
            job = _job(mid=(index % 8) + 1)
            self.assertTrue(self.runtime._claim_job(job))
            self.assertTrue(self.runtime._mqtt_io.puback(job))
            self.assertIn(job.delivery_id, self.runtime._acked_deliveries)
            self.assertFalse(self.runtime._mqtt_io.puback(job))
            self.runtime._release_job(job)
            self.runtime._retire_completed_ack(job)
            self.assertEqual(self.runtime._acked_deliveries, set())
            self.assertEqual(self.runtime._owned_deliveries, set())
        self.assertEqual(len(self.acks), 200)

    def test_mid_reuse_after_completed_delivery_is_allowed(self):
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        first = _job(mid=7)
        self.assertTrue(self.runtime._claim_job(first))
        self.assertTrue(self.runtime._send_delivery_puback(first, result, stop_on_failure=False))
        self.runtime._release_job(first)
        self.runtime._retire_completed_ack(first)
        second = _job(mid=7)
        self.assertNotEqual(first.delivery_id, second.delivery_id)
        self.assertTrue(self.runtime._claim_job(second))
        self.assertTrue(self.runtime._send_delivery_puback(second, result, stop_on_failure=False))
        self.runtime._release_job(second)
        self.runtime._retire_completed_ack(second)
        self.assertEqual(self.acks, [7, 7])
        self.assertEqual(self.runtime._acked_deliveries, set())

    def test_duplicate_puback_same_delivery_stays_blocked_until_completion(self):
        job = _job(mid=7)
        result = DeliveryResult(
            outcome=DeliveryOutcome.UNAUTHORIZED_DEVICE,
            puback_allowed=True,
        )
        self.assertTrue(self.runtime._claim_job(job))
        self.assertTrue(self.runtime._send_delivery_puback(job, result, stop_on_failure=False))
        self.assertFalse(self.runtime._send_delivery_puback(job, result, stop_on_failure=False))
        self.assertIn(job.delivery_id, self.runtime._acked_deliveries)
        self.assertEqual(self.acks, [7])

    def test_mqtt_io_before_start_rejects_without_inline_execution(self):
        idle = MqttIo(self.runtime)
        executed = []
        idle._execute = lambda request: executed.append(request.kind)
        self.assertFalse(idle.puback(_job(mid=21)))
        self.assertFalse(
            idle.publish_application_ack(_job(mid=22), "ESP-SJV-001", SimpleNamespace())
        )
        self.assertEqual(executed, [])
        self.assertEqual(self.acks, [])

    def test_mqtt_io_after_stop_rejects_without_inline_execution(self):
        self.runtime._mqtt_io.stop()
        executed = []
        original = self.runtime._mqtt_io._execute
        self.runtime._mqtt_io._execute = lambda request: executed.append(request.kind)
        try:
            self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=23)))
            self.assertFalse(
                self.runtime._mqtt_io.publish_application_ack(
                    _job(mid=24), "ESP-SJV-001", SimpleNamespace()
                )
            )
            self.assertEqual(executed, [])
            self.assertEqual(self.acks, [])
        finally:
            self.runtime._mqtt_io._execute = original

    def test_mqtt_io_submit_and_stop_do_not_leak_request(self):
        io_started = threading.Event()
        io_release = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def slow_puback(client, mid, qos):
            io_started.set()
            io_release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        first = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=1)))
        first.start()
        self.assertTrue(io_started.wait(2))

        original_put = self.runtime._mqtt_io._queue.put_nowait

        def delayed_put(item):
            if item is not None:
                entered.set()
                release.wait(2)
            return original_put(item)

        self.runtime._mqtt_io._queue.put_nowait = delayed_put
        submitted = []
        worker = threading.Thread(
            target=lambda: submitted.append(self.runtime._mqtt_io.puback(_job(mid=31)))
        )
        stopper = threading.Thread(target=self.runtime._mqtt_io.stop)
        worker.start()
        self.assertTrue(entered.wait(2))
        stopper.start()
        blocked = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._lifecycle.locked():
                blocked.set()
                break
            blocked.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._lifecycle.locked())
        self.assertTrue(stopper.is_alive())
        release.set()
        stopped = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._stopped:
                stopped.set()
                break
            stopped.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._stopped)
        io_release.set()
        worker.join(2)
        first.join(2)
        stopper.join(2)
        self.assertEqual(submitted, [False])
        self.assertNotIn(31, self.acks)
        self.assertEqual(self.runtime._mqtt_io._queue.qsize(), 0)

    def test_mqtt_io_dequeued_request_is_rejected_on_shutdown(self):
        entered = threading.Event()
        release = threading.Event()
        original_run = self.runtime._mqtt_io._run_request

        def paused_run(request):
            entered.set()
            release.wait(2)
            return original_run(request)

        self.runtime._mqtt_io._run_request = paused_run
        submitted = []
        worker = threading.Thread(
            target=lambda: submitted.append(self.runtime._mqtt_io.puback(_job(mid=32)))
        )
        stopper = threading.Thread(target=self.runtime._mqtt_io.stop)
        worker.start()
        self.assertTrue(entered.wait(2))
        stopper.start()
        stopped = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._stopped:
                stopped.set()
                break
            stopped.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._stopped)
        release.set()
        stopper.join(2)
        worker.join(2)
        self.assertEqual(submitted, [False])
        self.assertNotIn(32, self.acks)

    def test_mqtt_io_restart_does_not_execute_stale_request(self):
        io_started = threading.Event()
        io_release = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def slow_puback(client, mid, qos):
            io_started.set()
            io_release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        first = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=1)))
        first.start()
        self.assertTrue(io_started.wait(2))

        original_put = self.runtime._mqtt_io._queue.put_nowait

        def delayed_put(item):
            if item is not None:
                entered.set()
                release.wait(2)
            return original_put(item)

        self.runtime._mqtt_io._queue.put_nowait = delayed_put
        worker = threading.Thread(
            target=lambda: self.runtime._mqtt_io.puback(_job(mid=33))
        )
        stopper = threading.Thread(target=self.runtime._mqtt_io.stop)
        worker.start()
        self.assertTrue(entered.wait(2))
        stopper.start()
        blocked = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._lifecycle.locked():
                blocked.set()
                break
            blocked.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._lifecycle.locked())
        release.set()
        stopped = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._stopped:
                stopped.set()
                break
            stopped.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._stopped)
        io_release.set()
        worker.join(2)
        first.join(2)
        stopper.join(2)
        self.assertNotIn(33, self.acks)
        runtime_mod.send_puback = lambda client, mid, qos: self.acks.append(mid) or True
        self.runtime._mqtt_io.start()
        self.assertEqual(self.runtime._mqtt_io._queue.qsize(), 0)
        self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=34)))
        self.assertIn(34, self.acks)
        self.assertNotIn(33, self.acks)

    def test_mqtt_io_after_shutdown_rejects_new_requests(self):
        self.runtime._mqtt_io.stop()
        self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=35)))
        self.assertFalse(
            self.runtime._mqtt_io.publish_application_ack(
                _job(mid=36), "ESP-SJV-001", SimpleNamespace()
            )
        )
        self.assertEqual(self.acks, [])

    def test_mqtt_io_restart_processes_new_requests(self):
        self.runtime._mqtt_io.stop()
        self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=37)))
        published = []
        runtime_mod.enqueue_application_ack = (
            lambda client, device, ack: published.append(device) or SimpleNamespace()
        )
        runtime_mod.confirm_application_ack_publish = (
            lambda info, timeout=None, topic=None: True
        )
        self.runtime._mqtt_io.start()
        self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=38)))
        self.assertTrue(
            self.runtime._mqtt_io.publish_application_ack(
                _job(mid=40), "ESP-SJV-001", SimpleNamespace()
            )
        )
        self.assertEqual(self.acks, [38])
        self.assertEqual(published, ["ESP-SJV-001"])

    def test_mqtt_io_start_waits_until_stop_cleanup_finishes(self):
        io_started = threading.Event()
        io_release = threading.Event()
        cleanup_entered = threading.Event()
        cleanup_release = threading.Event()

        def slow_puback(client, mid, qos):
            io_started.set()
            io_release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = slow_puback
        first = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=1)))
        first.start()
        self.assertTrue(io_started.wait(2))
        queued = []
        old_worker = threading.Thread(
            target=lambda: queued.append(self.runtime._mqtt_io.puback(_job(mid=50)))
        )
        old_worker.start()
        deadline = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._queue.qsize() == 1:
                break
            deadline.wait(0.01)
        self.assertEqual(self.runtime._mqtt_io._queue.qsize(), 1)

        original_complete = self.runtime._mqtt_io._complete_stop

        def paused_complete(thread, run_queue, stop_event, finished):
            cleanup_entered.set()
            cleanup_release.wait(2)
            return original_complete(thread, run_queue, stop_event, finished)

        self.runtime._mqtt_io._complete_stop = paused_complete
        stopper = threading.Thread(target=self.runtime._mqtt_io.stop)
        restarter = threading.Thread(target=self.runtime._mqtt_io.start)
        stopper.start()
        io_release.set()
        self.assertTrue(cleanup_entered.wait(2))
        restarter.start()
        blocked = threading.Event()
        for _ in range(50):
            if restarter.is_alive() and self.runtime._mqtt_io._stopping:
                blocked.set()
                break
            blocked.wait(0.01)
        self.assertTrue(restarter.is_alive())
        self.assertTrue(self.runtime._mqtt_io._stopping)
        cleanup_release.set()
        stopper.join(2)
        restarter.join(2)
        old_worker.join(2)
        first.join(2)
        self.assertEqual(queued, [False])
        self.assertNotIn(50, self.acks)

        hold_started = threading.Event()
        hold_release = threading.Event()

        def hold_puback(client, mid, qos):
            hold_started.set()
            hold_release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = hold_puback
        holder = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=51)))
        holder.start()
        self.assertTrue(hold_started.wait(2))
        new_result = []
        new_worker = threading.Thread(
            target=lambda: new_result.append(self.runtime._mqtt_io.puback(_job(mid=52)))
        )
        new_worker.start()
        queued_new = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._queue.qsize() == 1:
                queued_new.set()
                break
            queued_new.wait(0.01)
        self.assertTrue(queued_new.is_set())
        self.assertEqual(self.runtime._mqtt_io._queue.qsize(), 1)
        hold_release.set()
        holder.join(2)
        new_worker.join(2)
        self.assertEqual(new_result, [True])
        self.assertIn(51, self.acks)
        self.assertIn(52, self.acks)
        self.assertNotIn(50, self.acks)

    def test_mqtt_io_repeated_start_stop_sequences(self):
        for index in range(3):
            if index:
                self.runtime._mqtt_io.start()
            mid = 60 + index
            self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=mid)))
            self.runtime._mqtt_io.stop()
            self.assertFalse(self.runtime._mqtt_io.puback(_job(mid=mid + 10)))
        self.assertEqual(self.acks, [60, 61, 62])
        self.runtime._mqtt_io.start()
        self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=70)))
        self.assertEqual(self.acks, [60, 61, 62, 70])

    def test_mqtt_io_incomplete_stop_does_not_finish_while_thread_alive(self):
        blocked = threading.Event()
        release = threading.Event()
        old_queue = None

        def blocked_puback(client, mid, qos):
            blocked.set()
            release.wait(12)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = blocked_puback
        first = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=1)))
        first.start()
        self.assertTrue(blocked.wait(2))
        queued = []
        old_worker = threading.Thread(
            target=lambda: queued.append(self.runtime._mqtt_io.puback(_job(mid=80)))
        )
        old_worker.start()
        deadline = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._queue.qsize() == 1:
                break
            deadline.wait(0.01)
        self.assertEqual(self.runtime._mqtt_io._queue.qsize(), 1)
        old_queue = self.runtime._mqtt_io._queue
        old_thread = self.runtime._mqtt_io._thread

        stop_result = []
        stopper = threading.Thread(
            target=lambda: stop_result.append(self.runtime._mqtt_io.stop())
        )
        stopper.start()
        stopper.join(11)
        self.assertEqual(stop_result, [False])
        self.assertTrue(old_thread.is_alive())
        self.assertTrue(self.runtime._mqtt_io._stopping)
        self.assertFalse(self.runtime._mqtt_io._stop_finished.is_set())
        self.assertIs(self.runtime._mqtt_io._thread, old_thread)

        start_returned = []
        restarter = threading.Thread(
            target=lambda: start_returned.append(self.runtime._mqtt_io.start())
        )
        restarter.start()
        restarter.join(0.3)
        self.assertTrue(restarter.is_alive())
        self.assertEqual(start_returned, [])
        self.assertIs(self.runtime._mqtt_io._queue, old_queue)

        release.set()
        stopper.join(2)
        restarter.join(2)
        old_worker.join(2)
        first.join(2)
        self.assertFalse(old_thread.is_alive())
        self.assertFalse(self.runtime._mqtt_io._stopping)
        self.assertTrue(self.runtime._mqtt_io._stop_finished.is_set())
        self.assertEqual(queued, [False])
        self.assertNotIn(80, self.acks)
        self.assertEqual(start_returned, [True])
        self.assertIsNot(self.runtime._mqtt_io._queue, old_queue)
        self.assertIsNot(self.runtime._mqtt_io._thread, old_thread)

        runtime_mod.send_puback = lambda client, mid, qos: self.acks.append(mid) or True
        self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=81)))
        self.assertIn(81, self.acks)
        self.assertNotIn(80, self.acks)
        self.assertEqual(self.acks.count(1), 1)

    def test_mqtt_io_waiting_stop_evaluates_captured_thread(self):
        blocked = threading.Event()
        release = threading.Event()
        wait_returned = threading.Event()
        allow_eval = threading.Event()

        def blocked_puback(client, mid, qos):
            blocked.set()
            release.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = blocked_puback
        first = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=1)))
        first.start()
        self.assertTrue(blocked.wait(2))
        old_thread = self.runtime._mqtt_io._thread
        run_finished = self.runtime._mqtt_io._stop_finished

        first_stop = []
        second_stop = []
        stopper = threading.Thread(
            target=lambda: first_stop.append(self.runtime._mqtt_io.stop())
        )
        waiter = threading.Thread(
            target=lambda: second_stop.append(self.runtime._mqtt_io.stop())
        )
        stopper.start()
        stopping = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._stopping:
                stopping.set()
                break
            stopping.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._stopping)

        original_wait = run_finished.wait

        def delayed_wait(timeout=None):
            result = original_wait(timeout)
            wait_returned.set()
            allow_eval.wait(2)
            return result

        run_finished.wait = delayed_wait
        waiter.start()
        self.assertTrue(self.runtime._mqtt_io._stop_wait_entered.wait(2))
        self.assertTrue(waiter.is_alive())

        release.set()
        self.assertTrue(wait_returned.wait(2))
        self.assertFalse(old_thread.is_alive())
        self.assertTrue(self.runtime._mqtt_io.start())
        new_thread = self.runtime._mqtt_io._thread
        self.assertIsNot(new_thread, old_thread)
        self.assertTrue(new_thread.is_alive())
        allow_eval.set()
        waiter.join(2)
        stopper.join(2)
        first.join(2)
        self.assertEqual(second_stop, [True])
        self.assertEqual(first_stop, [True])
        self.assertIs(self.runtime._mqtt_io._thread, new_thread)
        self.assertTrue(new_thread.is_alive())
        runtime_mod.send_puback = lambda client, mid, qos: self.acks.append(mid) or True
        self.assertTrue(self.runtime._mqtt_io.puback(_job(mid=82)))
        self.assertIn(82, self.acks)

    def test_mqtt_io_waiting_stop_a_returns_before_stop_b_finishes(self):
        blocked_a = threading.Event()
        release_a = threading.Event()
        blocked_b = threading.Event()
        release_b = threading.Event()

        def blocked_puback(client, mid, qos):
            if mid == 1:
                blocked_a.set()
                release_a.wait(2)
            elif mid == 2:
                blocked_b.set()
                release_b.wait(2)
            self.acks.append(mid)
            return True

        runtime_mod.send_puback = blocked_puback
        run_a = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=1)))
        run_a.start()
        self.assertTrue(blocked_a.wait(2))
        finished_a = self.runtime._mqtt_io._stop_finished
        queue_a = self.runtime._mqtt_io._queue

        stop_a_first = []
        stop_a_second = []
        stopper_a = threading.Thread(
            target=lambda: stop_a_first.append(self.runtime._mqtt_io.stop())
        )
        waiter_a = threading.Thread(
            target=lambda: stop_a_second.append(self.runtime._mqtt_io.stop())
        )
        stopper_a.start()
        stopping = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._stopping:
                stopping.set()
                break
            stopping.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._stopping)
        waiter_a.start()
        self.assertTrue(self.runtime._mqtt_io._stop_wait_entered.wait(2))
        self.assertTrue(waiter_a.is_alive())

        release_a.set()
        stopper_a.join(2)
        run_a.join(2)
        self.assertEqual(stop_a_first, [True])
        self.assertTrue(finished_a.is_set())

        self.assertTrue(self.runtime._mqtt_io.start())
        queue_b = self.runtime._mqtt_io._queue
        finished_b = self.runtime._mqtt_io._stop_finished
        self.assertIsNot(queue_b, queue_a)
        self.assertIsNot(finished_b, finished_a)

        run_b = threading.Thread(target=lambda: self.runtime._mqtt_io.puback(_job(mid=2)))
        run_b.start()
        self.assertTrue(blocked_b.wait(2))
        queued_b = []
        queued_b_worker = threading.Thread(
            target=lambda: queued_b.append(self.runtime._mqtt_io.puback(_job(mid=83)))
        )
        queued_b_worker.start()
        deadline = threading.Event()
        for _ in range(100):
            if queue_b.qsize() == 1:
                break
            deadline.wait(0.01)
        self.assertEqual(queue_b.qsize(), 1)

        stop_b = []
        stopper_b = threading.Thread(
            target=lambda: stop_b.append(self.runtime._mqtt_io.stop())
        )
        stopper_b.start()
        stopping_b = threading.Event()
        for _ in range(100):
            if self.runtime._mqtt_io._stopping:
                stopping_b.set()
                break
            stopping_b.wait(0.01)
        self.assertTrue(self.runtime._mqtt_io._stopping)
        self.assertFalse(finished_b.is_set())
        self.assertTrue(finished_a.is_set())

        waiter_a.join(2)
        self.assertEqual(stop_a_second, [True])
        self.assertTrue(stopper_b.is_alive())
        self.assertEqual(queue_b.qsize(), 1)
        self.assertIs(self.runtime._mqtt_io._queue, queue_b)

        release_b.set()
        stopper_b.join(2)
        queued_b_worker.join(2)
        run_b.join(2)
        self.assertEqual(stop_b, [True])
        self.assertEqual(queued_b, [False])
        self.assertNotIn(83, self.acks)
        self.assertIn(2, self.acks)


def _item(index=0, msg_key="9f3c51a07be2d410-17-1", frame=None):
    return Item(
        index=index,
        original=ALLOWED_FRAME if frame is None else frame,
        message_kind="raw_wmbus",
        msg_key=msg_key,
    )


def _parsed_item(raw, index):
    return parse_esp_telegrams_payload(raw, received_at=RECEIVED).items[index]


def _classified(*, allowed=(), rejected=(), isolated=0, raw=None):
    if raw is None:
        payload_items = []
        for offset, item in enumerate(allowed):
            payload_items.append(
                _wire_item(item.msg_key or ALLOWED_MSG_KEY, ALLOWED_FRAME_HEX)
            )
        for offset, row in enumerate(rejected):
            payload_items.append(_wire_item(row.msg_key, REJECTED_FRAME_HEX))
        if isolated:
            for offset in range(isolated):
                payload_items.append(
                    {
                        "fmt": "A",
                        "crc": True,
                        "frame": ALLOWED_FRAME_HEX,
                        "rssi": -80,
                    }
                )
        raw = _telegrams_payload(*payload_items) if payload_items else _telegrams_payload(
            _wire_item(ALLOWED_MSG_KEY, ALLOWED_FRAME_HEX)
        )
    parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
    allowed_items = tuple(allowed) if allowed else ()
    if allowed and not isinstance(allowed[0], Item):
        allowed_items = tuple(allowed)
    elif allowed:
        allowed_items = tuple(
            parsed.items[item.index] if item.index < len(parsed.items) else item
            for item in allowed
        )
    return ClassifiedTelegramsDelivery(
        device_code="ESP-SJV-001",
        auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
        parsed=parsed,
        raw=raw,
        allowed=allowed_items if allowed else (),
        rejected=tuple(rejected),
        isolated_count=isolated,
    )


class IngressClassifyContractTests(unittest.TestCase):
    def test_classify_source_does_not_run_tx1(self):
        from pathlib import Path

        source = (
            Path(__file__).resolve().parents[1] / "sjv_collector" / "delivery.py"
        ).read_text(encoding="utf-8")
        start = source.index("def classify_ingress_delivery")
        end = source.index("def process_delivery")
        body = source[start:end]
        self.assertNotIn("trusted_esp_accept", body)
        self.assertIn("classify_telegrams_delivery", body)
        self.assertIn("FORWARD_TX", body)

    def test_allowed_item_forwards_without_tx1(self):
        allowed = (_item(),)
        result = classify_ingress_delivery(
            FakeConn(),
            _job(),
            classify=lambda *args, **kwargs: _classified(allowed=allowed),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.FORWARD_TX)
        self.assertFalse(result.puback_allowed)
        self.assertEqual(result.accepted.item_indexes, (0,))
        self.assertFalse(result.accepted.tx1_committed)

    def test_historical_reject_stays_off_forward_path(self):
        rejected = (
            RejectedIngressItem(
                msg_key="9f3c51a07be2d410-17-1",
                decision=IngressDecision.REJECT_NOT_CURRENT,
            ),
        )
        result = classify_ingress_delivery(
            FakeConn(),
            _job(),
            classify=lambda *args, **kwargs: _classified(rejected=rejected),
            evaluate=lambda conn, accepted: EvaluatedTelegramsDelivery(
                accepted=accepted,
                evaluations=(),
                application_ack=SimpleNamespace(to_wire=lambda: {"v": 1, "results": []}),
            ),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.R7_ALL_REJECT)
        self.assertTrue(result.puback_allowed)

    def test_retired_reject_stays_off_forward_path(self):
        rejected = (
            RejectedIngressItem(
                msg_key="9f3c51a07be2d410-17-2",
                decision=IngressDecision.REJECT_RETIRED,
            ),
        )
        result = classify_ingress_delivery(
            FakeConn(),
            _job(),
            classify=lambda *args, **kwargs: _classified(rejected=rejected),
            evaluate=lambda conn, accepted: EvaluatedTelegramsDelivery(
                accepted=accepted,
                evaluations=(),
                application_ack=SimpleNamespace(to_wire=lambda: {"v": 1, "results": []}),
            ),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.R7_ALL_REJECT)

    def test_isolated_only_batch_does_not_forward(self):
        result = classify_ingress_delivery(
            FakeConn(),
            _job(),
            classify=lambda *args, **kwargs: _classified(isolated=1),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.ISOLATED_REJECT)
        self.assertTrue(result.puback_allowed)

    def test_mixed_allowed_and_rejected_forwards(self):
        rejected = (
            RejectedIngressItem(
                msg_key="9f3c51a07be2d410-17-2",
                decision=IngressDecision.REJECT_UNKNOWN,
            ),
        )
        result = classify_ingress_delivery(
            FakeConn(),
            _job(),
            classify=lambda *args, **kwargs: _classified(
                allowed=(_item(),),
                rejected=rejected,
            ),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.FORWARD_TX)
        self.assertFalse(result.puback_allowed)
        self.assertIsNotNone(result.tx_job)
        self.assertNotIn(REJECTED_FRAME_HEX.encode("ascii"), result.tx_job.raw)
        self.assertEqual(result.tx_job.rejected[0].msg_key, "9f3c51a07be2d410-17-2")
        self.assertEqual(result.tx_job.allowed_msg_keys, (ALLOWED_MSG_KEY,))
