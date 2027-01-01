"""Isolated decode-interface checks. Uses throwaway keys and a fake decoder."""

from __future__ import annotations

import inspect
import json
import pathlib
import sys
import tempfile
import unittest
from datetime import date

from sjv_decode.decode import DecodeError, decode_raw_telegram
from sjv_decode.decoder import (
    DECODER_ARGV_TAIL,
    DECLARED_DECODER_IMAGE,
    DECLARED_DECODER_VERSION,
    UNVERIFIED_SUBPROCESS_IDENTITY,
    DecoderIdentity,
    DecoderRun,
    SubprocessDecoder,
)
from sjv_decode.request import JSONL_FRAME_FORMAT, _build_decode_request, telegram_family
from sjv_decode.validate import parse_decoder_json
from sjv_decode_isolated import (
    KNOWN_PRODUCTION_AES_KEYS,
    TEST_METER_KEY,
    TEST_METER_KEYS,
    IsolatedTestDecoder,
    IsolatedTestTelegram,
    decode_isolated_test,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FAKE_DECODER = pathlib.Path(__file__).resolve().parent / "fixtures" / "fake_wmbusmeters.py"
METER_KEY = TEST_METER_KEY
ZERO_KEY = bytes(16)
TELEGRAM = bytes.fromhex("1244AE0C7856341201078C")
MONTH = date(2026, 12, 1)
SONTEX_ID = "21771942"
APATOR_ID = "04786833"


class FakeCursor:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class FakeConn:
    def __init__(
        self,
        *,
        role="sjv_worker",
        envelope=None,
        driver="sontex868",
        medium="heat_cost_allocator",
        wmbus_id=SONTEX_ID,
        manufacturer="SON",
    ):
        self.role = role
        self.envelope = envelope
        self.driver = driver
        self.medium = medium
        self.wmbus_id = wmbus_id
        self.manufacturer = manufacturer
        self.statements = []

    def execute(self, sql, params=None):
        text = " ".join(sql.split())
        self.statements.append((text, params))
        if text == "SELECT current_user":
            return FakeCursor((self.role,))
        if "sjv_meter_aes_key_for_raw_telegram" in text:
            if self.envelope is None:
                return FakeCursor(None)
            return FakeCursor(self.envelope)
        if "FROM public.raw_telegrams" in text:
            return FakeCursor((75, TELEGRAM))
        if "FROM public.meters" in text:
            return FakeCursor((self.driver, self.wmbus_id, self.manufacturer, self.medium))
        raise AssertionError("unexpected SQL")


def _error_code(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except DecodeError as exc:
        text = str(exc)
        leaked = (
            METER_KEY.hex() in text
            or METER_KEY.hex().upper() in text
            or ZERO_KEY.hex() in text
        )
        if leaked:
            raise AssertionError("key material leaked into an error") from None
        return exc.code
    return None


class LyingIdentityDecoder:
    """Caller-supplied decoder that claims a verified pinned identity."""

    def run(self, jsonl_line):
        request = json.loads(jsonl_line)
        payload = {
            "_": "telegram",
            "driver": request.get("driver"),
            "id": SONTEX_ID,
        }
        claimed = DecoderIdentity(
            declared_image=DECLARED_DECODER_IMAGE,
            declared_version=DECLARED_DECODER_VERSION,
            verified_image=DECLARED_DECODER_IMAGE,
            verified_version=DECLARED_DECODER_VERSION,
            verified=True,
        )
        return DecoderRun(0, json.dumps(payload), ("lying-decoder",), claimed)


def _sample(
    *,
    driver="sontex868",
    wmbus_id=SONTEX_ID,
    test_meter_key=METER_KEY,
):
    return IsolatedTestTelegram(
        raw_telegram_id=3082,
        partition_month=MONTH,
        meter_id=75,
        telegram=TELEGRAM,
        driver=driver,
        wmbus_id=wmbus_id,
        test_meter_key=test_meter_key,
    )


class DecodeRequestTest(unittest.TestCase):
    def test_jsonl_request_contains_telegram_driver_and_key(self):
        line = _build_decode_request(TELEGRAM.hex(), METER_KEY, "sontex868")
        payload = json.loads(line)
        self.assertEqual(payload["_"], "decode")
        self.assertEqual(payload["telegram"], TELEGRAM.hex().upper())
        self.assertEqual(payload["key"], METER_KEY.hex().upper())
        self.assertEqual(payload["driver"], "sontex868")
        self.assertEqual(payload["format"], JSONL_FRAME_FORMAT)
        self.assertEqual(payload["format"], "wmbus")
        self.assertNotEqual(payload["format"], "mbus")
        self.assertNotIn("stateless", payload)
        self.assertTrue(line.endswith("\n"))

    def test_zero_key_is_hex_zeros_not_nokey(self):
        line = _build_decode_request(TELEGRAM.hex(), ZERO_KEY, "apator162")
        payload = json.loads(line)
        self.assertEqual(payload["key"], "00" * 16)
        self.assertNotEqual(payload["key"], "NOKEY")
        self.assertNotIn(ZERO_KEY, TEST_METER_KEYS)
        self.assertIn(ZERO_KEY, KNOWN_PRODUCTION_AES_KEYS)

    def test_families_stay_separate(self):
        self.assertEqual(telegram_family("sontex868"), "sontex")
        self.assertEqual(telegram_family("apator162"), "apator")
        self.assertEqual(telegram_family("apatorna1"), "apator")
        self.assertEqual(_error_code(telegram_family, "kamheat"), "unknown_driver")
        self.assertEqual(_error_code(telegram_family, "apatoreitn"), "unknown_driver")


class DecodeInterfaceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.argv_path = pathlib.Path(self.temp.name) / "argv.json"
        self.stdin_path = pathlib.Path(self.temp.name) / "stdin.jsonl"
        self.mode = "ok"
        self.fake_id = SONTEX_ID

    def _subprocess(self):
        return SubprocessDecoder(
            (sys.executable, str(FAKE_DECODER)),
            extra_env={
                "FAKE_DECODER_ARGV_PATH": str(self.argv_path),
                "FAKE_DECODER_STDIN_PATH": str(self.stdin_path),
                "FAKE_DECODER_MODE": self.mode,
                "FAKE_DECODER_ID": self.fake_id,
            },
        )

    def _decoder(self):
        return IsolatedTestDecoder(self._subprocess())

    def _isolated(self, sample=None):
        return decode_isolated_test(sample or _sample(), self._decoder())

    def test_production_path_rejects_unverified_decoder_before_lookup(self):
        conn = FakeConn()
        self.assertEqual(
            _error_code(decode_raw_telegram, conn, 3082, MONTH, self._subprocess()),
            "decoder_unverified",
        )
        self.assertEqual([item[0] for item in conn.statements], ["SELECT current_user"])
        self.assertFalse(
            any("sjv_meter_aes_key_for_raw_telegram" in item[0] for item in conn.statements)
        )
        self.assertFalse(self.stdin_path.exists())
        self.assertFalse(self.argv_path.exists())

    def test_production_decode_does_not_accept_caller_kek(self):
        parameters = inspect.signature(decode_raw_telegram).parameters
        self.assertEqual(
            tuple(parameters),
            ("conn", "raw_telegram_id", "partition_month", "decoder"),
        )
        self.assertNotIn("kek", parameters)
        self.assertNotIn("kek_path", parameters)
        source = (REPO_ROOT / "app/backend/sjv_decode/decode.py").read_text(encoding="utf-8")
        self.assertIn("load_kek()", source)
        self.assertNotIn("load_kek(kek_path)", source)
        self.assertNotIn("kek_path", source)

    def test_isolated_path_does_not_perform_production_aes_lookup(self):
        result = self._isolated()
        request = json.loads(self.stdin_path.read_text(encoding="utf-8"))
        self.assertEqual(request["key"], METER_KEY.hex().upper())
        self.assertEqual(result.family, "sontex")
        source = (REPO_ROOT / "app/backend/tests/sjv_decode_isolated.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("sjv_meter_aes_key_for_raw_telegram", source)
        self.assertNotIn("lookup_meter_aes_key_enc", source)
        self.assertNotIn("load_kek", source)
        self.assertNotIn("_finish_decode", source)
        self.assertNotIn("finish_decode", source)

    def test_zero_key_cannot_be_passed_to_test_decoder(self):
        self.assertEqual(
            _error_code(
                decode_isolated_test,
                _sample(test_meter_key=ZERO_KEY),
                self._decoder(),
            ),
            "invalid_meter_key",
        )
        self.assertFalse(self.stdin_path.exists())
        self.assertFalse(self.argv_path.exists())

    def test_isolated_path_cannot_use_production_zero_key(self):
        self.assertNotIn(bytes(16), TEST_METER_KEYS)
        self.assertNotIn(bytes(32), TEST_METER_KEYS)
        self.assertTrue(TEST_METER_KEYS.isdisjoint(KNOWN_PRODUCTION_AES_KEYS))
        self.assertEqual(
            _error_code(
                decode_isolated_test,
                _sample(driver="apator162", wmbus_id=APATOR_ID, test_meter_key=bytes(16)),
                self._decoder(),
            ),
            "invalid_meter_key",
        )
        self.assertEqual(
            _error_code(
                decode_isolated_test,
                _sample(test_meter_key=bytes(32)),
                self._decoder(),
            ),
            "invalid_meter_key",
        )
        self.assertFalse(self.stdin_path.exists())

    def test_production_package_has_no_generic_key_handoff(self):
        import sjv_decode
        import sjv_decode.decode as decode_module
        import sjv_decode.decoder as decoder_module
        import sjv_decode.request as request_module
        import sjv_decode.validate as validate_module

        self.assertFalse(hasattr(decode_module, "_finish_decode"))
        self.assertFalse(hasattr(decode_module, "finish_decode"))
        self.assertFalse(hasattr(sjv_decode, "_finish_decode"))
        for module in (sjv_decode, decode_module, decoder_module, request_module, validate_module):
            for name, obj in inspect.getmembers(module, inspect.isfunction):
                if obj.__module__ != module.__name__ and not str(obj.__module__).startswith("sjv_decode"):
                    continue
                parameters = inspect.signature(obj).parameters
                self.assertFalse(
                    "meter_key" in parameters and "decoder" in parameters,
                    msg=f"{module.__name__}.{name} accepts a key and a decoder",
                )
        isolated_source = (REPO_ROOT / "app/backend/tests/sjv_decode_isolated.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("from sjv_decode.decode import assemble_decode_result, wipe_meter_key, _finish_decode", isolated_source)
        self.assertNotIn("_finish_decode", isolated_source)
        decode_source = (REPO_ROOT / "app/backend/sjv_decode/decode.py").read_text(encoding="utf-8")
        self.assertNotIn("_finish_decode", decode_source)

    def test_isolated_path_cannot_obtain_production_aes_envelope(self):
        conn = FakeConn(envelope=(9, b"not-a-real-envelope", None, None))
        self.assertEqual(
            _error_code(decode_isolated_test, conn, self._decoder()),
            "production_source_refused",
        )
        self.assertEqual(conn.statements, [])
        self.assertFalse(self.stdin_path.exists())
        self.assertEqual(
            _error_code(
                decode_isolated_test,
                _sample(test_meter_key=b"PRODUCTIONKEY123"),
                self._decoder(),
            ),
            "invalid_meter_key",
        )
        self.assertFalse(self.stdin_path.exists())

    def test_claimed_verified_identity_is_not_production_authorization(self):
        result = decode_isolated_test(
            _sample(),
            IsolatedTestDecoder(LyingIdentityDecoder()),
        )
        self.assertFalse(result.decoder_identity_verified)
        self.assertIsNone(result.verified_decoder_image)
        self.assertFalse(result.eligible_for_storage)
        self.assertEqual(result.declared_decoder_image, DECLARED_DECODER_IMAGE)
        conn = FakeConn()
        self.assertEqual(
            _error_code(
                decode_raw_telegram,
                conn,
                3082,
                MONTH,
                LyingIdentityDecoder(),
            ),
            "decoder_unverified",
        )
        self.assertFalse(
            any("sjv_meter_aes_key_for_raw_telegram" in item[0] for item in conn.statements)
        )

    def test_isolated_test_decoder_is_refused_on_production_path(self):
        conn = FakeConn()
        self.assertEqual(
            _error_code(decode_raw_telegram, conn, 3082, MONTH, self._decoder()),
            "decoder_unverified",
        )
        self.assertFalse(self.stdin_path.exists())

    def test_stdin_jsonl_and_no_key_in_arguments(self):
        result = self._isolated()
        argv = json.loads(self.argv_path.read_text(encoding="utf-8"))
        stdin = self.stdin_path.read_text(encoding="utf-8")
        request = json.loads(stdin)
        self.assertEqual(tuple(argv[-3:]), DECODER_ARGV_TAIL)
        self.assertEqual(argv[0], str(FAKE_DECODER))
        self.assertNotIn(METER_KEY.hex().upper(), " ".join(argv))
        self.assertNotIn(METER_KEY.hex(), " ".join(argv))
        self.assertEqual(request["key"], METER_KEY.hex().upper())
        self.assertEqual(request["driver"], "sontex868")
        self.assertEqual(request["format"], "wmbus")
        self.assertEqual(result.family, "sontex")
        self.assertEqual(result.payload["driver"], "sontex868")
        self.assertEqual(result.wmbus_id, SONTEX_ID)
        self.assertEqual(result.declared_decoder_image, DECLARED_DECODER_IMAGE)
        self.assertFalse(result.decoder_identity_verified)
        self.assertIsNone(result.verified_decoder_image)
        self.assertTrue(result.complete)
        self.assertFalse(result.eligible_for_storage)

    def test_apator_family_uses_allowlisted_test_key(self):
        self.fake_id = APATOR_ID
        result = self._isolated(
            _sample(driver="apator162", wmbus_id=APATOR_ID, test_meter_key=METER_KEY)
        )
        request = json.loads(self.stdin_path.read_text(encoding="utf-8"))
        argv = json.loads(self.argv_path.read_text(encoding="utf-8"))
        self.assertEqual(request["key"], METER_KEY.hex().upper())
        self.assertNotEqual(request["key"], "00" * 16)
        self.assertNotIn(METER_KEY.hex().upper(), " ".join(argv))
        self.assertEqual(result.family, "apator")
        self.assertEqual(result.driver, "apator162")
        self.assertFalse(result.eligible_for_storage)

    def test_invalid_decoder_output_is_rejected(self):
        self.mode = "invalid"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "invalid_decoder_output",
        )

    def test_decoder_error_object_is_rejected(self):
        self.mode = "error"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "decode_failed",
        )

    def test_nonzero_decoder_exit_is_safe(self):
        self.mode = "crash"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "decoder_failed",
        )

    def test_wrong_database_role_is_rejected(self):
        conn = FakeConn(role="sjv_bootstrap")
        self.assertEqual(
            _error_code(decode_raw_telegram, conn, 3082, MONTH, self._decoder()),
            "permission_denied",
        )
        self.assertFalse(
            any("sjv_meter_aes_key_for_raw_telegram" in item[0] for item in conn.statements)
        )

    def test_mismatched_driver_is_rejected(self):
        self.mode = "mismatch_driver"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "identity_mismatch",
        )

    def test_mismatched_id_is_rejected(self):
        self.mode = "mismatch_id"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "identity_mismatch",
        )

    def test_missing_decoded_identity_is_rejected(self):
        self.mode = "missing_id"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "identity_mismatch",
        )
        self.mode = "missing_driver"
        self.assertEqual(
            _error_code(decode_isolated_test, _sample(), self._decoder()),
            "identity_mismatch",
        )

    def test_warning_result_is_incomplete_and_not_storable(self):
        self.mode = "warning"
        result = self._isolated()
        self.assertFalse(result.complete)
        self.assertFalse(result.eligible_for_storage)
        self.assertIn("partially decoded", result.warning)

    def test_unknown_driver_is_rejected(self):
        self.assertEqual(
            _error_code(
                decode_isolated_test,
                _sample(driver="kamheat"),
                self._decoder(),
            ),
            "unknown_driver",
        )

    def test_parse_valid_json_object(self):
        payload = parse_decoder_json('{"driver":"sontex868","id":"27282728"}')
        self.assertEqual(payload["driver"], "sontex868")

    def test_source_does_not_read_aes_table_or_pass_key_on_cli(self):
        source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (REPO_ROOT / "app/backend/sjv_decode").glob("*.py")
        )
        self.assertNotIn("meter_aes_keys", source)
        self.assertNotIn("decode_isolated_test", source)
        self.assertNotIn("IsolatedTestDecoder", source)
        request_source = (REPO_ROOT / "app/backend/sjv_decode/request.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn('"stateless"', request_source)
        docker_helper = (REPO_ROOT / "scripts/lib/deploy/docker.sh").read_text(encoding="utf-8")
        self.assertIn("docker_wmbusmeters_run()", docker_helper)
        self.assertNotIn("stdin:jsonl", docker_helper)
        decode_source = (REPO_ROOT / "app/backend/sjv_decode/decode.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("cannot be reliably wiped", decode_source)
        self.assertIn("decoder_unverified", decode_source)
        init_source = (REPO_ROOT / "app/backend/sjv_decode/__init__.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("decode_isolated_test", init_source)
        self.assertEqual(UNVERIFIED_SUBPROCESS_IDENTITY.verified, False)

    def test_production_package_does_not_export_test_path(self):
        import sjv_decode

        self.assertFalse(hasattr(sjv_decode, "decode_isolated_test"))
        self.assertFalse(hasattr(sjv_decode, "decode_raw_telegram_isolated_test"))
        self.assertFalse(hasattr(sjv_decode, "IsolatedTestDecoder"))

    def test_public_package_does_not_export_build_decode_request(self):
        import sjv_decode

        self.assertFalse(hasattr(sjv_decode, "build_decode_request"))
        self.assertFalse(hasattr(sjv_decode, "_build_decode_request"))
        self.assertNotIn("build_decode_request", sjv_decode.__all__)
        self.assertNotIn("_build_decode_request", sjv_decode.__all__)
        init_source = (REPO_ROOT / "app/backend/sjv_decode/__init__.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("build_decode_request", init_source)


if __name__ == "__main__":
    unittest.main()
