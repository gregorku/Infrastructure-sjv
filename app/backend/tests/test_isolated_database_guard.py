"""Source checks for isolated database URL guards and default ACL setup."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from isolated_database_url import isolated_mqtt_url, isolated_schema_url

HERE = Path(__file__).resolve().parent
HARNESS = HERE.joinpath("isolated-schema-test.sh")
SCHEMA_TESTS = HERE.joinpath("schema_tests.py")
ISOLATED_RUN = "0123456789abcdef0123456789abcdef"
SCHEMA_HOST = f"sjv-alembic-pg-{ISOLATED_RUN}"
MQTT_HOST = "sjv-mqtt-pg-0123456789"


def schema_url(database, host=SCHEMA_HOST, user="sjv_bootstrap"):
    return f"postgresql+psycopg://{user}:secret@{host}:5432/{database}"


def function_body(source, name):
    marker = f"{name}() {{"
    start = source.index(marker) + len(marker)
    rest = source[start:]
    end = rest.index("\n}\n")
    return rest[:end]


class IsolatedDatabaseUrlTests(unittest.TestCase):
    def test_accepts_harness_schema_url(self):
        url = isolated_schema_url(
            ("sjv_t_schema", "sjv_t_schema_r"),
            raw=schema_url("sjv_t_schema"),
        )
        self.assertEqual(
            url,
            f"postgresql://sjv_bootstrap:secret@{SCHEMA_HOST}:5432/sjv_t_schema",
        )

    def test_accepts_isolated_upgrade_database_sjv(self):
        url = isolated_schema_url(("sjv", "sjv_repeat"), raw=schema_url("sjv"))
        self.assertTrue(url.endswith("/sjv"))

    def test_refuses_production_host(self):
        with self.assertRaises(SystemExit):
            isolated_schema_url(
                ("sjv_t_schema",),
                raw=schema_url("sjv_t_schema", host="sjv-postgresql"),
            )

    def test_refuses_production_database_on_isolated_host(self):
        with self.assertRaises(SystemExit):
            isolated_schema_url(("sjv_t_schema",), raw=schema_url("sjv"))

    def test_refuses_unknown_database(self):
        with self.assertRaises(SystemExit):
            isolated_schema_url(
                ("sjv_t_schema",),
                raw=schema_url("sjv_unknown"),
            )

    def test_refuses_unknown_host(self):
        with self.assertRaises(SystemExit):
            isolated_schema_url(
                ("sjv_t_schema",),
                raw=schema_url("sjv_t_schema", host="example"),
            )

    def test_refuses_mqtt_host_for_schema_tests(self):
        with self.assertRaises(SystemExit):
            isolated_schema_url(
                ("sjv",),
                raw=schema_url("sjv", host=MQTT_HOST),
            )

    def test_refuses_missing_url(self):
        with self.assertRaises(SystemExit):
            isolated_schema_url(("sjv_t_schema",), raw="")

    def test_accepts_mqtt_harness_url(self):
        url = isolated_mqtt_url(
            ("sjv", "sjv_repeat"),
            raw=schema_url("sjv", host=MQTT_HOST),
        )
        self.assertIn(MQTT_HOST, url)

    def test_refuses_schema_host_for_mqtt_tests(self):
        with self.assertRaises(SystemExit):
            isolated_mqtt_url(("sjv",), raw=schema_url("sjv"))


class IsolatedHarnessSourceTests(unittest.TestCase):
    def test_grant_isolated_database_sets_owner_default_acl(self):
        source = HARNESS.read_text(encoding="utf-8")
        self.assertIn("ensure_sjv_owner_default_acl()", source)
        self.assertIn(
            "ALTER DEFAULT PRIVILEGES FOR ROLE sjv_owner IN SCHEMA public",
            source,
        )
        self.assertIn("GRANT SELECT ON TABLES TO sjv_readonly", source)
        self.assertIn("GRANT SELECT ON SEQUENCES TO sjv_readonly", source)
        grant_fn = function_body(source, "grant_isolated_database")
        self.assertIn("ensure_sjv_owner_default_acl", grant_fn)
        ensure_fn = function_body(source, "ensure_sjv_owner_default_acl")
        self.assertIn("sjv_owner_default_acl_present", ensure_fn)
        self.assertIn("sjv_readonly", ensure_fn)
        self.assertIn("public", ensure_fn)

    def test_empty_and_cloned_databases_use_grant_isolated_database(self):
        source = HARNESS.read_text(encoding="utf-8")
        empty_fn = function_body(source, "create_empty_owned_database")
        clone_fn = function_body(source, "clone_template_database")
        self.assertIn("grant_isolated_database", empty_fn)
        self.assertIn("grant_isolated_database", clone_fn)
        self.assertIn('ensure_sjv_owner_default_acl "sjv"', source)
        for name in (
            "sjv_tpl",
            "sjv_repeat",
            "sjv_t_aes_mig",
            "sjv_t_aes_mig_r",
            "sjv_t_aes_idx_ok",
            "sjv_t_aes_idx_gap",
            "sjv_t_aes_idx_bad",
        ):
            self.assertIn(f'create_empty_owned_database "{name}"', source)
        self.assertIn("TEMPLATE sjv_tpl", source)
        self.assertNotIn("TEMPLATE sjv", source.replace("TEMPLATE sjv_tpl", ""))

    def test_default_acl_check_looks_at_grantor_grantee_schema_and_types(self):
        source = HARNESS.read_text(encoding="utf-8")
        present_fn = function_body(source, "sjv_owner_default_acl_present")
        self.assertIn("defaclrole = 'sjv_owner'::regrole", present_fn)
        self.assertIn("defaclnamespace = 'public'::regnamespace", present_fn)
        self.assertIn("acl.grantor = 'sjv_owner'::regrole", present_fn)
        self.assertIn("acl.grantee = 'sjv_readonly'::regrole", present_fn)
        self.assertIn("defaclobjtype = 'r'", present_fn)
        self.assertIn("defaclobjtype = 'S'", present_fn)

    def test_schema_tests_validate_url_before_connect(self):
        source = SCHEMA_TESTS.read_text(encoding="utf-8")
        tree = ast.parse(source)
        url_assign = None
        url_validated = False
        connect_line = None
        reapply_line = None
        isolated_line = None
        main_fn = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "URL":
                        url_assign = node.lineno
                        if (
                            isinstance(node.value, ast.Call)
                            and isinstance(node.value.func, ast.Name)
                            and node.value.func.id == "isolated_schema_url"
                        ):
                            url_validated = True
            if isinstance(node, ast.FunctionDef) and node.name == "main":
                main_fn = node
        self.assertIsNotNone(main_fn)
        for node in ast.walk(main_fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "connect" and connect_line is None:
                    connect_line = node.lineno
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if (
                    node.func.id == "reapply_decode_d5_migration"
                    and reapply_line is None
                ):
                    reapply_line = node.lineno
                if (
                    node.func.id == "require_isolated_d5_database"
                    and isolated_line is None
                ):
                    isolated_line = node.lineno
        self.assertIsNotNone(url_assign)
        self.assertTrue(url_validated)
        self.assertIsNotNone(connect_line)
        self.assertIsNotNone(reapply_line)
        self.assertIsNotNone(isolated_line)
        self.assertLess(url_assign, connect_line)
        self.assertLess(connect_line, isolated_line)
        self.assertLess(isolated_line, reapply_line)
        self.assertIn("isolated_schema_url", source)
        self.assertNotIn('os.environ["SJV_DATABASE_URL"]', source)

    def test_writing_db_tests_use_isolated_schema_url(self):
        names = (
            "schema_tests.py",
            "ingest_rejections_preflight_tests.py",
            "ingest_rejections_migration_tests.py",
            "ingest_accept_tests.py",
            "retention_tests.py",
            "recovery_tests.py",
            "ack_loader_tests.py",
            "o4b_tests.py",
            "trusted_esp_accept_tests.py",
            "auth_resolve_tests.py",
            "ack_sweep_tests.py",
            "source_time_uint_tests.py",
            "meter_daily_values_tests.py",
            "meter_daily_recompute_tests.py",
            "raw_telegram_daily_tests.py",
            "ingest_raw_queue_tests.py",
            "meter_daily_close_tests.py",
            "r31_meter_registry_tests.py",
            "sjv_registry_db_tests.py",
            "meter_aes_key_history_tests.py",
            "sjv_meter_import_db_tests.py",
            "building_entrances_migration_tests.py",
            "hca_storage_migration_tests.py",
            "meter_ingress_filter_db_tests.py",
            "meter_ingress_concurrency_tests.py",
            "meter_ingress_ack_db_tests.py",
            "mqtt_rejection_tests.py",
            "target_model_tests.py",
            "source_time_uint_upgrade_seed.py",
            "source_time_uint_upgrade_verify.py",
            "meter_installation_display_migration_verify.py",
            "meter_aes_key_history_upgrade_seed.py",
            "meter_aes_key_history_upgrade_verify.py",
            "meter_aes_audit_index_upgrade_verify.py",
        )
        for name in names:
            source = HERE.joinpath(name).read_text(encoding="utf-8")
            self.assertIn("isolated_schema_url", source, name)
            self.assertNotIn(
                'os.environ["SJV_DATABASE_URL"]',
                source,
                name,
            )


if __name__ == "__main__":
    unittest.main()
