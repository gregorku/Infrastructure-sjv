#!/usr/bin/env bash
# Offline Dynamic Security contract tests. No Docker, no Mosquitto process.
# shellcheck disable=SC2016

DYNSEC_FIX="${REPO_ROOT}/scripts/lib/tests/fixtures/dynsec"
DYNSEC_VALIDATOR="${REPO_ROOT}/scripts/lib/mosquitto/dynsec_validate.py"
DYNSEC_CHECK="${REPO_ROOT}/scripts/check-mosquitto-dynsec.sh"

dynsec_validate() {
    python3 "${DYNSEC_VALIDATOR}" "$@"
}

dynsec_expect_users=(
    --expect-user admin=sjv-admin
    --expect-user collector=sjv-collector
    --expect-user healthcheck=sjv-healthcheck
)

# Prepares a runtime .env under T_BASE so --expect-from-env can resolve usernames only.
dynsec_prepare_runtime_env() {
    if [[ -z "${T_BASE:-}" || ! -d "${T_BASE}" ]]; then
        T_BASE="${T_RUN_DIR}/base"
        mkdir -m 755 "${T_BASE}"
    fi
    [[ -d "${T_BASE}/stacks" ]] || mkdir -m 755 "${T_BASE}/stacks"
    [[ -d "${T_BASE}/stacks/${STACK_NAME}" ]] || mkdir -m 755 "${T_BASE}/stacks/${STACK_NAME}"
    local env_file="${T_BASE}/stacks/${STACK_NAME}/.env"
    if [[ ! -f "${env_file}" ]]; then
        env_sync_file "${ENV_EXAMPLE_FILE}" "${env_file}"
        fill_fixture_values "${env_file}"
    fi
    # Fixture JSON usernames match .env.example defaults.
    set_env_value "${env_file}" MQTT_ADMIN_USER sjv-admin
    set_env_value "${env_file}" MQTT_COLLECTOR_USER sjv-collector
    set_env_value "${env_file}" MQTT_HEALTHCHECK_USER sjv-healthcheck
}

dynsec_check_from_env() {
    local path="$1"
    dynsec_prepare_runtime_env
    env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash "${DYNSEC_CHECK}" "${path}" --expect-from-env
}

test_dynsec_validator() {
    print_section "Mosquitto Dynamic Security contract"
    local missing before after out secrets

    if ! command -v python3 >/dev/null 2>&1; then
        t_fail "python3 is required for dynsec contract tests. Install the python3 package: apt-get install python3 shellcheck"
        return
    fi

    t_check "dynsec validator exists" test -f "${DYNSEC_VALIDATOR}"
    t_check "dynsec check script exists" test -f "${DYNSEC_CHECK}"
    t_check "valid fixture exists" test -f "${DYNSEC_FIX}/valid.json"

    t_expect_ok "valid configuration passes" \
        dynsec_validate "${DYNSEC_FIX}/valid.json"
    t_expect_ok "valid configuration with ESP device passes" \
        dynsec_validate "${DYNSEC_FIX}/valid_with_esp.json"
    t_expect_ok "valid configuration accepts expected usernames" \
        dynsec_validate "${DYNSEC_FIX}/valid.json" "${dynsec_expect_users[@]}"
    t_expect_ok "original configuration without diagnostic role and account passes" \
        dynsec_validate "${DYNSEC_FIX}/valid.json"
    t_expect_ok "valid configuration with monitor-readonly and sjv-monitor passes" \
        dynsec_validate "${DYNSEC_FIX}/valid_with_monitor.json"
    t_expect_fail "monitor role missing ACL is rejected" "missing ACL" \
        dynsec_validate "${DYNSEC_FIX}/monitor_missing_acl.json"
    t_expect_fail "monitor role extra ACL is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/monitor_extra_acl.json"
    t_expect_fail "monitor role assigned to another client is rejected" "must be assigned only to" \
        dynsec_validate "${DYNSEC_FIX}/monitor_role_other_client.json"
    t_expect_fail "monitor account with an extra role is rejected" "must have exactly role 'monitor-readonly'" \
        dynsec_validate "${DYNSEC_FIX}/monitor_extra_role.json"
    t_expect_fail "monitor account with wrong client ID is rejected" "must use client ID" \
        dynsec_validate "${DYNSEC_FIX}/monitor_wrong_clientid.json"
    t_expect_fail "monitor account without the expected role is rejected" "must have exactly role 'monitor-readonly'" \
        dynsec_validate "${DYNSEC_FIX}/monitor_missing_role.json"
    t_expect_fail "monitor role deny ACL is rejected" "must not contain deny ACL entries" \
        dynsec_validate "${DYNSEC_FIX}/monitor_deny_acl.json"
    t_expect_fail "reserved monitor client with only esp-device is rejected" "must not use role 'esp-device'" \
        dynsec_validate "${DYNSEC_FIX}/monitor_as_esp_device.json"

    missing="${T_RUN_DIR}/dynsec-missing.json"
    t_expect_fail "missing file is rejected" "Missing file" \
        dynsec_validate "${missing}"

    t_expect_fail "empty file is rejected" "Empty file" \
        dynsec_validate "${DYNSEC_FIX}/empty.json"
    t_expect_fail "invalid JSON is rejected" "Invalid JSON" \
        dynsec_validate "${DYNSEC_FIX}/invalid_json.json"
    t_expect_fail "missing defaultACLAccess is rejected" "Missing defaultACLAccess" \
        dynsec_validate "${DYNSEC_FIX}/missing_default_acl.json"
    t_expect_fail "allowed default receive is rejected" "publishClientReceive must be false" \
        dynsec_validate "${DYNSEC_FIX}/default_acl_allow_receive.json"
    t_expect_fail "missing required role is rejected" "Missing required role 'healthcheck'" \
        dynsec_validate "${DYNSEC_FIX}/missing_role_healthcheck.json"
    t_expect_fail "missing operational client is rejected" "No client is assigned role 'collector'" \
        dynsec_validate "${DYNSEC_FIX}/missing_client_collector.json"
    t_expect_fail "duplicate client is rejected" "Duplicate client" \
        dynsec_validate "${DYNSEC_FIX}/duplicate_client.json"
    t_expect_fail "missing role assignment is rejected" "No client is assigned role 'dynsec-admin'" \
        dynsec_validate "${DYNSEC_FIX}/missing_role_assignment.json"
    t_expect_fail "missing role assignment fails expected usernames" "must have exactly role 'dynsec-admin'" \
        dynsec_validate "${DYNSEC_FIX}/missing_role_assignment.json" "${dynsec_expect_users[@]}"
    t_expect_fail "democlient is rejected" "democlient is forbidden" \
        dynsec_validate "${DYNSEC_FIX}/democlient.json"
    t_expect_fail "wide # ACL is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/wide_hash_acl.json"
    t_expect_fail "ESP publish to foreign namespace is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/esp_foreign_publish.json"
    t_expect_fail "ESP subscribe outside ack/config is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/esp_bad_subscribe.json"
    t_expect_fail "collector uplink publish is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/collector_uplink_publish.json"
    t_expect_fail "healthcheck beyond version topic is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/healthcheck_sys_hash.json"
    t_expect_fail "dynsec-admin application access is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/admin_app_topic.json"
    t_expect_fail "extra client role is rejected" "must have exactly role 'collector'" \
        dynsec_validate "${DYNSEC_FIX}/extra_client_role.json"
    t_expect_fail "invalid acltype is rejected" "invalid acltype" \
        dynsec_validate "${DYNSEC_FIX}/invalid_acltype.json"
    t_expect_fail "duplicate ACL is rejected" "duplicate ACL" \
        dynsec_validate "${DYNSEC_FIX}/duplicate_acl.json"
    t_expect_fail "conflicting ACL is rejected" "conflicting ACL" \
        dynsec_validate "${DYNSEC_FIX}/conflict_acl.json"

    print_section "Mosquitto Dynamic Security bypass regressions"
    t_expect_fail "custom role sjv/v1/dev/# is rejected" "is not allowed" \
        dynsec_validate "${DYNSEC_FIX}/custom_role_dev_hash.json"
    t_expect_fail "custom role sjv/v1/dev/+/# is rejected" "is not allowed" \
        dynsec_validate "${DYNSEC_FIX}/custom_role_dev_plus_hash.json"
    t_expect_fail "custom role \$SYS/broker/# is rejected" "is not allowed" \
        dynsec_validate "${DYNSEC_FIX}/custom_role_sys_broker_hash.json"
    t_expect_fail "ESP with foreign secondary role is rejected" "is not allowed" \
        dynsec_validate "${DYNSEC_FIX}/esp_extra_foreign_role.json"
    t_expect_fail "shadow dynsec-admin is rejected" "multiple clients" \
        dynsec_validate "${DYNSEC_FIX}/shadow_admin.json"
    t_expect_fail "shadow collector is rejected" "multiple clients" \
        dynsec_validate "${DYNSEC_FIX}/shadow_collector.json"
    t_expect_fail "shadow healthcheck is rejected" "multiple clients" \
        dynsec_validate "${DYNSEC_FIX}/shadow_healthcheck.json"

    t_expect_fail "shadow admin fails with --expect-user" "multiple clients" \
        dynsec_validate "${DYNSEC_FIX}/shadow_admin.json" "${dynsec_expect_users[@]}"
    t_expect_fail "shadow collector fails with --expect-user" "multiple clients" \
        dynsec_validate "${DYNSEC_FIX}/shadow_collector.json" "${dynsec_expect_users[@]}"
    t_expect_fail "shadow healthcheck fails with --expect-user" "multiple clients" \
        dynsec_validate "${DYNSEC_FIX}/shadow_healthcheck.json" "${dynsec_expect_users[@]}"
    t_expect_fail "custom role bypass fails with --expect-user" "is not allowed" \
        dynsec_validate "${DYNSEC_FIX}/custom_role_dev_hash.json" "${dynsec_expect_users[@]}"
    t_expect_fail "ESP foreign role fails with --expect-user" "is not allowed" \
        dynsec_validate "${DYNSEC_FIX}/esp_extra_foreign_role.json" "${dynsec_expect_users[@]}"

    t_expect_fail "shadow admin fails with --expect-from-env" "Dynamic Security contract check failed" \
        dynsec_check_from_env "${DYNSEC_FIX}/shadow_admin.json"
    t_expect_fail "shadow collector fails with --expect-from-env" "Dynamic Security contract check failed" \
        dynsec_check_from_env "${DYNSEC_FIX}/shadow_collector.json"
    t_expect_fail "custom role bypass fails with --expect-from-env" "Dynamic Security contract check failed" \
        dynsec_check_from_env "${DYNSEC_FIX}/custom_role_dev_hash.json"
    t_expect_ok "valid configuration passes --expect-from-env" \
        dynsec_check_from_env "${DYNSEC_FIX}/valid.json"

    t_run dynsec_check_from_env "${DYNSEC_FIX}/shadow_admin.json"
    out="${T_OUT}"
    mapfile -t secrets < <(sync_secret_values "${T_BASE}/stacks/${STACK_NAME}/.env")
    t_check "--expect-from-env failure output contains no runtime secrets" \
        t_no_secret_in "${out}" "${secrets[@]}"
    t_check "--expect-from-env failure output does not print password field values" \
        t_not_contains "${out}" "do-not-print-me"

    t_expect_fail "ESP with non-esp-device role is rejected" "exactly role 'esp-device'" \
        dynsec_validate "${DYNSEC_FIX}/esp_wrong_role.json"
    t_expect_fail "client without roles is rejected" "has no roles" \
        dynsec_validate "${DYNSEC_FIX}/client_no_role.json"
    t_expect_fail "plaintext password field is rejected" "plaintext password field" \
        dynsec_validate "${DYNSEC_FIX}/plaintext_password_field.json"
    t_run dynsec_validate "${DYNSEC_FIX}/plaintext_password_field.json"
    t_check "plaintext password value is never printed" \
        t_not_contains "${T_OUT}" "do-not-print-me"
    t_expect_fail "extra ACL on required role is rejected" "unexpected ACL" \
        dynsec_validate "${DYNSEC_FIX}/required_role_extra_acl.json"
    t_expect_fail "duplicate ACL regression is rejected" "duplicate ACL" \
        dynsec_validate "${DYNSEC_FIX}/duplicate_acl.json"

    print_section "Mosquitto Dynamic Security duplicate JSON keys"
    local dup_canary="SECRET-CANARY-HASH-do-not-print"
    t_expect_fail "duplicate client roles key is rejected" "Duplicate JSON object key 'roles'" \
        dynsec_validate "${DYNSEC_FIX}/dup_key_client_roles.json"
    t_expect_fail "duplicate client roles key fails with --expect-user" "Duplicate JSON object key 'roles'" \
        dynsec_validate "${DYNSEC_FIX}/dup_key_client_roles.json" "${dynsec_expect_users[@]}"
    t_expect_fail "duplicate client roles key fails with --expect-from-env" "Dynamic Security contract check failed" \
        dynsec_check_from_env "${DYNSEC_FIX}/dup_key_client_roles.json"
    t_expect_fail "duplicate defaultACLAccess key is rejected" "Duplicate JSON object key 'defaultACLAccess'" \
        dynsec_validate "${DYNSEC_FIX}/dup_key_default_acl.json"
    t_expect_fail "duplicate defaultACLAccess fails via wrapper" "Dynamic Security contract check failed" \
        bash "${DYNSEC_CHECK}" "${DYNSEC_FIX}/dup_key_default_acl.json"
    t_expect_fail "duplicate role acls key is rejected" "Duplicate JSON object key 'acls'" \
        dynsec_validate "${DYNSEC_FIX}/dup_key_role_acls.json"
    t_expect_fail "duplicate role acls fails via wrapper" "Dynamic Security contract check failed" \
        bash "${DYNSEC_CHECK}" "${DYNSEC_FIX}/dup_key_role_acls.json"
    t_expect_fail "nested duplicate key is rejected" "Duplicate JSON object key 'x'" \
        dynsec_validate "${DYNSEC_FIX}/dup_key_nested_note.json"
    t_expect_fail "top-level duplicate key is rejected" "Duplicate JSON object key 'groups'" \
        dynsec_validate "${DYNSEC_FIX}/dup_key_top_level.json"
    t_expect_ok "valid JSON without duplicate keys still passes" \
        dynsec_validate "${DYNSEC_FIX}/valid.json"

    t_run dynsec_validate "${DYNSEC_FIX}/dup_key_client_roles.json"
    t_check "duplicate-key error output omits canary secret" \
        t_not_contains "${T_OUT}" "${dup_canary}"
    t_run bash "${DYNSEC_CHECK}" "${DYNSEC_FIX}/dup_key_client_roles.json"
    t_check "wrapper duplicate-key error output omits canary secret" \
        t_not_contains "${T_OUT}" "${dup_canary}"

    before="$(stat -c '%i %s %Y' "${DYNSEC_FIX}/valid.json")"
    dynsec_validate "${DYNSEC_FIX}/valid.json" >/dev/null
    after="$(stat -c '%i %s %Y' "${DYNSEC_FIX}/valid.json")"
    t_check "validator leaves the JSON file unchanged" test "${before}" = "${after}"

    t_expect_ok "check-mosquitto-dynsec.sh wraps the validator" \
        bash "${DYNSEC_CHECK}" "${DYNSEC_FIX}/valid.json"
    t_expect_fail "check-mosquitto-dynsec.sh reports failures" "Dynamic Security contract check failed" \
        bash "${DYNSEC_CHECK}" "${DYNSEC_FIX}/democlient.json"

    t_check "fixtures contain no real PEM or plaintext set_ passwords" \
        bash -c '! grep -RInE "BEGIN (RSA |EC )?PRIVATE KEY|set_mqtt_" "$1"' _ "${DYNSEC_FIX}"
}

run_dynsec_tests() {
    print_header "Mosquitto Dynamic Security"
    test_dynsec_validator
}
