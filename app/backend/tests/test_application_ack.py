"""Unit checks for Application ACK decision (R37-O1). No database."""

from __future__ import annotations

import unittest

from sjv_ingest.ack import (
    APPLICATION_ACK_STATUSES,
    AckResult,
    ApplicationAck,
    ApplicationAckError,
    ApplicationAckForbiddenStatus,
    ApplicationAckInvalidMsgKey,
    ApplicationAckWireAmbiguity,
    DeliveryItemSnapshot,
    DeliverySnapshot,
    decide_application_ack,
)

_INSTANCE = "9f3c51a07be2d410"


def _key(seq: int, *, boot: int = 17, instance: str = _INSTANCE) -> str:
    return f"{instance}-{boot}-{seq}"


def _item(
    item_index: int,
    msg_key: str,
    *,
    namespace: str = "mqtt",
    receipt_status: str | None = "accepted",
    r20_outcome: str | None = None,
) -> DeliveryItemSnapshot:
    return DeliveryItemSnapshot(
        item_index=item_index,
        msg_key=msg_key,
        msg_key_namespace=namespace,
        receipt_status=receipt_status,
        r20_outcome=r20_outcome,
    )


def _snapshot(*items: DeliveryItemSnapshot) -> DeliverySnapshot:
    return DeliverySnapshot(items=items)


class ApplicationAckDecisionTest(unittest.TestCase):
    def test_first_terminal_receipt_without_r20(self):
        key = _key(1)
        ack = decide_application_ack(
            _snapshot(_item(0, key, receipt_status="accepted", r20_outcome=None))
        )
        self.assertEqual(
            ack,
            ApplicationAck(results=(AckResult(msg_key=key, status="accepted"),)),
        )
        self.assertEqual(
            ack.to_wire(),
            {"v": 1, "results": [{"msg_key": key, "status": "accepted"}]},
        )

    def test_valid_canonical_msg_key_is_emitted_unchanged(self):
        key = f"{_INSTANCE}-0-0"
        ack = decide_application_ack(
            _snapshot(_item(0, key, receipt_status="accepted"))
        )
        self.assertEqual(ack.results[0].msg_key, key)
        self.assertEqual(ack.to_wire()["results"][0]["msg_key"], key)

    def test_first_terminal_without_r20_uses_receipt_not_invented_accepted(self):
        ack = decide_application_ack(
            _snapshot(_item(0, _key(2), receipt_status="too_old", r20_outcome=None))
        )
        self.assertEqual(ack.results[0].status, "too_old")

    def test_r20_same_content_uses_keys_outcome(self):
        key = _key(3)
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    key,
                    receipt_status="duplicate_delivery",
                    r20_outcome="accepted",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "accepted")
        self.assertEqual(
            ack.to_wire(),
            {"v": 1, "results": [{"msg_key": key, "status": "accepted"}]},
        )

    def test_duplicate_delivery_must_not_override_keys_outcome(self):
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    _key(4),
                    receipt_status="duplicate_delivery",
                    r20_outcome="invalid",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "invalid")
        self.assertNotEqual(ack.results[0].status, "duplicate_delivery")

    def test_content_mismatch_with_existing_r20(self):
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    _key(5),
                    receipt_status="content_mismatch",
                    r20_outcome="accepted",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "content_mismatch")
        self.assertNotEqual(ack.results[0].status, "accepted")

    def test_content_mismatch_outranks_s3(self):
        key = _key(6)
        ack = decide_application_ack(
            _snapshot(
                _item(0, key, receipt_status="content_mismatch", r20_outcome=None),
                _item(1, key, receipt_status="invalid", r20_outcome=None),
            )
        )
        self.assertEqual(
            ack.results,
            (AckResult(msg_key=key, status="content_mismatch"),),
        )

    def test_content_mismatch_among_duplicate_identity_ignores_r20_outcome(self):
        key = _key(7)
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    key,
                    receipt_status="invalid",
                    r20_outcome="accepted",
                ),
                _item(
                    1,
                    key,
                    receipt_status="content_mismatch",
                    r20_outcome="accepted",
                ),
            )
        )
        self.assertEqual(
            ack.results,
            (AckResult(msg_key=key, status="content_mismatch"),),
        )
        self.assertNotEqual(ack.results[0].status, "invalid")
        self.assertNotEqual(ack.results[0].status, "accepted")

    def test_s3_duplicate_identity_one_invalid_ack(self):
        dup = _key(8)
        other = _key(9)
        ack = decide_application_ack(
            _snapshot(
                _item(0, dup, receipt_status="invalid"),
                _item(1, dup, receipt_status="invalid"),
                _item(2, other, receipt_status="accepted"),
            )
        )
        self.assertEqual(
            ack.results,
            (
                AckResult(msg_key=dup, status="invalid"),
                AckResult(msg_key=other, status="accepted"),
            ),
        )

    def test_s3_is_namespace_sensitive(self):
        shared = _key(10)
        with self.assertRaises(ApplicationAckWireAmbiguity):
            decide_application_ack(
                _snapshot(
                    _item(0, shared, namespace="mqtt", receipt_status="accepted"),
                    _item(1, shared, namespace="https", receipt_status="accepted"),
                )
            )

    def test_namespace_sensitive_s3_only_within_namespace(self):
        dup = _key(11)
        other = _key(12)
        ack = decide_application_ack(
            _snapshot(
                _item(0, dup, namespace="mqtt", receipt_status="invalid"),
                _item(1, dup, namespace="mqtt", receipt_status="invalid"),
                _item(2, other, namespace="mqtt", receipt_status="accepted"),
            )
        )
        self.assertEqual(
            ack.results,
            (
                AckResult(msg_key=dup, status="invalid"),
                AckResult(msg_key=other, status="accepted"),
            ),
        )

    def test_same_msg_key_different_namespaces_is_wire_ambiguity(self):
        shared = _key(13)
        with self.assertRaises(ApplicationAckWireAmbiguity) as ctx:
            decide_application_ack(
                _snapshot(
                    _item(0, shared, namespace="mqtt", receipt_status="accepted"),
                    _item(
                        1,
                        shared,
                        namespace="https",
                        receipt_status="id_collision",
                    ),
                )
            )
        self.assertIn(shared, str(ctx.exception))
        self.assertIn("mqtt", str(ctx.exception))
        self.assertIn("https", str(ctx.exception))

    def test_incomplete_snapshot_returns_none(self):
        self.assertIsNone(
            decide_application_ack(
                _snapshot(
                    _item(0, _key(14), receipt_status="accepted"),
                    _item(1, _key(15), receipt_status=None),
                )
            )
        )

    def test_empty_snapshot_must_not_create_empty_ack(self):
        with self.assertRaises(ApplicationAckError):
            decide_application_ack(DeliverySnapshot(items=()))

    def test_empty_or_whitespace_msg_key_is_rejected(self):
        for bad_key in ("", "   ", "\t", "\n"):
            with self.subTest(msg_key=repr(bad_key)):
                with self.assertRaises(ApplicationAckInvalidMsgKey):
                    decide_application_ack(
                        _snapshot(_item(0, bad_key, receipt_status="accepted"))
                    )

    def test_non_canonical_msg_key_shapes_are_rejected(self):
        cases = (
            "9f3c51a07be2d41-17-1",  # short instance_id
            "9F3C51A07BE2D410-17-1",  # uppercase
            "9f3c51a07be2d41g-17-1",  # bad hex
            f"{_INSTANCE}-4294967296-1",  # boot out of range
            f"{_INSTANCE}-1-4294967296",  # seq out of range
            f"{_INSTANCE}-01-1",  # leading zero boot
            f"{_INSTANCE}-17",  # missing seq
            f"{_INSTANCE}-17-1-9",  # extra part
        )
        for bad_key in cases:
            with self.subTest(msg_key=bad_key):
                with self.assertRaises(ApplicationAckInvalidMsgKey):
                    decide_application_ack(
                        _snapshot(_item(0, bad_key, receipt_status="accepted"))
                    )

    def test_invalid_msg_key_is_not_emitted_in_wire(self):
        with self.assertRaises(ApplicationAckInvalidMsgKey):
            decide_application_ack(
                _snapshot(
                    _item(0, _key(16), receipt_status="accepted"),
                    _item(1, "  ", receipt_status="accepted"),
                )
            )

    def test_deterministic_repeated_build(self):
        snap = _snapshot(
            _item(2, _key(20), receipt_status="invalid"),
            _item(0, _key(18), receipt_status="accepted", r20_outcome="accepted"),
            _item(1, _key(19), receipt_status="too_old"),
        )
        first = decide_application_ack(snap)
        second = decide_application_ack(snap)
        third = decide_application_ack(snap)
        self.assertEqual(first, second)
        self.assertEqual(second, third)
        self.assertEqual(first.to_wire(), second.to_wire())
        self.assertEqual(second.to_wire(), third.to_wire())
        self.assertEqual(
            [row.msg_key for row in first.results],
            [_key(18), _key(19), _key(20)],
        )

    def test_deterministic_under_shuffled_item_order(self):
        a = _item(0, _key(30), receipt_status="accepted", r20_outcome="accepted")
        b = _item(1, _key(31), receipt_status="too_old")
        c = _item(2, _key(32), receipt_status="invalid")
        forward = decide_application_ack(_snapshot(a, b, c))
        shuffled = decide_application_ack(_snapshot(c, a, b))
        reversed_items = decide_application_ack(_snapshot(c, b, a))
        self.assertEqual(forward, shuffled)
        self.assertEqual(shuffled, reversed_items)
        self.assertEqual(forward.to_wire(), reversed_items.to_wire())

    def test_duplicate_item_index_is_rejected(self):
        # Outside DB TX1 identity (payload_id, month, item_index); refuse.
        with self.assertRaises(ApplicationAckError) as ctx:
            decide_application_ack(
                _snapshot(
                    _item(0, _key(40), receipt_status="accepted"),
                    _item(0, _key(41), receipt_status="accepted"),
                )
            )
        self.assertIn("item_index", str(ctx.exception))

    def test_bool_item_index_is_rejected(self):
        with self.assertRaises(ApplicationAckError):
            decide_application_ack(
                _snapshot(
                    DeliveryItemSnapshot(
                        item_index=True,  # type: ignore[arg-type]
                        msg_key=_key(42),
                        msg_key_namespace="mqtt",
                        receipt_status="accepted",
                    )
                )
            )
        with self.assertRaises(ApplicationAckError):
            decide_application_ack(
                _snapshot(
                    DeliveryItemSnapshot(
                        item_index=False,  # type: ignore[arg-type]
                        msg_key=_key(43),
                        msg_key_namespace="mqtt",
                        receipt_status="accepted",
                    )
                )
            )

    def test_negative_item_index_is_rejected(self):
        with self.assertRaises(ApplicationAckError):
            decide_application_ack(
                _snapshot(_item(-1, _key(44), receipt_status="accepted"))
            )

    def test_unicode_digit_msg_key_is_rejected_by_ack(self):
        with self.assertRaises(ApplicationAckInvalidMsgKey):
            decide_application_ack(
                _snapshot(
                    _item(
                        0,
                        f"{_INSTANCE}-\u0661-1",
                        receipt_status="accepted",
                    )
                )
            )

    def test_duplicate_delivery_never_appears_in_wire_results(self):
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    _key(50),
                    receipt_status="duplicate_delivery",
                    r20_outcome="accepted",
                )
            )
        )
        wire = ack.to_wire()
        self.assertNotIn(
            "duplicate_delivery", [row["status"] for row in wire["results"]]
        )
        self.assertEqual(wire["results"][0]["status"], "accepted")

    def test_unknown_status_is_not_converted_to_accepted(self):
        with self.assertRaises(ApplicationAckForbiddenStatus):
            decide_application_ack(
                _snapshot(
                    _item(
                        0,
                        _key(51),
                        receipt_status="brand_new_unknown",
                        r20_outcome=None,
                    )
                )
            )

    def test_unknown_ack_status_is_rejected(self):
        with self.assertRaises(ApplicationAckForbiddenStatus):
            decide_application_ack(
                _snapshot(
                    _item(
                        0,
                        _key(52),
                        receipt_status="not_a_real_status",
                        r20_outcome=None,
                    )
                )
            )

    def test_crc_error_without_r20_maps_to_invalid(self):
        key = _key(53)
        ack = decide_application_ack(
            _snapshot(_item(0, key, receipt_status="crc_error", r20_outcome=None))
        )
        self.assertEqual(
            ack,
            ApplicationAck(results=(AckResult(msg_key=key, status="invalid"),)),
        )
        self.assertEqual(ack.to_wire()["results"][0]["status"], "invalid")
        self.assertNotEqual(ack.results[0].status, "crc_error")
        self.assertNotEqual(ack.results[0].status, "accepted")

    def test_r20_outcome_crc_error_maps_to_invalid_on_first_delivery(self):
        key = _key(58)
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    key,
                    receipt_status="crc_error",
                    r20_outcome="crc_error",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "invalid")
        self.assertNotIn(
            "crc_error", [row["status"] for row in ack.to_wire()["results"]]
        )

    def test_duplicate_delivery_with_r20_outcome_crc_error_maps_to_invalid(self):
        key = _key(59)
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    key,
                    receipt_status="duplicate_delivery",
                    r20_outcome="crc_error",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "invalid")
        self.assertNotEqual(ack.results[0].status, "duplicate_delivery")
        self.assertNotEqual(ack.results[0].status, "crc_error")

    def test_accepted_and_crc_error_in_same_batch_build_complete_ack(self):
        accepted_key = _key(60)
        crc_key = _key(61)
        ack = decide_application_ack(
            _snapshot(
                _item(0, accepted_key, receipt_status="accepted", r20_outcome="accepted"),
                _item(1, crc_key, receipt_status="crc_error", r20_outcome="crc_error"),
            )
        )
        self.assertEqual(
            ack.results,
            (
                AckResult(msg_key=accepted_key, status="accepted"),
                AckResult(msg_key=crc_key, status="invalid"),
            ),
        )

    def test_crc_error_never_appears_on_wire(self):
        ack = decide_application_ack(
            _snapshot(
                _item(0, _key(62), receipt_status="crc_error", r20_outcome=None),
                _item(
                    1,
                    _key(63),
                    receipt_status="duplicate_delivery",
                    r20_outcome="crc_error",
                ),
            )
        )
        wire_statuses = [row["status"] for row in ack.to_wire()["results"]]
        self.assertEqual(wire_statuses, ["invalid", "invalid"])
        self.assertNotIn("crc_error", wire_statuses)

    def test_content_mismatch_still_outranks_crc_error_outcome(self):
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    _key(64),
                    receipt_status="content_mismatch",
                    r20_outcome="crc_error",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "content_mismatch")

    def test_duplicate_delivery_without_r20_is_forbidden_ack_literal(self):
        with self.assertRaises(ApplicationAckForbiddenStatus):
            decide_application_ack(
                _snapshot(
                    _item(
                        0,
                        _key(54),
                        receipt_status="duplicate_delivery",
                        r20_outcome=None,
                    )
                )
            )

    def test_r20_outcome_duplicate_delivery_is_forbidden_ack_literal(self):
        with self.assertRaises(ApplicationAckForbiddenStatus):
            decide_application_ack(
                _snapshot(
                    _item(
                        0,
                        _key(55),
                        receipt_status="duplicate_delivery",
                        r20_outcome="duplicate_delivery",
                    )
                )
            )

    def test_first_r20_delivery_uses_outcome(self):
        ack = decide_application_ack(
            _snapshot(
                _item(
                    0,
                    _key(56),
                    receipt_status="accepted",
                    r20_outcome="accepted",
                )
            )
        )
        self.assertEqual(ack.results[0].status, "accepted")

    def test_wire_has_no_extra_fields(self):
        ack = decide_application_ack(
            _snapshot(_item(0, _key(57), receipt_status="accepted"))
        )
        wire = ack.to_wire()
        self.assertEqual(set(wire.keys()), {"v", "results"})
        self.assertEqual(set(wire["results"][0].keys()), {"msg_key", "status"})

    def test_documented_ack_statuses_match_module_whitelist(self):
        self.assertEqual(
            APPLICATION_ACK_STATUSES,
            frozenset(
                (
                    "accepted",
                    "duplicate",
                    "probable_duplicate",
                    "needs_review",
                    "uncertain",
                    "id_collision",
                    "suspect_replay",
                    "unknown_meter",
                    "invalid",
                    "content_mismatch",
                    "too_old",
                    "unresolved",
                    "conflict",
                )
            ),
        )
        self.assertNotIn("duplicate_delivery", APPLICATION_ACK_STATUSES)
        self.assertNotIn("crc_error", APPLICATION_ACK_STATUSES)
        self.assertNotIn("new_telegram", APPLICATION_ACK_STATUSES)
        self.assertNotIn("unknown_device", APPLICATION_ACK_STATUSES)


if __name__ == "__main__":
    unittest.main()
