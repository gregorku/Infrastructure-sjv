-- 0023: device_events lookup index. Fresh installs already have the index
-- from 0001 (live metadata). The 12-month detach is sjv_retain_device_events_month
-- (0021).
--
-- Collector heartbeat on devices: only UPDATE (last_seen_at), already granted
-- in 0001_post.sql. Do not grant last_ip, clock_offset_ms, or clock_checked_at —
-- database-design.md / security.md authorize last_seen_at alone; schema_tests
-- deny last_ip. Telemetry goes to device_telemetry (INSERT), boots to
-- device_boots (column UPDATE from 0001).

CREATE INDEX IF NOT EXISTS ix_device_events_device_received
    ON public.device_events (device_id, received_at);

RESET ROLE;
