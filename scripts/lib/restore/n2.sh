#!/usr/bin/env bash
# Pure helpers for the one-shot N2 restore test. This file does not invoke
# Docker, does not write the live PGDATA and does not write the pgBackRest
# repository.
# shellcheck disable=SC2034 # constants are read by restore-test.sh and docker.sh

readonly N2_TEST_HOST="sjv-monitoring"
readonly N2_BACKUP_LABEL="20261220-120257F"
readonly N2_WAL_START="00000001000000000000001A"
readonly N2_WAL_STOP="00000001000000000000001B"
readonly N2_ALEMBIC_HEAD="0031_ingest_rejections_mqtt_delivery"
readonly N2_IMAGE="infrastructure-sjv/sjv-postgresql:19.0"
readonly N2_PGDATA_REL="19/docker"
readonly N2_RESTORE_PORT="55432"
readonly N2_WORK_PREFIX="/tmp/sjv-n2-restore-"
readonly N2_LABEL_KEY="sjv.n2-restore"
readonly N2_RUN_LABEL_KEY="sjv.n2-restore.run"
readonly N2_WAL_RE='^[0-9A-F]{24}$'
readonly N2_RUN_ID_RE='^[0-9]{8}T[0-9]{6}Z-[0-9]+$'
readonly N2_PREPARATION_ID_RE='^[0-9]{8}T[0-9]{6}Z-[0-9]+-[0-9]+$'
readonly N2_ARCHIVE_ID_RE='^[0-9]+([.][0-9]+)?-[1-9][0-9]*$'

n2_run_id_valid() {
    [[ "${1:-}" =~ ${N2_RUN_ID_RE} ]]
}

n2_container_name() {
    local role="$1" run_id="$2"
    case "${role}" in
        restore|dump) ;;
        *) return 1 ;;
    esac
    n2_run_id_valid "${run_id}" || return 1
    printf 'sjv-n2-%s-%s\n' "${role}" "${run_id}"
}

n2_container_name_valid() {
    local name="$1" run_id="$2" role=""
    n2_run_id_valid "${run_id}" || return 1
    for role in restore dump; do
        [[ "${name}" == "sjv-n2-${role}-${run_id}" ]] && return 0
    done
    return 1
}

n2_work_root() {
    local run_id="$1"
    n2_run_id_valid "${run_id}" || return 1
    printf '%s%s\n' "${N2_WORK_PREFIX}" "${run_id}"
}

# The restore tree must stay under /tmp and must not resolve into live data
# or the backup repository.
n2_work_root_safe() {
    local root="$1" run_id="$2" live_pgdata="$3" repo="$4"
    local expected=""
    expected="$(n2_work_root "${run_id}")" || return 1
    [[ "${root}" == "${expected}" ]] || return 1
    [[ "${root}" != "${live_pgdata}" && "${root}" != "${live_pgdata}/"* ]] || return 1
    [[ "${root}" != "${repo}" && "${root}" != "${repo}/"* ]] || return 1
    [[ "${root}" != /docker-data && "${root}" != /docker-data/* ]] || return 1
    [[ "${root}" != /docker-zaloha && "${root}" != /docker-zaloha/* ]] || return 1
    return 0
}

n2_regular_file() {
    [[ -f "$1" && ! -L "$1" ]]
}

n2_json_string_field() {
    local path="$1" key="$2" value=""
    n2_regular_file "${path}" || return 1
    value="$(grep -oE "\"${key}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" "${path}" | head -n 1 || true)"
    [[ "${value}" =~ :[[:space:]]*\"([^\"]*)\"$ ]] || return 1
    printf '%s\n' "${BASH_REMATCH[1]}"
}

n2_ini_field() {
    local path="$1" key="$2" line="" value=""
    n2_regular_file "${path}" || return 1
    line="$(grep -E "^${key}=" "${path}" | tail -n 1 || true)"
    [[ -n "${line}" ]] || return 1
    value="${line#*=}"
    if [[ "${value}" =~ ^\"([^\"]*)\"$ ]]; then
        printf '%s\n' "${BASH_REMATCH[1]}"
    else
        printf '%s\n' "${value}"
    fi
}

n2_archive_id() {
    local archive_info="$1" db_id="" db_version=""
    db_id="$(n2_ini_field "${archive_info}" db-id)" || return 1
    db_version="$(n2_ini_field "${archive_info}" db-version)" || return 1
    [[ "${db_id}" =~ ^[1-9][0-9]*$ ]] || return 1
    [[ "${db_version}" == "19" ]] || return 1
    printf '%s-%s\n' "${db_version}" "${db_id}"
}

# Exactly one archived WAL object for the WAL name, under the expected archive id.
# The object name must be WAL-<40 lowercase hex SHA1>.gz. PostgreSQL backup
# history files named WAL.<offset>.backup are not WAL objects.
# This function checks the object name and file type. It does not decompress
# the segment or verify that the SHA1 suffix matches the file content.
n2_wal_object() {
    local repo="$1" archive_id="$2" wal="$3"
    local dir="" path="" name="" found="" count=0
    local wal_name_re=""
    [[ "${archive_id}" =~ ${N2_ARCHIVE_ID_RE} ]] || return 1
    [[ "${wal}" =~ ${N2_WAL_RE} ]] || return 1
    dir="${repo}/archive/sjv/${archive_id}/${wal:0:16}"
    [[ -d "${dir}" && ! -L "${dir}" ]] || return 1
    wal_name_re="^${wal}-[0-9a-f]{40}\\.gz$"
    while IFS= read -r -d '' path; do
        name="${path##*/}"
        [[ "${name}" =~ ${wal_name_re} ]] || continue
        [[ -f "${path}" && ! -L "${path}" ]] || continue
        found="${path}"
        count=$((count + 1))
    done < <(find "${dir}" -maxdepth 1 -type f ! -type l -print0 | sort -z)
    [[ "${count}" -eq 1 ]] || return 1
    [[ -f "${found}" && ! -L "${found}" ]] || return 1
    printf '%s\n' "${found}"
}

# Directory mtime and size change when live WAL archiving adds files.
# Directories are recorded by path and type only. Regular files keep type,
# size and SHA-256 so a content change cannot hide behind an unchanged size.
n2_repo_listing() {
    local repo="$1" path="" rel="" size="" hash=""
    [[ -d "${repo}" && ! -L "${repo}" ]] || return 1
    while IFS= read -r -d '' path; do
        if [[ "${path}" == "${repo}" ]]; then
            rel="."
        else
            rel="${path#"${repo}/"}"
        fi
        if [[ -L "${path}" ]]; then
            printf '%s l %s\n' "${rel}" "$(readlink -- "${path}")"
        elif [[ -d "${path}" ]]; then
            printf '%s d\n' "${rel}"
        elif [[ -f "${path}" ]]; then
            size="$(stat -c '%s' "${path}")"
            hash="$(sha256sum -- "${path}")"
            hash="${hash%% *}"
            printf '%s f %s %s\n' "${rel}" "${size}" "${hash}"
        else
            return 1
        fi
    done < <(find "${repo}" -print0 | sort -z)
}

# Live WAL archiving may add new archive files during the test. Every path
# that existed before the test must remain, with the same recorded identity.
# New paths are allowed only below archive/sjv/.
n2_repo_preexisting_unchanged() {
    local before="$1" after="$2" line="" path=""
    local -A before_map=()
    local -A after_map=()
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ -n "${line}" ]] || continue
        path="${line%% *}"
        before_map["${path}"]="${line}"
    done <<< "${before}"
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ -n "${line}" ]] || continue
        path="${line%% *}"
        after_map["${path}"]="${line}"
    done <<< "${after}"
    for path in "${!before_map[@]}"; do
        [[ -n "${after_map[${path}]+set}" ]] || return 1
        [[ "${after_map[${path}]}" == "${before_map[${path}]}" ]] || return 1
    done
    for path in "${!after_map[@]}"; do
        [[ -n "${before_map[${path}]+set}" ]] && continue
        [[ "${path}" == archive/sjv || "${path}" == archive/sjv/* ]] || return 1
    done
    return 0
}

n2_table_count_sql() {
    printf '%s\n' "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r', 'p')"
}

# pgBackRest --type=immediate sets recovery_target=immediate. PostgreSQL 19
# then pauses at consistency because recovery_target_action defaults to pause.
# Resume is safe only while recovery is still in progress and actually paused.
# Return 0 when resume may run, 1 when the caller should keep waiting, and 2
# when the observed state is unexpected.
n2_recovery_resume_gate() {
    local recovery="$1" pause="$2"
    if [[ "${recovery}" == "f" ]]; then
        return 2
    fi
    if [[ "${recovery}" != "t" ]]; then
        return 2
    fi
    case "${pause}" in
        paused) return 0 ;;
        "not paused"|"pause requested") return 1 ;;
        *) return 2 ;;
    esac
}

n2_recovery_finished() {
    [[ "${1:-}" == "f" ]]
}
