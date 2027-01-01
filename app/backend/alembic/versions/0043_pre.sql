-- 0043: prerequisites. Role creation stays in 0042. This script does not
-- change PUBLIC privileges, ownership or default ACLs.
-- Unexpected role membership is fail-closed. This script does not REVOKE
-- membership; 0042 already required the approved empty membership set.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_decode_d5') THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 is missing; apply 0042 first'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_roles
         WHERE rolname = 'sjv_decode_d5'
           AND rolcanlogin
           AND NOT rolsuper
           AND NOT rolcreatedb
           AND NOT rolcreaterole
           AND NOT rolinherit
           AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 attributes are not the approved set'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_auth_members AS membership
          JOIN pg_roles AS member ON member.oid = membership.member
         WHERE member.rolname = 'sjv_decode_d5'
    ) THEN
        RAISE EXCEPTION
            '0043: sjv_decode_d5 is a member of another role'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_auth_members AS membership
          JOIN pg_roles AS granted ON granted.oid = membership.roleid
         WHERE granted.rolname = 'sjv_decode_d5'
    ) THEN
        RAISE EXCEPTION
            '0043: another role is a member of sjv_decode_d5'
            USING ERRCODE = 'check_violation';
    END IF;
    IF to_regprocedure('public.sjv_meter_aes_key_for_raw_telegram(bigint, date)') IS NULL THEN
        RAISE EXCEPTION
            '0043: public.sjv_meter_aes_key_for_raw_telegram(bigint, date) is missing'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_proc
         WHERE oid = 'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)'::regprocedure
           AND prosecdef
           AND proowner = 'sjv_owner'::regrole
    ) THEN
        RAISE EXCEPTION
            '0043: general AES lookup is not the approved SECURITY DEFINER function'
            USING ERRCODE = 'check_violation';
    END IF;
END
$$;
