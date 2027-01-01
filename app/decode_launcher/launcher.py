"""Host decode launcher. Mode is fixed at process start."""

from __future__ import annotations

import fcntl
import os
import secrets
import select
import socket
import threading
import time

from decode_launcher import ALLOWED_MODES
from decode_launcher.container import require_container_inspect, require_image_inspect
from decode_launcher.docker_engine import require_decode_timeout
from decode_launcher.errors import (
    CONCURRENCY_LIMITED,
    CONNECTION_LOST,
    CONTAINER_CONFIG_REJECTED,
    DECODER_FAILED,
    DECODER_OUTPUT_TOO_LARGE,
    DECODER_TIMEOUT,
    IMAGE_MISSING,
    LAUNCHER_MODE_REJECTED,
    PROTOCOL_INVALID,
    LauncherError,
)
from decode_launcher.helper import HelperClient
from decode_launcher.identity import (
    DEFAULT_LOCK_FILE,
    IdentityPolicy,
    load_mode_image_id,
)
from decode_launcher.peercred import require_peer
from decode_launcher.policy import MODE_POLICIES, ModePolicy, policy_for_mode
from decode_launcher.protocol import (
    MAX_REQUEST_BYTES,
    MAX_STDOUT_BYTES,
    build_response,
    encode_frame,
    inspect_decoder_stdout,
    parse_request,
    read_frame,
)
from decode_launcher.safe_log import configure_logging, log_event
from decode_launcher.sockets import prepare_unix_socket, verify_unix_socket


class Launcher:
    def __init__(
        self,
        mode,
        engine,
        policy=None,
        request_timeout_s=5,
        inspect_timeout_s=5,
        decode_timeout_s=30,
        response_timeout_s=5,
        require_runtime_guard=False,
        lock_file=None,
    ):
        if mode not in ALLOWED_MODES:
            raise LauncherError(LAUNCHER_MODE_REJECTED)
        self.policy = policy or policy_for_mode(mode)
        if not isinstance(self.policy, ModePolicy) or self.policy.mode != mode:
            raise LauncherError(LAUNCHER_MODE_REJECTED)
        self.mode = mode
        self.socket_path = self.policy.launcher_socket
        self.client_uid = self.policy.client_uid
        self.client_gid = self.policy.client_gid
        self.identity_file = self.policy.identity_file
        self.identity_policy = IdentityPolicy(
            owner_uid=self.policy.identity_owner_uid,
            owner_gid=self.policy.identity_owner_gid,
            file_mode=self.policy.identity_mode,
            dir_owner_uid=self.policy.identity_owner_uid,
            dir_owner_gid=self.policy.identity_owner_gid,
            dir_mode=self.policy.identity_dir_mode,
        )
        self.engine = engine
        self.request_timeout_s = request_timeout_s
        self.inspect_timeout_s = inspect_timeout_s
        self.decode_timeout_s = require_decode_timeout(decode_timeout_s)
        self.response_timeout_s = response_timeout_s
        self.require_runtime_guard = require_runtime_guard
        self.lock_file = lock_file or DEFAULT_LOCK_FILE
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._server = None
        self._lock_fd = None

    def serve_forever(self):
        configure_logging()
        if self.require_runtime_guard:
            refuse_privileged_launcher()
            require_process_identity(self.policy)
        self.engine.cleanup_mode(self.mode)
        server = prepare_unix_socket(
            self.socket_path,
            self.policy.launcher_socket_uid,
            self.policy.launcher_socket_gid,
            self.policy.launcher_socket_mode,
            self.policy.launcher_socket_uid,
            self.policy.launcher_socket_gid,
            self.policy.launcher_dir_mode,
        )
        self._server = server
        server.listen(4)
        server.settimeout(0.5)
        try:
            while not self._stop.is_set():
                try:
                    conn, _addr = server.accept()
                except TimeoutError:
                    continue
                try:
                    verify_unix_socket(
                        self.socket_path,
                        self.policy.launcher_socket_uid,
                        self.policy.launcher_socket_gid,
                        self.policy.launcher_socket_mode,
                    )
                except LauncherError:
                    conn.close()
                    continue
                thread = threading.Thread(
                    target=self._serve_conn, args=(conn,), daemon=True
                )
                thread.start()
        finally:
            server.close()
            try:
                os.unlink(self.socket_path)
            except OSError:
                pass

    def stop(self):
        self._stop.set()

    def handle_connection(self, conn):
        self._serve_conn(conn)

    def _serve_conn(self, conn):
        request_id = ""
        jsonl = None
        verified = None
        run_id = None
        container_id = None
        acquired = False
        try:
            require_peer(conn, self.client_uid, self.client_gid)
            if not self._lock.acquire(blocking=False):
                raise LauncherError(CONCURRENCY_LIMITED)
            acquired = True
            if not self._acquire_host_lock():
                raise LauncherError(CONCURRENCY_LIMITED)
            body = read_frame(conn, self.request_timeout_s, MAX_REQUEST_BYTES)
            request_id, jsonl = parse_request(body)
            verified, container_id, run_id, stdout, returncode = self._decode(
                conn, jsonl
            )
            inspect_decoder_stdout(stdout)
            if returncode != 0:
                raise LauncherError(DECODER_FAILED)
            response = build_response(
                request_id,
                "ok",
                "ok",
                verified_image_identity=verified,
                decoder_stdout=stdout,
                decoder_returncode=returncode,
            )
            self._send(conn, response)
            log_event(
                "ok",
                run_id=run_id,
                request_bytes=len(body),
                stdout_bytes=len(stdout),
                mode=self.mode,
            )
        except LauncherError as exc:
            log_event(exc.code, run_id=run_id, mode=self.mode)
            try:
                self._send(
                    conn,
                    build_response(
                        request_id,
                        "error",
                        exc.code,
                        verified_image_identity=verified,
                    ),
                )
            except OSError:
                log_event(CONNECTION_LOST, run_id=run_id, mode=self.mode)
        except OSError:
            log_event(CONNECTION_LOST, run_id=run_id, mode=self.mode)
        finally:
            jsonl = None
            if container_id is not None and run_id is not None:
                self._cleanup_container(container_id, run_id)
            self._release_host_lock()
            if acquired:
                self._lock.release()
            try:
                conn.close()
            except OSError:
                pass

    def _decode(self, conn, jsonl):
        image_id = load_mode_image_id(
            self.mode, self.identity_file, self.identity_policy
        )
        try:
            image_inspect = self.engine.inspect_image(image_id)
        except LauncherError as exc:
            if exc.code == IMAGE_MISSING:
                raise
            raise LauncherError(exc.code) from None
        image_env = require_image_inspect(image_inspect, image_id)
        run_id = secrets.token_hex(8)
        container_id = None
        try:
            container_id = self.engine.create_decode_container(
                image_id, run_id, self.mode
            )
            try:
                inspect = self.engine.inspect_container(
                    container_id, self.mode, run_id
                )
            except LauncherError:
                raise LauncherError(CONTAINER_CONFIG_REJECTED) from None
            require_container_inspect(
                inspect, image_id, run_id, image_env, self.mode
            )
            returncode, stdout, _stderr = self._run_decode(
                conn, container_id, run_id, jsonl
            )
            if not isinstance(stdout, str):
                raise LauncherError(DECODER_FAILED)
            if len(stdout.encode("utf-8")) > MAX_STDOUT_BYTES:
                raise LauncherError(DECODER_OUTPUT_TOO_LARGE)
            return image_id, container_id, run_id, stdout, returncode
        except LauncherError:
            if container_id is not None:
                self._cleanup_container(container_id, run_id)
                container_id = None
            raise
        except Exception:
            if container_id is not None:
                self._cleanup_container(container_id, run_id)
            raise LauncherError(DECODER_FAILED) from None

    def _run_decode(self, conn, container_id, run_id, jsonl):
        result = {}

        def worker():
            try:
                result["value"] = self._engine_run_decode(
                    container_id, jsonl, run_id
                )
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        poller = select.poll()
        poller.register(conn, select.POLLHUP | select.POLLERR | select.POLLNVAL)
        deadline = time.monotonic() + self.decode_timeout_s + 1
        while thread.is_alive():
            events = poller.poll(100)
            if any(
                event & (select.POLLHUP | select.POLLERR | select.POLLNVAL)
                for _fd, event in events
            ):
                self._engine_kill(container_id, run_id)
                thread.join(timeout=1)
                raise LauncherError(CONNECTION_LOST)
            if time.monotonic() > deadline:
                self._engine_kill(container_id, run_id)
                thread.join(timeout=1)
                raise LauncherError(DECODER_TIMEOUT)
        thread.join()
        if "error" in result:
            raise result["error"]
        return result["value"]

    def _engine_run_decode(self, container_id, jsonl, run_id):
        return self.engine.run_decode(
            container_id, jsonl, self.decode_timeout_s, self.mode, run_id
        )

    def _engine_kill(self, container_id, run_id):
        self.engine.kill_container(container_id, self.mode, run_id)

    def _cleanup_container(self, container_id, run_id):
        try:
            self._engine_kill(container_id, run_id)
        except LauncherError:
            pass
        try:
            self.engine.remove_container(container_id, self.mode, run_id)
        except LauncherError:
            log_event("container_remove_failed", run_id=run_id, mode=self.mode)

    def _send(self, conn, body):
        conn.settimeout(self.response_timeout_s)
        conn.sendall(encode_frame(body))

    def _acquire_host_lock(self):
        fd = os.open(self.lock_file, os.O_CREAT | os.O_RDWR, 0o640)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        self._lock_fd = fd
        return True

    def _release_host_lock(self):
        if self._lock_fd is None:
            return
        try:
            fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(self._lock_fd)
            self._lock_fd = None


def refuse_privileged_launcher():
    try:
        import grp

        docker = grp.getgrnam("docker")
        if docker.gr_gid in os.getgroups() or os.getgid() == docker.gr_gid:
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
    except KeyError:
        pass
    if os.access("/var/run/docker.sock", os.R_OK | os.W_OK):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)


def require_process_identity(policy):
    if os.geteuid() != policy.launcher_uid or os.getegid() != policy.launcher_gid:
        raise LauncherError(LAUNCHER_MODE_REJECTED)


def default_engine(mode):
    policy = policy_for_mode(mode)
    return HelperClient(policy.helper_socket, mode)


DEFAULT_SOCKETS = {mode: policy.launcher_socket for mode, policy in MODE_POLICIES.items()}
DEFAULT_IDENTITY = {mode: policy.identity_file for mode, policy in MODE_POLICIES.items()}
