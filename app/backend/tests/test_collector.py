"""Unit checks for the MQTT collector adapter. No broker and no database."""

from __future__ import annotations

import ast
import json
import threading
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from paho.mqtt.client import MQTT_ERR_SUCCESS
from sjv_collector.config import SUBSCRIBE_QOS, SUBSCRIBE_TOPIC, CollectorConfig
from sjv_collector.delivery import (
    DeliveryJob,
    DeliveryOutcome,
    DeliveryResult,
    device_code_from_topic,
    ingress_fail_closed_diagnostics,
    process_delivery,
    rejection_is_durable,
)
from sjv_collector.mqtt_client import (
    ACK_PUBLISH_QOS,
    ACK_PUBLISH_TIMEOUT_S,
    application_ack_topic,
    build_client,
    publish_application_ack,
    suback_grants_qos1,
)
from sjv_collector.runtime import CollectorRuntime, CollectorStartError
from sjv_ingest.auth_resolve import AuthResolveError, InactiveDeviceError, UnknownDeviceError
from sjv_ingest.contract import Item
from sjv_ingest.meter_ingress_filter import (
    INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
    INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
    INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED,
    INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2,
    INGRESS_FAIL_CLOSED_REJECTED_RAW_WMBUS_MISSING_MSG_KEY,
    INGRESS_FAIL_CLOSED_UNCLASSIFIED,
    IngressDecision,
    IngressFailClosedError,
    IngressStaleAllowError,
    RejectedIngressItem,
    lookup_meter_for_ingress,
    lookup_meter_for_ingress_for_share,
    partition_items_for_ingress,
)
from sjv_ingest.mqtt_rejection import (
    EndpointLimitInvariantError,
    previous_utc_month,
    utc_partition_month,
)
from sjv_ingest.orchestrator import (
    AcceptedTelegramsDelivery,
    EmptyTelegramsBatchError,
    accept_telegrams_delivery,
)
from sjv_ingest.service import IngestRejected
from sjv_ingest.telegram_persist import _load_meter
from sjv_ingest.trusted_esp import TrustedEspAuth
from sjv_ingest.wire_esp import WireParseError, stored_telegrams_payload
from sjv_ingest.wmbus_dll import encode_manufacturer_code

import psycopg
import sjv_collector.runtime as runtime_mod


RECEIVED = datetime(2026, 12, 19, 16, 0, tzinfo=timezone.utc)
TOPIC = "sjv/v1/dev/ESP-SJV-001/telegrams"
RAW = b'{"v":1}'
CURRENT_MONTH = utc_partition_month(RECEIVED)
PREVIOUS_MONTH = previous_utc_month(CURRENT_MONTH)
OLDER_MONTH = date(2026, 10, 1)


_DELIVERY_SEQ = 0


def _job(**overrides):
    global _DELIVERY_SEQ
    _DELIVERY_SEQ += 1
    data = dict(
        topic=TOPIC,
        raw=RAW,
        mid=7,
        qos=1,
        received_at=RECEIVED,
        delivery_id=_DELIVERY_SEQ,
    )
    data.update(overrides)
    return DeliveryJob(**data)


def _accepted(*, payload_id):
    return AcceptedTelegramsDelivery(
        payload_id=payload_id,
        payload_partition_month=None if payload_id is None else RECEIVED.date().replace(day=1),
        device_code="ESP-SJV-001",
        auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
        item_indexes=() if payload_id is None else (0,),
        rejected=(),
    )


class FakeConn:
    def __init__(self, durable=True, *, partition_month=CURRENT_MONTH, error=None):
        self.durable = durable
        self.partition_month = partition_month
        self.error = error
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        if self.error is not None:
            raise self.error
        if not self.durable:
            return SimpleNamespace(fetchone=lambda: None)
        if params is not None and self.partition_month not in params[1:]:
            return SimpleNamespace(fetchone=lambda: None)
        return SimpleNamespace(fetchone=lambda: (self.partition_month,))


class DeviceCodeTests(unittest.TestCase):
    def test_extracts_device_code(self):
        self.assertEqual(device_code_from_topic(TOPIC), "ESP-SJV-001")

    def test_rejects_other_leaf(self):
        self.assertEqual(device_code_from_topic("sjv/v1/dev/ESP-SJV-001/heartbeat"), "")


class PubackDecisionTests(unittest.TestCase):
    def test_tx1_commit_allows_puback(self):
        result = process_delivery(
            FakeConn(),
            _job(),
            accept=lambda *args, **kwargs: _accepted(payload_id=11),
            evaluate=lambda *args, **kwargs: None,
        )
        self.assertEqual(result.outcome, DeliveryOutcome.TX1_COMMITTED)
        self.assertTrue(result.puback_allowed)

    def test_classified_rejection_requires_durable_row(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        allowed = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        denied = process_delivery(FakeConn(durable=False), _job(), accept=boom)
        self.assertEqual(allowed.outcome, DeliveryOutcome.REJECTION_COMMITTED)
        self.assertTrue(allowed.puback_allowed)
        self.assertEqual(denied.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(denied.puback_allowed)

    def test_rejection_hash_only_in_older_partition_withholds_puback(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        conn = FakeConn(durable=True, partition_month=OLDER_MONTH)
        result = process_delivery(conn, _job(), accept=boom)
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)
        sql, params = conn.queries[0]
        self.assertIn("partition_month", sql)
        self.assertEqual(params[1], CURRENT_MONTH)
        self.assertEqual(params[2], PREVIOUS_MONTH)

    def test_rejection_in_previous_month_is_durable(self):
        digest_conn = FakeConn(durable=True, partition_month=PREVIOUS_MONTH)
        self.assertTrue(rejection_is_durable(digest_conn, TOPIC, RAW, RECEIVED))

    def test_sql_error_during_rejection_verify_is_fail_closed(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        result = process_delivery(
            FakeConn(error=RuntimeError("sql verify failed")),
            _job(),
            accept=boom,
        )
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)

    def test_r7_all_reject_builds_ack_and_allows_later_puback(self):
        result = process_delivery(
            FakeConn(),
            _job(),
            accept=lambda *args, **kwargs: _accepted(payload_id=None),
            evaluate=lambda conn, accepted: SimpleNamespace(application_ack=object()),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.R7_ALL_REJECT)
        self.assertTrue(result.puback_allowed)
        self.assertIsNotNone(result.evaluated)

    def test_isolated_only_batch_allows_puback_without_ack(self):
        result = process_delivery(
            FakeConn(),
            _job(),
            accept=lambda *args, **kwargs: AcceptedTelegramsDelivery(
                payload_id=None,
                payload_partition_month=None,
                device_code="ESP-SJV-001",
                auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
                item_indexes=(),
                rejected=(),
                isolated_count=1,
                batch_item_count=1,
            ),
        )
        self.assertEqual(result.outcome, DeliveryOutcome.ISOLATED_REJECT)
        self.assertTrue(result.puback_allowed)
        self.assertIsNone(result.evaluated)

    def test_r7_all_reject_ack_build_failure_withholds_puback(self):
        def boom_evaluate(conn, accepted):
            raise RuntimeError("ack build failed")

        result = process_delivery(
            FakeConn(),
            _job(),
            accept=lambda *args, **kwargs: _accepted(payload_id=None),
            evaluate=boom_evaluate,
        )
        self.assertEqual(result.outcome, DeliveryOutcome.R7_ALL_REJECT)
        self.assertFalse(result.puback_allowed)

    def test_unknown_device_is_unauthorized_without_rejection_verify(self):
        conn = FakeConn()
        accept_calls = []

        def boom(*args, **kwargs):
            accept_calls.append(kwargs.get("device_code"))
            raise UnknownDeviceError("active device not found for device_code")

        result = process_delivery(conn, _job(), accept=boom)
        self.assertEqual(result.outcome, DeliveryOutcome.UNAUTHORIZED_DEVICE)
        self.assertTrue(result.puback_allowed)
        self.assertEqual(accept_calls, ["ESP-SJV-001"])
        self.assertEqual(conn.queries, [])

    def test_disabled_device_requires_durable_auth_failed_rejection(self):
        def boom(*args, **kwargs):
            raise InactiveDeviceError(
                "disabled device is not allowed for device_code",
                status="disabled",
            )

        allowed = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        denied = process_delivery(FakeConn(durable=False), _job(), accept=boom)
        self.assertEqual(allowed.outcome, DeliveryOutcome.REJECTION_COMMITTED)
        self.assertTrue(allowed.puback_allowed)
        self.assertIsNone(allowed.evaluated)
        self.assertEqual(denied.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(denied.puback_allowed)

    def test_revoked_device_requires_durable_auth_failed_rejection(self):
        def boom(*args, **kwargs):
            raise InactiveDeviceError(
                "revoked device is not allowed for device_code",
                status="revoked",
            )

        allowed = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        denied = process_delivery(FakeConn(durable=False), _job(), accept=boom)
        self.assertEqual(allowed.outcome, DeliveryOutcome.REJECTION_COMMITTED)
        self.assertTrue(allowed.puback_allowed)
        self.assertIsNone(allowed.evaluated)
        self.assertEqual(denied.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(denied.puback_allowed)

    def test_inactive_device_verify_error_is_fail_closed(self):
        def boom(*args, **kwargs):
            raise InactiveDeviceError(
                "disabled device is not allowed for device_code",
                status="disabled",
            )

        result = process_delivery(
            FakeConn(error=RuntimeError("rejection verify failed")),
            _job(),
            accept=boom,
        )
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)

    def test_missing_source_remains_classified_system_error(self):
        def boom(*args, **kwargs):
            raise AuthResolveError("device ingest_source not found")

        result = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        self.assertEqual(result.outcome, DeliveryOutcome.REJECTION_COMMITTED)
        self.assertTrue(result.puback_allowed)

    def test_missing_endpoint_remains_classified_system_error(self):
        def boom(*args, **kwargs):
            raise AuthResolveError("active esp-mqtt endpoint not found")

        result = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        self.assertEqual(result.outcome, DeliveryOutcome.REJECTION_COMMITTED)
        self.assertTrue(result.puback_allowed)

    def _ingress_fail_closed(self, phase, cause, reason_code=INGRESS_FAIL_CLOSED_UNCLASSIFIED):
        try:
            raise cause
        except Exception as original:
            try:
                raise IngressFailClosedError(phase, reason_code=reason_code) from original
            except IngressFailClosedError as wrapped:
                return wrapped

    def test_ingress_fail_closed_logs_lookup_cause_and_sqlstate(self):
        secret_id = "27282728"
        secret_payload = "SECRET_PAYLOAD"
        secret_url = "postgresql://sjv:secret@db/sjv"
        cause = psycopg.errors.InsufficientPrivilege(
            f"permission denied for {secret_id} {secret_payload} {secret_url}"
        )
        wrapped = self._ingress_fail_closed(
            "allowlist lookup failed",
            cause,
            INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
        )
        diag = ingress_fail_closed_diagnostics(wrapped)
        self.assertTrue(diag["cause_present"])
        self.assertEqual(diag["cause_type"], "InsufficientPrivilege")
        self.assertEqual(diag["sqlstate"], "42501")
        self.assertEqual(diag["allowlist_phase"], "allowlist lookup failed")
        self.assertEqual(diag["reason_code"], INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED)
        self.assertIs(wrapped.__cause__, cause)

        def boom(*args, **kwargs):
            raise wrapped

        with self.assertLogs("sjv_collector.delivery", level="ERROR") as captured:
            result = process_delivery(FakeConn(), _job(), accept=boom)
        text = "\n".join(captured.output)
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)
        self.assertIn("event=fail_closed", text)
        self.assertIn("cause_present=True", text)
        self.assertIn("cause_type=InsufficientPrivilege", text)
        self.assertIn("sqlstate=42501", text)
        self.assertIn("allowlist_phase=allowlist lookup failed", text)
        self.assertIn("reason_code=ALLOWLIST_LOOKUP_FAILED", text)
        self.assertNotIn(secret_id, text)
        self.assertNotIn(secret_payload, text)
        self.assertNotIn(secret_url, text)
        self.assertNotIn("postgresql://", text)

    def test_ingress_fail_closed_logs_locked_lookup_phase(self):
        cause = psycopg.errors.UndefinedFunction("function sjv_meter_ingress_lock missing")
        wrapped = self._ingress_fail_closed(
            "allowlist locked lookup failed",
            cause,
            INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
        )
        diag = ingress_fail_closed_diagnostics(wrapped)
        self.assertEqual(diag["cause_type"], "UndefinedFunction")
        self.assertEqual(diag["sqlstate"], "42883")
        self.assertEqual(diag["allowlist_phase"], "allowlist locked lookup failed")
        self.assertEqual(
            diag["reason_code"], INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED
        )

        def boom(*args, **kwargs):
            raise wrapped

        with self.assertLogs("sjv_collector.delivery", level="ERROR") as captured:
            result = process_delivery(FakeConn(), _job(), accept=boom)
        text = "\n".join(captured.output)
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)
        self.assertIn("allowlist_phase=allowlist locked lookup failed", text)
        self.assertIn("reason_code=ALLOWLIST_LOCKED_LOOKUP_FAILED", text)
        self.assertNotIn("allowlist lookup failed", text.replace("allowlist locked lookup failed", ""))

    def test_ingress_fail_closed_without_cause_keeps_fail_closed(self):
        def boom(*args, **kwargs):
            raise IngressFailClosedError("allowlist lookup failed")

        with self.assertLogs("sjv_collector.delivery", level="ERROR") as captured:
            result = process_delivery(FakeConn(), _job(), accept=boom)
        text = "\n".join(captured.output)
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)
        self.assertIn("cause_present=False", text)
        self.assertIn("cause_type=None", text)
        self.assertIn("sqlstate=None", text)
        self.assertIn("reason_code=UNCLASSIFIED", text)

    def test_ingress_fail_closed_default_reason_code_is_unclassified(self):
        exc = IngressFailClosedError("allowlist")
        self.assertEqual(exc.reason_code, INGRESS_FAIL_CLOSED_UNCLASSIFIED)
        self.assertEqual(str(exc), "allowlist")
        self.assertIsNone(exc.__cause__)
        self.assertEqual(
            ingress_fail_closed_diagnostics(exc)["reason_code"],
            INGRESS_FAIL_CLOSED_UNCLASSIFIED,
        )
        for invalid in ("NOT_A_CODE", None, 1, ["ALLOWLIST_LOOKUP_FAILED"], {"code": "x"}):
            invalid_exc = IngressFailClosedError("allowlist", reason_code=invalid)
            self.assertEqual(invalid_exc.reason_code, INGRESS_FAIL_CLOSED_UNCLASSIFIED)
            invalid_exc.reason_code = invalid
            self.assertEqual(
                ingress_fail_closed_diagnostics(invalid_exc)["reason_code"],
                INGRESS_FAIL_CLOSED_UNCLASSIFIED,
            )

    def _assert_fail_closed_log(self, exc, reason_code, *, secrets=()):
        with self.assertLogs("sjv_collector.delivery", level="ERROR") as captured:
            result = process_delivery(
                FakeConn(),
                _job(),
                accept=lambda *args, **kwargs: (_ for _ in ()).throw(exc),
            )
        text = "\n".join(captured.output)
        self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)
        self.assertFalse(result.puback_allowed)
        self.assertIn("event=fail_closed", text)
        self.assertIn(f"reason_code={reason_code}", text)
        self.assertIn("cause_present=", text)
        self.assertIn("cause_type=", text)
        self.assertIn("sqlstate=", text)
        self.assertIn("allowlist_phase=", text)
        for secret in secrets:
            self.assertNotIn(secret, text)
        return text

    def test_production_reason_codes_from_fail_closed_sites(self):
        secret_id = "27282728"
        secret_wmbus = "a1b2c3d4"
        secret_msg_key = "9f3c51a07be2d410-17-1"
        race_msg_keys = (
            "9f3c51a07be2d410-17-1",
            "9f3c51a07be2d410-17-2",
            "9f3c51a07be2d410-17-3",
            "9f3c51a07be2d410-17-4",
        )
        secret_url = "postgresql://sjv:secret@db/sjv"
        cause = psycopg.errors.InsufficientPrivilege(
            f"permission denied for wmbus_id={secret_id} payload=SECRET {secret_url}"
        )
        secrets = (
            secret_id,
            secret_wmbus,
            secret_msg_key,
            *race_msg_keys,
            secret_url,
            "SECRET",
            "postgresql://",
        )

        class BoomConn:
            def execute(self, *args, **kwargs):
                raise cause

        with self.assertRaises(IngressFailClosedError) as lookup_ctx:
            lookup_meter_for_ingress(BoomConn(), "TST", secret_id)
        lookup_exc = lookup_ctx.exception
        self.assertEqual(str(lookup_exc), "allowlist lookup failed")
        self.assertEqual(lookup_exc.reason_code, INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED)
        self.assertIs(lookup_exc.__cause__, cause)
        self.assertEqual(lookup_exc.__cause__.sqlstate, "42501")
        lookup_diag = ingress_fail_closed_diagnostics(lookup_exc)
        self.assertEqual(lookup_diag["reason_code"], INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED)
        self.assertEqual(lookup_diag["sqlstate"], "42501")
        lookup_text = self._assert_fail_closed_log(
            lookup_exc,
            INGRESS_FAIL_CLOSED_ALLOWLIST_LOOKUP_FAILED,
            secrets=secrets,
        )
        self.assertIn("cause_present=True", lookup_text)
        self.assertIn("cause_type=InsufficientPrivilege", lookup_text)
        self.assertIn("sqlstate=42501", lookup_text)

        with self.assertRaises(IngressFailClosedError) as locked_ctx:
            lookup_meter_for_ingress_for_share(BoomConn(), "TST", secret_id)
        locked_exc = locked_ctx.exception
        self.assertEqual(str(locked_exc), "allowlist locked lookup failed")
        self.assertEqual(
            locked_exc.reason_code, INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED
        )
        self.assertIs(locked_exc.__cause__, cause)
        self.assertEqual(
            ingress_fail_closed_diagnostics(locked_exc)["sqlstate"],
            "42501",
        )
        self._assert_fail_closed_log(
            locked_exc,
            INGRESS_FAIL_CLOSED_ALLOWLIST_LOCKED_LOOKUP_FAILED,
            secrets=secrets,
        )

        class UnknownConn:
            def execute(self, *args, **kwargs):
                return SimpleNamespace(fetchone=lambda: None)

        frame = bytes([0x2E, 0x44]) + encode_manufacturer_code("TST") + bytes.fromhex(
            secret_wmbus
        )
        item = Item(index=0, original=frame, message_kind="raw_wmbus", msg_key=None)
        from sjv_ingest.meter_ingress_filter import AggregatedRejectStats

        stats = AggregatedRejectStats()
        allowed, rejected = partition_items_for_ingress(UnknownConn(), (item,), stats)
        self.assertEqual(allowed, ())
        self.assertEqual(rejected, ())
        self.assertEqual(stats.isolated, 1)

        class MissingMeterConn:
            def execute(self, *args, **kwargs):
                return SimpleNamespace(fetchone=lambda: None)

        with self.assertRaises(IngressFailClosedError) as meter_ctx:
            _load_meter(MissingMeterConn(), 9)
        meter_exc = meter_ctx.exception
        self.assertEqual(str(meter_exc), "meter row disappeared during TX2")
        self.assertEqual(
            meter_exc.reason_code,
            INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2,
        )
        meter_text = self._assert_fail_closed_log(
            meter_exc,
            INGRESS_FAIL_CLOSED_METER_ROW_DISAPPEARED_TX2,
            secrets=secrets,
        )
        self.assertIn("allowlist_phase=None", meter_text)

        allowed_items = tuple(
            Item(
                index=index,
                original=frame,
                message_kind="raw_wmbus",
                msg_key=msg_key,
            )
            for index, msg_key in enumerate(race_msg_keys)
        )
        accept_calls = []

        def reject_next_allowed_item(conn, delivery):
            del conn
            remaining_keys = tuple(item.msg_key for item in delivery.items)
            self.assertGreaterEqual(len(remaining_keys), 2)
            raced_key = remaining_keys[0]
            accept_calls.append(remaining_keys)
            raise IngressStaleAllowError(
                (
                    RejectedIngressItem(
                        msg_key=raced_key,
                        decision=IngressDecision.REJECT_UNKNOWN,
                    ),
                )
            )

        auth = TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3)
        parsed = SimpleNamespace(items=allowed_items, received_at=RECEIVED)
        race_raw = json.dumps(
            {
                "v": 1,
                "tx": {
                    "instance": "9f3c51a07be2d410",
                    "boot": 17,
                    "uptime_ms": 1,
                    "at": "2026-12-19T16:00:00Z",
                },
                "items": [
                    {
                        "msg_key": msg_key,
                        "fmt": "A",
                        "crc": True,
                        "frame": frame.hex(),
                        "rssi": -80,
                    }
                    for msg_key in race_msg_keys
                ],
            },
            separators=(",", ":"),
        ).encode("utf-8")
        stored_calls = []

        def tracking_stored(raw, keep_indexes, *, parsed_item_count):
            stored_calls.append((raw, tuple(keep_indexes), parsed_item_count))
            return stored_telegrams_payload(
                raw,
                keep_indexes,
                parsed_item_count=parsed_item_count,
            )

        with (
            patch("sjv_ingest.orchestrator.assert_topic_matches_device"),
            patch("sjv_ingest.orchestrator.resolve_trusted_auth", return_value=auth),
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch(
                "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
                return_value=parsed,
            ),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
            patch(
                "sjv_ingest.orchestrator.partition_items_for_ingress",
                return_value=(allowed_items, ()),
            ),
            patch(
                "sjv_ingest.orchestrator.stored_telegrams_payload",
                side_effect=tracking_stored,
            ),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                side_effect=reject_next_allowed_item,
            ),
        ):
            with self.assertRaises(IngressFailClosedError) as race_ctx:
                accept_telegrams_delivery(
                    FakeConn(),
                    topic=TOPIC,
                    device_code="ESP-SJV-001",
                    raw=race_raw,
                    received_at=RECEIVED,
                )
        self.assertEqual(len(accept_calls), 3)
        self.assertEqual(accept_calls[0], race_msg_keys)
        self.assertEqual(accept_calls[1], race_msg_keys[1:])
        self.assertEqual(accept_calls[2], race_msg_keys[2:])
        self.assertEqual(len(stored_calls), 3)
        self.assertEqual(
            [call[1] for call in stored_calls],
            [(0, 1, 2, 3), (1, 2, 3), (2, 3)],
        )
        for stored_raw, _indexes, parsed_item_count in stored_calls:
            self.assertEqual(stored_raw, race_raw)
            self.assertEqual(parsed_item_count, 4)
        race_exc = race_ctx.exception
        self.assertEqual(
            str(race_exc),
            "ingress allowlist raced repeatedly; fail-closed without TX1",
        )
        self.assertEqual(
            race_exc.reason_code,
            INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED,
        )
        race_text = self._assert_fail_closed_log(
            race_exc,
            INGRESS_FAIL_CLOSED_ALLOWLIST_RACE_RETRIES_EXHAUSTED,
            secrets=secrets,
        )
        self.assertIn("allowlist_phase=None", race_text)

    def test_fail_closed_errors_withhold_puback(self):
        errors = (
            IngressFailClosedError("allowlist"),
            IngestRejected(()),
            EndpointLimitInvariantError("limit"),
            RuntimeError("other"),
        )
        for exc in errors:
            def boom(*args, _exc=exc, **kwargs):
                raise _exc

            result = process_delivery(FakeConn(), _job(), accept=boom)
            self.assertFalse(result.puback_allowed, msg=type(exc).__name__)
            self.assertEqual(result.outcome, DeliveryOutcome.FAIL_CLOSED)

    def test_auth_error_is_classified_when_durable(self):
        def boom(*args, **kwargs):
            raise AuthResolveError("unknown device")

        result = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        self.assertTrue(result.puback_allowed)

    def test_empty_batch_is_classified_when_durable(self):
        def boom(*args, **kwargs):
            raise EmptyTelegramsBatchError("empty")

        result = process_delivery(FakeConn(durable=True), _job(), accept=boom)
        self.assertTrue(result.puback_allowed)

    def test_passes_original_topic_and_raw(self):
        seen = {}

        def capture(conn, **kwargs):
            seen.update(kwargs)
            return _accepted(payload_id=4)

        process_delivery(FakeConn(), _job(), accept=capture)
        self.assertEqual(seen["topic"], TOPIC)
        self.assertEqual(seen["device_code"], "ESP-SJV-001")
        self.assertIs(seen["raw"], RAW)
        self.assertEqual(seen["received_at"], RECEIVED)

    def test_qos_other_than_one_is_fail_closed(self):
        result = process_delivery(FakeConn(), _job(qos=0))
        self.assertFalse(result.puback_allowed)


def _runtime():
    return CollectorRuntime(
        CollectorConfig(
            database_url="postgresql://example",
            mqtt_host="sjv-mosquitto",
            mqtt_port=1883,
            mqtt_username="sjv-collector",
            mqtt_password="unused",
            client_id="sjv-collector",
            worker_count=1,
            queue_size=2,
            heartbeat_path=None,
        )
    )


class RuntimeFailClosedTests(unittest.TestCase):
    def setUp(self):
        self.runtime = _runtime()
        self.runtime._accepting.set()
        self.acks = []
        self._original_puback = runtime_mod.send_puback
        runtime_mod.send_puback = lambda client, mid, qos: self.acks.append(mid) or True
        self.runtime._client = SimpleNamespace(is_connected=lambda: True)
        self.runtime._mqtt_io.start()

    def tearDown(self):
        runtime_mod.send_puback = self._original_puback
        if self.runtime._mqtt_io._started:
            self.runtime._mqtt_io.stop()

    def _handle(self, accept, conn=None):
        original = runtime_mod.process_delivery

        def process(conn_worker, job):
            return original(conn_worker, job, accept=accept)

        runtime_mod.process_delivery = process
        try:
            return self.runtime._handle_job(conn or FakeConn(), _job())
        finally:
            runtime_mod.process_delivery = original

    def _assert_fail_closed_stopped(self):
        self.assertEqual(self.acks, [])
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())

    def test_ingress_fail_closed_error_stops_runtime(self):
        def boom(*args, **kwargs):
            raise IngressFailClosedError("allowlist")

        self._handle(boom)
        self._assert_fail_closed_stopped()

    def test_ingest_rejected_stops_runtime(self):
        def boom(*args, **kwargs):
            raise IngestRejected(())

        self._handle(boom)
        self._assert_fail_closed_stopped()

    def test_endpoint_limit_invariant_stops_runtime(self):
        def boom(*args, **kwargs):
            raise EndpointLimitInvariantError("limit")

        self._handle(boom)
        self._assert_fail_closed_stopped()

    def test_rejection_verify_error_stops_runtime(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        self._handle(boom, conn=FakeConn(error=RuntimeError("sql verify failed")))
        self._assert_fail_closed_stopped()

    def test_r7_all_reject_does_not_stop_runtime(self):
        def accept(*args, **kwargs):
            return _accepted(payload_id=None)

        original = runtime_mod.process_delivery

        def process(conn_worker, job):
            return original(
                conn_worker,
                job,
                accept=accept,
                evaluate=lambda conn, accepted: SimpleNamespace(application_ack=object()),
            )

        runtime_mod.process_delivery = process
        try:
            self.runtime._handle_job(FakeConn(), _job())
        finally:
            runtime_mod.process_delivery = original
        self.assertEqual(self.acks, [])
        self.assertFalse(self.runtime.ingress_blocked)
        self.assertTrue(self.runtime._accepting.is_set())

    def test_isolated_reject_does_not_stop_runtime(self):
        def accept(*args, **kwargs):
            return AcceptedTelegramsDelivery(
                payload_id=None,
                payload_partition_month=None,
                device_code="ESP-SJV-001",
                auth=TrustedEspAuth(device_id=1, ingest_source_id=2, endpoint_id=3),
                item_indexes=(),
                rejected=(),
                isolated_count=1,
                batch_item_count=1,
            )

        self.runtime._client = SimpleNamespace(is_connected=lambda: True)
        with self.assertLogs("sjv_collector.delivery", level="INFO") as captured:
            self._handle(accept)
        text = "\n".join(captured.output)
        self.assertEqual(self.acks, [7])
        self.assertFalse(self.runtime.ingress_blocked)
        self.assertTrue(self.runtime._accepting.is_set())
        self.assertIn("event=isolated_reject", text)
        self.assertIn("reason_code=REJECTED_RAW_WMBUS_MISSING_MSG_KEY", text)
        self.assertNotIn(RAW.decode("utf-8"), text)
        later = _job(mid=8, topic="sjv/v1/dev/ESP-SJV-002/telegrams")

        def later_accept(*args, **kwargs):
            raise UnknownDeviceError("active device not found for device_code")

        original = runtime_mod.process_delivery

        def process(conn_worker, job):
            return original(conn_worker, job, accept=later_accept)

        runtime_mod.process_delivery = process
        try:
            self.runtime._handle_job(FakeConn(), later)
        finally:
            runtime_mod.process_delivery = original
        self.assertEqual(self.acks, [7, 8])
        self.assertFalse(self.runtime.ingress_blocked)

    def test_unauthorized_device_does_not_stop_runtime(self):
        def boom(*args, **kwargs):
            raise UnknownDeviceError("active device not found for device_code")

        self.runtime._client = SimpleNamespace(is_connected=lambda: True)
        self._handle(boom)
        self.assertEqual(self.acks, [7])
        self.assertFalse(self.runtime.ingress_blocked)
        self.assertTrue(self.runtime._accepting.is_set())

    def test_fail_closed_skips_later_job_without_puback(self):
        def boom(*args, **kwargs):
            raise IngressFailClosedError("allowlist")

        self._handle(boom)
        later = _job(mid=8)
        self.runtime._handle_job(FakeConn(), later)
        self.assertEqual(self.acks, [])
        self.assertTrue(self.runtime.ingress_blocked)

    def test_inflight_tx1_skips_puback_after_other_worker_fail_closed(self):
        self.runtime._client = SimpleNamespace(is_connected=lambda: True)
        b_entered = threading.Event()
        allow_b_tx1 = threading.Event()
        tx2_attempted = threading.Event()
        original_process = runtime_mod.process_delivery
        original_tx2 = runtime_mod.finish_tx2

        def process(conn_worker, job):
            if job.mid == 11:
                b_entered.set()
                if not allow_b_tx1.wait(5):
                    raise TimeoutError("worker B TX1 was not released")
                return DeliveryResult(
                    outcome=DeliveryOutcome.TX1_COMMITTED,
                    puback_allowed=True,
                    accepted=_accepted(payload_id=21),
                )
            if job.mid == 12:
                if not b_entered.wait(5):
                    raise TimeoutError("worker B did not enter process_delivery")
                return DeliveryResult(
                    outcome=DeliveryOutcome.FAIL_CLOSED,
                    puback_allowed=False,
                    error=IngressFailClosedError("allowlist"),
                )
            return original_process(conn_worker, job)

        def finish(conn_worker, result):
            tx2_attempted.set()
            return None

        runtime_mod.process_delivery = process
        runtime_mod.finish_tx2 = finish
        worker_b = threading.Thread(
            target=self.runtime._handle_job,
            args=(FakeConn(), _job(mid=11)),
        )
        worker_a = threading.Thread(
            target=self.runtime._handle_job,
            args=(FakeConn(), _job(mid=12)),
        )
        try:
            worker_b.start()
            self.assertTrue(b_entered.wait(5))
            worker_a.start()
            worker_a.join(5)
            self.assertFalse(worker_a.is_alive())
            self.assertTrue(self.runtime.ingress_blocked)
            allow_b_tx1.set()
            worker_b.join(5)
            self.assertFalse(worker_b.is_alive())
        finally:
            allow_b_tx1.set()
            runtime_mod.process_delivery = original_process
            runtime_mod.finish_tx2 = original_tx2
        self.assertEqual(self.acks, [])
        self.assertTrue(tx2_attempted.is_set())
        self.assertIn(("tx1_committed", 21), self.runtime.events)
        self.assertFalse(any(event[0] == "puback" for event in self.runtime.events))
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())

    def test_reconnect_does_not_resume_blocked_ingress(self):
        self.runtime._block_ingress(reason="test")
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())
        with self.assertRaises(CollectorStartError):
            self.runtime._start_mqtt()
        self.assertTrue(self.runtime.ingress_blocked)
        self.assertFalse(self.runtime._accepting.is_set())


class CallbackAndClientTests(unittest.TestCase):
    def test_callback_source_has_no_database_imports(self):
        source = Path(__file__).resolve().parents[1] / "sjv_collector" / "runtime.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        on_message = None
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_on_message":
                on_message = node
        self.assertIsNotNone(on_message)
        text = ast.get_source_segment(source.read_text(encoding="utf-8"), on_message)
        self.assertIsNotNone(text)
        for forbidden in (
            "accept_telegrams_delivery",
            "psycopg",
            "process_delivery",
            "classify_ingress_delivery",
            "client.ack",
            "send_puback",
        ):
            self.assertNotIn(forbidden, text)
        self.assertIn("ingress_jobs.put_nowait", text)
        self.assertNotIn("runtime.jobs.put_nowait", text)

    def test_sigterm_handler_stops_runtime(self):
        source = (
            Path(__file__).resolve().parents[1] / "sjv_collector" / "runtime.py"
        ).read_text(encoding="utf-8")
        self.assertIn("signal.SIGTERM", source)
        self.assertIn("runtime.stop()", source)

    def test_runtime_waits_for_workers_and_suback(self):
        source = (
            Path(__file__).resolve().parents[1] / "sjv_collector" / "runtime.py"
        ).read_text(encoding="utf-8")
        self.assertIn("on_subscribe", source)
        self.assertIn("_wait_for_workers", source)
        self.assertIn("MQTT SUBACK QoS 1 was not received", source)
        self.assertNotIn("MQTT CONNACK was not received", source)

    def test_client_uses_manual_ack_and_persistent_session(self):
        config = CollectorConfig(
            database_url="postgresql://example",
            mqtt_host="sjv-mosquitto",
            mqtt_port=1883,
            mqtt_username="sjv-collector",
            mqtt_password="unused",
            client_id="sjv-collector",
            worker_count=1,
            queue_size=2,
            heartbeat_path=None,
        )
        client = build_client(config)
        self.assertTrue(client._manual_ack)
        self.assertFalse(client._clean_session)
        self.assertEqual(client._client_id, b"sjv-collector")
        self.assertFalse(client.suppress_exceptions)
        self.assertEqual(SUBSCRIBE_TOPIC, "sjv/v1/dev/+/telegrams")
        self.assertEqual(SUBSCRIBE_QOS, 1)

    def test_suback_requires_granted_qos1(self):
        self.assertTrue(suback_grants_qos1([SimpleNamespace(value=1, is_failure=False)]))
        self.assertFalse(suback_grants_qos1([SimpleNamespace(value=0, is_failure=False)]))
        self.assertFalse(suback_grants_qos1([SimpleNamespace(value=0x80, is_failure=True)]))
        self.assertFalse(suback_grants_qos1([]))


class FakePublishInfo:
    def __init__(self, rc=MQTT_ERR_SUCCESS, published=True):
        self.rc = rc
        self.published = published
        self.wait_timeout = None

    def wait_for_publish(self, timeout=None):
        self.wait_timeout = timeout

    def is_published(self):
        return self.published


class FakeAckClient:
    def __init__(self, *, connected=True, rc=MQTT_ERR_SUCCESS, published=True):
        self.connected = connected
        self.rc = rc
        self.published = published
        self.calls = []
        self.acks = []
        self.last_info = None

    def is_connected(self):
        return self.connected

    def ack(self, mid, qos):
        self.acks.append((mid, qos))
        return MQTT_ERR_SUCCESS

    def publish(self, topic, payload, qos=0, retain=False):
        self.calls.append(
            {"topic": topic, "payload": payload, "qos": qos, "retain": retain}
        )
        self.last_info = FakePublishInfo(rc=self.rc, published=self.published)
        return self.last_info


def _ack(status="accepted", msg_key="9f3c51a07be2d410-17-1"):
    wire = {"v": 1, "results": [{"msg_key": msg_key, "status": status}]}
    return SimpleNamespace(to_wire=lambda: wire, wire=wire)


def _evaluated(*, ack, item_count=1):
    return SimpleNamespace(
        application_ack=ack,
        evaluations=tuple(object() for _ in range(item_count)),
        accepted=_accepted(payload_id=11),
    )


class ApplicationAckPublishAdapterTests(unittest.TestCase):
    def test_publishes_wire_payload_qos1_retain_false(self):
        client = FakeAckClient()
        ack = _ack("invalid")
        self.assertTrue(publish_application_ack(client, "ESP-SJV-001", ack))
        self.assertEqual(len(client.calls), 1)
        call = client.calls[0]
        self.assertEqual(call["topic"], "sjv/v1/dev/ESP-SJV-001/ack")
        self.assertEqual(call["qos"], ACK_PUBLISH_QOS)
        self.assertEqual(call["qos"], 1)
        self.assertFalse(call["retain"])
        self.assertEqual(json.loads(call["payload"]), ack.to_wire())
        self.assertEqual(client.last_info.wait_timeout, ACK_PUBLISH_TIMEOUT_S)

    def test_none_ack_is_not_published(self):
        client = FakeAckClient()
        self.assertFalse(publish_application_ack(client, "ESP-SJV-001", None))
        self.assertEqual(client.calls, [])

    def test_publish_rc_failure_is_not_success(self):
        client = FakeAckClient(rc=4)
        self.assertFalse(publish_application_ack(client, "ESP-SJV-001", _ack()))
        self.assertEqual(len(client.calls), 1)

    def test_broker_confirm_timeout_is_not_success(self):
        client = FakeAckClient(published=False)
        self.assertFalse(publish_application_ack(client, "ESP-SJV-001", _ack(), timeout=0.1))
        self.assertEqual(client.last_info.wait_timeout, 0.1)

    def test_ack_topic_uses_device_code(self):
        self.assertEqual(
            application_ack_topic("ESP-SJV-001"),
            "sjv/v1/dev/ESP-SJV-001/ack",
        )


class RuntimeApplicationAckTests(unittest.TestCase):
    def setUp(self):
        self.runtime = _runtime()
        self.runtime._accepting.set()
        self.client = FakeAckClient()
        self.runtime._client = self.client
        self.runtime._mqtt_io.start()
        self._original_process = runtime_mod.process_delivery
        self._original_tx2 = runtime_mod.finish_tx2

    def tearDown(self):
        runtime_mod.process_delivery = self._original_process
        runtime_mod.finish_tx2 = self._original_tx2
        if self.runtime._mqtt_io._started:
            self.runtime._mqtt_io.stop()

    def _tx1_result(self, *, payload_id=11):
        return DeliveryResult(
            outcome=DeliveryOutcome.TX1_COMMITTED,
            puback_allowed=True,
            accepted=_accepted(payload_id=payload_id),
        )

    def test_publish_happens_after_tx2_with_topic_and_wire_payload(self):
        order = []
        ack = _ack("accepted")

        def process(conn, job):
            order.append("tx1")
            return self._tx1_result()

        def finish(conn, result):
            order.append("tx2")
            return _evaluated(ack=ack)

        runtime_mod.process_delivery = process
        runtime_mod.finish_tx2 = finish
        original_publish = self.client.publish

        def publish(topic, payload, qos=0, retain=False):
            order.append("ack")
            return original_publish(topic, payload, qos=qos, retain=retain)

        self.client.publish = publish
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(order, ["tx1", "tx2", "ack"])
        self.assertEqual(self.client.acks, [(7, 1)])
        names = [event[0] for event in self.runtime.events]
        self.assertLess(names.index("puback"), names.index("tx2_finished"))
        self.assertEqual(len(self.client.calls), 1)
        call = self.client.calls[0]
        self.assertEqual(call["topic"], application_ack_topic("ESP-SJV-001"))
        self.assertEqual(call["qos"], 1)
        self.assertFalse(call["retain"])
        self.assertEqual(json.loads(call["payload"]), ack.to_wire())
        names = [event[0] for event in self.runtime.events]
        self.assertLess(names.index("tx2_finished"), names.index("application_ack"))

    def test_none_ack_does_not_publish(self):
        runtime_mod.process_delivery = lambda conn, job: self._tx1_result()
        runtime_mod.finish_tx2 = lambda conn, result: _evaluated(ack=None)
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.calls, [])
        self.assertFalse(any(event[0] == "application_ack" for event in self.runtime.events))

    def test_tx2_exception_does_not_publish(self):
        runtime_mod.process_delivery = lambda conn, job: self._tx1_result()

        def boom(conn, result):
            raise RuntimeError("tx2 failed")

        runtime_mod.finish_tx2 = boom
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.client.acks, [(7, 1)])

    def test_incomplete_tx2_does_not_publish(self):
        runtime_mod.process_delivery = lambda conn, job: self._tx1_result()
        runtime_mod.finish_tx2 = lambda conn, result: _evaluated(ack=_ack(), item_count=0)
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.calls, [])

    def test_crc_error_wire_status_is_published_unchanged(self):
        ack = _ack("invalid")
        runtime_mod.process_delivery = lambda conn, job: self._tx1_result()
        runtime_mod.finish_tx2 = lambda conn, result: _evaluated(ack=ack)
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(json.loads(self.client.calls[0]["payload"])["results"][0]["status"], "invalid")

    def test_r7_all_reject_publishes_application_ack_before_puback(self):
        order = []

        def process(conn, job):
            return process_delivery(
                conn,
                job,
                accept=lambda *args, **kwargs: _accepted(payload_id=None),
                evaluate=lambda conn, accepted: SimpleNamespace(
                    application_ack=_ack("unknown_meter")
                ),
            )

        original_publish = self.client.publish
        original_ack = self.client.ack

        def publish(topic, payload, qos=0, retain=False):
            order.append("application_ack")
            return original_publish(topic, payload, qos=qos, retain=retain)

        def ack(mid, qos):
            order.append("puback")
            return original_ack(mid, qos)

        self.client.publish = publish
        self.client.ack = ack
        runtime_mod.process_delivery = process
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(order, ["application_ack", "puback"])
        self.assertEqual(self.client.acks, [(7, 1)])
        self.assertEqual(len(self.client.calls), 1)
        self.assertEqual(
            json.loads(self.client.calls[0]["payload"])["results"][0]["status"],
            "unknown_meter",
        )
        self.assertFalse(self.runtime.ingress_blocked)

    def test_r7_all_reject_publish_failure_withholds_puback(self):
        def process(conn, job):
            return process_delivery(
                conn,
                job,
                accept=lambda *args, **kwargs: _accepted(payload_id=None),
                evaluate=lambda conn, accepted: SimpleNamespace(
                    application_ack=_ack("unknown_meter")
                ),
            )

        self.client.published = False
        runtime_mod.process_delivery = process
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.acks, [])
        self.assertEqual(len(self.client.calls), 1)
        self.assertFalse(self.runtime.ingress_blocked)

    def test_unauthorized_device_pubacks_without_application_ack(self):
        def boom(*args, **kwargs):
            raise UnknownDeviceError("active device not found for device_code")

        runtime_mod.process_delivery = lambda conn, job: process_delivery(
            conn, job, accept=boom
        )
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.acks, [(7, 1)])
        self.assertEqual(self.client.calls, [])
        self.assertFalse(self.runtime.ingress_blocked)

    def test_unauthorized_device_puback_failure_does_not_stop_runtime(self):
        def boom(*args, **kwargs):
            raise UnknownDeviceError("active device not found for device_code")

        def ack_fail(mid, qos):
            self.client.acks.append((mid, qos))
            return 4

        self.client.ack = ack_fail
        runtime_mod.process_delivery = lambda conn, job: process_delivery(
            conn, job, accept=boom
        )
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.acks, [(7, 1)])
        self.assertFalse(self.runtime.ingress_blocked)

    def test_pre_tx1_rejection_does_not_publish_application_ack(self):
        def boom(*args, **kwargs):
            raise WireParseError("bad json")

        runtime_mod.process_delivery = lambda conn, job: process_delivery(
            conn, job, accept=boom
        )
        self.runtime._handle_job(FakeConn(durable=True), _job())
        self.assertEqual(self.client.acks, [(7, 1)])
        self.assertEqual(self.client.calls, [])

    def test_publish_failure_does_not_repeat_or_undo_tx2(self):
        finished = {"count": 0}
        self.client.published = False
        runtime_mod.process_delivery = lambda conn, job: self._tx1_result()

        def finish(conn, result):
            finished["count"] += 1
            return _evaluated(ack=_ack())

        runtime_mod.finish_tx2 = finish
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(finished["count"], 1)
        self.assertEqual(len(self.client.calls), 1)
        self.assertFalse(any(event[0] == "application_ack" for event in self.runtime.events))
        self.assertFalse(self.runtime.ingress_blocked)

    def test_fail_closed_still_publishes_ack_when_mqtt_connected(self):
        runtime_mod.finish_tx2 = lambda conn, result: _evaluated(ack=_ack())

        def process(conn, job):
            # TX1 already committed; FAIL_CLOSED then withholds Hop B PUBACK.
            self.runtime.ingress_blocked = True
            return self._tx1_result()

        runtime_mod.process_delivery = process
        self.runtime._handle_job(FakeConn(), _job())
        self.assertEqual(self.client.acks, [])
        self.assertEqual(len(self.client.calls), 1)
        self.assertEqual(self.client.calls[0]["topic"], "sjv/v1/dev/ESP-SJV-001/ack")
        self.assertEqual(self.client.calls[0]["qos"], 1)


if __name__ == "__main__":
    unittest.main()
