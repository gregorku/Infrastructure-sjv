-- 0023: device_events lookup index and the heartbeat columns the collector
-- maintains on devices. Fresh installs already have the index from 0001
-- (live metadata). The 12-month detach is sjv_retain_device_events_month (0021).

CREATE INDEX IF NOT EXISTS ix_device_events_device_received
    ON public.device_events (device_id, received_at);

GRANT UPDATE (last_seen_at, last_ip, clock_offset_ms, clock_checked_at)
    ON public.devices TO sjv_collector;

RESET ROLE;
