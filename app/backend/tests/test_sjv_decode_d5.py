"""Isolated D5 client checks. Uses throwaway frames and a fake launcher."""

from __future__ import annotations

import inspect
import io
import json
import os
import pathlib
import socket
import struct
import tempfile
import threading
import time
import unittest
from datetime import date
from unittest.mock import patch

from sjv_decode.d5 import (
    D5_FRAME_LENGTH,
    TELEGRAM_SPECS,
    load_database_url,
    main as d5_main,
    public_result,
    require_d5_login_url,
    validate_offline_sontex_telegrams,
)
from sjv_keys.meter_key import APP_KEK_PATH, MeterKeyError, load_d5_kek, load_kek
from sjv_decode.errors import DecodeError
from sjv_decode.offline_client import (
    OfflineLauncherClient,
    VerifiedOfflineLauncherImage,
    _isolated_d5_launcher_client,
    require_verified_offline_image,
)
from sjv_decode.request import _build_decode_request
from sjv_decode_isolated import TEST_METER_KEY

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
TEST_IMAGE_ID = "sha256:" + ("ab" * 32)
OTHER_IMAGE_ID = "sha256:" + ("cd" * 32)
_LENGTH = struct.Struct(">I")
SONTEX_ID = "21771942"
def _canonical_frame(*, access_number, fill, ci_field=0x7A):
    frame = bytearray([fill]) * D5_FRAME_LENGTH
    frame[0] = D5_FRAME_LENGTH - 1
    frame[10] = ci_field
    if ci_field in (0x72, 0x5B, 0x7C):
        frame[15] = access_number
    else:
        frame[11] = access_number
    return bytes(frame)


FRAME_3082 = _canonical_frame(access_number=13, fill=0x11)
FRAME_7447 = _canonical_frame(access_number=22, fill=0x22)
MONTH_2026 = date(2026, 12, 1)
MONTH_2027 = date(2027, 1, 1)


def _sontex_payload(spec):
    payload = {
        "_": "telegram",
        "driver": "sontex868",
        "id": SONTEX_ID,
        "current_consumption_hca": spec["expected"]["current_consumption_hca"],
        "consumption_at_set_date_hca": spec["expected"]["consumption_at_set_date_hca"],
        "base_hca": spec["expected"]["base_hca"],
    }
    for index in range(1, 18):
        field = f"history_{index:02d}_hca"
        payload[field] = spec["expected"].get(field, 0)
    return payload


PAYLOAD_3082 = _sontex_payload(TELEGRAM_SPECS[0])
PAYLOAD_7447 = _sontex_payload(TELEGRAM_SPECS[1])


class FakeCursor:
    def __init__(self, row=None, rows=None):
        self._row = row
        self._rows = rows if rows is not None else ([] if row is None else [row])

    def fetchone(self):
        return self._row

    def fetchall(self):
        return list(self._rows)


class FakeConn:
    def __init__(
        self,
        *,
        role="sjv_decode_d5",
        envelope=("key", b"envelope", None, None),
        driver="sontex868",
        wmbus_id=SONTEX_ID,
        meter_id=75,
        frame_3082=FRAME_3082,
        frame_7447=FRAME_7447,
        month_3082=MONTH_2026,
        month_7447=MONTH_2027,
    ):
        self.role = role
        self.envelope = envelope
        self.driver = driver
        self.wmbus_id = wmbus_id
        self.meter_id = meter_id
        self.frame_3082 = frame_3082
        self.frame_7447 = frame_7447
        self.month_3082 = month_3082
        self.month_7447 = month_7447
        self._read_only = False
        self.statements = []
        self.events = []

    @property
    def read_only(self):
        return self._read_only

    @read_only.setter
    def read_only(self, value):
        self.events.append(("read_only", bool(value)))
        self._read_only = bool(value)

    def execute(self, sql, params=None):
        text = " ".join(sql.split())
        self.statements.append((text, params))
        self.events.append(("sql", text))
        upper = text.upper()
        if upper.startswith(("INSERT", "UPDATE", "DELETE", "TRUNCATE", "ALTER", "DROP")):
            raise AssertionError("D5 issued a write")
        if "decode_queue" in text or "meter_readings" in text or "meter_hca" in text:
            raise AssertionError("D5 touched a forbidden table")
        if text == "SELECT current_user":
            return FakeCursor((self.role,))
        if "sjv_meter_aes_key_for_raw_telegram" in text:
            raise AssertionError("D5 used the general AES lookup")
        if "FROM public.raw_telegrams" in text or "FROM public.meters" in text:
            raise AssertionError("D5 used a forbidden table SELECT")
        if "sjv_decode_d5_aes_key_for_raw_telegram" in text:
            return FakeCursor(self.envelope)
        if "sjv_decode_d5_load_telegram" in text:
            telegram_id = params[0]
            if telegram_id == 3082:
                frame = self.frame_3082
                month = self.month_3082
                access_number = 13 if len(frame) > 11 else None
            elif telegram_id == 7447:
                frame = self.frame_7447
                month = self.month_7447
                access_number = 22 if len(frame) > 11 else None
            else:
                return FakeCursor(rows=[])
            if isinstance(frame, (bytes, bytearray)) and len(frame) > 15:
                ci_field = frame[10]
                access_number = frame[15] if ci_field in (0x72, 0x5B, 0x7C) else frame[11]
            row = (
                telegram_id,
                month,
                self.meter_id,
                frame,
                access_number,
                self.driver,
                self.wmbus_id,
                "SON",
                "heat_cost_allocator",
            )
            return FakeCursor(row=row, rows=[row])
        raise AssertionError("unexpected SQL")

    def close(self):
        self.events.append(("close", True))


class FakeD5Client:
    def __init__(
        self,
        *,
        fail_preflight=False,
        stdout_by_id=None,
        warning=None,
        frames=None,
    ):
        self.fail_preflight = fail_preflight
        self.stdout_by_id = stdout_by_id or {
            3082: json.dumps(PAYLOAD_3082, separators=(",", ":")),
            7447: json.dumps(PAYLOAD_7447, separators=(",", ":")),
        }
        self.frames = frames or {3082: FRAME_3082, 7447: FRAME_7447}
        self.warning = warning
        self.verified = None
        self.jsonl_lines = []
        self.preflight_calls = 0

    def verify_ready(self):
        self.preflight_calls += 1
        if self.fail_preflight:
            raise DecodeError("launcher_unavailable")
        image = object.__new__(VerifiedOfflineLauncherImage)
        object.__setattr__(image, "_image_id", TEST_IMAGE_ID)
        object.__setattr__(image, "_seal", object())
        self.verified = image
        return image

    def decode(self, jsonl_line, verified_image):
        self.jsonl_lines.append(jsonl_line)
        request = json.loads(jsonl_line)
        telegram = request["telegram"]
        telegram_id = None
        for raw_id, frame in self.frames.items():
            if telegram == frame.hex().upper():
                telegram_id = raw_id
                break
        if telegram_id is None:
            raise DecodeError("invalid_telegram")
        payload = json.loads(self.stdout_by_id[telegram_id])
        if self.warning:
            payload["warning"] = self.warning
        return 0, json.dumps(payload, separators=(",", ":")), verified_image


def _error_code(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except DecodeError as exc:
        text = str(exc)
        leaked = TEST_METER_KEY.hex() in text or TEST_METER_KEY.hex().upper() in text
        if leaked or FRAME_3082.hex() in text or FRAME_7447.hex() in text:
            raise AssertionError("secret material leaked into an error") from None
        return exc.code
    return None


class FakeLauncherServer:
    def __init__(self, directory, image_id, mode="ok", stdout=None):
        self.directory = pathlib.Path(directory)
        self.directory.chmod(0o750)
        self.socket_path = str(self.directory / "launcher.sock")
        self.image_id = image_id
        self.mode = mode
        self.stdout = stdout or json.dumps(PAYLOAD_3082, separators=(",", ":"))
        self.requests = []
        self._stop = threading.Event()
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self.socket_path)
        os.chmod(self.socket_path, 0o660)
        self._server.listen(8)
        self._server.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        self._thread.join(timeout=2)
        self._server.close()
        try:
            os.unlink(self.socket_path)
        except OSError:
            pass

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _addr = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            try:
                self._handle(conn)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def _handle(self, conn):
        conn.settimeout(1)
        header = _recv_exact(conn, 4)
        if header is None:
            return
        (length,) = _LENGTH.unpack(header)
        body = _recv_exact(conn, length)
        if body is None:
            return
        self.requests.append(body)
        request = json.loads(body.decode("utf-8"))
        request_id = request.get("request_id") if isinstance(request, dict) else ""
        is_preflight = (
            isinstance(request, dict)
            and request.get("op") == "preflight"
            and "jsonl" not in request
            and "telegram" not in request
            and "key" not in request
        )
        if is_preflight:
            identity = OTHER_IMAGE_ID if self.mode == "mismatch_preflight" else self.image_id
            response = {
                "protocol": "sjv-decode/1",
                "request_id": request_id or "",
                "status": "ok",
                "verified_image_identity": identity,
            }
            raw = json.dumps(response, separators=(",", ":"), ensure_ascii=True).encode(
                "utf-8"
            )
            conn.sendall(_LENGTH.pack(len(raw)) + raw)
            return
        identity = OTHER_IMAGE_ID if self.mode == "mismatch_image" else self.image_id
        response = {
            "protocol": "sjv-decode/1",
            "request_id": request_id or "",
            "status": "ok",
            "code": "ok",
            "verified_image_identity": identity,
            "decoder_returncode": 0,
            "decoder_stdout": self.stdout,
        }
        raw = json.dumps(response, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        conn.sendall(_LENGTH.pack(len(raw)) + raw)


def _recv_exact(conn, size):
    chunks = []
    remaining = size
    while remaining:
        chunk = conn.recv(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _write_candidate(directory, image_id, mode=0o640):
    directory = pathlib.Path(directory)
    directory.chmod(0o750)
    path = directory / "wmbusmeters-candidate-image"
    path.write_text(image_id + "\n", encoding="ascii")
    os.chmod(path, mode)
    return str(path)


class D5ClientTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.socket_dir = self.root / "decode-offline"
        self.candidate_dir = self.root / "decode-candidate"
        self.socket_dir.mkdir()
        self.socket_dir.chmod(0o750)
        self.candidate_dir.mkdir()
        self.candidate_dir.chmod(0o750)
        self.candidate_path = _write_candidate(self.candidate_dir, TEST_IMAGE_ID)
        self.server = None
        self.jsonl = _build_decode_request(FRAME_3082.hex(), TEST_METER_KEY, "sontex868")

    def tearDown(self):
        if self.server is not None:
            self.server.close()

    def _start_server(self, mode="ok"):
        self.server = FakeLauncherServer(self.socket_dir, TEST_IMAGE_ID, mode=mode)
        return self.server

    def _client(self, **overrides):
        uid = os.getuid()
        gid = os.getgid()
        values = {
            "socket_path": str(self.socket_dir / "launcher.sock"),
            "candidate_path": self.candidate_path,
            "launcher_uid": uid,
            "launcher_gid": gid,
            "socket_uid": uid,
            "socket_gid": gid,
            "candidate_uid": uid,
            "candidate_gid": gid,
        }
        values.update(overrides)
        return _isolated_d5_launcher_client(**values)

    def test_offline_client_constructor_takes_no_socket(self):
        parameters = inspect.signature(OfflineLauncherClient.__init__).parameters
        self.assertEqual(tuple(parameters), ("self",))
        with self.assertRaises(TypeError):
            OfflineLauncherClient(socket_path="/tmp/other.sock")

    def test_live_offline_client_refuses_non_d5_process(self):
        if os.getuid() == 11012 and os.getgid() == 11012:
            self.skipTest("running as the D5 account")
        self.assertEqual(_error_code(OfflineLauncherClient), "client_unauthorized")

    def test_isolated_client_refuses_production_and_live_offline_paths(self):
        from decode_launcher.identity import DEFAULT_CANDIDATE_FILE, DEFAULT_OFFLINE_SOCKET
        from decode_launcher.identity import DEFAULT_PIN_FILE, DEFAULT_PRODUCTION_SOCKET
        from decode_launcher.policy import OFFLINE_POLICY, PRODUCTION_POLICY

        self.assertEqual(
            _error_code(
                _isolated_d5_launcher_client,
                socket_path=DEFAULT_PRODUCTION_SOCKET,
                candidate_path=self.candidate_path,
                launcher_uid=os.getuid(),
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                candidate_uid=os.getuid(),
                candidate_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        self.assertEqual(
            _error_code(
                _isolated_d5_launcher_client,
                socket_path=str(self.socket_dir / "launcher.sock"),
                candidate_path=DEFAULT_PIN_FILE,
                launcher_uid=os.getuid(),
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                candidate_uid=os.getuid(),
                candidate_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        self.assertEqual(
            _error_code(
                _isolated_d5_launcher_client,
                socket_path=str(self.socket_dir / "launcher.sock"),
                candidate_path=self.candidate_path,
                launcher_uid=PRODUCTION_POLICY.launcher_uid,
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                candidate_uid=os.getuid(),
                candidate_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        self.assertEqual(
            _error_code(
                _isolated_d5_launcher_client,
                socket_path=DEFAULT_OFFLINE_SOCKET,
                candidate_path=self.candidate_path,
                launcher_uid=os.getuid(),
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                candidate_uid=os.getuid(),
                candidate_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        self.assertEqual(
            _error_code(
                _isolated_d5_launcher_client,
                socket_path=str(self.socket_dir / "launcher.sock"),
                candidate_path=DEFAULT_CANDIDATE_FILE,
                launcher_uid=os.getuid(),
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                candidate_uid=os.getuid(),
                candidate_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        self.assertEqual(OFFLINE_POLICY.launcher_socket, DEFAULT_OFFLINE_SOCKET)

    def test_offline_socket_can_appear_after_startup_delay(self):
        def delayed_start():
            time.sleep(0.25)
            self.server = FakeLauncherServer(self.socket_dir, TEST_IMAGE_ID)

        thread = threading.Thread(target=delayed_start, daemon=True)
        thread.start()
        client = self._client(connect_retry_s=2, connect_interval_s=0.05)
        verified = client.verify_ready()
        thread.join(timeout=2)
        self.assertEqual(verified.image_id, TEST_IMAGE_ID)
        self.assertTrue(self.server.requests)

    def test_missing_offline_socket_times_out_as_launcher_unavailable(self):
        client = self._client(connect_retry_s=0.3, connect_interval_s=0.05)
        started = time.time()
        self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        self.assertGreaterEqual(time.time() - started, 0.25)

    def test_startup_retry_is_disabled_after_successful_preflight(self):
        def delayed_start():
            time.sleep(0.25)
            self.server = FakeLauncherServer(self.socket_dir, TEST_IMAGE_ID)

        thread = threading.Thread(target=delayed_start, daemon=True)
        thread.start()
        client = self._client(connect_retry_s=2, connect_interval_s=0.05)
        verified = client.verify_ready()
        thread.join(timeout=2)
        self.assertEqual(verified.image_id, TEST_IMAGE_ID)
        self.server.close()
        self.server = None
        started = time.time()
        self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        self.assertLess(time.time() - started, 1)

    def test_wrong_offline_server_uid_or_gid_is_not_retried(self):
        self._start_server()
        uid_client = self._client(
            launcher_uid=os.getuid() + 1,
            connect_retry_s=2,
            connect_interval_s=0.05,
        )
        started = time.time()
        self.assertEqual(_error_code(uid_client.verify_ready), "client_unauthorized")
        self.assertLess(time.time() - started, 1)
        gid_client = self._client(
            launcher_gid=os.getgid() + 1,
            connect_retry_s=2,
            connect_interval_s=0.05,
        )
        started = time.time()
        self.assertEqual(_error_code(gid_client.verify_ready), "client_unauthorized")
        self.assertLess(time.time() - started, 1)
        self.assertEqual(self.server.requests, [])

    def test_invalid_offline_image_identity_is_not_retried(self):
        self._start_server(mode="mismatch_preflight")
        client = self._client(connect_retry_s=2, connect_interval_s=0.05)
        started = time.time()
        self.assertEqual(_error_code(client.verify_ready), "image_identity_mismatch")
        self.assertLess(time.time() - started, 1)
        self.assertTrue(self.server.requests)

    def test_unsafe_offline_directory_with_missing_socket_fails_immediately(self):
        unsafe_dir = self.root / "unsafe-offline"
        unsafe_dir.mkdir()
        unsafe_dir.chmod(0o777)
        client = self._client(
            socket_path=str(unsafe_dir / "launcher.sock"),
            connect_retry_s=2,
            connect_interval_s=0.05,
        )
        started = time.time()
        self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        self.assertLess(time.time() - started, 1)

    def test_offline_directory_symlink_with_missing_socket_is_refused(self):
        real_dir = self.root / "offline-real"
        real_dir.mkdir()
        real_dir.chmod(0o750)
        link_dir = self.root / "offline-link"
        link_dir.symlink_to(real_dir)
        client = self._client(
            socket_path=str(link_dir / "launcher.sock"),
            connect_retry_s=2,
            connect_interval_s=0.05,
        )
        started = time.time()
        self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        self.assertLess(time.time() - started, 1)
        self.assertFalse(os.path.lexists(link_dir / "launcher.sock"))

    def test_offline_startup_retry_rejects_non_finite_timeout_and_interval(self):
        for retry_s in (float("nan"), float("inf"), float("-inf")):
            self.assertEqual(
                _error_code(self._client, connect_retry_s=retry_s),
                "decoder_unverified",
            )
        for interval_s in (float("nan"), float("inf"), float("-inf")):
            self.assertEqual(
                _error_code(self._client, connect_interval_s=interval_s),
                "decoder_unverified",
            )

    def test_offline_connect_timeout_is_capped_by_remaining_startup_deadline(self):
        socket_path = str(self.socket_dir / "launcher.sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(socket_path)
        os.chmod(socket_path, 0o660)
        client = self._client(
            request_timeout_s=5,
            connect_retry_s=0.3,
            connect_interval_s=0.05,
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
            self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        finally:
            socket.socket.settimeout = original_settimeout
            socket.socket.connect = original_connect
            server.close()
            try:
                os.unlink(socket_path)
            except OSError:
                pass
        elapsed = time.monotonic() - started
        self.assertTrue(recorded)
        self.assertLessEqual(recorded[-1], 0.3)
        self.assertLess(recorded[-1], 5)
        self.assertLess(elapsed, 1.5)

    def test_offline_client_does_not_start_another_connect_after_startup_deadline(self):
        socket_path = str(self.socket_dir / "launcher.sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(socket_path)
        os.chmod(socket_path, 0o660)
        client = self._client(
            request_timeout_s=5,
            connect_retry_s=0.25,
            connect_interval_s=0.05,
        )
        attempts = []
        original_connect = client._connect
        original_socket_connect = socket.socket.connect

        def tracking_connect(timeout_s=None):
            attempts.append(time.monotonic())
            return original_connect(timeout_s)

        def blocking_connect(sock, path):
            timeout = sock.gettimeout()
            time.sleep(timeout if timeout is not None else 1)
            raise TimeoutError()

        client._connect = tracking_connect
        socket.socket.connect = blocking_connect
        started = time.monotonic()
        deadline = started + 0.25
        try:
            self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        finally:
            socket.socket.connect = original_socket_connect
            server.close()
            try:
                os.unlink(socket_path)
            except OSError:
                pass
        self.assertTrue(attempts)
        self.assertLessEqual(attempts[-1], deadline + 0.05)
        self.assertTrue(all(started_at <= deadline + 0.05 for started_at in attempts))
        later = [started_at for started_at in attempts if started_at > deadline + 0.05]
        self.assertEqual(later, [])

    def test_production_launcher_and_pin_stay_separate_from_d5_retry(self):
        from decode_launcher.identity import DEFAULT_PIN_FILE, DEFAULT_PRODUCTION_SOCKET
        from decode_launcher.policy import OFFLINE_POLICY, PRODUCTION_POLICY
        from sjv_decode.launcher_client import (
            ProductionLauncherClient,
            _isolated_launcher_client,
        )

        self.assertNotEqual(
            PRODUCTION_POLICY.launcher_socket, OFFLINE_POLICY.launcher_socket
        )
        self.assertNotEqual(PRODUCTION_POLICY.identity_file, OFFLINE_POLICY.identity_file)
        production_source = (
            REPO_ROOT / "app/backend/sjv_decode/launcher_client.py"
        ).read_text(encoding="utf-8")
        self.assertIn("if production and connect_retry_s:", production_source)
        self.assertNotIn("OFFLINE_POLICY", production_source)
        pin_dir = self.root / "decode-pin"
        pin_dir.mkdir()
        pin_dir.chmod(0o750)
        pin_path = pin_dir / "wmbusmeters-image"
        pin_path.write_text(TEST_IMAGE_ID + "\n", encoding="ascii")
        os.chmod(pin_path, 0o640)
        client = _isolated_launcher_client(
            socket_path=str(self.socket_dir / "missing-production.sock"),
            pin_path=str(pin_path),
            launcher_uid=os.getuid(),
            launcher_gid=os.getgid(),
            socket_uid=os.getuid(),
            socket_gid=os.getgid(),
            pin_uid=os.getuid(),
            pin_gid=os.getgid(),
        )
        started = time.time()
        self.assertEqual(_error_code(client.verify_ready), "launcher_unavailable")
        self.assertLess(time.time() - started, 1)
        self.assertEqual(
            _error_code(
                _isolated_d5_launcher_client,
                socket_path=DEFAULT_PRODUCTION_SOCKET,
                candidate_path=self.candidate_path,
                launcher_uid=os.getuid(),
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                candidate_uid=os.getuid(),
                candidate_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        self.assertEqual(
            _error_code(
                _isolated_launcher_client,
                socket_path=str(self.socket_dir / "launcher.sock"),
                pin_path=DEFAULT_PIN_FILE,
                launcher_uid=os.getuid(),
                launcher_gid=os.getgid(),
                socket_uid=os.getuid(),
                socket_gid=os.getgid(),
                pin_uid=os.getuid(),
                pin_gid=os.getgid(),
            ),
            "decoder_unverified",
        )
        parameters = inspect.signature(ProductionLauncherClient.__init__).parameters
        self.assertEqual(tuple(parameters), ("self",))

    def test_missing_candidate_is_refused_before_decode(self):
        self._start_server()
        client = self._client(candidate_path=str(self.candidate_dir / "missing"))
        self.assertEqual(_error_code(client.verify_ready), "candidate_identity_missing")

    def test_preflight_has_no_jsonl_or_key(self):
        self._start_server()
        client = self._client()
        verified = client.verify_ready()
        self.assertEqual(verified.image_id, TEST_IMAGE_ID)
        request = json.loads(self.server.requests[0].decode("utf-8"))
        self.assertEqual(request["op"], "preflight")
        self.assertNotIn("jsonl", request)
        self.assertNotIn("telegram", request)
        self.assertNotIn("key", request)

    def test_decode_sends_jsonl_only_after_preflight(self):
        self._start_server()
        client = self._client()
        verified = client.verify_ready()
        returncode, stdout, decoded = client.decode(self.jsonl, verified)
        self.assertEqual(returncode, 0)
        self.assertEqual(decoded.image_id, TEST_IMAGE_ID)
        self.assertIn("sontex868", stdout)
        decode_request = json.loads(self.server.requests[1].decode("utf-8"))
        self.assertIn("jsonl", decode_request)
        self.assertNotIn("op", decode_request)

    def test_production_client_source_stays_offline_free(self):
        source = (REPO_ROOT / "app/backend/sjv_decode/launcher_client.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("OFFLINE_POLICY", source)
        self.assertNotIn("decode-offline", source)
        offline = (REPO_ROOT / "app/backend/sjv_decode/offline_client.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("OFFLINE_POLICY", offline)
        self.assertIn("/docker-data/infrastructure-sjv/decode-offline/launcher.sock", 
                      (REPO_ROOT / "app/decode_launcher/identity.py").read_text(encoding="utf-8"))
        self.assertNotIn("docker.sock", offline)
        self.assertNotIn("logging", offline)
        d5_source = (REPO_ROOT / "app/backend/sjv_decode/d5.py").read_text(encoding="utf-8")
        self.assertIn("load_d5_kek()", d5_source)
        self.assertIn("load_d5_kek", d5_source)
        self.assertNotIn("load_kek()", d5_source)
        self.assertNotIn(", load_kek", d5_source)
        self.assertNotIn("import load_kek", d5_source)
        self.assertNotIn("APP_KEK_PATH", d5_source)
        self.assertNotIn("/docker-data/infrastructure-sjv/secrets/app-kek", d5_source)
        decode_source = (REPO_ROOT / "app/backend/sjv_decode/decode.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("load_kek()", decode_source)
        self.assertNotIn("load_d5_kek", decode_source)
        self.assertNotIn("CREDENTIALS_DIRECTORY", decode_source)
        lookup_source = (REPO_ROOT / "app/backend/sjv_keys/lookup.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("sjv_meter_aes_key_for_raw_telegram", lookup_source)
        self.assertIn("sjv_decode_d5_aes_key_for_raw_telegram", lookup_source)
        self.assertIn("lookup_decode_d5_meter_aes_key_enc", d5_source)
        self.assertNotIn("lookup_meter_aes_key_enc", d5_source)
        self.assertNotIn("sjv_meter_aes_key_for_raw_telegram", d5_source)
        self.assertNotIn("FROM public.raw_telegrams", d5_source)
        self.assertNotIn("FROM public.meters", d5_source)
        self.assertNotIn("meter_aes_keys", d5_source)
        self.assertNotIn("decode_raw_telegram", d5_source)
        self.assertNotIn("ProductionLauncherClient", d5_source)
        self.assertNotIn("docker.sock", d5_source)
        self.assertNotIn("logging", d5_source)

    def test_public_package_does_not_export_d5(self):
        import sjv_decode

        self.assertFalse(hasattr(sjv_decode, "validate_offline_sontex_telegrams"))
        self.assertFalse(hasattr(sjv_decode, "OfflineLauncherClient"))
        self.assertNotIn("validate_offline_sontex_telegrams", sjv_decode.__all__)

    def test_production_verified_image_cannot_be_used_as_d5(self):
        with self.assertRaises(DecodeError):
            require_verified_offline_image(object())
        with self.assertRaises(DecodeError):
            VerifiedOfflineLauncherImage()


class D5ValidationTest(unittest.TestCase):
    def setUp(self):
        self.env_patch = patch.dict(os.environ)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        os.environ.pop("CREDENTIALS_DIRECTORY", None)

    def _run(self, conn, client):
        def forbid_production_kek(path=APP_KEK_PATH):
            raise AssertionError("D5 validation must mock load_d5_kek()")

        with patch("sjv_decode.d5.OfflineLauncherClient", return_value=client), patch(
            "sjv_decode.offline_client.require_verified_offline_image",
            side_effect=lambda value: value,
        ), patch(
            "sjv_decode.d5.require_verified_offline_image",
            side_effect=lambda value: value,
        ), patch(
            "sjv_decode.d5.load_d5_kek",
            return_value=b"k" * 32,
        ) as load_d5_kek_mock, patch(
            "sjv_keys.meter_key.load_kek",
            side_effect=forbid_production_kek,
        ), patch(
            "sjv_decode.d5.decrypt_meter_key",
            return_value=TEST_METER_KEY,
        ):
            result = validate_offline_sontex_telegrams(conn)
            self.assertTrue(load_d5_kek_mock.called)
            return result

    def test_read_only_is_set_before_any_sql(self):
        conn = FakeConn()
        client = FakeD5Client()
        self._run(conn, client)
        self.assertGreaterEqual(len(conn.events), 2)
        self.assertEqual(conn.events[0], ("read_only", True))
        self.assertEqual(conn.events[1], ("sql", "SELECT current_user"))
        self.assertTrue(all(event[0] != "sql" for event in conn.events[:1]))

    def test_failed_read_only_runs_no_sql(self):
        class ReadOnlyFailConn(FakeConn):
            @property
            def read_only(self):
                return False

            @read_only.setter
            def read_only(self, value):
                raise RuntimeError("cannot set read-only")

        conn = ReadOnlyFailConn()
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "permission_denied")
        self.assertEqual(conn.statements, [])
        self.assertEqual(conn.events, [])
        self.assertEqual(client.preflight_calls, 0)

    def test_read_only_not_true_runs_no_sql(self):
        class ReadOnlyIgnoredConn(FakeConn):
            @property
            def read_only(self):
                return False

            @read_only.setter
            def read_only(self, value):
                self.events.append(("read_only", bool(value)))

        conn = ReadOnlyIgnoredConn()
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "permission_denied")
        self.assertEqual(conn.statements, [])
        self.assertEqual(conn.events, [("read_only", True)])
        self.assertEqual(client.preflight_calls, 0)

    def test_failed_preflight_happens_before_aes_lookup(self):
        conn = FakeConn()
        client = FakeD5Client(fail_preflight=True)
        self.assertEqual(_error_code(self._run, conn, client), "launcher_unavailable")
        self.assertEqual(conn.events[0], ("read_only", True))
        self.assertEqual([item[0] for item in conn.statements], ["SELECT current_user"])
        self.assertFalse(
            any(
                "sjv_decode_d5_aes_key_for_raw_telegram" in item[0]
                or "sjv_meter_aes_key_for_raw_telegram" in item[0]
                for item in conn.statements
            )
        )
        self.assertFalse(
            any("sjv_decode_d5_load_telegram" in item[0] for item in conn.statements)
        )
        self.assertFalse(any("FROM public.raw_telegrams" in item[0] for item in conn.statements))
        self.assertEqual(client.jsonl_lines, [])

    def test_worker_role_is_refused_before_preflight(self):
        conn = FakeConn(role="sjv_worker")
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "permission_denied")
        self.assertEqual(client.preflight_calls, 0)

    def test_both_telegrams_are_validated_separately(self):
        conn = FakeConn()
        client = FakeD5Client()
        results = self._run(conn, client)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].raw_telegram_id, 3082)
        self.assertEqual(results[1].raw_telegram_id, 7447)
        self.assertEqual(results[0].access_number, 13)
        self.assertEqual(results[1].access_number, 22)
        self.assertEqual(results[0].payload["current_consumption_hca"], 221)
        self.assertEqual(results[1].payload["current_consumption_hca"], 0)
        self.assertEqual(results[0].payload["history_17_hca"], 188)
        self.assertEqual(results[1].payload["history_17_hca"], 221)
        self.assertTrue(results[0].complete)
        self.assertTrue(results[1].complete)
        self.assertFalse(results[0].eligible_for_storage)
        self.assertFalse(results[1].eligible_for_storage)
        self.assertEqual(client.preflight_calls, 1)
        self.assertEqual(len(client.jsonl_lines), 2)
        first = json.loads(client.jsonl_lines[0])
        second = json.loads(client.jsonl_lines[1])
        self.assertEqual(first["format"], "wmbus")
        self.assertEqual(second["driver"], "sontex868")
        self.assertNotEqual(first["telegram"], second["telegram"])
        public_first = public_result(results[0])
        public_second = public_result(results[1])
        dumped = json.dumps({"telegram_3082": public_first, "telegram_7447": public_second})
        self.assertNotIn(FRAME_3082.hex(), dumped)
        self.assertNotIn(TEST_METER_KEY.hex(), dumped)
        self.assertNotEqual(public_first["raw_telegram_id"], public_second["raw_telegram_id"])
        writes = [
            item[0]
            for item in conn.statements
            if item[0].split()[0] in {"INSERT", "UPDATE", "DELETE"}
        ]
        self.assertEqual(writes, [])
        self.assertTrue(
            any("sjv_decode_d5_load_telegram" in item[0] for item in conn.statements)
        )
        self.assertTrue(
            any(
                "sjv_decode_d5_aes_key_for_raw_telegram" in item[0]
                for item in conn.statements
            )
        )
        self.assertFalse(
            any("sjv_meter_aes_key_for_raw_telegram" in item[0] for item in conn.statements)
        )

    def test_warning_rejects_candidate(self):
        conn = FakeConn()
        client = FakeD5Client(warning="telegram only partially decoded (78 of 101 bytes)")
        self.assertEqual(_error_code(self._run, conn, client), "incomplete_decode")
        writes = [
            item[0]
            for item in conn.statements
            if item[0].split()[0] in {"INSERT", "UPDATE", "DELETE"}
        ]
        self.assertEqual(writes, [])

    def test_decoder_error_does_not_write(self):
        conn = FakeConn()
        client = FakeD5Client()
        client.decode = lambda *_args, **_kwargs: (_ for _ in ()).throw(
            DecodeError("decode_failed")
        )
        self.assertEqual(_error_code(self._run, conn, client), "decode_failed")
        writes = [
            item[0]
            for item in conn.statements
            if item[0].split()[0] in {"INSERT", "UPDATE", "DELETE"}
        ]
        self.assertEqual(writes, [])

    def test_wrong_hca_value_is_rejected(self):
        conn = FakeConn()
        bad = dict(PAYLOAD_3082)
        bad["current_consumption_hca"] = 220
        client = FakeD5Client(
            stdout_by_id={
                3082: json.dumps(bad, separators=(",", ":")),
                7447: json.dumps(PAYLOAD_7447, separators=(",", ":")),
            }
        )
        self.assertEqual(_error_code(self._run, conn, client), "unexpected_sontex_value")

    def test_short_frame_is_rejected(self):
        conn = FakeConn(frame_3082=b"\x11" * 190)
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "invalid_telegram")

    def test_telegram_3082_requires_access_number_13(self):
        self.assertEqual(TELEGRAM_SPECS[0]["raw_telegram_id"], 3082)
        self.assertEqual(TELEGRAM_SPECS[0]["access_number"], 13)
        conn = FakeConn()
        client = FakeD5Client()
        results = self._run(conn, client)
        self.assertEqual(results[0].raw_telegram_id, 3082)
        self.assertEqual(results[0].access_number, 13)
        self.assertEqual(FRAME_3082[11], 13)

    def test_telegram_7447_requires_access_number_22(self):
        self.assertEqual(TELEGRAM_SPECS[1]["raw_telegram_id"], 7447)
        self.assertEqual(TELEGRAM_SPECS[1]["access_number"], 22)
        conn = FakeConn()
        client = FakeD5Client()
        results = self._run(conn, client)
        self.assertEqual(results[1].raw_telegram_id, 7447)
        self.assertEqual(results[1].access_number, 22)
        self.assertEqual(FRAME_7447[11], 22)

    def test_wrong_access_number_is_rejected(self):
        conn = FakeConn(frame_3082=_canonical_frame(access_number=12, fill=0x11))
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "identity_mismatch")

    def test_wrong_access_number_on_7447_is_rejected(self):
        conn = FakeConn(frame_7447=_canonical_frame(access_number=21, fill=0x22))
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "identity_mismatch")

    def test_long_header_access_number_is_read_from_canonical_frame(self):
        frame_3082 = bytearray(_canonical_frame(access_number=13, fill=0x11, ci_field=0x72))
        frame_7447 = bytearray(_canonical_frame(access_number=22, fill=0x22, ci_field=0x72))
        frame_3082[11] = 99
        frame_7447[11] = 98
        self.assertEqual(frame_3082[10], 0x72)
        self.assertEqual(frame_7447[10], 0x72)
        self.assertEqual(frame_3082[15], 13)
        self.assertEqual(frame_7447[15], 22)
        self.assertNotEqual(frame_3082[11], 13)
        self.assertNotEqual(frame_7447[11], 22)
        conn = FakeConn(frame_3082=bytes(frame_3082), frame_7447=bytes(frame_7447))
        client = FakeD5Client(frames={3082: bytes(frame_3082), 7447: bytes(frame_7447)})
        results = self._run(conn, client)
        self.assertEqual(results[0].raw_telegram_id, 3082)
        self.assertEqual(results[1].raw_telegram_id, 7447)
        self.assertEqual(results[0].access_number, 13)
        self.assertEqual(results[1].access_number, 22)

    def test_long_header_wrong_offset_value_is_rejected(self):
        frame_3082 = bytearray(_canonical_frame(access_number=13, fill=0x11, ci_field=0x72))
        frame_3082[15] = 12
        frame_3082[11] = 13
        conn = FakeConn(frame_3082=bytes(frame_3082))
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "identity_mismatch")

    def test_wrong_meter_identity_is_rejected(self):
        conn = FakeConn(wmbus_id="00000000")
        client = FakeD5Client()
        self.assertEqual(_error_code(self._run, conn, client), "identity_mismatch")

    def test_database_url_must_name_d5(self):
        self.assertEqual(
            _error_code(
                require_d5_login_url,
                "postgresql://sjv_worker:secret@sjv-postgresql:5432/sjv",
            ),
            "database_login_rejected",
        )
        self.assertEqual(
            require_d5_login_url("postgresql://sjv_decode_d5:secret@db:5432/sjv"),
            "sjv_decode_d5",
        )

    def test_url_file_must_be_restricted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "database-url"
            path.write_text(
                "postgresql://sjv_decode_d5:secret@db:5432/sjv\n", encoding="utf-8"
            )
            os.chmod(path, 0o644)
            self.assertEqual(
                _error_code(load_database_url, url_file=str(path)),
                "database_url_permissions",
            )


def _meter_key_code(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except MeterKeyError as exc:
        text = str(exc)
        if "\x11" * 8 in text:
            raise AssertionError("secret material leaked into an error") from None
        return exc.code
    return None


def _forbid_production_kek_path(path=APP_KEK_PATH):
    if os.fspath(path) == APP_KEK_PATH:
        raise AssertionError("test opened the production KEK path")
    return load_kek(path)


class D5KekCredentialTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env_patch = patch.dict(os.environ)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        os.environ.pop("CREDENTIALS_DIRECTORY", None)
        self.cred_dir = pathlib.Path(self.temp.name) / "credentials"
        self.cred_dir.mkdir()
        self.fallback_dir = pathlib.Path(self.temp.name) / "secrets"
        self.fallback_dir.mkdir()
        self.kek = b"\x11" * 32
        self.other_kek = b"\x22" * 32

    def _write_credential(self, data, mode=0o400):
        path = self.cred_dir / "app-kek"
        path.write_bytes(data)
        os.chmod(path, mode)
        return path

    def _write_fallback(self):
        path = self.fallback_dir / "app-kek"
        path.write_bytes(self.other_kek)
        os.chmod(path, 0o600)
        return path

    def test_missing_credentials_directory_is_refused(self):
        os.environ.pop("CREDENTIALS_DIRECTORY", None)
        with patch("sjv_keys.meter_key.load_kek", side_effect=_forbid_production_kek_path):
            self.assertEqual(_meter_key_code(load_d5_kek), "missing_kek")

    def test_empty_credentials_directory_is_refused(self):
        os.environ["CREDENTIALS_DIRECTORY"] = ""
        with patch("sjv_keys.meter_key.load_kek", side_effect=_forbid_production_kek_path):
            self.assertEqual(_meter_key_code(load_d5_kek), "missing_kek")

    def test_missing_credential_is_refused(self):
        os.environ["CREDENTIALS_DIRECTORY"] = str(self.cred_dir)
        self.assertEqual(_meter_key_code(load_d5_kek), "missing_kek")

    def test_symlink_size_and_mode_are_refused(self):
        target = self.cred_dir / "real-kek"
        target.write_bytes(self.kek)
        os.chmod(target, 0o400)
        link = self.cred_dir / "app-kek"
        link.symlink_to(target)
        os.environ["CREDENTIALS_DIRECTORY"] = str(self.cred_dir)
        self.assertEqual(_meter_key_code(load_d5_kek), "kek_not_file")
        link.unlink()
        self._write_credential(b"\x11" * 31, 0o400)
        self.assertEqual(_meter_key_code(load_d5_kek), "invalid_kek")
        self._write_credential(self.kek, 0o644)
        self.assertEqual(_meter_key_code(load_d5_kek), "kek_permissions")

    def test_valid_credential_is_loaded(self):
        os.environ["CREDENTIALS_DIRECTORY"] = str(self.cred_dir)
        self._write_credential(self.kek, 0o400)
        self.assertTrue(load_d5_kek() == self.kek)
        self._write_credential(self.kek, 0o600)
        self.assertTrue(load_d5_kek() == self.kek)

    def test_d5_does_not_fall_back_to_app_kek_path(self):
        fallback = self._write_fallback()
        self.assertTrue(load_kek(fallback) == self.other_kek)
        self.assertEqual(APP_KEK_PATH, "/docker-data/infrastructure-sjv/secrets/app-kek")
        opened = []
        real_open = os.open

        def tracking_open(path, flags, *args, **kwargs):
            opened.append(os.fspath(path))
            return real_open(path, flags, *args, **kwargs)

        with patch("sjv_keys.meter_key.os.open", side_effect=tracking_open):
            os.environ.pop("CREDENTIALS_DIRECTORY", None)
            self.assertEqual(_meter_key_code(load_d5_kek), "missing_kek")
            os.environ["CREDENTIALS_DIRECTORY"] = str(self.cred_dir)
            self.assertEqual(_meter_key_code(load_d5_kek), "missing_kek")
            self._write_credential(self.kek, 0o400)
            loaded = load_d5_kek()
        self.assertTrue(loaded == self.kek)
        self.assertFalse(loaded == self.other_kek)
        self.assertNotIn(APP_KEK_PATH, opened)
        self.assertNotIn(str(fallback), opened)

    def _validate_without_kek_mock(self, conn, client):
        with patch("sjv_decode.d5.OfflineLauncherClient", return_value=client), patch(
            "sjv_decode.offline_client.require_verified_offline_image",
            side_effect=lambda value: value,
        ), patch(
            "sjv_decode.d5.require_verified_offline_image",
            side_effect=lambda value: value,
        ), patch(
            "sjv_decode.d5.decrypt_meter_key",
            return_value=TEST_METER_KEY,
        ), patch(
            "sjv_keys.meter_key.load_kek",
            side_effect=_forbid_production_kek_path,
        ):
            return _error_code(validate_offline_sontex_telegrams, conn)

    def test_validation_without_credentials_directory_fails_closed(self):
        conn = FakeConn()
        client = FakeD5Client()
        os.environ.pop("CREDENTIALS_DIRECTORY", None)
        self.assertEqual(self._validate_without_kek_mock(conn, client), "missing_kek")
        self.assertEqual(client.jsonl_lines, [])

    def test_validation_without_credential_file_fails_closed(self):
        conn = FakeConn()
        client = FakeD5Client()
        os.environ["CREDENTIALS_DIRECTORY"] = str(self.cred_dir)
        self.assertEqual(self._validate_without_kek_mock(conn, client), "missing_kek")
        self.assertEqual(client.jsonl_lines, [])

    def test_production_load_kek_keeps_existing_file_checks(self):
        missing = self.fallback_dir / "missing-kek"
        self.assertEqual(_meter_key_code(load_kek, missing), "missing_kek")
        path = self._write_fallback()
        os.chmod(path, 0o644)
        self.assertEqual(_meter_key_code(load_kek, path), "kek_permissions")
        os.chmod(path, 0o600)
        self.assertTrue(load_kek(path) == self.other_kek)
        self.assertEqual(APP_KEK_PATH, "/docker-data/infrastructure-sjv/secrets/app-kek")


class D5DiagnosticPhaseTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.url_file = pathlib.Path(self.temp.name) / "database.url"
        self.secret_url = (
            "postgresql://sjv_decode_d5:SuperSecretPass@127.0.0.1:5432/sjv"
        )
        self.url_file.write_text(self.secret_url + "\n", encoding="utf-8")
        os.chmod(self.url_file, 0o600)
        self.leak = " ".join(
            (
                self.secret_url,
                FRAME_3082.hex(),
                TEST_METER_KEY.hex(),
                "aes-envelope",
                "kek-material",
                "decoder-stdout",
            )
        )

    def _assert_safe_phase(self, stderr, stdout, phase):
        self.assertEqual(stderr, f"d5_failed phase={phase}\n")
        self.assertEqual(stdout, "")
        for secret in (
            "SuperSecretPass",
            self.secret_url,
            FRAME_3082.hex(),
            FRAME_3082.hex().upper(),
            TEST_METER_KEY.hex(),
            "aes-envelope",
            "kek-material",
            "decoder-stdout",
            "Traceback",
            "RuntimeError",
            self.leak,
        ):
            self.assertNotIn(secret, stderr)
            self.assertNotIn(secret, stdout)

    def _run_main(self, conn, client, extra_patches=()):
        stdout = io.StringIO()
        stderr = io.StringIO()
        patches = [
            patch("psycopg.connect", return_value=conn),
            patch("sjv_decode.d5.OfflineLauncherClient", return_value=client),
            patch(
                "sjv_decode.offline_client.require_verified_offline_image",
                side_effect=lambda value: value,
            ),
            patch(
                "sjv_decode.d5.require_verified_offline_image",
                side_effect=lambda value: value,
            ),
            patch("sjv_decode.d5.load_d5_kek", return_value=b"k" * 32),
            patch("sjv_decode.d5.decrypt_meter_key", return_value=TEST_METER_KEY),
            patch(
                "sjv_keys.meter_key.load_kek",
                side_effect=AssertionError("D5 must not use production load_kek()"),
            ),
            patch("sys.stdout", stdout),
            patch("sys.stderr", stderr),
        ]
        patches.extend(extra_patches)
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        rc = d5_main(["--url-file", str(self.url_file)])
        return rc, stdout.getvalue(), stderr.getvalue()

    def test_database_connect_failure_reports_phase(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch(
            "psycopg.connect", side_effect=RuntimeError(self.leak)
        ), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            rc = d5_main(["--url-file", str(self.url_file)])
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr.getvalue(), stdout.getvalue(), "database_connect")

    def test_offline_preflight_failure_reports_phase(self):
        client = FakeD5Client()
        client.verify_ready = lambda: (_ for _ in ()).throw(RuntimeError(self.leak))
        rc, stdout, stderr = self._run_main(FakeConn(), client)
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "offline_launcher_preflight")

    def test_aes_lookup_failure_reports_phase(self):
        rc, stdout, stderr = self._run_main(
            FakeConn(),
            FakeD5Client(),
            extra_patches=(
                patch(
                    "sjv_decode.d5.lookup_decode_d5_meter_aes_key_enc",
                    side_effect=RuntimeError(self.leak),
                ),
            ),
        )
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "telegram_3082_aes_lookup")

    def test_kek_load_failure_reports_phase(self):
        rc, stdout, stderr = self._run_main(
            FakeConn(),
            FakeD5Client(),
            extra_patches=(
                patch("sjv_decode.d5.load_d5_kek", side_effect=RuntimeError(self.leak)),
            ),
        )
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "telegram_3082_kek_load")

    def test_key_decrypt_failure_reports_phase(self):
        rc, stdout, stderr = self._run_main(
            FakeConn(),
            FakeD5Client(),
            extra_patches=(
                patch(
                    "sjv_decode.d5.decrypt_meter_key",
                    side_effect=RuntimeError(self.leak),
                ),
            ),
        )
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "telegram_3082_key_decrypt")

    def test_launcher_decode_failure_reports_phase(self):
        client = FakeD5Client()
        client.decode = lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError(self.leak)
        )
        rc, stdout, stderr = self._run_main(FakeConn(), client)
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "telegram_3082_decode")

    def test_result_validation_failure_reports_phase(self):
        rc, stdout, stderr = self._run_main(
            FakeConn(),
            FakeD5Client(),
            extra_patches=(
                patch(
                    "sjv_decode.d5.interpret_decoder_output",
                    side_effect=RuntimeError(self.leak),
                ),
            ),
        )
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "telegram_3082_result_validation")

    def test_returned_image_identity_failure_reports_result_validation(self):
        calls = {"count": 0}

        def require_image(value):
            calls["count"] += 1
            if calls["count"] == 1:
                return value
            raise RuntimeError(self.leak)

        rc, stdout, stderr = self._run_main(
            FakeConn(),
            FakeD5Client(),
            extra_patches=(
                patch(
                    "sjv_decode.d5.require_verified_offline_image",
                    side_effect=require_image,
                ),
            ),
        )
        self.assertEqual(rc, 1)
        self.assertEqual(calls["count"], 2)
        self._assert_safe_phase(stderr, stdout, "telegram_3082_result_validation")
        self.assertNotIn("telegram_3082_decode", stderr)

    def test_second_telegram_aes_lookup_failure_reports_phase(self):
        client = FakeD5Client()
        seen = []

        def lookup(_conn, raw_telegram_id, _partition_month):
            seen.append(raw_telegram_id)
            if raw_telegram_id == 3082:
                return {
                    "key_id": "key",
                    "aes_key_enc": b"envelope",
                    "valid_from": None,
                    "valid_to": None,
                }
            raise RuntimeError(self.leak)

        rc, stdout, stderr = self._run_main(
            FakeConn(),
            client,
            extra_patches=(
                patch(
                    "sjv_decode.d5.lookup_decode_d5_meter_aes_key_enc",
                    side_effect=lookup,
                ),
            ),
        )
        self.assertEqual(rc, 1)
        self.assertEqual(seen, [3082, 7447])
        self.assertEqual(len(client.jsonl_lines), 1)
        self._assert_safe_phase(stderr, stdout, "telegram_7447_aes_lookup")
        self.assertNotIn("telegram_3082_aes_lookup", stderr)
        self.assertNotIn(FRAME_7447.hex(), stderr)
        self.assertNotIn(FRAME_7447.hex().upper(), stderr)
        self.assertNotIn(FRAME_7447.hex(), stdout)
        self.assertNotIn(self.secret_url, stderr)
        self.assertNotIn("SuperSecretPass", stderr)

    def test_result_serialization_failure_reports_phase(self):
        rc, stdout, stderr = self._run_main(
            FakeConn(),
            FakeD5Client(),
            extra_patches=(
                patch("sjv_decode.d5.public_result", side_effect=RuntimeError(self.leak)),
            ),
        )
        self.assertEqual(rc, 1)
        self._assert_safe_phase(stderr, stdout, "result_serialization")

    def test_decode_error_keeps_existing_code(self):
        client = FakeD5Client(fail_preflight=True)
        rc, stdout, stderr = self._run_main(FakeConn(), client)
        self.assertEqual(rc, 1)
        self.assertEqual(stderr, "launcher_unavailable\n")
        self.assertEqual(stdout, "")
        self.assertNotIn("phase=", stderr)
        self.assertNotIn(self.leak, stderr)
        self.assertNotIn(FRAME_3082.hex(), stderr)

    def test_successful_main_keeps_public_output(self):
        conn = FakeConn()
        client = FakeD5Client()
        rc, stdout, stderr = self._run_main(conn, client)
        self.assertEqual(rc, 0)
        self.assertEqual(stderr, "")
        payload = json.loads(stdout)
        self.assertEqual(tuple(payload), ("telegram_3082", "telegram_7447"))
        self.assertNotIn("phase=", stdout)
        self.assertNotIn(FRAME_3082.hex(), stdout)
        self.assertNotIn(TEST_METER_KEY.hex(), stdout)
        self.assertEqual(payload["telegram_3082"]["raw_telegram_id"], 3082)
        self.assertEqual(payload["telegram_7447"]["raw_telegram_id"], 7447)
        self.assertFalse(payload["telegram_3082"]["eligible_for_storage"])
        writes = [
            item[0]
            for item in conn.statements
            if item[0].split()[0] in {"INSERT", "UPDATE", "DELETE"}
        ]
        self.assertEqual(writes, [])


if __name__ == "__main__":
    unittest.main()
