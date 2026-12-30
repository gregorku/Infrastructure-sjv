"""Static checks that audit_logs AES request_id indexes match 0040_post.sql.

These checks do not open a database and do not run Alembic.
"""

from __future__ import annotations

import pathlib
import re
import unittest

from sjv_db.metadata import audit_logs
from sjv_db.sql_script import sql_statements

POST_0040 = (
    pathlib.Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0040_post.sql"
)
MIGRATION_0040 = (
    pathlib.Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0040_meter_aes_key_history.py"
)

AES_INDEXES = (
    (
        "uq_audit_logs_meter_aes_insert_request_id",
        "meter.aes.insert",
        "action = 'meter.aes.insert' AND request_id IS NOT NULL",
    ),
    (
        "uq_audit_logs_meter_aes_rotate_request_id",
        "meter.aes.rotate",
        "action = 'meter.aes.rotate' AND request_id IS NOT NULL",
    ),
    (
        "uq_audit_logs_meter_aes_document_request_id",
        "meter.aes.document_validity",
        "action = 'meter.aes.document_validity' AND request_id IS NOT NULL",
    ),
)

_CREATE_INDEX = re.compile(
    r"CREATE UNIQUE INDEX (?P<name>uq_audit_logs_meter_aes_\w+_request_id)\s+"
    r"ON public\.audit_logs \(request_id\)\s+"
    r"WHERE (?P<where>action = 'meter\.aes\.[^']+'\s+"
    r"AND request_id IS NOT NULL);",
    re.MULTILINE,
)


def _normalize_where(value: str) -> str:
    return " ".join(value.split())


def _strip_sql_line_comments(sql: str) -> str:
    """Drop `--` comments while keeping quoted SQL text."""
    out: list[str] = []
    i = 0
    length = len(sql)
    while i < length:
        if sql[i] == "'":
            out.append(sql[i])
            i += 1
            while i < length:
                out.append(sql[i])
                if sql[i] == "'":
                    if i + 1 < length and sql[i + 1] == "'":
                        out.append(sql[i + 1])
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if sql.startswith("--", i):
            newline = sql.find("\n", i)
            i = length if newline < 0 else newline
            continue
        out.append(sql[i])
        i += 1
    return "".join(out)


def _executed_sql(source: str) -> str:
    # sql_statements() already drops top-level `--` comments the same way
    # Alembic executes 0040_post.sql. Remaining comments can still sit inside
    # dollar-quoted bodies, so those are stripped before command checks.
    return "\n".join(
        _strip_sql_line_comments(statement) for statement in sql_statements(source)
    )


class AuditLogsAesIndexMetadataTest(unittest.TestCase):
    def test_metadata_defines_aes_request_id_indexes(self):
        indexes = {index.name: index for index in audit_logs.indexes}
        for name, _action, where in AES_INDEXES:
            self.assertIn(name, indexes)
            index = indexes[name]
            self.assertTrue(index.unique)
            self.assertEqual([column.name for column in index.columns], ["request_id"])
            predicate = index.dialect_kwargs.get("postgresql_where")
            self.assertIsNotNone(predicate)
            self.assertEqual(_normalize_where(str(predicate)), where)

    def test_0040_post_sql_creates_the_same_aes_indexes(self):
        source = POST_0040.read_text(encoding="utf-8")
        found = {
            match.group("name"): _normalize_where(match.group("where"))
            for match in _CREATE_INDEX.finditer(source)
        }
        self.assertEqual(set(found), {name for name, _action, _where in AES_INDEXES})
        for name, _action, where in AES_INDEXES:
            self.assertEqual(found[name], where)

    def test_0040_keeps_a_matching_existing_index(self):
        source = POST_0040.read_text(encoding="utf-8")
        self.assertIn("IF index_oid IS NOT NULL THEN", source)
        self.assertIn("PERFORM pg_temp.sjv_0040_validate_aes_audit_index(", source)
        self.assertIn("'0040 preflight'", source)
        self.assertIn("'0040 verify'", source)
        executed = _executed_sql(source)
        self.assertNotIn("CREATE UNIQUE INDEX IF NOT EXISTS", executed)
        self.assertNotIn("CREATE INDEX IF NOT EXISTS", executed)
        for name, action, _where in AES_INDEXES:
            self.assertIn(name, source)
            self.assertIn(f"'{action}'", source)

    def test_0040_creates_a_missing_index(self):
        source = POST_0040.read_text(encoding="utf-8")
        self.assertIn("IF index_oid IS NOT NULL THEN", source)
        for name, action, _where in AES_INDEXES:
            self.assertIn(
                f"ELSIF spec.index_name = '{name}' THEN",
                source,
            )
            self.assertIn(f"CREATE UNIQUE INDEX {name}", source)
            self.assertIn(f"WHERE action = '{action}'", source)

    def test_0040_rejects_an_existing_index_with_another_definition(self):
        source = POST_0040.read_text(encoding="utf-8")
        self.assertIn(
            "does not match the approved AES request_id definition",
            source,
        )
        self.assertIn(
            "predicate does not match action = % AND request_id IS NOT NULL",
            source,
        )
        self.assertIn("indisunique IS DISTINCT FROM true", source)
        self.assertIn("indisprimary IS DISTINCT FROM false", source)
        self.assertIn("indisexclusion IS DISTINCT FROM false", source)
        self.assertIn("indimmediate IS DISTINCT FROM true", source)
        self.assertIn("indnullsnotdistinct IS DISTINCT FROM false", source)
        self.assertIn("canon_indisprimary IS DISTINCT FROM false", source)
        self.assertIn("canon_indisexclusion IS DISTINCT FROM false", source)
        self.assertIn("canon_indimmediate IS DISTINCT FROM true", source)
        self.assertIn("canon_indnullsnotdistinct IS DISTINCT FROM false", source)
        self.assertIn("indkey[0] IS DISTINCT FROM request_id_attnum", source)
        self.assertIn("actual_opclass_oid IS DISTINCT FROM expected_opclass_oid", source)
        self.assertIn("actual_indcollation IS DISTINCT FROM request_id_attcollation", source)
        self.assertIn("actual_indoption IS DISTINCT FROM 0", source)
        self.assertIn("approved_pred_fwd", source)
        self.assertIn("approved_pred_rev", source)
        self.assertNotIn("DROP INDEX", source)
        self.assertNotIn("DROP INDEX IF EXISTS", source)

    def test_0040_keeps_owner_role_around_the_index_ensure(self):
        migration = MIGRATION_0040.read_text(encoding="utf-8")
        source = POST_0040.read_text(encoding="utf-8")
        self.assertIn('op.execute("SET ROLE sjv_owner")', migration)
        self.assertTrue(source.rstrip().endswith("RESET ROLE;"))
        self.assertLess(
            source.index("CREATE FUNCTION pg_temp.sjv_0040_validate_aes_audit_index"),
            source.rindex("RESET ROLE;"),
        )


if __name__ == "__main__":
    unittest.main()
