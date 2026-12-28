"""Serialized MQTT PUBACK and Application ACK I/O for the collector.

Workers submit requests. Only this owner writes to the Paho client.
"""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass, field

logger = logging.getLogger("sjv_collector.mqtt_io")

MQTT_IO_WAIT_S = 10.0
MQTT_IO_STOP_JOIN_S = 5.0
DEFAULT_MQTT_IO_QUEUE_SIZE = 64

PENDING = "pending"
RUNNING = "running"
DONE = "done"
CANCELLED = "cancelled"


@dataclass
class MqttIoRequest:
    kind: str
    done: threading.Event = field(default_factory=threading.Event)
    ok: bool = False
    mid: int | None = None
    qos: int | None = None
    generation: int | None = None
    delivery_id: int | None = None
    device_code: str | None = None
    application_ack: object = None
    state: str = PENDING
    state_lock: threading.Lock = field(default_factory=threading.Lock)


class MqttIo:
    """One MQTT writer. PUBACK and publish never run concurrently."""

    def __init__(self, owner, queue_size: int = DEFAULT_MQTT_IO_QUEUE_SIZE):
        self._owner = owner
        self._queue_size = queue_size
        self._queue: queue.Queue[MqttIoRequest | None] = queue.Queue(maxsize=queue_size)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._lifecycle = threading.Lock()
        self._stop = threading.Event()
        self._stop_finished = threading.Event()
        self._stop_finished.set()
        self._started = False
        self._stopped = False
        self._stopping = False
        self._stop_waiter: threading.Thread | None = None
        self._stop_wait_entered = threading.Event()

    def start(self) -> bool:
        while True:
            with self._lifecycle:
                if self._stopping:
                    waiting = True
                    finished = self._stop_finished
                else:
                    waiting = False
                    finished = None
                    thread = self._thread
                    if thread is not None and thread.is_alive():
                        logger.error("event=mqtt_io_start_refused reason=thread_alive")
                        return False
                    run_queue: queue.Queue[MqttIoRequest | None] = queue.Queue(
                        maxsize=self._queue_size
                    )
                    self._queue = run_queue
                    self._stop = threading.Event()
                    self._stop_finished = threading.Event()
                    self._stop_wait_entered = threading.Event()
                    self._stopped = False
                    self._started = True
                    self._thread = threading.Thread(
                        target=self._loop,
                        args=(run_queue, self._stop),
                        name="sjv-collector-mqtt-io",
                        daemon=True,
                    )
                    self._thread.start()
                    return True
            if waiting:
                finished.wait()

    def stop(self) -> bool:
        with self._lifecycle:
            if self._stopping:
                waiting = True
                thread = self._thread
                run_queue = None
                stop_event = None
                finished = self._stop_finished
            else:
                waiting = False
                self._stopping = True
                self._stopped = True
                self._stop.set()
                thread = self._thread
                run_queue = self._queue
                stop_event = self._stop
                finished = self._stop_finished
                self._stop_wait_entered.clear()
                self._drain_queue_locked(run_queue)
                try:
                    run_queue.put_nowait(None)
                except queue.Full:
                    self._drain_queue_locked(run_queue)
                    try:
                        run_queue.put_nowait(None)
                    except queue.Full:
                        logger.error("event=mqtt_io_stop_queue_full")
        if waiting:
            stopped_thread = thread
            stopped_finished = finished
            self._stop_wait_entered.set()
            stopped_finished.wait()
            return stopped_thread is None or not stopped_thread.is_alive()
        if thread is not None:
            thread.join(timeout=MQTT_IO_STOP_JOIN_S)
            if thread.is_alive():
                thread.join(timeout=MQTT_IO_STOP_JOIN_S)
            if thread.is_alive():
                logger.error("event=mqtt_io_stop_incomplete thread_alive=1")
                self._ensure_stop_waiter(thread, run_queue, stop_event, finished)
                return False
        self._complete_stop(thread, run_queue, stop_event, finished)
        return True

    def _ensure_stop_waiter(self, thread, run_queue, stop_event, finished) -> None:
        with self._lifecycle:
            waiter = self._stop_waiter
            if waiter is not None and waiter.is_alive():
                return
            self._stop_waiter = threading.Thread(
                target=self._finish_stop_when_dead,
                args=(thread, run_queue, stop_event, finished),
                name="sjv-collector-mqtt-io-stop",
                daemon=True,
            )
            self._stop_waiter.start()

    def _finish_stop_when_dead(self, thread, run_queue, stop_event, finished) -> None:
        thread.join()
        self._complete_stop(thread, run_queue, stop_event, finished)

    def _complete_stop(self, thread, run_queue, stop_event, finished) -> None:
        with self._lifecycle:
            if thread is not None and thread.is_alive():
                logger.error("event=mqtt_io_stop_incomplete thread_alive=1")
                return
            if run_queue is not None:
                self._drain_queue_locked(run_queue)
            if thread is not None and self._thread is thread:
                self._thread = None
            if finished is self._stop_finished:
                self._stopping = False
                self._stop_waiter = None
            finished.set()

    def puback(self, job) -> bool:
        return self._submit(
            MqttIoRequest(
                kind="puback",
                mid=job.mid,
                qos=job.qos,
                generation=job.connection_generation,
                delivery_id=job.delivery_id,
            )
        )

    def publish_application_ack(self, job, device_code: str, application_ack) -> bool:
        return self._submit(
            MqttIoRequest(
                kind="publish",
                mid=job.mid,
                generation=job.connection_generation,
                delivery_id=job.delivery_id,
                device_code=device_code,
                application_ack=application_ack,
            )
        )

    def _submit(self, request: MqttIoRequest) -> bool:
        with self._lifecycle:
            if self._stopped or self._stopping:
                logger.info("event=mqtt_io_rejected kind=%s reason=stopped", request.kind)
                return False
            if not self._started:
                logger.info(
                    "event=mqtt_io_rejected kind=%s reason=not_started",
                    request.kind,
                )
                return False
            thread = self._thread
            if thread is None or not thread.is_alive():
                logger.error(
                    "event=mqtt_io_rejected kind=%s reason=thread_unavailable",
                    request.kind,
                )
                return False
            try:
                self._queue.put_nowait(request)
            except queue.Full:
                logger.error(
                    "event=mqtt_io_queue_full kind=%s mid=%s",
                    request.kind,
                    request.mid,
                )
                return False
        if request.done.wait(timeout=MQTT_IO_WAIT_S):
            return request.ok
        with request.state_lock:
            if request.state == PENDING:
                request.state = CANCELLED
                logger.error(
                    "event=mqtt_io_timeout kind=%s mid=%s state=pending",
                    request.kind,
                    request.mid,
                )
                return False
        logger.error(
            "event=mqtt_io_timeout kind=%s mid=%s state=running",
            request.kind,
            request.mid,
        )
        request.done.wait()
        return request.ok

    def _loop(self, run_queue, stop_event) -> None:
        try:
            while not stop_event.is_set():
                try:
                    request = run_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                if request is None:
                    with self._lifecycle:
                        self._drain_queue_locked(run_queue)
                    return
                self._run_request(request)
            with self._lifecycle:
                self._drain_queue_locked(run_queue)
        except Exception:
            logger.exception("event=mqtt_io_loop_failed")
            with self._lifecycle:
                self._drain_queue_locked(run_queue)

    def _run_request(self, request: MqttIoRequest) -> None:
        with self._lifecycle:
            with request.state_lock:
                if (
                    request.state == CANCELLED
                    or self._stopped
                    or self._stopping
                    or self._stop.is_set()
                ):
                    request.state = CANCELLED
                    request.ok = False
                    request.done.set()
                    return
                request.state = RUNNING
        try:
            self._execute(request)
        except Exception:
            logger.exception(
                "event=mqtt_io_request_failed kind=%s mid=%s",
                request.kind,
                request.mid,
            )
            request.ok = False
        finally:
            with request.state_lock:
                request.state = DONE
            request.done.set()

    def _execute(self, request: MqttIoRequest) -> None:
        with self._lock:
            if request.kind == "puback":
                request.ok = bool(self._owner._mqtt_io_puback(request))
            elif request.kind == "publish":
                request.ok = bool(self._owner._mqtt_io_publish(request))
            else:
                request.ok = False

    def _drain_queue_locked(self, run_queue=None) -> None:
        target = self._queue if run_queue is None else run_queue
        while True:
            try:
                request = target.get_nowait()
            except queue.Empty:
                return
            if request is None:
                continue
            with request.state_lock:
                if request.state == PENDING:
                    request.state = CANCELLED
                    request.ok = False
            request.done.set()
