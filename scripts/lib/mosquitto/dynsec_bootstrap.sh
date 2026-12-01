#!/usr/bin/env bash
# Dynamic Security bootstrap helpers (M1.2b). Sourced by init-mosquitto-dynsec.sh.
# Hashes passwords with mosquitto_passwd -H sha512-pbkdf2 -U inside the pinned
# MOSQUITTO_IMAGE. Plaintext must never appear in argv, Docker -e, or logs.

DYNSEC_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly DYNSEC_LIB_DIR
readonly DYNSEC_ASSEMBLE_PY="${DYNSEC_LIB_DIR}/dynsec_assemble.py"
readonly DYNSEC_VALIDATE_PY="${DYNSEC_LIB_DIR}/dynsec_validate.py"
readonly DYNSEC_JSON_NAME="dynamic-security.json"
# Exact approved pin only. Prefix / alternate digests are refused.
readonly DYNSEC_APPROVED_IMAGE="docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98"

# Populated for the current bootstrap run; cleared by cleanup.
DYNSEC_WORK_DIR=""
DYNSEC_STAGED_FILE=""
# When set, MOSQUITTO_DIR/data was temporarily reowned to root:1883 so uid 1883
# cannot replace staging entries during create/validate/chown/ln.
DYNSEC_DATA_DIR=""
DYNSEC_DATA_DIR_SEIZED=0
DYNSEC_DATA_DIR_RESTORE_OWNER=""

dynsec_bootstrap_cleanup() {
    # Cleanup must always reach ownership restore. Individual rm failures are
    # recorded but must not abort the function before dynsec_restore_data_dir.
    local dir="${DYNSEC_WORK_DIR}" staged="${DYNSEC_STAGED_FILE}" file
    local data="${DYNSEC_DATA_DIR}" seized="${DYNSEC_DATA_DIR_SEIZED}"
    local cleanup_rc=0
    DYNSEC_WORK_DIR=""
    DYNSEC_STAGED_FILE=""

    case "${staged}" in
        */.dynamic-security.json.staging.*)
            if [[ -f "${staged}" || -L "${staged}" ]]; then
                if ! rm -f -- "${staged}"; then
                    error "Failed to remove dynsec staging path: ${staged}"
                    cleanup_rc=1
                fi
            fi
            ;;
    esac

    if [[ -n "${dir}" && "${dir}" == /dev/shm/sjv-dynsec.* && -d "${dir}" && ! -L "${dir}" ]]; then
        # No rm -rf: delete regular files then the empty directory.
        shopt -s nullglob
        for file in "${dir}"/* "${dir}"/.[!.]* "${dir}"/..?*; do
            [[ -e "${file}" || -L "${file}" ]] || continue
            [[ -f "${file}" || -L "${file}" ]] || continue
            if ! rm -f -- "${file}"; then
                error "Failed to remove dynsec work file: ${file}"
                cleanup_rc=1
            fi
        done
        shopt -u nullglob
        if ! rmdir -- "${dir}" 2>/dev/null; then
            # Directory may be non-empty after a partial rm failure; keep going.
            if [[ -d "${dir}" ]]; then
                error "Failed to remove dynsec work directory: ${dir}"
                cleanup_rc=1
            fi
        fi
    fi

    # Always attempt directory ownership restore if this run seized it.
    if [[ "${seized}" -eq 1 ]]; then
        DYNSEC_DATA_DIR="${data}"
        DYNSEC_DATA_DIR_SEIZED=1
        # DYNSEC_DATA_DIR_RESTORE_OWNER must remain set until restore verifies.
        if ! dynsec_restore_data_dir; then
            error "CRITICAL: mosquitto data directory ownership was not restored to 1883:1883 mode 700."
            error "Directory: ${data:-unknown}"
            error "Manual fix before starting Mosquitto: chown 1883:1883 ${data:-/path/to/mosquitto/data} && chmod 700 ${data:-/path/to/mosquitto/data}"
            exit 1
        fi
    fi

    if [[ "${cleanup_rc}" -ne 0 ]]; then
        error "Dynsec bootstrap cleanup reported errors."
        return 1
    fi
    return 0
}

dynsec_require_tools() {
    require_command python3
    require_command docker
    require_command findmnt
    require_command mktemp
    require_command flock
    require_command ln
    require_command install
    [[ -f "${DYNSEC_ASSEMBLE_PY}" && ! -L "${DYNSEC_ASSEMBLE_PY}" ]] \
        || fail "Missing assembler: ${DYNSEC_ASSEMBLE_PY}"
    [[ -f "${DYNSEC_VALIDATE_PY}" && ! -L "${DYNSEC_VALIDATE_PY}" ]] \
        || fail "Missing validator: ${DYNSEC_VALIDATE_PY}"
}

# /dev/shm must be a real tmpfs. Never fall back to disk-backed /tmp.
dynsec_require_tmpfs_shm() {
    local fstype
    [[ -d /dev/shm && ! -L /dev/shm ]] || fail "/dev/shm is missing. Dynsec bootstrap requires tmpfs."
    fstype="$(findmnt -T /dev/shm -n -o FSTYPE 2>/dev/null || true)"
    [[ "${fstype}" == "tmpfs" ]] || fail "/dev/shm is not tmpfs (found ${fstype:-unknown}). Refusing disk-backed workdir."
}

dynsec_make_work_dir() {
    local dir
    dynsec_require_tmpfs_shm
    dir="$(mktemp -d /dev/shm/sjv-dynsec.XXXXXX)"
    [[ -n "${dir}" && -d "${dir}" && ! -L "${dir}" ]] || fail "Unable to create tmpfs work directory."
    chmod 700 "${dir}"
    [[ "$(file_mode "${dir}")" == "700" ]] || fail "Work directory mode must be 700."
    DYNSEC_WORK_DIR="${dir}"
}

dynsec_assert_pinned_image() {
    local image="$1"
    [[ "${image}" == "${DYNSEC_APPROVED_IMAGE}" ]] \
        || fail "MOSQUITTO_IMAGE must be exactly ${DYNSEC_APPROVED_IMAGE}."
}

# Reject secrets that cannot safely use username:password for mosquitto_passwd -U.
dynsec_assert_password_safe() {
    local key="$1" value="$2"
    if [[ -z "${value}" ]] || env_is_placeholder "${value}"; then
        fail "${key} is missing or still a placeholder. Refusing to bootstrap."
    fi
    if [[ "${value}" == *$'\n'* || "${value}" == *$'\r'* ]]; then
        fail "${key} contains a newline and cannot be used with mosquitto_passwd -U."
    fi
    if [[ "${value}" == *:* ]]; then
        fail "${key} contains ':' and cannot be used with mosquitto_passwd -U."
    fi
}

dynsec_load_operational_secrets() {
    local key
    for key in MQTT_ADMIN_USER MQTT_COLLECTOR_USER MQTT_HEALTHCHECK_USER \
        MQTT_ADMIN_PASSWORD MQTT_COLLECTOR_PASSWORD MQTT_HEALTHCHECK_PASSWORD \
        MOSQUITTO_IMAGE; do
        [[ -n "${RUNTIME_ENV[${key}]:-}" ]] || fail "Runtime .env is missing ${key}."
    done
    dynsec_assert_pinned_image "${RUNTIME_ENV[MOSQUITTO_IMAGE]}"
    dynsec_assert_password_safe MQTT_ADMIN_PASSWORD "${RUNTIME_ENV[MQTT_ADMIN_PASSWORD]}"
    dynsec_assert_password_safe MQTT_COLLECTOR_PASSWORD "${RUNTIME_ENV[MQTT_COLLECTOR_PASSWORD]}"
    dynsec_assert_password_safe MQTT_HEALTHCHECK_PASSWORD "${RUNTIME_ENV[MQTT_HEALTHCHECK_PASSWORD]}"
}

dynsec_target_path() {
    printf '%s\n' "${MOSQUITTO_DIR}/data/${DYNSEC_JSON_NAME}"
}

dynsec_assert_data_layout() {
    local data="${MOSQUITTO_DIR}/data" owner mode
    [[ "${MOSQUITTO_DIR}" == /* && "${MOSQUITTO_DIR}" != *..* ]] || fail "Unsafe MOSQUITTO_DIR."
    [[ -d "${MOSQUITTO_DIR}" && ! -L "${MOSQUITTO_DIR}" ]] \
        || fail "Mosquitto directory is missing. Run ./scripts/init.sh."
    [[ -d "${data}" && ! -L "${data}" ]] \
        || fail "Mosquitto data directory is missing or is a symlink. Run ./scripts/init.sh."
    [[ "$(cd -- "${data}" && pwd -P)" == "${data}" ]] \
        || fail "Mosquitto data directory is not a canonical path."
    owner="$(file_owner "${data}")"
    mode="$(file_mode "${data}")"
    [[ "${mode}" == "700" ]] || fail "Mosquitto data directory has mode ${mode}. It must be 700."
    if [[ "${EUID}" -eq 0 ]]; then
        if [[ "${owner}" != "1883" ]]; then
            fail "Mosquitto data directory must be owned by uid 1883 (found ${owner}). If a previous dynsec bootstrap was interrupted, restore with: chown 1883:1883 ${data} && chmod 700 ${data}"
        fi
        [[ "$(stat -c %g "${data}")" == "1883" ]] || fail "Mosquitto data directory must be owned by gid 1883."
    else
        if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
            [[ "${owner}" == "${EUID}" || "${owner}" == "1883" ]] \
                || fail "Mosquitto data directory has unexpected owner uid ${owner}."
        else
            fail "Dynsec bootstrap must run as root so ownership can be set to root:1883."
        fi
    fi
}

# Temporarily make MOSQUITTO_DIR/data root-owned (mode 0700, group 1883) so uid
# 1883 cannot create/replace/unlink entries while staging is built and installed.
# Production requires root. Test mode without root records the seize for API
# symmetry but cannot exclude same-UID writers.
#
# SEIZED/RESTORE flags are set before the first ownership mutation so a partial
# failure still triggers EXIT cleanup restore.
dynsec_seize_data_dir() {
    local data="${MOSQUITTO_DIR}/data" owner group mode
    [[ -d "${data}" && ! -L "${data}" ]] \
        || fail "Mosquitto data directory is missing or is a symlink; cannot seize."
    [[ "$(cd -- "${data}" && pwd -P)" == "${data}" ]] \
        || fail "Mosquitto data directory is not a canonical path; cannot seize."
    mode="$(file_mode "${data}")"
    [[ "${mode}" == "700" ]] || fail "Refusing to seize data directory with mode ${mode}."
    owner="$(file_owner "${data}")"
    group="$(stat -c %g "${data}")"

    # SJV_TEST_SEIZE_AS_ROOT=1 (test mode only) exercises the production seize
    # path with ownership shims; production never sets this variable.
    if [[ "${EUID}" -eq 0 || ( "${SJV_TEST_MODE}" -eq 1 && "${SJV_TEST_SEIZE_AS_ROOT:-0}" == "1" ) ]]; then
        [[ "${owner}" == "1883" && "${group}" == "1883" ]] \
            || fail "Refusing to seize data directory owned by ${owner}:${group}; expected 1883:1883."
        # Mark restore intent before mutating ownership.
        DYNSEC_DATA_DIR="${data}"
        DYNSEC_DATA_DIR_RESTORE_OWNER="1883:1883"
        DYNSEC_DATA_DIR_SEIZED=1
        if ! chown root:1883 "${data}"; then
            fail "chown root:1883 ${data} failed during seize."
        fi
        if ! chmod 700 "${data}"; then
            fail "chmod 700 ${data} failed during seize."
        fi
        owner="$(file_owner "${data}")"
        group="$(stat -c %g "${data}")"
        mode="$(file_mode "${data}")"
        [[ "${owner}" == "0" && "${group}" == "1883" && "${mode}" == "700" ]] \
            || fail "Failed to seize mosquitto data directory as root:1883 mode 700."
        return 0
    fi

    if [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        [[ "${owner}" == "${EUID}" || "${owner}" == "1883" ]] \
            || fail "Refusing to seize data directory owned by uid ${owner} in test mode."
        DYNSEC_DATA_DIR="${data}"
        DYNSEC_DATA_DIR_SEIZED=1
        DYNSEC_DATA_DIR_RESTORE_OWNER=""
        return 0
    fi

    fail "Dynsec bootstrap must run as root to seize the mosquitto data directory."
}

# Restore data directory ownership after staging install (or on cleanup).
# Mode 700 is enforced while root still owns the directory, then ownership is
# returned to 1883:1883. Clears the seize flag only after successful verification.
dynsec_restore_data_dir() {
    local data="${DYNSEC_DATA_DIR}" wanted="${DYNSEC_DATA_DIR_RESTORE_OWNER}"
    local owner group mode
    if [[ "${DYNSEC_DATA_DIR_SEIZED}" -ne 1 ]]; then
        return 0
    fi

    if [[ -z "${wanted}" ]]; then
        # Test mode without root: nothing to restore.
        DYNSEC_DATA_DIR_SEIZED=0
        DYNSEC_DATA_DIR=""
        DYNSEC_DATA_DIR_RESTORE_OWNER=""
        return 0
    fi
    if [[ -z "${data}" || "${data}" != */mosquitto/data ]]; then
        error "Refusing to restore unexpected dynsec data path: ${data:-empty}"
        return 1
    fi
    if [[ -L "${data}" || ! -d "${data}" ]]; then
        error "Mosquitto data directory missing or became a symlink during restore: ${data}"
        return 1
    fi
    if [[ "${EUID}" -ne 0 && ! ( "${SJV_TEST_MODE}" -eq 1 && "${SJV_TEST_SEIZE_AS_ROOT:-0}" == "1" ) ]]; then
        error "Cannot restore ${data} to ${wanted} without root."
        return 1
    fi
    # Keep mode 700 while still root-owned, then hand ownership back to 1883.
    if ! chmod 700 "${data}"; then
        error "chmod 700 ${data} failed before ownership restore."
        return 1
    fi
    mode="$(file_mode "${data}")"
    if [[ "${mode}" != "700" ]]; then
        error "Data directory mode is ${mode} before chown; expected 700."
        return 1
    fi
    if ! chown "${wanted}" "${data}"; then
        error "chown ${wanted} ${data} failed."
        return 1
    fi
    owner="$(file_owner "${data}")"
    group="$(stat -c %g "${data}")"
    mode="$(file_mode "${data}")"
    if [[ "${owner}:${group}" != "${wanted}" || "${mode}" != "700" ]]; then
        error "Post-restore state of ${data} is ${owner}:${group} mode ${mode}; expected ${wanted} mode 700."
        return 1
    fi
    DYNSEC_DATA_DIR_SEIZED=0
    DYNSEC_DATA_DIR=""
    DYNSEC_DATA_DIR_RESTORE_OWNER=""
    return 0
}

# True when the data directory is not writable by uid 1883 (production seize).
dynsec_data_dir_excludes_broker_uid() {
    local data="${MOSQUITTO_DIR}/data" owner mode
    [[ -d "${data}" && ! -L "${data}" ]] || return 1
    owner="$(file_owner "${data}")"
    mode="$(file_mode "${data}")"
    [[ "${mode}" == "700" ]] || return 1
    # Owner root and mode 0700 => uid 1883 has no write even when gid is 1883.
    [[ "${owner}" == "0" ]] || return 1
    return 0
}

# Validate without printing document contents. Passwords are never forwarded.
dynsec_validate_file() {
    local path="$1"
    python3 "${DYNSEC_VALIDATE_PY}" "${path}" \
        --expect-user "admin=${RUNTIME_ENV[MQTT_ADMIN_USER]}" \
        --expect-user "collector=${RUNTIME_ENV[MQTT_COLLECTOR_USER]}" \
        --expect-user "healthcheck=${RUNTIME_ENV[MQTT_HEALTHCHECK_USER]}"
}

dynsec_existing_target_decision() {
    local target="$1"
    if [[ -L "${target}" ]]; then
        fail "${target} is a symlink. Refusing to replace or follow it."
    fi
    if [[ ! -e "${target}" ]]; then
        return 1
    fi
    if [[ ! -f "${target}" ]]; then
        fail "${target} exists and is not a regular file. Refusing to replace it."
    fi
    if [[ ! -s "${target}" ]]; then
        fail "${target} exists but is empty. Refusing to overwrite it."
    fi
    if dynsec_validate_file "${target}" >/dev/null; then
        return 0
    fi
    fail "${target} exists but does not satisfy the SJV dynsec contract. Refusing to overwrite it."
}

# Run mosquitto_passwd -H sha512-pbkdf2 -U on a file inside the pinned image.
# Delegates to docker.sh so Docker stays outside this library.
dynsec_docker_passwd_u() {
    docker_mosquitto_passwd_u "$1" "$2" "$3"
}

# Probe the pinned image with synthetic credentials only (never production secrets).
dynsec_probe_passwd_tool() {
    local image="$1" work="$2"
    local probe_name="probe.passwd" probe_user="sjv-probe-user"
    local probe_pass="sjv-probe-password-not-production"
    local line encoded

    python3 "${DYNSEC_ASSEMBLE_PY}" write-plain \
        --out "${work}/${probe_name}" \
        --username "${probe_user}" \
        <<<"${probe_pass}" \
        || fail "Unable to prepare the mosquitto_passwd probe file."

    [[ "$(file_mode "${work}/${probe_name}")" == "600" ]] \
        || fail "Probe password file must be mode 600."

    if ! dynsec_docker_passwd_u "${image}" "${work}" "${probe_name}" >/dev/null; then
        rm -f -- "${work}/${probe_name}"
        fail "mosquitto_passwd -U failed inside the pinned Mosquitto image."
    fi

    [[ -f "${work}/${probe_name}" ]] || fail "Probe password file disappeared after -U."
    line="$(<"${work}/${probe_name}")"
    rm -f -- "${work}/${probe_name}"
    [[ "${line}" == "${probe_user}:"* ]] || fail "Probe -U output did not keep the username."
    encoded="${line#*:}"
    [[ "${encoded}" == \$7\$* ]] || fail "Probe hash does not start with \$7\$ (sha512-pbkdf2)."
    [[ "${encoded}" != *:* && "${encoded}" != *" "* ]] || fail "Probe hash looks invalid."
    ok "Pinned image mosquitto_passwd -H sha512-pbkdf2 -U produces \$7\$ hashes."
}

# Write plaintext password-file via Python stdin (passwords not in argv/environ).
dynsec_write_operational_plain() {
    local out="$1"
    # Passwords travel only on Python stdin. Usernames are non-secret argv.
    {
        printf '%s\n' "${RUNTIME_ENV[MQTT_ADMIN_PASSWORD]}"
        printf '%s\n' "${RUNTIME_ENV[MQTT_COLLECTOR_PASSWORD]}"
        printf '%s\n' "${RUNTIME_ENV[MQTT_HEALTHCHECK_PASSWORD]}"
    } | python3 "${DYNSEC_ASSEMBLE_PY}" write-plain \
        --out "${out}" \
        --username "${RUNTIME_ENV[MQTT_ADMIN_USER]}" \
        --username "${RUNTIME_ENV[MQTT_COLLECTOR_USER]}" \
        --username "${RUNTIME_ENV[MQTT_HEALTHCHECK_USER]}" \
        || fail "Unable to write the temporary mosquitto password file."
    [[ -f "${out}" && ! -L "${out}" ]] || fail "Temporary password file was not created."
    [[ "$(file_mode "${out}")" == "600" ]] || fail "Temporary password file must be mode 600."
}

dynsec_hash_operational_passwords() {
    local image="$1" work="$2"
    local plain_name="operational.passwd"
    dynsec_write_operational_plain "${work}/${plain_name}"
    if ! dynsec_docker_passwd_u "${image}" "${work}" "${plain_name}" >/dev/null; then
        rm -f -- "${work}/${plain_name}"
        fail "Hashing operational passwords with mosquitto_passwd -U failed."
    fi
    [[ -f "${work}/${plain_name}" ]] || fail "Hashed password file is missing."
    # After -U the file must contain only hashes; never leave plaintext behind on error paths.
    printf '%s\n' "${plain_name}"
}

dynsec_assemble_json() {
    local passwd_file="$1" out_json="$2"
    python3 "${DYNSEC_ASSEMBLE_PY}" assemble \
        --passwd-file "${passwd_file}" \
        --out "${out_json}" \
        --client "admin=${RUNTIME_ENV[MQTT_ADMIN_USER]}" \
        --client "collector=${RUNTIME_ENV[MQTT_COLLECTOR_USER]}" \
        --client "healthcheck=${RUNTIME_ENV[MQTT_HEALTHCHECK_USER]}" \
        || fail "Assembling dynamic-security.json failed."
    [[ -f "${out_json}" && ! -L "${out_json}" && -s "${out_json}" ]] \
        || fail "Assembler did not produce a JSON file."
}

dynsec_set_installed_ownership() {
    local path="$1"
    chmod 640 "${path}"
    if [[ "${EUID}" -eq 0 ]]; then
        chown root:1883 "${path}"
    elif [[ "${SJV_TEST_MODE}" -eq 1 ]]; then
        :
    else
        fail "Cannot set root:1883 ownership without root."
    fi
}

dynsec_verify_installed_meta() {
    local path="$1" owner group mode
    owner="$(file_owner "${path}")"
    group="$(stat -c %g "${path}")"
    mode="$(file_mode "${path}")"
    [[ "${mode}" == "640" ]] || fail "Installed dynsec JSON has mode ${mode}. It must be 640."
    if [[ "${EUID}" -eq 0 ]]; then
        [[ "${owner}" == "0" ]] || fail "Installed dynsec JSON must be owned by root."
        [[ "${group}" == "1883" ]] || fail "Installed dynsec JSON must be group 1883."
    fi
}

# Create an exclusive staging regular file in the target directory (same FS).
# Uses mktemp; never a PID-derived name and never follows a symlink path.
# Caller must already hold a seized data directory when running as root.
dynsec_make_staging_file() {
    local target_dir="$1"
    local staged
    [[ "${DYNSEC_DATA_DIR_SEIZED}" -eq 1 ]] \
        || fail "Refusing to create staging without a seized mosquitto data directory."
    [[ -d "${target_dir}" && ! -L "${target_dir}" ]] \
        || fail "Dynsec staging directory is missing or is a symlink."
    [[ "${target_dir}" == "${DYNSEC_DATA_DIR}" ]] \
        || fail "Staging directory does not match the seized data directory."
    if [[ "${EUID}" -eq 0 ]] && ! dynsec_data_dir_excludes_broker_uid; then
        fail "Mosquitto data directory is writable by uid 1883; refusing to stage."
    fi
    staged="$(umask 077; mktemp -p "${target_dir}" ".${DYNSEC_JSON_NAME}.staging.XXXXXX")"
    if [[ -z "${staged}" || -L "${staged}" || ! -f "${staged}" ]]; then
        [[ -n "${staged}" ]] && rm -f -- "${staged}"
        fail "Unable to create a safe dynsec staging file."
    fi
    chmod 600 "${staged}"
    [[ "$(file_mode "${staged}")" == "600" ]] || {
        rm -f -- "${staged}"
        fail "Staging file mode must be 600."
    }
    printf '%s\n' "${staged}"
}

# Exclusive create via hardlink: ln fails if the destination already exists.
# Requires a seized data directory so uid 1883 cannot swap staging for a symlink
# between the regular-file check and chmod/chown/ln.
dynsec_atomic_install() {
    local staged="$1" target="$2"
    local target_dir
    target_dir="$(dirname -- "${target}")"
    [[ "${DYNSEC_DATA_DIR_SEIZED}" -eq 1 ]] \
        || fail "Refusing to install without a seized mosquitto data directory."
    [[ "${target_dir}" == "${DYNSEC_DATA_DIR}" ]] \
        || fail "Install target directory does not match the seized data directory."
    if [[ "${EUID}" -eq 0 ]] && ! dynsec_data_dir_excludes_broker_uid; then
        fail "Mosquitto data directory is writable by uid 1883; refusing to install."
    fi
    [[ "$(dirname -- "${staged}")" == "${target_dir}" ]] \
        || fail "Staged dynsec JSON must live on the same directory as the target."
    [[ ! -L "${staged}" && -f "${staged}" ]] || fail "Staged dynsec JSON is not a regular file."
    [[ ! -e "${target}" && ! -L "${target}" ]] \
        || fail "${target} appeared before install. Refusing to overwrite it."
    dynsec_set_installed_ownership "${staged}"
    if ! ln -- "${staged}" "${target}"; then
        rm -f -- "${staged}"
        fail "Exclusive install of ${DYNSEC_JSON_NAME} failed (already exists or concurrent init)."
    fi
    rm -f -- "${staged}"
    [[ -f "${target}" && ! -L "${target}" ]] || fail "Installed dynsec JSON is missing after link."
    dynsec_verify_installed_meta "${target}"
}

dynsec_acquire_init_lock() {
    local lock="${MOSQUITTO_DIR}/data/.dynsec-init.lock"
    acquire_lock "${lock}" "${LOCK_WAIT_SECONDS}"
}

# Main body used by the entry script after env/layout checks.
dynsec_bootstrap_run() {
    local target image work passwd_name staged
    target="$(dynsec_target_path)"
    image="${RUNTIME_ENV[MOSQUITTO_IMAGE]}"

    dynsec_assert_data_layout
    dynsec_acquire_init_lock

    if dynsec_existing_target_decision "${target}"; then
        ok "${target} already satisfies the SJV contract. Skipping bootstrap."
        return 0
    fi

    # EXIT cleanup must be armed before seize so a partial chown still restores.
    # Exclude uid 1883 from the data directory for the whole staging window.
    trap 'dynsec_bootstrap_cleanup' EXIT
    dynsec_seize_data_dir

    dynsec_make_work_dir
    work="${DYNSEC_WORK_DIR}"

    dynsec_probe_passwd_tool "${image}" "${work}"
    passwd_name="$(dynsec_hash_operational_passwords "${image}" "${work}")"

    # Assemble onto the target filesystem via a mktemp staging file (same dir as
    # the final JSON). No PID-based name and no preemptive rm of a fixed path.
    staged="$(dynsec_make_staging_file "${MOSQUITTO_DIR}/data")"
    DYNSEC_STAGED_FILE="${staged}"
    dynsec_assemble_json "${work}/${passwd_name}" "${staged}"
    rm -f -- "${work}/${passwd_name}"

    if [[ -L "${staged}" ]]; then
        fail "Staging path became a symlink. Refusing to install."
    fi
    [[ -f "${staged}" ]] || fail "Staging file disappeared before install."

    if ! dynsec_validate_file "${staged}" >/dev/null; then
        fail "Assembled dynsec JSON failed contract validation. Nothing was installed."
    fi

    dynsec_atomic_install "${staged}" "${target}"
    DYNSEC_STAGED_FILE=""

    if ! dynsec_validate_file "${target}" >/dev/null; then
        fail "Installed dynsec JSON failed post-install validation."
    fi
    dynsec_verify_installed_meta "${target}"

    if ! dynsec_restore_data_dir; then
        fail "Installed ${DYNSEC_JSON_NAME} but failed to restore mosquitto data directory to 1883:1883 mode 700. Manual fix required before starting Mosquitto."
    fi

    dynsec_bootstrap_cleanup
    trap - EXIT
    ok "Installed ${target} (mode 640, exclusive create)."
    return 0
}
