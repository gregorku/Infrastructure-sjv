"""In-memory Engine for isolated launcher tests. Does not use Docker."""

from __future__ import annotations

import threading
import time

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
from decode_launcher.engine import EngineClient
from decode_launcher.errors import (
    CONTAINER_CONFIG_REJECTED,
    DECODER_TIMEOUT,
    IMAGE_MISSING,
    LauncherError,
)

IMAGE_ENV = ["PATH=/usr/bin"]


def valid_image_inspect(image_id):
    return {
        "Id": image_id,
        "Config": {
            "User": "wmbusmeters",
            "Entrypoint": list(EXPECTED_ENTRYPOINT),
            "Cmd": ["--help"],
            "Env": list(IMAGE_ENV),
        },
    }


def valid_container_inspect(image_id, run_id, container_id, mode):
    return {
        "Id": container_id,
        "Image": image_id,
        "Name": f"/{container_name(mode, run_id)}",
        "Config": {
            "User": EXPECTED_CONTAINER_USER,
            "Env": list(IMAGE_ENV),
            "Entrypoint": list(EXPECTED_ENTRYPOINT),
            "Cmd": list(EXPECTED_CMD),
            "OpenStdin": True,
            "Tty": False,
            "Volumes": None,
            "ExposedPorts": None,
            "Labels": {
                LAUNCHER_LABEL: "1",
                MODE_LABEL: mode,
                RUN_LABEL: run_id,
            },
        },
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "CapAdd": None,
            "SecurityOpt": ["no-new-privileges:true"],
            "Privileged": False,
            "PublishAllPorts": False,
            "PortBindings": {},
            "Binds": None,
            "VolumesFrom": None,
            "Mounts": None,
            "Devices": [],
            "DeviceRequests": None,
            "DeviceCgroupRules": None,
            "Tmpfs": None,
            "PidMode": "",
            "IpcMode": "private",
            "UTSMode": "",
            "UsernsMode": "",
            "CgroupnsMode": "private",
            "RestartPolicy": {"Name": "no"},
            "AutoRemove": False,
        },
        "Mounts": [],
        "NetworkSettings": {"Ports": {}},
    }


class FakeEngine(EngineClient):
    def __init__(self, image_id):
        self.image_id = image_id
        self.created = []
        self.removed = []
        self.killed = []
        self.stdin_payloads = []
        self.inspect_container_error = None
        self.inspect_image_error = None
        self.inspect_image_delay_s = 0
        self.container_mutator = None
        self.image_inspect_id = image_id
        self.image_user = "wmbusmeters"
        self.decode_stdout = '{"driver":"sontex868","id":"21771942"}'
        self.decode_returncode = 0
        self.decode_block = None
        self.decode_started = threading.Event()
        self.ignore_kills = 0
        self.kill_unblock_delay_s = 0
        self.create_entered = None
        self.create_release = None
        self.containers = {}
        self._lock = threading.Lock()

    def cleanup_mode(self, mode):
        # Test double of DockerEngine: listing is separate from deletion.
        self.list_mode_containers(mode)

    def list_mode_containers(self, mode):
        return [
            container_id
            for container_id, inspect in self.containers.items()
            if labels_match_mode(inspect, mode)
        ]

    def inspect_image(self, image_id):
        if self.inspect_image_error is not None:
            raise self.inspect_image_error
        if self.inspect_image_delay_s:
            time.sleep(self.inspect_image_delay_s)
        known = {self.image_id, self.image_inspect_id}
        extra = getattr(self, "extra_image_ids", ())
        known.update(extra)
        if image_id not in known:
            raise LauncherError(IMAGE_MISSING)
        inspect_id = (
            self.image_inspect_id if image_id == self.image_id else image_id
        )
        inspect = valid_image_inspect(inspect_id)
        inspect["Id"] = inspect_id
        inspect["Config"]["User"] = self.image_user
        return inspect

    def create_decode_container(self, image_id, run_id, mode):
        with self._lock:
            container_id = f"{len(self.created)+1:064x}"
            self.created.append((image_id, run_id, container_id, mode))
            self.containers[container_id] = valid_container_inspect(
                image_id, run_id, container_id, mode
            )
            if self.container_mutator is not None:
                self.container_mutator(self.containers[container_id])
        if self.create_entered is not None:
            self.create_entered.set()
        if self.create_release is not None:
            self.create_release.wait()
        return container_id

    def inspect_container(self, container_id, mode, run_id=None):
        if self.inspect_container_error is not None:
            raise self.inspect_container_error
        inspect = self.containers.get(container_id)
        if inspect is None or not labels_match_mode(inspect, mode, run_id):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        return inspect

    def run_decode(self, container_id, jsonl, timeout_s, mode, run_id=None):
        self.inspect_container(container_id, mode, run_id)
        self.stdin_payloads.append(jsonl)
        self.decode_started.set()
        if self.decode_block is not None:
            if not self.decode_block.wait(timeout_s):
                raise LauncherError(DECODER_TIMEOUT)
        return self.decode_returncode, self.decode_stdout, b""

    def kill_container(self, container_id, mode, run_id=None):
        inspect = self.containers.get(container_id)
        if inspect is None or not labels_match_mode(inspect, mode, run_id):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        self.killed.append((container_id, mode))
        if len(self.killed) <= self.ignore_kills:
            return
        if self.decode_block is None:
            return
        if self.kill_unblock_delay_s:
            timer = threading.Timer(self.kill_unblock_delay_s, self.decode_block.set)
            timer.daemon = True
            timer.start()
            return
        self.decode_block.set()

    def remove_container(self, container_id, mode, run_id=None):
        inspect = self.containers.get(container_id)
        if inspect is None:
            return
        if not labels_match_mode(inspect, mode, run_id):
            raise LauncherError(CONTAINER_CONFIG_REJECTED)
        self.removed.append((container_id, mode))
        self.containers.pop(container_id, None)
