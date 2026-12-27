#!/usr/bin/env bash
# Offline checks for scripts/set-provision-password.sh.
# Docker is stubbed. No database and no live container are used.
# shellcheck disable=SC2016

PROVISION_PASSWORD_SH="${REPO_ROOT}/scripts/set-provision-password.sh"
PROVISION_DOCKER_LOG=""
PROVISION_DOCKER_STDIN=""
PROVISION_DOCKER_RC=0

provision_password_restore_docker() {
    unset -f docker || true
    PROVISION_DOCKER_LOG=""
    PROVISION_DOCKER_STDIN=""
    PROVISION_DOCKER_RC=0
}

# Records argv and, for docker exec, the forwarded stdin. Never prints stdin.
# shellcheck disable=SC2317,SC2329 # docker_postgres_* invokes this stub by name
provision_password_stub_docker() {
    docker() {
        printf '%s\n' "$*" >> "${PROVISION_DOCKER_LOG}"
        case "$1" in
            inspect)
                printf '%s\n' true
                ;;
            exec)
                cat > "${PROVISION_DOCKER_STDIN}"
                return "${PROVISION_DOCKER_RC}"
                ;;
            *)
                return 1
                ;;
        esac
    }
}

provision_password_run_helper() {
    local first="$1" second="$2"
    printf '%s\n%s\n' "${first}" "${second}" | docker_postgres_set_provision_password
}

test_provision_password() {
    print_section "Provision role password"
    local secret="fixture-provision-password-not-logged"
    local other="fixture-provision-password-mismatch"
    local saved_user="${RUNTIME_ENV[PG_BOOTSTRAP_USER]-}"
    local saved_db="${RUNTIME_ENV[PG_DB]-}"
    local argv_text="" rc=0

    t_check "set-provision-password.sh exists and is executable" test -x "${PROVISION_PASSWORD_SH}"

    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${PROVISION_PASSWORD_SH}" --help
    t_check "set-provision-password.sh --help exits 0" test "${T_RC}" -eq 0
    t_check "set-provision-password.sh --help names the fixed role" \
        t_contains "${T_OUT}" "sjv_provision"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${PROVISION_PASSWORD_SH}" --help extra
    t_check "--help with another argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"--help takes no additional arguments"* ]]' _ "${T_RC}" "${T_OUT}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${PROVISION_PASSWORD_SH}" -h extra
    t_check "-h with another argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"--help takes no additional arguments"* ]]' _ "${T_RC}" "${T_OUT}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${PROVISION_PASSWORD_SH}" sjv_provision
    t_check "a role argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"accepts no arguments"* ]]' _ "${T_RC}" "${T_OUT}"

    RUNTIME_ENV[PG_BOOTSTRAP_USER]="sjv_bootstrap"
    RUNTIME_ENV[PG_DB]="sjv"
    PROVISION_DOCKER_LOG="${T_RUN_DIR}/provision-password-argv.log"
    PROVISION_DOCKER_STDIN="${T_RUN_DIR}/provision-password-stdin.txt"
    : > "${PROVISION_DOCKER_LOG}"
    : > "${PROVISION_DOCKER_STDIN}"
    provision_password_stub_docker

    t_expect_ok "matching stdin lines are accepted by the password helper" \
        provision_password_run_helper "${secret}" "${secret}"
    printf '%s\n%s\n' "${secret}" "${secret}" > "${T_RUN_DIR}/provision-password-expected.txt"
    argv_text="$(cat "${PROVISION_DOCKER_LOG}")"
    t_check "helper forwards exactly two password lines on docker exec stdin" \
        cmp -s "${T_RUN_DIR}/provision-password-expected.txt" "${PROVISION_DOCKER_STDIN}"
    t_check "docker exec argv names the fixed container, database, bootstrap user and role" \
        bash -c '[[ "$1" == *"inspect -f {{.State.Running}} sjv-postgresql"* ]] && [[ "$1" == *"exec -i -u postgres"* ]] && [[ "$1" == *"sjv-postgresql psql -d sjv -U sjv_bootstrap"* ]] && [[ "$1" == *"$2"* ]]' _ "${argv_text}" '\password sjv_provision'
    t_check "docker argv does not contain the provision password" \
        bash -c '! grep -Fq -- "$2" "$1" && ! grep -q "PGPASSWORD" "$1"' _ "${PROVISION_DOCKER_LOG}" "${secret}"
    t_check "docker exec does not allocate a TTY" \
        bash -c '! grep -Eq -- "(^|[[:space:]])-t([[:space:]]|$)|(^|[[:space:]])-it([[:space:]]|$)|(^|[[:space:]])-ti([[:space:]]|$)" "$1"' _ "${PROVISION_DOCKER_LOG}"

    : > "${PROVISION_DOCKER_LOG}"
    : > "${PROVISION_DOCKER_STDIN}"
    t_expect_fail "mismatched stdin lines are refused" "Provision password confirmation failed." \
        provision_password_run_helper "${secret}" "${other}"
    t_check "a refused confirmation does not start docker exec" \
        bash -c '! grep -q "^exec " "$1"' _ "${PROVISION_DOCKER_LOG}"
    t_check "a refused confirmation leaves no password in docker argv" \
        bash -c '! grep -Fq -- "$2" "$1" && ! grep -Fq -- "$3" "$1"' _ "${PROVISION_DOCKER_LOG}" "${secret}" "${other}"

    : > "${PROVISION_DOCKER_LOG}"
    : > "${PROVISION_DOCKER_STDIN}"
    PROVISION_DOCKER_RC=1
    set +e
    provision_password_run_helper "${secret}" "${secret}" >/dev/null 2>&1
    rc=$?
    set -e
    t_check "the password helper preserves the psql exit status" test "${rc}" -eq 1
    t_check "a failed psql run still forwards exactly two password lines on stdin" \
        cmp -s "${T_RUN_DIR}/provision-password-expected.txt" "${PROVISION_DOCKER_STDIN}"
    t_check "a failed psql run still keeps the password out of docker argv" \
        bash -c '! grep -Fq -- "$2" "$1"' _ "${PROVISION_DOCKER_LOG}" "${secret}"
    t_check "a failed psql run still allocates no TTY" \
        bash -c '! grep -Eq -- "(^|[[:space:]])-t([[:space:]]|$)|(^|[[:space:]])-it([[:space:]]|$)|(^|[[:space:]])-ti([[:space:]]|$)" "$1"' _ "${PROVISION_DOCKER_LOG}"
    PROVISION_DOCKER_RC=0

    t_expect_fail "the password helper refuses a role argument" "accepts no arguments." \
        docker_postgres_set_provision_password sjv_other
    t_expect_fail "the role-state helper refuses extra arguments" "accepts no arguments." \
        docker_postgres_provision_role_state sjv-postgresql

    if [[ -n "${saved_user}" ]]; then
        RUNTIME_ENV[PG_BOOTSTRAP_USER]="${saved_user}"
    else
        unset 'RUNTIME_ENV[PG_BOOTSTRAP_USER]'
    fi
    if [[ -n "${saved_db}" ]]; then
        RUNTIME_ENV[PG_DB]="${saved_db}"
    else
        unset 'RUNTIME_ENV[PG_DB]'
    fi
    provision_password_restore_docker
}

run_provision_password_tests() {
    print_header "Provision role password"
    test_provision_password
}
