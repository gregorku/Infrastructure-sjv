"""Unit checks for meter registry identity, audit hygiene and AES wrapping.

These tests do not open a database. They use throwaway keys and never read
the production KEK.
"""

import os
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code, meter_key_from_frame
from sjv_ingest.wmbus_frame import canonicalize_crc_valid_frame
from sjv_keys.lookup import MeterAesLookupError, lookup_meter_aes_key_enc
from sjv_keys.meter_key import REPLAY_MAC_LENGTH, decrypt_meter_key, load_kek
from sjv_registry.audit import json_ready, require_request_id
from sjv_registry.errors import RegistryError
from sjv_registry.identity import (
    MEDIA,
    STATUSES,
    derive_meter_key,
    normalize_display_name,
    normalize_display_order,
    normalize_manufacturer_code,
    normalize_medium,
    normalize_nameplate_serial,
    normalize_status,
    normalize_wmbus_id,
    resolve_meter_key,
)
from sjv_registry.ops import (
    _canonical_max_flow,
    _meter_audit_after,
    _normalize_dedup_window,
    _replay_registered_meter,
    _require_aes_key,
    _require_numeric,
    _require_optional_numeric,
    _wrap_aes,
    _wrap_aes_and_mac,
)

AES_KEY = b"SJVMETERKEY12345"
KEK = bytes(range(32))


def _test_file():
    return pathlib.Path(__file__).resolve()


def _backend_dir():
    """Directory that holds sjv_registry next to this tests/ folder."""
    backend = _test_file().parent.parent
    registry = backend / "sjv_registry"
    if not registry.is_dir():
        raise RuntimeError(
            "Cannot locate sjv_registry next to the registry unit test: "
            f"expected directory {registry}"
        )
    return backend


def _repo_root():
    """Return the checkout root, or the flattened backend root in Dockerfile.test.

    Checkout and the isolated bind-mount keep the repository layout
    ``<root>/app/backend/sjv_registry``.
    The test image copies backend sources to ``/app``, so the test file is
    ``/app/tests/test_sjv_registry.py`` and has no repository parents above
    ``/app``.
    """
    backend = _backend_dir()
    if backend.name == "backend" and backend.parent.name == "app":
        root = backend.parent.parent
        registry = root / "app" / "backend" / "sjv_registry"
        if registry.is_dir():
            return root
        raise RuntimeError(
            "Checkout layout is incomplete: expected "
            f"{registry}"
        )
    if (backend / "tests").is_dir() and (backend / "sjv_registry").is_dir():
        return backend
    raise RuntimeError(
        "Cannot locate repository or backend root from "
        f"{_test_file()}"
    )


def _registry_source_dir():
    checkout = REPO_ROOT / "app" / "backend" / "sjv_registry"
    if checkout.is_dir():
        return checkout
    flattened = REPO_ROOT / "sjv_registry"
    if flattened.is_dir():
        return flattened
    raise RuntimeError(
        "Cannot locate sjv_registry sources under "
        f"{REPO_ROOT}"
    )


def _collector_dockerfile():
    """Return the collector Dockerfile for the current layout.

    Checkout keeps the file at ``<repo>/app/collector/Dockerfile``.
    The isolated test image mounts that host file read-only at
    ``/app/collector-dockerfile``. There is no fallback between the two
    locations.
    """
    backend = _backend_dir()
    if backend.name == "backend" and backend.parent.name == "app":
        dockerfile = REPO_ROOT / "app" / "collector" / "Dockerfile"
    else:
        dockerfile = pathlib.Path("/app/collector-dockerfile")
    if dockerfile.is_symlink() or not dockerfile.is_file():
        raise RuntimeError(
            "Cannot locate collector Dockerfile: expected regular file "
            f"{dockerfile}"
        )
    return dockerfile


REPO_ROOT = _repo_root()


def _format_b_frame(manufacturer_code, wmbus_id, *, soft=False):
    manufacturer = encode_manufacturer_code(manufacturer_code)
    if soft:
        man_id = manufacturer[0] | (manufacturer[1] << 8) | 0x8000
        manufacturer = bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))
    ident = bytes.fromhex(wmbus_id)[::-1]
    after_l = bytes([0x44]) + manufacturer + ident + bytes([0x01, 0x07, 0x78, 0x11])
    data = bytes([len(after_l) + 2]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def _code(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except RegistryError as exc:
        text = str(exc)
        if AES_KEY.hex() in text or KEK.hex() in text or AES_KEY.decode() in text:
            raise AssertionError("key material leaked into an error") from None
        return exc.code
    return None


class IdentityTest(unittest.TestCase):
    def test_manufacturer_and_wmbus_id_are_normalized(self):
        self.assertEqual(normalize_manufacturer_code(" kam "), "KAM")
        self.assertEqual(normalize_wmbus_id("A1B2C3D4"), "a1b2c3d4")

    def test_invalid_identity_is_rejected(self):
        self.assertEqual(_code(normalize_manufacturer_code, "KA"), "invalid_manufacturer_code")
        self.assertEqual(_code(normalize_manufacturer_code, "K4M"), "invalid_manufacturer_code")
        self.assertEqual(_code(normalize_wmbus_id, "123"), "invalid_wmbus_id")
        self.assertEqual(_code(normalize_wmbus_id, "zzzzzzzz"), "invalid_wmbus_id")
        self.assertEqual(_code(normalize_nameplate_serial, "   "), "invalid_nameplate_serial")
        self.assertEqual(_code(normalize_display_name, "   "), "invalid_display_name")
        self.assertEqual(_code(normalize_display_name, None), "invalid_display_name")
        self.assertEqual(_code(normalize_display_order, 0), "invalid_display_order")
        self.assertEqual(_code(normalize_display_order, -1), "invalid_display_order")
        self.assertEqual(_code(normalize_display_order, True), "invalid_display_order")
        self.assertEqual(normalize_display_name(" topení 1 "), "topení 1")
        self.assertEqual(normalize_display_order(1), 1)

    def test_meter_key_is_m_field_plus_a_field(self):
        key = derive_meter_key("KAM", "01020304", 0x1A, 0x07)
        self.assertEqual(key, encode_manufacturer_code("KAM") + bytes.fromhex("01020304"))
        self.assertEqual(len(key), 6)
        self.assertEqual(
            resolve_meter_key("KAM", "01020304", 0x1A, 0x07, key),
            key,
        )
        self.assertEqual(
            _code(resolve_meter_key, "KAM", "01020304", 0x1A, 0x07, b"\x00" * 6),
            "meter_key_mismatch",
        )
        self.assertEqual(
            resolve_meter_key("KAM", "01020304", None, None, None),
            key,
        )

    def test_sontex_and_apator_radio_identity(self):
        sontex = derive_meter_key("SON", "21771940")
        apator = derive_meter_key("APA", "04786833")
        self.assertEqual(sontex, encode_manufacturer_code("SON") + bytes.fromhex("21771940"))
        self.assertEqual(apator, encode_manufacturer_code("APA") + bytes.fromhex("04786833"))
        self.assertEqual(len(sontex), 6)
        self.assertEqual(len(apator), 6)
        self.assertNotEqual(sontex, apator)

    def test_version_and_type_do_not_change_meter_key(self):
        first = derive_meter_key("SON", "21771940", 0x01, 0x08)
        second = derive_meter_key("SON", "21771940", 0x1A, 0x07)
        missing = derive_meter_key("SON", "21771940")
        self.assertEqual(first, second)
        self.assertEqual(first, missing)
        self.assertEqual(len(first), 6)

    def test_registration_and_ingest_share_meter_key(self):
        registered = derive_meter_key("APA", "04786833", 0x10, 0x16)
        frame = _format_b_frame("APA", "04786833")
        ingested = canonicalize_crc_valid_frame(
            frame, frame_format="B", crc_included=True
        )
        self.assertIsNotNone(ingested)
        assert ingested is not None
        self.assertEqual(ingested.meter_key, registered)
        self.assertEqual(meter_key_from_frame(frame), registered)
        self.assertEqual(len(ingested.meter_key), 6)

    def test_invalid_meter_key_inputs_are_rejected(self):
        self.assertEqual(_code(derive_meter_key, "SO", "21771940"), "invalid_manufacturer_code")
        self.assertEqual(_code(derive_meter_key, "SON", "2177194"), "invalid_wmbus_id")
        self.assertEqual(_code(derive_meter_key, "SON", "zzzzzzzz"), "invalid_wmbus_id")
        self.assertEqual(
            _code(resolve_meter_key, "SON", "21771940", 1, 8, b"\x00" * 8),
            "invalid_meter_key",
        )
        self.assertEqual(
            _code(resolve_meter_key, "SON", "21771940", 1, 8, b"\x00" * 5),
            "invalid_meter_key",
        )

    def test_medium_and_status_reject_wrong_types(self):
        for value in (["cold_water"], {"medium": "cold_water"}, None, "steam"):
            self.assertEqual(_code(normalize_medium, value), "invalid_medium")
        for value in (["active"], {"status": "active"}, None, "paused"):
            self.assertEqual(_code(normalize_status, value), "invalid_status")

    def test_allowed_medium_and_status_values_are_kept(self):
        for value in sorted(MEDIA):
            self.assertEqual(normalize_medium(value), value)
        for value in sorted(STATUSES):
            self.assertEqual(normalize_status(value), value)


class NumericValidationTest(unittest.TestCase):
    def test_non_finite_values_are_rejected(self):
        self.assertEqual(_code(_require_numeric, float("nan"), "invalid_initial_value"), "invalid_initial_value")
        self.assertEqual(_code(_require_numeric, float("inf"), "invalid_final_value"), "invalid_final_value")
        self.assertEqual(_code(_require_numeric, float("-inf"), "invalid_initial_value"), "invalid_initial_value")

    def test_zero_and_decimal_values_are_kept(self):
        self.assertEqual(_require_numeric(0, "invalid_initial_value"), 0)
        self.assertEqual(_require_numeric(12.5, "invalid_final_value"), _require_numeric("12.5", "invalid_final_value"))

    def test_first_installation_allows_undocumented_initial_value(self):
        self.assertIsNone(_require_optional_numeric(None, "invalid_initial_value"))
        self.assertEqual(_require_optional_numeric(0, "invalid_initial_value"), 0)
        self.assertEqual(
            _code(_require_optional_numeric, float("nan"), "invalid_initial_value"),
            "invalid_initial_value",
        )

    def test_replacement_still_rejects_null_numeric_values(self):
        self.assertEqual(_code(_require_numeric, None, "invalid_final_value"), "invalid_final_value")
        self.assertEqual(_code(_require_numeric, None, "invalid_initial_value"), "invalid_initial_value")

    def test_register_audit_fields_are_canonical(self):
        self.assertIsNone(_normalize_dedup_window(None))
        self.assertEqual(_normalize_dedup_window(60), 60)
        self.assertEqual(_normalize_dedup_window(timedelta(seconds=60)), 60)
        self.assertEqual(_code(_normalize_dedup_window, timedelta(milliseconds=1)), "invalid_dedup_window")
        self.assertEqual(_canonical_max_flow("12.50"), "12.5")
        self.assertEqual(_canonical_max_flow(Decimal("1E+2")), "100")
        payload = {
            "manufacturer_code": "KAM",
            "wmbus_id": "01020304",
            "wmbus_version": 1,
            "wmbus_type": 7,
            "meter_key": b"\x01\x02\x03\x04\x05\x06",
            "driver": None,
            "model": None,
            "medium": "cold_water",
            "primary_register": None,
            "unit": None,
            "status": "active",
            "nameplate_serial": "SN-1",
            "note": "attic",
            "dedup_window": 60,
            "max_flow_per_hour": "12.5",
        }
        after = _meter_audit_after(9, payload, False, None, None)
        self.assertEqual(after["note"], "attic")
        self.assertEqual(after["dedup_window"], 60)
        self.assertEqual(after["max_flow_per_hour"], "12.5")
        self.assertEqual(json_ready(after)["dedup_window"], 60)

    def test_replay_rejects_missing_key_even_when_expected_value_is_none(self):
        payload = {
            "manufacturer_code": "KAM",
            "wmbus_id": "01020304",
            "wmbus_version": 1,
            "wmbus_type": 7,
            "meter_key": b"\x01\x02\x03\x04\x05\x06",
            "driver": None,
            "model": None,
            "medium": "cold_water",
            "primary_register": None,
            "unit": None,
            "status": "active",
            "nameplate_serial": "SN-1",
            "note": None,
            "dedup_window": None,
            "max_flow_per_hour": None,
        }
        after = _meter_audit_after(9, payload, False, None, None)
        stored = (after, "register", "system", None)

        class _MeterConn:
            def execute(self, statement, params=None):
                class _Result:
                    def fetchone(self_inner):
                        return (9,)

                return _Result()

        self.assertEqual(
            _replay_registered_meter(
                _MeterConn(), stored, payload, "register", "system", None, False, None, None
            ),
            9,
        )
        missing_note = dict(after)
        del missing_note["note"]
        self.assertEqual(
            _code(
                _replay_registered_meter,
                _MeterConn(),
                (missing_note, "register", "system", None),
                payload,
                "register",
                "system",
                None,
                False,
                None,
                None,
            ),
            "request_id_conflict",
        )


class AuditHygieneTest(unittest.TestCase):
    def test_secret_fields_are_rejected(self):
        self.assertEqual(_code(json_ready, {"aes_key": "nope"}), "audit_contains_secret")
        self.assertEqual(_code(json_ready, {"aes_key_enc": b"blob"}), "audit_contains_secret")
        self.assertEqual(_code(json_ready, {"kek": "nope"}), "audit_contains_secret")
        self.assertEqual(_code(json_ready, {"replay_mac": "nope"}), "audit_contains_secret")
        self.assertEqual(_code(json_ready, {"note": AES_KEY}), "audit_contains_secret")

    def test_safe_payload_is_kept(self):
        payload = json_ready({"aes_key_present": True, "wmbus_id": "01020304"})
        self.assertEqual(payload["aes_key_present"], True)
        self.assertNotIn("aes_key", payload)

    def test_interval_is_whole_seconds(self):
        self.assertEqual(json_ready(timedelta(seconds=90)), 90)
        self.assertEqual(json_ready({"dedup_window": timedelta(seconds=60)}), {"dedup_window": 60})
        self.assertEqual(_code(json_ready, timedelta(milliseconds=1500)), "invalid_interval")

    def test_other_json_types_keep_current_encoding(self):
        self.assertEqual(json_ready(Decimal("12.50")), "12.50")
        self.assertEqual(json_ready(True), True)
        self.assertIsNone(json_ready(None))

    def test_request_id_uses_python_strip(self):
        self.assertEqual(require_request_id("  req-1  "), "req-1")
        self.assertEqual(require_request_id("\u00a0req-1\t"), "req-1")
        self.assertEqual(_code(require_request_id, "   "), "invalid_request_id")
        self.assertEqual(_code(require_request_id, "\u00a0\t"), "invalid_request_id")

    def test_validation_and_audit_errors_hide_key_material(self):
        cases = (
            (json_ready, ({"aes_key": AES_KEY.hex()},)),
            (json_ready, ({"note": AES_KEY},)),
            (json_ready, ({"kek": KEK.hex()},)),
            (normalize_medium, (["cold_water"],)),
            (_require_numeric, (float("nan"), "invalid_initial_value")),
        )
        for function, args in cases:
            with self.subTest(function=function.__name__, args=args):
                try:
                    function(*args)
                except RegistryError as exc:
                    text = str(exc)
                    self.assertNotIn(AES_KEY.decode(), text)
                    self.assertNotIn(AES_KEY.hex(), text)
                    self.assertNotIn(KEK.hex(), text)
                else:
                    self.fail("expected RegistryError")


class AesWrapTest(unittest.TestCase):
    def test_wrap_uses_existing_format_and_hides_plaintext(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "app-kek"
            path.write_bytes(KEK)
            os.chmod(path, 0o600)
            blob = _wrap_aes(AES_KEY, path)
            self.assertIsNotNone(blob)
            self.assertNotEqual(blob, AES_KEY)
            self.assertNotIn(AES_KEY, blob)
            self.assertEqual(blob[0], 1)
            self.assertEqual(decrypt_meter_key(load_kek(path), blob), AES_KEY)

    def test_missing_kek_and_short_key_are_rejected(self):
        missing = pathlib.Path(tempfile.mkdtemp()) / "app-kek"
        self.assertEqual(_code(_wrap_aes, AES_KEY, missing), "missing_kek")
        self.assertFalse(missing.exists())
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "app-kek"
            path.write_bytes(KEK)
            os.chmod(path, 0o600)
            self.assertEqual(_code(_wrap_aes, b"short", path), "invalid_aes_key")
            self.assertEqual(_code(_require_aes_key, b"short"), "invalid_aes_key")
            self.assertEqual(_code(_require_aes_key, "00" * 16), "invalid_aes_key")
            self.assertEqual(_code(_wrap_aes, bytes(15), path), "invalid_aes_key")
            try:
                _wrap_aes(AES_KEY, pathlib.Path(directory) / "missing-kek")
            except RegistryError as exc:
                text = str(exc)
                self.assertEqual(exc.code, "missing_kek")
                self.assertNotIn(AES_KEY.decode(), text)
                self.assertNotIn(AES_KEY.hex(), text)
                self.assertNotIn(KEK.hex(), text)
            else:
                self.fail("expected RegistryError")

    def test_zero_aes128_key_wraps_and_builds_replay_mac(self):
        zero_key = bytes(16)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "app-kek"
            path.write_bytes(KEK)
            os.chmod(path, 0o600)
            wrapped, replay_mac = _wrap_aes_and_mac(zero_key, path)
            self.assertIsNotNone(wrapped)
            self.assertEqual(wrapped[0], 1)
            self.assertEqual(len(wrapped), 45)
            self.assertEqual(len(replay_mac), REPLAY_MAC_LENGTH)
            self.assertTrue(wrapped != zero_key)
            self.assertTrue(decrypt_meter_key(load_kek(path), wrapped) == zero_key)
            self.assertTrue(_require_aes_key(zero_key) == zero_key)

    def test_registry_sources_do_not_embed_kek_or_decrypt_by_default(self):
        sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in _registry_source_dir().glob("*.py")
        )
        self.assertNotIn("decrypt_meter_key", sources)
        self.assertNotIn("/docker-data/infrastructure-sjv/secrets/app-kek", sources)
        self.assertIn("load_kek", sources)
        self.assertIn("encrypt_meter_key", sources)
        collector = _collector_dockerfile().read_text(encoding="utf-8")
        self.assertNotIn("sjv_keys", collector)
        self.assertNotIn("sjv_registry", collector)


class MeterAesLookupGuardTest(unittest.TestCase):
    def test_untrusted_inputs_refuse_lookup_before_sql(self):
        class _Boom:
            def execute(self, *args, **kwargs):
                raise AssertionError("lookup must not query the database")

        month = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        cases = (
            (0, month.date()),
            (-1, month.date()),
            (True, month.date()),
            (1, None),
            (1, month),
        )
        for raw_id, partition_month in cases:
            with self.subTest(raw_id=raw_id, partition_month=partition_month):
                try:
                    lookup_meter_aes_key_enc(_Boom(), raw_id, partition_month)
                except MeterAesLookupError as exc:
                    self.assertEqual(exc.code, "telegram_not_found")
                    self.assertNotIn(AES_KEY.hex(), str(exc))
                else:
                    self.fail("expected MeterAesLookupError")


if __name__ == "__main__":
    unittest.main()
