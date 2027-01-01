#!/usr/bin/env bash
# One-shot N4 restore test for Restic snapshot
# b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015.
set -Eeuo pipefail
# Restores that snapshot into a disposable directory and then into disposable
# PostgreSQL containers. The live cluster, the live PGDATA, the live
# pgBackRest repository and the Restic repository content stay unchanged.
# Retention commands are not called. A PASS here is not a completed N4 until
# the VPS run is reviewed.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/env/env.sh
source "${SCRIPT_DIR}/lib/env/env.sh"
# shellcheck source=scripts/lib/restore/n4.sh
source "${SCRIPT_DIR}/lib/restore/n4.sh"
# shellcheck source=scripts/lib/deploy/docker.sh
source "${SCRIPT_DIR}/lib/deploy/docker.sh"
log_install_err_trap

N4_RUN_ID=""
N4_WORK_ROOT=""
N4_LIVE_REPO=""
N4_LIVE_ID=""
N4_LIVE_STATUS=""
N4_LIVE_IMAGE=""
N4_LIVE_ALEMBIC=""
N4_LIVE_TABLES=""
N4_REPO_BEFORE=""
N4_RESTIC_CONTAINER=""
N4_RESTORE_CONTAINER=""
N4_DUMP_CONTAINER=""
N4_DUMP_PATH=""
N4_CREATED_WORK=0
N4_LIVE_BASELINE=0
# These names are written by printf -v and read by ${!var}. ShellCheck does
# not see that indirect use.
# shellcheck disable=SC2034
N4_RESTIC_STATE="none"
# shellcheck disable=SC2034
N4_RESTORE_STATE="none"
# shellcheck disable=SC2034
N4_DUMP_STATE="none"
# shellcheck disable=SC2034
N4_JOB_LOCK_FD=""
# shellcheck disable=SC2034
N4_REPO_LOCK_FD=""
N4_RESULT="FAIL"
N4_CONTENT="not_run"
N4_PHYSICAL="not_run"
N4_DUMP="not_run"
N4_AMCHECK="not_run"
N4_LIVE_CHECK="not_run"
N4_CLEANUP="not_run"
N4_FAIL_REASON=""
N4_REPORT_PRINTED=0
N4_RESTORED_ALEMBIC=""
N4_RESTORED_TABLES=""
N4_DUMP_ALEMBIC=""
N4_DUMP_TABLES=""

restore_snapshot_test_usage() {
    printf '%s\n' \
        "Usage: ./scripts/restore-snapshot-test.sh" \
        "One-shot N4 test: restore snapshot ${N4_SNAPSHOT_ID}," \
        "then restore backup ${N4_BACKUP_LABEL} and dump ${N4_DUMP_FILE}" \
        "into separate temporary clusters." \
        "The live PostgreSQL data directory, the live pgBackRest repository" \
        "and the Restic repository content are not modified." \
        "Retention commands and snapshot deletion are not called."
}

n4_note_fail() {
    local reason="$1"
    if [[ -z "${N4_FAIL_REASON}" ]]; then
        N4_FAIL_REASON="${reason}"
    fi
}

n4_print_report() {
    [[ "${N4_REPORT_PRINTED}" -eq 0 ]] || return 0
    N4_REPORT_PRINTED=1
    print_section "N4 snapshot restore test report"
    printf '%s\n' \
        "result: ${N4_RESULT}" \
        "run_id: ${N4_RUN_ID:-none}" \
        "snapshot_id: ${N4_SNAPSHOT_ID}" \
        "backup_label: ${N4_BACKUP_LABEL}" \
        "dump_file: ${N4_DUMP_FILE}" \
        "snapshot_content: ${N4_CONTENT}" \
        "physical_restore: ${N4_PHYSICAL}" \
        "dump_restore: ${N4_DUMP}" \
        "pg_amcheck: ${N4_AMCHECK}" \
        "live_cluster: ${N4_LIVE_CHECK}" \
        "live_container_id: ${N4_LIVE_ID:-unknown}" \
        "live_status: ${N4_LIVE_STATUS:-unknown}" \
        "live_alembic: ${N4_LIVE_ALEMBIC:-unknown}" \
        "live_tables: ${N4_LIVE_TABLES:-unknown}" \
        "restored_alembic: ${N4_RESTORED_ALEMBIC:-unknown}" \
        "restored_tables: ${N4_RESTORED_TABLES:-unknown}" \
        "dump_alembic: ${N4_DUMP_ALEMBIC:-unknown}" \
        "dump_tables: ${N4_DUMP_TABLES:-unknown}" \
        "cleanup: ${N4_CLEANUP}" \
        "fail_reason: ${N4_FAIL_REASON:-none}" \
        "N4 remains OPEN until a successful VPS run is reviewed."
}

n4_release_job_locks() {
    n4_release_lock_fd N4_REPO_LOCK_FD || true
    n4_release_lock_fd N4_JOB_LOCK_FD || true
}

# The Restic phase keeps shared repo.lock after the exclusive job lock is
# released, so the live repository check still runs under that protection.
n4_release_restic_job_lock() {
    n4_release_lock_fd N4_JOB_LOCK_FD || true
}

n4_acquire_exclusive_lock() {
    local path="$1"
    n4_acquire_lock_fd "${path}" exclusive N4_JOB_LOCK_FD "${LOCK_WAIT_SECONDS}" \
        || fail "Another process holds ${path}. Try again later."
}

n4_acquire_shared_lock() {
    local path="$1"
    n4_acquire_lock_fd "${path}" shared N4_REPO_LOCK_FD "${LOCK_WAIT_SECONDS}" \
        || fail "Another process holds ${path}. Try again later."
}

n4_remove_owned_tree() {
    local root="$1"
    n4_work_root_safe "${root}" "${N4_RUN_ID}" "${POSTGRES_DIR}" "${N4_LIVE_REPO}" \
        || return 1
    if [[ -L "${root}" ]]; then
        return 1
    fi
    if [[ ! -e "${root}" ]]; then
        return 0
    fi
    [[ -d "${root}" ]] || return 1
    find "${root}" -xdev -depth -delete
}

n4_container_state_var() {
    case "$1" in
        restic) printf '%s\n' N4_RESTIC_STATE ;;
        restore) printf '%s\n' N4_RESTORE_STATE ;;
        dump) printf '%s\n' N4_DUMP_STATE ;;
        *) return 1 ;;
    esac
}

n4_set_container_state() {
    local role="$1" state="$2" var=""
    var="$(n4_container_state_var "${role}")" || return 1
    printf -v "${var}" '%s' "${state}"
}

n4_get_container_state() {
    local role="$1" var=""
    var="$(n4_container_state_var "${role}")" || return 1
    printf '%s\n' "${!var}"
}

n4_note_create_attempt() {
    n4_set_container_state "$1" attempted
}

# After a create attempt, record whether the named container exists and
# whether its run label belongs to this run. A missing container is not
# treated as owned. A foreign label or an unclear inspect stays unowned.
n4_confirm_create_result() {
    local role="$1" name="$2" ownership=""
    ownership="$(docker_n4_ownership "${name}" "${N4_RUN_ID}")" || ownership="unknown"
    case "${ownership}" in
        owned)
            n4_set_container_state "${role}" owned
            return 0
            ;;
        absent)
            n4_set_container_state "${role}" attempted
            return 1
            ;;
        foreign)
            n4_set_container_state "${role}" foreign
            return 1
            ;;
        *)
            n4_set_container_state "${role}" unknown
            return 1
            ;;
    esac
}

n4_cleanup_container() {
    local role="$1" name="$2" state="" ownership=""
    state="$(n4_get_container_state "${role}")"
    case "${state}" in
        none)
            return 0
            ;;
        attempted)
            ownership="$(docker_n4_ownership "${name}" "${N4_RUN_ID}")" || ownership="unknown"
            case "${ownership}" in
                absent)
                    n4_set_container_state "${role}" none
                    return 0
                    ;;
                owned)
                    docker_n4_remove_owned "${name}" "${N4_RUN_ID}" || return 1
                    n4_set_container_state "${role}" none
                    return 0
                    ;;
                *)
                    return 1
                    ;;
            esac
            ;;
        owned)
            docker_n4_remove_owned "${name}" "${N4_RUN_ID}" || return 1
            n4_set_container_state "${role}" none
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

n4_check_live_if_needed() {
    [[ "${N4_LIVE_BASELINE}" -eq 1 ]] || return 0
    if [[ "${N4_LIVE_CHECK}" == "ok" || "${N4_LIVE_CHECK}" == "failed" ]]; then
        return 0
    fi
    if n4_assert_live_unchanged; then
        N4_LIVE_CHECK="ok"
        return 0
    fi
    N4_LIVE_CHECK="failed"
    n4_note_fail "live cluster changed during the test"
    return 1
}

n4_cleanup() {
    local rc=$?
    local cleanup_rc=0
    local containers_removed=1
    # Keep repo.lock and any still-owned restic-job.lock until the live
    # repository check and owned-container cleanup have finished.
    if ! n4_check_live_if_needed; then
        rc=1
    fi
    if ! n4_cleanup_container restic "${N4_RESTIC_CONTAINER}"; then
        containers_removed=0
        cleanup_rc=1
    fi
    if ! n4_cleanup_container restore "${N4_RESTORE_CONTAINER}"; then
        containers_removed=0
        cleanup_rc=1
    fi
    if ! n4_cleanup_container dump "${N4_DUMP_CONTAINER}"; then
        containers_removed=0
        cleanup_rc=1
    fi
    if [[ "${N4_CREATED_WORK}" -eq 1 && -n "${N4_WORK_ROOT}" ]]; then
        if [[ "${containers_removed}" -eq 1 ]]; then
            n4_remove_owned_tree "${N4_WORK_ROOT}" || cleanup_rc=1
        else
            cleanup_rc=1
            error "N4 work directory was left in place because container removal was not verified."
        fi
    fi
    if [[ "${cleanup_rc}" -eq 0 ]]; then
        if [[ "${N4_CREATED_WORK}" -eq 1 && -e "${N4_WORK_ROOT}" ]]; then
            cleanup_rc=1
        fi
    fi
    n4_release_job_locks
    if [[ "${cleanup_rc}" -eq 0 ]]; then
        N4_CLEANUP="ok"
    else
        N4_CLEANUP="failed"
        rc=1
        n4_note_fail "cleanup left an owned object in place"
        error "N4 cleanup left an object in place because ownership was not certain."
    fi
    if n4_pass_ready "${N4_CONTENT}" "${N4_PHYSICAL}" "${N4_DUMP}" "${N4_AMCHECK}" "${N4_LIVE_CHECK}" \
        && [[ "${N4_CLEANUP}" == "ok" && "${rc}" -eq 0 ]]; then
        N4_RESULT="PASS"
        N4_FAIL_REASON=""
    else
        N4_RESULT="FAIL"
        if [[ -z "${N4_FAIL_REASON}" ]]; then
            N4_FAIL_REASON="one or more N4 checks did not pass"
        fi
        rc=1
    fi
    n4_print_report
    exit "${rc}"
}

n4_wait_ready() {
    local name="$1" port="$2" _attempt
    for _attempt in $(seq 1 90); do
        if docker_n4_ready "${name}" "${port}"; then
            return 0
        fi
        sleep 1
    done
    docker_n4_logs "${name}" >&2 || true
    return 1
}

n4_wait_recovery_paused() {
    local name="$1" port="$2" _attempt recovery="" pause="" gate=0
    [[ "${name}" == "${N4_RESTORE_CONTAINER}" && "${port}" == "${N4_RESTORE_PORT}" ]] \
        || return 1
    for _attempt in $(seq 1 90); do
        recovery="$(docker_n4_sql restore "${name}" "${port}" recovery || true)"
        if [[ "${recovery}" == "f" ]]; then
            docker_n4_logs "${name}" >&2 || true
            return 1
        fi
        if [[ -z "${recovery}" ]]; then
            sleep 1
            continue
        fi
        pause="$(docker_n4_restore_pause_state "${name}" "${port}" || true)"
        if [[ -z "${pause}" ]]; then
            sleep 1
            continue
        fi
        gate=0
        n4_recovery_resume_gate "${recovery}" "${pause}" || gate=$?
        if [[ "${gate}" -eq 0 ]]; then
            return 0
        fi
        if [[ "${gate}" -eq 2 ]]; then
            docker_n4_logs "${name}" >&2 || true
            return 1
        fi
        sleep 1
    done
    docker_n4_logs "${name}" >&2 || true
    return 1
}

n4_resume_restore_recovery() {
    local name="$1" port="$2"
    [[ "${name}" == "${N4_RESTORE_CONTAINER}" && "${port}" == "${N4_RESTORE_PORT}" ]] \
        || return 1
    n4_wait_recovery_paused "${name}" "${port}" || return 1
    docker_n4_replay_resume "${name}" "${port}" || {
        docker_n4_logs "${name}" >&2 || true
        return 1
    }
}

n4_wait_recovery_done() {
    local name="$1" port="$2" _attempt value=""
    [[ "${name}" == "${N4_RESTORE_CONTAINER}" && "${port}" == "${N4_RESTORE_PORT}" ]] \
        || return 1
    for _attempt in $(seq 1 90); do
        value="$(docker_n4_sql restore "${name}" "${port}" recovery || true)"
        if n4_recovery_finished "${value}"; then
            return 0
        fi
        if [[ -n "${value}" && "${value}" != "t" ]]; then
            docker_n4_logs "${name}" >&2 || true
            return 1
        fi
        sleep 1
    done
    docker_n4_logs "${name}" >&2 || true
    return 1
}

n4_assert_cluster() {
    local target="$1" name="$2" port="$3"
    local version="" alembic="" tables="" archive="" listen=""
    version="$(docker_n4_sql "${target}" "${name}" "${port}" version)" || return 1
    [[ "${version}" == *"PostgreSQL 19.0"* ]] || return 1
    alembic="$(docker_n4_sql "${target}" "${name}" "${port}" alembic)" || return 1
    tables="$(docker_n4_sql "${target}" "${name}" "${port}" tables)" || return 1
    archive="$(docker_n4_sql "${target}" "${name}" "${port}" archive_mode)" || return 1
    listen="$(docker_n4_sql "${target}" "${name}" "${port}" port)" || return 1
    [[ "${alembic}" == "${N4_ALEMBIC_HEAD}" ]] || return 1
    [[ "${tables}" =~ ^[1-9][0-9]*$ ]] || return 1
    [[ "${archive}" == "off" ]] || return 1
    [[ "${listen}" == "${port}" ]] || return 1
    docker_n4_ready "${name}" "${port}" || return 1
    if [[ "${target}" == restore ]]; then
        N4_RESTORED_ALEMBIC="${alembic}"
        N4_RESTORED_TABLES="${tables}"
    else
        N4_DUMP_ALEMBIC="${alembic}"
        N4_DUMP_TABLES="${tables}"
    fi
    return 0
}

n4_precheck() {
    local host="" live="" image_id="" backup_image="" pg_version="" pgbr_version="" ports=""
    local key="" cert="" mode_bits="" free_kib=0

    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Snapshot restore test cannot run in test mode."
    require_root
    require_runtime_mounts
    require_command docker
    require_command hostname
    require_command find
    require_command df
    require_command du
    require_command seq
    require_command sleep
    require_command cmp
    require_command head
    require_command grep
    require_command awk
    require_command stat
    require_command sha256sum
    require_command sha1sum
    require_command gzip
    require_command readlink
    require_command flock

    host="$(hostname -s)"
    [[ "${host}" == "${N4_TEST_HOST}" ]] || fail "N4 precheck failed: hostname is ${host}, expected ${N4_TEST_HOST}."
    n4_snapshot_id_allowed "${N4_SNAPSHOT_ID}" || fail "N4 precheck failed: snapshot id is not the pinned snapshot."

    [[ -d "${DATA_DIR}/backup-locks" && ! -L "${DATA_DIR}/backup-locks" ]] \
        || fail "N4 precheck failed: backup lock directory is missing."
    acquire_lock "${DATA_DIR}/backup-locks/restore-test.lock" "${LOCK_WAIT_SECONDS}"

    env_load_runtime
    [[ "$(docker_postgres_client_db)" == "sjv" ]] || fail "N4 precheck failed: PG_DB is not sjv."
    [[ "$(docker_postgres_client_user)" == "sjv_bootstrap" ]] \
        || fail "N4 precheck failed: PG_BOOTSTRAP_USER is not sjv_bootstrap."
    n4_split_repository "${RUNTIME_ENV[RESTIC_REPOSITORY]:-}" >/dev/null \
        || fail "N4 precheck failed: RESTIC_REPOSITORY is missing or invalid."
    [[ -n "${RUNTIME_ENV[RESTIC_REST_PASSWORD]:-}" ]] \
        || fail "N4 precheck failed: RESTIC_REST_PASSWORD is missing."

    key="${SECRETS_DIR}/restic-key-password"
    cert="${SECRETS_DIR}/restic-rest-server.crt"
    [[ -f "${key}" && ! -L "${key}" && -s "${key}" ]] \
        || fail "N4 precheck failed: restic key file is missing."
    mode_bits="$(stat -c '%a' "${key}")"
    [[ "${mode_bits}" == 600 || "${mode_bits}" == 400 ]] \
        || fail "N4 precheck failed: restic key file mode is not 600."
    [[ -f "${cert}" && ! -L "${cert}" && -s "${cert}" ]] \
        || fail "N4 precheck failed: restic certificate is missing."

    N4_LIVE_REPO="${BACKUP_LOCAL_DIR}/pgbackrest"
    [[ -d "${POSTGRES_DIR}" && ! -L "${POSTGRES_DIR}" ]] \
        || fail "N4 precheck failed: live PostgreSQL directory is missing."
    [[ -d "${N4_LIVE_REPO}" && ! -L "${N4_LIVE_REPO}" ]] \
        || fail "N4 precheck failed: live pgBackRest repository is missing."

    live="$(docker_n4_live_inspect)" || fail "N4 precheck failed: live PostgreSQL container cannot be inspected."
    N4_LIVE_ID="${live%% *}"
    live="${live#* }"
    N4_LIVE_STATUS="${live%% *}"
    [[ "${N4_LIVE_STATUS}" == "running" ]] || fail "N4 precheck failed: live PostgreSQL is not running."
    live="${live#* }"
    [[ "${live%% *}" == "healthy" ]] || fail "N4 precheck failed: live PostgreSQL is not healthy."
    N4_LIVE_IMAGE="${live#* }"
    ports="$(docker_n4_live_ports || true)"
    [[ -z "${ports}" ]] || fail "N4 precheck failed: live PostgreSQL publishes a port."

    image_id="$(docker_n4_pg_image_id)" || fail "N4 precheck failed: image ${N4_PG_IMAGE} is missing."
    [[ "${image_id}" == "${N4_LIVE_IMAGE}" ]] \
        || fail "N4 precheck failed: live PostgreSQL is not running image ${N4_PG_IMAGE}."
    backup_image="$(docker_n4_backup_image_id)" || fail "N4 precheck failed: image ${N4_BACKUP_IMAGE} is missing."
    [[ -n "${backup_image}" ]] || fail "N4 precheck failed: image ${N4_BACKUP_IMAGE} is missing."

    pg_version="$(docker_n4_live_version postgres)"
    [[ "${pg_version}" == *"PostgreSQL) 19.0"* || "${pg_version}" == *"PostgreSQL 19.0"* ]] \
        || fail "N4 precheck failed: live PostgreSQL version is not 19.0."
    pgbr_version="$(docker_n4_live_version pgbackrest)"
    [[ "${pgbr_version}" == *"pgBackRest 2.60.1"* ]] \
        || fail "N4 precheck failed: live pgBackRest version is not 2.60.1."

    N4_LIVE_ALEMBIC="$(docker_n4_sql live "${POSTGRES_CONTAINER}" 5432 alembic)"
    N4_LIVE_TABLES="$(docker_n4_sql live "${POSTGRES_CONTAINER}" 5432 tables)"
    [[ "${N4_LIVE_ALEMBIC}" == "${N4_ALEMBIC_HEAD}" ]] \
        || fail "N4 precheck failed: live Alembic revision is ${N4_LIVE_ALEMBIC}."
    [[ "${N4_LIVE_TABLES}" =~ ^[1-9][0-9]*$ ]] \
        || fail "N4 precheck failed: live table count is unreadable."

    N4_REPO_BEFORE="$(n4_repo_listing "${N4_LIVE_REPO}")"
    N4_LIVE_BASELINE=1

    free_kib="$(df -Pk /tmp | awk 'NR==2 {print $4}')"
    [[ "${free_kib}" =~ ^[0-9]+$ ]] || fail "N4 precheck failed: free space could not be measured."
    (( free_kib > 2097152 )) || fail "N4 precheck failed: /tmp does not have enough free space."

    ok "N4 precheck passed."
}

n4_prepare_work() {
    N4_RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-${BASHPID}"
    n4_run_id_valid "${N4_RUN_ID}" || fail "Generated N4 run id is invalid."
    N4_WORK_ROOT="$(n4_work_root "${N4_RUN_ID}")"
    n4_work_root_safe "${N4_WORK_ROOT}" "${N4_RUN_ID}" "${POSTGRES_DIR}" "${N4_LIVE_REPO}" \
        || fail "N4 work directory is unsafe."
    [[ ! -e "${N4_WORK_ROOT}" && ! -L "${N4_WORK_ROOT}" ]] \
        || fail "N4 work directory already exists."
    N4_RESTIC_CONTAINER="$(n4_container_name restic "${N4_RUN_ID}")"
    N4_RESTORE_CONTAINER="$(n4_container_name restore "${N4_RUN_ID}")"
    N4_DUMP_CONTAINER="$(n4_container_name dump "${N4_RUN_ID}")"
    install -d -m 700 "${N4_WORK_ROOT}"
    N4_CREATED_WORK=1
    install -d -m 700 \
        "${N4_WORK_ROOT}/restore-target" \
        "${N4_WORK_ROOT}/restic-cache" \
        "${N4_WORK_ROOT}/restic-out"
    install -d -o 999 -g 999 -m 700 \
        "${N4_WORK_ROOT}/restore-pgdata" \
        "${N4_WORK_ROOT}/dump-pgdata"
}

n4_write_dump_env() {
    local env_file="$1"
    umask 077
    {
        printf 'TZ=%s\n' "${RUNTIME_ENV[TZ]}"
        printf 'PG_DB=%s\n' "${RUNTIME_ENV[PG_DB]}"
        printf 'PG_BOOTSTRAP_USER=%s\n' "${RUNTIME_ENV[PG_BOOTSTRAP_USER]}"
        printf 'POSTGRES_USER=%s\n' "${RUNTIME_ENV[PG_BOOTSTRAP_USER]}"
        printf 'POSTGRES_PASSWORD=%s\n' "${RUNTIME_ENV[PG_BOOTSTRAP_PASSWORD]}"
        printf 'POSTGRES_DB=%s\n' "${RUNTIME_ENV[PG_DB]}"
        printf 'POSTGRES_INITDB_ARGS=--data-checksums\n'
        printf 'POSTGRES_SJV_OWNER_PASSWORD=%s\n' "${RUNTIME_ENV[PG_OWNER_PASSWORD]}"
        printf 'POSTGRES_SJV_API_PASSWORD=%s\n' "${RUNTIME_ENV[PG_API_PASSWORD]}"
        printf 'POSTGRES_SJV_COLLECTOR_PASSWORD=%s\n' "${RUNTIME_ENV[PG_COLLECTOR_PASSWORD]}"
        printf 'POSTGRES_SJV_WORKER_PASSWORD=%s\n' "${RUNTIME_ENV[PG_WORKER_PASSWORD]}"
        printf 'POSTGRES_SJV_MAINTENANCE_PASSWORD=%s\n' "${RUNTIME_ENV[PG_MAINTENANCE_PASSWORD]}"
        printf 'POSTGRES_SJV_READONLY_PASSWORD=%s\n' "${RUNTIME_ENV[PG_READONLY_PASSWORD]}"
        printf 'POSTGRES_SJV_PROVISION_PASSWORD=%s\n' "${RUNTIME_ENV[PG_PROVISION_PASSWORD]}"
        printf 'POSTGRES_SJV_DECODE_D5_PASSWORD=%s\n' "${RUNTIME_ENV[PG_DECODE_D5_PASSWORD]}"
    } > "${env_file}"
    chmod 600 "${env_file}"
}

n4_restic_phase() {
    local snapshots="${N4_WORK_ROOT}/restic-out/snapshots.json"
    print_section "Restic snapshot restore"
    n4_acquire_exclusive_lock "${DATA_DIR}/backup-locks/restic-job.lock"
    n4_acquire_shared_lock "${DATA_DIR}/backup-locks/repo.lock"
    n4_note_create_attempt restic
    if ! docker_n4_restic snapshots "${N4_RESTIC_CONTAINER}" "${N4_WORK_ROOT}"; then
        if n4_confirm_create_result restic "${N4_RESTIC_CONTAINER}"; then
            docker_n4_logs "${N4_RESTIC_CONTAINER}" >&2 || true
        fi
        n4_note_fail "pinned snapshot is missing or unreadable"
        return 1
    fi
    n4_confirm_create_result restic "${N4_RESTIC_CONTAINER}" \
        || {
            n4_note_fail "restic container ownership could not be verified"
            return 1
        }
    docker_n4_remove_owned "${N4_RESTIC_CONTAINER}" "${N4_RUN_ID}" \
        || {
            n4_note_fail "restic container removal could not be verified"
            return 1
        }
    n4_set_container_state restic none
    if ! n4_snapshot_json_matches "${snapshots}" "${N4_SNAPSHOT_ID}"; then
        n4_note_fail "pinned snapshot is missing or is not a daily pgBackRest snapshot"
        return 1
    fi
    n4_note_create_attempt restic
    if ! docker_n4_restic restore "${N4_RESTIC_CONTAINER}" "${N4_WORK_ROOT}"; then
        if n4_confirm_create_result restic "${N4_RESTIC_CONTAINER}"; then
            docker_n4_logs "${N4_RESTIC_CONTAINER}" >&2 || true
        fi
        n4_note_fail "restic restore of the pinned snapshot failed"
        return 1
    fi
    n4_confirm_create_result restic "${N4_RESTIC_CONTAINER}" \
        || {
            n4_note_fail "restic container ownership could not be verified"
            return 1
        }
    docker_n4_remove_owned "${N4_RESTIC_CONTAINER}" "${N4_RUN_ID}" \
        || {
            n4_note_fail "restic container removal could not be verified"
            return 1
        }
    n4_set_container_state restic none
    n4_release_restic_job_lock
    ok "Pinned snapshot was restored into the N4 work directory."
}

n4_verify_restored_content() {
    local repo="" archive_id="" manifest="" label="" type="" start="" stop=""
    local backup_info="" archive_info="" dump_path="" manifest_path="" prep_dir=""
    repo="$(n4_restored_repo "${N4_RUN_ID}")"
    n4_source_repo_allowed "${repo}" "${N4_RUN_ID}" "${N4_LIVE_REPO}" || return 1
    [[ -d "${repo}" && ! -L "${repo}" ]] || return 1
    backup_info="${repo}/backup/sjv/backup.info"
    archive_info="${repo}/archive/sjv/archive.info"
    n4_regular_file "${backup_info}" || return 1
    n4_regular_file "${backup_info}.copy" || return 1
    cmp -s -- "${backup_info}" "${backup_info}.copy" || return 1
    n4_regular_file "${repo}/backup/sjv/backup.history" || return 1
    n4_regular_file "${archive_info}" || return 1
    n4_regular_file "${archive_info}.copy" || return 1
    cmp -s -- "${archive_info}" "${archive_info}.copy" || return 1
    archive_id="$(n4_archive_id "${archive_info}")" || return 1
    manifest="${repo}/backup/sjv/${N4_BACKUP_LABEL}/backup.manifest"
    n4_regular_file "${manifest}" || return 1
    label="$(n4_ini_field "${manifest}" backup-label)" || return 1
    type="$(n4_ini_field "${manifest}" backup-type)" || return 1
    start="$(n4_ini_field "${manifest}" backup-archive-start)" || return 1
    stop="$(n4_ini_field "${manifest}" backup-archive-stop)" || return 1
    [[ "${label}" == "${N4_BACKUP_LABEL}" ]] || return 1
    [[ "${type}" == "full" ]] || return 1
    [[ "${start}" == "${N4_WAL_START}" ]] || return 1
    [[ "${stop}" == "${N4_WAL_STOP}" ]] || return 1
    n4_wal_object "${repo}" "${archive_id}" "${N4_WAL_START}" >/dev/null || return 1
    n4_wal_object "${repo}" "${archive_id}" "${N4_WAL_STOP}" >/dev/null || return 1
    dump_path="$(n4_find_preparation_dump "$(n4_restore_target "${N4_RUN_ID}")" "${N4_DUMP_FILE}")" || return 1
    n4_dump_header_ok "${dump_path}" || return 1
    prep_dir="$(dirname -- "$(dirname -- "${dump_path}")")"
    manifest_path="${prep_dir}/backup-manifest.json"
    [[ "$(n4_json_string_field "${manifest_path}" status)" == "ready" ]] || return 1
    [[ "$(n4_json_string_field "${manifest_path}" dump_file)" == "${N4_DUMP_FILE}" ]] || return 1
    n4_preparation_id_allowed "${prep_dir##*/}" || return 1
    N4_DUMP_PATH="${dump_path}"
    return 0
}

n4_handoff_restored_tree() {
    local repo="" path=""
    repo="$(n4_restored_repo "${N4_RUN_ID}")"
    n4_source_repo_allowed "${repo}" "${N4_RUN_ID}" "${N4_LIVE_REPO}" || return 1
    chown -R 999:999 "${repo}"
    while IFS= read -r -d '' path; do
        chmod u+rwX,g+rX,o-rwx "${path}"
    done < <(find "${repo}" -print0)
    return 0
}

n4_run_physical() {
    local pgdata="${N4_WORK_ROOT}/restore-pgdata"
    local repo="" amcheck=""
    print_section "Physical restore"
    repo="$(n4_restored_repo "${N4_RUN_ID}")"
    n4_source_repo_allowed "${repo}" "${N4_RUN_ID}" "${N4_LIVE_REPO}" || {
        n4_note_fail "physical restore refused a repository outside the restored snapshot"
        return 1
    }
    n4_note_create_attempt restore
    if ! docker_n4_restore_backup "${N4_RESTORE_CONTAINER}" "${pgdata}" "${repo}"; then
        if n4_confirm_create_result restore "${N4_RESTORE_CONTAINER}"; then
            docker_n4_logs "${N4_RESTORE_CONTAINER}" >&2 || true
        fi
        n4_note_fail "physical restore failed"
        N4_PHYSICAL="failed"
        return 1
    fi
    n4_confirm_create_result restore "${N4_RESTORE_CONTAINER}" \
        || {
            n4_note_fail "restore container ownership could not be verified"
            N4_PHYSICAL="failed"
            return 1
        }
    if [[ ! -f "${pgdata}/${N4_PGDATA_REL}/PG_VERSION" || -L "${pgdata}/${N4_PGDATA_REL}/PG_VERSION" ]]; then
        n4_note_fail "physical restore did not create PG_VERSION"
        N4_PHYSICAL="failed"
        return 1
    fi
    if ! docker_n4_remove_owned "${N4_RESTORE_CONTAINER}" "${N4_RUN_ID}"; then
        n4_note_fail "restore container removal could not be verified"
        N4_PHYSICAL="failed"
        return 1
    fi
    n4_set_container_state restore none
    n4_note_create_attempt restore
    docker_n4_start_restore "${N4_RESTORE_CONTAINER}" "${pgdata}" "${repo}"
    n4_confirm_create_result restore "${N4_RESTORE_CONTAINER}" \
        || {
            n4_note_fail "restore container ownership could not be verified"
            N4_PHYSICAL="failed"
            return 1
        }
    if ! n4_wait_ready "${N4_RESTORE_CONTAINER}" "${N4_RESTORE_PORT}"; then
        n4_note_fail "restored cluster did not become ready"
        N4_PHYSICAL="failed"
        return 1
    fi
    if ! n4_resume_restore_recovery "${N4_RESTORE_CONTAINER}" "${N4_RESTORE_PORT}"; then
        n4_note_fail "restored cluster recovery did not resume"
        N4_PHYSICAL="failed"
        return 1
    fi
    if ! n4_wait_recovery_done "${N4_RESTORE_CONTAINER}" "${N4_RESTORE_PORT}"; then
        n4_note_fail "restored cluster did not finish recovery"
        N4_PHYSICAL="failed"
        return 1
    fi
    if ! n4_assert_cluster restore "${N4_RESTORE_CONTAINER}" "${N4_RESTORE_PORT}"; then
        n4_note_fail "restored cluster checks failed"
        N4_PHYSICAL="failed"
        return 1
    fi
    if ! amcheck="$(docker_n4_amcheck "${N4_RESTORE_CONTAINER}" "${N4_RESTORE_PORT}")"; then
        docker_n4_logs "${N4_RESTORE_CONTAINER}" >&2 || true
        N4_AMCHECK="failed"
        n4_note_fail "pg_amcheck failed"
        N4_PHYSICAL="failed"
        return 1
    fi
    if [[ "${amcheck}" == "ok" ]]; then
        N4_AMCHECK="ok"
    else
        N4_AMCHECK="failed"
        n4_note_fail "pg_amcheck is unavailable or unexpected"
        N4_PHYSICAL="failed"
        return 1
    fi
    N4_PHYSICAL="ok"
    ok "Physical restore checks passed."
}

n4_run_dump() {
    local pgdata="${N4_WORK_ROOT}/dump-pgdata"
    local env_file="${N4_WORK_ROOT}/dump.env"
    local dump_copy="${N4_WORK_ROOT}/sjv.dump"
    print_section "Logical dump restore"
    if [[ -z "${N4_DUMP_PATH}" ]] || ! n4_dump_header_ok "${N4_DUMP_PATH}"; then
        n4_note_fail "snapshot dump is missing or invalid"
        N4_DUMP="failed"
        return 1
    fi
    cp -- "${N4_DUMP_PATH}" "${dump_copy}"
    chown 999:999 "${dump_copy}"
    chmod 600 "${dump_copy}"
    n4_write_dump_env "${env_file}"
    n4_note_create_attempt dump
    docker_n4_start_dump "${N4_DUMP_CONTAINER}" "${pgdata}" "${env_file}" "${dump_copy}"
    n4_confirm_create_result dump "${N4_DUMP_CONTAINER}" \
        || {
            n4_note_fail "dump container ownership could not be verified"
            N4_DUMP="failed"
            return 1
        }
    if ! n4_wait_ready "${N4_DUMP_CONTAINER}" 5432; then
        n4_note_fail "dump cluster did not become ready"
        N4_DUMP="failed"
        return 1
    fi
    if ! docker_n4_pg_restore "${N4_DUMP_CONTAINER}"; then
        docker_n4_logs "${N4_DUMP_CONTAINER}" >&2 || true
        n4_note_fail "logical dump restore failed"
        N4_DUMP="failed"
        return 1
    fi
    if ! n4_assert_cluster dump "${N4_DUMP_CONTAINER}" 5432; then
        n4_note_fail "dump cluster checks failed"
        N4_DUMP="failed"
        return 1
    fi
    N4_DUMP="ok"
    ok "Logical dump restore checks passed."
}

n4_assert_live_unchanged() {
    local live="" repo_after="" alembic="" tables="" status=""
    live="$(docker_n4_live_inspect)" || return 1
    [[ "${live%% *}" == "${N4_LIVE_ID}" ]] || return 1
    live="${live#* }"
    status="${live%% *}"
    [[ "${status}" == "running" ]] || return 1
    [[ "${status}" == "${N4_LIVE_STATUS}" ]] || return 1
    alembic="$(docker_n4_sql live "${POSTGRES_CONTAINER}" 5432 alembic)" || return 1
    tables="$(docker_n4_sql live "${POSTGRES_CONTAINER}" 5432 tables)" || return 1
    [[ "${alembic}" == "${N4_LIVE_ALEMBIC}" ]] || return 1
    [[ "${tables}" == "${N4_LIVE_TABLES}" ]] || return 1
    repo_after="$(n4_repo_listing "${N4_LIVE_REPO}")" || return 1
    n4_repo_preexisting_unchanged "${N4_REPO_BEFORE}" "${repo_after}" || return 1
    ok "Live cluster and live pgBackRest repository are unchanged."
}

restore_snapshot_test_main() {
    if [[ "${1:-}" == "--help" ]]; then
        restore_snapshot_test_usage
        exit 0
    fi
    if [[ $# -gt 0 ]]; then
        fail "Unknown option: $1"
    fi

    trap n4_cleanup EXIT
    n4_precheck
    n4_prepare_work
    if ! n4_restic_phase; then
        n4_note_fail "restic snapshot restore failed"
        exit 1
    fi
    if ! n4_verify_restored_content; then
        N4_CONTENT="failed"
        n4_note_fail "restored snapshot content is incomplete or damaged"
        exit 1
    fi
    N4_CONTENT="ok"
    if ! n4_handoff_restored_tree; then
        n4_note_fail "restored repository could not be handed to uid 999"
        exit 1
    fi
    if ! n4_run_physical; then
        [[ "${N4_PHYSICAL}" == "failed" ]] || N4_PHYSICAL="failed"
    fi
    if ! n4_run_dump; then
        [[ "${N4_DUMP}" == "failed" ]] || N4_DUMP="failed"
    fi
    if n4_assert_live_unchanged; then
        N4_LIVE_CHECK="ok"
    else
        N4_LIVE_CHECK="failed"
        n4_note_fail "live cluster changed during the test"
    fi
    if n4_pass_ready "${N4_CONTENT}" "${N4_PHYSICAL}" "${N4_DUMP}" "${N4_AMCHECK}" "${N4_LIVE_CHECK}"; then
        N4_RESULT="PASS"
    else
        N4_RESULT="FAIL"
        exit 1
    fi
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    restore_snapshot_test_main "$@"
fi
