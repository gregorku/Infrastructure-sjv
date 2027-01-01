"""Docker Engine client used only by the root helper.

The helper talks to the Engine Unix socket. It does not invoke the docker
CLI and it does not accept image tags, mounts, networks or extra command
options from the launcher.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import threading
from urllib.parse import quote

from decode_launcher import ALLOWED_MODES
from decode_launcher.container import (
    EXPECTED_CMD,
    EXPECTED_CONTAINER_USER,
    EXPECTED_ENTRYPOINT,
    LAUNCHER_LABEL,
    MODE_LABEL,
    RUN_LABEL,
    container_name,
    labels_match_mode,
)
from decode_launcher.errors import (
    CONTAINER_CONFIG_REJECTED,
    DECODER_FAILED,
    DECODER_OUTPUT_TOO_LARGE,
    DECODER_TIMEOUT,
    DOCKER_UNAVAILABLE,
    IMAGE_MISSING,
    LauncherError,
)
from decode_launcher.identity import is_image_id
from decode_launcher.protocol import MAX_STDERR_BYTES, MAX_STDOUT_BYTES

DOCKER_SOCK = "/var/run/docker.sock"
_CONTAINER_ID = re.compile(r"^[0-9a-f]{12,64}$")
_RUN_ID = re.compile(r"^[0-9a-f]{16}$")
_IMAGE_INSPECT = re.compile(r"^/images/sha256:[0-9a-f]{64}/json$")
_CONTAINER_INSPECT = re.compile(r"^/containers/[0-9a-f]{12,64}/json$")
_CONTAINER_ATTACH = re.compile(
    r"^/containers/[0-9a-f]{12,64}/attach\?stream=1&stdin=1&stdout=1&stderr=1$"
)
_CONTAINER_START = re.compile(r"^/containers/[0-9a-f]{12,64}/start$")
_CONTAINER_WAIT = re.compile(r"^/containers/[0-9a-f]{12,64}/wait$")
_CONTAINER_KILL = re.compile(r"^/containers/[0-9a-f]{12,64}/kill$")
_CONTAINER_DELETE = re.compile(r"^/containers/[0-9a-f]{12,64}\?force=1$")
_CONTAINER_CREATE = re.compile(
    r"^/containers/create\?name=sjv-decode-(?:production|offline-validation)-[0-9a-f]{16}$"
)
_LIST_MODE_CONTAINERS = re.compile(r"^/containers/json\?all=1&filters=.+$")
MIN_DECODE_TIMEOUT_S = 1
MAX_DECODE_TIMEOUT_S = 30


def require_allowed_engine_request(method, path):
    """Refuse any Engine call outside the closed decode allowlist."""
    if not isinstance(method, str) or not isinstance(path, str):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if method == "GET" and _IMAGE_INSPECT.fullmatch(path):
        return
    if method == "GET" and _CONTAINER_INSPECT.fullmatch(path):
        return
    if method == "GET" and _list_filters_are_mode_scoped(path):
        return
    if method == "POST" and _CONTAINER_CREATE.fullmatch(path):
        return
    if method == "POST" and _CONTAINER_ATTACH.fullmatch(path):
        return
    if method == "POST" and _CONTAINER_START.fullmatch(path):
        return
    if method == "POST" and _CONTAINER_WAIT.fullmatch(path):
        return
    if method == "POST" and _CONTAINER_KILL.fullmatch(path):
        return
    if method == "DELETE" and _CONTAINER_DELETE.fullmatch(path):
        return
    raise LauncherError(CONTAINER_CONFIG_REJECTED)


def _list_filters_are_mode_scoped(path):
    if not _LIST_MODE_CONTAINERS.fullmatch(path):
        return False
    from urllib.parse import parse_qs, urlparse

    query = parse_qs(urlparse("http://localhost" + path).query, strict_parsing=True)
    if set(query) != {"all", "filters"} or query["all"] != ["1"]:
        return False
    try:
        filters = json.loads(query["filters"][0])
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        return False
    if not isinstance(filters, dict) or set(filters) != {"label"}:
        return False
    labels = filters.get("label")
    if not isinstance(labels, list) or len(labels) != 2:
        return False
    if labels[0] != f"{LAUNCHER_LABEL}=1":
        return False
    if labels[1] not in {f"{MODE_LABEL}={mode}" for mode in ALLOWED_MODES}:
        return False
    return True


def require_decode_timeout(timeout_s):
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, int):
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    if timeout_s < MIN_DECODE_TIMEOUT_S or timeout_s > MAX_DECODE_TIMEOUT_S:
        raise LauncherError(CONTAINER_CONFIG_REJECTED)
    return timeout_s


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.unix_path = path

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.unix_path)
        self.sock = sock


class DockerEngine:
    def __init__(self, sock_path=DOCKER_SOCK, timeout_s=5):
        self.sock_path = sock_path
        self.timeout_s = timeout_s
        self._locks = {}
        self._locks_guard = threading.Lock()

    def cleanup_mode(self, mode):
        # Active vs orphaned runs are decided by the helper registry.
        # This method must not delete containers by mode label alone.
        self._require_mode(mode)

    def list_mode_containers(self, mode):
        self._require_mode(mode)
        filters = quote(
            json.dumps(
                {"label": [f"{LAUNCHER_LABEL}=1", f"{MODE_LABEL}={mode}"]},
                separators=(",", ":"),
            ),
            safe="",
        )
        payload = self._json("GET", f"/containers/json?all=1&filters={filters}")
        if not isinstance(payload, list):
            raise LauncherError(DOCKER_UNAVAILABLE)
        container_ids = []
        for item in payload:
            container_id = item.get("Id") if isinstance(item, dict) else None
            if isinstance(container_id, str) and _CONTAINER_ID.fullmatch(container_id):
                container_ids.append(container_id)
        return container_ids

    def inspect_image(self, image_id):
        self._require_image_id(image_id)
        return self._json("GET", f"/images/{quote(image_id, safe=':')}/json")

    def create_decode_container(self, image_id, run_id, mode):
        self._require_image_id(image_id)
        self._require_run_id(run_id)
        self._require_mode(mode)
        name = container_name(mode, run_id)
        body = {
            "Image": image_id,
            "User": EXPECTED_CONTAINER_USER,
            "Entrypoint": list(EXPECTED_ENTRYPOINT),
            "Cmd": list(EXPECTED_CMD),
            "OpenStdin": True,
            "StdinOnce": True,
            "AttachStdin": True,
            "AttachStdout": True,
            "AttachStderr": True,
            "NetworkDisabled": True,
            "Labels": {
                LAUNCHER_LABEL: "1",
                MODE_LABEL: mode,
                RUN_LABEL: run_id,
            },
            "HostConfig": {
                "NetworkMode": "none",
                "ReadonlyRootfs": True,
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
                "Privileged": False,
                "PublishAllPorts": False,
                "PortBindings": {},
                "Binds": [],
                "RestartPolicy": {"Name": "no"},
                "AutoRemove": False,
            },
        }
        created = self._json("POST", f"/containers/create?name={quote(name)}", body)
        container_id = created.get("Id") if isinstance(created, dict) else None
        if not isinstance(container_id, str) or not _CONTAINER_ID.fullmatch(container_id):
            raise LauncherError(DOCKER_UNAVAILABLE)
        return container_id

    def inspect_container(self, container_id, mode):
        inspect = self._inspect_owned(container_id, mode)
        return inspect

    def run_decode(self, container_id, jsonl, timeout_s, mode):
        timeout_s = require_decode_timeout(timeout_s)
        with self._container_lock(container_id):
            self._inspect_owned(container_id, mode)
            if not isinstance(jsonl, str) or jsonl == "":
                raise LauncherError(DECODER_FAILED)
            attach = self._attach(container_id, timeout_s)
            try:
                self._json("POST", f"/containers/{container_id}/start")
                payload = jsonl.encode("ascii")
                if not payload.endswith(b"\n"):
                    payload += b"\n"
                attach.sendall(payload)
                attach.shutdown(socket.SHUT_WR)
                stdout, stderr = _read_docker_stream(attach, timeout_s)
            except TimeoutError:
                self._kill_owned(container_id, mode)
                raise LauncherError(DECODER_TIMEOUT) from None
            except OSError:
                self._kill_owned(container_id, mode)
                raise LauncherError(DECODER_FAILED) from None
            finally:
                try:
                    attach.close()
                except OSError:
                    pass
            if len(stdout) > MAX_STDOUT_BYTES:
                raise LauncherError(DECODER_OUTPUT_TOO_LARGE)
            if len(stderr) > MAX_STDERR_BYTES:
                stderr = stderr[:MAX_STDERR_BYTES]
            wait = self._json("POST", f"/containers/{container_id}/wait")
            returncode = wait.get("StatusCode") if isinstance(wait, dict) else None
            if not isinstance(returncode, int):
                raise LauncherError(DECODER_FAILED)
            return returncode, stdout.decode("utf-8", errors="replace"), stderr

    def kill_container(self, container_id, mode):
        try:
            self._inspect_owned(container_id, mode)
        except LauncherError:
            return
        self._kill_owned(container_id, mode)

    def remove_container(self, container_id, mode):
        try:
            self._inspect_owned(container_id, mode)
        except LauncherError as exc:
            if exc.code == IMAGE_MISSING:
                return
            raise
        self._kill_owned(container_id, mode)
        self._request("DELETE", f"/containers/{container_id}?force=1")

    def _kill_owned(self, container_id, mode):
        try:
            self._inspect_owned(container_id, mode)
        except LauncherError:
            return
        try:
            self._request("POST", f"/containers/{container_id}/kill")
        except LauncherError:
            return

    def _inspect_owned(self, container_id, mode):
        self._require_container_id(container_id)
        self._require_mode(mode)
        inspect = self._json("GET", f"/containers/{container_id}/json")
        if not labels_match_mode(inspect, mode):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        return inspect

    def _container_lock(self, container_id):
        with self._locks_guard:
            lock = self._locks.get(container_id)
            if lock is None:
                lock = threading.RLock()
                self._locks[container_id] = lock
            return lock

    def _attach(self, container_id, timeout_s):
        path = f"/containers/{container_id}/attach?stream=1&stdin=1&stdout=1&stderr=1"
        require_allowed_engine_request("POST", path)
        conn = UnixHTTPConnection(self.sock_path, timeout_s)
        try:
            conn.request("POST", path)
            response = conn.getresponse()
            if response.status not in (101, 200):
                raise LauncherError(DOCKER_UNAVAILABLE)
            sock = conn.sock
            conn.sock = None
            return sock
        except OSError:
            raise LauncherError(DOCKER_UNAVAILABLE) from None
        finally:
            conn.close()

    def _json(self, method, path, body=None):
        status, raw = self._request(method, path, body)
        if status == 404:
            raise LauncherError(IMAGE_MISSING)
        if status >= 400:
            raise LauncherError(DOCKER_UNAVAILABLE)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise LauncherError(DOCKER_UNAVAILABLE) from None

    def _request(self, method, path, body=None):
        require_allowed_engine_request(method, path)
        conn = UnixHTTPConnection(self.sock_path, self.timeout_s)
        encoded = None
        headers = {}
        if body is not None:
            encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=encoded, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, raw
        except OSError:
            raise LauncherError(DOCKER_UNAVAILABLE) from None
        finally:
            conn.close()

    def _require_image_id(self, image_id):
        if not is_image_id(image_id):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)

    def _require_run_id(self, run_id):
        if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)

    def _require_container_id(self, container_id):
        if not isinstance(container_id, str) or not _CONTAINER_ID.fullmatch(container_id):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)

    def _require_mode(self, mode):
        if mode not in ALLOWED_MODES:
            raise LauncherError(CONTAINER_CONFIG_REJECTED)


def _read_docker_stream(sock, timeout_s):
    sock.settimeout(timeout_s)
    stdout = bytearray()
    stderr = bytearray()
    while True:
        header = _recv_exact(sock, 8)
        if header is None:
            break
        stream_type = header[0]
        size = int.from_bytes(header[4:8], "big")
        chunk = _recv_exact(sock, size)
        if chunk is None:
            break
        if stream_type == 1:
            stdout.extend(chunk)
            if len(stdout) > MAX_STDOUT_BYTES:
                raise LauncherError(DECODER_OUTPUT_TOO_LARGE)
        elif stream_type == 2:
            if len(stderr) < MAX_STDERR_BYTES:
                stderr.extend(chunk[: MAX_STDERR_BYTES - len(stderr)])
    return bytes(stdout), bytes(stderr)


def _recv_exact(sock, size):
    chunks = []
    remaining = size
    while remaining:
        try:
            chunk = sock.recv(remaining)
        except TimeoutError:
            raise
        if not chunk:
            if remaining == size:
                return None
            raise LauncherError(DECODER_FAILED)
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)
