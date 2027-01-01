#!/usr/bin/env bash
# Offline checks for scripts/set-decode-d5-password.sh.
# Docker is stubbed. No database and no live container are used.
# shellcheck disable=SC2016

DECODE_D5_PASSWORD_SH="${REPO_ROOT}/scripts/set-decode-d5-password.sh"
DECODE_D5_DOCKER_LOG=""
DECODE_D5_DOCKER_STDIN=""
DECODE_D5_DOCKER_RC=0
DECODE_D5_ROLE_STATE="unset"
DECODE_D5_ROLE_STATE_RC=0

decode_d5_password_restore_docker() {
    unset -f docker || true
    DECODE_D5_DOCKER_LOG=""
    DECODE_D5_DOCKER_STDIN=""
    DECODE_D5_DOCKER_RC=0
    DECODE_D5_ROLE_STATE="unset"
    DECODE_D5_ROLE_STATE_RC=0
}

# Records argv and, for password docker exec, the forwarded stdin. Never prints stdin.
# shellcheck disable=SC2317,SC2329 # docker_postgres_* invokes this stub by name
decode_d5_password_stub_docker() {
    docker() {
        printf '%s\n' "$*" >> "${DECODE_D5_DOCKER_LOG}"
        case "$1" in
            inspect)
                printf '%s\n' true
                ;;
            exec)
                if [[ "$*" == *'\password sjv_decode_d5'* ]]; then
                    cat > "${DECODE_D5_DOCKER_STDIN}"
                    return "${DECODE_D5_DOCKER_RC}"
                fi
                if [[ "${DECODE_D5_ROLE_STATE_RC}" -ne 0 ]]; then
                    return "${DECODE_D5_ROLE_STATE_RC}"
                fi
                printf '%s\n' "${DECODE_D5_ROLE_STATE}"
                ;;
            *)
                return 1
                ;;
        esac
    }
}

decode_d5_password_run_helper() {
    local first="$1" second="$2"
    printf '%s\n%s\n' "${first}" "${second}" | docker_postgres_set_decode_d5_password
}

test_decode_d5_password() {
    print_section "Decode D5 role password"
    local secret="fixture-decode-d5-password-not-logged"
    local other="fixture-decode-d5-password-mismatch"
    local saved_user="${RUNTIME_ENV[PG_BOOTSTRAP_USER]-}"
    local saved_db="${RUNTIME_ENV[PG_DB]-}"
    local argv_text="" rc=0 state=""
    local test_base="${T_RUN_DIR}/decode-d5-password-base"
    local test_mode_base="${T_RUN_DIR}/base"

    t_check "set-decode-d5-password.sh exists and is executable" test -x "${DECODE_D5_PASSWORD_SH}"

    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_PASSWORD_SH}" --help
    t_check "set-decode-d5-password.sh --help exits 0" test "${T_RC}" -eq 0
    t_check "set-decode-d5-password.sh --help names the fixed role" \
        t_contains "${T_OUT}" "sjv_decode_d5"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_PASSWORD_SH}" --help extra
    t_check "--help with another argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"--help takes no additional arguments"* ]]' _ "${T_RC}" "${T_OUT}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_PASSWORD_SH}" -h extra
    t_check "-h with another argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"--help takes no additional arguments"* ]]' _ "${T_RC}" "${T_OUT}"
    t_run env -u SJV_TEST_BASE_DIR NO_COLOR=1 "${DECODE_D5_PASSWORD_SH}" sjv_decode_d5
    t_check "a role argument is refused" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"accepts no arguments"* ]]' _ "${T_RC}" "${T_OUT}"
    t_check "a refused role argument does not print a password" \
        t_no_secret_in "${T_OUT}" "${secret}"

    mkdir -m 700 "${test_base}"
    t_check "the dedicated D5 password test directory is private" \
        bash -c '[[ -d "$1" && ! -L "$1" && "$(stat -c %a "$1")" == 700 ]]' _ "${test_base}"
    if [[ ! -d "${test_mode_base}" ]]; then
        mkdir -m 700 "${test_mode_base}"
    fi
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_mode_base}" "${DECODE_D5_PASSWORD_SH}"
    t_check "test mode cannot set the sjv_decode_d5 password" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Test mode cannot set the sjv_decode_d5 password"* ]]' \
        _ "${T_RC}" "${T_OUT}"
    t_check "a refused test-mode run does not print a password" \
        t_no_secret_in "${T_OUT}" "${secret}"

    RUNTIME_ENV[PG_BOOTSTRAP_USER]="sjv_bootstrap"
    RUNTIME_ENV[PG_DB]="sjv"
    DECODE_D5_DOCKER_LOG="${T_RUN_DIR}/decode-d5-password-argv.log"
    DECODE_D5_DOCKER_STDIN="${T_RUN_DIR}/decode-d5-password-stdin.txt"
    : > "${DECODE_D5_DOCKER_LOG}"
    : > "${DECODE_D5_DOCKER_STDIN}"
    decode_d5_password_stub_docker

    for state in missing unready unset set; do
        DECODE_D5_ROLE_STATE="${state}"
        : > "${DECODE_D5_DOCKER_LOG}"
        t_run docker_postgres_decode_d5_role_state
        t_check "role state ${state} is reported" \
            bash -c '(( $1 == 0 )) && [[ "$2" == "$3" ]]' _ "${T_RC}" "${T_OUT}" "${state}"
        argv_text="$(cat "${DECODE_D5_DOCKER_LOG}")"
        t_check "role state ${state} uses the fixed container, database and bootstrap user" \
            bash -c '[[ "$1" == *"inspect -f {{.State.Running}} sjv-postgresql"* ]] && [[ "$1" == *"sjv-postgresql psql -d sjv -U sjv_bootstrap"* ]]' \
            _ "${argv_text}"
        t_check "role state ${state} SQL checks the approved D5 attributes" \
            bash -c '[[ "$1" == *"sjv_decode_d5"* ]] && [[ "$1" == *"rolcanlogin"* ]] && [[ "$1" == *"NOT rolsuper"* ]] && [[ "$1" == *"NOT rolcreatedb"* ]] && [[ "$1" == *"NOT rolcreaterole"* ]] && [[ "$1" == *"NOT rolinherit"* ]] && [[ "$1" == *"NOT rolbypassrls"* ]]' \
            _ "${argv_text}"
        t_check "role state ${state} SQL refuses membership in either direction" \
            bash -c '[[ "$1" == *"member.rolname = '\''sjv_decode_d5'\''"* ]] && [[ "$1" == *"granted.rolname = '\''sjv_decode_d5'\''"* ]]' \
            _ "${argv_text}"
        t_check "role state ${state} does not print a password verifier" \
            bash -c '[[ "$1" != *"rolpassword"* || "$1" == *"rolpassword IS NOT NULL"* ]] && [[ "$2" != *SCRAM* ]]' \
            _ "${argv_text}" "${T_OUT}"
    done

    DECODE_D5_ROLE_STATE="unready"
    t_run docker_postgres_decode_d5_role_state
    t_check "membership or wrong attributes are reported as unready" \
        bash -c '(( $1 == 0 )) && [[ "$2" == unready ]]' _ "${T_RC}" "${T_OUT}"
    DECODE_D5_ROLE_STATE="unexpected"
    t_expect_fail "an unusable role state is refused" "role state is unusable." \
        docker_postgres_decode_d5_role_state
    DECODE_D5_ROLE_STATE="unset"
    DECODE_D5_ROLE_STATE_RC=1
    t_expect_fail "a failed role-state psql run is refused" "Unable to read the sjv_decode_d5 role state." \
        docker_postgres_decode_d5_role_state
    DECODE_D5_ROLE_STATE_RC=0

    t_expect_fail "the role-state helper refuses extra arguments" "accepts no arguments." \
        docker_postgres_decode_d5_role_state sjv-postgresql
    t_expect_fail "the role-state helper refuses a role argument" "accepts no arguments." \
        docker_postgres_decode_d5_role_state sjv_decode_d5
    t_expect_fail "the role-state helper refuses SQL text" "accepts no arguments." \
        docker_postgres_decode_d5_role_state "SELECT 1"

    t_expect_ok "matching stdin lines are accepted by the password helper" \
        decode_d5_password_run_helper "${secret}" "${secret}"
    printf '%s\n%s\n' "${secret}" "${secret}" > "${T_RUN_DIR}/decode-d5-password-expected.txt"
    argv_text="$(cat "${DECODE_D5_DOCKER_LOG}")"
    t_check "helper forwards exactly two password lines on docker exec stdin" \
        cmp -s "${T_RUN_DIR}/decode-d5-password-expected.txt" "${DECODE_D5_DOCKER_STDIN}"
    t_check "docker exec argv names the fixed container, database, bootstrap user and role" \
        bash -c '[[ "$1" == *"inspect -f {{.State.Running}} sjv-postgresql"* ]] && [[ "$1" == *"exec -i -u postgres"* ]] && [[ "$1" == *"sjv-postgresql psql -d sjv -U sjv_bootstrap"* ]] && [[ "$1" == *"$2"* ]]' _ "${argv_text}" '\password sjv_decode_d5'
    t_check "docker argv does not contain the D5 password" \
        bash -c '! grep -Fq -- "$2" "$1" && ! grep -q "PGPASSWORD" "$1"' _ "${DECODE_D5_DOCKER_LOG}" "${secret}"
    t_check "docker exec does not allocate a TTY" \
        bash -c '! grep -Eq -- "(^|[[:space:]])-t([[:space:]]|$)|(^|[[:space:]])-it([[:space:]]|$)|(^|[[:space:]])-ti([[:space:]]|$)" "$1"' _ "${DECODE_D5_DOCKER_LOG}"

    : > "${DECODE_D5_DOCKER_LOG}"
    : > "${DECODE_D5_DOCKER_STDIN}"
    t_expect_fail "mismatched stdin lines are refused" "Decode D5 password confirmation failed." \
        decode_d5_password_run_helper "${secret}" "${other}"
    t_check "a refused confirmation does not start docker exec" \
        bash -c '! grep -q "^exec " "$1"' _ "${DECODE_D5_DOCKER_LOG}"
    t_check "a refused confirmation leaves no password in docker argv" \
        bash -c '! grep -Fq -- "$2" "$1" && ! grep -Fq -- "$3" "$1"' _ "${DECODE_D5_DOCKER_LOG}" "${secret}" "${other}"

    : > "${DECODE_D5_DOCKER_LOG}"
    : > "${DECODE_D5_DOCKER_STDIN}"
    DECODE_D5_DOCKER_RC=1
    set +e
    decode_d5_password_run_helper "${secret}" "${secret}" >/dev/null 2>&1
    rc=$?
    set -e
    t_check "the password helper preserves the psql exit status" test "${rc}" -eq 1
    t_check "a failed psql run still forwards exactly two password lines on stdin" \
        cmp -s "${T_RUN_DIR}/decode-d5-password-expected.txt" "${DECODE_D5_DOCKER_STDIN}"
    t_check "a failed psql run still keeps the password out of docker argv" \
        bash -c '! grep -Fq -- "$2" "$1"' _ "${DECODE_D5_DOCKER_LOG}" "${secret}"
    t_check "a failed psql run still allocates no TTY" \
        bash -c '! grep -Eq -- "(^|[[:space:]])-t([[:space:]]|$)|(^|[[:space:]])-it([[:space:]]|$)|(^|[[:space:]])-ti([[:space:]]|$)" "$1"' _ "${DECODE_D5_DOCKER_LOG}"
    DECODE_D5_DOCKER_RC=0

    t_expect_fail "the password helper refuses a role argument" "accepts no arguments." \
        docker_postgres_set_decode_d5_password sjv_other
    t_expect_fail "the password helper refuses extra arguments" "accepts no arguments." \
        docker_postgres_set_decode_d5_password sjv-postgresql

    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_mode_base}" \
        bash --noprofile --norc -c '
            source "$1/scripts/config.sh"
            source "$1/scripts/lib/logging.sh"
            source "$1/scripts/lib/common.sh"
            source "$1/scripts/lib/env/env.sh"
            source "$1/scripts/lib/deploy/docker.sh"
            docker_postgres_set_decode_d5_password
        ' _ "${REPO_ROOT}"
    t_check "the password helper refuses test mode" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Test mode cannot run docker"* ]]' _ "${T_RC}" "${T_OUT}"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${test_mode_base}" \
        bash --noprofile --norc -c '
            source "$1/scripts/config.sh"
            source "$1/scripts/lib/logging.sh"
            source "$1/scripts/lib/common.sh"
            source "$1/scripts/lib/env/env.sh"
            source "$1/scripts/lib/deploy/docker.sh"
            docker_postgres_decode_d5_role_state
        ' _ "${REPO_ROOT}"
    t_check "the role-state helper refuses test mode" \
        bash -c '(( $1 != 0 )) && [[ "$2" == *"Test mode cannot run docker"* ]]' _ "${T_RC}" "${T_OUT}"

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
    decode_d5_password_restore_docker
}

run_decode_d5_password_tests() {
    print_header "Decode D5 role password"
    test_decode_d5_password
}
