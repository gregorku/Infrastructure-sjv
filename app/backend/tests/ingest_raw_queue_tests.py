"""TX2 persist of CRC-valid telegrams into raw tables and decode_queue.

Does not run the decode worker. Uses sjv_collector after bootstrap fixtures.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import psycopg

from sjv_ingest.ack_loader import build_application_ack
from sjv_ingest.contract import Envelope, Frame, Item, SourceTime
from sjv_ingest.evaluator import evaluate_item
from sjv_ingest.service import accept
from sjv_ingest.wmbus_crc import crc16_en13757
from sjv_ingest.wmbus_dll import encode_manufacturer_code

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
HEAD = "0041_meter_installation_display"
INSTANCE = "9f3c51a07be2d410"
INSTANCE_B = "1a2b3c4d5e6f7081"
MANUF = "TST"
KNOWN_ID = "a1b2c3d4"
OTHER_ID = "a1b2c3d5"
UNKNOWN_ID = "deadbeef"


def fail(message):
    raise SystemExit(message)


def format_b_frame(wmbus_hex, *, acc=0x11, payload=b"\x10\x20"):
    manufacturer = encode_manufacturer_code(MANUF)
    ident = bytes.fromhex(wmbus_hex)[::-1]
    after_l = (
        bytes([0x44])
        + manufacturer
        + ident
        + bytes([0x01, 0x07, 0x78, acc])
        + payload
    )
    data = bytes([len(after_l) + 2]) + after_l
    crc = crc16_en13757(data[1:])
    return data + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def bootstrap(conn, sql, params=None):
    previous = conn.execute("SELECT current_user").fetchone()[0]
    conn.execute("RESET ROLE")
    try:
        if params is None:
            return conn.execute(sql)
        return conn.execute(sql, params)
    finally:
        if previous == "sjv_collector":
            conn.execute("SET ROLE sjv_collector")


def decode_queue_count(conn, sql="SELECT count(*) FROM decode_queue", params=None):
    # sjv_collector may INSERT into decode_queue, not SELECT it.
    return bootstrap(conn, sql, params).fetchone()[0]


def seed(conn):
    stamp = datetime.now(timezone.utc).strftime("%H%M%S%f")
    bootstrap(
        conn,
        "INSERT INTO users (email, display_name, password_hash, status) "
        "VALUES (%s, 'Raw', 'x', 'active')",
        (f"raw-{stamp}@sjv.test",),
    )
    user_id = bootstrap(
        conn, "SELECT id FROM users WHERE email = %s", (f"raw-{stamp}@sjv.test",)
    ).fetchone()[0]
    bootstrap(conn, "INSERT INTO buildings (name) VALUES (%s)", (f"Raw-{stamp}",))
    building_id = bootstrap(
        conn, "SELECT id FROM buildings WHERE name = %s", (f"Raw-{stamp}",)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO apartments (building_id, unit_number) VALUES (%s, '1')",
        (building_id,),
    )
    apartment_id = bootstrap(
        conn,
        "SELECT id FROM apartments WHERE building_id = %s",
        (building_id,),
    ).fetchone()[0]
    bootstrap(
        conn,
        """
        INSERT INTO meters (meter_key, medium, status, wmbus_id, manufacturer_code)
        VALUES
          (decode('b100000000000001', 'hex'), 'cold_water', 'active', %s, 'TST'),
          (decode('b100000000000002', 'hex'), 'cold_water', 'active', %s, 'TST')
        """,
        (KNOWN_ID, OTHER_ID),
    )
    known_meter = bootstrap(
        conn, "SELECT id FROM meters WHERE wmbus_id = %s", (KNOWN_ID,)
    ).fetchone()[0]
    other_meter = bootstrap(
        conn, "SELECT id FROM meters WHERE wmbus_id = %s", (OTHER_ID,)
    ).fetchone()[0]
    for meter_id in (known_meter, other_meter):
        bootstrap(
            conn,
            """
            INSERT INTO meter_installations (
                meter_id, apartment_id, installed_at, initial_value, reason, created_by
            ) VALUES (%s, %s, now(), 0, 'raw-queue', %s)
            """,
            (meter_id, apartment_id, user_id),
        )
    bootstrap(
        conn,
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (f"ESP-RAW-{stamp}",),
    )
    device_id = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (f"ESP-RAW-{stamp}",)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO ingest_endpoints (code, transport, status) VALUES (%s, 'mqtt', 'active')",
        (f"ep-raw-{stamp}",),
    )
    endpoint_id = bootstrap(
        conn, "SELECT id FROM ingest_endpoints WHERE code = %s", (f"ep-raw-{stamp}",)
    ).fetchone()[0]
    received = datetime.now(timezone.utc)
    bootstrap(
        conn,
        """
        INSERT INTO device_boots (
            device_id, instance_id, boot_counter, epoch_est, epoch_uncertainty_ms,
            first_seen_at, last_seen_at
        ) VALUES (%s, %s, 17, %s, 500, %s, %s)
        """,
        (device_id, INSTANCE, received - timedelta(seconds=200), received, received),
    )
    conn.execute("SET ROLE sjv_collector")
    conn.execute(
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        """,
        (f"src-raw-{stamp}", device_id),
    )
    source_id = conn.execute(
        "SELECT id FROM ingest_sources WHERE code = %s",
        (f"src-raw-{stamp}",),
    ).fetchone()[0]
    return {
        "source_id": source_id,
        "endpoint_id": endpoint_id,
        "device_id": device_id,
        "known_meter": known_meter,
        "received": received,
    }


def add_boot(conn, device_id, instance, boot, epoch_est, seen):
    bootstrap(
        conn,
        """
        INSERT INTO device_boots (
            device_id, instance_id, boot_counter, epoch_est, epoch_uncertainty_ms,
            first_seen_at, last_seen_at
        ) VALUES (%s, %s, %s, %s, 500, %s, %s)
        """,
        (device_id, instance, boot, epoch_est, seen, seen),
    )


def seed_second_receiver(conn, stamp, received):
    bootstrap(
        conn,
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (f"ESP-RAW-B-{stamp}",),
    )
    device_id = bootstrap(
        conn, "SELECT id FROM devices WHERE code = %s", (f"ESP-RAW-B-{stamp}",)
    ).fetchone()[0]
    bootstrap(
        conn,
        "INSERT INTO ingest_endpoints (code, transport, status) VALUES (%s, 'mqtt', 'active')",
        (f"ep-raw-b-{stamp}",),
    )
    endpoint_id = bootstrap(
        conn, "SELECT id FROM ingest_endpoints WHERE code = %s", (f"ep-raw-b-{stamp}",)
    ).fetchone()[0]
    conn.execute("SET ROLE sjv_collector")
    conn.execute(
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        """,
        (f"src-raw-b-{stamp}", device_id),
    )
    source_id = conn.execute(
        "SELECT id FROM ingest_sources WHERE code = %s",
        (f"src-raw-b-{stamp}",),
    ).fetchone()[0]
    return {
        "source_id": source_id,
        "endpoint_id": endpoint_id,
        "device_id": device_id,
        "received": received,
    }


def store_item(
    conn,
    ctx,
    frame,
    *,
    seq,
    msg_key=None,
    unix_ms=None,
    boot_epoch=True,
    received=None,
    instance=INSTANCE,
    rx_boot=17,
    uptime_ms=104233,
):
    # Keep ESP rx identity for the digest; boot 99 has no device_boots row, so
    # capture stays server_only. Seeded boots in this file are 17, 3 and 4.
    capture_boot = rx_boot if boot_epoch else 99
    key = msg_key or f"{instance}-{capture_boot}-{seq}"
    source_time = SourceTime(
        rx_instance_id=instance,
        rx_boot=capture_boot,
        rx_uptime_ms=uptime_ms,
        device_rx_unix_ms=None if not boot_epoch else unix_ms,
    )
    stored = accept(
        Envelope(
            ctx["source_id"],
            "mqtt",
            received if received is not None else ctx["received"],
            frame,
            (
                Item(
                    index=0,
                    original=frame,
                    message_kind="raw_wmbus",
                    msg_key=key,
                    msg_key_namespace="mqtt",
                    source_time=source_time,
                    frame=Frame(
                        original=frame,
                        frame_format="B",
                        crc_included=True,
                        rssi=-70,
                    ),
                ),
            ),
            endpoint_id=ctx["endpoint_id"],
            device_id=ctx["device_id"],
        ),
        conn,
    )
    bootstrap(
        conn,
        """
        UPDATE ingest_payload_items
        SET proof_basis = 'esp_queue_v1'
        WHERE payload_id = %s AND payload_partition_month = %s
        """,
        (stored.payload_id, stored.payload_partition_month),
    )
    return stored


def evaluate(conn, stored):
    return evaluate_item(
        conn, stored.payload_id, stored.payload_partition_month, 0
    )


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        ctx = seed(conn)
        baseline_raw = conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0]
        baseline_queue = decode_queue_count(conn)
        baseline_null_meter = conn.execute(
            "SELECT count(*) FROM raw_telegrams WHERE meter_id IS NULL"
        ).fetchone()[0]

        good = format_b_frame(KNOWN_ID, acc=0x11)
        first = evaluate(conn, store_item(conn, ctx, good, seq=1))
        if first.receipt_status != "accepted" or first.outcome != "accepted":
            fail(f"first CRC-valid telegram was not accepted: {first}")
        raw_count = conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0]
        queue_count = decode_queue_count(conn)
        daily = bootstrap(
            conn,
            """
            SELECT original_frame, canonical_frame, meter_id
            FROM raw_telegram_daily
            WHERE meter_id = %s
            """,
            (ctx["known_meter"],),
        ).fetchone()
        receipt = conn.execute(
            """
            SELECT original_frame, raw_telegram_id, status
            FROM ingest_receipts
            WHERE payload_id = %s
            """,
            (first.payload_id,),
        ).fetchone()
        canonical = conn.execute(
            "SELECT canonical_frame FROM raw_telegrams LIMIT 1"
        ).fetchone()[0]
        if raw_count != baseline_raw + 1 or queue_count != baseline_queue + 1:
            fail(
                "expected one raw telegram and one queue row, got "
                f"{raw_count - baseline_raw}/{queue_count - baseline_queue}"
            )
        if daily is None or daily[0] != good or daily[2] != ctx["known_meter"]:
            fail("daily keeper did not store the original CRC frame")
        if receipt[0] != good or receipt[1] is None or receipt[2] != "accepted":
            fail(f"receipt did not keep original bytes and raw link: {receipt}")
        if canonical == good:
            fail("raw_telegrams.canonical_frame must not keep CRC bytes")
        print("PASS CRC-valid known telegram stored, queued and kept for the day")

        again = evaluate(conn, store_item(conn, ctx, good, seq=1))
        if again.receipt_status != "duplicate_delivery":
            fail(f"repeat delivery status {again.receipt_status}")
        if conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0] != baseline_raw + 1:
            fail("duplicate_delivery created another raw telegram")
        if decode_queue_count(conn) != baseline_queue + 1:
            fail("duplicate_delivery created another decode_queue row")
        print("PASS duplicate_delivery keeps one telegram and one queue row")

        radio = evaluate(
            conn,
            store_item(conn, ctx, good, seq=2, msg_key=f"{INSTANCE}-17-2"),
        )
        if radio.receipt_status != "duplicate":
            fail(f"same radio telegram from a new msg_key was {radio.receipt_status}")
        if conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0] != baseline_raw + 1:
            fail("radio duplicate created another raw telegram")
        if decode_queue_count(conn) != baseline_queue + 1:
            fail("radio duplicate created another decode_queue row")
        print("PASS radio duplicate attaches to the existing telegram")

        later = format_b_frame(KNOWN_ID, acc=0x12, payload=b"\x30\x40")
        later_stored = store_item(conn, ctx, later, seq=3)
        later_result = evaluate(conn, later_stored)
        if later_result.receipt_status != "accepted":
            fail(f"second unique telegram was {later_result.receipt_status}")
        if conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0] != baseline_raw + 2:
            fail("second unique telegram of the day was not stored")
        if decode_queue_count(conn) != baseline_queue + 2:
            fail("daily keeper must not be the decode source; both pending telegrams need a queue row")
        daily_frame = bootstrap(
            conn,
            "SELECT original_frame FROM raw_telegram_daily WHERE meter_id = %s",
            (ctx["known_meter"],),
        ).fetchone()[0]
        if daily_frame != later:
            fail("daily keeper did not move to the later valid telegram")
        print("PASS two unique telegrams of one day both enqueue; keeper keeps the last")

        bad = bytearray(format_b_frame(KNOWN_ID, acc=0x13))
        bad[-1] ^= 0xFF
        crc_stored = store_item(conn, ctx, bytes(bad), seq=4)
        crc_fail = evaluate(conn, crc_stored)
        if crc_fail.receipt_status != "crc_error":
            fail(f"bad CRC status {crc_fail.receipt_status}")
        if crc_fail.outcome != "crc_error":
            fail(f"bad CRC R20 outcome {crc_fail.outcome}")
        if conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0] != baseline_raw + 2:
            fail("CRC failure created a raw telegram")
        if decode_queue_count(conn) != baseline_queue + 2:
            fail("CRC failure created a decode_queue row")
        keeper_after_crc = bootstrap(
            conn,
            "SELECT original_frame FROM raw_telegram_daily WHERE meter_id = %s",
            (ctx["known_meter"],),
        ).fetchone()
        if keeper_after_crc is None or keeper_after_crc[0] != later:
            fail("CRC failure changed the daily keeper")
        keys_outcome = conn.execute(
            """
            SELECT outcome
            FROM ingest_message_keys
            WHERE ingest_source_id = %s
              AND msg_key_namespace = 'mqtt'
              AND msg_key = %s
              AND item_index = 0
            """,
            (ctx["source_id"], f"{INSTANCE}-17-4"),
        ).fetchone()
        if keys_outcome != ("crc_error",):
            fail(f"CRC failure keys.outcome {keys_outcome!r}")
        crc_ack = build_application_ack(
            conn, crc_fail.payload_id, crc_fail.payload_partition_month
        )
        if crc_ack is None:
            fail("CRC failure ACK was incomplete")
        if len(crc_ack.results) != 1:
            fail(f"CRC failure ACK results={crc_ack.results!r}")
        if crc_ack.results[0].status != "invalid":
            fail(f"CRC failure ACK status {crc_ack.results[0].status!r}")
        if crc_ack.to_wire()["results"][0]["status"] == "crc_error":
            fail("CRC failure ACK emitted crc_error on the wire")
        print("PASS CRC failure is crc_error internally and ACK invalid")

        crc_repeat = evaluate(conn, store_item(conn, ctx, bytes(bad), seq=4))
        if crc_repeat.receipt_status != "duplicate_delivery":
            fail(f"CRC retry receipt {crc_repeat.receipt_status}")
        if crc_repeat.outcome != "crc_error":
            fail(f"CRC retry R20 outcome {crc_repeat.outcome}")
        crc_repeat_ack = build_application_ack(
            conn, crc_repeat.payload_id, crc_repeat.payload_partition_month
        )
        if crc_repeat_ack is None or crc_repeat_ack.results[0].status != "invalid":
            fail(f"CRC retry ACK {crc_repeat_ack}")
        print("PASS CRC retry keeps keys.outcome crc_error and ACK invalid")

        unknown = format_b_frame(UNKNOWN_ID, acc=0x21)
        unknown_result = evaluate(conn, store_item(conn, ctx, unknown, seq=5))
        if unknown_result.receipt_status != "unknown_meter":
            fail(f"unknown meter TX2 status {unknown_result.receipt_status}")
        if (
            conn.execute(
                "SELECT count(*) FROM raw_telegrams WHERE meter_id IS NULL"
            ).fetchone()[0]
            != baseline_null_meter
        ):
            fail("unknown meter created a raw telegram")
        print("PASS TX2 unknown meter writes no raw telegram")

        before_raw = conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0]
        before_queue = decode_queue_count(conn)
        untrusted = format_b_frame(OTHER_ID, acc=0x31)
        stored = store_item(conn, ctx, untrusted, seq=6, boot_epoch=False)
        untrusted_result = evaluate(conn, stored)
        if untrusted_result.receipt_status != "needs_review":
            fail(f"server_only telegram was {untrusted_result.receipt_status}")
        if decode_queue_count(conn) != before_queue:
            fail("needs_review telegram was enqueued")
        if conn.execute("SELECT count(*) FROM raw_telegrams").fetchone()[0] != before_raw + 1:
            fail("needs_review telegram was not stored")
        print("PASS server_only CRC-valid telegram is stored without decode_queue")

        recovered = evaluate(conn, later_stored)
        if recovered.receipt_id != later_result.receipt_id:
            fail("short-circuit created another receipt")
        if decode_queue_count(conn) != baseline_queue + 2:
            fail("short-circuit enqueued again")
        print("PASS repeated evaluate of the same TX1 item does not enqueue again")

        multi = format_b_frame(KNOWN_ID, acc=0x41, payload=b"\x50\x60")
        base = ctx["received"].replace(microsecond=0) - timedelta(minutes=20)
        add_boot(conn, ctx["device_id"], "aa11bb22cc33dd44", 3, base, ctx["received"])
        first_rx = evaluate(
            conn,
            store_item(
                conn,
                ctx,
                multi,
                seq=7,
                received=base + timedelta(seconds=20),
                instance="aa11bb22cc33dd44",
                rx_boot=3,
                uptime_ms=0,
            ),
        )
        if first_rx.receipt_status != "accepted":
            fail(f"first multi-receiver capture was {first_rx.receipt_status}")
        stamp = datetime.now(timezone.utc).strftime("%H%M%S%f")
        receiver_b = seed_second_receiver(conn, stamp, base + timedelta(minutes=6, seconds=20))
        add_boot(
            conn,
            receiver_b["device_id"],
            INSTANCE_B,
            4,
            base + timedelta(minutes=6),
            receiver_b["received"],
        )
        second_rx = evaluate(
            conn,
            store_item(
                conn,
                receiver_b,
                multi,
                seq=8,
                received=receiver_b["received"],
                instance=INSTANCE_B,
                rx_boot=4,
                uptime_ms=0,
            ),
        )
        if second_rx.receipt_status != "duplicate":
            fail(f"second receiver inside the window was {second_rx.receipt_status}")
        first_receipt = conn.execute(
            """
            SELECT device_id, server_received_at, captured_at_est, time_source,
                   time_uncertainty_ms, time_flags, raw_telegram_id, status
            FROM ingest_receipts
            WHERE payload_id = %s
            """,
            (first_rx.payload_id,),
        ).fetchone()
        second_receipt = conn.execute(
            """
            SELECT device_id, server_received_at, captured_at_est, time_source,
                   time_uncertainty_ms, time_flags, raw_telegram_id, status
            FROM ingest_receipts
            WHERE payload_id = %s
            """,
            (second_rx.payload_id,),
        ).fetchone()
        if first_receipt is None or second_receipt is None:
            fail("multi-receiver captures did not keep separate receipts")
        if first_receipt[0] != ctx["device_id"] or second_receipt[0] != receiver_b["device_id"]:
            fail(f"receipts lost their own device_id: {first_receipt[0]} / {second_receipt[0]}")
        if first_receipt[1] != base + timedelta(seconds=20):
            fail(f"first receipt server_received_at {first_receipt[1]}")
        if second_receipt[1] != receiver_b["received"]:
            fail(f"second receipt server_received_at {second_receipt[1]}")
        if first_receipt[2] != base or second_receipt[2] != base + timedelta(minutes=6):
            fail(f"receipts lost their own captured_at_est: {first_receipt[2]} / {second_receipt[2]}")
        if first_receipt[3] != "boot_epoch" or second_receipt[3] != "boot_epoch":
            fail(f"receipt time_source {first_receipt[3]} / {second_receipt[3]}")
        if first_receipt[4] != 500 or second_receipt[4] != 500:
            fail(f"receipt uncertainty {first_receipt[4]} / {second_receipt[4]}")
        if first_receipt[5] not in (None, [], ()) or second_receipt[5] not in (None, [], ()):
            fail(f"receipt time_flags {first_receipt[5]} / {second_receipt[5]}")
        if first_receipt[6] is None or first_receipt[6] != second_receipt[6]:
            fail("multi-receiver captures did not share one raw telegram")
        if first_receipt[7] != "accepted" or second_receipt[7] != "duplicate":
            fail(f"receipt statuses {first_receipt[7]} / {second_receipt[7]}")
        telegram = conn.execute(
            """
            SELECT receipt_count, capture_device_ids, decode_status
            FROM raw_telegrams
            WHERE id = %s
            """,
            (first_receipt[6],),
        ).fetchone()
        if telegram[0] != 2:
            fail(f"receipt_count {telegram[0]} does not match two radio captures")
        if set(telegram[1] or []) != {ctx["device_id"], receiver_b["device_id"]}:
            fail(f"capture_device_ids {telegram[1]}")
        queue_rows = decode_queue_count(
            conn,
            "SELECT count(*) FROM decode_queue WHERE raw_telegram_id = %s",
            (first_receipt[6],),
        )
        if queue_rows != 1 or telegram[2] != "pending":
            fail("multi-receiver duplicate created another decode job")
        print("PASS two receivers keep separate receipts and one telegram")

        replay = evaluate(
            conn,
            store_item(
                conn,
                ctx,
                multi,
                seq=9,
                received=base + timedelta(minutes=12, seconds=20),
                instance="aa11bb22cc33dd44",
                rx_boot=3,
                uptime_ms=12 * 60 * 1000,
            ),
        )
        if replay.receipt_status != "suspect_replay":
            fail(f"retransmission outside the window was {replay.receipt_status}")
        replay_receipt = conn.execute(
            """
            SELECT raw_telegram_id, status, captured_at_est, device_id
            FROM ingest_receipts
            WHERE payload_id = %s
            """,
            (replay.payload_id,),
        ).fetchone()
        if replay_receipt[0] == first_receipt[6] or replay_receipt[1] != "suspect_replay":
            fail(f"out-of-window retransmission merged with the original telegram: {replay_receipt}")
        if replay_receipt[2] != base + timedelta(minutes=12):
            fail(f"retransmission lost its own captured_at_est {replay_receipt[2]}")
        original_after = conn.execute(
            """
            SELECT receipt_count, capture_device_ids
            FROM raw_telegrams
            WHERE id = %s
            """,
            (first_receipt[6],),
        ).fetchone()
        if original_after[0] != 2 or set(original_after[1] or []) != {
            ctx["device_id"],
            receiver_b["device_id"],
        }:
            fail("out-of-window retransmission changed the original telegram counters")
        replay_raw = conn.execute(
            """
            SELECT decode_status, receipt_count
            FROM raw_telegrams
            WHERE id = %s
            """,
            (replay_receipt[0],),
        ).fetchone()
        if replay_raw != ("suspect_replay", 1):
            fail(f"retransmission raw row {replay_raw}")
        if decode_queue_count(
            conn,
            "SELECT count(*) FROM decode_queue WHERE raw_telegram_id = %s",
            (replay_receipt[0],),
        ):
            fail("suspect_replay retransmission was enqueued")
        print("PASS retransmission outside the dedup window is not merged")
        print("PASS ingest raw queue suite")


if __name__ == "__main__":
    main()
