"""Root helper: closed Docker operations for mode-specific launcher UIDs.

The helper does not trust Image ID, identity path, mode or run binding
from the launcher. It loads the mode evidence itself and records every
created container. The launcher authenticates the helper socket and the
helper process credentials before sending a request.
"""

from __future__ import annotations

import json
import math
import os
import re
import select
import socket
import threading
import time
from dataclasses import dataclass, field

from decode_launcher import ALLOWED_MODES, MODE_OFFLINE, MODE_PRODUCTION
from decode_launcher.container import (
    LAUNCHER_LABEL,
    MODE_LABEL,
    RUN_LABEL,
    require_container_inspect,
    require_image_inspect,
)
from decode_launcher.docker_engine import DockerEngine, require_decode_timeout
from decode_launcher.errors import (
    CANDIDATE_IDENTITY_MISSING,
    CONCURRENCY_LIMITED,
    CONNECTION_LOST,
    CONTAINER_CONFIG_REJECTED,
    DOCKER_UNAVAILABLE,
    IMAGE_IDENTITY_MISMATCH,
    IMAGE_IDENTITY_UNAPPROVED,
    PROTOCOL_INVALID,
    LauncherError,
)
from decode_launcher.identity import IdentityPolicy, is_image_id, load_mode_image_id
from decode_launcher.peercred import require_peer
from decode_launcher.policy import MODE_POLICIES, ModePolicy
from decode_launcher.protocol import (
    MAX_REQUEST_BYTES,
    encode_frame,
    read_frame,
    validate_jsonl,
)
from decode_launcher.safe_log import configure_logging, log_event
from decode_launcher.sockets import (
    is_transient_connect_error,
    prepare_unix_socket,
    require_safe_directory,
    unix_entry_missing,
    verify_unix_socket,
)

HELPER_OPS = frozenset(
    (
        "cleanup_mode",
        "inspect_image",
        "create_decode_container",
        "inspect_container",
        "run_decode",
        "kill_container",
        "remove_container",
    )
)
HELPER_REQUEST_FIELDS = {
    "cleanup_mode": frozenset(("op",)),
    "inspect_image": frozenset(("op", "image_id")),
    "create_decode_container": frozenset(("op", "image_id", "run_id")),
    "inspect_container": frozenset(("op", "container_id", "run_id")),
    "run_decode": frozenset(("op", "container_id", "run_id", "timeout_s")),
    "kill_container": frozenset(("op", "container_id", "run_id")),
    "remove_container": frozenset(("op", "container_id", "run_id")),
}
HELPER_CONTROL_TIMEOUT_S = 5
HELPER_STARTUP_CONNECT_RETRY_S = 30
HELPER_STARTUP_CONNECT_INTERVAL_S = 0.1
HELPER_MAX_CONNECTIONS = 8
HELPER_INSPECT_BYTES = 65536
EXISTING_RUN_OPS = frozenset(
    ("inspect_container", "kill_container", "remove_container")
)
STATE_CREATED = "created"
STATE_RUNNING = "running"
STATE_REMOVED = "removed"
DECODER_STOP_WAIT_S = 2
DECODER_KILL_ATTEMPTS = 2
_CONTAINER_ID = re.compile(r"^[0-9a-f]{12,64}$")
_RUN_ID = re.compile(r"^[0-9a-f]{16}$")
DEFAULT_HELPER_SOCKETS = {
    mode: policy.helper_socket for mode, policy in MODE_POLICIES.items()
}


class _HelperNotReady(Exception):
    """Helper socket is not yet present or not yet accepting connections."""


@dataclass
class RunRecord:
    mode: str
    run_id: str
    container_id: str
    image_id: str
    client_uid: int
    created_at: float
    state: str = STATE_CREATED
    lock: threading.RLock = field(default_factory=threading.RLock)
    idle: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self):
        self.idle.set()


class HelperClient:
    def __init__(
        self,
        socket_path,
        mode,
        timeout_s=HELPER_CONTROL_TIMEOUT_S,
        policy=None,
        startup_connect_retry_s=HELPER_STARTUP_CONNECT_RETRY_S,
        startup_connect_interval_s=HELPER_STARTUP_CONNECT_INTERVAL_S,
    ):
        if mode not in ALLOWED_MODES:
            raise LauncherError(PROTOCOL_INVALID)
        self.policy = policy or MODE_POLICIES[mode]
        if not isinstance(self.policy, ModePolicy) or self.policy.mode != mode:
            raise LauncherError(PROTOCOL_INVALID)
        if socket_path != self.policy.helper_socket:
            raise LauncherError(PROTOCOL_INVALID)
        if (
            not isinstance(startup_connect_retry_s, (int, float))
            or isinstance(startup_connect_retry_s, bool)
            or not math.isfinite(startup_connect_retry_s)
            or startup_connect_retry_s < 0
            or not isinstance(startup_connect_interval_s, (int, float))
            or isinstance(startup_connect_interval_s, bool)
            or not math.isfinite(startup_connect_interval_s)
            or startup_connect_interval_s <= 0
        ):
            raise LauncherError(PROTOCOL_INVALID)
        self.socket_path = socket_path
        self.mode = mode
        self.timeout_s = timeout_s
        self.startup_connect_retry_s = float(startup_connect_retry_s)
        self.startup_connect_interval_s = float(startup_connect_interval_s)
        self._startup_connect_pending = True

    def cleanup_mode(self, mode):
        self._require_mode(mode)
        self._call({"op": "cleanup_mode"})

    def inspect_image(self, image_id):
        return self._call({"op": "inspect_image", "image_id": image_id})["inspect"]

    def create_decode_container(self, image_id, run_id, mode):
        self._require_mode(mode)
        return self._call(
            {"op": "create_decode_container", "image_id": image_id, "run_id": run_id}
        )["container_id"]

    def inspect_container(self, container_id, mode, run_id):
        self._require_mode(mode)
        return self._call(
            {
                "op": "inspect_container",
                "container_id": container_id,
                "run_id": run_id,
            }
        )["inspect"]

    def run_decode(self, container_id, jsonl, timeout_s, mode, run_id):
        self._require_mode(mode)
        response, stdout = self._call(
            {
                "op": "run_decode",
                "container_id": container_id,
                "run_id": run_id,
                "timeout_s": timeout_s,
            },
            jsonl=jsonl,
            expect_stdout=True,
            timeout_s=timeout_s + HELPER_CONTROL_TIMEOUT_S,
        )
        return response["returncode"], stdout, b""

    def kill_container(self, container_id, mode, run_id):
        self._require_mode(mode)
        self._call(
            {"op": "kill_container", "container_id": container_id, "run_id": run_id}
        )

    def remove_container(self, container_id, mode, run_id):
        self._require_mode(mode)
        self._call(
            {"op": "remove_container", "container_id": container_id, "run_id": run_id}
        )

    def _require_mode(self, mode):
        if mode != self.mode:
            raise LauncherError(PROTOCOL_INVALID)

    def _call(self, payload, jsonl=None, expect_stdout=False, timeout_s=None):
        timeout_s = self.timeout_s if timeout_s is None else timeout_s
        conn = None
        try:
            conn = self._connect(timeout_s)
            conn.sendall(encode_frame(json.dumps(payload, separators=(",", ":"))))
            if jsonl is not None:
                conn.sendall(encode_frame(jsonl.encode("ascii")))
            body = read_frame(conn, timeout_s, HELPER_INSPECT_BYTES, reject_extra=False)
            response = json.loads(body.decode("utf-8"))
            if not isinstance(response, dict) or response.get("ok") is not True:
                code = response.get("code") if isinstance(response, dict) else None
                raise LauncherError(code or DOCKER_UNAVAILABLE)
            stdout = ""
            if expect_stdout:
                stdout = read_frame(
                    conn, timeout_s, HELPER_INSPECT_BYTES, reject_extra=False
                ).decode("utf-8", errors="replace")
            return (response, stdout) if expect_stdout else response
        except LauncherError:
            raise
        except OSError:
            raise LauncherError(DOCKER_UNAVAILABLE) from None
        finally:
            if conn is not None:
                conn.close()

    def _connect(self, timeout_s):
        retry_s = self.startup_connect_retry_s if self._startup_connect_pending else 0
        interval_s = self.startup_connect_interval_s
        deadline = time.monotonic() + retry_s
        while True:
            if retry_s > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LauncherError(DOCKER_UNAVAILABLE)
                attempt_timeout = timeout_s if timeout_s <= remaining else remaining
            else:
                attempt_timeout = timeout_s
            try:
                conn = self._connect_once(attempt_timeout)
            except _HelperNotReady:
                if retry_s <= 0:
                    raise LauncherError(DOCKER_UNAVAILABLE) from None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LauncherError(DOCKER_UNAVAILABLE) from None
                time.sleep(interval_s if remaining > interval_s else remaining)
                continue
            self._startup_connect_pending = False
            return conn

    def _connect_once(self, timeout_s):
        directory = os.path.dirname(self.socket_path)
        try:
            if unix_entry_missing(directory):
                raise _HelperNotReady()
            require_safe_directory(
                directory,
                self.policy.helper_dir_uid,
                self.policy.helper_dir_gid,
                self.policy.helper_dir_mode,
            )
            if unix_entry_missing(self.socket_path):
                raise _HelperNotReady()
            verify_unix_socket(
                self.socket_path,
                self.policy.helper_socket_uid,
                self.policy.helper_socket_gid,
                self.policy.helper_socket_mode,
            )
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                conn.settimeout(timeout_s)
                conn.connect(self.socket_path)
            except OSError as exc:
                conn.close()
                if is_transient_connect_error(exc):
                    raise _HelperNotReady() from None
                raise
            try:
                require_peer(conn, self.policy.helper_uid, self.policy.helper_gid)
                return conn
            except Exception:
                conn.close()
                raise
        except _HelperNotReady:
            raise
        except LauncherError:
            raise LauncherError(DOCKER_UNAVAILABLE) from None
        except OSError:
            raise LauncherError(DOCKER_UNAVAILABLE) from None


class HelperServer:
    def __init__(
        self,
        engine,
        policies_by_mode,
        control_timeout_s=HELPER_CONTROL_TIMEOUT_S,
        max_connections=HELPER_MAX_CONNECTIONS,
    ):
        if set(policies_by_mode) != ALLOWED_MODES:
            raise LauncherError(PROTOCOL_INVALID)
        production = policies_by_mode[MODE_PRODUCTION]
        offline = policies_by_mode[MODE_OFFLINE]
        if not isinstance(production, ModePolicy) or not isinstance(offline, ModePolicy):
            raise LauncherError(PROTOCOL_INVALID)
        if production.launcher_uid == offline.launcher_uid:
            raise LauncherError(PROTOCOL_INVALID)
        if production.helper_socket == offline.helper_socket:
            raise LauncherError(PROTOCOL_INVALID)
        if production.identity_file == offline.identity_file:
            raise LauncherError(PROTOCOL_INVALID)
        self.engine = engine
        self.policies_by_mode = dict(policies_by_mode)
        self.control_timeout_s = control_timeout_s
        self.max_connections = max_connections
        self._slots = threading.BoundedSemaphore(max_connections)
        self._runs = {}
        self._runs_by_id = {}
        self._runs_guard = threading.Lock()
        self._mode_op_locks = {
            MODE_PRODUCTION: threading.Lock(),
            MODE_OFFLINE: threading.Lock(),
        }
        self._stop = threading.Event()
        self._servers = []

    def serve_forever(self):
        configure_logging()
        for mode, policy in self.policies_by_mode.items():
            server = prepare_unix_socket(
                policy.helper_socket,
                policy.helper_socket_uid,
                policy.helper_socket_gid,
                policy.helper_socket_mode,
                policy.helper_dir_uid,
                policy.helper_dir_gid,
                policy.helper_dir_mode,
            )
            server.listen(self.max_connections)
            server.settimeout(0.5)
            self._servers.append(server)
            thread = threading.Thread(
                target=self._accept_loop, args=(server, mode), daemon=True
            )
            thread.start()
        try:
            while not self._stop.is_set():
                self._stop.wait(0.5)
        finally:
            for server in self._servers:
                server.close()

    def stop(self):
        self._stop.set()

    def _accept_loop(self, server, mode):
        while not self._stop.is_set():
            try:
                conn, _addr = server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            policy = self.policies_by_mode[mode]
            try:
                verify_unix_socket(
                    policy.helper_socket,
                    policy.helper_socket_uid,
                    policy.helper_socket_gid,
                    policy.helper_socket_mode,
                )
            except LauncherError:
                conn.close()
                continue
            if not self._slots.acquire(blocking=False):
                try:
                    conn.sendall(
                        encode_frame(
                            json.dumps(
                                {"ok": False, "code": CONCURRENCY_LIMITED},
                                separators=(",", ":"),
                            )
                        )
                    )
                except OSError:
                    pass
                conn.close()
                continue
            thread = threading.Thread(
                target=self._serve_conn, args=(conn, mode), daemon=True
            )
            thread.start()

    def _serve_conn(self, conn, mode):
        record = None
        op = None
        try:
            policy = self.policies_by_mode[mode]
            peer_uid, _peer_gid = require_peer(
                conn, policy.launcher_uid, policy.launcher_gid
            )
            body = read_frame(
                conn, self.control_timeout_s, MAX_REQUEST_BYTES, reject_extra=False
            )
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise LauncherError(PROTOCOL_INVALID)
            op = payload.get("op")
            if op not in HELPER_OPS or set(payload) != HELPER_REQUEST_FIELDS[op]:
                raise LauncherError(PROTOCOL_INVALID)
            jsonl = None
            if op == "run_decode":
                jsonl = read_frame(
                    conn, self.control_timeout_s, MAX_REQUEST_BYTES, reject_extra=True
                ).decode("ascii")
                validate_jsonl(jsonl)
            else:
                conn.settimeout(0.2)
                try:
                    extra = conn.recv(1)
                except TimeoutError:
                    extra = b""
                except OSError:
                    extra = b""
                finally:
                    conn.settimeout(self.control_timeout_s)
                if extra:
                    raise LauncherError(PROTOCOL_INVALID)
                if op in EXISTING_RUN_OPS:
                    record = self._require_run(
                        mode, payload["container_id"], payload["run_id"], peer_uid
                    )
                    self._require_decode_config(record)
            result, stdout = self._dispatch(conn, mode, payload, jsonl, peer_uid, record)
            conn.sendall(encode_frame(json.dumps(result, separators=(",", ":"))))
            if stdout is not None:
                conn.sendall(encode_frame(stdout.encode("utf-8")))
            log_event("helper_ok", mode=mode)
        except LauncherError as exc:
            log_event(exc.code, mode=mode)
            if op == "run_decode" and record is not None:
                self._safe_kill_remove(record)
            try:
                conn.sendall(
                    encode_frame(
                        json.dumps({"ok": False, "code": exc.code}, separators=(",", ":"))
                    )
                )
            except OSError:
                if op == "run_decode" and record is not None:
                    self._safe_kill_remove(record)
                return
        except (OSError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
            log_event(PROTOCOL_INVALID, mode=mode)
            if op == "run_decode" and record is not None:
                self._safe_kill_remove(record)
            try:
                conn.sendall(
                    encode_frame(
                        json.dumps(
                            {"ok": False, "code": PROTOCOL_INVALID},
                            separators=(",", ":"),
                        )
                    )
                )
            except OSError:
                return
        except Exception:
            log_event(CONTAINER_CONFIG_REJECTED, mode=mode)
            if op == "run_decode" and record is not None:
                self._safe_kill_remove(record)
            try:
                conn.sendall(
                    encode_frame(
                        json.dumps(
                            {"ok": False, "code": CONTAINER_CONFIG_REJECTED},
                            separators=(",", ":"),
                        )
                    )
                )
            except OSError:
                return
        finally:
            self._slots.release()
            try:
                conn.close()
            except OSError:
                pass

    def _dispatch(self, conn, mode, payload, jsonl, peer_uid, record=None):
        op = payload["op"]
        if op == "cleanup_mode":
            self._cleanup_mode(mode)
            return {"ok": True}, None
        if op == "inspect_image":
            image_id = self._require_claimed_image_id(mode, payload["image_id"])
            return {"ok": True, "inspect": self._inspect_loaded_image(image_id)}, None
        if op == "create_decode_container":
            self._require_run_id(payload["run_id"])
            image_id = self._require_claimed_image_id(mode, payload["image_id"])
            self._inspect_loaded_image(image_id)
            with self._mode_op_locks[mode]:
                container_id = self.engine.create_decode_container(
                    image_id, payload["run_id"], mode
                )
                try:
                    self._register_run(
                        mode, payload["run_id"], container_id, image_id, peer_uid
                    )
                    created = self._require_run(
                        mode, container_id, payload["run_id"], peer_uid
                    )
                    self._require_decode_config(created)
                except LauncherError:
                    self._forget_run(container_id)
                    self._safe_kill_remove_unregistered(container_id, mode)
                    raise
            return {"ok": True, "container_id": container_id}, None
        if op == "inspect_container":
            record = self._require_run(
                mode, payload["container_id"], payload["run_id"], peer_uid
            )
            with record.lock:
                self._require_live_record(record)
                inspect = self.engine.inspect_container(record.container_id, mode)
            return {"ok": True, "inspect": inspect}, None
        if op == "run_decode":
            timeout_s = require_decode_timeout(payload["timeout_s"])
            if record is None:
                record = self._require_run(
                    mode, payload["container_id"], payload["run_id"], peer_uid
                )
                self._require_decode_config(record)
            return self._run_decode(conn, record, jsonl, timeout_s)
        if op == "kill_container":
            record = self._require_run(
                mode, payload["container_id"], payload["run_id"], peer_uid
            )
            self._kill_run(record)
            return {"ok": True}, None
        if op == "remove_container":
            record = self._require_run(
                mode, payload["container_id"], payload["run_id"], peer_uid
            )
            self._remove_run(record)
            return {"ok": True}, None
        raise LauncherError(PROTOCOL_INVALID)

    def _inspect_loaded_image(self, image_id):
        inspect = self.engine.inspect_image(image_id)
        if not isinstance(inspect, dict) or inspect.get("Id") != image_id:
            raise LauncherError(IMAGE_IDENTITY_MISMATCH)
        return inspect

    def _require_claimed_image_id(self, mode, claimed_image_id):
        if not is_image_id(claimed_image_id):
            raise LauncherError(IMAGE_IDENTITY_MISMATCH)
        loaded = self._load_mode_image_id(mode)
        if claimed_image_id != loaded:
            raise LauncherError(IMAGE_IDENTITY_MISMATCH)
        return loaded

    def _require_run_id(self, run_id):
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            raise LauncherError(PROTOCOL_INVALID)

    def _require_container_id(self, container_id):
        if not isinstance(container_id, str) or not _CONTAINER_ID.fullmatch(container_id):
            raise LauncherError(PROTOCOL_INVALID)

    def _load_mode_image_id(self, mode):
        policy = self.policies_by_mode[mode]
        identity_policy = IdentityPolicy(
            owner_uid=policy.identity_owner_uid,
            owner_gid=policy.identity_owner_gid,
            file_mode=policy.identity_mode,
            dir_owner_uid=policy.identity_owner_uid,
            dir_owner_gid=policy.identity_owner_gid,
            dir_mode=policy.identity_dir_mode,
        )
        missing = (
            IMAGE_IDENTITY_UNAPPROVED
            if mode == MODE_PRODUCTION
            else CANDIDATE_IDENTITY_MISSING
        )
        try:
            return load_mode_image_id(mode, policy.identity_file, identity_policy)
        except LauncherError as exc:
            if exc.code in (IMAGE_IDENTITY_UNAPPROVED, CANDIDATE_IDENTITY_MISSING):
                raise
            raise LauncherError(missing) from None

    def _register_run(self, mode, run_id, container_id, image_id, client_uid):
        record = RunRecord(
            mode=mode,
            run_id=run_id,
            container_id=container_id,
            image_id=image_id,
            client_uid=client_uid,
            created_at=time.time(),
        )
        with self._runs_guard:
            if run_id in self._runs_by_id or container_id in self._runs:
                raise LauncherError(CONTAINER_CONFIG_REJECTED)
            self._runs[container_id] = record
            try:
                self._runs_by_id[run_id] = container_id
            except Exception:
                self._runs.pop(container_id, None)
                raise

    def _lookup_run(self, container_id):
        with self._runs_guard:
            return self._runs.get(container_id)

    def _forget_run(self, container_id):
        with self._runs_guard:
            record = self._runs.pop(container_id, None)
            if record is not None and self._runs_by_id.get(record.run_id) == container_id:
                self._runs_by_id.pop(record.run_id, None)

    def _require_live_record(self, record):
        if record.state == STATE_REMOVED:
            raise LauncherError(CONTAINER_CONFIG_REJECTED)

    def _require_run(self, mode, container_id, run_id, peer_uid):
        self._require_container_id(container_id)
        self._require_run_id(run_id)
        record = self._lookup_run(container_id)
        if record is None:
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        if (
            record.mode != mode
            or record.run_id != run_id
            or record.container_id != container_id
            or record.client_uid != peer_uid
            or not isinstance(record.created_at, float)
            or record.created_at <= 0
            or not is_image_id(record.image_id)
        ):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        loaded = self._load_mode_image_id(mode)
        if loaded != record.image_id:
            raise LauncherError(IMAGE_IDENTITY_MISMATCH)
        inspect = self.engine.inspect_container(container_id, mode)
        labels = ((inspect.get("Config") or {}).get("Labels")) or {}
        if not isinstance(labels, dict):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        if inspect.get("Id") != record.container_id:
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        if (
            inspect.get("Image") != record.image_id
            or labels.get(LAUNCHER_LABEL) != "1"
            or labels.get(MODE_LABEL) != record.mode
            or labels.get(RUN_LABEL) != record.run_id
        ):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        return record

    def _require_decode_config(self, record):
        image_inspect = self._inspect_loaded_image(record.image_id)
        image_env = require_image_inspect(image_inspect, record.image_id)
        inspect = self.engine.inspect_container(record.container_id, record.mode)
        if inspect.get("Id") != record.container_id:
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        require_container_inspect(
            inspect, record.image_id, record.run_id, image_env, record.mode
        )
        return inspect

    def _active_container_ids(self, mode):
        with self._runs_guard:
            return {
                record.container_id
                for record in self._runs.values()
                if record.mode == mode and record.state != STATE_REMOVED
            }

    def _cleanup_mode(self, mode):
        with self._mode_op_locks[mode]:
            active = self._active_container_ids(mode)
            for container_id in self.engine.list_mode_containers(mode):
                if container_id in active:
                    continue
                self._safe_kill_remove_unregistered(container_id, mode)

    def _kill_run(self, record):
        with record.lock:
            self._require_live_record(record)
            self.engine.kill_container(record.container_id, record.mode)

    def _remove_run(self, record):
        with record.lock:
            running = record.state == STATE_RUNNING
        if running:
            self._kill_until_idle(record)
            if not record.idle.wait(timeout=DECODER_STOP_WAIT_S):
                log_event(
                    "decoder_stop_unconfirmed",
                    run_id=record.run_id,
                    mode=record.mode,
                )
                raise LauncherError(CONTAINER_CONFIG_REJECTED)
        with record.lock:
            if record.state == STATE_REMOVED:
                self._forget_run(record.container_id)
                return
            if record.state == STATE_RUNNING or not record.idle.is_set():
                log_event(
                    "decoder_stop_unconfirmed",
                    run_id=record.run_id,
                    mode=record.mode,
                )
                raise LauncherError(CONTAINER_CONFIG_REJECTED)
            self.engine.remove_container(record.container_id, record.mode)
            record.state = STATE_REMOVED
        self._forget_run(record.container_id)

    def _kill_until_idle(self, record):
        for _attempt in range(DECODER_KILL_ATTEMPTS):
            try:
                self.engine.kill_container(record.container_id, record.mode)
            except LauncherError:
                pass
            if record.idle.wait(timeout=DECODER_STOP_WAIT_S):
                return True
        return False

    def _confirm_thread_stopped(self, record, thread):
        for _attempt in range(DECODER_KILL_ATTEMPTS):
            try:
                self.engine.kill_container(record.container_id, record.mode)
            except LauncherError:
                pass
            thread.join(timeout=DECODER_STOP_WAIT_S)
            if not thread.is_alive():
                return True
        log_event(
            "decoder_stop_unconfirmed", run_id=record.run_id, mode=record.mode
        )
        return False

    def _run_decode(self, conn, record, jsonl, timeout_s):
        result = {}
        with record.lock:
            self._require_live_record(record)
            if record.state != STATE_CREATED:
                raise LauncherError(CONTAINER_CONFIG_REJECTED)
            record.state = STATE_RUNNING
            record.idle.clear()

        def worker():
            try:
                result["value"] = self.engine.run_decode(
                    record.container_id, jsonl, timeout_s, record.mode
                )
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        poller = select.poll()
        poller.register(conn, select.POLLHUP | select.POLLERR | select.POLLNVAL)
        deadline = time.monotonic() + timeout_s + 1
        stop_confirmed = True
        try:
            while thread.is_alive():
                events = poller.poll(100)
                if any(
                    event & (select.POLLHUP | select.POLLERR | select.POLLNVAL)
                    for _fd, event in events
                ):
                    stop_confirmed = self._confirm_thread_stopped(record, thread)
                    raise LauncherError(CONNECTION_LOST)
                if time.monotonic() > deadline:
                    stop_confirmed = self._confirm_thread_stopped(record, thread)
                    raise LauncherError(DECODER_TIMEOUT)
            thread.join()
            if "error" in result:
                raise result["error"]
            returncode, stdout, _stderr = result["value"]
            return {"ok": True, "returncode": returncode}, stdout
        finally:
            if thread.is_alive():
                if stop_confirmed:
                    stop_confirmed = self._confirm_thread_stopped(record, thread)
                if thread.is_alive():
                    log_event(
                        "decoder_stop_unconfirmed",
                        run_id=record.run_id,
                        mode=record.mode,
                    )
            if not thread.is_alive():
                thread.join()
                with record.lock:
                    if record.state == STATE_RUNNING:
                        record.state = STATE_CREATED
                    record.idle.set()

    def _safe_kill_remove(self, record):
        try:
            self._remove_run(record)
        except LauncherError:
            log_event(
                "container_remove_failed", run_id=record.run_id, mode=record.mode
            )

    def _safe_kill_remove_unregistered(self, container_id, mode):
        try:
            self.engine.kill_container(container_id, mode)
        except LauncherError:
            pass
        try:
            self.engine.remove_container(container_id, mode)
        except LauncherError:
            log_event("container_remove_failed", mode=mode)


def serve_helper(engine=None, policies_by_mode=None):
    server = HelperServer(engine or DockerEngine(), policies_by_mode or MODE_POLICIES)
    server.serve_forever()
