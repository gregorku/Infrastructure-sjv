"""Unit checks for the MQTT rejection writer. No database."""

from __future__ import annotations

import hashlib
import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock

from psycopg.errors import UniqueViolation

from sjv_ingest.auth_resolve import AuthResolveError, InactiveDeviceError, UnknownDeviceError
from sjv_ingest.mqtt_rejection import (
    EndpointLimitInvariantError,
    MqttRejectionError,
    PayloadTooLargeError,
    classify_pre_tx1_mqtt_rejection,
    enforce_mqtt_batch_limit,
    enforce_mqtt_payload_limit,
    interpret_endpoint_limit,
    mqtt_delivery_sha256,
    previous_utc_month,
    resolve_safe_mqtt_rejection_identity,
    utc_partition_month,
    write_mqtt_rejection,
)
from sjv_ingest.orchestrator import EmptyTelegramsBatchError
from sjv_ingest.wire_esp import WireParseError, parse_esp_telegrams_payload

RECEIVED = datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc)
TOPIC = "sjv/v1/dev/ESP-SJV-001/telegrams"
RAW = b'{"v":1,"items":[]}'


class HashTests(unittest.TestCase):
    def test_hash_is_topic_nul_raw_bytes(self):
        digest = mqtt_delivery_sha256(TOPIC, RAW)
        expected = hashlib.sha256(TOPIC.encode("utf-8") + b"\x00" + RAW).hexdigest()
        self.assertEqual(digest, expected)
        self.assertEqual(len(digest), 64)
        self.assertEqual(digest, digest.lower())
        self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_same_payload_different_topics_differ(self):
        other = "sjv/v1/dev/ESP-OTHER/telegrams"
        self.assertNotEqual(
            mqtt_delivery_sha256(TOPIC, RAW),
            mqtt_delivery_sha256(other, RAW),
        )

    def test_hash_uses_original_bytes_not_reserialized_json(self):
        spaced = b'{ "v": 1 }'
        compact = b'{"v":1}'
        self.assertNotEqual(
            mqtt_delivery_sha256(TOPIC, spaced),
            mqtt_delivery_sha256(TOPIC, compact),
        )


class ClassificationTests(unittest.TestCase):
    def test_unparseable_wire_and_empty_batch(self):
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                WireParseError("payload is not UTF-8"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "unparseable",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                EmptyTelegramsBatchError("empty"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "unparseable",
        )

    def test_invalid_topic_is_unparseable(self):
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("topic is not an allowed ESP telegrams topic"),
                topic="sjv/v1/dev/ESP-SJV-001/readings",
                device_code="ESP-SJV-001",
            ),
            "unparseable",
        )

    def test_topic_mismatch_and_unknown_device_are_auth_failed(self):
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError(
                    "topic device_code does not match authenticated identity"
                ),
                topic="sjv/v1/dev/OTHER/telegrams",
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("active device not found for device_code"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )
        self.assertTrue(issubclass(UnknownDeviceError, AuthResolveError))
        self.assertTrue(issubclass(InactiveDeviceError, AuthResolveError))
        self.assertFalse(issubclass(InactiveDeviceError, UnknownDeviceError))
        self.assertIsNone(
            classify_pre_tx1_mqtt_rejection(
                UnknownDeviceError("device not found for device_code"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            )
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                InactiveDeviceError(
                    "disabled device is not allowed for device_code",
                    status="disabled",
                ),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                InactiveDeviceError(
                    "revoked device is not allowed for device_code",
                    status="revoked",
                ),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )

    def test_missing_endpoint_is_endpoint_disabled(self):
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("active esp-mqtt endpoint not found"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "endpoint_disabled",
        )

    def test_ambiguous_and_missing_source_are_classified(self):
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("ambiguous active device for device_code"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("device ingest_source not found"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("ambiguous device ingest_source"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "auth_failed",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                AuthResolveError("ambiguous active esp-mqtt endpoint"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "endpoint_disabled",
        )
        self.assertEqual(
            classify_pre_tx1_mqtt_rejection(
                PayloadTooLargeError("payload exceeds max_payload_bytes"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            ),
            "payload_too_large",
        )

    def test_missing_msg_key_is_not_an_envelope_rejection(self):
        raw = (
            b'{"v":1,"tx":{"instance":"9f3c51a07be2d410","boot":17,'
            b'"uptime_ms":1,"at":"2026-11-09T13:10:02.100Z"},'
            b'"items":[{"fmt":"A","crc":true,"frame":"2a442d2c"}]}'
        )
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        self.assertEqual(len(parsed.items), 1)
        self.assertIsNone(parsed.items[0].msg_key)
        self.assertIsNone(
            classify_pre_tx1_mqtt_rejection(
                ValueError("not a pre-TX1 envelope error"),
                topic=TOPIC,
                device_code="ESP-SJV-001",
            )
        )


class IdentityAndLimitUnitTests(unittest.TestCase):
    def test_ambiguous_lookup_leaves_fk_null(self):
        conn = MagicMock()
        conn.execute.side_effect = [
            MagicMock(fetchall=lambda: [(1,), (2,)]),
            MagicMock(fetchall=lambda: [(11,), (12,)]),
        ]
        identity = resolve_safe_mqtt_rejection_identity(
            conn, "ESP-SJV-001", topic=TOPIC
        )
        self.assertIsNone(identity["endpoint_id"])
        self.assertIsNone(identity["device_id"])
        self.assertIsNone(identity["ingest_source_id"])

    def test_partial_fk_when_only_endpoint_is_unique(self):
        conn = MagicMock()
        conn.execute.side_effect = [
            MagicMock(fetchall=lambda: [(33,)]),
            MagicMock(fetchall=lambda: []),
        ]
        identity = resolve_safe_mqtt_rejection_identity(
            conn, "ESP-MISSING", topic=TOPIC
        )
        self.assertEqual(identity["endpoint_id"], 33)
        self.assertIsNone(identity["device_id"])
        self.assertIsNone(identity["ingest_source_id"])

    def test_null_limit_means_unlimited(self):
        self.assertIsNone(interpret_endpoint_limit(None, "max_payload_bytes"))
        self.assertEqual(interpret_endpoint_limit(8, "max_payload_bytes"), 8)

    def test_zero_and_negative_limits_are_not_unlimited(self):
        for value in (0, -1):
            with self.assertRaises(EndpointLimitInvariantError):
                interpret_endpoint_limit(value, "max_payload_bytes")
            with self.assertRaises(EndpointLimitInvariantError):
                interpret_endpoint_limit(value, "max_batch_items")

    def test_payload_limit_below_at_and_above(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (4, None)
        enforce_mqtt_payload_limit(conn, 33, b"abc")
        enforce_mqtt_payload_limit(conn, 33, b"abcd")
        with self.assertRaises(PayloadTooLargeError):
            enforce_mqtt_payload_limit(conn, 33, b"abcde")

    def test_batch_limit_below_at_and_above(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (None, 2)
        enforce_mqtt_batch_limit(conn, 33, 1)
        enforce_mqtt_batch_limit(conn, 33, 2)
        with self.assertRaises(PayloadTooLargeError):
            enforce_mqtt_batch_limit(conn, 33, 3)

    def test_null_limits_do_not_reject(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = (None, None)
        enforce_mqtt_payload_limit(conn, 33, b"x" * 1000)
        enforce_mqtt_batch_limit(conn, 33, 100)


class WriterUnitTests(unittest.TestCase):
    def test_requires_autocommit(self):
        conn = MagicMock()
        conn.autocommit = False
        with self.assertRaises(RuntimeError):
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=RAW,
                received_at=RECEIVED,
                reason="unparseable",
            )

    def test_rejects_unknown_reason(self):
        conn = MagicMock()
        conn.autocommit = True
        with self.assertRaises(MqttRejectionError):
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=RAW,
                received_at=RECEIVED,
                reason="replay",
            )

    def test_partition_month_uses_utc(self):
        local = datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc)
        self.assertEqual(utc_partition_month(local), date(2026, 12, 1))
        self.assertEqual(previous_utc_month(date(2026, 1, 1)), date(2025, 12, 1))

    def test_unique_violation_without_matching_row_is_not_success(self):
        conn = MagicMock()
        conn.autocommit = True
        tx = MagicMock()
        tx.__enter__.return_value = None
        tx.__exit__.return_value = False
        conn.transaction.return_value = tx

        def execute(query, params=None):
            result = MagicMock()
            sql = query if isinstance(query, str) else str(query)
            if "pg_advisory_xact_lock" in sql:
                result.fetchone.return_value = (1,)
                return result
            if "FROM ingest_rejections" in sql:
                result.fetchall.return_value = []
                return result
            if "INSERT INTO ingest_rejections" in sql:
                raise UniqueViolation("duplicate")
            result.fetchall.return_value = []
            result.fetchone.return_value = None
            return result

        conn.execute.side_effect = execute
        with self.assertRaises(UniqueViolation):
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=RAW,
                received_at=RECEIVED,
                reason="unparseable",
            )

    def test_insert_failure_is_not_success(self):
        conn = MagicMock()
        conn.autocommit = True
        tx = MagicMock()
        tx.__enter__.return_value = None
        tx.__exit__.return_value = False
        conn.transaction.return_value = tx

        def execute(query, params=None):
            result = MagicMock()
            sql = query if isinstance(query, str) else str(query)
            if "pg_advisory_xact_lock" in sql:
                return result
            if "FROM ingest_rejections" in sql:
                result.fetchall.return_value = []
                return result
            raise RuntimeError("insert failed")

        conn.execute.side_effect = execute
        with self.assertRaises(RuntimeError):
            write_mqtt_rejection(
                conn,
                topic=TOPIC,
                raw=RAW,
                received_at=RECEIVED,
                reason="unparseable",
            )


if __name__ == "__main__":
    unittest.main()
