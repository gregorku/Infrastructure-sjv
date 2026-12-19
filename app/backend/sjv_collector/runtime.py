"""Collector process: recovery first, then MQTT subscribe and bounded workers."""

from __future__ import annotations

import logging
import queue
import signal
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from paho.mqtt.client import Client

from sjv_collector.config import SUBSCRIBE_QOS, CollectorConfig
from sjv_collector.db import (
    close_quietly,
    connect_collector,
    connection_unusable,
    reconnect_collector,
)
from sjv_collector.delivery import DeliveryJob, finish_tx2, process_delivery
from sjv_collector.mqtt_client import build_client, send_puback, subscribe_telegrams
from sjv_ingest.recovery import RunAbort, recover_run

logger = logging.getLogger("sjv_collector.runtime")


class CollectorStartError(RuntimeError):
    """Collector refused to accept MQTT messages."""


class CollectorRuntime:
    def __init__(self, config: CollectorConfig):
        self.config = config
        self.jobs: queue.Queue[DeliveryJob | None] = queue.Queue(maxsize=config.queue_size)
        self._stop = threading.Event()
        self._workers: list[threading.Thread] = []
        self._client: Client | None = None
        self._mqtt_connected = threading.Event()
        self.ingress_blocked = False

    def start(self) -> None:
        self._recover_or_abort()
        self._start_workers()
        self._start_mqtt()

    def run_forever(self) -> None:
        try:
            self.start()
            while not self._stop.is_set():
                self._write_heartbeat()
                if self.ingress_blocked:
                    logger.error("event=ingress_blocked")
                    break
                time.sleep(1.0)
        finally:
            self.stop()

    def stop(self) -> None:
        self._stop.set()
        client = self._client
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                logger.exception("event=mqtt_disconnect_failed")
            try:
                client.loop_stop()
            except Exception:
                logger.exception("event=mqtt_loop_stop_failed")
        for _ in self._workers:
            try:
                self.jobs.put_nowait(None)
            except queue.Full:
                pass
        for worker in self._workers:
            worker.join(timeout=10)
        self._workers.clear()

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
        for index in range(self.config.worker_count):
            worker = threading.Thread(
                target=self._worker_loop,
                name=f"sjv-collector-worker-{index}",
                daemon=True,
            )
            worker.start()
            self._workers.append(worker)

    def _start_mqtt(self) -> None:
        client = build_client(self.config)
        client.user_data_set(self)
        client.on_connect = _on_connect
        client.on_disconnect = _on_disconnect
        client.on_message = _on_message
        self._client = client
        client.connect(self.config.mqtt_host, self.config.mqtt_port, self.config.mqtt_keepalive)
        client.loop_start()
        if not self._mqtt_connected.wait(timeout=15):
            raise CollectorStartError("MQTT CONNACK was not received")

    def _worker_loop(self) -> None:
        conn = None
        try:
            conn = connect_collector(self.config.database_url)
            while not self._stop.is_set():
                try:
                    job = self.jobs.get(timeout=0.5)
                except queue.Empty:
                    continue
                if job is None:
                    return
                conn = self._handle_job(conn, job)
        finally:
            close_quietly(conn)

    def _handle_job(self, conn, job: DeliveryJob):
        if connection_unusable(conn):
            conn = self._reconnect_db(conn)
            if conn is None:
                self._fail_closed_without_ack(job, reason="db_reconnect_failed")
                return conn
        result = process_delivery(conn, job)
        if isinstance(result.error, psycopg.Error) or connection_unusable(conn):
            self._fail_closed_without_ack(job, reason="db_error")
            return self._reconnect_db(conn)

        if result.puback_allowed:
            client = self._client
            acked = False
            if client is not None:
                acked = send_puback(client, job.mid, job.qos)
            if not acked:
                logger.error(
                    "event=mqtt_ack_after_commit_failed mid=%s outcome=%s",
                    job.mid,
                    result.outcome.value,
                )
        else:
            logger.info(
                "event=puback_withheld mid=%s outcome=%s",
                job.mid,
                result.outcome.value,
            )

        if result.outcome.value == "tx1_committed":
            try:
                finish_tx2(conn, result)
            except Exception:
                logger.exception(
                    "event=tx2_failed payload_id=%s mid=%s",
                    None if result.accepted is None else result.accepted.payload_id,
                    job.mid,
                )
        return conn

    def _reconnect_db(self, conn):
        delay = 1.0
        while not self._stop.is_set():
            try:
                return reconnect_collector(self.config.database_url, conn)
            except Exception:
                logger.exception("event=db_reconnect_failed")
                time.sleep(delay)
                delay = min(delay * 2, 30.0)
                conn = None
        close_quietly(conn)
        return None

    def _fail_closed_without_ack(self, job: DeliveryJob, *, reason: str) -> None:
        logger.error("event=no_puback mid=%s reason=%s", job.mid, reason)
        self.ingress_blocked = True
        client = self._client
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                logger.exception("event=mqtt_disconnect_after_db_error_failed")

    def _write_heartbeat(self) -> None:
        path = self.config.heartbeat_path
        if not path:
            return
        target = Path(path)
        target.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")


def _on_connect(client, userdata, flags, reason_code, properties) -> None:
    runtime: CollectorRuntime = userdata
    failed = getattr(reason_code, "is_failure", False)
    if failed or (isinstance(reason_code, int) and reason_code != 0):
        logger.error("event=mqtt_connect_failed reason=%s", reason_code)
        return
    subscribe_telegrams(client)
    runtime._mqtt_connected.set()
    session_present = False
    if isinstance(flags, dict):
        session_present = bool(flags.get("session present"))
    else:
        session_present = bool(getattr(flags, "session_present", False))
    logger.info(
        "event=mqtt_connected session_present=%s subscribe_qos=%s",
        session_present,
        SUBSCRIBE_QOS,
    )


def _on_disconnect(client, userdata, flags, reason_code, properties) -> None:
    runtime: CollectorRuntime = userdata
    runtime._mqtt_connected.clear()
    logger.warning("event=mqtt_disconnected reason=%s", reason_code)


def _on_message(client, userdata, message) -> None:
    runtime: CollectorRuntime = userdata
    payload = message.payload
    if isinstance(payload, bytearray):
        raw = bytes(payload)
    elif isinstance(payload, bytes):
        raw = payload
    else:
        logger.error("event=non_bytes_payload mid=%s", message.mid)
        runtime.ingress_blocked = True
        client.disconnect()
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
        runtime.ingress_blocked = True
        client.disconnect()


def install_signal_handlers(runtime: CollectorRuntime) -> None:
    def _handle(signum, _frame):
        logger.info("event=signal signum=%s", signum)
        runtime.stop()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
