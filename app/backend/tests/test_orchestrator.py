"""Unit checks for T3-C.1 pure telegrams orchestrator. No MQTT, no live DB."""

from __future__ import annotations

import json
import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, call, patch, sentinel

from sjv_ingest.ack import AckResult, ApplicationAck
from sjv_ingest.auth_resolve import AuthResolveError, InactiveDeviceError, UnknownDeviceError
from sjv_ingest.contract import Item, SourceTime
from sjv_ingest.evaluator import EvaluationResult
from sjv_ingest.meter_ingress_filter import (
    AggregatedRejectStats,
    IngressDecision,
    IngressFailClosedError,
    RejectedIngressItem,
)
from sjv_ingest.orchestrator import (
    AcceptedTelegramsDelivery,
    EmptyTelegramsBatchError,
    EvaluatedTelegramsDelivery,
    OrchestratorError,
    accept_telegrams_delivery,
    evaluate_accepted_telegrams_delivery,
)
from sjv_ingest.service import AcceptResult, IngestRejected
from sjv_ingest.trusted_esp import TrustedEspAcceptInput, TrustedEspAuth
from sjv_ingest.validate import ValidationIssue
from sjv_ingest.wire_esp import WireParseError, parse_esp_telegrams_payload

RECEIVED = datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc)
INSTANCE = "9f3c51a07be2d410"
DEVICE = "ESP-SJV-001"
TOPIC = f"sjv/v1/dev/{DEVICE}/telegrams"
AUTH = TrustedEspAuth(device_id=11, ingest_source_id=22, endpoint_id=33)
MONTH = date(2026, 11, 1)
FRAME_HEX = "2a442d2c"


def _tx(**overrides):
    values = {
        "instance": INSTANCE,
        "boot": 17,
        "uptime_ms": 98402100,
        "at": "2026-11-09T13:10:02.100Z",
    }
    values.update(overrides)
    return values


def _item(seq=104233, **overrides):
    values = {
        "msg_key": f"{INSTANCE}-17-{seq}",
        "rx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 87000250,
            "unix_ms": 1762682400250,
        },
        "age_ms": 11401850,
        "rssi": -81,
        "fmt": "A",
        "crc": True,
        "frame": FRAME_HEX,
    }
    values.update(overrides)
    return values


def _payload(body: dict) -> bytes:
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def _valid_body(**overrides) -> dict:
    values = {"v": 1, "tx": _tx(), "items": [_item()]}
    values.update(overrides)
    return values


def _eval_result(item_index: int) -> EvaluationResult:
    return EvaluationResult(
        payload_id=100,
        payload_partition_month=MONTH,
        item_index=item_index,
        receipt_id=500 + item_index,
        receipt_partition_month=MONTH,
        receipt_status="accepted",
        first_delivery=True,
        outcome="accepted",
        original_receipt_id=500 + item_index,
        original_receipt_partition_month=MONTH,
    )


def _patch_allow_all_ingress():
    """Bypass live allowlist in unit tests that mock DB."""

    def _allow(conn, items, stats=None, locked=False):
        return items, ()

    return patch(
        "sjv_ingest.orchestrator.partition_items_for_ingress",
        side_effect=_allow,
    )


def _patch_rejection_writer():
    """Unit tests mock the DB; rejection persistence is covered separately."""

    return patch("sjv_ingest.orchestrator.persist_pre_tx1_mqtt_rejection")


def _patch_endpoint_limits():
    """Unit tests mock the DB; limit enforcement is covered separately."""

    return (
        patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
        patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
    )


class AcceptTelegramsDeliveryTest(unittest.TestCase):
    def test_happy_path_order_and_tx1_only(self):
        raw = _payload(_valid_body())
        conn = MagicMock(name="conn")
        accept_result = AcceptResult(100, MONTH, awaiting_evaluation=True)
        order: list[str] = []

        def topic_side_effect(topic, device_code):
            order.append("topic")
            self.assertEqual(topic, TOPIC)
            self.assertEqual(device_code, DEVICE)
            return device_code

        def auth_side_effect(c, device_code):
            order.append("auth")
            self.assertIs(c, conn)
            self.assertEqual(device_code, DEVICE)
            return AUTH

        def parse_side_effect(payload, *, received_at):
            order.append("parse")
            self.assertIs(payload, raw)
            return parse_esp_telegrams_payload(payload, received_at=received_at)

        def trusted_side_effect(c, delivery):
            order.append("tx1")
            self.assertIs(c, conn)
            self.assertIsInstance(delivery, TrustedEspAcceptInput)
            self.assertIs(delivery.original, raw)
            self.assertEqual(delivery.auth, AUTH)
            self.assertEqual(delivery.server_received_at, RECEIVED)
            self.assertEqual(len(delivery.items), 1)
            self.assertIsNone(delivery.items[0].proof_basis)
            self.assertFalse(delivery.items[0].identifier_proven)
            self.assertIsNone(delivery.items[0].msg_key_namespace)
            self.assertTrue(delivery.enforce_meter_ingress)
            return accept_result

        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                side_effect=topic_side_effect,
            ) as mock_topic,
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                side_effect=auth_side_effect,
            ) as mock_auth,
            patch(
                "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
                side_effect=parse_side_effect,
            ) as mock_parse,
            _patch_allow_all_ingress(),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                side_effect=trusted_side_effect,
            ) as mock_tx1,
            patch("sjv_ingest.orchestrator.evaluate_item") as mock_tx2,
            patch("sjv_ingest.orchestrator.build_application_ack") as mock_ack,
            patch(
                "sjv_ingest.orchestrator.persist_pre_tx1_mqtt_rejection"
            ) as mock_reject,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=raw,
                received_at=RECEIVED,
            )

        self.assertEqual(order, ["topic", "auth", "parse", "tx1"])
        mock_topic.assert_called_once_with(TOPIC, DEVICE)
        mock_auth.assert_called_once_with(conn, DEVICE)
        mock_parse.assert_called_once_with(raw, received_at=RECEIVED)
        mock_tx1.assert_called_once()
        mock_tx2.assert_not_called()
        mock_ack.assert_not_called()
        mock_reject.assert_not_called()

        self.assertIsInstance(accepted, AcceptedTelegramsDelivery)
        self.assertEqual(accepted.payload_id, 100)
        self.assertEqual(accepted.payload_partition_month, MONTH)
        self.assertEqual(accepted.device_code, DEVICE)
        self.assertEqual(accepted.auth, AUTH)
        self.assertEqual(accepted.item_indexes, (0,))
        self.assertEqual(accepted.item_count, 1)
        self.assertTrue(accepted.tx1_committed)

    def test_original_bytes_passed_unchanged_to_trusted_accept(self):
        raw = _payload(_valid_body())
        conn = MagicMock()
        captured: dict = {}

        def trusted_side_effect(c, delivery):
            captured["original"] = delivery.original
            captured["is"] = delivery.original is raw
            return AcceptResult(7, MONTH, awaiting_evaluation=True)

        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            _patch_allow_all_ingress(),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                side_effect=trusted_side_effect,
            ),
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=raw,
                received_at=RECEIVED,
            )

        self.assertIs(captured["original"], raw)
        self.assertTrue(captured["is"])

    def test_bad_topic_skips_auth_parse_and_tx1(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                side_effect=AuthResolveError("topic mismatch"),
            ) as mock_topic,
            patch("sjv_ingest.orchestrator.resolve_trusted_auth") as mock_auth,
            patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload") as mock_parse,
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
        ):
            with self.assertRaises(AuthResolveError):
                accept_telegrams_delivery(
                    conn,
                    topic="sjv/v1/dev/OTHER/telegrams",
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_topic.assert_called_once()
        mock_auth.assert_not_called()
        mock_parse.assert_not_called()
        mock_tx1.assert_not_called()
        mock_reject.assert_called_once()

    def test_auth_failure_skips_parse_and_tx1(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                side_effect=UnknownDeviceError("active device not found"),
            ),
            patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload") as mock_parse,
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
        ):
            with self.assertRaises(UnknownDeviceError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_parse.assert_not_called()
        mock_tx1.assert_not_called()
        mock_reject.assert_not_called()

    def test_inactive_device_writes_classified_rejection(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                side_effect=InactiveDeviceError(
                    "disabled device is not allowed for device_code",
                    status="disabled",
                ),
            ),
            patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload") as mock_parse,
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
        ):
            with self.assertRaises(InactiveDeviceError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_parse.assert_not_called()
        mock_tx1.assert_not_called()
        mock_reject.assert_called_once()

    def test_revoked_device_writes_classified_rejection(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                side_effect=InactiveDeviceError(
                    "revoked device is not allowed for device_code",
                    status="revoked",
                ),
            ),
            patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload") as mock_parse,
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
        ):
            with self.assertRaises(InactiveDeviceError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_parse.assert_not_called()
        mock_tx1.assert_not_called()
        mock_reject.assert_called_once()

    def test_inactive_device_persist_failure_does_not_start_tx1(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                side_effect=InactiveDeviceError(
                    "disabled device is not allowed for device_code",
                    status="disabled",
                ),
            ),
            patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload") as mock_parse,
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            patch(
                "sjv_ingest.orchestrator.persist_pre_tx1_mqtt_rejection",
                side_effect=RuntimeError("rejection write failed"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_parse.assert_not_called()
        mock_tx1.assert_not_called()

    def test_missing_source_still_writes_classified_rejection(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                side_effect=AuthResolveError("device ingest_source not found"),
            ),
            patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload") as mock_parse,
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
        ):
            with self.assertRaises(AuthResolveError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_parse.assert_not_called()
        mock_tx1.assert_not_called()
        mock_reject.assert_called_once()

    def test_wire_parse_failure_skips_tx1(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
                side_effect=WireParseError("bad json"),
            ),
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
        ):
            with self.assertRaises(WireParseError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=b"{",
                    received_at=RECEIVED,
                )
        mock_tx1.assert_not_called()
        mock_reject.assert_called_once()

    def test_empty_items_rejected_before_tx1(self):
        conn = MagicMock()
        raw = _payload(_valid_body(items=[]))
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            _patch_rejection_writer() as mock_reject,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
        ):
            with self.assertRaises(EmptyTelegramsBatchError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=raw,
                    received_at=RECEIVED,
                )
        mock_tx1.assert_not_called()
        mock_reject.assert_called_once()

    def test_persist_failure_is_not_success_and_skips_tx1(self):
        """Unit only: persist exception must abort accept before TX1.

        This is not a PostgreSQL integration test. Isolated DB coverage of
        persist failure lives in mqtt_rejection_tests.py.
        """

        conn = MagicMock()
        order: list[str] = []

        def persist_side_effect(*_args, **_kwargs):
            order.append("persist")
            raise RuntimeError("persist failed")

        def tx1_side_effect(*_args, **_kwargs):
            order.append("tx1")
            return AcceptResult(100, MONTH, awaiting_evaluation=True)

        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
                side_effect=WireParseError("bad json"),
            ),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                side_effect=tx1_side_effect,
            ) as mock_tx1,
            patch(
                "sjv_ingest.orchestrator.persist_pre_tx1_mqtt_rejection",
                side_effect=persist_side_effect,
            ) as mock_reject,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
        ):
            with self.assertRaises(RuntimeError):
                accepted = accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=b"{",
                    received_at=RECEIVED,
                )
                self.fail(f"persist failure returned success: {accepted!r}")
        self.assertEqual(order, ["persist"])
        mock_reject.assert_called_once()
        mock_tx1.assert_not_called()

    def test_trusted_accept_rejection_is_not_success(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            _patch_allow_all_ingress(),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                side_effect=IngestRejected((ValidationIssue("invalid_time"),)),
            ),
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            with self.assertRaises(IngestRejected):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )

    def test_non_bytes_raw_rejected(self):
        with self.assertRaises(OrchestratorError):
            accept_telegrams_delivery(
                MagicMock(),
                topic=TOPIC,
                device_code=DEVICE,
                raw="{not-bytes}",  # type: ignore[arg-type]
                received_at=RECEIVED,
            )

    def test_phase_a_returns_delivery_immediately_after_tx1_commit(self):
        """Non-empty trusted_esp_accept always uses awaiting_evaluation=True.

        Empty batches are rejected before TX1, so phase A must not inspect
        awaiting_evaluation after COMMIT (that would orphan a durable payload).
        """

        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            _patch_allow_all_ingress(),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                return_value=AcceptResult(42, MONTH, awaiting_evaluation=True),
            ) as mock_tx1,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=_payload(_valid_body()),
                received_at=RECEIVED,
            )
        mock_tx1.assert_called_once()
        delivery = mock_tx1.call_args.args[1]
        self.assertGreater(len(delivery.items), 0)
        self.assertEqual(accepted.payload_id, 42)
        self.assertEqual(accepted.payload_partition_month, MONTH)
        self.assertTrue(accepted.tx1_committed)

    def test_renumbers_item_indexes_for_tx1(self):
        """Filtered ALLOW subset is renumbered to contiguous 0..n-1 for TX1."""

        raw = _payload(_valid_body())
        conn = MagicMock()
        items = (
            Item(
                index=2,
                original=b"\x01",
                message_kind="raw_wmbus",
                msg_key=f"{INSTANCE}-17-1",
                source_time=SourceTime(
                    tx_instance_id=INSTANCE,
                    tx_boot=17,
                    tx_uptime_ms=1,
                    tx_at=RECEIVED,
                ),
            ),
            Item(
                index=5,
                original=b"\x02",
                message_kind="raw_wmbus",
                msg_key=f"{INSTANCE}-17-2",
                source_time=SourceTime(
                    tx_instance_id=INSTANCE,
                    tx_boot=17,
                    tx_uptime_ms=1,
                    tx_at=RECEIVED,
                ),
            ),
        )
        parsed = MagicMock()
        parsed.items = items
        parsed.received_at = RECEIVED

        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
                return_value=parsed,
            ),
            _patch_allow_all_ingress(),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                return_value=AcceptResult(55, MONTH, awaiting_evaluation=True),
            ) as mock_tx1,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=raw,
                received_at=RECEIVED,
            )
        delivery = mock_tx1.call_args.args[1]
        self.assertEqual([item.index for item in delivery.items], [0, 1])
        self.assertEqual(accepted.item_indexes, (0, 1))

    def test_mixed_batch_passes_safe_envelope_not_original_mqtt_bytes(self):
        rejected_hex = "00c0ffeeaa"
        allowed_hex = FRAME_HEX
        body = _valid_body(
            items=[
                _item(seq=1, frame=rejected_hex),
                _item(seq=2, frame=allowed_hex),
            ]
        )
        raw = _payload(body)
        parsed = parse_esp_telegrams_payload(raw, received_at=RECEIVED)
        conn = MagicMock()
        captured: dict = {}

        def trusted_side_effect(c, delivery):
            captured["original"] = delivery.original
            captured["indexes"] = [item.index for item in delivery.items]
            captured["frames"] = [item.frame.original for item in delivery.items]
            return AcceptResult(56, MONTH, awaiting_evaluation=True)

        def partition_side_effect(c, items, stats=None, locked=False):
            return (items[1],), (
                RejectedIngressItem(
                    msg_key=items[0].msg_key,
                    decision=IngressDecision.REJECT_UNKNOWN,
                ),
            )

        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.partition_items_for_ingress",
                side_effect=partition_side_effect,
            ),
            patch(
                "sjv_ingest.orchestrator.trusted_esp_accept",
                side_effect=trusted_side_effect,
            ),
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=raw,
                received_at=RECEIVED,
            )

        self.assertIsNot(captured["original"], raw)
        stored = json.loads(captured["original"].decode("utf-8"))
        self.assertEqual(len(stored["items"]), 1)
        self.assertEqual(stored["items"][0]["frame"], allowed_hex)
        self.assertNotIn(rejected_hex, captured["original"].decode("utf-8"))
        self.assertEqual(captured["indexes"], [0])
        self.assertEqual(captured["frames"], [bytes.fromhex(allowed_hex)])
        self.assertEqual(parsed.items[1].frame.original, bytes.fromhex(allowed_hex))


class IngressFilterOrchestratorTest(unittest.TestCase):
    def test_all_rejected_skips_tx1_and_acks_unknown_meter(self):
        conn = MagicMock()
        rejected = (
            RejectedIngressItem(
                msg_key=f"{INSTANCE}-17-104233",
                decision=IngressDecision.REJECT_UNKNOWN,
            ),
        )
        stats = AggregatedRejectStats()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.partition_items_for_ingress",
                return_value=((), rejected),
            ),
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            patch(
                "sjv_ingest.orchestrator.persist_pre_tx1_mqtt_rejection"
            ) as mock_reject,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=_payload(_valid_body()),
                received_at=RECEIVED,
                reject_stats=stats,
            )
        mock_tx1.assert_not_called()
        mock_reject.assert_not_called()
        self.assertIsNone(accepted.payload_id)
        self.assertFalse(accepted.tx1_committed)
        self.assertEqual(accepted.rejected, rejected)

        evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
        self.assertEqual(evaluated.evaluations, ())
        self.assertIsNotNone(evaluated.application_ack)
        self.assertEqual(
            evaluated.application_ack.to_wire()["results"],
            [{"msg_key": f"{INSTANCE}-17-104233", "status": "unknown_meter"}],
        )

    def test_db_failure_fail_closed(self):
        conn = MagicMock()
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.partition_items_for_ingress",
                side_effect=IngressFailClosedError("db down"),
            ),
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            with self.assertRaises(IngressFailClosedError):
                accept_telegrams_delivery(
                    conn,
                    topic=TOPIC,
                    device_code=DEVICE,
                    raw=_payload(_valid_body()),
                    received_at=RECEIVED,
                )
        mock_tx1.assert_not_called()

    def test_offline_queue_after_replace_terminal_reject(self):
        """Historical ID from ESP queue after replacement → ACK without TX1."""
        conn = MagicMock()
        rejected = (
            RejectedIngressItem(
                msg_key=f"{INSTANCE}-17-99",
                decision=IngressDecision.REJECT_NOT_CURRENT,
            ),
        )
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=AUTH,
            ),
            patch(
                "sjv_ingest.orchestrator.partition_items_for_ingress",
                return_value=((), rejected),
            ),
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
            patch(
                "sjv_ingest.orchestrator.persist_pre_tx1_mqtt_rejection"
            ) as mock_reject,
            patch("sjv_ingest.orchestrator.enforce_mqtt_payload_limit"),
            patch("sjv_ingest.orchestrator.enforce_mqtt_batch_limit"),
        ):
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=_payload(_valid_body()),
                received_at=RECEIVED,
            )
            mock_tx1.assert_not_called()
            mock_reject.assert_not_called()
        ack = evaluate_accepted_telegrams_delivery(conn, accepted).application_ack
        self.assertEqual(ack.results[0].status, "unknown_meter")


class EvaluateAcceptedTelegramsDeliveryTest(unittest.TestCase):
    def _accepted(self, indexes=(0, 1)) -> AcceptedTelegramsDelivery:
        return AcceptedTelegramsDelivery(
            payload_id=100,
            payload_partition_month=MONTH,
            device_code=DEVICE,
            auth=AUTH,
            item_indexes=indexes,
        )

    def test_evaluates_all_indexes_then_builds_ack(self):
        conn = MagicMock()
        accepted = self._accepted((0, 1))
        ack = ApplicationAck(
            results=(AckResult(msg_key=f"{INSTANCE}-17-1", status="accepted"),)
        )
        order: list[str] = []

        def evaluate_side_effect(c, payload_id, month, item_index):
            order.append(f"tx2:{item_index}")
            self.assertIs(c, conn)
            self.assertEqual(payload_id, 100)
            self.assertEqual(month, MONTH)
            return _eval_result(item_index)

        def ack_side_effect(c, payload_id, month):
            order.append("ack")
            self.assertIs(c, conn)
            self.assertEqual(payload_id, 100)
            self.assertEqual(month, MONTH)
            return ack

        with (
            patch(
                "sjv_ingest.orchestrator.evaluate_item",
                side_effect=evaluate_side_effect,
            ) as mock_tx2,
            patch(
                "sjv_ingest.orchestrator.build_application_ack",
                side_effect=ack_side_effect,
            ) as mock_ack,
        ):
            evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)

        self.assertEqual(order, ["tx2:0", "tx2:1", "ack"])
        self.assertEqual(
            mock_tx2.call_args_list,
            [
                call(conn, 100, MONTH, 0),
                call(conn, 100, MONTH, 1),
            ],
        )
        mock_ack.assert_called_once_with(conn, 100, MONTH)
        self.assertIsInstance(evaluated, EvaluatedTelegramsDelivery)
        self.assertIs(evaluated.accepted, accepted)
        self.assertEqual(
            [row.item_index for row in evaluated.evaluations],
            [0, 1],
        )
        self.assertIs(evaluated.application_ack, ack)

    def test_ack_none_preserved(self):
        conn = MagicMock()
        accepted = self._accepted((0,))
        with (
            patch(
                "sjv_ingest.orchestrator.evaluate_item",
                return_value=_eval_result(0),
            ),
            patch(
                "sjv_ingest.orchestrator.build_application_ack",
                return_value=None,
            ),
        ):
            evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
        self.assertIsNone(evaluated.application_ack)

    def test_tx2_error_propagates_and_skips_ack(self):
        conn = MagicMock()
        accepted = self._accepted((0, 1))
        with (
            patch(
                "sjv_ingest.orchestrator.evaluate_item",
                side_effect=[_eval_result(0), LookupError("missing item")],
            ) as mock_tx2,
            patch("sjv_ingest.orchestrator.build_application_ack") as mock_ack,
        ):
            with self.assertRaises(LookupError):
                evaluate_accepted_telegrams_delivery(conn, accepted)
        self.assertEqual(mock_tx2.call_count, 2)
        mock_ack.assert_not_called()

    def test_ack_loader_error_propagates(self):
        conn = MagicMock()
        accepted = self._accepted((0,))
        with (
            patch(
                "sjv_ingest.orchestrator.evaluate_item",
                return_value=_eval_result(0),
            ),
            patch(
                "sjv_ingest.orchestrator.build_application_ack",
                side_effect=RuntimeError("snapshot broken"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                evaluate_accepted_telegrams_delivery(conn, accepted)

    def test_uses_stored_indexes_not_enumerate(self):
        conn = MagicMock()
        accepted = self._accepted((2, 5))
        seen: list[int] = []

        def evaluate_side_effect(c, payload_id, month, item_index):
            seen.append(item_index)
            return _eval_result(item_index)

        with (
            patch(
                "sjv_ingest.orchestrator.evaluate_item",
                side_effect=evaluate_side_effect,
            ),
            patch(
                "sjv_ingest.orchestrator.build_application_ack",
                return_value=None,
            ),
        ):
            evaluate_accepted_telegrams_delivery(conn, accepted)
        self.assertEqual(seen, [2, 5])

    def test_rejects_wrong_accepted_type(self):
        with self.assertRaises(TypeError):
            evaluate_accepted_telegrams_delivery(MagicMock(), sentinel.not_accepted)

    def test_no_mqtt_client_imports(self):
        import ast
        from pathlib import Path

        import sjv_ingest.orchestrator as mod

        tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
        roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".", 1)[0])
        for forbidden in ("paho", "mosquitto", "aiomqtt", "gmqtt"):
            self.assertNotIn(forbidden, roots)


if __name__ == "__main__":
    unittest.main()
