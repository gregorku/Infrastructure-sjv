"""Collector process: recovery, worker handshake, then MQTT SUBACK."""

from __future__ import annotations

import logging
import queue
import signal
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from paho.mqtt.client import MQTT_ERR_SUCCESS, Client

from sjv_collector.config import SUBSCRIBE_QOS, CollectorConfig
from sjv_collector.db import (
    close_quietly,
    connect_collector,
    connection_unusable,
    reconnect_collector,
)
from sjv_collector.delivery import (
    DeliveryJob,
    DeliveryOutcome,
    device_code_from_topic,
    finish_tx2,
    process_delivery,
)
from sjv_collector.mqtt_client import (
    build_client,
    publish_application_ack,
    send_puback,
    suback_grants_qos1,
    subscribe_telegrams,
)
from sjv_ingest.meter_ingress_filter import IngressFailClosedError
from sjv_ingest.mqtt_rejection import EndpointLimitInvariantError
from sjv_ingest.recovery import RunAbort, recover_run
from sjv_ingest.service import IngestRejected

logger = logging.getLogger("sjv_collector.runtime")

WORKER_READY_TIMEOUT_S = 15.0
MQTT_READY_TIMEOUT_S = 15.0
SHUTDOWN_INFLIGHT_TIMEOUT_S = 10.0
WORKER_JOIN_TIMEOUT_S = 10.0


class CollectorStartError(RuntimeError):
    """Collector refused to accept MQTT messages."""


@dataclass
class WorkerSlot:
    index: int
    ready: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    error: BaseException | None = None
    inflight: DeliveryJob | None = None
    active: bool = False


class CollectorRuntime:
    def __init__(self, config: CollectorConfig):
        self.config = config
        self.jobs: queue.Queue[DeliveryJob | None] = queue.Queue(maxsize=config.queue_size)
        self._stop = threading.Event()
        self._accepting = threading.Event()
        self._slots = [WorkerSlot(index=i) for i in range(config.worker_count)]
        self._slot_lock = threading.Lock()
        self._ingress_lock = threading.Lock()
        self._client: Client | None = None
        self._mqtt_ready = threading.Event()
        self._subscribe_mid: int | None = None
        self._subscribe_error: str | None = None
        self.ingress_blocked = False
        self.worker_exit_seen = False
        self.events: list[tuple[str, object]] = []
        self.max_inflight = 0
        self._inflight_now = 0

    @property
    def _mqtt_connected(self) -> threading.Event:
        """Compatibility alias: MQTT is ready only after SUBACK QoS 1."""

        return self._mqtt_ready

    def start(self) -> None:
        try:
            self._recover_or_abort()
            self._start_workers()
            self._wait_for_workers()
            self._accepting.set()
            self._start_mqtt()
        except Exception:
            self.stop()
            raise

    def run_forever(self) -> None:
        try:
            self.start()
            while not self._stop.is_set():
                self._supervise_workers()
                self._write_heartbeat()
                if self.ingress_blocked:
                    logger.error("event=ingress_blocked")
                    break
                time.sleep(0.5)
        finally:
            self.stop()

    def stop(self) -> None:
        self._accepting.clear()
        self._stop.set()
        deadline = time.time() + SHUTDOWN_INFLIGHT_TIMEOUT_S
        while time.time() < deadline and self._has_inflight():
            time.sleep(0.05)
        self._stop_mqtt_client()
        for _ in self._slots:
            try:
                self.jobs.put_nowait(None)
            except queue.Full:
                logger.warning("event=shutdown_queue_full leftover_jobs_unacked")
        for slot in self._slots:
            if slot.thread is not None:
                slot.thread.join(timeout=WORKER_JOIN_TIMEOUT_S)
        self._mqtt_ready.clear()

    def active_worker_count(self) -> int:
        with self._slot_lock:
            return sum(
                1
                for slot in self._slots
                if slot.active and slot.thread is not None and slot.thread.is_alive()
            )

    def _recover_or_abort(self) -> None:
        conn = None
        try:
            conn = connect_collector(self.config.database_url)
            metrics = recover_run(conn)
        except (RunAbort, psycopg.Error, PermissionError, RuntimeError) as exc:
            raise CollectorStartError(f"recovery failed: {exc}") from exc
        finally:
            close_quietly(conn)
        if metrics.aborted or metrics.permanent or metrics.retryable or metrics.unexpected:
            raise CollectorStartError(
                "recovery failed: "
                f"aborted={metrics.aborted} permanent={metrics.permanent} "
                f"retryable={metrics.retryable} unexpected={metrics.unexpected}"
            )
        logger.info(
            "event=recovery_finished found=%s evaluated=%s",
            metrics.found,
            metrics.evaluated,
        )

    def _start_workers(self) -> None:
        for slot in self._slots:
            self._launch_worker(slot)

    def _launch_worker(self, slot: WorkerSlot) -> None:
        slot.ready.clear()
        slot.error = None
        worker = threading.Thread(
            target=self._worker_loop,
            args=(slot,),
            name=f"sjv-collector-worker-{slot.index}",
            daemon=True,
        )
        slot.thread = worker
        worker.start()

    def _wait_for_workers(self) -> None:
        deadline = time.time() + WORKER_READY_TIMEOUT_S
        for slot in self._slots:
            remaining = deadline - time.time()
            if remaining <= 0 or not slot.ready.wait(timeout=remaining):
                raise CollectorStartError(f"worker {slot.index} did not become ready")
            if slot.error is not None:
                raise CollectorStartError(
                    f"worker {slot.index} failed to initialize: {slot.error}"
                )
        if self.active_worker_count() != self.config.worker_count:
            raise CollectorStartError("not all workers are active after handshake")

    def _start_mqtt(self) -> None:
        if self.ingress_blocked:
            raise CollectorStartError("MQTT start refused: ingress is blocked")
        if self.active_worker_count() != self.config.worker_count:
            raise CollectorStartError("MQTT start refused: workers are not ready")
        self._stop_mqtt_client()
        self._mqtt_ready.clear()
        self._subscribe_error = None
        self._subscribe_mid = None
        client = build_client(self.config)
        client.user_data_set(self)
        client.on_connect = _on_connect
        client.on_disconnect = _on_disconnect
        client.on_subscribe = _on_subscribe
        client.on_message = _on_message
        self._client = client
        client.connect(self.config.mqtt_host, self.config.mqtt_port, self.config.mqtt_keepalive)
        client.loop_start()
        deadline = time.time() + MQTT_READY_TIMEOUT_S
        while time.time() < deadline:
            if self._mqtt_ready.is_set():
                return
            if self._subscribe_error:
                raise CollectorStartError(self._subscribe_error)
            time.sleep(0.05)
        detail = self._subscribe_error or "MQTT SUBACK QoS 1 was not received"
        raise CollectorStartError(detail)

    def _stop_mqtt_client(self) -> None:
        client = self._client
        if client is None:
            return
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_failed")
        try:
            client.loop_stop()
        except Exception:
            logger.exception("event=mqtt_loop_stop_failed")
        self._client = None
        self._mqtt_ready.clear()

    def _worker_loop(self, slot: WorkerSlot) -> None:
        conn = None
        try:
            conn = connect_collector(self.config.database_url)
            with self._slot_lock:
                slot.active = True
            slot.ready.set()
            while not self._stop.is_set():
                try:
                    job = self.jobs.get(timeout=0.5)
                except queue.Empty:
                    continue
                if job is None:
                    return
                slot.inflight = job
                self._mark_inflight(1)
                try:
                    if self._stop.is_set():
                        self._requeue_unacked(job)
                        return
                    if self.ingress_blocked:
                        logger.error(
                            "event=no_puback mid=%s reason=ingress_blocked",
                            job.mid,
                        )
                        continue
                    conn = self._handle_job(conn, job)
                except Exception:
                    logger.exception("event=worker_job_failed mid=%s", job.mid)
                    self._fail_closed_without_ack(job, reason="worker_job_exception")
                    conn = self._reconnect_db(conn)
                finally:
                    slot.inflight = None
                    self._mark_inflight(-1)
        except Exception as exc:
            slot.error = exc
            slot.ready.set()
            logger.exception("event=worker_init_or_loop_failed worker=%s", slot.index)
        finally:
            with self._slot_lock:
                slot.active = False
            close_quietly(conn)
            if not self._stop.is_set():
                self.worker_exit_seen = True
                if slot.inflight is not None:
                    self._requeue_unacked(slot.inflight)
                    slot.inflight = None
                self._block_ingress(reason=f"worker_{slot.index}_exited")

    def _handle_job(self, conn, job: DeliveryJob):
        if self.ingress_blocked:
            logger.error("event=no_puback mid=%s reason=ingress_blocked", job.mid)
            return conn
        if connection_unusable(conn):
            conn = self._reconnect_db(conn)
            if conn is None:
                self._fail_closed_without_ack(job, reason="db_reconnect_failed")
                return conn
        result = process_delivery(conn, job)
        if result.outcome == DeliveryOutcome.FAIL_CLOSED:
            self._fail_closed_without_ack(job, reason=_fail_closed_reason(result))
            if isinstance(result.error, psycopg.Error) or connection_unusable(conn):
                return self._reconnect_db(conn)
            return conn

        if result.outcome == DeliveryOutcome.UNAUTHORIZED_DEVICE:
            logger.info(
                "event=unauthorized_device mid=%s classification=unauthorized_device",
                job.mid,
            )
            self._send_delivery_puback(job, result, stop_on_failure=False)
            if connection_unusable(conn) and not self._stop.is_set():
                return self._reconnect_db(conn)
            return conn

        if result.outcome == DeliveryOutcome.ISOLATED_REJECT:
            isolated = 0 if result.accepted is None else result.accepted.isolated_count
            batch_items = 0 if result.accepted is None else result.accepted.batch_item_count
            logger.info(
                "event=isolated_reject topic=%s mid=%s reason_code=%s "
                "batch_items=%s isolated_items=%s",
                job.topic,
                job.mid,
                "REJECTED_RAW_WMBUS_MISSING_MSG_KEY",
                batch_items,
                isolated,
            )
            self.events.append(("isolated_reject", job.mid))
            self._send_delivery_puback(job, result, stop_on_failure=False)
            if connection_unusable(conn) and not self._stop.is_set():
                return self._reconnect_db(conn)
            return conn

        if result.accepted is not None and result.accepted.isolated_count:
            self.events.append(("isolated_reject", job.mid))

        if result.outcome == DeliveryOutcome.R7_ALL_REJECT:
            self.events.append(("r7_all_reject", job.mid))
            published = self._publish_delivery_application_ack(
                job, result, result.evaluated
            )
            if published and result.puback_allowed:
                self._send_delivery_puback(job, result, stop_on_failure=False)
            else:
                logger.info(
                    "event=puback_withheld mid=%s outcome=%s reason=application_ack_unconfirmed",
                    job.mid,
                    result.outcome.value,
                )
            if connection_unusable(conn) and not self._stop.is_set():
                return self._reconnect_db(conn)
            return conn

        if result.outcome.value == "tx1_committed" and result.accepted is not None:
            self.events.append(("tx1_committed", result.accepted.payload_id))
        if result.outcome.value == "rejection_committed":
            self.events.append(("rejection_committed", job.mid))

        if result.puback_allowed:
            self._send_delivery_puback(job, result, stop_on_failure=False)
        else:
            logger.info(
                "event=puback_withheld mid=%s outcome=%s",
                job.mid,
                result.outcome.value,
            )

        if result.outcome.value == "tx1_committed":
            evaluated = None
            try:
                evaluated = finish_tx2(conn, result)
            except Exception:
                logger.exception(
                    "event=tx2_failed payload_id=%s mid=%s",
                    None if result.accepted is None else result.accepted.payload_id,
                    job.mid,
                )
            else:
                if evaluated is not None and result.accepted is not None:
                    self.events.append(("tx2_finished", result.accepted.payload_id))
                # FAIL_CLOSED may withhold Hop B PUBACK; Application ACK still
                # follows a successful TX2 when MQTT can publish.
                self._publish_delivery_application_ack(job, result, evaluated)
        if connection_unusable(conn) and not self._stop.is_set():
            return self._reconnect_db(conn)
        return conn

    def _send_delivery_puback(
        self,
        job: DeliveryJob,
        result,
        *,
        stop_on_failure: bool,
    ) -> bool:
        """Send Hop B PUBACK. Failure does not by itself stop ingress."""

        acked = False
        permitted = False
        with self._ingress_lock:
            permitted = not self.ingress_blocked
            if permitted:
                client = self._client
                mqtt_up = client is not None and client.is_connected()
                if mqtt_up:
                    acked = send_puback(client, job.mid, job.qos)
        if not permitted:
            logger.info(
                "event=puback_withheld mid=%s outcome=%s ingress_blocked=%s",
                job.mid,
                result.outcome.value,
                True,
            )
            return False
        if acked:
            self.events.append(("puback", job.mid))
            return True
        logger.error(
            "event=mqtt_ack_after_commit_failed mid=%s outcome=%s",
            job.mid,
            result.outcome.value,
        )
        if stop_on_failure:
            self._fail_closed_without_ack(job, reason="mqtt_ack_failed")
        return False

    def _publish_delivery_application_ack(self, job: DeliveryJob, result, evaluated) -> bool:
        """Publish the library-built ACK. Never rebuilds ACK statuses.

        Returns True only after the broker confirms the QoS 1 publish.
        """

        if evaluated is None:
            return False
        application_ack = evaluated.application_ack
        if application_ack is None:
            logger.info(
                "event=application_ack_skipped mid=%s reason=ack_none",
                job.mid,
            )
            return False
        accepted = result.accepted
        if accepted is not None and accepted.tx1_committed:
            if len(evaluated.evaluations) != len(accepted.item_indexes):
                logger.error(
                    "event=application_ack_skipped mid=%s reason=tx2_incomplete",
                    job.mid,
                )
                return False
        device_code = device_code_from_topic(job.topic)
        if not device_code:
            logger.error(
                "event=application_ack_skipped mid=%s reason=invalid_topic",
                job.mid,
            )
            return False
        client = self._client
        if client is None or not client.is_connected():
            logger.error(
                "event=application_ack_publish_failed mid=%s reason=mqtt_unavailable",
                job.mid,
            )
            return False
        if publish_application_ack(client, device_code, application_ack):
            self.events.append(("application_ack", job.mid))
            return True
        logger.error(
            "event=application_ack_publish_failed mid=%s topic_device=%s",
            job.mid,
            device_code,
        )
        return False

    def _reconnect_db(self, conn):
        delay = 1.0
        while not self._stop.is_set():
            try:
                restored = reconnect_collector(self.config.database_url, conn)
            except Exception:
                logger.exception("event=db_reconnect_failed")
                time.sleep(delay)
                delay = min(delay * 2, 30.0)
                conn = None
            else:
                # DB reconnect must not resume a fail-closed ingress stop.
                return restored
        close_quietly(conn)
        return None

    def _fail_closed_without_ack(self, job: DeliveryJob, *, reason: str) -> None:
        logger.error("event=no_puback mid=%s reason=%s", job.mid, reason)
        self._block_ingress(reason=reason)

    def _block_ingress(self, *, reason: str) -> None:
        with self._ingress_lock:
            self.ingress_blocked = True
            self._accepting.clear()
        logger.error("event=ingress_stopped reason=%s", reason)
        client = self._client
        if client is not None:
            try:
                client._reconnect_on_failure = False
            except Exception:
                logger.exception("event=mqtt_disable_reconnect_failed")
            try:
                client.disconnect()
            except Exception:
                logger.exception("event=mqtt_disconnect_after_fail_closed")

    def _requeue_unacked(self, job: DeliveryJob) -> None:
        try:
            self.jobs.put_nowait(job)
            logger.warning("event=job_requeued_unacked mid=%s", job.mid)
        except queue.Full:
            logger.error("event=job_requeue_failed mid=%s", job.mid)

    def _supervise_workers(self) -> None:
        if self._stop.is_set():
            return
        dead = [
            slot
            for slot in self._slots
            if slot.thread is not None and not slot.thread.is_alive()
        ]
        if not dead and self.active_worker_count() == self.config.worker_count:
            return
        self.worker_exit_seen = True
        self._block_ingress(reason="worker_count_below_required")
        for slot in dead:
            if slot.inflight is not None:
                self._requeue_unacked(slot.inflight)
                slot.inflight = None
            if self._stop.is_set():
                return
            logger.warning("event=worker_restart worker=%s", slot.index)
            self._launch_worker(slot)
            if not slot.ready.wait(timeout=WORKER_READY_TIMEOUT_S) or slot.error is not None:
                logger.error("event=worker_restart_failed worker=%s", slot.index)
                return
        # Receiving stays stopped until a controlled process restart.

    def _has_inflight(self) -> bool:
        with self._slot_lock:
            return any(slot.inflight is not None for slot in self._slots)

    def _mark_inflight(self, delta: int) -> None:
        with self._slot_lock:
            self._inflight_now += delta
            if self._inflight_now > self.max_inflight:
                self.max_inflight = self._inflight_now

    def _write_heartbeat(self) -> None:
        path = self.config.heartbeat_path
        if not path:
            return
        target = Path(path)
        target.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")


def _fail_closed_reason(result) -> str:
    """Return a log-safe FAIL_CLOSED reason without payload or credentials."""

    error = result.error
    if isinstance(error, IngressFailClosedError):
        return "ingress_fail_closed"
    if isinstance(error, IngestRejected):
        return "ingest_rejected"
    if isinstance(error, EndpointLimitInvariantError):
        return "endpoint_limit_invariant"
    if isinstance(error, psycopg.Error):
        return "db_error"
    return "fail_closed"


def _subscribe_ok(rc) -> bool:
    try:
        return int(rc) == int(MQTT_ERR_SUCCESS)
    except (TypeError, ValueError):
        return rc == MQTT_ERR_SUCCESS


def _on_connect(client, userdata, flags, reason_code, properties) -> None:
    runtime: CollectorRuntime = userdata
    if runtime.ingress_blocked:
        logger.error("event=mqtt_reconnect_ignored reason=ingress_blocked")
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_after_blocked_reconnect")
        return
    failed = getattr(reason_code, "is_failure", False)
    if failed or (isinstance(reason_code, int) and reason_code != 0):
        runtime._subscribe_error = f"MQTT CONNECT failed: {reason_code}"
        logger.error("event=mqtt_connect_failed reason=%s", reason_code)
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_after_connect_failed")
        return
    rc, mid = subscribe_telegrams(client)
    if not _subscribe_ok(rc) or mid is None:
        runtime._subscribe_error = f"subscribe() failed rc={rc} mid={mid}"
        logger.error("event=mqtt_subscribe_failed rc=%s mid=%s", rc, mid)
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_after_subscribe_failed")
        return
    runtime._subscribe_mid = mid
    session_present = bool(getattr(flags, "session_present", False))
    if isinstance(flags, dict):
        session_present = bool(flags.get("session present"))
    logger.info(
        "event=mqtt_connack session_present=%s subscribe_mid=%s",
        session_present,
        mid,
    )


def _on_subscribe(client, userdata, mid, reason_code_list, properties) -> None:
    runtime: CollectorRuntime = userdata
    if runtime._subscribe_mid is not None and mid != runtime._subscribe_mid:
        runtime._subscribe_error = (
            f"SUBACK mid mismatch got={mid} expected={runtime._subscribe_mid}"
        )
        logger.error("event=mqtt_suback_mid_mismatch mid=%s", mid)
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_after_suback_mismatch")
        return
    if not suback_grants_qos1(reason_code_list):
        runtime._subscribe_error = f"SUBACK rejected or QoS!=1 codes={reason_code_list!r}"
        logger.error("event=mqtt_suback_rejected codes=%s", reason_code_list)
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_after_suback_reject")
        return
    if runtime.ingress_blocked:
        logger.error("event=mqtt_suback_ignored reason=ingress_blocked")
        try:
            client.disconnect()
        except Exception:
            logger.exception("event=mqtt_disconnect_after_blocked_suback")
        return
    runtime._mqtt_ready.set()
    logger.info("event=mqtt_ready subscribe_qos=%s", SUBSCRIBE_QOS)


def _on_disconnect(client, userdata, flags, reason_code, properties) -> None:
    runtime: CollectorRuntime = userdata
    runtime._mqtt_ready.clear()
    logger.warning("event=mqtt_disconnected reason=%s", reason_code)


def _on_message(client, userdata, message) -> None:
    runtime: CollectorRuntime = userdata
    if runtime._stop.is_set() or not runtime._accepting.is_set() or runtime.ingress_blocked:
        logger.info("event=ingress_ignored mid=%s", message.mid)
        return
    payload = message.payload
    if isinstance(payload, bytearray):
        raw = bytes(payload)
    elif isinstance(payload, bytes):
        raw = payload
    else:
        logger.error("event=non_bytes_payload mid=%s", message.mid)
        runtime._block_ingress(reason="non_bytes_payload")
        return
    job = DeliveryJob(
        topic=message.topic,
        raw=raw,
        mid=int(message.mid),
        qos=int(message.qos),
        received_at=datetime.now(timezone.utc),
    )
    try:
        runtime.jobs.put_nowait(job)
    except queue.Full:
        logger.error("event=queue_full mid=%s topic=%s", job.mid, job.topic)
        runtime._block_ingress(reason="queue_full")


def install_signal_handlers(runtime: CollectorRuntime) -> None:
    def _handle(signum, _frame):
        logger.info("event=signal signum=%s", signum)
        runtime.stop()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
