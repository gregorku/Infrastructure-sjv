"""Static checks that revision 0014 keeps its historical meter_installations shape.

These checks do not open a database and do not run Alembic.
"""

from __future__ import annotations

import ast
import pathlib
import unittest

VERSIONS = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions"
MIGRATION_0014 = VERSIONS / "0014_meter_installations.py"
POST_0014 = VERSIONS / "0014_post.sql"
POST_0041 = VERSIONS / "0041_post.sql"


class Historical0014SchemaTest(unittest.TestCase):
    def test_0014_does_not_import_current_meter_installations(self):
        source = MIGRATION_0014.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "sjv_db.metadata":
                imported.extend(alias.name for alias in node.names)
        self.assertNotIn("meter_installations", imported)
        self.assertNotIn("metadata", imported)
        self.assertIn("meter_installations_0014", source)
        self.assertNotIn('Column("display_name"', source)
        self.assertNotIn('Column("display_order"', source)
        self.assertIn('Column("initial_value", Numeric(18, 6), nullable=False)', source)
        self.assertIn("removed_after_installed", source)
        self.assertIn("ex_meter_installations_meter_overlap", source)

    def test_0014_post_sql_keeps_role_grants(self):
        source = POST_0014.read_text(encoding="utf-8")
        self.assertIn("ALTER TABLE public.meter_installations OWNER TO sjv_owner;", source)
        self.assertIn("REVOKE ALL ON TABLE public.meter_installations FROM PUBLIC;", source)
        self.assertIn(
            "GRANT SELECT ON TABLE public.meter_installations TO sjv_readonly;",
            source,
        )
        self.assertIn(
            "GRANT SELECT, INSERT, UPDATE ON TABLE public.meter_installations TO sjv_api;",
            source,
        )
        self.assertTrue(source.rstrip().endswith("RESET ROLE;"))

    def test_0041_preflight_still_requires_missing_display_columns(self):
        source = POST_0041.read_text(encoding="utf-8")
        self.assertIn("0041 preflight: display_name or display_order already exists", source)
        self.assertIn("ADD COLUMN display_name text", source)
        self.assertIn("ADD COLUMN display_order smallint", source)
        self.assertIn("ck_meter_installations_display_name", source)
        self.assertIn("ck_meter_installations_display_order", source)
        self.assertIn("uq_meter_installations_open_apartment_display_order", source)


if __name__ == "__main__":
    unittest.main()
