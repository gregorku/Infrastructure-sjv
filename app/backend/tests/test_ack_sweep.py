"""Unit checks for T3-C.2a ACK sweep candidate discovery. No live DB."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, call

from sjv_ingest.ack_sweep import (
    ESP_MQTT_ENDPOINT_CODE,
    AckSweepCandidate,
    _CANDIDATES_SQL,
    fetch_ack_candidates,
)


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


MONTH = date(2026, 11, 1)
RECEIVED = datetime(2026, 11, 9, 13, 10, 5, tzinfo=timezone.utc)


def _row(
    payload_id=10,
    *,
    month=MONTH,
    device_id=1,
    device_code="ESP-SJV-001",
    source_id=2,
    endpoint_id=3,
    received_at=RECEIVED,
):
    return (
        payload_id,
        month,
        device_id,
        device_code,
        source_id,
        endpoint_id,
        received_at,
    )


class FetchAckCandidatesInputTest(unittest.TestCase):
    def test_rejects_bool_batch_size(self):
        with self.assertRaises(TypeError):
            fetch_ack_candidates(MagicMock(), MONTH, batch_size=True)

    def test_rejects_zero_and_negative_batch_size(self):
        conn = MagicMock()
        with self.assertRaises(ValueError):
            fetch_ack_candidates(conn, MONTH, batch_size=0)
        with self.assertRaises(ValueError):
            fetch_ack_candidates(conn, MONTH, batch_size=-1)
        conn.execute.assert_not_called()

    def test_rejects_bool_after_payload_id(self):
        with self.assertRaises(TypeError):
            fetch_ack_candidates(MagicMock(), MONTH, after_payload_id=False)

    def test_rejects_negative_after_payload_id(self):
        conn = MagicMock()
        with self.assertRaises(ValueError):
            fetch_ack_candidates(conn, MONTH, after_payload_id=-1)
        conn.execute.assert_not_called()

    def test_rejects_non_first_of_month(self):
        with self.assertRaises(ValueError):
            fetch_ack_candidates(MagicMock(), date(2026, 11, 15))

    def test_rejects_datetime_as_partition_month(self):
        with self.assertRaises(TypeError):
            fetch_ack_candidates(MagicMock(), datetime(2026, 11, 1, tzinfo=timezone.utc))


class FetchAckCandidatesSqlTest(unittest.TestCase):
    def test_sql_filters_and_parameters(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        fetch_ack_candidates(conn, MONTH, after_payload_id=7, batch_size=25)
        sql, params = conn.execute.call_args.args[0], conn.execute.call_args.args[1]
        self.assertIs(sql, _CANDIDATES_SQL)
        self.assertIn("e.code = %(endpoint_code)s", sql)
        self.assertIn("e.transport = 'mqtt'", sql)
        self.assertNotIn("e.status", sql)
        self.assertNotIn("d.status", sql)
        self.assertIn("p.transport = 'mqtt'", sql)
        self.assertIn("p.device_id IS NOT NULL", sql)
        self.assertIn("s.kind = 'device'", sql)
        self.assertIn("s.device_id = p.device_id", sql)
        self.assertIn("i.message_kind IS DISTINCT FROM %(message_kind)s", sql)
        self.assertIn(
            "i.msg_key_namespace IS DISTINCT FROM %(msg_key_namespace)s",
            sql,
        )
        self.assertIn("ingest_receipts", sql)
        self.assertIn("NOT EXISTS", sql)
        self.assertIn("ORDER BY p.id", sql)
        self.assertIn("LIMIT %(batch_size)s", sql)
        self.assertIn("p.id > %(after_payload_id)s::bigint", sql)
        self.assertNotIn("proof_basis", sql)
        self.assertNotIn("content_kind", sql)
        self.assertNotIn("mqtt_topic", sql)
        self.assertEqual(params["endpoint_code"], ESP_MQTT_ENDPOINT_CODE)
        self.assertEqual(params["partition_month"], MONTH)
        self.assertEqual(params["message_kind"], "raw_wmbus")
        self.assertEqual(params["msg_key_namespace"], "mqtt")
        self.assertEqual(params["after_payload_id"], 7)
        self.assertEqual(params["batch_size"], 25)

    def test_first_page_passes_null_after(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        fetch_ack_candidates(conn, MONTH)
        params = conn.execute.call_args.args[1]
        self.assertIsNone(params["after_payload_id"])

    def test_empty_page(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([])
        self.assertEqual(fetch_ack_candidates(conn, MONTH), ())

    def test_maps_rows_to_candidates_in_order(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([_row(10), _row(20)])
        page = fetch_ack_candidates(conn, MONTH, batch_size=2)
        self.assertEqual(len(page), 2)
        self.assertEqual(
            page[0],
            AckSweepCandidate(
                payload_id=10,
                partition_month=MONTH,
                device_id=1,
                device_code="ESP-SJV-001",
                ingest_source_id=2,
                endpoint_id=3,
                received_at=RECEIVED,
            ),
        )
        self.assertEqual(page[1].payload_id, 20)
        self.assertIsInstance(page[0], AckSweepCandidate)

    def test_stable_order_follows_sql_order_by_id(self):
        self.assertIn("ORDER BY p.id", _CANDIDATES_SQL)

    def test_single_execute_read_only(self):
        conn = MagicMock()
        conn.execute.return_value = _Rows([_row()])
        fetch_ack_candidates(conn, MONTH)
        self.assertEqual(conn.execute.call_count, 1)
        self.assertEqual(
            conn.execute.call_args,
            call(
                _CANDIDATES_SQL,
                {
                    "endpoint_code": ESP_MQTT_ENDPOINT_CODE,
                    "partition_month": MONTH,
                    "message_kind": "raw_wmbus",
                    "msg_key_namespace": "mqtt",
                    "after_payload_id": None,
                    "batch_size": 100,
                },
            ),
        )


if __name__ == "__main__":
    unittest.main()
