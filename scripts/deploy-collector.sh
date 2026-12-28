#!/usr/bin/env bash
# Builds and starts only the MQTT collector from the synced runtime stack.
# Does not restart PostgreSQL or Mosquitto, change runtime env, or run the
# general stack deploy. Never enable xtrace: Compose interpolation must not
# land in logs.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/env/env.sh
source "${SCRIPT_DIR}/lib/env/env.sh"
# shellcheck source=scripts/lib/deploy/layout.sh
source "${SCRIPT_DIR}/lib/deploy/layout.sh"
# shellcheck source=scripts/lib/deploy/docker.sh
source "${SCRIPT_DIR}/lib/deploy/docker.sh"
log_install_err_trap

[[ "${-}" != *x* ]] || fail "Refusing to run with shell xtrace enabled."

COLLECTOR_REQUIRED=(
    compose.yml
    compose/60-collector.yml
    app/collector/Dockerfile
    app/backend/pyproject.toml
    app/backend/uv.lock
)

# Paths copied from the build context by app/collector/Dockerfile.
# COPY --from lines are image-internal and are not Git sources.
COLLECTOR_DOCKERFILE_FILES=(
    app/backend/pyproject.toml
    app/backend/uv.lock
)
COLLECTOR_SYNC_TREES=(
    app/collector
    app/backend/sjv_ingest
    app/backend/sjv_collector
)

usage() {
    printf '%s\n' \
        "Usage: ./scripts/deploy-collector.sh" \
        "Builds image sjv-collector:local from the synced runtime stack and starts only sjv-collector." \
        "Requires a prior ./scripts/init.sh so /docker-data/stacks/infrastructure-sjv matches Git." \
        "Does not restart PostgreSQL or Mosquitto, change runtime env, or run the general stack deploy." \
        "Test mode refuses Docker operations. Production VPS is refused."
}

case "${1:-}" in
    "")
        [[ $# -eq 0 ]] || fail "This script accepts no arguments."
        ;;
    --help|-h)
        [[ $# -eq 1 ]] || fail "--help takes no additional arguments."
        usage
        exit 0
        ;;
    *)
        fail "Unknown option: $1"
        ;;
esac

collector_require_regular_file() {
    local path="$1" rel="$2"
    [[ ! -L "${path}" ]] || fail "Unexpected symlink: ${rel}."
    [[ -f "${path}" ]] || fail "Required file is missing: ${rel}."
}

# Lists every relative path under root without following symlinks.
collector_list_rel_paths() {
    local root="$1"
    (
        cd -- "${root}" || exit 1
        find . -mindepth 1 -print | sed 's|^\./||' | LC_ALL=C sort
    )
}

collector_compare_regular_file() {
    local git_root="$1" stack_root="$2" rel="$3"
    local git_path="${git_root}/${rel}" stack_path="${stack_root}/${rel}"
    [[ "${rel}" != /* && "${rel}" != *..* ]] || fail "Unsafe collector source path: ${rel}."
    collector_require_regular_file "${git_path}" "${rel}"
    [[ -e "${stack_path}" || -L "${stack_path}" ]] || fail "Runtime file ${rel} is missing."
    collector_require_regular_file "${stack_path}" "${rel}"
    cmp -s "${git_path}" "${stack_path}" \
        || fail "Runtime file ${rel} differs from Git."
}

collector_compare_tree() {
    local git_root="$1" stack_root="$2" rel_dir="$3"
    local git_tree="${git_root}/${rel_dir}" stack_tree="${stack_root}/${rel_dir}"
    local name rel git_path stack_path
    local -A git_seen=()
    local -a git_names=() stack_names=()

    [[ "${rel_dir}" != /* && "${rel_dir}" != *..* ]] || fail "Unsafe collector source path: ${rel_dir}."
    [[ ! -L "${git_tree}" ]] || fail "Unexpected symlink: ${rel_dir}."
    [[ -d "${git_tree}" ]] || fail "Source directory is missing: ${rel_dir}."
    [[ -e "${stack_tree}" || -L "${stack_tree}" ]] || fail "Runtime directory ${rel_dir} is missing."
    [[ ! -L "${stack_tree}" ]] || fail "Unexpected symlink: ${rel_dir}."
    [[ -d "${stack_tree}" ]] || fail "Runtime path ${rel_dir} is not a directory."

    mapfile -t git_names < <(collector_list_rel_paths "${git_tree}")
    mapfile -t stack_names < <(collector_list_rel_paths "${stack_tree}")

    for name in "${git_names[@]}"; do
        [[ -n "${name}" ]] || continue
        rel="${rel_dir}/${name}"
        git_path="${git_tree}/${name}"
        stack_path="${stack_tree}/${name}"
        git_seen["${name}"]=1
        [[ ! -L "${git_path}" ]] || fail "Unexpected symlink: ${rel}."
        if [[ ! -e "${stack_path}" && ! -L "${stack_path}" ]]; then
            fail "Runtime file ${rel} is missing."
        fi
        [[ ! -L "${stack_path}" ]] || fail "Unexpected symlink: ${rel}."
        if [[ -d "${git_path}" ]]; then
            [[ -d "${stack_path}" ]] || fail "Runtime path ${rel} is not a directory."
            continue
        fi
        [[ -f "${git_path}" ]] || fail "Source path ${rel} is not a regular file."
        [[ -f "${stack_path}" ]] || fail "Runtime path ${rel} is not a regular file."
        cmp -s "${git_path}" "${stack_path}" \
            || fail "Runtime file ${rel} differs from Git."
    done

    for name in "${stack_names[@]}"; do
        [[ -n "${name}" ]] || continue
        rel="${rel_dir}/${name}"
        stack_path="${stack_tree}/${name}"
        [[ ! -L "${stack_path}" ]] || fail "Unexpected symlink: ${rel}."
        [[ -n "${git_seen[${name}]+set}" ]] || fail "Runtime file ${rel} is not in Git."
    done
}

# Content comparison of every Git source used by the collector image build.
# roots are the Git checkout and the runtime stack. Differences fail closed
# and report only the relative path.
collector_compare_build_sources() {
    local git_root="$1" stack_root="$2" rel
    [[ -d "${git_root}" && ! -L "${git_root}" ]] || fail "Git checkout is missing."
    [[ -d "${stack_root}" && ! -L "${stack_root}" ]] || fail "Runtime stack directory is missing."
    for rel in "${COLLECTOR_REQUIRED[@]}"; do
        collector_compare_regular_file "${git_root}" "${stack_root}" "${rel}"
    done
    for rel in "${COLLECTOR_DOCKERFILE_FILES[@]}"; do
        collector_compare_regular_file "${git_root}" "${stack_root}" "${rel}"
    done
    for rel in "${COLLECTOR_SYNC_TREES[@]}"; do
        collector_compare_tree "${git_root}" "${stack_root}" "${rel}"
    done
}

collector_check_runtime_stack() {
    assert_layout_paths
    [[ "${STACK_DIR}" == "${STACKS_DIR}/${STACK_NAME}" ]] \
        || fail "STACK_DIR is not the project runtime stack."
    if [[ "${SJV_TEST_MODE}" -eq 0 ]]; then
        case "${STACK_DIR}" in
            "${GIT_DIR}"|"${GIT_DIR}"/*)
                fail "Refusing to build from the Git checkout. Run ./scripts/init.sh first."
                ;;
        esac
        [[ "${STACK_DIR}" == "/docker-data/stacks/infrastructure-sjv" ]] \
            || fail "Collector build context must be /docker-data/stacks/infrastructure-sjv."
    else
        case "${STACK_DIR}" in
            "${GIT_DIR}/app"|"${GIT_DIR}/app"/*|"${GIT_DIR}/compose"|"${GIT_DIR}/compose"/*)
                fail "Refusing to build from the Git checkout. Run ./scripts/init.sh first."
                ;;
        esac
        [[ "${STACK_DIR}" == "${TEST_TMP_ROOT}/"* ]] \
            || fail "Refusing an unexpected runtime stack."
    fi
    [[ -d "${STACK_DIR}" && ! -L "${STACK_DIR}" ]] \
        || fail "Runtime stack directory is missing. Run ./scripts/init.sh first."
    collector_compare_build_sources "${GIT_DIR}" "${STACK_DIR}"
}

print_header "${PROJECT_NAME} collector deploy"
[[ "${SJV_TEST_MODE}" -eq 0 ]] || warn "Test mode: using ${BASE_DIR} instead of ${PRODUCTION_BASE_DIR}."
check_environment
require_mountpoint "${BASE_DIR}"
collector_check_runtime_stack
ok "Runtime collector sources match the checkout."
env_load_runtime
ok "Runtime environment loaded. Secret values are not printed."
# shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
docker_collector_require_test_host

if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
    # Helpers refuse test mode before any Docker command. Do not probe the
    # Docker CLI or daemon here, so test mode never contacts Docker.
    # shellcheck disable=SC2119 # helper accepts no arguments; CLI options are refused above
    docker_build_collector
    fail "Test mode refuses collector Docker operations."
fi

command -v docker >/dev/null 2>&1 || fail "Docker CLI is not available."
docker_engine_available || fail "Docker daemon is not available."
ok "Docker Engine is available."

# shellcheck disable=SC2119 # helper accepts no arguments
docker_collector_assert_compose
ok "Compose collector image and build context match the runtime stack."
# shellcheck disable=SC2119 # helper accepts no arguments
docker_collector_require_dependencies
ok "PostgreSQL and Mosquitto are already running and were not restarted."

# shellcheck disable=SC2119 # helper accepts no arguments
docker_build_collector
ok "Built image sjv-collector:local from ${STACK_DIR}."

# Start only after a successful build. PostgreSQL and Mosquitto stay untouched.
# shellcheck disable=SC2119 # helper accepts no arguments
docker_compose_up_collector

running=""
image=""
attempt=0
while (( attempt < 15 )); do
    # shellcheck disable=SC2119 # helper accepts no arguments
    running="$(docker_collector_running 2>/dev/null || true)"
    [[ "${running}" == true ]] && break
    attempt=$((attempt + 1))
    sleep 1
done
[[ "${running}" == true ]] || fail "sjv-collector is not running."
# shellcheck disable=SC2119 # helper accepts no arguments
image="$(docker_collector_image)"
[[ "${image}" == "sjv-collector:local" ]] \
    || fail "Running collector image is not sjv-collector:local."
ok "sjv-collector is running with image sjv-collector:local."

print_section "Collector status"
printf '  container: sjv-collector\n'
printf '  image: %s\n' "${image}"
printf '  running: %s\n' "${running}"
print_section "Collector logs"
# shellcheck disable=SC2119 # helper accepts no arguments
docker_collector_logs
print_footer "Collector deploy completed."
