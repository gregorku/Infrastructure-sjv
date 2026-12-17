-- 0024 (D2, D3, D4): RBAC, membership, audit hash chain, sessions,
-- login attempts and zones. Permissions stay empty until the API defines its
-- codes. login_attempts has no automatic deletion (D2).

ALTER TABLE public.roles OWNER TO sjv_owner;
ALTER TABLE public.permissions OWNER TO sjv_owner;
ALTER TABLE public.role_permissions OWNER TO sjv_owner;
ALTER TABLE public.user_roles OWNER TO sjv_owner;
ALTER TABLE public.apartment_members OWNER TO sjv_owner;
ALTER TABLE public.audit_logs OWNER TO sjv_owner;
ALTER TABLE public.sessions OWNER TO sjv_owner;
ALTER TABLE public.login_attempts OWNER TO sjv_owner;
ALTER TABLE public.zones OWNER TO sjv_owner;

-- board and technician exist for later use and cannot be granted (D4).
INSERT INTO public.roles (code, description, is_assignable) VALUES
    ('admin', 'Administrator of the association', true),
    ('member', 'Apartment owner or representative', true),
    ('board', 'Board member (not assignable)', false),
    ('technician', 'Service technician (not assignable)', false)
ON CONFLICT (code) DO UPDATE
SET is_assignable = EXCLUDED.is_assignable;

-- ---------------------------------------------------------------------------
-- user_roles: only assignable roles.
-- ---------------------------------------------------------------------------
CREATE FUNCTION sjv_user_roles_assignable()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM roles
        WHERE code = NEW.role_code
          AND is_assignable
    ) THEN
        RAISE EXCEPTION 'role % is not assignable', NEW.role_code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

ALTER FUNCTION sjv_user_roles_assignable() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_user_roles_assignable() FROM PUBLIC;

CREATE TRIGGER trg_user_roles_assignable
BEFORE INSERT OR UPDATE OF role_code ON user_roles
FOR EACH ROW
EXECUTE FUNCTION sjv_user_roles_assignable();

-- ---------------------------------------------------------------------------
-- audit_logs: append-only hash chain.
-- row_hash = sha256(prev_hash || canonical jsonb text of the row). Writers are
-- serialized by a fixed transaction advisory key, and id is drawn under that
-- lock, so id order is chain order. READ COMMITTED is required: a snapshot
-- taken before the lock would miss the previous writer and fork the chain.
-- ---------------------------------------------------------------------------
CREATE FUNCTION sjv_audit_logs_chain()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    previous bytea;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'audit_logs insert requires READ COMMITTED isolation'
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(83422028);
    NEW.id := nextval(pg_get_serial_sequence('public.audit_logs', 'id'));
    NEW.occurred_at := clock_timestamp();
    SELECT logs.row_hash INTO previous
    FROM audit_logs AS logs
    ORDER BY logs.id DESC
    LIMIT 1;
    IF previous IS NULL THEN
        previous := decode(repeat('00', 32), 'hex');
    END IF;
    NEW.prev_hash := previous;
    NEW.row_hash := sha256(previous || convert_to(sjv_audit_logs_canonical(NEW)::text, 'UTF8'));
    RETURN NEW;
END;
$$;

-- Same canonical form for the trigger and for chain verification.
CREATE FUNCTION sjv_audit_logs_canonical(entry audit_logs)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public
AS $$
    SELECT jsonb_build_object(
        'id', entry.id,
        'occurred_at', to_char(entry.occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'actor_kind', entry.actor_kind,
        'actor_id', entry.actor_id,
        'action', entry.action,
        'entity_type', entry.entity_type,
        'entity_id', entry.entity_id,
        'before', entry.before,
        'after', entry.after,
        'reason', entry.reason,
        'ip', entry.ip::text,
        'request_id', entry.request_id
    );
$$;

CREATE FUNCTION sjv_audit_logs_protect()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only';
END;
$$;

ALTER FUNCTION sjv_audit_logs_chain() OWNER TO sjv_owner;
ALTER FUNCTION sjv_audit_logs_canonical(audit_logs) OWNER TO sjv_owner;
ALTER FUNCTION sjv_audit_logs_protect() OWNER TO sjv_owner;
REVOKE ALL ON FUNCTION sjv_audit_logs_chain() FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_audit_logs_canonical(audit_logs) FROM PUBLIC;
REVOKE ALL ON FUNCTION sjv_audit_logs_protect() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sjv_audit_logs_canonical(audit_logs) TO sjv_readonly, sjv_maintenance;

CREATE TRIGGER trg_audit_logs_chain
BEFORE INSERT ON audit_logs
FOR EACH ROW
EXECUTE FUNCTION sjv_audit_logs_chain();

CREATE TRIGGER trg_audit_logs_protect
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW
EXECUTE FUNCTION sjv_audit_logs_protect();

CREATE TRIGGER trg_audit_logs_protect_truncate
BEFORE TRUNCATE ON audit_logs
FOR EACH STATEMENT
EXECUTE FUNCTION sjv_audit_logs_protect();

-- ---------------------------------------------------------------------------
-- Grants. Default privileges already give sjv_readonly SELECT; it is repeated
-- so this file states the full matrix.
-- ---------------------------------------------------------------------------
REVOKE ALL ON TABLE public.roles, public.permissions, public.role_permissions,
    public.user_roles, public.apartment_members, public.audit_logs,
    public.sessions, public.login_attempts, public.zones
    FROM PUBLIC;

GRANT SELECT ON TABLE public.roles, public.permissions, public.role_permissions,
    public.user_roles, public.apartment_members, public.audit_logs,
    public.sessions, public.login_attempts, public.zones
    TO sjv_readonly;

-- Roles and permissions change only through migrations.
GRANT SELECT ON TABLE public.roles, public.permissions, public.role_permissions
    TO sjv_api;

-- Revoking a role is a row delete; the API audits it.
GRANT SELECT, INSERT, DELETE ON TABLE public.user_roles TO sjv_api;

-- Membership rows are never deleted; ending one sets valid_to.
GRANT SELECT, INSERT ON TABLE public.apartment_members TO sjv_api;
GRANT UPDATE (valid_to, ended_by, ended_at) ON TABLE public.apartment_members TO sjv_api;

GRANT SELECT, INSERT ON TABLE public.audit_logs TO sjv_api;
GRANT INSERT ON TABLE public.audit_logs TO sjv_maintenance;

GRANT SELECT, INSERT ON TABLE public.sessions TO sjv_api;
GRANT UPDATE (last_seen_at, revoked_at) ON TABLE public.sessions TO sjv_api;

GRANT SELECT, INSERT ON TABLE public.login_attempts TO sjv_api;

GRANT SELECT, INSERT ON TABLE public.zones TO sjv_api;
GRANT UPDATE (name, deleted_at) ON TABLE public.zones TO sjv_api;

RESET ROLE;
