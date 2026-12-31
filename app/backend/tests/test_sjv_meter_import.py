"""Unit checks for the meter import CLI. These tests do not open a database."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import pathlib
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from sjv_meter_import.cli import build_parser, main
from sjv_meter_import.db import require_api_login_url
from sjv_meter_import.errors import ImportError
from sjv_meter_import.keys import load_aes_keys
from sjv_meter_import.manifest import (
    ALLOWED_FIELDS,
    IMPORT_STATUS,
    REQUIRED_FIELDS,
    load_manifest,
)

AES_HEX = "00112233445566778899aabbccddeeff"
ZERO_HEX = "00" * 16


def _write(path, payload, mode=0o600):
    target = pathlib.Path(path)
    if isinstance(payload, (dict, list)):
        target.write_text(json.dumps(payload), encoding="utf-8")
    else:
        target.write_text(payload, encoding="utf-8")
    os.chmod(target, mode)
    return target


def _manifest_record(**overrides):
    record = {
        "manufacturer_code": "AAA",
        "wmbus_id": "00000001",
        "nameplate_serial": "EXAMPLE-0001",
        "medium": "cold_water",
        "apartment_id": 1,
        "installed_at": "2027-01-01T00:00:00+01:00",
        "initial_value": None,
        "reason": "example-first-install",
        "display_name": "studená voda",
        "display_order": 1,
    }
    record.update(overrides)
    return record


class ManifestValidationTest(unittest.TestCase):
    def test_example_manifest_loads_without_aes(self):
        example = (
            pathlib.Path(__file__).resolve().parent.parent
            / "sjv_meter_import"
            / "examples"
            / "manifest.example.json"
        )
        records = load_manifest(example)
        self.assertEqual(len(records), 2)
        self.assertIsNone(records[0]["initial_value"])
        self.assertEqual(str(records[1]["initial_value"]), "0")
        self.assertEqual(records[0]["status"], IMPORT_STATUS)
        self.assertEqual(records[1]["status"], IMPORT_STATUS)
        text = example.read_text(encoding="utf-8").lower()
        self.assertNotIn("aes", text)
        csv_example = example.with_suffix(".csv")
        csv_records = load_manifest(csv_example)
        self.assertEqual(csv_records[0]["status"], IMPORT_STATUS)
        self.assertEqual(csv_records[1]["status"], IMPORT_STATUS)

    def test_invalid_manufacturer_code_rejects_whole_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {
                    "meters": [
                        _manifest_record(),
                        _manifest_record(
                            manufacturer_code="A1",
                            wmbus_id="00000002",
                            nameplate_serial="EXAMPLE-0002",
                        ),
                    ]
                },
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(path)
            self.assertEqual(raised.exception.code, "invalid_manufacturer_code")

    def test_duplicate_wmbus_id_rejects_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {
                    "meters": [
                        _manifest_record(),
                        _manifest_record(nameplate_serial="EXAMPLE-0002"),
                    ]
                },
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(path)
            self.assertEqual(raised.exception.code, "duplicate_wmbus_id")

    def test_duplicate_nameplate_serial_rejects_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {
                    "meters": [
                        _manifest_record(),
                        _manifest_record(wmbus_id="00000002"),
                    ]
                },
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(path)
            self.assertEqual(raised.exception.code, "duplicate_nameplate_serial")

    def test_aes_key_in_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {"meters": [_manifest_record(aes_key_hex=AES_HEX)]},
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(path)
            self.assertEqual(raised.exception.code, "aes_key_in_manifest")

    def test_missing_timezone_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {"meters": [_manifest_record(installed_at="2027-01-01T00:00:00")]},
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(path)
            self.assertEqual(raised.exception.code, "invalid_manifest")

    def test_csv_null_and_zero_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "manifest.csv"
            path.write_text(
                "manufacturer_code,wmbus_id,nameplate_serial,medium,apartment_id,"
                "installed_at,initial_value,reason,display_name,display_order\n"
                "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,null,example-first-install,studená voda,1\n"
                "AAA,00000002,EXAMPLE-0002,hot_water,1,"
                "2027-01-01T00:00:00+01:00,0,example-zero-reading,teplá voda,2\n",
                encoding="utf-8",
            )
            records = load_manifest(path)
            self.assertIsNone(records[0]["initial_value"])
            self.assertEqual(str(records[1]["initial_value"]), "0")
            self.assertEqual(records[0]["status"], IMPORT_STATUS)
            self.assertEqual(records[0]["display_name"], "studená voda")
            self.assertEqual(records[0]["display_order"], 1)
            self.assertEqual(records[1]["display_name"], "teplá voda")
            self.assertEqual(records[1]["display_order"], 2)

    def test_retired_status_rejects_whole_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {
                    "meters": [
                        _manifest_record(),
                        _manifest_record(
                            wmbus_id="00000002",
                            nameplate_serial="EXAMPLE-0002",
                            status="retired",
                        ),
                    ]
                },
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(path)
            self.assertEqual(raised.exception.code, "invalid_status")

    def test_listed_status_must_be_exact_active(self):
        with tempfile.TemporaryDirectory() as directory:
            for status in (None, "", "Active", "ACTIVE", "retired"):
                path = _write(
                    pathlib.Path(directory) / "manifest.json",
                    {"meters": [_manifest_record(status=status)]},
                )
                with self.assertRaises(ImportError) as raised:
                    load_manifest(path)
                self.assertEqual(raised.exception.code, "invalid_status")
            accepted = _write(
                pathlib.Path(directory) / "ok.json",
                {"meters": [_manifest_record(status="active")]},
            )
            self.assertEqual(load_manifest(accepted)[0]["status"], IMPORT_STATUS)
            omitted = _write(
                pathlib.Path(directory) / "omitted.json",
                {"meters": [_manifest_record()]},
            )
            self.assertEqual(load_manifest(omitted)[0]["status"], IMPORT_STATUS)

    def test_json_initial_value_rejects_strings_nan_and_infinity(self):
        with tempfile.TemporaryDirectory() as directory:
            for value in ("1.5", "null", "NaN", True):
                path = _write(
                    pathlib.Path(directory) / "manifest.json",
                    {"meters": [_manifest_record(initial_value=value)]},
                )
                with self.assertRaises(ImportError) as raised:
                    load_manifest(path)
                self.assertEqual(raised.exception.code, "invalid_manifest")
            nan_path = pathlib.Path(directory) / "nan.json"
            nan_path.write_text(
                '{"meters":[{"manufacturer_code":"AAA","wmbus_id":"00000001",'
                '"nameplate_serial":"EXAMPLE-0001","medium":"cold_water",'
                '"apartment_id":1,"installed_at":"2027-01-01T00:00:00+01:00",'
                '"initial_value":NaN,"reason":"example-first-install",'
                '"display_name":"studená voda","display_order":1}]}',
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(nan_path)
            self.assertEqual(raised.exception.code, "invalid_manifest")
            inf_path = pathlib.Path(directory) / "inf.json"
            inf_path.write_text(
                '{"meters":[{"manufacturer_code":"AAA","wmbus_id":"00000001",'
                '"nameplate_serial":"EXAMPLE-0001","medium":"cold_water",'
                '"apartment_id":1,"installed_at":"2027-01-01T00:00:00+01:00",'
                '"initial_value":Infinity,"reason":"example-first-install",'
                '"display_name":"studená voda","display_order":1}]}',
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(inf_path)
            self.assertEqual(raised.exception.code, "invalid_manifest")
            ok = _write(
                pathlib.Path(directory) / "number.json",
                {"meters": [_manifest_record(initial_value=1.5)]},
            )
            self.assertEqual(str(load_manifest(ok)[0]["initial_value"]), "1.5")

    def test_csv_initial_value_keeps_numeric_text_and_null(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "manifest.csv"
            path.write_text(
                "manufacturer_code,wmbus_id,nameplate_serial,medium,apartment_id,"
                "installed_at,initial_value,reason,display_name,display_order\n"
                "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,1.5,example-first-install,studená voda,1\n",
                encoding="utf-8",
            )
            loaded = load_manifest(path)[0]
            self.assertEqual(str(loaded["initial_value"]), "1.5")
            self.assertEqual(loaded["display_name"], "studená voda")
            self.assertEqual(loaded["display_order"], 1)
            bad = pathlib.Path(directory) / "bad.csv"
            bad.write_text(
                "manufacturer_code,wmbus_id,nameplate_serial,medium,apartment_id,"
                "installed_at,initial_value,reason,display_name,display_order\n"
                "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,NaN,example-first-install,studená voda,1\n",
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(bad)
            self.assertEqual(raised.exception.code, "invalid_manifest")

    def test_json_schema_matches_parser_contract(self):
        schema_path = (
            pathlib.Path(__file__).resolve().parent.parent
            / "sjv_meter_import"
            / "schema"
            / "manifest.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        item = schema["properties"]["meters"]["items"]
        self.assertEqual(schema["type"], "object")
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["required"], ["meters"])
        self.assertFalse(item["additionalProperties"])
        self.assertEqual(tuple(item["required"]), REQUIRED_FIELDS)
        self.assertEqual(set(item["properties"]), set(ALLOWED_FIELDS))
        self.assertEqual(item["properties"]["status"]["enum"], [IMPORT_STATUS])
        self.assertEqual(item["properties"]["status"]["type"], "string")
        self.assertNotIn("retired", item["properties"]["status"]["enum"])
        initial = item["properties"]["initial_value"]["oneOf"]
        self.assertEqual(
            {entry["type"] for entry in initial},
            {"null", "number"},
        )
        example = schema_path.parent.parent / "examples" / "manifest.example.json"
        payload = json.loads(example.read_text(encoding="utf-8"))
        self.assertEqual(set(payload), {"meters"})
        for record in payload["meters"]:
            self.assertTrue(set(REQUIRED_FIELDS).issubset(record))
            self.assertTrue(set(record).issubset(ALLOWED_FIELDS))
            self.assertNotEqual(record.get("status"), "retired")
        load_manifest(example)

    def test_empty_display_name_and_nonpositive_order_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            empty_name = _write(
                pathlib.Path(directory) / "empty-name.json",
                {"meters": [_manifest_record(display_name="  ")]},
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(empty_name)
            self.assertEqual(raised.exception.code, "invalid_display_name")
            zero_order = _write(
                pathlib.Path(directory) / "zero-order.json",
                {"meters": [_manifest_record(display_order=0)]},
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(zero_order)
            self.assertEqual(raised.exception.code, "invalid_display_order")
            negative = _write(
                pathlib.Path(directory) / "negative-order.json",
                {"meters": [_manifest_record(display_order=-1)]},
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(negative)
            self.assertEqual(raised.exception.code, "invalid_display_order")
            combined_display = _write(
                pathlib.Path(directory) / "combined-display.json",
                {
                    "meters": [
                        _manifest_record(display_name="  "),
                        _manifest_record(
                            wmbus_id="00000002",
                            nameplate_serial="EXAMPLE-0002",
                            display_order=0,
                        ),
                    ]
                },
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(combined_display)
            self.assertEqual(raised.exception.code, "invalid_display_name")
            self.assertIn("invalid_display_name", str(raised.exception))
            self.assertIn("invalid_display_order", str(raised.exception))
            combined_priority = _write(
                pathlib.Path(directory) / "combined-priority.json",
                {
                    "meters": [
                        _manifest_record(
                            manufacturer_code="A1",
                            display_name="  ",
                        )
                    ]
                },
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(combined_priority)
            self.assertEqual(raised.exception.code, "invalid_manufacturer_code")

    def test_csv_display_fields_are_required_and_preserved(self):
        header = (
            "manufacturer_code,wmbus_id,nameplate_serial,medium,apartment_id,"
            "installed_at,initial_value,reason,display_name,display_order\n"
        )
        valid_row = (
            "AAA,00000001,EXAMPLE-0001,cold_water,1,"
            "2027-01-01T00:00:00+01:00,null,example-first-install,studená voda,1\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            valid = pathlib.Path(directory) / "valid.csv"
            valid.write_text(header + valid_row, encoding="utf-8")
            records = load_manifest(valid)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["display_name"], "studená voda")
            self.assertEqual(records[0]["display_order"], 1)

            missing_name = pathlib.Path(directory) / "missing-name.csv"
            missing_name.write_text(
                "manufacturer_code,wmbus_id,nameplate_serial,medium,apartment_id,"
                "installed_at,initial_value,reason,display_order\n"
                "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,null,example-first-install,1\n",
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(missing_name)
            self.assertEqual(raised.exception.code, "missing_field")

            missing_order = pathlib.Path(directory) / "missing-order.csv"
            missing_order.write_text(
                "manufacturer_code,wmbus_id,nameplate_serial,medium,apartment_id,"
                "installed_at,initial_value,reason,display_name\n"
                "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,null,example-first-install,studená voda\n",
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(missing_order)
            self.assertEqual(raised.exception.code, "missing_field")

            empty_name = pathlib.Path(directory) / "empty-name.csv"
            empty_name.write_text(
                header
                + "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,null,example-first-install,  ,1\n",
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(empty_name)
            self.assertEqual(raised.exception.code, "invalid_display_name")

            zero_order = pathlib.Path(directory) / "zero-order.csv"
            zero_order.write_text(
                header
                + "AAA,00000001,EXAMPLE-0001,cold_water,1,"
                "2027-01-01T00:00:00+01:00,null,example-first-install,studená voda,0\n",
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(zero_order)
            self.assertEqual(raised.exception.code, "invalid_display_order")

            unknown = pathlib.Path(directory) / "unknown.csv"
            unknown.write_text(
                header.rstrip("\n")
                + ",extra_column\n"
                + valid_row.rstrip("\n")
                + ",x\n",
                encoding="utf-8",
            )
            with self.assertRaises(ImportError) as raised:
                load_manifest(unknown)
            self.assertEqual(raised.exception.code, "unknown_field")

    def test_prepared_97_meter_manifest_keeps_mapped_names_and_order(self):
        fixtures = pathlib.Path(__file__).resolve().parent / "fixtures"
        mapping = list(
            csv.DictReader(
                (fixtures / "sjv-meter-apartment-name-order-map-97.csv").open(
                    encoding="utf-8"
                )
            )
        )
        records = load_manifest(fixtures / "sjv-meter-import-manifest-97.csv")
        self.assertEqual(len(mapping), 97)
        self.assertEqual(len(records), 97)
        self.assertEqual(sum(1 for row in mapping if row["manufacturer_code"] == "SON"), 62)
        self.assertEqual(sum(1 for row in mapping if row["manufacturer_code"] == "APA"), 35)
        self.assertEqual(
            {int(row["apartment_id"]) for row in mapping},
            set(range(1, 20)),
        )
        uncaptured = [
            record
            for record in records
            if record.get("note") and "not_observed_in_24h_capture" in record["note"]
        ]
        self.assertEqual(len(uncaptured), 3)
        for mapped, record in zip(mapping, records):
            self.assertEqual(record["wmbus_id"], mapped["wmbus_id"].lower())
            self.assertEqual(record["nameplate_serial"], mapped["nameplate_serial"])
            self.assertEqual(record["apartment_id"], int(mapped["apartment_id"]))
            self.assertEqual(record["display_name"], mapped["meter_name"])
            self.assertEqual(record["display_order"], int(mapped["meter_order"]))
            if mapped["manufacturer_code"] == "SON":
                self.assertEqual(record["medium"], "heat_cost_allocator")
                self.assertIsNone(record["initial_value"])
                self.assertEqual(
                    record["installed_at"].isoformat(),
                    "2018-01-01T00:00:00+01:00",
                )
            else:
                self.assertIn(record["medium"], {"cold_water", "hot_water"})
                self.assertEqual(str(record["initial_value"]), "0")
                self.assertEqual(
                    record["installed_at"].isoformat(),
                    "2023-01-01T00:00:00+01:00",
                )


class AesFileTest(unittest.TestCase):
    def test_restricted_file_loads_and_is_not_logged(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("sjv_meter_import")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = _write(
                    pathlib.Path(directory) / "aes-keys.json",
                    {"keys": [{"wmbus_id": "00000001", "aes_key_hex": AES_HEX}]},
                )
                loaded = load_aes_keys(path)
                logger.info("event=aes_keys_loaded count=%s", len(loaded))
                self.assertEqual(loaded["00000001"].hex(), AES_HEX)
        finally:
            logger.removeHandler(handler)
        logged = stream.getvalue()
        self.assertNotIn(AES_HEX, logged)
        self.assertNotIn(AES_HEX.upper(), logged)

    def test_open_permissions_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "aes-keys.json",
                {"keys": [{"wmbus_id": "00000001", "aes_key_hex": AES_HEX}]},
                mode=0o644,
            )
            with self.assertRaises(ImportError) as raised:
                load_aes_keys(path)
            self.assertEqual(raised.exception.code, "aes_keys_permissions")

    def test_zero_key_is_rejected_without_explicit_switch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "aes-keys.json",
                {"keys": [{"wmbus_id": "00000001", "aes_key_hex": ZERO_HEX}]},
            )
            with self.assertRaises(ImportError) as raised:
                load_aes_keys(path)
            self.assertEqual(raised.exception.code, "zero_aes_key_unconfirmed")
            self.assertNotIn(ZERO_HEX, str(raised.exception))

    def test_zero_key_is_accepted_with_allow_zero_aes_key(self):
        parser = build_parser()
        args = parser.parse_args(
            ["--manifest", "manifest.json", "--aes-keys", "aes-keys.json", "--allow-zero-aes-key"]
        )
        self.assertTrue(args.allow_zero_aes_key)
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "aes-keys.json",
                {"keys": [{"wmbus_id": "00000001", "aes_key_hex": ZERO_HEX}]},
            )
            loaded = load_aes_keys(path, allow_zero_aes_key=args.allow_zero_aes_key)
            self.assertTrue(loaded["00000001"] == bytes(16))


class CliSafetyTest(unittest.TestCase):
    def test_default_mode_is_dry_run(self):
        parser = build_parser()
        args = parser.parse_args(["--manifest", "manifest.json"])
        self.assertFalse(args.apply)
        self.assertFalse(args.dry_run)
        self.assertFalse(args.recover_install)
        self.assertFalse(args.allow_zero_aes_key)
        recover = parser.parse_args(["--manifest", "manifest.json", "--recover-install"])
        self.assertTrue(recover.recover_install)
        self.assertFalse(recover.apply)

    def test_apply_and_dry_run_cannot_be_combined(self):
        parser = build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["--manifest", "manifest.json", "--apply", "--dry-run"])

    def test_bootstrap_and_collector_urls_are_rejected(self):
        with self.assertRaises(ImportError) as bootstrap:
            require_api_login_url("postgresql://sjv_bootstrap:secret@localhost/sjv")
        self.assertEqual(bootstrap.exception.code, "database_login_rejected")
        with self.assertRaises(ImportError) as collector:
            require_api_login_url("postgresql://sjv_collector:secret@localhost/sjv")
        self.assertEqual(collector.exception.code, "database_login_rejected")
        require_api_login_url("postgresql://sjv_api:secret@localhost/sjv")

    def test_cli_rejects_invalid_manifest_before_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {"meters": [_manifest_record(manufacturer_code="ZZ")]},
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = main(["--manifest", str(path)])
            self.assertEqual(status, 2)
            payload = json.loads(stdout.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["mode"], "dry-run")
            self.assertEqual(payload["error"], "invalid_manufacturer_code")
            combined = stdout.getvalue() + stderr.getvalue()
            self.assertNotIn(AES_HEX, combined)

    def test_cli_rejects_retired_before_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = _write(
                pathlib.Path(directory) / "manifest.json",
                {"meters": [_manifest_record(status="retired")]},
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                status = main(["--manifest", str(path), "--apply"])
            self.assertEqual(status, 2)
            payload = json.loads(stdout.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["error"], "invalid_status")
            self.assertEqual(payload["mode"], "apply")

    def test_import_sources_never_insert_or_assign(self):
        root = pathlib.Path(__file__).resolve().parent.parent / "sjv_meter_import"
        sources = "\n".join(path.read_text(encoding="utf-8") for path in root.rglob("*.py"))
        self.assertNotIn("INSERT INTO", sources)
        self.assertNotIn("UPDATE ", sources)
        self.assertNotIn("meter_source_assignments", sources)
        self.assertIn("register_meter", sources)
        self.assertIn("install_meter", sources)
        self.assertIn("sjv_api", sources)


if __name__ == "__main__":
    unittest.main()
