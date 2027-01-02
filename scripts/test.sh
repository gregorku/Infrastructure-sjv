#!/usr/bin/env bash
# Runs the repository test suite. Recovery, ACK sweep, meter-key,
# registry, decode and D5 unit tests build a temporary Dockerfile.test image from uv.lock.
# Other steps write only to .test-tmp inside this checkout (removed afterwards).
set -Eeuo pipefail
shopt -s inherit_errexit
unset SJV_TEST_BASE_DIR
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/env/env.sh
source "${SCRIPT_DIR}/lib/env/env.sh"
# shellcheck source=scripts/lib/tests/assert.sh
source "${SCRIPT_DIR}/lib/tests/assert.sh"
# shellcheck source=scripts/lib/tests/test-static.sh
source "${SCRIPT_DIR}/lib/tests/test-static.sh"
# shellcheck source=scripts/lib/tests/test-env-lib.sh
source "${SCRIPT_DIR}/lib/tests/test-env-lib.sh"
# shellcheck source=scripts/lib/tests/test-scripts.sh
source "${SCRIPT_DIR}/lib/tests/test-scripts.sh"
# shellcheck source=scripts/lib/deploy/layout.sh
source "${SCRIPT_DIR}/lib/deploy/layout.sh"
# shellcheck source=scripts/lib/deploy/docker.sh
source "${SCRIPT_DIR}/lib/deploy/docker.sh"
# shellcheck source=scripts/lib/deploy/networks.sh
source "${SCRIPT_DIR}/lib/deploy/networks.sh"
# shellcheck source=scripts/lib/deploy/crowdsec.sh
source "${SCRIPT_DIR}/lib/deploy/crowdsec.sh"
# shellcheck source=scripts/lib/deploy/render.sh
source "${SCRIPT_DIR}/lib/deploy/render.sh"
# shellcheck source=scripts/lib/deploy/logs.sh
source "${SCRIPT_DIR}/lib/deploy/logs.sh"
# shellcheck source=scripts/lib/tests/test-infra.sh
source "${SCRIPT_DIR}/lib/tests/test-infra.sh"
# shellcheck source=scripts/lib/tests/test-backup.sh
source "${SCRIPT_DIR}/lib/tests/test-backup.sh"
# shellcheck source=scripts/lib/tests/test-backup-local.sh
source "${SCRIPT_DIR}/lib/tests/test-backup-local.sh"
# shellcheck source=scripts/lib/tests/test-dynsec.sh
source "${SCRIPT_DIR}/lib/tests/test-dynsec.sh"
# shellcheck source=scripts/lib/tests/test-dynsec-bootstrap.sh
source "${SCRIPT_DIR}/lib/tests/test-dynsec-bootstrap.sh"
# shellcheck source=scripts/lib/tests/test-mqtt-users.sh
source "${SCRIPT_DIR}/lib/tests/test-mqtt-users.sh"
# shellcheck source=scripts/lib/tests/test-provision-password.sh
source "${SCRIPT_DIR}/lib/tests/test-provision-password.sh"
# shellcheck source=scripts/lib/tests/test-decode-d5-password.sh
source "${SCRIPT_DIR}/lib/tests/test-decode-d5-password.sh"
# shellcheck source=scripts/lib/tests/test-decode-d5-url.sh
source "${SCRIPT_DIR}/lib/tests/test-decode-d5-url.sh"
# shellcheck source=scripts/lib/tests/test-decode-d5-uv.sh
source "${SCRIPT_DIR}/lib/tests/test-decode-d5-uv.sh"
# shellcheck source=scripts/lib/tests/test-decode-d5-systemd.sh
source "${SCRIPT_DIR}/lib/tests/test-decode-d5-systemd.sh"
# shellcheck source=scripts/lib/restore/n2.sh
source "${SCRIPT_DIR}/lib/restore/n2.sh"
# shellcheck source=scripts/lib/tests/test-restore-n2.sh
source "${SCRIPT_DIR}/lib/tests/test-restore-n2.sh"
# shellcheck source=scripts/lib/restore/n4.sh
source "${SCRIPT_DIR}/lib/restore/n4.sh"
# shellcheck source=scripts/lib/tests/test-restore-n4.sh
source "${SCRIPT_DIR}/lib/tests/test-restore-n4.sh"

T_RUN_DIR=""
BACKEND_UNIT_TEST="${REPO_ROOT}/app/backend/tests/isolated-backend-unit-test.sh"
BACKEND_UNIT_STATE=""
BACKEND_UNIT_READY=0
BACKEND_UNIT_PREPARE_RC=""
# isolated-backend-unit-test.sh prepare: 0 ready, 2 local Docker unavailable.
BACKEND_UNIT_DOCKER_UNAVAILABLE=2

cleanup_backend_unit_image() {
    if [[ -n "${BACKEND_UNIT_STATE}" && -d "${BACKEND_UNIT_STATE}" && ! -L "${BACKEND_UNIT_STATE}" ]]; then
        bash "${BACKEND_UNIT_TEST}" cleanup "${BACKEND_UNIT_STATE}" || return 1
        BACKEND_UNIT_READY=0
    fi
    return 0
}

cleanup_run_dir() {
    local orig_rc=$?
    local cleanup_rc=0

    if ! cleanup_backend_unit_image; then
        cleanup_rc=1
        error "temporary backend unit-test Docker cleanup failed; state files were kept for retry"
    elif [[ -n "${T_RUN_DIR}" && "${T_RUN_DIR}" == "${TEST_TMP_ROOT}"/run.* && ! -L "${T_RUN_DIR}" ]]; then
        rm -rf -- "${T_RUN_DIR}"
        rmdir -- "${TEST_TMP_ROOT}" 2>/dev/null || true
    fi

    if (( orig_rc != 0 )); then
        exit "${orig_rc}"
    fi
    if (( cleanup_rc != 0 )); then
        exit 1
    fi
    exit 0
}

prepare_backend_unit_image() {
    local rc=0
    if [[ "${BACKEND_UNIT_READY}" -eq 1 ]]; then
        return 0
    fi
    if [[ -n "${BACKEND_UNIT_PREPARE_RC}" ]]; then
        return "${BACKEND_UNIT_PREPARE_RC}"
    fi
    if [[ ! -x "${BACKEND_UNIT_TEST}" ]]; then
        BACKEND_UNIT_PREPARE_RC=1
        return 1
    fi
    if [[ -z "${BACKEND_UNIT_STATE}" ]]; then
        BACKEND_UNIT_STATE="${T_RUN_DIR}/backend-unit"
        mkdir -m 700 "${BACKEND_UNIT_STATE}"
    fi
    bash "${BACKEND_UNIT_TEST}" prepare "${BACKEND_UNIT_STATE}" || rc=$?
    if [[ "${rc}" -eq 0 ]]; then
        BACKEND_UNIT_READY=1
        BACKEND_UNIT_PREPARE_RC=0
        return 0
    fi
    if [[ "${rc}" -eq "${BACKEND_UNIT_DOCKER_UNAVAILABLE}" ]]; then
        BACKEND_UNIT_PREPARE_RC="${BACKEND_UNIT_DOCKER_UNAVAILABLE}"
        return "${BACKEND_UNIT_DOCKER_UNAVAILABLE}"
    fi
    BACKEND_UNIT_PREPARE_RC=1
    return 1
}

run_ingest_contract_tests() {
    print_header "Ingest contract"
    if ! command -v python3 >/dev/null 2>&1; then
        t_fail "python3 is required for the ingest contract tests. Install the python3 package: apt-get install python3 shellcheck"
        return
    fi
    # The project has no pytest. unittest is the standard library and the
    # ingest contract tests do not open a database or a container.
    t_expect_ok "ingest contract unit tests" \
        env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${REPO_ROOT}/app/backend" \
        python3 "${REPO_ROOT}/app/backend/tests/test_ingest_contract.py"
}

# Recovery, ACK sweep, meter-key and registry unit tests need psycopg or
# cryptography from app/backend/uv.lock. They run in a temporary
# Dockerfile.test container. Host python3 is not used for those imports.
run_backend_unit_suite() {
    local header="$1" name="$2" suite="$3" prepare_rc=0
    print_header "${header}"
    prepare_backend_unit_image || prepare_rc=$?
    if [[ "${prepare_rc}" -eq "${BACKEND_UNIT_DOCKER_UNAVAILABLE}" ]]; then
        t_skip "${name} skipped: local Docker CLI or daemon is not available. Nothing was run."
        return
    fi
    if [[ "${prepare_rc}" -ne 0 ]]; then
        t_fail "${name} needs a temporary Dockerfile.test image built from app/backend/uv.lock. Host Python packages are not installed."
        return
    fi
    t_expect_ok "${name}" \
        bash "${BACKEND_UNIT_TEST}" run "${BACKEND_UNIT_STATE}" "${suite}"
}

run_meter_key_tests() {
    run_backend_unit_suite "Meter key encryption" "meter key encryption tests" "meter-keys"
}

run_registry_unit_tests() {
    run_backend_unit_suite "Meter registry unit tests" "meter registry unit tests" "registry"
}

run_decode_interface_tests() {
    run_backend_unit_suite "Decode interface unit tests" "decode interface unit tests" "decode"
}

run_decode_d5_unit_tests() {
    run_backend_unit_suite "Decode D5 unit tests" "decode D5 unit tests" "decode-d5"
}

run_recovery_unit_tests() {
    run_backend_unit_suite "TX1 recovery unit tests" "TX1 recovery unit tests" "recovery"
}

run_ack_sweep_unit_tests() {
    run_backend_unit_suite "ACK sweep unit tests" "ACK sweep unit tests" "ack-sweep"
}

run_shellcheck_step() {
    print_header "ShellCheck"
    local rc=0
    "${SCRIPT_DIR}/shellcheck.sh" || rc=$?
    case "${rc}" in
        0) t_pass "shellcheck: no findings" ;;
        3) t_skip "shellcheck is not installed. Install the shellcheck package: apt-get install python3 shellcheck. Nothing was checked." ;;
        *) t_fail "shellcheck reported findings" ;;
    esac
}

main() {
    umask 077
    [[ ! -L "${TEST_TMP_ROOT}" ]] || fail "${TEST_TMP_ROOT} is a symlink."
    if [[ ! -d "${TEST_TMP_ROOT}" ]]; then
        mkdir -m 700 "${TEST_TMP_ROOT}"
    fi
    T_RUN_DIR="$(mktemp -d "${TEST_TMP_ROOT}/run.XXXXXX")"
    trap cleanup_run_dir EXIT
    mkdir -m 700 "${T_RUN_DIR}/tmp"
    export TMPDIR="${T_RUN_DIR}/tmp"

    run_static_tests
    run_restore_n2_tests
    run_restore_n4_tests
    run_env_lib_tests
    run_script_tests
    run_infra_tests
    run_dynsec_tests
    run_dynsec_bootstrap_tests
    run_mqtt_users_tests
    run_provision_password_tests
    run_decode_d5_password_tests
    run_decode_d5_url_tests
    run_decode_d5_uv_tests
    run_decode_d5_systemd_tests
    run_backup_tests
    run_backup_local_tests
    run_ingest_contract_tests
    run_recovery_unit_tests
    run_ack_sweep_unit_tests
    run_meter_key_tests
    run_registry_unit_tests
    run_decode_interface_tests
    run_decode_d5_unit_tests
    local backend_unit_cleanup_ok=1
    if ! cleanup_backend_unit_image; then
        backend_unit_cleanup_ok=0
        t_fail "temporary backend unit-test Docker cleanup failed; state files were kept for retry"
    fi
    run_shellcheck_step

    if [[ "${backend_unit_cleanup_ok}" -eq 1 ]]; then
        print_footer "Temporary backend unit-test containers and image were removed. Production containers, databases and /docker-data were not touched."
    else
        print_footer "Temporary backend unit-test Docker cleanup was not confirmed. Temporary Docker objects from this run may remain. Production containers, databases and /docker-data were not touched."
    fi
    t_summary
}

case "${1:---static}" in
    --static) main ;;
    --help)
        printf '%s\n' "Usage: ./scripts/test.sh [--static]" \
            "Runs syntax, static, environment-library, script, dynsec-contract, dynsec-bootstrap, ingest-contract, recovery, ACK sweep, meter-key, registry, decode-interface and D5 unit tests." \
            "A complete run on Debian 13 needs the python3 and shellcheck packages: apt-get install python3 shellcheck." \
            "Recovery, ACK sweep, meter-key, registry, decode-interface and D5 unit tests need a local Docker daemon. They build a temporary image from app/backend/Dockerfile.test and uv.lock." \
            "That build may pull the pinned Python and uv images and locked wheels. Host uv and host Python packages are not installed." \
            "Those test images are removed afterwards. They are not installed into production containers."
        ;;
    *) fail "Unknown option: $1" ;;
esac
