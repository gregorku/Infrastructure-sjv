#!/usr/bin/env bash
# Runs the offline test suite. Needs no containers, network or root, and
# writes only to .test-tmp inside this checkout (removed afterwards).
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

T_RUN_DIR=""

cleanup_run_dir() {
    if [[ -n "${T_RUN_DIR}" && "${T_RUN_DIR}" == "${TEST_TMP_ROOT}"/run.* && ! -L "${T_RUN_DIR}" ]]; then
        rm -rf -- "${T_RUN_DIR}"
    fi
    rmdir -- "${TEST_TMP_ROOT}" 2>/dev/null || true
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

# Backend unit tests use the first executable interpreter in this order:
# app/backend/.venv, repository .venv, then system python3.
select_backend_python() {
    local candidate
    for candidate in \
        "${REPO_ROOT}/app/backend/.venv/bin/python" \
        "${REPO_ROOT}/.venv/bin/python"
    do
        if [[ -x "${candidate}" ]]; then
            printf '%s\n' "${candidate}"
            return 0
        fi
    done
    printf '%s\n' "python3"
}

run_meter_key_tests() {
    print_header "Meter key encryption"
    local python
    python="$(select_backend_python)"
    if [[ "${python}" == "python3" ]] && ! command -v python3 >/dev/null 2>&1; then
        t_fail "python3 is required for the meter key tests. Install the python3 package: apt-get install python3 shellcheck"
        return
    fi
    # cryptography comes from app/backend/uv.lock.
    if ! "${python}" -c 'import cryptography' >/dev/null 2>&1; then
        t_fail "meter key tests need cryptography from app/backend/uv.lock. Selected interpreter: ${python}. Install with: uv sync --frozen --project ${REPO_ROOT}/app/backend. No container was started."
        return
    fi
    t_expect_ok "meter key encryption tests" \
        env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${REPO_ROOT}/app/backend" \
        "${python}" "${REPO_ROOT}/app/backend/tests/test_meter_keys.py"
}

run_recovery_unit_tests() {
    print_header "TX1 recovery unit tests"
    local python
    python="$(select_backend_python)"
    if [[ "${python}" == "python3" ]] && ! command -v python3 >/dev/null 2>&1; then
        t_fail "python3 is required for the recovery unit tests. Install the python3 package: apt-get install python3 shellcheck"
        return
    fi
    # psycopg comes from app/backend/uv.lock (runtime dependency of sjv_ingest.recovery).
    if ! "${python}" -c 'import psycopg' >/dev/null 2>&1; then
        t_fail "recovery unit tests need psycopg from app/backend/uv.lock. Selected interpreter: ${python}. Install with: uv sync --frozen --project ${REPO_ROOT}/app/backend. No container was started."
        return
    fi
    t_expect_ok "TX1 recovery unit tests" \
        env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${REPO_ROOT}/app/backend" \
        "${python}" "${REPO_ROOT}/app/backend/tests/test_recovery.py"
}

run_ack_sweep_unit_tests() {
    print_header "ACK sweep unit tests"
    local python
    python="$(select_backend_python)"
    if [[ "${python}" == "python3" ]] && ! command -v python3 >/dev/null 2>&1; then
        t_fail "python3 is required for the ACK sweep unit tests. Install the python3 package: apt-get install python3 shellcheck"
        return
    fi
    if ! "${python}" -c 'import psycopg' >/dev/null 2>&1; then
        t_fail "ACK sweep unit tests need psycopg from app/backend/uv.lock. Selected interpreter: ${python}. Install with: uv sync --frozen --project ${REPO_ROOT}/app/backend. No container was started."
        return
    fi
    t_expect_ok "ACK sweep unit tests" \
        env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="${REPO_ROOT}/app/backend" \
        "${python}" "${REPO_ROOT}/app/backend/tests/test_ack_sweep.py"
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
    run_env_lib_tests
    run_script_tests
    run_infra_tests
    run_dynsec_tests
    run_dynsec_bootstrap_tests
    run_backup_tests
    run_backup_local_tests
    run_ingest_contract_tests
    run_recovery_unit_tests
    run_ack_sweep_unit_tests
    run_meter_key_tests
    run_shellcheck_step

    print_footer "No container, network, ZFS or host configuration was touched."
    t_summary
}

case "${1:---static}" in
    --static) main ;;
    --help)
        printf '%s\n' "Usage: ./scripts/test.sh [--static]" \
            "Runs syntax, static, environment-library, script, dynsec-contract, dynsec-bootstrap, ingest-contract, recovery, ACK sweep and meter-key tests offline." \
            "A complete run on Debian 13 needs the python3 and shellcheck packages: apt-get install python3 shellcheck." \
            "Optional host .venv for cryptography/psycopg unit tests: uv sync --frozen --project app/backend." \
            "Those host tools are for tests only; they are not installed into production containers."
        ;;
    *) fail "Unknown option: $1" ;;
esac
