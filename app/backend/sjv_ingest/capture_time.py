"""Capture-time estimate for one stored telegram item.

Uses stored device_boots / device clock / server time. Does not invent
missing rx fields and does not write heartbeat epochs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

DEFAULT_UNCERTAINTY_MS = 2000
FUTURE_SKEW = timedelta(minutes=5)
MAX_MESSAGE_AGE = timedelta(days=30)
TRUSTED_SOURCES = frozenset({"boot_epoch", "device_clock"})


@dataclass(frozen=True)
class CaptureEstimate:
    captured_at_est: datetime
    time_source: str
    time_uncertainty_ms: int | None
    time_flags: tuple[str, ...]
    trusted_for_dedup: bool


def estimate_capture_time(conn, envelope, item) -> CaptureEstimate:
    source_time = item.source_time
    received = envelope.server_received_at
    flags: list[str] = []

    boot = _load_boot_epoch(conn, envelope.device_id, source_time)
    if (
        boot is not None
        and source_time is not None
        and source_time.rx_uptime_ms is not None
    ):
        epoch_est, uncertainty = boot
        captured = epoch_est + timedelta(milliseconds=int(source_time.rx_uptime_ms))
        source = "boot_epoch"
        if source_time.device_rx_unix_ms is not None:
            clock = _device_clock(conn, envelope.device_id, source_time)
            if clock is not None and abs((clock - captured).total_seconds()) > 60:
                flags.append("clock_disagreement")
        estimate = CaptureEstimate(
            captured_at_est=_as_utc(captured),
            time_source=source,
            time_uncertainty_ms=uncertainty,
            time_flags=tuple(flags),
            trusted_for_dedup=True,
        )
        return _downgrade_if_untrusted(estimate, received)

    if source_time is not None and source_time.device_rx_unix_ms is not None:
        clock = _device_clock(conn, envelope.device_id, source_time)
        if clock is not None:
            if clock - received > FUTURE_SKEW:
                flags.append("future_device_clock")
            else:
                estimate = CaptureEstimate(
                    captured_at_est=clock,
                    time_source="device_clock",
                    time_uncertainty_ms=DEFAULT_UNCERTAINTY_MS,
                    time_flags=tuple(flags),
                    trusted_for_dedup=True,
                )
                return _downgrade_if_untrusted(estimate, received)

    return CaptureEstimate(
        captured_at_est=received,
        time_source="server_only",
        time_uncertainty_ms=None,
        time_flags=tuple(flags),
        trusted_for_dedup=False,
    )


def window_covers_uncertainty(window: timedelta, uncertainty_ms: int | None) -> bool:
    if uncertainty_ms is None:
        return False
    return window > timedelta(milliseconds=2 * uncertainty_ms)


def _downgrade_if_untrusted(estimate: CaptureEstimate, received: datetime) -> CaptureEstimate:
    if estimate.captured_at_est - received > FUTURE_SKEW:
        return CaptureEstimate(
            captured_at_est=received,
            time_source="server_only",
            time_uncertainty_ms=None,
            time_flags=estimate.time_flags + ("future_capture",),
            trusted_for_dedup=False,
        )
    return estimate


def _load_boot_epoch(conn, device_id, source_time):
    if (
        device_id is None
        or source_time is None
        or not source_time.rx_instance_id
        or source_time.rx_boot is None
    ):
        return None
    row = conn.execute(
        """
        SELECT epoch_est, epoch_uncertainty_ms
        FROM device_boots
        WHERE device_id = %s
          AND instance_id = %s
          AND boot_counter = %s
        """,
        (device_id, source_time.rx_instance_id, source_time.rx_boot),
    ).fetchone()
    if row is None or row[0] is None:
        return None
    uncertainty = row[1] if row[1] is not None else DEFAULT_UNCERTAINTY_MS
    return _as_utc(row[0]), int(uncertainty)


def _device_clock(conn, device_id, source_time) -> datetime | None:
    unix_ms = int(source_time.device_rx_unix_ms)
    offset_ms = 0
    if device_id is not None:
        row = conn.execute(
            "SELECT clock_offset_ms FROM devices WHERE id = %s",
            (device_id,),
        ).fetchone()
        if row is not None and row[0] is not None:
            offset_ms = int(row[0])
    try:
        return datetime.fromtimestamp((unix_ms + offset_ms) / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
