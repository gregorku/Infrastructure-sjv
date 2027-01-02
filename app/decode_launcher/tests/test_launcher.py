"""Isolated decode-launcher checks. No Docker, no production AES keys."""

from __future__ import annotations

import errno
import fcntl
import io
import json
import logging
import os
import pathlib
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from decode_launcher import MODE_OFFLINE, MODE_PRODUCTION, PROTOCOL
from decode_launcher.container import require_container_inspect
from decode_launcher.docker_engine import require_allowed_engine_request, require_decode_timeout
from decode_launcher.errors import LauncherError
from decode_launcher.helper import HELPER_OPS, HelperClient, HelperServer
from decode_launcher.identity import DEFAULT_LOCK_FILE, IdentityPolicy, read_image_id
from decode_launcher.launcher import Launcher
from decode_launcher.policy import ModePolicy
from decode_launcher.protocol import encode_frame, inspect_decoder_stdout, read_frame
from decode_launcher.safe_log import LOGGER
from decode_launcher.sockets import (
    _open_prepare_lock,
    prepare_unix_socket,
    require_safe_directory,
    verify_unix_socket,
)
from decode_launcher.tests.fake_engine import FakeEngine, valid_container_inspect

PIN_ID = "sha256:" + ("a" * 64)
CANDIDATE_ID = "sha256:" + ("b" * 64)
OTHER_ID = "sha256:" + ("c" * 64)
TEST_KEY = "534A564D455445524B45593132333435"
TEST_TELEGRAM = "1244AE0C7856341201078C"
JSONL = json.dumps(
    {
        "_": "decode",
        "telegram": TEST_TELEGRAM,
        "key": TEST_KEY,
        "driver": "sontex868",
        "format": "wmbus",
    },
    separators=(",", ":"),
)
RUN_ID = "0123456789abcdef"
OTHER_RUN_ID = "fedcba9876543210"
CONTAINER_ID = "d" * 64


def prepare_test_lock_file(path):
    lock_path = pathlib.Path(path)
    if not lock_path.exists():
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o660)
        os.close(fd)
    os.chmod(lock_path, 0o660)


def write_identity(path, image_id, mode=0o640):
    path.write_text(f"{image_id}\n", encoding="ascii")
    os.chmod(path, mode)


def test_identity_policy():
    return IdentityPolicy(
        owner_uid=os.getuid(),
        owner_gid=os.getgid(),
        file_mode=0o640,
        dir_owner_uid=os.getuid(),
        dir_owner_gid=os.getgid(),
        dir_mode=0o750,
    )


def test_mode_policy(mode, identity_file, launcher_socket, helper_socket, **overrides):
    uid = os.getuid()
    gid = os.getgid()
    policy = ModePolicy(
        mode=mode,
        launcher_uid=uid,
        launcher_gid=gid,
        client_uid=uid,
        client_gid=gid,
        identity_file=str(identity_file),
        identity_owner_uid=uid,
        identity_owner_gid=gid,
        identity_mode=0o640,
        identity_dir_mode=0o750,
        launcher_socket=str(launcher_socket),
        launcher_socket_uid=uid,
        launcher_socket_gid=gid,
        launcher_socket_mode=0o660,
        launcher_dir_mode=0o750,
        helper_socket=str(helper_socket),
        helper_uid=uid,
        helper_gid=gid,
        helper_socket_uid=uid,
        helper_socket_gid=gid,
        helper_socket_mode=0o660,
        helper_dir_uid=uid,
        helper_dir_gid=gid,
        helper_dir_mode=0o750,
    )
    if overrides:
        policy = replace(policy, **overrides)
    return policy


class LauncherHarness:
    def __init__(
        self,
        mode,
        identity_file,
        engine,
        lock_file=None,
        lock_dir=None,
        **policy_overrides,
    ):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(os.path.realpath(self.temp.name))
        self.dir.chmod(0o750)
        self.socket_path = str(self.dir / "launcher.sock")
        self.engine = engine
        if lock_dir is None:
            self.lock_dir = self.dir / "decode-lock"
            self.lock_dir.mkdir()
            os.chmod(self.lock_dir, 0o750)
        else:
            self.lock_dir = pathlib.Path(lock_dir)
        self.lock_file = lock_file or str(self.lock_dir / "concurrency.lock")
        prepare_test_lock_file(self.lock_file)
        self.policy = test_mode_policy(
            mode,
            identity_file,
            self.socket_path,
            str(self.dir / "helper.sock"),
            **policy_overrides,
        )
        self.launcher = Launcher(
            mode=mode,
            engine=engine,
            policy=self.policy,
            decode_timeout_s=1,
            require_runtime_guard=False,
            lock_file=self.lock_file,
            lock_dir_uid=os.getuid(),
            lock_dir_gid=os.getgid(),
            lock_dir_mode=0o750,
            lock_owner_uid=os.getuid(),
        )
        self.thread = threading.Thread(target=self.launcher.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        deadline = time.time() + 2
        while time.time() < deadline:
            if os.path.exists(self.socket_path):
                return
            time.sleep(0.01)
        raise RuntimeError("launcher socket did not appear")

    def close(self):
        self.launcher.stop()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, payload, timeout=2):
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(timeout)
        conn.connect(self.socket_path)
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        conn.sendall(encode_frame(body))
        conn.shutdown(socket.SHUT_WR)
        raw = read_frame(conn, timeout, 65536, reject_extra=False)
        conn.close()
        return json.loads(raw.decode("utf-8"))


class DecodeLauncherTests(unittest.TestCase):
    def setUp(self):
        self.workdir = tempfile.TemporaryDirectory()
        self.work = pathlib.Path(os.path.realpath(self.workdir.name))
        self.work.chmod(0o750)
        self.pin = self.work / "pin"
        self.candidate = self.work / "candidate"
        write_identity(self.pin, PIN_ID)
        write_identity(self.candidate, CANDIDATE_ID)
        self.harness = None
        self.extra_launchers = []
        self.helper = None
        self.log_stream = io.StringIO()
        self.handler = logging.StreamHandler(self.log_stream)
        LOGGER.addHandler(self.handler)
        LOGGER.setLevel(logging.INFO)

    def tearDown(self):
        if self.harness is not None:
            self.harness.close()
        for launcher in self.extra_launchers:
            launcher.close()
        if self.helper is not None:
            self.helper["server"].stop()
            self.helper["thread"].join(timeout=2)
            self.helper["temp"].cleanup()
        LOGGER.removeHandler(self.handler)
        self.workdir.cleanup()

    def start(self, mode, identity, engine, lock_file=None, lock_dir=None, **policy_overrides):
        self.harness = LauncherHarness(
            mode,
            identity,
            engine,
            lock_file=lock_file,
            lock_dir=lock_dir,
            **policy_overrides,
        )
        self.harness.start()
        return self.harness

    def valid_payload(self, **extra):
        payload = {
            "protocol": PROTOCOL,
            "request_id": "req-1",
            "jsonl": JSONL,
        }
        payload.update(extra)
        return payload

    def start_helper(self, engine, **overrides):
        temp = tempfile.TemporaryDirectory()
        helper_dir = pathlib.Path(os.path.realpath(temp.name))
        helper_dir.chmod(0o750)
        production_socket = str(helper_dir / "production.sock")
        offline_socket = str(helper_dir / "offline.sock")
        production = test_mode_policy(
            MODE_PRODUCTION, self.pin, str(helper_dir / "unused-prod.sock"), production_socket
        )
        offline = test_mode_policy(
            MODE_OFFLINE,
            self.candidate,
            str(helper_dir / "unused-off.sock"),
            offline_socket,
            launcher_uid=os.getuid() + 1,
        )
        if "production" in overrides:
            production = replace(production, **overrides["production"])
        if "offline" in overrides:
            offline = replace(offline, **overrides["offline"])
        if production.launcher_uid == offline.launcher_uid:
            offline = replace(offline, launcher_uid=production.launcher_uid + 1)
        engine.extra_image_ids = (PIN_ID, CANDIDATE_ID, OTHER_ID)
        server = HelperServer(
            engine,
            {
                MODE_PRODUCTION: production,
                MODE_OFFLINE: offline,
            },
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        deadline = time.time() + 2
        while time.time() < deadline:
            if os.path.exists(production_socket) and os.path.exists(offline_socket):
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("helper sockets did not appear")
        self.helper = {
            "server": server,
            "thread": thread,
            "temp": temp,
            "production_socket": production_socket,
            "offline_socket": offline_socket,
            "production": production,
            "offline": offline,
        }
        return self.helper

    def helper_client(self, helper, mode=MODE_PRODUCTION, timeout_s=None):
        policy = helper["production"] if mode == MODE_PRODUCTION else helper["offline"]
        kwargs = {"policy": policy}
        if timeout_s is not None:
            kwargs["timeout_s"] = timeout_s
        socket_path = (
            helper["production_socket"]
            if mode == MODE_PRODUCTION
            else helper["offline_socket"]
        )
        return HelperClient(socket_path, mode, **kwargs)

    def helper_raw_request(self, helper, payload, jsonl=None, mode=MODE_PRODUCTION):
        socket_path = (
            helper["production_socket"]
            if mode == MODE_PRODUCTION
            else helper["offline_socket"]
        )
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(2)
        conn.connect(socket_path)
        try:
            conn.sendall(encode_frame(json.dumps(payload, separators=(",", ":"))))
            if jsonl is not None:
                conn.sendall(encode_frame(jsonl.encode("ascii")))
            raw = read_frame(conn, 2, 65536, reject_extra=False)
            return json.loads(raw.decode("utf-8"))
        finally:
            conn.close()

    def test_unauthorized_client_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(
            MODE_PRODUCTION, self.pin, engine, client_uid=os.getuid() + 1
        )
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "client_unauthorized")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_unknown_protocol_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload(protocol="sjv-decode/0"))
        self.assertEqual(response["code"], "protocol_unsupported")
        self.assertEqual(engine.created, [])

    def test_request_cannot_choose_image_id_or_mode(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload(image_id=CANDIDATE_ID))
        self.assertEqual(response["code"], "protocol_invalid")
        response = harness.request(self.valid_payload(mode=MODE_OFFLINE))
        self.assertEqual(response["code"], "protocol_invalid")
        self.assertEqual(engine.created, [])

    def test_production_refuses_missing_pin_and_does_not_use_candidate(self):
        missing_pin = self.work / "missing-pin"
        engine = FakeEngine(CANDIDATE_ID)
        harness = self.start(MODE_PRODUCTION, missing_pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "image_identity_unapproved")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_offline_refuses_missing_candidate_and_does_not_use_pin(self):
        missing_candidate = self.work / "missing-candidate"
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_OFFLINE, missing_candidate, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "candidate_identity_missing")
        self.assertEqual(engine.created, [])

    def test_modes_use_only_their_own_identity(self):
        production_engine = FakeEngine(PIN_ID)
        production = self.start(MODE_PRODUCTION, self.pin, production_engine)
        response = production.request(self.valid_payload())
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["verified_image_identity"], PIN_ID)
        self.assertEqual(production_engine.created[0][0], PIN_ID)
        production.close()
        self.harness = None

        offline_engine = FakeEngine(CANDIDATE_ID)
        offline = self.start(MODE_OFFLINE, self.candidate, offline_engine)
        response = offline.request(self.valid_payload())
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["verified_image_identity"], CANDIDATE_ID)
        self.assertEqual(offline_engine.created[0][0], CANDIDATE_ID)

    def test_production_create_uses_pin_even_when_candidate_exists(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["verified_image_identity"], PIN_ID)
        self.assertEqual(engine.created[0][0], PIN_ID)
        self.assertNotEqual(engine.created[0][0], CANDIDATE_ID)

    def test_image_id_mismatch_is_rejected_before_stdin(self):
        engine = FakeEngine(PIN_ID)
        engine.image_inspect_id = OTHER_ID
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "image_identity_mismatch")
        self.assertEqual(engine.stdin_payloads, [])

    def test_container_config_mismatch_is_rejected_before_stdin(self):
        engine = FakeEngine(PIN_ID)

        def mutate(inspect):
            inspect["HostConfig"]["NetworkMode"] = "bridge"

        engine.container_mutator = mutate
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.stdin_payloads, [])
        self.assertTrue(engine.removed)

    def test_inspect_failure_happens_before_stdin(self):
        engine = FakeEngine(PIN_ID)
        engine.inspect_container_error = LauncherError("docker_unavailable")
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.stdin_payloads, [])
        self.assertTrue(engine.removed)

    def test_container_is_removed_after_success_and_error(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["status"], "ok")
        self.assertEqual(len(engine.removed), 1)

        engine.decode_returncode = 1
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "decoder_failed")
        self.assertEqual(len(engine.removed), 2)

    def test_timeout_kills_and_removes_container(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload(), timeout=3)
        self.assertEqual(response["code"], "decoder_timeout")
        self.assertTrue(engine.killed)
        self.assertTrue(engine.removed)

    def test_client_interrupt_removes_container(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(2)
        conn.connect(harness.socket_path)
        body = json.dumps(self.valid_payload(), separators=(",", ":")).encode("utf-8")
        conn.sendall(encode_frame(body))
        self.assertTrue(engine.decode_started.wait(2))
        conn.close()
        deadline = time.time() + 2
        while time.time() < deadline and not engine.removed:
            time.sleep(0.01)
        self.assertTrue(engine.removed)

    def test_jsonl_does_not_appear_in_logs(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["status"], "ok")
        logs = self.log_stream.getvalue()
        self.assertNotIn(TEST_KEY, logs)
        self.assertNotIn(TEST_TELEGRAM, logs)
        self.assertNotIn(JSONL, logs)
        self.assertNotIn("jsonl", logs.lower())

    def test_invalid_decoder_output_is_controlled_error(self):
        with self.assertRaises(LauncherError) as raised:
            inspect_decoder_stdout("not-json")
        self.assertEqual(raised.exception.code, "invalid_decoder_output")
        engine = FakeEngine(PIN_ID)
        engine.decode_stdout = "not-json"
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "invalid_decoder_output")
        self.assertNotEqual(response.get("status"), "ok")

    def test_identity_owner_group_mode_and_content_are_checked(self):
        policy = test_identity_policy()
        self.assertEqual(read_image_id(str(self.pin), "bad", policy), PIN_ID)
        os.chmod(self.pin, 0o644)
        with self.assertRaises(LauncherError):
            read_image_id(str(self.pin), "bad", policy)
        write_identity(self.pin, PIN_ID)
        wrong_owner = IdentityPolicy(
            owner_uid=os.getuid() + 1,
            owner_gid=os.getgid(),
            file_mode=0o640,
            dir_owner_uid=os.getuid(),
            dir_owner_gid=os.getgid(),
            dir_mode=0o750,
        )
        with self.assertRaises(LauncherError):
            read_image_id(str(self.pin), "bad", wrong_owner)
        wrong_group = IdentityPolicy(
            owner_uid=os.getuid(),
            owner_gid=os.getgid() + 1,
            file_mode=0o640,
            dir_owner_uid=os.getuid(),
            dir_owner_gid=os.getgid(),
            dir_mode=0o750,
        )
        with self.assertRaises(LauncherError):
            read_image_id(str(self.pin), "bad", wrong_group)
        self.pin.write_text(f"{PIN_ID}\nextra\n", encoding="ascii")
        os.chmod(self.pin, 0o640)
        with self.assertRaises(LauncherError):
            read_image_id(str(self.pin), "bad", policy)
        target = self.work / "pin-target"
        write_identity(target, PIN_ID)
        link = self.work / "pin-link"
        link.symlink_to(target)
        with self.assertRaises(LauncherError):
            read_image_id(str(link), "bad", policy)
        self.assertTrue(stat.S_ISLNK(os.lstat(link).st_mode))

    def test_invalid_timeouts_are_rejected(self):
        for value in (0, -1, 31, 1.5, "30", True, None):
            with self.assertRaises(LauncherError):
                require_decode_timeout(value)
        self.assertEqual(require_decode_timeout(30), 30)

    def test_container_security_settings_are_required(self):
        inspect = valid_container_inspect(PIN_ID, RUN_ID, CONTAINER_ID, MODE_PRODUCTION)
        require_container_inspect(
            inspect, PIN_ID, RUN_ID, ["PATH=/usr/bin"], MODE_PRODUCTION
        )
        mutations = (
            lambda item: item.__setitem__("Image", OTHER_ID),
            lambda item: item["HostConfig"].__setitem__("NetworkMode", "bridge"),
            lambda item: item["HostConfig"].__setitem__("ReadonlyRootfs", False),
            lambda item: item["HostConfig"].__setitem__("CapDrop", []),
            lambda item: item["HostConfig"].__setitem__("SecurityOpt", []),
            lambda item: item["HostConfig"].__setitem__("Binds", ["/tmp:/tmp"]),
            lambda item: item["HostConfig"].__setitem__("VolumesFrom", ["other"]),
            lambda item: item["HostConfig"].__setitem__(
                "Devices", [{"PathOnHost": "/dev/null"}]
            ),
            lambda item: item["HostConfig"].__setitem__(
                "DeviceRequests", [{"Count": 1}]
            ),
            lambda item: item["HostConfig"].__setitem__("PortBindings", {"1/tcp": []}),
            lambda item: item["HostConfig"].__setitem__(
                "Binds", ["/var/run/docker.sock:/var/run/docker.sock"]
            ),
            lambda item: item["HostConfig"].__setitem__("Privileged", True),
            lambda item: item["HostConfig"].__setitem__("CapAdd", ["NET_ADMIN"]),
            lambda item: item["HostConfig"].__setitem__("PidMode", "host"),
            lambda item: item["HostConfig"].__setitem__("IpcMode", "host"),
            lambda item: item["HostConfig"].__setitem__("UnexpectedSecureFlag", True),
            lambda item: item["Config"].__setitem__("User", ""),
            lambda item: item["Config"].__setitem__("User", "root"),
        )
        for mutate in mutations:
            broken = valid_container_inspect(
                PIN_ID, RUN_ID, CONTAINER_ID, MODE_PRODUCTION
            )
            mutate(broken)
            with self.assertRaises(LauncherError):
                require_container_inspect(
                    broken, PIN_ID, RUN_ID, ["PATH=/usr/bin"], MODE_PRODUCTION
                )

    def test_helper_accepts_kill_during_decode(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        result = {}

        def decode():
            try:
                result["value"] = client.run_decode(
                    container_id, JSONL, 5, MODE_PRODUCTION, RUN_ID
                )
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        client.kill_container(container_id, MODE_PRODUCTION, RUN_ID)
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(engine.killed)

    def test_helper_separates_production_and_offline_uids(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(
            engine,
            production={"launcher_uid": os.getuid() + 7},
            offline={"launcher_uid": os.getuid()},
        )
        production = self.helper_client(helper)
        with self.assertRaises(LauncherError) as raised:
            production.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "client_unauthorized")
        offline = self.helper_client(helper, MODE_OFFLINE)
        inspect = offline.inspect_image(CANDIDATE_ID)
        self.assertEqual(inspect["Id"], CANDIDATE_ID)

    def test_helper_refuses_removing_the_other_mode_container(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        container_id = engine.create_decode_container(PIN_ID, RUN_ID, MODE_OFFLINE)
        production = self.helper_client(helper)
        with self.assertRaises(LauncherError):
            production.remove_container(container_id, MODE_PRODUCTION, RUN_ID)
        with self.assertRaises(LauncherError):
            engine.remove_container(container_id, MODE_PRODUCTION)
        self.assertIn(container_id, engine.containers)

    def test_mode_cleanup_does_not_remove_the_other_mode(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        production_id = engine.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        offline_id = engine.create_decode_container(
            PIN_ID, OTHER_RUN_ID, MODE_OFFLINE
        )
        client = self.helper_client(helper)
        client.cleanup_mode(MODE_PRODUCTION)
        self.assertNotIn(production_id, engine.containers)
        self.assertIn(offline_id, engine.containers)

    def test_helper_cleanup_mode_returns_ok_without_run_record(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        response = self.helper_raw_request(helper, {"op": "cleanup_mode"})
        self.assertEqual(response, {"ok": True})
        self.assertEqual(engine.created, [])

    def test_helper_inspect_and_create_do_not_require_existing_run(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        inspect = client.inspect_image(PIN_ID)
        self.assertEqual(inspect["Id"], PIN_ID)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        self.assertIn(container_id, engine.containers)
        self.assertEqual(engine.created, [PIN_ID])

    def test_helper_container_ops_require_existing_run_record(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = engine.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        with self.assertRaises(LauncherError) as raised:
            client.kill_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        with self.assertRaises(LauncherError) as raised:
            client.remove_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertIn(container_id, engine.containers)
        self.assertEqual(engine.killed, [])
        self.assertEqual(engine.removed, [])

    def test_helper_invalid_request_is_safely_rejected(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        response = self.helper_raw_request(
            helper, {"op": "cleanup_mode", "container_id": CONTAINER_ID}
        )
        self.assertEqual(response, {"ok": False, "code": "protocol_invalid"})
        response = self.helper_raw_request(helper, {"op": "inspect_image"})
        self.assertEqual(response, {"ok": False, "code": "protocol_invalid"})
        self.assertEqual(engine.created, [])
        self.assertNotIn(JSONL, self.log_stream.getvalue())
        self.assertNotIn(TEST_KEY, self.log_stream.getvalue())

    def test_launcher_start_cleans_only_its_own_mode(self):
        engine = FakeEngine(PIN_ID)
        leftover = engine.create_decode_container(
            PIN_ID, "aaaaaaaaaaaaaaaa", MODE_OFFLINE
        )
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["status"], "ok")
        self.assertIn(leftover, engine.containers)

    def test_helper_rejects_foreign_image_id_from_launcher(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(OTHER_ID)
        self.assertEqual(raised.exception.code, "image_identity_mismatch")
        with self.assertRaises(LauncherError) as raised:
            client.create_decode_container(OTHER_ID, RUN_ID, MODE_PRODUCTION)
        self.assertEqual(raised.exception.code, "image_identity_mismatch")
        self.assertEqual(engine.created, [])

    def test_production_helper_refuses_offline_candidate_evidence(self):
        engine = FakeEngine(CANDIDATE_ID)
        candidate = self.work / "wmbusmeters-candidate-image"
        write_identity(candidate, CANDIDATE_ID)
        helper = self.start_helper(
            engine, production={"identity_file": str(candidate)}
        )
        client = self.helper_client(helper)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(CANDIDATE_ID)
        self.assertEqual(raised.exception.code, "image_identity_unapproved")
        self.assertEqual(engine.created, [])

    def test_offline_helper_refuses_production_pin_evidence(self):
        engine = FakeEngine(PIN_ID)
        pin = self.work / "wmbusmeters-approved-image"
        write_identity(pin, PIN_ID)
        helper = self.start_helper(
            engine,
            production={"launcher_uid": os.getuid() + 1},
            offline={"launcher_uid": os.getuid(), "identity_file": str(pin)},
        )
        client = self.helper_client(helper, MODE_OFFLINE)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "candidate_identity_missing")
        self.assertEqual(engine.created, [])

    def test_helper_fail_closed_when_identity_changes_between_operations(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        write_identity(self.pin, OTHER_ID)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "image_identity_mismatch")
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "image_identity_mismatch")

    def test_helper_rejects_foreign_run_id(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(container_id, MODE_PRODUCTION, OTHER_RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        with self.assertRaises(LauncherError) as raised:
            client.kill_container(container_id, MODE_PRODUCTION, OTHER_RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertIn(container_id, engine.containers)

    def test_helper_rejects_foreign_container_id(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(CONTAINER_ID, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        with self.assertRaises(LauncherError) as raised:
            client.remove_container(CONTAINER_ID, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")

    def test_helper_rejects_altered_container_labels(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        engine.containers[container_id]["Config"]["Labels"]["sjv.decode-run"] = OTHER_RUN_ID
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        with self.assertRaises(LauncherError) as raised:
            client.remove_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertIn(container_id, engine.containers)

    def test_helper_refuses_killing_another_run_container(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        first = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        second = client.create_decode_container(PIN_ID, OTHER_RUN_ID, MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.kill_container(second, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertIn(first, engine.containers)
        self.assertIn(second, engine.containers)
        self.assertEqual(engine.killed, [])

    def test_socket_rejects_wrong_owner_or_group(self):
        directory = self.work / "sock-owner"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        server = prepare_unix_socket(
            path,
            os.getuid(),
            os.getgid(),
            0o660,
            os.getuid(),
            os.getgid(),
            0o750,
        )
        try:
            with self.assertRaises(LauncherError):
                verify_unix_socket(path, os.getuid() + 1, os.getgid(), 0o660)
            with self.assertRaises(LauncherError):
                verify_unix_socket(path, os.getuid(), os.getgid() + 1, 0o660)
        finally:
            server.close()

    def test_socket_rejects_wrong_mode(self):
        directory = self.work / "sock-mode"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        server = prepare_unix_socket(
            path,
            os.getuid(),
            os.getgid(),
            0o660,
            os.getuid(),
            os.getgid(),
            0o750,
        )
        try:
            os.chmod(path, 0o666)
            with self.assertRaises(LauncherError):
                verify_unix_socket(path, os.getuid(), os.getgid(), 0o660)
        finally:
            server.close()

    def test_socket_parent_symlink_or_unsafe_permissions_are_rejected(self):
        real = self.work / "sock-real"
        real.mkdir()
        real.chmod(0o750)
        link = self.work / "sock-link"
        link.symlink_to(real)
        with self.assertRaises(LauncherError):
            require_safe_directory(str(link), os.getuid(), os.getgid(), 0o750)
        unsafe = self.work / "sock-unsafe"
        unsafe.mkdir()
        unsafe.chmod(0o777)
        with self.assertRaises(LauncherError):
            require_safe_directory(str(unsafe), os.getuid(), os.getgid(), 0o750)
        with self.assertRaises(LauncherError):
            prepare_unix_socket(
                str(unsafe / "test.sock"),
                os.getuid(),
                os.getgid(),
                0o660,
                os.getuid(),
                os.getgid(),
                0o750,
            )

    def _prepare_test_socket(self, path):
        return prepare_unix_socket(
            path,
            os.getuid(),
            os.getgid(),
            0o660,
            os.getuid(),
            os.getgid(),
            0o750,
        )

    def test_prepare_socket_collision_does_not_remove_the_occupied_path(self):
        directory = self.work / "sock-prepare-collision"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        occupied = str(directory / "occupied.prepare")
        blocker = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        blocker.bind(occupied)
        os.chmod(occupied, 0o660)
        try:
            with patch("decode_launcher.sockets._new_prepare_path", return_value=occupied):
                with self.assertRaises(LauncherError) as raised:
                    self._prepare_test_socket(path)
            self.assertEqual(raised.exception.code, "protocol_invalid")
            self.assertTrue(os.path.exists(occupied))
            self.assertFalse(os.path.exists(path))
        finally:
            blocker.close()
            try:
                os.unlink(occupied)
            except OSError:
                pass

    def test_failed_prepare_does_not_remove_another_process_socket(self):
        directory = self.work / "sock-keep-foreign"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        owner = self._prepare_test_socket(path)
        owner.listen(1)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            with patch("decode_launcher.sockets._remove_stale_socket", return_value=None):
                with self.assertRaises(LauncherError) as raised:
                    self._prepare_test_socket(path)
            self.assertEqual(raised.exception.code, "protocol_invalid")
            self.assertTrue(os.path.exists(path))
            probe.settimeout(1)
            probe.connect(path)
        finally:
            probe.close()
            owner.close()

    def test_existing_active_final_socket_is_not_overwritten(self):
        directory = self.work / "sock-active-final"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        owner = self._prepare_test_socket(path)
        owner.listen(1)
        before = os.lstat(path)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            with self.assertRaises(LauncherError) as raised:
                self._prepare_test_socket(path)
            self.assertEqual(raised.exception.code, "protocol_invalid")
            after = os.lstat(path)
            self.assertEqual((after.st_dev, after.st_ino), (before.st_dev, before.st_ino))
            probe.settimeout(1)
            probe.connect(path)
        finally:
            probe.close()
            owner.close()

    def _bind_unlistening_socket(self, path):
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(path)
        os.chmod(path, 0o660)
        stale.close()
        return os.lstat(path)

    def test_econnrefused_allows_stale_socket_removal(self):
        directory = self.work / "sock-stale-refused"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        before = self._bind_unlistening_socket(path)
        server = self._prepare_test_socket(path)
        try:
            after = os.lstat(path)
            self.assertNotEqual((after.st_dev, after.st_ino), (before.st_dev, before.st_ino))
            self.assertTrue(stat.S_ISSOCK(after.st_mode))
        finally:
            server.close()

    def _assert_probe_error_keeps_socket(self, error_number, dirname):
        directory = self.work / dirname
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        before = self._bind_unlistening_socket(path)
        original_connect = socket.socket.connect

        def failing_connect(sock, target):
            raise OSError(error_number, os.strerror(error_number))

        socket.socket.connect = failing_connect
        try:
            with self.assertRaises(LauncherError) as raised:
                self._prepare_test_socket(path)
        finally:
            socket.socket.connect = original_connect
        self.assertEqual(raised.exception.code, "protocol_invalid")
        after = os.lstat(path)
        self.assertEqual((after.st_dev, after.st_ino), (before.st_dev, before.st_ino))
        self.assertTrue(stat.S_ISSOCK(after.st_mode))

    def test_eacces_does_not_remove_socket(self):
        self._assert_probe_error_keeps_socket(errno.EACCES, "sock-stale-acces")

    def test_emfile_does_not_remove_socket(self):
        self._assert_probe_error_keeps_socket(errno.EMFILE, "sock-stale-mfile")

    def test_econnreset_does_not_remove_socket(self):
        self._assert_probe_error_keeps_socket(errno.ECONNRESET, "sock-stale-reset")

    def test_active_socket_is_preserved_during_stale_check(self):
        directory = self.work / "sock-stale-active"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        owner = self._prepare_test_socket(path)
        owner.listen(1)
        before = os.lstat(path)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            with self.assertRaises(LauncherError) as raised:
                self._prepare_test_socket(path)
            self.assertEqual(raised.exception.code, "protocol_invalid")
            after = os.lstat(path)
            self.assertEqual((after.st_dev, after.st_ino), (before.st_dev, before.st_ino))
            probe.settimeout(1)
            probe.connect(path)
        finally:
            probe.close()
            owner.close()

    def test_own_prepare_socket_is_removed_after_failed_start(self):
        directory = self.work / "sock-own-prepare"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        prepare_path = str(directory / "own.prepare")
        original_verify = verify_unix_socket

        def fail_prepare(socket_path, owner_uid, owner_gid, socket_mode):
            if socket_path == prepare_path:
                raise LauncherError("protocol_invalid")
            return original_verify(socket_path, owner_uid, owner_gid, socket_mode)

        with patch("decode_launcher.sockets._new_prepare_path", return_value=prepare_path):
            with patch("decode_launcher.sockets.verify_unix_socket", side_effect=fail_prepare):
                with self.assertRaises(LauncherError) as raised:
                    self._prepare_test_socket(path)
        self.assertEqual(raised.exception.code, "protocol_invalid")
        self.assertFalse(os.path.lexists(prepare_path))
        self.assertFalse(os.path.lexists(path))

    def test_concurrent_stale_cleanup_does_not_remove_the_other_socket(self):
        directory = self.work / "sock-stale-race"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(path)
        os.chmod(path, 0o660)
        stale.close()
        entered = threading.Event()
        release = threading.Event()
        original_unlink = os.unlink
        results = {}

        def gated_unlink(target):
            if target == path and not entered.is_set():
                entered.set()
                release.wait(2)
            return original_unlink(target)

        def start_owner():
            try:
                server = self._prepare_test_socket(path)
                results["owner"] = server
            except Exception as exc:
                results["owner_error"] = exc

        def start_contender():
            try:
                server = self._prepare_test_socket(path)
                results["contender"] = server
            except Exception as exc:
                results["contender_error"] = exc

        owner_thread = threading.Thread(target=start_owner)
        contender_thread = threading.Thread(target=start_contender)
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            with patch("decode_launcher.sockets.os.unlink", side_effect=gated_unlink):
                owner_thread.start()
                self.assertTrue(entered.wait(2))
                contender_thread.start()
                time.sleep(0.2)
                self.assertTrue(contender_thread.is_alive())
                self.assertNotIn("contender", results)
                self.assertNotIn("contender_error", results)
                release.set()
                owner_thread.join(timeout=2)
                contender_thread.join(timeout=2)
            self.assertFalse(owner_thread.is_alive())
            self.assertFalse(contender_thread.is_alive())
            self.assertIn("owner", results)
            self.assertNotIn("owner_error", results)
            self.assertIn("contender_error", results)
            self.assertIsInstance(results["contender_error"], LauncherError)
            self.assertNotIn("contender", results)
            self.assertTrue(os.path.exists(path))
            probe.settimeout(1)
            probe.connect(path)
        finally:
            release.set()
            probe.close()
            owner = results.get("owner")
            if owner is not None:
                owner.close()
            contender = results.get("contender")
            if contender is not None:
                contender.close()

    def _create_lock_via_prepare(self, directory, path):
        server = self._prepare_test_socket(path)
        server.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        return path + ".lock"

    def test_existing_lock_with_extra_hardlink_is_refused_without_repair(self):
        directory = self.work / "sock-lock-nlink"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = self._create_lock_via_prepare(directory, path)
        alias = str(directory / "lock-alias")
        os.link(lock_path, alias)
        before = os.lstat(lock_path)
        with self.assertRaises(LauncherError) as raised:
            self._prepare_test_socket(path)
        self.assertEqual(raised.exception.code, "protocol_invalid")
        after = os.lstat(lock_path)
        target = os.lstat(alias)
        self.assertEqual(after.st_nlink, 2)
        self.assertEqual(after.st_uid, before.st_uid)
        self.assertEqual(after.st_gid, before.st_gid)
        self.assertEqual(stat.S_IMODE(after.st_mode), stat.S_IMODE(before.st_mode))
        self.assertEqual(target.st_uid, before.st_uid)
        self.assertEqual(target.st_gid, before.st_gid)
        self.assertEqual(stat.S_IMODE(target.st_mode), stat.S_IMODE(before.st_mode))
        self.assertFalse(os.path.exists(path))

    def test_existing_lock_with_wrong_owner_is_refused_without_repair(self):
        directory = self.work / "sock-lock-owner"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = self._create_lock_via_prepare(directory, path)
        before = os.lstat(lock_path)
        with self.assertRaises(LauncherError) as raised:
            _open_prepare_lock(
                str(directory), path, os.getuid() + 1, os.getgid()
            )
        self.assertEqual(raised.exception.code, "protocol_invalid")
        after = os.lstat(lock_path)
        self.assertEqual(after.st_uid, before.st_uid)
        self.assertEqual(after.st_gid, before.st_gid)
        self.assertEqual(stat.S_IMODE(after.st_mode), stat.S_IMODE(before.st_mode))

    def test_existing_lock_with_wrong_mode_is_refused_without_repair(self):
        directory = self.work / "sock-lock-mode"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = self._create_lock_via_prepare(directory, path)
        os.chmod(lock_path, 0o666)
        with self.assertRaises(LauncherError) as raised:
            self._prepare_test_socket(path)
        self.assertEqual(raised.exception.code, "protocol_invalid")
        after = os.lstat(lock_path)
        self.assertEqual(stat.S_IMODE(after.st_mode), 0o666)
        self.assertEqual(after.st_uid, os.getuid())
        self.assertFalse(os.path.exists(path))

    def test_correct_existing_lock_can_be_locked_normally(self):
        directory = self.work / "sock-lock-reuse"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = self._create_lock_via_prepare(directory, path)
        before = os.lstat(lock_path)
        fd = _open_prepare_lock(str(directory), path, os.getuid(), os.getgid())
        try:
            after = os.fstat(fd)
            self.assertEqual((after.st_dev, after.st_ino), (before.st_dev, before.st_ino))
            self.assertEqual(stat.S_IMODE(after.st_mode), 0o640)
        finally:
            os.close(fd)
        server = self._prepare_test_socket(path)
        try:
            self.assertTrue(os.path.exists(path))
        finally:
            server.close()

    def test_existing_lock_with_wrong_group_is_refused_without_repair(self):
        directory = self.work / "sock-lock-group"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = self._create_lock_via_prepare(directory, path)
        before = os.lstat(lock_path)
        with self.assertRaises(LauncherError) as raised:
            _open_prepare_lock(
                str(directory), path, os.getuid(), os.getgid() + 1
            )
        self.assertEqual(raised.exception.code, "protocol_invalid")
        after = os.lstat(lock_path)
        self.assertEqual(after.st_uid, before.st_uid)
        self.assertEqual(after.st_gid, before.st_gid)
        self.assertEqual(stat.S_IMODE(after.st_mode), stat.S_IMODE(before.st_mode))

    def test_replaced_lock_file_is_refused(self):
        directory = self.work / "sock-lock-replaced"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = self._create_lock_via_prepare(directory, path)
        original_flock = fcntl.flock

        def replacing_flock(fd, operation):
            original_flock(fd, operation)
            if operation == fcntl.LOCK_EX:
                os.unlink(lock_path)
                replacement = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o640)
                os.close(replacement)
                os.chmod(lock_path, 0o640)

        with patch("decode_launcher.sockets.fcntl.flock", side_effect=replacing_flock):
            with self.assertRaises(LauncherError) as raised:
                _open_prepare_lock(str(directory), path, os.getuid(), os.getgid())
        self.assertEqual(raised.exception.code, "protocol_invalid")
        self.assertTrue(os.path.exists(lock_path))

    def test_concurrent_lock_initialization_waits_for_final_mode(self):
        directory = self.work / "sock-lock-init-race"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = path + ".lock"
        entered = threading.Event()
        release = threading.Event()
        original_fchmod = os.fchmod
        results = {}
        old_umask = os.umask(0o077)

        def gated_fchmod(fd, mode):
            entered.set()
            release.wait(2)
            return original_fchmod(fd, mode)

        def open_first():
            try:
                results["first"] = _open_prepare_lock(
                    str(directory), path, os.getuid(), os.getgid()
                )
            except Exception as exc:
                results["first_error"] = exc

        def open_second():
            try:
                results["second"] = _open_prepare_lock(
                    str(directory), path, os.getuid(), os.getgid()
                )
            except Exception as exc:
                results["second_error"] = exc

        first_thread = threading.Thread(target=open_first)
        second_thread = threading.Thread(target=open_second)
        try:
            with patch("decode_launcher.sockets.os.fchmod", side_effect=gated_fchmod):
                first_thread.start()
                self.assertTrue(entered.wait(2))
                initializing = os.lstat(lock_path)
                self.assertEqual(stat.S_IMODE(initializing.st_mode), 0o600)
                second_thread.start()
                time.sleep(0.2)
                self.assertTrue(second_thread.is_alive())
                self.assertNotIn("second", results)
                self.assertNotIn("second_error", results)
                release.set()
                first_thread.join(timeout=2)
                self.assertIn("first", results)
                os.close(results["first"])
                second_thread.join(timeout=2)
            self.assertFalse(first_thread.is_alive())
            self.assertFalse(second_thread.is_alive())
            self.assertNotIn("first_error", results)
            self.assertNotIn("second_error", results)
            self.assertIn("second", results)
            final = os.lstat(lock_path)
            self.assertEqual(stat.S_IMODE(final.st_mode), 0o640)
        finally:
            release.set()
            os.umask(old_umask)
            second_fd = results.get("second")
            if second_fd is not None:
                os.close(second_fd)

    def test_existing_lock_fifo_is_refused_without_blocking(self):
        directory = self.work / "sock-lock-fifo"
        directory.mkdir()
        directory.chmod(0o750)
        path = str(directory / "test.sock")
        lock_path = path + ".lock"
        os.mkfifo(lock_path, 0o640)
        before = os.lstat(lock_path)
        self.assertTrue(stat.S_ISFIFO(before.st_mode))
        started = time.time()
        with self.assertRaises(LauncherError) as raised:
            self._prepare_test_socket(path)
        self.assertEqual(raised.exception.code, "protocol_invalid")
        self.assertLess(time.time() - started, 1)
        after = os.lstat(lock_path)
        self.assertTrue(stat.S_ISFIFO(after.st_mode))
        self.assertEqual((after.st_dev, after.st_ino), (before.st_dev, before.st_ino))
        self.assertEqual(after.st_uid, before.st_uid)
        self.assertEqual(after.st_gid, before.st_gid)
        self.assertEqual(stat.S_IMODE(after.st_mode), stat.S_IMODE(before.st_mode))
        self.assertEqual(after.st_nlink, before.st_nlink)
        self.assertFalse(os.path.exists(path))

    def test_peer_uid_match_with_wrong_gid_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(
            MODE_PRODUCTION, self.pin, engine, client_gid=os.getgid() + 1
        )
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "client_unauthorized")
        self.assertEqual(engine.created, [])

    def test_peer_gid_match_with_wrong_uid_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(
            MODE_PRODUCTION, self.pin, engine, client_uid=os.getuid() + 1
        )
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "client_unauthorized")
        self.assertEqual(engine.created, [])

    def test_helper_peer_uid_match_with_wrong_gid_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(
            engine, production={"launcher_gid": os.getgid() + 1}
        )
        client = self.helper_client(helper)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "client_unauthorized")

    def test_helper_peer_gid_match_with_wrong_uid_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(
            engine, production={"launcher_uid": os.getuid() + 1}
        )
        client = self.helper_client(helper)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "client_unauthorized")

    def test_two_concurrent_production_runs(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        first = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        second = client.create_decode_container(PIN_ID, OTHER_RUN_ID, MODE_PRODUCTION)
        results = {}

        def decode(name, container_id, run_id):
            results[name] = client.run_decode(
                container_id, JSONL, 5, MODE_PRODUCTION, run_id
            )

        threads = [
            threading.Thread(target=decode, args=("first", first, RUN_ID)),
            threading.Thread(target=decode, args=("second", second, OTHER_RUN_ID)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(results["first"][0], 0)
        self.assertEqual(results["second"][0], 0)
        self.assertIn(first, engine.containers)
        self.assertIn(second, engine.containers)

    def test_second_launcher_start_keeps_first_active_container(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        client.cleanup_mode(MODE_PRODUCTION)
        self.assertIn(container_id, engine.containers)
        inspect = client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(inspect["Id"], container_id)

    def test_helper_disconnect_during_decode_removes_container(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(2)
        conn.connect(helper["production_socket"])
        payload = {
            "op": "run_decode",
            "container_id": container_id,
            "run_id": RUN_ID,
            "timeout_s": 5,
        }
        conn.sendall(encode_frame(json.dumps(payload, separators=(",", ":"))))
        conn.sendall(encode_frame(JSONL.encode("ascii")))
        self.assertTrue(engine.decode_started.wait(2))
        conn.close()
        deadline = time.time() + 2
        while time.time() < deadline and container_id in engine.containers:
            time.sleep(0.01)
        self.assertNotIn(container_id, engine.containers)
        self.assertTrue(engine.killed)
        self.assertTrue(engine.removed)

    def test_concurrent_run_decode_and_remove_container(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        result = {}

        def decode():
            try:
                result["value"] = client.run_decode(
                    container_id, JSONL, 5, MODE_PRODUCTION, RUN_ID
                )
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        client.remove_container(container_id, MODE_PRODUCTION, RUN_ID)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn(container_id, engine.containers)

    def test_registration_failure_does_not_leave_run_record(self):
        engine = FakeEngine(PIN_ID)

        def mutate(inspect):
            inspect["Id"] = "0" * 64

        engine.container_mutator = mutate
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        with self.assertRaises(LauncherError):
            client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        self.assertEqual(helper["server"]._runs, {})
        self.assertEqual(helper["server"]._runs_by_id, {})
        self.assertEqual(engine.containers, {})

    def test_missing_or_wrong_inspect_id_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        del engine.containers[container_id]["Id"]
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        engine.containers[container_id]["Id"] = "1" * 64
        with self.assertRaises(LauncherError) as raised:
            client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertEqual(engine.stdin_payloads, [])

    def test_helper_rejects_unsafe_config_before_jsonl(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        engine.containers[container_id]["HostConfig"]["NetworkMode"] = "bridge"
        with self.assertRaises(LauncherError) as raised:
            client.run_decode(container_id, JSONL, 5, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertEqual(engine.stdin_payloads, [])

    def start_helper_launcher(self, helper, mode, identity):
        engine = self.helper_client(helper, mode)
        harness = LauncherHarness(mode, identity, engine)
        harness.start()
        self.extra_launchers.append(harness)
        return harness

    def test_decoder_ignores_first_kill(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        engine.ignore_kills = 1
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        result = {}

        def decode():
            try:
                result["value"] = client.run_decode(
                    container_id, JSONL, 5, MODE_PRODUCTION, RUN_ID
                )
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        client.kill_container(container_id, MODE_PRODUCTION, RUN_ID)
        time.sleep(0.2)
        self.assertTrue(thread.is_alive())
        self.assertIn(container_id, engine.containers)
        engine.decode_block.set()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())

    def test_decoder_stops_after_delayed_second_kill(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        engine.ignore_kills = 1
        engine.kill_unblock_delay_s = 0.3
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(8)
        conn.connect(helper["production_socket"])
        payload = {
            "op": "run_decode",
            "container_id": container_id,
            "run_id": RUN_ID,
            "timeout_s": 5,
        }
        conn.sendall(encode_frame(json.dumps(payload, separators=(",", ":"))))
        conn.sendall(encode_frame(JSONL.encode("ascii")))
        self.assertTrue(engine.decode_started.wait(2))
        conn.close()
        deadline = time.time() + 6
        while time.time() < deadline and container_id in engine.containers:
            time.sleep(0.01)
        self.assertGreaterEqual(len(engine.killed), 2)
        self.assertNotIn(container_id, engine.containers)

    def test_remove_does_not_delete_still_running_decode(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        engine.ignore_kills = 100
        helper = self.start_helper(engine)
        client = self.helper_client(helper, timeout_s=10)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        result = {}

        def decode():
            try:
                result["value"] = client.run_decode(
                    container_id, JSONL, 30, MODE_PRODUCTION, RUN_ID
                )
            except Exception as exc:
                result["error"] = exc

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        with self.assertRaises(LauncherError):
            client.remove_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertTrue(thread.is_alive())
        self.assertIn(container_id, engine.containers)
        self.assertIn(container_id, helper["server"]._runs)
        engine.decode_block.set()
        thread.join(timeout=2)

    def test_cleanup_cannot_remove_unregistered_creating_container(self):
        engine = FakeEngine(PIN_ID)
        engine.create_entered = threading.Event()
        engine.create_release = threading.Event()
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        created = {}

        def create():
            created["id"] = client.create_decode_container(
                PIN_ID, RUN_ID, MODE_PRODUCTION
            )

        thread = threading.Thread(target=create)
        thread.start()
        cleanup = None
        try:
            self.assertTrue(engine.create_entered.wait(2))
            container_id = engine.created[0][2]
            self.assertIn(container_id, engine.containers)
            cleanup = threading.Thread(
                target=client.cleanup_mode, args=(MODE_PRODUCTION,)
            )
            cleanup.start()
            time.sleep(0.2)
            self.assertIn(container_id, engine.containers)
        finally:
            engine.create_release.set()
        thread.join(timeout=2)
        if cleanup is not None:
            cleanup.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertFalse(cleanup.is_alive())
        self.assertEqual(created["id"], container_id)
        self.assertIn(container_id, engine.containers)

    def test_actual_second_launcher_keeps_first_active_run(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        first = self.start_helper_launcher(helper, MODE_PRODUCTION, self.pin)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        second = self.start_helper_launcher(helper, MODE_PRODUCTION, self.pin)
        self.assertTrue(first.thread.is_alive())
        self.assertTrue(second.thread.is_alive())
        self.assertIn(container_id, engine.containers)
        inspect = client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(inspect["Id"], container_id)

    def test_cli_does_not_accept_identity_gid_or_client_uid(self):
        from decode_launcher.__main__ import main

        with self.assertRaises(SystemExit):
            main(["launcher", "--mode", MODE_PRODUCTION, "--identity-gid", "11001"])
        with self.assertRaises(SystemExit):
            main(["launcher", "--mode", MODE_PRODUCTION, "--client-uid", "11011"])
        with self.assertRaises(SystemExit):
            main(["helper", "--production-uid", "11001"])

    def preflight_payload(self, **extra):
        payload = {
            "protocol": PROTOCOL,
            "request_id": "preflight-1",
            "op": "preflight",
        }
        payload.update(extra)
        return payload

    def test_valid_preflight_returns_verified_image_without_container(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["request_id"], "preflight-1")
        self.assertEqual(response["protocol"], PROTOCOL)
        self.assertEqual(response["verified_image_identity"], PIN_ID)
        self.assertNotIn("jsonl", response)
        self.assertNotIn("decoder_stdout", response)
        self.assertNotIn("decoder_returncode", response)
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_preflight_rejects_wrong_protocol(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload(protocol="sjv-decode/0"))
        self.assertEqual(response["code"], "protocol_unsupported")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_preflight_rejects_unauthorized_uid(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(
            MODE_PRODUCTION, self.pin, engine, client_uid=os.getuid() + 1
        )
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["code"], "client_unauthorized")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_preflight_rejects_missing_pin(self):
        missing_pin = self.work / "missing-pin"
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, missing_pin, engine)
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["code"], "image_identity_unapproved")
        self.assertEqual(engine.created, [])

    def test_preflight_rejects_missing_image(self):
        engine = FakeEngine(OTHER_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["code"], "image_missing")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_preflight_rejects_image_id_mismatch(self):
        engine = FakeEngine(PIN_ID)
        engine.image_inspect_id = OTHER_ID
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["code"], "image_identity_mismatch")
        self.assertEqual(engine.created, [])
        self.assertNotEqual(response.get("verified_image_identity"), PIN_ID)

    def test_preflight_rejects_invalid_request_id(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload(request_id="bad id"))
        self.assertEqual(response["code"], "protocol_invalid")
        self.assertEqual(engine.created, [])

    def test_preflight_rejects_extra_fields(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload(image_id=PIN_ID))
        self.assertEqual(response["code"], "protocol_invalid")
        response = harness.request(self.preflight_payload(mode=MODE_OFFLINE))
        self.assertEqual(response["code"], "protocol_invalid")
        self.assertEqual(engine.created, [])

    def test_preflight_rejects_jsonl_or_key(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload(jsonl=JSONL))
        self.assertEqual(response["code"], "protocol_invalid")
        response = harness.request(self.preflight_payload(key=TEST_KEY))
        self.assertEqual(response["code"], "protocol_invalid")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_preflight_engine_timeout_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        engine.inspect_image_delay_s = 2
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        harness.launcher.inspect_timeout_s = 0.2
        response = harness.request(self.preflight_payload(), timeout=2)
        self.assertEqual(response["code"], "docker_unavailable")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_production_preflight_refuses_candidate_image(self):
        engine = FakeEngine(CANDIDATE_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        response = harness.request(self.preflight_payload())
        self.assertIn(response["code"], ("image_missing", "image_identity_mismatch"))
        self.assertNotEqual(response.get("verified_image_identity"), CANDIDATE_ID)
        self.assertEqual(engine.created, [])
        candidate_named = self.work / "wmbusmeters-candidate-image"
        write_identity(candidate_named, CANDIDATE_ID)
        harness.close()
        self.harness = None
        engine = FakeEngine(CANDIDATE_ID)
        harness = self.start(MODE_PRODUCTION, candidate_named, engine)
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["code"], "image_identity_unapproved")
        self.assertEqual(engine.created, [])

    def test_offline_preflight_does_not_create_production_authorization(self):
        engine = FakeEngine(CANDIDATE_ID)
        harness = self.start(MODE_OFFLINE, self.candidate, engine)
        response = harness.request(self.preflight_payload())
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["verified_image_identity"], CANDIDATE_ID)
        self.assertNotEqual(response["verified_image_identity"], PIN_ID)
        self.assertNotIn("decoder_stdout", response)
        self.assertNotIn("decoder_returncode", response)
        self.assertEqual(engine.created, [])
        decode_source = (
            pathlib.Path(__file__).resolve().parents[2]
            / "backend"
            / "sjv_decode"
            / "launcher_client.py"
        ).read_text(encoding="utf-8")
        self.assertIn("PRODUCTION_POLICY", decode_source)
        self.assertNotIn("OFFLINE_POLICY", decode_source)

    def test_failed_container_inspect_blocks_jsonl_after_preflight(self):
        engine = FakeEngine(PIN_ID)
        engine.inspect_container_error = LauncherError("docker_unavailable")
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        preflight = harness.request(self.preflight_payload())
        self.assertEqual(preflight["status"], "ok")
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.stdin_payloads, [])
        self.assertTrue(engine.removed)

    def test_preflight_does_not_prevent_decode_cleanup_on_disconnect(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        preflight = harness.request(self.preflight_payload())
        self.assertEqual(preflight["status"], "ok")
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(2)
        conn.connect(harness.socket_path)
        body = json.dumps(self.valid_payload(), separators=(",", ":")).encode("utf-8")
        conn.sendall(encode_frame(body))
        self.assertTrue(engine.decode_started.wait(2))
        conn.close()
        deadline = time.time() + 2
        while time.time() < deadline and not engine.removed:
            time.sleep(0.01)
        self.assertTrue(engine.removed)

    def test_helper_rejects_forbidden_engine_operations(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        for op in (
            "pull",
            "build",
            "exec",
            "images_create",
            "network_create",
            "volume_create",
            "container_update",
        ):
            self.assertNotIn(op, HELPER_OPS)
            response = self.helper_raw_request(helper, {"op": op})
            self.assertFalse(response["ok"])
            self.assertEqual(response["code"], "protocol_invalid")
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.stdin_payloads, [])

    def test_helper_rejects_arbitrary_docker_parameters(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        response = self.helper_raw_request(
            helper,
            {
                "op": "create_decode_container",
                "image_id": PIN_ID,
                "run_id": RUN_ID,
                "network": "bridge",
                "mounts": ["/:/host"],
            },
        )
        self.assertEqual(response["code"], "protocol_invalid")
        self.assertEqual(engine.created, [])

    def test_helper_rejects_unlabeled_foreign_container(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        foreign_id = "e" * 64
        engine.containers[foreign_id] = {
            "Id": foreign_id,
            "Image": PIN_ID,
            "Name": "/sjv-postgresql",
            "Config": {"Labels": {}},
        }
        with self.assertRaises(LauncherError) as raised:
            client.kill_container(foreign_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        with self.assertRaises(LauncherError) as raised:
            client.remove_container(foreign_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertIn(foreign_id, engine.containers)
        self.assertEqual(engine.killed, [])
        self.assertEqual(engine.removed, [])

    def test_helper_rejects_invalid_jsonl_before_stdin(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = self.helper_client(helper)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.run_decode(container_id, "not-jsonl", 5, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "protocol_invalid")
        self.assertEqual(engine.stdin_payloads, [])
        self.assertIn(container_id, engine.containers)

    def test_helper_client_refuses_unverified_helper_identity(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        policy = replace(helper["production"], helper_uid=os.getuid() + 1)
        client = HelperClient(
            helper["production_socket"], MODE_PRODUCTION, policy=policy
        )
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertEqual(engine.created, [])

    def test_engine_client_refuses_paths_outside_allowlist(self):
        forbidden = (
            ("POST", "/images/create"),
            ("POST", "/build"),
            ("POST", "/containers/" + ("a" * 64) + "/exec"),
            ("GET", "/containers/json"),
            ("POST", "/networks/create"),
            ("POST", "/volumes/create"),
            ("GET", "/images/infrastructure-sjv/wmbusmeters:latest/json"),
            ("POST", "/containers/" + ("a" * 64) + "/update"),
        )
        for method, path in forbidden:
            with self.assertRaises(LauncherError) as raised:
                require_allowed_engine_request(method, path)
            self.assertEqual(raised.exception.code, "container_config_rejected")
        require_allowed_engine_request("GET", f"/images/{PIN_ID}/json")
        require_allowed_engine_request(
            "POST",
            "/containers/create?name=sjv-decode-production-" + RUN_ID,
        )

    def shared_lock_dir(self):
        lock_dir = self.work / "decode-lock"
        lock_dir.mkdir()
        os.chmod(lock_dir, 0o750)
        prepare_test_lock_file(lock_dir / "concurrency.lock")
        return lock_dir

    def test_production_and_offline_launchers_share_default_lock_path(self):
        production = Launcher(MODE_PRODUCTION, FakeEngine(PIN_ID))
        offline = Launcher(MODE_OFFLINE, FakeEngine(CANDIDATE_ID))
        self.assertEqual(production.lock_file, DEFAULT_LOCK_FILE)
        self.assertEqual(offline.lock_file, DEFAULT_LOCK_FILE)
        self.assertEqual(production.lock_file, offline.lock_file)
        self.assertEqual(
            production.lock_file,
            "/docker-data/infrastructure-sjv/decode-lock/concurrency.lock",
        )
        self.assertEqual(production.lock_owner_uid, 0)
        self.assertEqual(offline.lock_owner_uid, 0)
        self.assertEqual(production.lock_dir_gid, 11030)
        self.assertEqual(offline.lock_dir_gid, 11030)
        self.assertEqual(production.lock_dir_mode, 0o750)
        self.assertEqual(offline.lock_dir_mode, 0o750)

    def test_second_launcher_cannot_take_held_shared_lock(self):
        lock_dir = self.shared_lock_dir()
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        first = self.start(MODE_PRODUCTION, self.pin, engine, lock_dir=str(lock_dir))
        result = {}

        def decode():
            result["response"] = first.request(self.valid_payload(), timeout=3)

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        second = LauncherHarness(
            MODE_OFFLINE,
            self.candidate,
            FakeEngine(CANDIDATE_ID),
            lock_dir=str(lock_dir),
        )
        self.extra_launchers.append(second)
        second.start()
        response = second.request(
            {
                "protocol": PROTOCOL,
                "request_id": "req-2",
                "jsonl": JSONL,
            }
        )
        self.assertEqual(response["code"], "concurrency_limited")
        engine.decode_block.set()
        thread.join(timeout=3)
        self.assertEqual(result["response"]["status"], "ok")

    def test_second_launcher_takes_lock_after_release(self):
        lock_dir = self.shared_lock_dir()
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        first = self.start(MODE_PRODUCTION, self.pin, engine, lock_dir=str(lock_dir))
        result = {}

        def decode():
            result["response"] = first.request(self.valid_payload(), timeout=3)

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        engine.decode_block.set()
        thread.join(timeout=3)
        self.assertEqual(result["response"]["status"], "ok")
        second = LauncherHarness(
            MODE_OFFLINE,
            self.candidate,
            FakeEngine(CANDIDATE_ID),
            lock_dir=str(lock_dir),
        )
        self.extra_launchers.append(second)
        second.start()
        response = second.request(
            {
                "protocol": PROTOCOL,
                "request_id": "req-2",
                "jsonl": JSONL,
            }
        )
        self.assertEqual(response["status"], "ok")

    def test_prepared_lock_file_allows_decode(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        current = os.lstat(harness.lock_file)
        self.assertTrue(stat.S_ISREG(current.st_mode))
        self.assertEqual(current.st_uid, os.getuid())
        self.assertEqual(current.st_gid, os.getgid())
        self.assertEqual(stat.S_IMODE(current.st_mode), 0o660)
        if os.geteuid() == 0:
            os.chown(harness.lock_file, 0, os.getgid())
            harness.launcher.lock_owner_uid = 0
            current = os.lstat(harness.lock_file)
            self.assertEqual(current.st_uid, 0)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["status"], "ok")
        self.assertTrue(pathlib.Path(harness.lock_file).is_file())

    def test_production_lock_requires_root_owner(self):
        production = Launcher(MODE_PRODUCTION, FakeEngine(PIN_ID))
        self.assertEqual(production.lock_owner_uid, 0)
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        if os.geteuid() == 0:
            os.chown(harness.lock_file, 0, os.getgid())
            harness.launcher.lock_owner_uid = 0
            response = harness.request(self.valid_payload())
            self.assertEqual(response["status"], "ok")
            return
        harness.launcher.lock_owner_uid = 0
        current = os.lstat(harness.lock_file)
        self.assertNotEqual(current.st_uid, 0)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])
        self.assertTrue(pathlib.Path(harness.lock_file).is_file())

    def test_lock_wrong_owner_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        expected_owner = 0 if os.getuid() != 0 else 1
        harness.launcher.lock_owner_uid = expected_owner
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])
        self.assertTrue(pathlib.Path(harness.lock_file).is_file())

    def test_lock_wrong_group_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        try:
            os.chown(harness.lock_file, -1, os.getgid() + 1)
        except OSError:
            expected = 11030 if os.getgid() != 11030 else 11031
            harness.launcher.lock_dir_gid = expected
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])
        self.assertTrue(pathlib.Path(harness.lock_file).is_file())

    def test_lock_symlink_or_wrong_mode_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        os.unlink(harness.lock_file)
        target = self.work / "lock-target"
        target.write_text("", encoding="ascii")
        os.chmod(target, 0o660)
        os.symlink(target, harness.lock_file)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])
        os.unlink(harness.lock_file)
        prepare_test_lock_file(harness.lock_file)
        os.chmod(harness.lock_file, 0o640)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])

    def test_lock_fifo_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        os.unlink(harness.lock_file)
        os.mkfifo(harness.lock_file, 0o660)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])

    def test_missing_lock_file_is_rejected_and_not_created(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        os.unlink(harness.lock_file)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])
        self.assertFalse(os.path.lexists(harness.lock_file))

    def test_lock_cannot_be_replaced_while_flock_is_held(self):
        if os.geteuid() == 0:
            self.skipTest(
                "Root bypasses directory write checks. Isolated non-root run "
                "verifies that mode 0750 prevents unlink and replace."
            )
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        result = {}

        def decode():
            result["response"] = harness.request(self.valid_payload(), timeout=3)

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        held = os.lstat(harness.lock_file)
        os.chmod(harness.lock_dir, 0o550)
        with self.assertRaises(PermissionError):
            os.unlink(harness.lock_file)
        with self.assertRaises(PermissionError):
            os.replace(harness.lock_file, str(self.work / "replaced.lock"))
        current = os.lstat(harness.lock_file)
        self.assertEqual(current.st_ino, held.st_ino)
        os.chmod(harness.lock_dir, 0o750)
        engine.decode_block.set()
        thread.join(timeout=3)
        self.assertEqual(result["response"]["status"], "ok")

    def test_lock_directory_wrong_mode_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        os.chmod(harness.lock_dir, 0o770)
        response = harness.request(self.valid_payload())
        self.assertEqual(response["code"], "container_config_rejected")
        self.assertEqual(engine.created, [])

    def test_held_lock_still_returns_concurrency_limited(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        harness = self.start(MODE_PRODUCTION, self.pin, engine)
        result = {}

        def decode():
            result["response"] = harness.request(self.valid_payload(), timeout=3)

        thread = threading.Thread(target=decode)
        thread.start()
        self.assertTrue(engine.decode_started.wait(2))
        response = harness.request(
            {
                "protocol": PROTOCOL,
                "request_id": "req-2",
                "jsonl": JSONL,
            }
        )
        self.assertEqual(response["code"], "concurrency_limited")
        engine.decode_block.set()
        thread.join(timeout=3)
        self.assertEqual(result["response"]["status"], "ok")

    def _startup_helper_policies(self, helper_dir):
        production_socket = str(helper_dir / "production.sock")
        offline_socket = str(helper_dir / "offline.sock")
        production = test_mode_policy(
            MODE_PRODUCTION, self.pin, str(helper_dir / "unused-prod.sock"), production_socket
        )
        offline = test_mode_policy(
            MODE_OFFLINE,
            self.candidate,
            str(helper_dir / "unused-off.sock"),
            offline_socket,
            launcher_uid=os.getuid() + 1,
        )
        return production, offline, production_socket, offline_socket

    def test_helper_socket_can_appear_after_failed_startup_attempts(self):
        engine = FakeEngine(PIN_ID)
        helper_dir = self.work / "delayed-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        production, offline, production_socket, offline_socket = self._startup_helper_policies(
            helper_dir
        )
        engine.extra_image_ids = (PIN_ID, CANDIDATE_ID, OTHER_ID)
        server = HelperServer(
            engine, {MODE_PRODUCTION: production, MODE_OFFLINE: offline}
        )
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            policy=production,
            startup_connect_retry_s=2,
            startup_connect_interval_s=0.05,
        )

        def delayed_helper():
            time.sleep(0.25)
            server.serve_forever()

        thread = threading.Thread(target=delayed_helper, daemon=True)
        thread.start()
        client.cleanup_mode(MODE_PRODUCTION)
        self.assertTrue(os.path.exists(production_socket))
        self.assertTrue(os.path.exists(offline_socket))
        server.stop()
        thread.join(timeout=2)

    def test_missing_helper_socket_times_out_as_docker_unavailable(self):
        helper_dir = self.work / "missing-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        production, _offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            policy=production,
            startup_connect_retry_s=0.3,
            startup_connect_interval_s=0.05,
        )
        started = time.time()
        with self.assertRaises(LauncherError) as raised:
            client.cleanup_mode(MODE_PRODUCTION)
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertGreaterEqual(time.time() - started, 0.25)
        self.assertFalse(os.path.exists(production_socket))

    def test_helper_peer_mismatch_is_not_retried_during_startup(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        policy = replace(
            helper["production"], helper_uid=os.getuid() + 1, helper_gid=os.getgid() + 1
        )
        client = HelperClient(
            helper["production_socket"],
            MODE_PRODUCTION,
            policy=policy,
            startup_connect_retry_s=2,
            startup_connect_interval_s=0.05,
        )
        started = time.time()
        with self.assertRaises(LauncherError) as raised:
            client.cleanup_mode(MODE_PRODUCTION)
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertLess(time.time() - started, 1)
        self.assertEqual(engine.created, [])

    def test_unsafe_helper_directory_with_missing_socket_fails_immediately(self):
        helper_dir = self.work / "unsafe-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o777)
        production, _offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            policy=production,
            startup_connect_retry_s=2,
            startup_connect_interval_s=0.05,
        )
        started = time.time()
        with self.assertRaises(LauncherError) as raised:
            client.cleanup_mode(MODE_PRODUCTION)
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertLess(time.time() - started, 1)
        self.assertFalse(os.path.exists(production_socket))

    def test_helper_directory_symlink_with_missing_socket_is_refused(self):
        real_dir = self.work / "helper-real"
        real_dir.mkdir()
        real_dir.chmod(0o750)
        link_dir = self.work / "helper-link"
        link_dir.symlink_to(real_dir)
        production, _offline, _real_socket, _offline_socket = self._startup_helper_policies(
            real_dir
        )
        production_socket = str(link_dir / "production.sock")
        policy = replace(production, helper_socket=production_socket)
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            policy=policy,
            startup_connect_retry_s=2,
            startup_connect_interval_s=0.05,
        )
        started = time.time()
        with self.assertRaises(LauncherError) as raised:
            client.cleanup_mode(MODE_PRODUCTION)
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertLess(time.time() - started, 1)
        self.assertFalse(os.path.lexists(production_socket))

    def test_helper_startup_retry_rejects_non_finite_timeout_and_interval(self):
        helper_dir = self.work / "finite-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        production, _offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        for retry_s in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(LauncherError) as raised:
                HelperClient(
                    production_socket,
                    MODE_PRODUCTION,
                    policy=production,
                    startup_connect_retry_s=retry_s,
                )
            self.assertEqual(raised.exception.code, "protocol_invalid")
        for interval_s in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(LauncherError) as raised:
                HelperClient(
                    production_socket,
                    MODE_PRODUCTION,
                    policy=production,
                    startup_connect_interval_s=interval_s,
                )
            self.assertEqual(raised.exception.code, "protocol_invalid")

    def test_helper_connect_timeout_is_capped_by_remaining_startup_deadline(self):
        helper_dir = self.work / "capped-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        production, _offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(production_socket)
        os.chmod(production_socket, 0o660)
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            timeout_s=5,
            policy=production,
            startup_connect_retry_s=0.3,
            startup_connect_interval_s=0.05,
        )
        recorded = []
        original_connect = socket.socket.connect
        original_settimeout = socket.socket.settimeout

        def tracking_settimeout(sock, value):
            recorded.append(value)
            return original_settimeout(sock, value)

        def blocking_connect(sock, path):
            timeout = sock.gettimeout()
            time.sleep(timeout if timeout is not None else 1)
            raise TimeoutError()

        socket.socket.settimeout = tracking_settimeout
        socket.socket.connect = blocking_connect
        started = time.monotonic()
        try:
            with self.assertRaises(LauncherError) as raised:
                client.cleanup_mode(MODE_PRODUCTION)
        finally:
            socket.socket.settimeout = original_settimeout
            socket.socket.connect = original_connect
            server.close()
        elapsed = time.monotonic() - started
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertTrue(recorded)
        self.assertLessEqual(recorded[-1], 0.3)
        self.assertLess(recorded[-1], 5)
        self.assertLess(elapsed, 1.5)

    def test_helper_does_not_start_another_connect_after_startup_deadline(self):
        helper_dir = self.work / "deadline-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        production, _offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(production_socket)
        os.chmod(production_socket, 0o660)
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            timeout_s=5,
            policy=production,
            startup_connect_retry_s=0.25,
            startup_connect_interval_s=0.05,
        )
        attempts = []
        original_connect_once = client._connect_once
        original_connect = socket.socket.connect

        def tracking_connect_once(timeout_s):
            attempts.append(time.monotonic())
            return original_connect_once(timeout_s)

        def blocking_connect(sock, path):
            timeout = sock.gettimeout()
            time.sleep(timeout if timeout is not None else 1)
            raise TimeoutError()

        client._connect_once = tracking_connect_once
        socket.socket.connect = blocking_connect
        started = time.monotonic()
        deadline = started + 0.25
        try:
            with self.assertRaises(LauncherError) as raised:
                client.cleanup_mode(MODE_PRODUCTION)
        finally:
            socket.socket.connect = original_connect
            server.close()
        self.assertEqual(raised.exception.code, "docker_unavailable")
        self.assertTrue(attempts)
        self.assertLessEqual(attempts[-1], deadline + 0.05)
        self.assertTrue(all(started_at <= deadline + 0.05 for started_at in attempts))
        later = [started_at for started_at in attempts if started_at > deadline + 0.05]
        self.assertEqual(later, [])

    def test_launcher_startup_waits_for_helper_cleanup_before_publishing_socket(self):
        engine = FakeEngine(PIN_ID)
        helper_dir = self.work / "launcher-wait-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        production, offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        engine.extra_image_ids = (PIN_ID, CANDIDATE_ID, OTHER_ID)
        server = HelperServer(
            engine, {MODE_PRODUCTION: production, MODE_OFFLINE: offline}
        )
        lock_dir = self.work / "launcher-wait-lock"
        lock_dir.mkdir()
        lock_dir.chmod(0o750)
        lock_file = str(lock_dir / "concurrency.lock")
        prepare_test_lock_file(lock_file)
        launcher_dir = self.work / "launcher-wait-socket"
        launcher_dir.mkdir()
        launcher_dir.chmod(0o750)
        launcher_socket = str(launcher_dir / "launcher.sock")
        policy = test_mode_policy(
            MODE_PRODUCTION, self.pin, launcher_socket, production_socket
        )
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            policy=policy,
            startup_connect_retry_s=2,
            startup_connect_interval_s=0.05,
        )
        launcher = Launcher(
            mode=MODE_PRODUCTION,
            engine=client,
            policy=policy,
            decode_timeout_s=1,
            require_runtime_guard=False,
            lock_file=lock_file,
            lock_dir_uid=os.getuid(),
            lock_dir_gid=os.getgid(),
            lock_dir_mode=0o750,
            lock_owner_uid=os.getuid(),
        )
        launcher_thread = threading.Thread(target=launcher.serve_forever, daemon=True)
        launcher_thread.start()
        time.sleep(0.2)
        self.assertFalse(os.path.exists(launcher_socket))
        helper_thread = threading.Thread(target=server.serve_forever, daemon=True)
        helper_thread.start()
        deadline = time.time() + 2
        while time.time() < deadline and not os.path.exists(launcher_socket):
            time.sleep(0.01)
        self.assertTrue(os.path.exists(launcher_socket))
        launcher.stop()
        server.stop()
        launcher_thread.join(timeout=2)
        helper_thread.join(timeout=2)

    def test_launcher_startup_times_out_when_helper_socket_never_appears(self):
        helper_dir = self.work / "launcher-timeout-helper"
        helper_dir.mkdir()
        helper_dir.chmod(0o750)
        _production, _offline, production_socket, _offline_socket = self._startup_helper_policies(
            helper_dir
        )
        lock_dir = self.work / "launcher-timeout-lock"
        lock_dir.mkdir()
        lock_dir.chmod(0o750)
        lock_file = str(lock_dir / "concurrency.lock")
        prepare_test_lock_file(lock_file)
        launcher_dir = self.work / "launcher-timeout-socket"
        launcher_dir.mkdir()
        launcher_dir.chmod(0o750)
        launcher_socket = str(launcher_dir / "launcher.sock")
        policy = test_mode_policy(
            MODE_PRODUCTION, self.pin, launcher_socket, production_socket
        )
        client = HelperClient(
            production_socket,
            MODE_PRODUCTION,
            policy=policy,
            startup_connect_retry_s=0.3,
            startup_connect_interval_s=0.05,
        )
        launcher = Launcher(
            mode=MODE_PRODUCTION,
            engine=client,
            policy=policy,
            decode_timeout_s=1,
            require_runtime_guard=False,
            lock_file=lock_file,
            lock_dir_uid=os.getuid(),
            lock_dir_gid=os.getgid(),
            lock_dir_mode=0o750,
            lock_owner_uid=os.getuid(),
        )
        errors = []

        def run():
            try:
                launcher.serve_forever()
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(timeout=2)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], LauncherError)
        self.assertEqual(errors[0].code, "docker_unavailable")
        self.assertFalse(os.path.exists(launcher_socket))


if __name__ == "__main__":
    unittest.main()
