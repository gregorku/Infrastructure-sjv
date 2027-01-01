#!/usr/bin/env bash
# One-shot N2 restore test for the local pgBackRest backup 20261220-120257F.
set -Eeuo pipefail
# Restores into disposable containers only. Does not change the live cluster,
# the live PGDATA, or the pgBackRest repository. Retention commands are not
# called. A PASS here is not a completed N2 until the VPS run is reviewed.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/config.sh
source "${SCRIPT_DIR}/config.sh"
# shellcheck source=scripts/lib/logging.sh
source "${SCRIPT_DIR}/lib/logging.sh"
# shellcheck source=scripts/lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
# shellcheck source=scripts/lib/env/env.sh
source "${SCRIPT_DIR}/lib/env/env.sh"
# shellcheck source=scripts/lib/restore/n2.sh
source "${SCRIPT_DIR}/lib/restore/n2.sh"
# shellcheck source=scripts/lib/deploy/docker.sh
source "${SCRIPT_DIR}/lib/deploy/docker.sh"
log_install_err_trap

N2_RUN_ID=""
N2_WORK_ROOT=""
N2_REPO=""
N2_LIVE_ID=""
N2_LIVE_IMAGE=""
N2_LIVE_ALEMBIC=""
N2_LIVE_TABLES=""
N2_REPO_BEFORE=""
N2_RESTORE_CONTAINER=""
N2_DUMP_CONTAINER=""
N2_DUMP_PATH=""
N2_CREATED_WORK=0
N2_RESTORE_CREATED=0
N2_DUMP_CREATED=0
N2_RESULT="FAIL"
N2_PHYSICAL="not_run"
N2_DUMP="not_run"
N2_AMCHECK="not_run"
N2_CLEANUP="not_run"
N2_REPORT_PRINTED=0

restore_test_usage() {
    printf '%s\n' \
        "Usage: ./scripts/restore-test.sh" \
        "One-shot N2 test: restore backup ${N2_BACKUP_LABEL} into a temporary cluster," \
        "then restore the current logical dump into a second temporary cluster." \
        "The live PostgreSQL data directory and the pgBackRest repository are not modified." \
        "Retention commands and snapshot deletion are not called."
}

n2_fail_precheck() {
    fail "N2 precheck failed: $*"
}

n2_print_report() {
    [[ "${N2_REPORT_PRINTED}" -eq 0 ]] || return 0
    N2_REPORT_PRINTED=1
    print_section "N2 restore test report"
    printf '%s\n' \
        "result: ${N2_RESULT}" \
        "run_id: ${N2_RUN_ID:-none}" \
        "backup_label: ${N2_BACKUP_LABEL}" \
        "wal_start: ${N2_WAL_START}" \
        "wal_stop: ${N2_WAL_STOP}" \
        "physical_restore: ${N2_PHYSICAL}" \
        "dump_restore: ${N2_DUMP}" \
        "pg_amcheck: ${N2_AMCHECK}" \
        "cleanup: ${N2_CLEANUP}" \
        "live_alembic: ${N2_LIVE_ALEMBIC:-unknown}" \
        "live_tables: ${N2_LIVE_TABLES:-unknown}" \
        "N2 remains OPEN until a successful VPS run is reviewed."
}

n2_remove_owned_tree() {
    local root="$1"
    n2_work_root_safe "${root}" "${N2_RUN_ID}" "${POSTGRES_DIR}" "${N2_REPO}" \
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

n2_cleanup() {
    local rc=$?
    local cleanup_rc=0
    local containers_removed=1
    if [[ "${N2_RESTORE_CREATED}" -eq 1 ]]; then
        if ! docker_n2_remove_owned "${N2_RESTORE_CONTAINER}" "${N2_RUN_ID}"; then
            containers_removed=0
            cleanup_rc=1
        fi
    fi
    if [[ "${N2_DUMP_CREATED}" -eq 1 ]]; then
        if ! docker_n2_remove_owned "${N2_DUMP_CONTAINER}" "${N2_RUN_ID}"; then
            containers_removed=0
            cleanup_rc=1
        fi
    fi
    if [[ "${N2_CREATED_WORK}" -eq 1 && -n "${N2_WORK_ROOT}" ]]; then
        if [[ "${containers_removed}" -eq 1 ]]; then
            n2_remove_owned_tree "${N2_WORK_ROOT}" || cleanup_rc=1
        else
            cleanup_rc=1
            error "N2 work directory was left in place because container removal was not verified."
        fi
    fi
    if [[ "${cleanup_rc}" -eq 0 ]]; then
        if [[ "${N2_CREATED_WORK}" -eq 1 && -e "${N2_WORK_ROOT}" ]]; then
            cleanup_rc=1
        fi
    fi
    if [[ "${cleanup_rc}" -eq 0 ]]; then
        N2_CLEANUP="ok"
    else
        N2_CLEANUP="failed"
        rc=1
        error "N2 cleanup left an object in place because ownership was not certain."
    fi
    if [[ "${N2_RESULT}" != "PASS" || "${cleanup_rc}" -ne 0 ]]; then
        N2_RESULT="FAIL"
    fi
    n2_print_report
    exit "${rc}"
}

n2_wait_ready() {
    local name="$1" port="$2" _attempt
    for _attempt in $(seq 1 90); do
        if docker_n2_ready "${name}" "${port}"; then
            return 0
        fi
        sleep 1
    done
    docker_n2_logs "${name}" >&2 || true
    fail "Temporary cluster ${name} did not become ready."
}

n2_wait_recovery_paused() {
    local name="$1" port="$2" _attempt recovery="" pause="" gate=0
    [[ "${name}" == "${N2_RESTORE_CONTAINER}" && "${port}" == "${N2_RESTORE_PORT}" ]] \
        || fail "WAL replay pause can be checked only in the restore container."
    for _attempt in $(seq 1 90); do
        recovery="$(docker_n2_sql restore "${name}" "${port}" recovery || true)"
        if [[ "${recovery}" == "f" ]]; then
            docker_n2_logs "${name}" >&2 || true
            fail "Restored cluster left recovery before resume (pg_is_in_recovery=f)."
        fi
        if [[ -z "${recovery}" ]]; then
            sleep 1
            continue
        fi
        pause="$(docker_n2_restore_pause_state "${name}" "${port}" || true)"
        if [[ -z "${pause}" ]]; then
            sleep 1
            continue
        fi
        gate=0
        n2_recovery_resume_gate "${recovery}" "${pause}" || gate=$?
        if [[ "${gate}" -eq 0 ]]; then
            return 0
        fi
        if [[ "${gate}" -eq 2 ]]; then
            docker_n2_logs "${name}" >&2 || true
            fail "Restored cluster recovery state is unexpected before resume (pg_is_in_recovery=${recovery}, pause=${pause})."
        fi
        sleep 1
    done
    docker_n2_logs "${name}" >&2 || true
    fail "Restored cluster did not pause in recovery (pg_is_in_recovery=${recovery:-empty}, pause=${pause:-empty})."
}

n2_resume_restore_recovery() {
    local name="$1" port="$2"
    [[ "${name}" == "${N2_RESTORE_CONTAINER}" && "${port}" == "${N2_RESTORE_PORT}" ]] \
        || fail "WAL replay resume is allowed only in the restore container."
    n2_wait_recovery_paused "${name}" "${port}"
    docker_n2_replay_resume "${name}" "${port}" \
        || {
            docker_n2_logs "${name}" >&2 || true
            fail "Restored cluster rejected pg_wal_replay_resume()."
        }
}

n2_wait_recovery_done() {
    local name="$1" port="$2" _attempt value=""
    [[ "${name}" == "${N2_RESTORE_CONTAINER}" && "${port}" == "${N2_RESTORE_PORT}" ]] \
        || fail "Recovery completion can be checked only in the restore container."
    for _attempt in $(seq 1 90); do
        value="$(docker_n2_sql restore "${name}" "${port}" recovery || true)"
        if n2_recovery_finished "${value}"; then
            return 0
        fi
        if [[ -n "${value}" && "${value}" != "t" ]]; then
            docker_n2_logs "${name}" >&2 || true
            fail "Restored cluster recovery state is unexpected after resume (pg_is_in_recovery=${value})."
        fi
        sleep 1
    done
    docker_n2_logs "${name}" >&2 || true
    fail "Restored cluster did not finish recovery (pg_is_in_recovery=${value:-empty})."
}

n2_assert_cluster() {
    local target="$1" name="$2" port="$3"
    local version="" alembic="" tables="" archive="" listen=""
    version="$(docker_n2_sql "${target}" "${name}" "${port}" version)"
    [[ "${version}" == *"PostgreSQL 19.0"* ]] || fail "Temporary cluster is not PostgreSQL 19.0."
    alembic="$(docker_n2_sql "${target}" "${name}" "${port}" alembic)"
    tables="$(docker_n2_sql "${target}" "${name}" "${port}" tables)"
    archive="$(docker_n2_sql "${target}" "${name}" "${port}" archive_mode)"
    listen="$(docker_n2_sql "${target}" "${name}" "${port}" port)"
    [[ "${alembic}" == "${N2_ALEMBIC_HEAD}" ]] || fail "Temporary cluster Alembic revision is ${alembic}."
    [[ "${alembic}" == "${N2_LIVE_ALEMBIC}" ]] || fail "Temporary cluster Alembic revision differs from the live cluster."
    [[ "${tables}" == "${N2_LIVE_TABLES}" ]] || fail "Temporary cluster table count ${tables} differs from live ${N2_LIVE_TABLES}."
    [[ "${archive}" == "off" ]] || fail "Temporary cluster archive_mode is ${archive}."
    [[ "${listen}" == "${port}" ]] || fail "Temporary cluster port is ${listen}."
    docker_n2_ready "${name}" "${port}" || fail "Temporary cluster rejected a connection to sjv."
}

n2_precheck() {
    local host="" live="" image_id="" pg_version="" pgbr_version="" ports=""
    local info_file="" archive_id="" manifest="" label="" type="" start="" stop=""
    local current="" preparation="" manifest_path="" dump_name="" dump_path=""
    local repo_kib=0 dump_bytes=0 free_kib=0 need_kib=0
    local backup_info="" archive_info=""

    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Restore test cannot run in test mode."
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
    require_command readlink

    host="$(hostname -s)"
    [[ "${host}" == "${N2_TEST_HOST}" ]] || n2_fail_precheck "hostname is ${host}, expected ${N2_TEST_HOST}."

    [[ -d "${DATA_DIR}/backup-locks" && ! -L "${DATA_DIR}/backup-locks" ]] \
        || n2_fail_precheck "backup lock directory is missing."
    acquire_lock "${DATA_DIR}/backup-locks/restore-test.lock" "${LOCK_WAIT_SECONDS}"

    env_load_runtime
    [[ "$(docker_postgres_client_db)" == "sjv" ]] || n2_fail_precheck "PG_DB is not sjv."
    [[ "$(docker_postgres_client_user)" == "sjv_bootstrap" ]] \
        || n2_fail_precheck "PG_BOOTSTRAP_USER is not sjv_bootstrap."

    N2_REPO="${BACKUP_LOCAL_DIR}/pgbackrest"
    [[ -d "${POSTGRES_DIR}" && ! -L "${POSTGRES_DIR}" ]] \
        || n2_fail_precheck "live PostgreSQL directory is missing."
    [[ -d "${N2_REPO}" && ! -L "${N2_REPO}" ]] \
        || n2_fail_precheck "pgBackRest repository is missing."

    live="$(docker_n2_live_inspect)" || n2_fail_precheck "live PostgreSQL container cannot be inspected."
    N2_LIVE_ID="${live%% *}"
    live="${live#* }"
    [[ "${live%% *}" == "running" ]] || n2_fail_precheck "live PostgreSQL is not running."
    live="${live#* }"
    [[ "${live%% *}" == "healthy" ]] || n2_fail_precheck "live PostgreSQL is not healthy."
    N2_LIVE_IMAGE="${live#* }"
    ports="$(docker_n2_live_ports || true)"
    [[ -z "${ports}" ]] || n2_fail_precheck "live PostgreSQL publishes a port."

    image_id="$(docker_n2_image_id)" || n2_fail_precheck "image ${N2_IMAGE} is missing."
    [[ "${image_id}" == "${N2_LIVE_IMAGE}" ]] \
        || n2_fail_precheck "live PostgreSQL is not running image ${N2_IMAGE}."

    pg_version="$(docker_n2_live_version postgres)"
    [[ "${pg_version}" == *"PostgreSQL) 19.0"* || "${pg_version}" == *"PostgreSQL 19.0"* ]] \
        || n2_fail_precheck "live PostgreSQL version is not 19.0."
    pgbr_version="$(docker_n2_live_version pgbackrest)"
    [[ "${pgbr_version}" == *"pgBackRest 2.60.1"* ]] \
        || n2_fail_precheck "live pgBackRest version is not 2.60.1."

    info_file="$(mktemp)"
    chmod 600 "${info_file}"
    docker_n2_live_info_json >"${info_file}" || n2_fail_precheck "pgBackRest info failed."
    grep -Fq "${N2_BACKUP_LABEL}" "${info_file}" \
        || n2_fail_precheck "backup label ${N2_BACKUP_LABEL} is not in pgBackRest info."
    grep -Fq "${N2_WAL_START}" "${info_file}" \
        || n2_fail_precheck "WAL ${N2_WAL_START} is not in pgBackRest info."
    grep -Fq "${N2_WAL_STOP}" "${info_file}" \
        || n2_fail_precheck "WAL ${N2_WAL_STOP} is not in pgBackRest info."
    rm -f -- "${info_file}"

    backup_info="${N2_REPO}/backup/sjv/backup.info"
    archive_info="${N2_REPO}/archive/sjv/archive.info"
    if ! n2_regular_file "${backup_info}" || ! n2_regular_file "${backup_info}.copy"; then
        n2_fail_precheck "backup.info or its copy is missing."
    fi
    cmp -s -- "${backup_info}" "${backup_info}.copy" \
        || n2_fail_precheck "backup.info and backup.info.copy differ."
    if ! n2_regular_file "${archive_info}" || ! n2_regular_file "${archive_info}.copy"; then
        n2_fail_precheck "archive.info or its copy is missing."
    fi
    cmp -s -- "${archive_info}" "${archive_info}.copy" \
        || n2_fail_precheck "archive.info and archive.info.copy differ."
    archive_id="$(n2_archive_id "${archive_info}")" \
        || n2_fail_precheck "archive identity is not PostgreSQL 19."

    manifest="${N2_REPO}/backup/sjv/${N2_BACKUP_LABEL}/backup.manifest"
    n2_regular_file "${manifest}" || n2_fail_precheck "backup.manifest for ${N2_BACKUP_LABEL} is missing."
    label="$(n2_ini_field "${manifest}" backup-label)" || n2_fail_precheck "backup.manifest label is unreadable."
    type="$(n2_ini_field "${manifest}" backup-type)" || n2_fail_precheck "backup.manifest type is unreadable."
    start="$(n2_ini_field "${manifest}" backup-archive-start)" || n2_fail_precheck "backup.manifest WAL start is unreadable."
    stop="$(n2_ini_field "${manifest}" backup-archive-stop)" || n2_fail_precheck "backup.manifest WAL stop is unreadable."
    [[ "${label}" == "${N2_BACKUP_LABEL}" ]] || n2_fail_precheck "manifest label is ${label}."
    [[ "${type}" == "full" ]] || n2_fail_precheck "backup ${N2_BACKUP_LABEL} is not full."
    [[ "${start}" == "${N2_WAL_START}" ]] || n2_fail_precheck "manifest WAL start is ${start}."
    [[ "${stop}" == "${N2_WAL_STOP}" ]] || n2_fail_precheck "manifest WAL stop is ${stop}."
    n2_wal_object "${N2_REPO}" "${archive_id}" "${N2_WAL_START}" >/dev/null \
        || n2_fail_precheck "WAL segment ${N2_WAL_START} is missing or ambiguous."
    n2_wal_object "${N2_REPO}" "${archive_id}" "${N2_WAL_STOP}" >/dev/null \
        || n2_fail_precheck "WAL segment ${N2_WAL_STOP} is missing or ambiguous."

    current="${BACKUP_LOCAL_DIR}/preparations/current"
    n2_regular_file "${current}" || n2_fail_precheck "preparations/current is missing."
    preparation="$(tr -d '\n' < "${current}")"
    [[ "${preparation}" =~ ${N2_PREPARATION_ID_RE} ]] \
        || n2_fail_precheck "preparations/current is not a preparation id."
    manifest_path="${BACKUP_LOCAL_DIR}/preparations/${preparation}/backup-manifest.json"
    n2_regular_file "${manifest_path}" || n2_fail_precheck "current preparation manifest is missing."
    [[ "$(n2_json_string_field "${manifest_path}" status)" == "ready" ]] \
        || n2_fail_precheck "current preparation is not ready."
    dump_name="$(n2_json_string_field "${manifest_path}" dump_file)" \
        || n2_fail_precheck "current preparation dump name is missing."
    [[ "${dump_name}" =~ ^sjv-[0-9]{8}T[0-9]{6}Z(-[0-9]+)?\.dump$ ]] \
        || n2_fail_precheck "current preparation dump name is unsafe."
    dump_path="${BACKUP_LOCAL_DIR}/preparations/${preparation}/dumps/${dump_name}"
    n2_regular_file "${dump_path}" || n2_fail_precheck "current preparation dump is missing."
    [[ "$(head -c 5 -- "${dump_path}")" == "PGDMP" ]] \
        || n2_fail_precheck "current preparation dump is not a PostgreSQL custom dump."

    N2_LIVE_ALEMBIC="$(docker_n2_sql live "${POSTGRES_CONTAINER}" 5432 alembic)"
    N2_LIVE_TABLES="$(docker_n2_sql live "${POSTGRES_CONTAINER}" 5432 tables)"
    [[ "${N2_LIVE_ALEMBIC}" == "${N2_ALEMBIC_HEAD}" ]] \
        || n2_fail_precheck "live Alembic revision is ${N2_LIVE_ALEMBIC}."
    [[ "${N2_LIVE_TABLES}" =~ ^[1-9][0-9]*$ ]] \
        || n2_fail_precheck "live table count is unreadable."

    repo_kib="$(du -sk "${N2_REPO}" | awk '{print $1}')"
    dump_bytes="$(stat -c '%s' "${dump_path}")"
    free_kib="$(df -Pk /tmp | awk 'NR==2 {print $4}')"
    need_kib=$((repo_kib + (dump_bytes / 1024) + 262144))
    [[ "${free_kib}" =~ ^[0-9]+$ && "${repo_kib}" =~ ^[0-9]+$ ]] \
        || n2_fail_precheck "free space could not be measured."
    (( free_kib > need_kib )) || n2_fail_precheck "/tmp does not have enough free space."

    N2_REPO_BEFORE="$(n2_repo_listing "${N2_REPO}")"
    N2_DUMP_PATH="${dump_path}"
    ok "N2 precheck passed."
}

n2_prepare_work() {
    N2_RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-${BASHPID}"
    n2_run_id_valid "${N2_RUN_ID}" || fail "Generated N2 run id is invalid."
    N2_WORK_ROOT="$(n2_work_root "${N2_RUN_ID}")"
    n2_work_root_safe "${N2_WORK_ROOT}" "${N2_RUN_ID}" "${POSTGRES_DIR}" "${N2_REPO}" \
        || fail "N2 work directory is unsafe."
    [[ ! -e "${N2_WORK_ROOT}" && ! -L "${N2_WORK_ROOT}" ]] \
        || fail "N2 work directory already exists."
    N2_RESTORE_CONTAINER="$(n2_container_name restore "${N2_RUN_ID}")"
    N2_DUMP_CONTAINER="$(n2_container_name dump "${N2_RUN_ID}")"
    install -d -m 700 "${N2_WORK_ROOT}"
    N2_CREATED_WORK=1
    install -d -o 999 -g 999 -m 700 \
        "${N2_WORK_ROOT}/restore-pgdata" \
        "${N2_WORK_ROOT}/dump-pgdata"
}

n2_write_dump_env() {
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

n2_run_physical() {
    local pgdata="${N2_WORK_ROOT}/restore-pgdata"
    local amcheck=""
    print_section "Physical restore"
    # Register before docker run so an interrupt during pgbackrest restore
    # still leaves EXIT cleanup able to find the labeled container.
    N2_RESTORE_CREATED=1
    docker_n2_restore_backup "${N2_RESTORE_CONTAINER}" "${pgdata}" "${N2_REPO}"
    [[ -f "${pgdata}/${N2_PGDATA_REL}/PG_VERSION" && ! -L "${pgdata}/${N2_PGDATA_REL}/PG_VERSION" ]] \
        || fail "Physical restore did not create PG_VERSION."
    docker_n2_remove_owned "${N2_RESTORE_CONTAINER}" "${N2_RUN_ID}" \
        || fail "Restore container removal could not be verified."
    N2_RESTORE_CREATED=0
    N2_RESTORE_CREATED=1
    docker_n2_start_restore "${N2_RESTORE_CONTAINER}" "${pgdata}" "${N2_REPO}"
    n2_wait_ready "${N2_RESTORE_CONTAINER}" "${N2_RESTORE_PORT}"
    n2_resume_restore_recovery "${N2_RESTORE_CONTAINER}" "${N2_RESTORE_PORT}"
    n2_wait_recovery_done "${N2_RESTORE_CONTAINER}" "${N2_RESTORE_PORT}"
    n2_assert_cluster restore "${N2_RESTORE_CONTAINER}" "${N2_RESTORE_PORT}"
    if ! amcheck="$(docker_n2_amcheck "${N2_RESTORE_CONTAINER}" "${N2_RESTORE_PORT}")"; then
        docker_n2_logs "${N2_RESTORE_CONTAINER}" >&2 || true
        fail "Restored cluster amcheck did not complete successfully."
    fi
    if [[ "${amcheck}" == "unavailable" ]]; then
        N2_AMCHECK="unavailable"
        warn "pg_amcheck is unavailable in the restore image."
    elif [[ "${amcheck}" == "ok" ]]; then
        N2_AMCHECK="ok"
    else
        fail "Restored cluster amcheck returned an unexpected result."
    fi
    N2_PHYSICAL="ok"
    ok "Physical restore checks passed."
}

n2_run_dump() {
    local pgdata="${N2_WORK_ROOT}/dump-pgdata"
    local env_file="${N2_WORK_ROOT}/dump.env"
    local dump_copy="${N2_WORK_ROOT}/sjv.dump"
    print_section "Logical dump restore"
    cp -- "${N2_DUMP_PATH}" "${dump_copy}"
    chown 999:999 "${dump_copy}"
    chmod 600 "${dump_copy}"
    n2_write_dump_env "${env_file}"
    N2_DUMP_CREATED=1
    docker_n2_start_dump "${N2_DUMP_CONTAINER}" "${pgdata}" "${env_file}" "${dump_copy}"
    n2_wait_ready "${N2_DUMP_CONTAINER}" 5432
    docker_n2_pg_restore "${N2_DUMP_CONTAINER}"
    n2_assert_cluster dump "${N2_DUMP_CONTAINER}" 5432
    N2_DUMP="ok"
    ok "Logical dump restore checks passed."
}

n2_assert_live_unchanged() {
    local live="" repo_after="" alembic="" tables=""
    live="$(docker_n2_live_inspect)"
    [[ "${live%% *}" == "${N2_LIVE_ID}" ]] || fail "Live PostgreSQL container identity changed."
    live="${live#* }"
    [[ "${live%% *}" == "running" ]] || fail "Live PostgreSQL is no longer running."
    alembic="$(docker_n2_sql live "${POSTGRES_CONTAINER}" 5432 alembic)"
    tables="$(docker_n2_sql live "${POSTGRES_CONTAINER}" 5432 tables)"
    [[ "${alembic}" == "${N2_LIVE_ALEMBIC}" ]] || fail "Live Alembic revision changed during the test."
    [[ "${tables}" == "${N2_LIVE_TABLES}" ]] || fail "Live table count changed during the test."
    repo_after="$(n2_repo_listing "${N2_REPO}")"
    n2_repo_preexisting_unchanged "${N2_REPO_BEFORE}" "${repo_after}" \
        || fail "A pre-existing pgBackRest repository file changed during the test."
    ok "Live cluster and pgBackRest repository are unchanged."
}

if [[ "${1:-}" == "--help" ]]; then
    restore_test_usage
    exit 0
fi
if [[ $# -gt 0 ]]; then
    fail "Unknown option: $1"
fi

trap n2_cleanup EXIT
n2_precheck
n2_prepare_work
n2_run_physical
n2_run_dump
n2_assert_live_unchanged
N2_RESULT="PASS"
