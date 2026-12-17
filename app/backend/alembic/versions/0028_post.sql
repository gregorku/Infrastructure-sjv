-- 0028 (R41/M2, M3, M13, N2): alerts and notifications.
-- Open and acked instances are never removed automatically. Resolved ones go
-- after their rule's resolved_retention, and only once no notification still
-- references them. Notifications go after 90 days.

ALTER TABLE public.alert_rules OWNER TO sjv_owner;
ALTER TABLE public.alert_instances OWNER TO sjv_owner;
ALTER TABLE public.notifications OWNER TO sjv_owner;

REVOKE ALL ON TABLE public.alert_rules, public.alert_instances, public.notifications FROM PUBLIC;

GRANT SELECT ON TABLE public.alert_rules, public.alert_instances, public.notifications
    TO sjv_readonly;

GRANT SELECT, INSERT, UPDATE ON TABLE public.alert_rules TO sjv_api;
GRANT SELECT, INSERT, UPDATE ON TABLE public.alert_instances TO sjv_api;
GRANT SELECT, INSERT ON TABLE public.notifications TO sjv_api;

-- The worker evaluates rules and sends mail through sjv-egress.
GRANT SELECT ON TABLE public.alert_rules, public.alert_instances TO sjv_worker;
GRANT SELECT, INSERT ON TABLE public.notifications TO sjv_worker;
GRANT UPDATE (status, attempts, last_error, sent_at) ON TABLE public.notifications TO sjv_worker;

CREATE FUNCTION sjv_retain_notifications()
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    cutoff timestamptz;
    deleted bigint;
BEGIN
    cutoff := now() - interval '90 days';
    DELETE FROM notifications WHERE created_at < cutoff;
    GET DIAGNOSTICS deleted = ROW_COUNT;
    INSERT INTO retention_log (partition_month, step, result, row_count)
    VALUES (
        date_trunc('month', cutoff AT TIME ZONE 'UTC')::date,
        'notifications',
        'completed',
        deleted
    );
    RETURN deleted;
END;
$$;

CREATE FUNCTION sjv_retain_resolved_alerts()
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    deleted bigint;
BEGIN
    DELETE FROM alert_instances AS instances
    USING alert_rules AS rules
    WHERE rules.id = instances.rule_id
      AND instances.state = 'resolved'
      AND instances.resolved_at < now() - rules.resolved_retention
      AND NOT EXISTS (
          SELECT 1 FROM notifications
          WHERE notifications.alert_instance_id = instances.id
      );
    GET DIAGNOSTICS deleted = ROW_COUNT;
    INSERT INTO retention_log (partition_month, step, result, row_count)
    VALUES (
        date_trunc('month', now() AT TIME ZONE 'UTC')::date,
        'resolved_alerts',
        'completed',
        deleted
    );
    RETURN deleted;
END;
$$;

ALTER FUNCTION sjv_retain_notifications() OWNER TO sjv_owner;
ALTER FUNCTION sjv_retain_resolved_alerts() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_retain_notifications() FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_retain_resolved_alerts() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_retain_notifications() TO sjv_maintenance;
GRANT EXECUTE ON FUNCTION sjv_retain_resolved_alerts() TO sjv_maintenance;

RESET ROLE;
