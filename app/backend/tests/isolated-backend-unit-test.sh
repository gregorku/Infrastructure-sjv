#!/usr/bin/env bash
# Disposable Python unit tests for recovery, ACK sweep, meter keys and registry.
# Builds a temporary image from Dockerfile.test with uv.lock dependencies.
# The checkout is bind-mounted read-only. Production containers, databases
# and /docker-data are not used. Host uv, pip and Python packages are not
# installed.
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
BACKEND="${REPO_ROOT}/app/backend"
DOCKERFILE_TEST="${BACKEND}/Dockerfile.test"

LABEL_TEST_KEY="sjv.isolated-backend-unit-test"
LABEL_TEST_VALUE="1"
LABEL_RUN_KEY="sjv.isolated-backend-unit-test.run"

# prepare uses these statuses so test.sh can map SKIP without grepping
# diagnostic text. run and cleanup keep every failure as exit 1.
EXIT_ERROR=1
EXIT_DOCKER_UNAVAILABLE=2

STATE_DIR=""
RUN_ID=""
TEST_IMAGE=""
OWNED_IMAGE_ID=""

usage() {
    printf '%s\n' \
        "Usage: isolated-backend-unit-test.sh prepare STATE_DIR" \
        "       isolated-backend-unit-test.sh run STATE_DIR recovery|ack-sweep|meter-keys|registry|decode|decode-d5" \
        "       isolated-backend-unit-test.sh cleanup STATE_DIR" \
        "Builds a temporary Dockerfile.test image from uv.lock and runs one unit test" \
        "inside it. Host Python packages are not used. Production containers are not touched."
}

die() {
    printf '%s\n' "$*" >&2
    exit "${EXIT_ERROR}"
}

if [[ "${REPO_ROOT}" == /docker-data || "${REPO_ROOT}" == /docker-data/* ]]; then
    die "Refusing to run from /docker-data."
fi
if [[ -n "${SJV_DATABASE_URL-}" ]]; then
    die "Refusing a database URL from the environment."
fi
if [[ ! -f "${DOCKERFILE_TEST}" ]]; then
    die "Missing test Dockerfile: ${DOCKERFILE_TEST}"
fi
if [[ ! -f "${BACKEND}/uv.lock" || ! -f "${BACKEND}/pyproject.toml" ]]; then
    die "Missing locked Python project files under ${BACKEND}."
fi

is_local_docker_endpoint() {
    case "$1" in
        ""|unix://*|fd://*)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

require_local_docker() {
    local ctx host ctx_env
    if ! command -v docker >/dev/null 2>&1; then
        printf '%s\n' "docker is required for the isolated backend unit tests." >&2
        return "${EXIT_DOCKER_UNAVAILABLE}"
    fi
    ctx_env="${DOCKER_CONTEXT-}"
    if ! ctx="$(docker context show 2>/dev/null)"; then
        printf '%s\n' "docker context show failed." >&2
        return "${EXIT_ERROR}"
    fi
    if [[ -n "${ctx_env}" && "${ctx_env}" != "${ctx}" ]]; then
        printf '%s\n' "Refusing ambiguous Docker context (DOCKER_CONTEXT=${ctx_env}, active=${ctx})." >&2
        return "${EXIT_ERROR}"
    fi
    if ! host="$(docker context inspect -f '{{.Endpoints.docker.Host}}' "${ctx}" 2>/dev/null)"; then
        printf '%s\n' "docker context inspect failed for '${ctx}'." >&2
        return "${EXIT_ERROR}"
    fi
    if ! is_local_docker_endpoint "${host}"; then
        printf '%s\n' "Refusing Docker context '${ctx}' with endpoint '${host}'." >&2
        return "${EXIT_ERROR}"
    fi
    if [[ -n "${DOCKER_HOST-}" ]]; then
        if ! is_local_docker_endpoint "${DOCKER_HOST}"; then
            printf '%s\n' "Refusing non-local DOCKER_HOST=${DOCKER_HOST}" >&2
            return "${EXIT_ERROR}"
        fi
        if [[ -n "${host}" && "${DOCKER_HOST}" != "${host}" ]]; then
            printf '%s\n' "Refusing ambiguous Docker endpoint (DOCKER_HOST=${DOCKER_HOST}, context host=${host})." >&2
            return "${EXIT_ERROR}"
        fi
    fi
    if ! docker info >/dev/null 2>&1; then
        printf '%s\n' "docker daemon is not reachable." >&2
        return "${EXIT_DOCKER_UNAVAILABLE}"
    fi
    return 0
}

assert_safe_state_path() {
    local state="$1"
    [[ "${state}" == /* && "${state}" != "/" && "${state}" != *..* ]] || die "Unsafe state directory: ${state}"
    [[ "${state}" != /docker-data && "${state}" != /docker-data/* ]] || die "Refusing state directory under /docker-data."
}

require_state_dir() {
    local state="$1"
    assert_safe_state_path "${state}"
    [[ ! -L "${state}" && -d "${state}" ]] || die "State directory is missing or is a symlink: ${state}"
    STATE_DIR="${state}"
}

prepare_state_dir() {
    local state="$1"
    assert_safe_state_path "${state}"
    if [[ -L "${state}" ]]; then
        die "State directory is a symlink: ${state}"
    fi
    if [[ -e "${state}" ]]; then
        [[ -d "${state}" && ! -L "${state}" ]] || die "State path exists and is not a safe directory: ${state}"
    else
        mkdir -m 700 -- "${state}" || die "Failed to create state directory: ${state}"
    fi
    [[ -d "${state}" && ! -L "${state}" ]] || die "State directory is missing or is a symlink: ${state}"
    chmod 700 "${state}"
    STATE_DIR="${state}"
}

image_owned_by_this_run() {
    local ref="$1" test_label run_label
    test_label="$(docker image inspect -f "{{index .Config.Labels \"${LABEL_TEST_KEY}\"}}" "${ref}" 2>/dev/null || true)"
    run_label="$(docker image inspect -f "{{index .Config.Labels \"${LABEL_RUN_KEY}\"}}" "${ref}" 2>/dev/null || true)"
    [[ "${test_label}" == "${LABEL_TEST_VALUE}" && -n "${RUN_ID}" && "${run_label}" == "${RUN_ID}" ]]
}

container_owned_by_this_run() {
    local ref="$1" test_label run_label
    test_label="$(docker inspect -f "{{index .Config.Labels \"${LABEL_TEST_KEY}\"}}" "${ref}" 2>/dev/null || true)"
    run_label="$(docker inspect -f "{{index .Config.Labels \"${LABEL_RUN_KEY}\"}}" "${ref}" 2>/dev/null || true)"
    [[ "${test_label}" == "${LABEL_TEST_VALUE}" && -n "${RUN_ID}" && "${run_label}" == "${RUN_ID}" ]]
}

# Match Docker's explicit missing-object messages only.
# A bare inspect failure must not be treated as confirmed absence.
is_docker_not_found_error() {
    local msg="$1"
    grep -qiE \
        'no such object:|no such container:|no such image:|error: no such (object|container|image)' \
        <<<"${msg}"
}

# Probe a Docker image. Return: 0=exists, 1=absent, 2=inspect/daemon error.
# Does not change the caller's errexit mode.
probe_docker_image() {
    local name="$1"
    local err rc=0
    DOCKER_PROBE_ERROR=""
    err="$(docker image inspect "${name}" 2>&1 >/dev/null)" || rc=$?
    if [[ "${rc}" -eq 0 ]]; then
        return 0
    fi
    DOCKER_PROBE_ERROR="${err}"
    if is_docker_not_found_error "${err}"; then
        return 1
    fi
    return 2
}

# Probe a Docker container. Return: 0=exists, 1=absent, 2=inspect/daemon error.
# Does not change the caller's errexit mode.
probe_docker_container() {
    local name="$1"
    local err rc=0
    DOCKER_PROBE_ERROR=""
    err="$(docker inspect "${name}" 2>&1 >/dev/null)" || rc=$?
    if [[ "${rc}" -eq 0 ]]; then
        return 0
    fi
    DOCKER_PROBE_ERROR="${err}"
    if is_docker_not_found_error "${err}"; then
        return 1
    fi
    return 2
}

# Capture probe status under set -e. Status 1 (absent) must not abort the script.
# Sets PROBE_RC to 0 (exists), 1 (absent), or 2 (error).
run_probe_image() {
    if probe_docker_image "$1"; then
        PROBE_RC=0
    else
        PROBE_RC=$?
    fi
}

run_probe_container() {
    if probe_docker_container "$1"; then
        PROBE_RC=0
    else
        PROBE_RC=$?
    fi
}

read_state_file() {
    local path="$1"
    [[ -f "${path}" && ! -L "${path}" ]] || return 1
    printf '%s\n' "$(<"${path}")"
}

load_run_identity() {
    RUN_ID="$(read_state_file "${STATE_DIR}/run.id")" || die "Prepared test run id is missing."
    TEST_IMAGE="$(read_state_file "${STATE_DIR}/image.tag")" || die "Prepared test image tag is missing."
    [[ "${RUN_ID}" =~ ^[0-9a-f]{16}$ && "${TEST_IMAGE}" == "sjv-backend-unit-test:${RUN_ID}" ]] \
        || die "Prepared test image state is invalid."
    OWNED_IMAGE_ID=""
    if [[ -e "${STATE_DIR}/image.id" || -L "${STATE_DIR}/image.id" ]]; then
        OWNED_IMAGE_ID="$(read_state_file "${STATE_DIR}/image.id")" || die "Prepared test image id is missing."
        [[ -n "${OWNED_IMAGE_ID}" ]] || die "Prepared test image id is missing."
    fi
}

clear_state_files() {
    rm -f -- "${STATE_DIR}/run.id" "${STATE_DIR}/image.tag" "${STATE_DIR}/image.id"
}

remove_owned_containers() {
    local ids id rc=0
    [[ -n "${RUN_ID}" ]] || return 0
    if ! ids="$(docker ps -aq --filter "label=${LABEL_TEST_KEY}=${LABEL_TEST_VALUE}" --filter "label=${LABEL_RUN_KEY}=${RUN_ID}")"; then
        printf '%s\n' "Failed to list test containers for this run." >&2
        return 1
    fi
    while IFS= read -r id; do
        [[ -n "${id}" ]] || continue
        if ! container_owned_by_this_run "${id}"; then
            printf '%s\n' "Refusing to remove container ${id}: ownership labels do not match this run." >&2
            rc=1
            continue
        fi
        if ! docker rm -f "${id}" >/dev/null; then
            printf '%s\n' "Failed to remove owned test container ${id}." >&2
            rc=1
        fi
    done <<< "${ids}"
    return "${rc}"
}

remove_owned_image() {
    local current_id="" image_ref=""
    if [[ -n "${OWNED_IMAGE_ID}" ]]; then
        image_ref="${OWNED_IMAGE_ID}"
    elif [[ -n "${TEST_IMAGE}" ]]; then
        image_ref="${TEST_IMAGE}"
    else
        return 0
    fi
    run_probe_image "${image_ref}"
    if [[ "${PROBE_RC}" -eq 1 ]]; then
        return 0
    fi
    if [[ "${PROBE_RC}" -ne 0 ]]; then
        printf '%s\n' "Cannot reliably verify image ${image_ref}: ${DOCKER_PROBE_ERROR}" >&2
        return 1
    fi
    if ! image_owned_by_this_run "${image_ref}"; then
        printf '%s\n' "Refusing to remove image ${image_ref}: ownership labels do not match this run." >&2
        return 1
    fi
    if [[ -n "${OWNED_IMAGE_ID}" && -n "${TEST_IMAGE}" ]]; then
        run_probe_image "${TEST_IMAGE}"
        if [[ "${PROBE_RC}" -eq 2 ]]; then
            printf '%s\n' "Cannot reliably verify image tag ${TEST_IMAGE}: ${DOCKER_PROBE_ERROR}" >&2
            return 1
        fi
        if [[ "${PROBE_RC}" -eq 0 ]]; then
            if ! current_id="$(docker image inspect -f '{{.Id}}' "${TEST_IMAGE}")"; then
                printf '%s\n' "Cannot reliably verify image tag ${TEST_IMAGE}: Id could not be read." >&2
                return 1
            fi
            if [[ -z "${current_id}" || "${current_id}" != "${OWNED_IMAGE_ID}" ]]; then
                printf '%s\n' "Refusing to remove image tag ${TEST_IMAGE}: it no longer matches the owned id." >&2
                return 1
            fi
        fi
    fi
    docker rmi "${image_ref}" >/dev/null
}

cleanup_run_objects() {
    local rc=0
    remove_owned_containers || rc=1
    remove_owned_image || rc=1
    return "${rc}"
}

fail_prepare() {
    local message="$1"
    if ! cleanup_run_objects; then
        die "${message} Cleanup was not confirmed; state files were kept."
    fi
    if [[ -n "${TEST_IMAGE}" ]]; then
        run_probe_image "${TEST_IMAGE}"
        if [[ "${PROBE_RC}" -eq 0 ]]; then
            die "${message}"
        fi
        if [[ "${PROBE_RC}" -ne 1 ]]; then
            die "${message} Cleanup was not confirmed; state files were kept."
        fi
    fi
    clear_state_files
    die "${message}"
}

cmd_prepare() {
    local built_id="" docker_rc=0
    prepare_state_dir "$1"
    require_local_docker || docker_rc=$?
    if [[ "${docker_rc}" -ne 0 ]]; then
        exit "${docker_rc}"
    fi
    if [[ -e "${STATE_DIR}/image.tag" || -e "${STATE_DIR}/image.id" || -e "${STATE_DIR}/run.id" ]]; then
        die "State directory already contains a prepared test image."
    fi
    RUN_ID="$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
    [[ "${RUN_ID}" =~ ^[0-9a-f]{16}$ ]] || die "Failed to generate a test run id."
    TEST_IMAGE="sjv-backend-unit-test:${RUN_ID}"
    run_probe_image "${TEST_IMAGE}"
    if [[ "${PROBE_RC}" -eq 0 ]]; then
        die "Test image ${TEST_IMAGE} already exists."
    fi
    if [[ "${PROBE_RC}" -ne 1 ]]; then
        die "Cannot reliably verify image ${TEST_IMAGE}: ${DOCKER_PROBE_ERROR}"
    fi
    printf '%s\n' "${RUN_ID}" > "${STATE_DIR}/run.id"
    printf '%s\n' "${TEST_IMAGE}" > "${STATE_DIR}/image.tag"
    chmod 600 "${STATE_DIR}/run.id" "${STATE_DIR}/image.tag"
    # Build may pull the pinned Python and uv images and locked wheels.
    # This happens only when the isolated unit tests are started explicitly.
    if ! docker build \
        --label "${LABEL_TEST_KEY}=${LABEL_TEST_VALUE}" \
        --label "${LABEL_RUN_KEY}=${RUN_ID}" \
        -f "${DOCKERFILE_TEST}" \
        -t "${TEST_IMAGE}" \
        "${BACKEND}"; then
        fail_prepare "Failed to build the isolated backend unit-test image."
    fi
    built_id="$(docker image inspect -f '{{.Id}}' "${TEST_IMAGE}" 2>/dev/null || true)"
    if [[ -z "${built_id}" ]]; then
        fail_prepare "Built test image exists but its Id could not be read."
    fi
    if ! image_owned_by_this_run "${TEST_IMAGE}" || ! image_owned_by_this_run "${built_id}"; then
        die "Built test image is missing ownership labels; leaving image ${built_id} in place."
    fi
    printf '%s\n' "${built_id}" > "${STATE_DIR}/image.id"
    chmod 600 "${STATE_DIR}/image.id"
}

remove_named_container_if_owned() {
    local name="$1"
    run_probe_container "${name}"
    if [[ "${PROBE_RC}" -eq 1 ]]; then
        return 0
    fi
    if [[ "${PROBE_RC}" -ne 0 ]]; then
        printf '%s\n' "Cannot reliably verify container ${name}: ${DOCKER_PROBE_ERROR}" >&2
        return 1
    fi
    if ! container_owned_by_this_run "${name}"; then
        printf '%s\n' "Refusing to remove container ${name}: ownership labels do not match this run." >&2
        return 1
    fi
    docker rm -f "${name}" >/dev/null
}

cmd_run() {
    local suite="$1" test_file="" current_id="" container="" status=0
    require_state_dir "$2"
    case "${suite}" in
        recovery) test_file="tests/test_recovery.py" ;;
        ack-sweep) test_file="tests/test_ack_sweep.py" ;;
        meter-keys) test_file="tests/test_meter_keys.py" ;;
        registry) test_file="tests/test_sjv_registry.py" ;;
        decode) test_file="tests/test_sjv_decode.py" ;;
        decode-d5) test_file="tests/test_sjv_decode_d5.py" ;;
        *) die "Unknown unit suite: ${suite}" ;;
    esac
    require_local_docker || exit 1
    load_run_identity
    [[ -n "${OWNED_IMAGE_ID}" ]] || die "Prepared test image id is missing."
    run_probe_image "${OWNED_IMAGE_ID}"
    if [[ "${PROBE_RC}" -eq 1 ]]; then
        die "Owned test image ${OWNED_IMAGE_ID} is missing."
    fi
    if [[ "${PROBE_RC}" -ne 0 ]]; then
        die "Cannot reliably verify owned test image ${OWNED_IMAGE_ID}: ${DOCKER_PROBE_ERROR}"
    fi
    run_probe_image "${TEST_IMAGE}"
    if [[ "${PROBE_RC}" -eq 1 ]]; then
        die "Test image ${TEST_IMAGE} is missing."
    fi
    if [[ "${PROBE_RC}" -ne 0 ]]; then
        die "Cannot reliably verify test image ${TEST_IMAGE}: ${DOCKER_PROBE_ERROR}"
    fi
    if ! image_owned_by_this_run "${OWNED_IMAGE_ID}" || ! image_owned_by_this_run "${TEST_IMAGE}"; then
        die "Refusing to run tests: owned test image labels do not match this run."
    fi
    if ! current_id="$(docker image inspect -f '{{.Id}}' "${TEST_IMAGE}")"; then
        die "Cannot reliably verify test image tag ${TEST_IMAGE}: Id could not be read."
    fi
    if [[ -z "${current_id}" || "${current_id}" != "${OWNED_IMAGE_ID}" ]]; then
        die "Refusing to run tests: test image tag no longer matches owned Id."
    fi
    container="sjv-backend-unit-${RUN_ID}-${suite}"
    # Host checkout is read-only so meter-key path checks see the repository
    # layout. Dependencies come from the image venv, not from host Python.
    set +e
    docker run --rm \
        --name "${container}" \
        --network none \
        --read-only \
        --tmpfs /tmp:rw,mode=1777,nosuid,nodev \
        --user "$(id -u):$(id -g)" \
        --security-opt no-new-privileges \
        --label "${LABEL_TEST_KEY}=${LABEL_TEST_VALUE}" \
        --label "${LABEL_RUN_KEY}=${RUN_ID}" \
        -e HOME=/tmp \
        -e PYTHONDONTWRITEBYTECODE=1 \
        -e PYTHONUNBUFFERED=1 \
        -e PYTHONPATH=/sjv/app/backend \
        -v "${REPO_ROOT}:/sjv:ro" \
        -w /sjv/app/backend \
        "${TEST_IMAGE}" \
        python "${test_file}"
    status=$?
    set -e
    if ! remove_named_container_if_owned "${container}"; then
        if [[ "${status}" -eq 0 ]]; then
            status=1
        fi
    fi
    return "${status}"
}

cmd_cleanup() {
    require_state_dir "$1"
    if [[ ! -e "${STATE_DIR}/image.id" && ! -e "${STATE_DIR}/image.tag" && ! -e "${STATE_DIR}/run.id" ]]; then
        return 0
    fi
    require_local_docker || exit 1
    load_run_identity
    if ! cleanup_run_objects; then
        printf '%s\n' "Docker cleanup was not confirmed; state files were kept." >&2
        return 1
    fi
    clear_state_files
}

case "${1:-}" in
    --help|-h)
        usage
        exit 0
        ;;
    prepare)
        [[ "$#" -eq 2 ]] || die "Usage: isolated-backend-unit-test.sh prepare STATE_DIR"
        cmd_prepare "$2"
        ;;
    run)
        [[ "$#" -eq 3 ]] || die "Usage: isolated-backend-unit-test.sh run STATE_DIR recovery|ack-sweep|meter-keys|registry|decode|decode-d5"
        cmd_run "$3" "$2"
        ;;
    cleanup)
        [[ "$#" -eq 2 ]] || die "Usage: isolated-backend-unit-test.sh cleanup STATE_DIR"
        cmd_cleanup "$2"
        ;;
    *)
        usage >&2
        exit 1
        ;;
esac
