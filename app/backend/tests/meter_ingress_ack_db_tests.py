"""PostgreSQL + orchestrator ACK behaviour for ingress rejects (no new wire)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import patch

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.contract import Frame, Item, SourceTime
from sjv_ingest.meter_ingress_filter import (
    AggregatedRejectStats,
    IngressDecision,
    application_ack_for_ingress_rejects,
    partition_items_for_ingress,
    renumber_items_for_tx1,
)
from sjv_ingest.orchestrator import (
    accept_telegrams_delivery,
    evaluate_accepted_telegrams_delivery,
)
from sjv_ingest.trusted_esp import TrustedEspAuth
from sjv_ingest.wmbus_crc import may_create_raw_telegram
from sjv_ingest.wmbus_dll import encode_manufacturer_code

URL = isolated_schema_url(("sjv_t_ing_ack", "sjv_t_ing_ack_r"))
HEAD = "0043_decode_d5_allowlist"
INSTANCE = "9f3c51a07be2d410"
DEVICE = "ESP-INGRESS-ACK"
TOPIC = f"sjv/v1/dev/{DEVICE}/telegrams"
RECEIVED = datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc)
# Isolated suite keeps one DB. ingest_raw_queue_tests already seeds a1b2c3d4.
ALLOW_ID = "ac110001"
REJECT_ID = "deadbeef"
HIST_ID = "e5f60718"
MANUF = "TST"


def fail(message):
    raise SystemExit(message)


def frame_for_wmbus(
    wmbus_hex8: str, manufacturer_code: str = MANUF, *, soft: bool = False
) -> bytes:
    """Minimal 8-byte DLL header: L C M M | id0..id3."""
    wid = bytes.fromhex(wmbus_hex8)[::-1]
    if len(wid) != 4:
        fail("wmbus id must be 4 bytes")
    m = encode_manufacturer_code(manufacturer_code)
    if soft:
        man_id = m[0] | (m[1] << 8) | 0x8000
        m = bytes((man_id & 0xFF, (man_id >> 8) & 0xFF))
    return bytes([0x2E, 0x44]) + m + wid


def _wire_raw(items) -> bytes:
    body = {
        "v": 1,
        "tx": {
            "instance": INSTANCE,
            "boot": 17,
            "uptime_ms": 2000,
            "at": RECEIVED.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        },
        "items": [
            {
                "rx": {
                    "instance": INSTANCE,
                    "boot": 17,
                    "uptime_ms": 1000,
                },
                "fmt": "B",
                "crc": True,
                "frame": item.frame.original.hex(),
                "rssi": -70,
                "msg_key": item.msg_key,
            }
            for item in items
        ],
    }
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def make_item(index: int, seq: int, wmbus_hex8: str, *, soft: bool = False) -> Item:
    frame = frame_for_wmbus(wmbus_hex8, soft=soft)
    return Item(
        index=index,
        original=frame,
        message_kind="raw_wmbus",
        msg_key=f"{INSTANCE}-17-{seq}",
        source_time=SourceTime(
            tx_instance_id=INSTANCE,
            tx_boot=17,
            tx_uptime_ms=1000,
            tx_at=RECEIVED,
            rx_instance_id=INSTANCE,
            rx_boot=17,
            rx_uptime_ms=900,
        ),
        frame=Frame(
            original=frame, frame_format="B", crc_included=True, rssi=-70
        ),
    )


def ensure_esp_mqtt(conn, *, status="active"):
    row = conn.execute(
        "SELECT id FROM ingest_endpoints WHERE code = 'esp-mqtt'"
    ).fetchone()
    if row is None:
        return conn.execute(
            """
            INSERT INTO ingest_endpoints (code, transport, status)
            VALUES ('esp-mqtt', 'mqtt', %s)
            RETURNING id
            """,
            (status,),
        ).fetchone()[0]
    conn.execute(
        """
        UPDATE ingest_endpoints
        SET transport = 'mqtt', status = %s
        WHERE code = 'esp-mqtt'
        """,
        (status,),
    )
    return row[0]


def seed(conn):
    endpoint_id = ensure_esp_mqtt(conn, status="active")
    conn.execute(
        "INSERT INTO users (email, display_name, password_hash, status) "
        "VALUES ('ack@sjv.test', 'Ack', 'x', 'active')"
    )
    user_id = conn.execute(
        "SELECT id FROM users WHERE email = 'ack@sjv.test'"
    ).fetchone()[0]
    conn.execute("INSERT INTO buildings (name) VALUES ('Ack-B')")
    building_id = conn.execute(
        "SELECT id FROM buildings WHERE name = 'Ack-B'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
        (building_id,),
    )
    apartment_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s",
        (building_id,),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
        VALUES
          (decode('d100000000000001', 'hex'), 'cold_water', 'active', %s, 'TST'),
          (decode('d100000000000002', 'hex'), 'cold_water', 'active', %s, 'TST')
        """,
        (ALLOW_ID, HIST_ID),
    )
    allow_meter = conn.execute(
        "SELECT id FROM meters WHERE wmbus_id = %s", (ALLOW_ID,)
    ).fetchone()[0]
    hist_meter = conn.execute(
        "SELECT id FROM meters WHERE wmbus_id = %s", (HIST_ID,)
    ).fetchone()[0]
    # Only ALLOW_ID currently installed.
    conn.execute(
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, initial_value, reason, created_by
        )
        VALUES (%s, %s, now(), 0, 'initial', %s)
        """,
        (allow_meter, apartment_id, user_id),
    )
    # Historical: installed then removed.
    hist_inst = conn.execute(
        """
        INSERT INTO meter_installations (
            meter_id, apartment_id, installed_at, removed_at, initial_value, final_value,
            reason, created_by
        )
        VALUES (
            %s, %s, timestamptz '2025-01-01 00:00:00+01',
            timestamptz '2025-06-01 00:00:00+02', 0, 1, 'old', %s
        )
        RETURNING id
        """,
        (hist_meter, apartment_id, user_id),
    ).fetchone()[0]
    conn.commit()
    return {
        "allow_meter": allow_meter,
        "hist_meter": hist_meter,
        "hist_inst": hist_inst,
        "endpoint_id": endpoint_id,
    }


def counts_forbidden(conn) -> dict:
    return {
        "raw_telegrams": conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0],
        "unknown_meter_sightings": conn.execute(
            "SELECT count(*) FROM unknown_meter_sightings"
        ).fetchone()[0],
        "ingest_payloads": conn.execute("SELECT count(*) FROM ingest_payloads").fetchone()[
            0
        ],
        "meter_readings": conn.execute("SELECT count(*) FROM meter_readings").fetchone()[
            0
        ],
    }


def test_partition_and_renumber(conn):
    items = (
        make_item(0, 1, REJECT_ID),
        make_item(1, 2, ALLOW_ID),
        make_item(2, 3, HIST_ID),
    )
    stats = AggregatedRejectStats()
    allowed, rejected = partition_items_for_ingress(conn, items, stats)
    if len(allowed) != 1 or allowed[0].msg_key != f"{INSTANCE}-17-2":
        fail(f"expected only ALLOW item kept: {allowed!r}")
    if {r.decision for r in rejected} != {
        IngressDecision.REJECT_UNKNOWN,
        IngressDecision.REJECT_NOT_CURRENT,
    }:
        fail(f"unexpected reject decisions: {rejected!r}")
    renumbered = renumber_items_for_tx1(allowed)
    if [i.index for i in renumbered] != [0]:
        fail(f"TX1 indexes must be contiguous from 0: {renumbered}")
    if stats.total_rejected != 2:
        fail(f"stats expected 2 rejects, got {stats.total_rejected}")
    print("PASS partition + renumber for mixed batch")


def test_reject_only_ack_no_durable(conn, endpoint_id):
    before = counts_forbidden(conn)
    rejected_items = (make_item(0, 10, REJECT_ID), make_item(1, 11, HIST_ID))
    auth = TrustedEspAuth(
        device_id=1, ingest_source_id=1, endpoint_id=endpoint_id
    )

    class Parsed:
        pass

    Parsed.items = rejected_items
    Parsed.received_at = RECEIVED

    with (
        patch(
            "sjv_ingest.orchestrator.assert_topic_matches_device",
            return_value=DEVICE,
        ),
        patch(
            "sjv_ingest.orchestrator.resolve_trusted_auth",
            return_value=auth,
        ),
        patch(
            "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
            return_value=Parsed,
        ),
        patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
    ):
        accepted = accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=b"{}",
            received_at=RECEIVED,
        )
    mock_tx1.assert_not_called()
    if accepted.payload_id is not None:
        fail("reject-only batch must not TX1")
    evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
    wire = evaluated.application_ack.to_wire()
    if wire["v"] != 1:
        fail("ACK wire version changed")
    statuses = {r["msg_key"]: r["status"] for r in wire["results"]}
    if statuses != {
        f"{INSTANCE}-17-10": "unknown_meter",
        f"{INSTANCE}-17-11": "unknown_meter",
    }:
        fail(f"ACK mapping wrong: {statuses}")
    after = counts_forbidden(conn)
    if after != before:
        fail(f"reject-only must not create durable rows: before={before} after={after}")
    print("PASS reject-only ACK + no durable rows")


def test_mixed_ack_merges_tx2_and_rejects(conn, endpoint_id):
    auth = TrustedEspAuth(
        device_id=1, ingest_source_id=1, endpoint_id=endpoint_id
    )
    batch = (make_item(0, 20, REJECT_ID), make_item(1, 21, ALLOW_ID))

    class Parsed:
        pass

    Parsed.items = batch
    Parsed.received_at = RECEIVED

    from datetime import date

    from sjv_ingest.ack import AckResult, ApplicationAck
    from sjv_ingest.evaluator import EvaluationResult
    from sjv_ingest.service import AcceptResult

    month = date(2026, 11, 1)
    captured = {}

    def fake_tx1(c, delivery):
        captured["indexes"] = [it.index for it in delivery.items]
        captured["keys"] = [it.msg_key for it in delivery.items]
        if captured["indexes"] != [0]:
            fail(f"TX1 must see renumbered single item, got {captured}")
        if captured["keys"] != [f"{INSTANCE}-17-21"]:
            fail(f"TX1 must only get ALLOW msg_key: {captured['keys']}")
        return AcceptResult(9001, month, awaiting_evaluation=True)

    def fake_eval(c, payload_id, partition_month, item_index):
        return EvaluationResult(
            payload_id=payload_id,
            payload_partition_month=partition_month,
            item_index=item_index,
            receipt_id=1,
            receipt_partition_month=partition_month,
            receipt_status="accepted",
            first_delivery=True,
            outcome="accepted",
            original_receipt_id=1,
            original_receipt_partition_month=partition_month,
        )

    def fake_ack(c, payload_id, partition_month):
        return ApplicationAck(
            results=(
                AckResult(msg_key=f"{INSTANCE}-17-21", status="accepted"),
            )
        )

    with (
        patch(
            "sjv_ingest.orchestrator.assert_topic_matches_device",
            return_value=DEVICE,
        ),
        patch(
            "sjv_ingest.orchestrator.resolve_trusted_auth",
            return_value=auth,
        ),
        patch(
            "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
            return_value=Parsed,
        ),
        patch(
            "sjv_ingest.orchestrator.trusted_esp_accept",
            side_effect=fake_tx1,
        ),
        patch(
            "sjv_ingest.orchestrator.evaluate_item",
            side_effect=fake_eval,
        ),
        patch(
            "sjv_ingest.orchestrator.build_application_ack",
            side_effect=fake_ack,
        ),
    ):
        accepted = accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=_wire_raw(batch),
            received_at=RECEIVED,
        )
        evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)

    wire = evaluated.application_ack.to_wire()
    by_key = {r["msg_key"]: r["status"] for r in wire["results"]}
    if by_key.get(f"{INSTANCE}-17-21") != "accepted":
        fail(f"ALLOW must ACK accepted: {by_key}")
    if by_key.get(f"{INSTANCE}-17-20") != "unknown_meter":
        fail(f"REJECT must ACK unknown_meter: {by_key}")
    # Repeated delivery of the same reject-only keys stays terminal unknown_meter.
    print("PASS mixed ALLOW+REJECT ACK merge")


def test_repeat_reject_delivery_still_terminal(conn, endpoint_id):
    auth = TrustedEspAuth(
        device_id=1, ingest_source_id=1, endpoint_id=endpoint_id
    )
    batch = (make_item(0, 30, REJECT_ID),)

    class Parsed:
        pass

    Parsed.items = batch
    Parsed.received_at = RECEIVED

    before = counts_forbidden(conn)
    for _ in range(2):
        with (
            patch(
                "sjv_ingest.orchestrator.assert_topic_matches_device",
                return_value=DEVICE,
            ),
            patch(
                "sjv_ingest.orchestrator.resolve_trusted_auth",
                return_value=auth,
            ),
            patch(
                "sjv_ingest.orchestrator.parse_esp_telegrams_payload",
                return_value=Parsed,
            ),
            patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
        ):
            accepted = accept_telegrams_delivery(
                conn,
                topic=TOPIC,
                device_code=DEVICE,
                raw=b"{}",
                received_at=RECEIVED,
            )
            mock_tx1.assert_not_called()
            ack = evaluate_accepted_telegrams_delivery(
                conn, accepted
            ).application_ack.to_wire()
            if ack["results"][0]["status"] != "unknown_meter":
                fail("repeat delivery must stay terminal unknown_meter")
    after = counts_forbidden(conn)
    if after != before:
        fail(f"repeat reject created durable rows: {before} -> {after}")
    print("PASS repeated reject delivery terminal + no durable rows")


def test_crc_original_preserved_and_gate(conn):
    item = make_item(0, 40, ALLOW_ID)
    original = item.frame.original
    # Original bytes unchanged through partition.
    allowed, _rejected = partition_items_for_ingress(conn, (item,))
    if allowed[0].frame.original is not original:
        fail("partition must not mutate original frame bytes")
    if allowed[0].frame.original != original:
        fail("original CRC-bearing frame content changed")
    # Without valid CRC blocks, gate blocks raw (policy for future normalizer).
    if may_create_raw_telegram(
        original, frame_format="B", crc_included=True
    ):
        # Short header-only frame is not a valid CRC frame → must fail.
        fail("header-only frame must not pass CRC gate")
    print("PASS CRC: original preserved; gate blocks non-CRC frame")


def test_isolated_invalid_msg_key_omitted_from_ack(conn, endpoint_id):
    before = counts_forbidden(conn)
    isolated_unknown = replace(make_item(0, 60, REJECT_ID), msg_key=None)
    isolated_allow = replace(make_item(1, 61, ALLOW_ID), msg_key="  ")
    valid_reject = make_item(2, 62, REJECT_ID)
    valid_allow = make_item(3, 63, ALLOW_ID)
    stats = AggregatedRejectStats()
    allowed, rejected = partition_items_for_ingress(
        conn,
        (isolated_unknown, isolated_allow, valid_reject, valid_allow),
        stats,
    )
    if [item.msg_key for item in allowed] != [f"{INSTANCE}-17-63"]:
        fail(f"only canonical ALLOW item may enter TX1: {allowed!r}")
    if [row.msg_key for row in rejected] != [f"{INSTANCE}-17-62"]:
        fail(f"ACK rejects must keep only canonical keys: {rejected!r}")
    if stats.isolated != 2:
        fail(f"expected two isolated items, got {stats.isolated}")
    auth = TrustedEspAuth(device_id=1, ingest_source_id=1, endpoint_id=endpoint_id)

    class Parsed:
        items = (isolated_unknown, isolated_allow, valid_reject)
        received_at = RECEIVED

    with (
        patch("sjv_ingest.orchestrator.assert_topic_matches_device", return_value=DEVICE),
        patch("sjv_ingest.orchestrator.resolve_trusted_auth", return_value=auth),
        patch("sjv_ingest.orchestrator.parse_esp_telegrams_payload", return_value=Parsed),
        patch("sjv_ingest.orchestrator.trusted_esp_accept") as mock_tx1,
    ):
        accepted = accept_telegrams_delivery(
            conn,
            topic=TOPIC,
            device_code=DEVICE,
            raw=b"{}",
            received_at=RECEIVED,
        )
    mock_tx1.assert_not_called()
    if accepted.isolated_count != 2 or accepted.tx1_committed:
        fail(f"isolated mix must not TX1: {accepted!r}")
    evaluated = evaluate_accepted_telegrams_delivery(conn, accepted)
    statuses = {
        row["msg_key"]: row["status"]
        for row in evaluated.application_ack.to_wire()["results"]
    }
    if statuses != {f"{INSTANCE}-17-62": "unknown_meter"}:
        fail(f"ACK must omit isolated items: {statuses}")
    after = counts_forbidden(conn)
    if after != before:
        fail(f"isolated mix created durable rows: {before} -> {after}")
    print("PASS isolated invalid msg_key omitted from ACK and TX1")


def test_soft_address_allow_and_reject_ack_unknown_meter(conn):
    """Soft M-field known meter ALLOW; unknown still ACK unknown_meter, no durable write."""
    soft_allow = make_item(0, 50, ALLOW_ID, soft=True)
    unknown = make_item(1, 51, REJECT_ID, soft=True)
    before = counts_forbidden(conn)
    stats = AggregatedRejectStats()
    allowed, rejected = partition_items_for_ingress(
        conn, (soft_allow, unknown), stats
    )
    if len(allowed) != 1 or allowed[0].msg_key != f"{INSTANCE}-17-50":
        fail(f"soft-address known meter must be allowed: {allowed!r}")
    if allowed[0].frame.original[4:8] != bytes.fromhex(ALLOW_ID)[::-1]:
        fail("soft-address partition must keep A-field id")
    if len(rejected) != 1 or rejected[0].decision != IngressDecision.REJECT_UNKNOWN:
        fail(f"unknown soft-address id must REJECT_UNKNOWN: {rejected!r}")
    ack = application_ack_for_ingress_rejects(rejected).to_wire()
    if ack["results"][0]["status"] != "unknown_meter":
        fail(f"REJECT must ACK unknown_meter: {ack}")
    after = counts_forbidden(conn)
    if after != before:
        fail(f"soft/reject partition must not create durable rows: {before} -> {after}")
    print("PASS soft-address ALLOW + REJECT ACK unknown_meter + no durable write")


def main():
    with psycopg.connect(URL) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        ids = seed(conn)
        test_partition_and_renumber(conn)
        test_reject_only_ack_no_durable(conn, ids["endpoint_id"])
        test_mixed_ack_merges_tx2_and_rejects(conn, ids["endpoint_id"])
        test_repeat_reject_delivery_still_terminal(conn, ids["endpoint_id"])
        test_crc_original_preserved_and_gate(conn)
        test_isolated_invalid_msg_key_omitted_from_ack(conn, ids["endpoint_id"])
        test_soft_address_allow_and_reject_ack_unknown_meter(conn)
    print("PASS meter_ingress_ack_db_tests")


if __name__ == "__main__":
    main()
