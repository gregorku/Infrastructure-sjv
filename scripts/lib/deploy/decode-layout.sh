#!/usr/bin/env bash
# Host accounts, directories and the shared decode lock for D3.
# Does not install systemd units, start services, write a pin or a candidate,
# or call Docker. Existing accounts are never modified.

readonly DECODE_CHECKOUT_APP="/incus-dir/git/Infrastructure-sjv/app"
readonly DECODE_HOME_DIR="/nonexistent"

readonly DECODE_LAUNCHER_USER="sjv-decode-launcher"
readonly DECODE_OFFLINE_USER="sjv-decode-offline"
readonly DECODE_WORKER_USER="sjv-decode-worker"
readonly DECODE_D5_USER="sjv-decode-d5"
readonly DECODE_PIN_GROUP="sjv-decode-pin"
readonly DECODE_CANDIDATE_GROUP="sjv-decode-candidate"
readonly DECODE_HELPER_GROUP="sjv-decode-helper"

readonly DECODE_LAUNCHER_UID=11001
readonly DECODE_OFFLINE_UID=11002
readonly DECODE_WORKER_UID=11011
readonly DECODE_D5_UID=11012
readonly DECODE_PIN_GID=11021
readonly DECODE_CANDIDATE_GID=11022
readonly DECODE_HELPER_GID=11030

DECODE_HELPER_DIR="${DATA_DIR}/decode-helper"
DECODE_PRODUCTION_DIR="${DATA_DIR}/decode"
DECODE_OFFLINE_DIR="${DATA_DIR}/decode-offline"
DECODE_PIN_DIR="${DATA_DIR}/decode-pin"
DECODE_CANDIDATE_DIR="${DATA_DIR}/decode-candidate"
DECODE_LOCK_DIR="${DATA_DIR}/decode-lock"
DECODE_LOCK_FILE="${DECODE_LOCK_DIR}/concurrency.lock"
DECODE_PIN_FILE="${DECODE_PIN_DIR}/wmbusmeters-approved-image"
DECODE_CANDIDATE_FILE="${DECODE_CANDIDATE_DIR}/wmbusmeters-candidate-image"

decode_nologin_shell() {
    if [[ -x /usr/sbin/nologin ]]; then
        printf '%s\n' "/usr/sbin/nologin"
        return 0
    fi
    if [[ -x /sbin/nologin ]]; then
        printf '%s\n' "/sbin/nologin"
        return 0
    fi
    fail "A nologin shell is required at /usr/sbin/nologin or /sbin/nologin."
}

decode_user_groups() {
    local user="$1"
    id -nG "${user}"
}

decode_has_group() {
    local user="$1" group="$2" item
    for item in $(decode_user_groups "${user}"); do
        [[ "${item}" == "${group}" ]] && return 0
    done
    return 1
}

decode_refuse_docker_group() {
    local user="$1"
    if getent group docker >/dev/null 2>&1 && decode_has_group "${user}" docker; then
        fail "${user} is a member of group docker. Decode accounts must stay outside docker."
    fi
}

decode_group_gid() {
    getent group "$1" | awk -F: '{print $3}'
}

decode_user_field() {
    local user="$1" field="$2"
    getent passwd "${user}" | awk -F: -v field="${field}" '{print $field}'
}

decode_password_hash() {
    local user="$1" hash
    hash="$(getent shadow "${user}" | awk -F: '{print $2}')"
    [[ -n "${hash}" ]] || fail "Cannot read password state of ${user}."
    printf '%s\n' "${hash}"
}

decode_password_is_locked() {
    local hash="$1"
    [[ "${hash}" == "!"* || "${hash}" == "*" ]]
}

decode_require_locked_password() {
    local user="$1" hash
    hash="$(decode_password_hash "${user}")"
    decode_password_is_locked "${hash}" \
        || fail "User ${user} does not have a locked password."
}

decode_require_group_set() {
    local user="$1"
    shift
    local item group allowed required
    for required in "${user}" "$@"; do
        decode_has_group "${user}" "${required}" \
            || fail "User ${user} is missing required group ${required}."
    done
    for item in $(decode_user_groups "${user}"); do
        allowed=0
        if [[ "${item}" == "${user}" ]]; then
            allowed=1
        fi
        for group in "$@"; do
            [[ "${item}" == "${group}" ]] && allowed=1
        done
        [[ "${allowed}" -eq 1 ]] || fail "${user} has unexpected group ${item}."
    done
}

# Refuse before any mutation when a reserved name or numeric ID is already used
# by a different account or group.
decode_preflight_group() {
    local name="$1" gid="$2"
    local existing_gid="" existing_name=""
    local name_entry="" gid_entry=""
    local name_status=0 gid_status=0

    name_entry="$(getent group "${name}")" || name_status=$?
    if [[ "${name_status}" -eq 0 ]]; then
        [[ -n "${name_entry}" ]] || fail "getent group ${name} returned an empty entry."
        existing_gid="$(printf '%s\n' "${name_entry}" | awk -F: '{print $3}')"
        [[ "${existing_gid}" == "${gid}" ]] \
            || fail "Group ${name} exists with GID ${existing_gid}, expected ${gid}."
    elif [[ "${name_status}" -ne 2 ]]; then
        fail "getent group ${name} failed with status ${name_status}."
    fi

    gid_entry="$(getent group "${gid}")" || gid_status=$?
    if [[ "${gid_status}" -eq 0 ]]; then
        [[ -n "${gid_entry}" ]] || fail "getent group ${gid} returned an empty entry."
        existing_name="$(printf '%s\n' "${gid_entry}" | awk -F: '{print $1}')"
        [[ -n "${existing_name}" ]] || fail "getent group ${gid} returned an empty name."
        [[ "${existing_name}" == "${name}" ]] \
            || fail "GID ${gid} already belongs to group ${existing_name}."
    elif [[ "${gid_status}" -ne 2 ]]; then
        fail "getent group ${gid} failed with status ${gid_status}."
    fi
}

decode_preflight_user() {
    local name="$1" uid="$2" gid="$3" shell="$4"
    shift 4
    local existing_uid existing_gid existing_shell existing_home existing_name primary_group
    if getent passwd "${name}" >/dev/null 2>&1; then
        existing_uid="$(decode_user_field "${name}" 3)"
        existing_gid="$(decode_user_field "${name}" 4)"
        existing_shell="$(decode_user_field "${name}" 7)"
        existing_home="$(decode_user_field "${name}" 6)"
        [[ "${existing_uid}" == "${uid}" ]] \
            || fail "User ${name} exists with UID ${existing_uid}, expected ${uid}."
        [[ "${existing_gid}" == "${gid}" ]] \
            || fail "User ${name} exists with GID ${existing_gid}, expected ${gid}."
        primary_group="$(getent group "${existing_gid}" | awk -F: '{print $1}')"
        [[ "${primary_group}" == "${name}" ]] \
            || fail "User ${name} has primary group ${primary_group:-<missing>}, expected ${name}."
        [[ "${existing_shell}" == "${shell}" ]] \
            || fail "User ${name} exists with shell ${existing_shell}, expected ${shell}."
        [[ "${existing_home}" == "${DECODE_HOME_DIR}" ]] \
            || fail "User ${name} exists with home ${existing_home}, expected ${DECODE_HOME_DIR}."
        decode_require_locked_password "${name}"
        decode_refuse_docker_group "${name}"
        decode_require_group_set "${name}" "$@"
    fi
    local uid_entry="" uid_status=0
    uid_entry="$(getent passwd "${uid}")" || uid_status=$?
    if [[ "${uid_status}" -eq 0 ]]; then
        [[ -n "${uid_entry}" ]] || fail "getent passwd ${uid} returned an empty entry."
        existing_name="$(printf '%s\n' "${uid_entry}" | awk -F: '{print $1}')"
        [[ -n "${existing_name}" ]] || fail "getent passwd ${uid} returned an empty name."
        [[ "${existing_name}" == "${name}" ]] \
            || fail "UID ${uid} already belongs to user ${existing_name}."
    elif [[ "${uid_status}" -ne 2 ]]; then
        fail "getent passwd ${uid} failed with status ${uid_status}."
    fi
}

decode_preflight_identities() {
    local shell
    shell="$(decode_nologin_shell)"
    print_section "Reserved decode identities"
    decode_preflight_group "${DECODE_LAUNCHER_USER}" "${DECODE_LAUNCHER_UID}"
    decode_preflight_group "${DECODE_OFFLINE_USER}" "${DECODE_OFFLINE_UID}"
    decode_preflight_group "${DECODE_WORKER_USER}" "${DECODE_WORKER_UID}"
    decode_preflight_group "${DECODE_D5_USER}" "${DECODE_D5_UID}"
    decode_preflight_group "${DECODE_PIN_GROUP}" "${DECODE_PIN_GID}"
    decode_preflight_group "${DECODE_CANDIDATE_GROUP}" "${DECODE_CANDIDATE_GID}"
    decode_preflight_group "${DECODE_HELPER_GROUP}" "${DECODE_HELPER_GID}"
    decode_preflight_user "${DECODE_LAUNCHER_USER}" "${DECODE_LAUNCHER_UID}" "${DECODE_LAUNCHER_UID}" "${shell}" \
        "${DECODE_PIN_GROUP}" "${DECODE_HELPER_GROUP}" "${DECODE_WORKER_USER}"
    decode_preflight_user "${DECODE_OFFLINE_USER}" "${DECODE_OFFLINE_UID}" "${DECODE_OFFLINE_UID}" "${shell}" \
        "${DECODE_CANDIDATE_GROUP}" "${DECODE_HELPER_GROUP}" "${DECODE_D5_USER}"
    decode_preflight_user "${DECODE_WORKER_USER}" "${DECODE_WORKER_UID}" "${DECODE_WORKER_UID}" "${shell}" \
        "${DECODE_PIN_GROUP}"
    decode_preflight_user "${DECODE_D5_USER}" "${DECODE_D5_UID}" "${DECODE_D5_UID}" "${shell}" \
        "${DECODE_CANDIDATE_GROUP}"
    ok "Reserved UID and GID values are available or already match."
}

decode_group_has_member() {
    local member="$1"
    shift
    local item
    for item in "$@"; do
        [[ "${item}" == "${member}" ]] && return 0
    done
    return 1
}

decode_collect_group_members() {
    local name="$1" gid="$2"
    local listed user primary
    local -a listed_members=()
    declare -A seen=()
    listed="$(getent group "${name}" | awk -F: '{print $4}')"
    if [[ -n "${listed}" ]]; then
        IFS=',' read -r -a listed_members <<< "${listed}"
        for user in "${listed_members[@]}"; do
            [[ -n "${user}" ]] || continue
            seen["${user}"]=1
        done
    fi
    while IFS=: read -r user _ _ primary _; do
        [[ "${primary}" == "${gid}" ]] || continue
        seen["${user}"]=1
    done < <(getent passwd)
    printf '%s\n' "${!seen[@]}"
}

decode_preflight_primary_gid_members() {
    local name="$1" gid="$2"
    shift 2
    local user primary allowed allowed_member
    while IFS=: read -r user _ _ primary _; do
        [[ "${primary}" == "${gid}" ]] || continue
        allowed=0
        for allowed_member in "$@"; do
            [[ "${user}" == "${allowed_member}" ]] && allowed=1
        done
        [[ "${allowed}" -eq 1 ]] \
            || fail "Account ${user} has primary GID ${gid} reserved for ${name}."
    done < <(getent passwd)
}

decode_preflight_shared_group() {
    local name="$1" gid="$2"
    shift 2
    local member allowed allowed_member
    local -a members=()
    decode_preflight_primary_gid_members "${name}" "${gid}" "$@"
    if ! getent group "${name}" >/dev/null 2>&1; then
        return 0
    fi
    mapfile -t members < <(decode_collect_group_members "${name}" "${gid}")
    for member in "${members[@]}"; do
        [[ -n "${member}" ]] || continue
        allowed=0
        for allowed_member in "$@"; do
            [[ "${member}" == "${allowed_member}" ]] && allowed=1
        done
        [[ "${allowed}" -eq 1 ]] \
            || fail "Group ${name} has unexpected member ${member}."
    done
    for allowed_member in "$@"; do
        if getent passwd "${allowed_member}" >/dev/null 2>&1; then
            decode_group_has_member "${allowed_member}" "${members[@]}" \
                || fail "Group ${name} is missing required member ${allowed_member}."
        fi
    done
}

decode_preflight_shared_groups() {
    print_section "Shared decode group membership"
    decode_preflight_shared_group "${DECODE_PIN_GROUP}" "${DECODE_PIN_GID}" \
        "${DECODE_LAUNCHER_USER}" "${DECODE_WORKER_USER}"
    decode_preflight_shared_group "${DECODE_CANDIDATE_GROUP}" "${DECODE_CANDIDATE_GID}" \
        "${DECODE_OFFLINE_USER}" "${DECODE_D5_USER}"
    decode_preflight_shared_group "${DECODE_HELPER_GROUP}" "${DECODE_HELPER_GID}" \
        "${DECODE_LAUNCHER_USER}" "${DECODE_OFFLINE_USER}"
    ok "Shared decode groups have only the allowed members."
}

decode_preflight_owned_dir() {
    local path="$1" owner="$2" group="$3" mode="$4"
    local current_owner current_group current_mode
    [[ "${path}" == /* && "${path}" != "/" && "${path}" != *..* ]] || fail "Unsafe directory path: ${path}"
    if ! path_present "${path}"; then
        return 0
    fi
    [[ ! -L "${path}" ]] || fail "${path} is a symlink. Refusing to use it."
    [[ -d "${path}" ]] || fail "${path} exists and is not a directory."
    [[ "$(cd -- "${path}" && pwd -P)" == "${path}" ]] || fail "${path} is not a canonical path."
    current_owner="$(file_owner "${path}")"
    current_group="$(stat -c '%g' "${path}")"
    current_mode="$(file_mode "${path}")"
    [[ "${current_owner}" == "${owner}" ]] \
        || fail "${path} is owned by uid ${current_owner}, expected ${owner}."
    [[ "${current_group}" == "${group}" ]] \
        || fail "${path} has group ${current_group}, expected ${group}."
    [[ "${current_mode}" == "${mode}" ]] \
        || fail "${path} has mode ${current_mode}, expected ${mode}."
}

decode_preflight_layout() {
    print_section "Existing decode layout"
    decode_preflight_owned_dir "${DECODE_HELPER_DIR}" 0 "${DECODE_HELPER_GID}" 750
    decode_preflight_owned_dir "${DECODE_PRODUCTION_DIR}" "${DECODE_LAUNCHER_UID}" "${DECODE_WORKER_UID}" 750
    decode_preflight_owned_dir "${DECODE_OFFLINE_DIR}" "${DECODE_OFFLINE_UID}" "${DECODE_D5_UID}" 750
    decode_preflight_owned_dir "${DECODE_PIN_DIR}" 0 "${DECODE_PIN_GID}" 750
    decode_preflight_owned_dir "${DECODE_CANDIDATE_DIR}" 0 "${DECODE_CANDIDATE_GID}" 750
    decode_preflight_owned_dir "${DECODE_LOCK_DIR}" 0 "${DECODE_HELPER_GID}" 750
    if path_present "${DECODE_LOCK_FILE}"; then
        decode_verify_lock_file "${DECODE_LOCK_FILE}"
    fi
    ok "Existing decode directories and lock are acceptable or absent."
}

decode_ensure_group() {
    local name="$1" gid="$2"
    if getent group "${name}" >/dev/null 2>&1; then
        info "Group ${name} already exists with GID ${gid}."
        return 0
    fi
    groupadd --system --gid "${gid}" "${name}"
    info "Created group ${name} (${gid})."
}

decode_ensure_user() {
    local name="$1" uid="$2" gid="$3" comment="$4" extra_groups="$5" shell
    shell="$(decode_nologin_shell)"
    if getent passwd "${name}" >/dev/null 2>&1; then
        info "User ${name} already exists with UID ${uid}."
        return 0
    fi
    useradd --system \
        --uid "${uid}" \
        --gid "${gid}" \
        --groups "${extra_groups}" \
        --home-dir "${DECODE_HOME_DIR}" \
        --no-create-home \
        --shell "${shell}" \
        --comment "${comment}" \
        "${name}"
    passwd -l "${name}" >/dev/null
    decode_require_locked_password "${name}"
    info "Created system user ${name} (${uid}:${gid})."
}

decode_prepare_accounts() {
    local shell
    shell="$(decode_nologin_shell)"
    print_section "Decode accounts and groups"
    decode_ensure_group "${DECODE_LAUNCHER_USER}" "${DECODE_LAUNCHER_UID}"
    decode_ensure_group "${DECODE_OFFLINE_USER}" "${DECODE_OFFLINE_UID}"
    decode_ensure_group "${DECODE_WORKER_USER}" "${DECODE_WORKER_UID}"
    decode_ensure_group "${DECODE_D5_USER}" "${DECODE_D5_UID}"
    decode_ensure_group "${DECODE_PIN_GROUP}" "${DECODE_PIN_GID}"
    decode_ensure_group "${DECODE_CANDIDATE_GROUP}" "${DECODE_CANDIDATE_GID}"
    decode_ensure_group "${DECODE_HELPER_GROUP}" "${DECODE_HELPER_GID}"
    decode_ensure_user "${DECODE_LAUNCHER_USER}" "${DECODE_LAUNCHER_UID}" "${DECODE_LAUNCHER_UID}" \
        "SJV decode launcher" "${DECODE_PIN_GROUP},${DECODE_HELPER_GROUP},${DECODE_WORKER_USER}"
    decode_ensure_user "${DECODE_OFFLINE_USER}" "${DECODE_OFFLINE_UID}" "${DECODE_OFFLINE_UID}" \
        "SJV offline decode launcher" "${DECODE_CANDIDATE_GROUP},${DECODE_HELPER_GROUP},${DECODE_D5_USER}"
    decode_ensure_user "${DECODE_WORKER_USER}" "${DECODE_WORKER_UID}" "${DECODE_WORKER_UID}" \
        "SJV decode worker client" "${DECODE_PIN_GROUP}"
    decode_ensure_user "${DECODE_D5_USER}" "${DECODE_D5_UID}" "${DECODE_D5_UID}" \
        "SJV D5 decode client" "${DECODE_CANDIDATE_GROUP}"
    decode_require_locked_password "${DECODE_LAUNCHER_USER}"
    decode_require_locked_password "${DECODE_OFFLINE_USER}"
    decode_require_locked_password "${DECODE_WORKER_USER}"
    decode_require_locked_password "${DECODE_D5_USER}"
    decode_require_group_set "${DECODE_LAUNCHER_USER}" "${DECODE_PIN_GROUP}" "${DECODE_HELPER_GROUP}" "${DECODE_WORKER_USER}"
    decode_require_group_set "${DECODE_OFFLINE_USER}" "${DECODE_CANDIDATE_GROUP}" "${DECODE_HELPER_GROUP}" "${DECODE_D5_USER}"
    decode_require_group_set "${DECODE_WORKER_USER}" "${DECODE_PIN_GROUP}"
    decode_require_group_set "${DECODE_D5_USER}" "${DECODE_CANDIDATE_GROUP}"
    decode_refuse_docker_group "${DECODE_LAUNCHER_USER}"
    decode_refuse_docker_group "${DECODE_OFFLINE_USER}"
    decode_refuse_docker_group "${DECODE_WORKER_USER}"
    decode_refuse_docker_group "${DECODE_D5_USER}"
    [[ "$(decode_user_field "${DECODE_LAUNCHER_USER}" 7)" == "${shell}" ]] \
        || fail "${DECODE_LAUNCHER_USER} shell changed during installation."
    ok "Decode accounts and groups are in place."
}

decode_ensure_owned_dir() {
    local path="$1" owner="$2" group="$3" mode="$4"
    local current_owner current_group current_mode
    [[ "${path}" == /* && "${path}" != "/" && "${path}" != *..* ]] || fail "Unsafe directory path: ${path}"
    [[ ! -L "${path}" ]] || fail "${path} is a symlink. Refusing to use it."
    if [[ ! -e "${path}" ]]; then
        install -d -m "${mode}" -o "${owner}" -g "${group}" "${path}"
        info "Created ${path} (${owner}:${group} mode ${mode})."
        return 0
    fi
    [[ -d "${path}" ]] || fail "${path} exists and is not a directory."
    [[ "$(cd -- "${path}" && pwd -P)" == "${path}" ]] || fail "${path} is not a canonical path."
    current_owner="$(file_owner "${path}")"
    current_group="$(stat -c '%g' "${path}")"
    current_mode="$(file_mode "${path}")"
    [[ "${current_owner}" == "${owner}" ]] \
        || fail "${path} is owned by uid ${current_owner}, expected ${owner}."
    [[ "${current_group}" == "${group}" ]] \
        || fail "${path} has group ${current_group}, expected ${group}."
    [[ "${current_mode}" == "${mode}" ]] \
        || fail "${path} has mode ${current_mode}, expected ${mode}."
}

decode_prepare_directories() {
    print_section "Decode directories"
    decode_ensure_owned_dir "${DECODE_HELPER_DIR}" 0 "${DECODE_HELPER_GID}" 750
    decode_ensure_owned_dir "${DECODE_PRODUCTION_DIR}" "${DECODE_LAUNCHER_UID}" "${DECODE_WORKER_UID}" 750
    decode_ensure_owned_dir "${DECODE_OFFLINE_DIR}" "${DECODE_OFFLINE_UID}" "${DECODE_D5_UID}" 750
    decode_ensure_owned_dir "${DECODE_PIN_DIR}" 0 "${DECODE_PIN_GID}" 750
    decode_ensure_owned_dir "${DECODE_CANDIDATE_DIR}" 0 "${DECODE_CANDIDATE_GID}" 750
    decode_ensure_owned_dir "${DECODE_LOCK_DIR}" 0 "${DECODE_HELPER_GID}" 750
    if path_present "${DECODE_PIN_FILE}"; then
        info "Production pin file already exists and was not changed."
    else
        info "Production pin file was not created. Production decode stays fail-closed."
    fi
    if path_present "${DECODE_CANDIDATE_FILE}"; then
        info "Candidate image file already exists and was not changed."
    else
        info "Candidate image file was not created. D2 writes it later."
    fi
    ok "Decode directories are in place."
}

decode_verify_lock_file() {
    local path="$1" owner group mode nlink
    [[ ! -L "${path}" ]] || fail "${path} is a symlink. Refusing to replace it."
    [[ -f "${path}" ]] || fail "${path} is not a regular file."
    [[ "$(cd -- "$(dirname "${path}")" && pwd -P)/$(basename "${path}")" == "${path}" ]] \
        || fail "${path} is not a canonical path."
    owner="$(file_owner "${path}")"
    group="$(stat -c '%g' "${path}")"
    mode="$(file_mode "${path}")"
    nlink="$(stat -c '%h' "${path}")"
    [[ "${owner}" == "0" ]] || fail "${path} is owned by uid ${owner}, expected 0."
    [[ "${group}" == "${DECODE_HELPER_GID}" ]] \
        || fail "${path} has group ${group}, expected ${DECODE_HELPER_GID}."
    [[ "${mode}" == "660" ]] || fail "${path} has mode ${mode}, expected 660."
    [[ "${nlink}" == "1" ]] || fail "${path} has ${nlink} links, expected 1."
}

decode_prepare_lock() {
    print_section "Shared decode lock"
    if path_present "${DECODE_LOCK_FILE}"; then
        decode_verify_lock_file "${DECODE_LOCK_FILE}"
        info "Lock ${DECODE_LOCK_FILE} already matches root:${DECODE_HELPER_GID} mode 660."
        return 0
    fi
    if ! (umask 117 && set -o noclobber && : > "${DECODE_LOCK_FILE}"); then
        decode_verify_lock_file "${DECODE_LOCK_FILE}"
        return 0
    fi
    chown "0:${DECODE_HELPER_GID}" "${DECODE_LOCK_FILE}"
    chmod 660 "${DECODE_LOCK_FILE}"
    decode_verify_lock_file "${DECODE_LOCK_FILE}"
    info "Created ${DECODE_LOCK_FILE} (root:${DECODE_HELPER_GID} mode 660)."
}

decode_require_checkout() {
    local app="${DECODE_CHECKOUT_APP}"
    [[ -d "${app}" && ! -L "${app}" ]] \
        || fail "Decode launcher sources are missing at ${app}."
    [[ "$(cd -- "${app}" && pwd -P)" == "${app}" ]] \
        || fail "${app} is not a canonical path."
    [[ -f "${app}/decode_launcher/__main__.py" && ! -L "${app}/decode_launcher/__main__.py" ]] \
        || fail "decode_launcher is missing under ${app}."
    [[ -x /usr/bin/python3 ]] || fail "/usr/bin/python3 is required to run the decode units."
}

decode_layout_prepare() {
    decode_preflight_identities
    decode_preflight_shared_groups
    decode_preflight_layout
    decode_prepare_accounts
    decode_prepare_directories
    decode_prepare_lock
}
