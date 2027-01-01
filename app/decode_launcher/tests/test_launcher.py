"""Isolated decode-launcher checks. No Docker, no production AES keys."""

from __future__ import annotations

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

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT.parent
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from decode_launcher import MODE_OFFLINE, MODE_PRODUCTION, PROTOCOL
from decode_launcher.container import require_container_inspect
from decode_launcher.docker_engine import require_decode_timeout
from decode_launcher.errors import LauncherError
from decode_launcher.helper import HelperClient, HelperServer
from decode_launcher.identity import IdentityPolicy, read_image_id
from decode_launcher.launcher import Launcher
from decode_launcher.policy import ModePolicy
from decode_launcher.protocol import encode_frame, inspect_decoder_stdout, read_frame
from decode_launcher.safe_log import LOGGER
from decode_launcher.sockets import prepare_unix_socket, require_safe_directory, verify_unix_socket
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
    def __init__(self, mode, identity_file, engine, **policy_overrides):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(os.path.realpath(self.temp.name))
        self.dir.chmod(0o750)
        self.socket_path = str(self.dir / "launcher.sock")
        self.engine = engine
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
            lock_file=str(self.dir / "decode.lock"),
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

    def start(self, mode, identity, engine, **policy_overrides):
        self.harness = LauncherHarness(mode, identity, engine, **policy_overrides)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        production = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            production.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "client_unauthorized")
        offline = HelperClient(helper["offline_socket"], MODE_OFFLINE)
        inspect = offline.inspect_image(CANDIDATE_ID)
        self.assertEqual(inspect["Id"], CANDIDATE_ID)

    def test_helper_refuses_removing_the_other_mode_container(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        container_id = engine.create_decode_container(PIN_ID, RUN_ID, MODE_OFFLINE)
        production = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        client.cleanup_mode(MODE_PRODUCTION)
        self.assertNotIn(production_id, engine.containers)
        self.assertIn(offline_id, engine.containers)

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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["offline_socket"], MODE_OFFLINE)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "candidate_identity_missing")
        self.assertEqual(engine.created, [])

    def test_helper_fail_closed_when_identity_changes_between_operations(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "client_unauthorized")

    def test_helper_peer_gid_match_with_wrong_uid_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(
            engine, production={"launcher_uid": os.getuid() + 1}
        )
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        with self.assertRaises(LauncherError) as raised:
            client.inspect_image(PIN_ID)
        self.assertEqual(raised.exception.code, "client_unauthorized")

    def test_two_concurrent_production_runs(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        client.cleanup_mode(MODE_PRODUCTION)
        self.assertIn(container_id, engine.containers)
        inspect = client.inspect_container(container_id, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(inspect["Id"], container_id)

    def test_helper_disconnect_during_decode_removes_container(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        helper = self.start_helper(engine)
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        with self.assertRaises(LauncherError):
            client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        self.assertEqual(helper["server"]._runs, {})
        self.assertEqual(helper["server"]._runs_by_id, {})
        self.assertEqual(engine.containers, {})

    def test_missing_or_wrong_inspect_id_is_rejected(self):
        engine = FakeEngine(PIN_ID)
        helper = self.start_helper(engine)
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
        container_id = client.create_decode_container(PIN_ID, RUN_ID, MODE_PRODUCTION)
        engine.containers[container_id]["HostConfig"]["NetworkMode"] = "bridge"
        with self.assertRaises(LauncherError) as raised:
            client.run_decode(container_id, JSONL, 5, MODE_PRODUCTION, RUN_ID)
        self.assertEqual(raised.exception.code, "container_config_rejected")
        self.assertEqual(engine.stdin_payloads, [])

    def start_helper_launcher(self, helper, mode, identity):
        engine = HelperClient(
            helper["production_socket"]
            if mode == MODE_PRODUCTION
            else helper["offline_socket"],
            mode,
        )
        harness = LauncherHarness(mode, identity, engine)
        harness.start()
        self.extra_launchers.append(harness)
        return harness

    def test_decoder_ignores_first_kill(self):
        engine = FakeEngine(PIN_ID)
        engine.decode_block = threading.Event()
        engine.ignore_kills = 1
        helper = self.start_helper(engine)
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(
            helper["production_socket"], MODE_PRODUCTION, timeout_s=10
        )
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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
        client = HelperClient(helper["production_socket"], MODE_PRODUCTION)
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


if __name__ == "__main__":
    unittest.main()
