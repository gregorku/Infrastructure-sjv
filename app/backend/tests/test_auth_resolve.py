"""Unit checks for Trusted Auth resolver and topic identity. No database."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from sjv_ingest.auth_resolve import (
    AuthResolveError,
    InactiveDeviceError,
    UnknownDeviceError,
    assert_topic_matches_device,
    resolve_trusted_auth,
)
from sjv_ingest.trusted_esp import TrustedEspAuth


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class TopicIdentityTest(unittest.TestCase):
    def test_exact_topic_match(self):
        code = "ESP-SJV-001"
        self.assertEqual(
            assert_topic_matches_device(f"sjv/v1/dev/{code}/telegrams", code),
            code,
        )

    def test_foreign_device_in_topic(self):
        with self.assertRaises(AuthResolveError):
            assert_topic_matches_device(
                "sjv/v1/dev/ESP-OTHER/telegrams",
                "ESP-SJV-001",
            )

    def test_disallowed_topics(self):
        code = "ESP-SJV-001"
        for topic in (
            f"sjv/v1/dev/{code}/readings",
            f"sjv/v1/dev/{code}/ack",
            f"sjv/v1/dev/{code}/telegrams/extra",
            f"sjv/v2/dev/{code}/telegrams",
            "sjv/v1/dev//telegrams",
            f"prefix/sjv/v1/dev/{code}/telegrams",
        ):
            with self.assertRaises(AuthResolveError, msg=topic):
                assert_topic_matches_device(topic, code)

    def test_empty_inputs(self):
        with self.assertRaises(AuthResolveError):
            assert_topic_matches_device("", "ESP-SJV-001")
        with self.assertRaises(AuthResolveError):
            assert_topic_matches_device("sjv/v1/dev/ESP-SJV-001/telegrams", "")


class ResolveTrustedAuthUnitTest(unittest.TestCase):
    def _conn(self, responses):
        conn = MagicMock()
        conn.execute.side_effect = [_Rows(rows) for rows in responses]
        return conn

    def test_happy_path(self):
        conn = self._conn([[(11, "active")], [(22,)], [(33,)]])
        auth = resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertEqual(auth, TrustedEspAuth(11, 22, 33))
        self.assertEqual(conn.execute.call_count, 3)

    def test_missing_device(self):
        conn = self._conn([[]])
        with self.assertRaises(UnknownDeviceError) as caught:
            resolve_trusted_auth(conn, "missing")
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_disabled_device_is_inactive_not_unknown(self):
        conn = self._conn([[(11, "disabled")]])
        with self.assertRaises(InactiveDeviceError) as caught:
            resolve_trusted_auth(conn, "ESP-DISABLED")
        self.assertEqual(caught.exception.status, "disabled")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertEqual(conn.execute.call_count, 1)

    def test_revoked_device_is_inactive_not_unknown(self):
        conn = self._conn([[(11, "revoked")]])
        with self.assertRaises(InactiveDeviceError) as caught:
            resolve_trusted_auth(conn, "ESP-REVOKED")
        self.assertEqual(caught.exception.status, "revoked")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertEqual(conn.execute.call_count, 1)

    def test_missing_ingest_source(self):
        conn = self._conn([[(11, "active")], []])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_ambiguous_device(self):
        conn = self._conn([[(11, "active"), (12, "active")]])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_ambiguous_ingest_source(self):
        conn = self._conn([[(11, "active")], [(22,), (23,)]])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)

    def test_invalid_device_id_is_auth_resolve_error(self):
        conn = self._conn([[(0, "active")]])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_invalid_non_integer_device_id_is_auth_resolve_error(self):
        conn = self._conn([[("11", "active")]])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)

    def test_database_error_is_not_unknown_or_inactive(self):
        conn = MagicMock()
        conn.execute.side_effect = RuntimeError("database unavailable")
        with self.assertRaises(RuntimeError):
            resolve_trusted_auth(conn, "ESP-SJV-001")

    def test_missing_mqtt_endpoint(self):
        conn = self._conn([[(11, "active")], [(22,)], []])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_inactive_endpoint_filtered(self):
        conn = self._conn([[(11, "active")], [(22,)], []])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_multiple_active_esp_mqtt(self):
        # Schema uq_ingest_endpoints_code prevents two esp-mqtt rows in PG;
        # resolver still fail-closes if the query ever returned two ids.
        conn = self._conn([[(11, "active")], [(22,)], [(33,), (34,)]])
        with self.assertRaises(AuthResolveError) as caught:
            resolve_trusted_auth(conn, "ESP-SJV-001")
        self.assertNotIsInstance(caught.exception, UnknownDeviceError)
        self.assertNotIsInstance(caught.exception, InactiveDeviceError)

    def test_empty_device_code(self):
        with self.assertRaises(AuthResolveError):
            resolve_trusted_auth(MagicMock(), "")


if __name__ == "__main__":
    unittest.main()
