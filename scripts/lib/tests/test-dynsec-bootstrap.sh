#!/usr/bin/env bash
# Offline Dynamic Security bootstrap tests (M1.2b). Docker is mocked except the
# optional pinned-image smoke test, which SKIPs when Docker is unavailable.
# shellcheck disable=SC2016

DYNSEC_BOOT_FIX="${REPO_ROOT}/scripts/lib/tests/fixtures/dynsec"
DYNSEC_INIT="${REPO_ROOT}/scripts/init-mosquitto-dynsec.sh"
DYNSEC_FAKE_DOCKER="${DYNSEC_BOOT_FIX}/fake-docker-passwd.sh"
DYNSEC_ASSEMBLE="${REPO_ROOT}/scripts/lib/mosquitto/dynsec_assemble.py"
DYNSEC_BOOT_LIB="${REPO_ROOT}/scripts/lib/mosquitto/dynsec_bootstrap.sh"
DYNSEC_VALIDATOR_PY="${REPO_ROOT}/scripts/lib/mosquitto/dynsec_validate.py"
DYNSEC_APPROVED_IMAGE="docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98"
DYNSEC_WRONG_DIGEST_IMAGE="docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:00000000000000000000000000000000000000000000000000000000000000aa"

dynsec_boot_stack_dir() { printf '%s\n' "${T_BASE}/stacks/${STACK_NAME}"; }
dynsec_boot_data_dir() { printf '%s\n' "${T_BASE}/${STACK_NAME}/mosquitto/data"; }
dynsec_boot_target() { printf '%s\n' "$(dynsec_boot_data_dir)/dynamic-security.json"; }

dynsec_boot_canaries() {
    printf '%s\n' \
        "CANARY-admin-passwd-0001-do-not-print" \
        "CANARY-collector-passwd-0002-do-not-print" \
        "CANARY-health-passwd-0003-do-not-print"
}

# Builds a fresh test layout + runtime .env. T_BASE must be TEST_TMP_ROOT/<id>/base.
dynsec_boot_prepare_base() {
    # Reuse the suite run directory so cleanup_run_dir removes everything.
    if [[ -d "${T_RUN_DIR}/base" && ! -L "${T_RUN_DIR}/base" ]]; then
        find "${T_RUN_DIR}/base" -mindepth 1 -delete
        rmdir "${T_RUN_DIR}/base" 2>/dev/null || true
    fi
    mkdir "${T_RUN_DIR}/base"
    chmod 755 "${T_RUN_DIR}/base"
    T_BASE="${T_RUN_DIR}/base"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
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
        layout_prepare >/dev/null
        env_sync_file "${ENV_EXAMPLE_FILE}" "${ENV_FILE}" >/dev/null
    ' _ "${REPO_ROOT}/scripts"
    (( T_RC == 0 )) || fail "dynsec_boot_prepare_base layout failed: ${T_OUT}"

    local env_file
    env_file="$(dynsec_boot_stack_dir)/.env"
    fill_fixture_values "${env_file}"
    set_env_value "${env_file}" MQTT_ADMIN_USER sjv-admin
    set_env_value "${env_file}" MQTT_COLLECTOR_USER sjv-collector
    set_env_value "${env_file}" MQTT_HEALTHCHECK_USER sjv-healthcheck
    set_env_value "${env_file}" MQTT_ADMIN_PASSWORD "CANARY-admin-passwd-0001-do-not-print"
    set_env_value "${env_file}" MQTT_COLLECTOR_PASSWORD "CANARY-collector-passwd-0002-do-not-print"
    set_env_value "${env_file}" MQTT_HEALTHCHECK_PASSWORD "CANARY-health-passwd-0003-do-not-print"
}

dynsec_boot_path_with_fake_docker() {
    local bin="${T_RUN_DIR}/fake-bin"
    mkdir -p "${bin}"
    chmod 700 "${bin}"
    ln -sfn "${DYNSEC_FAKE_DOCKER}" "${bin}/docker"
    chmod +x "${DYNSEC_FAKE_DOCKER}"
    printf '%s\n' "${bin}:${PATH}"
}

dynsec_boot_run_init() {
    local path
    path="$(dynsec_boot_path_with_fake_docker)"
    env -u SJV_FAKE_DOCKER_FAIL NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${path}" \
        bash "${DYNSEC_INIT}"
}

test_dynsec_assemble_unit() {
    print_section "Dynsec assemble helpers"
    local work
    work="${T_RUN_DIR}/assemble-unit"
    mkdir -m 700 "${work}"

    t_expect_ok "write-plain creates mode 600 password file" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "%s\n%s\n" "alpha-secret" "beta-secret" \
                | python3 "$2" write-plain --out "$3" --username alice --username bob
            test "$(stat -c %a "$3")" = 600
            grep -qx "alice:alpha-secret" "$3"
            grep -qx "bob:beta-secret" "$3"
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" "${work}/plain.passwd"

    t_expect_fail "write-plain rejects colon in password" "must not contain" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "%s\n" "bad:secret" | python3 "$2" write-plain --out "$3" --username alice
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" "${work}/bad.passwd"

    t_expect_fail "write-plain rejects newline in password via line count" "Expected 1 password line" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "line1\nline2\n" | python3 "$2" write-plain --out "$3" --username alice
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" "${work}/nl.passwd"

    # Explicit embedded newline inside a single logical password is rejected by token check
    # when delivered as one stdin record without an extra line break split — covered via Python.
    t_expect_fail "write-plain rejects CR in password" "must not contain a newline" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "bad\rpass\n" | python3 "$2" write-plain --out "$3" --username alice
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" "${work}/cr.passwd"

    printf '%s\n' \
        'sjv-admin:$7$1000$a$a' \
        'sjv-collector:$7$1000$b$b' \
        'sjv-healthcheck:$7$1000$c$c' > "${work}/hashed.passwd"
    chmod 600 "${work}/hashed.passwd"

    : > "${work}/out.json"
    chmod 600 "${work}/out.json"
    t_expect_ok "assemble emits valid SJV dynsec JSON" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            python3 "$2" assemble --passwd-file "$3" --out "$4" \
                --client admin=sjv-admin \
                --client collector=sjv-collector \
                --client healthcheck=sjv-healthcheck
            python3 "$5" "$4" \
                --expect-user admin=sjv-admin \
                --expect-user collector=sjv-collector \
                --expect-user healthcheck=sjv-healthcheck
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" \
            "${work}/hashed.passwd" "${work}/out.json" "${DYNSEC_VALIDATOR_PY}"

    t_expect_fail "assemble rejects non-\$7\$ hash" "does not start with \$7\$" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "%s\n" "sjv-admin:\$6\$x\$y" "sjv-collector:\$7\$1\$b\$b" "sjv-healthcheck:\$7\$1\$c\$c" > "$3"
            : > "$4"
            python3 "$2" assemble --passwd-file "$3" --out "$4" \
                --client admin=sjv-admin --client collector=sjv-collector --client healthcheck=sjv-healthcheck
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" \
            "${work}/badhash.passwd" "${work}/bad.json"

    printf '%s\n' \
        'sjv-admin:$7$1000$a$a' \
        'sjv-collector:$7$1000$b$b' \
        'sjv-healthcheck:$7$1000$c$c' \
        'extra-user:$7$1000$d$d' > "${work}/extra.passwd"
    chmod 600 "${work}/extra.passwd"
    : > "${work}/extra.json"
    t_expect_fail "assemble rejects extra account in password file" "Unexpected account" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            python3 "$2" assemble --passwd-file "$3" --out "$4" \
                --client admin=sjv-admin --client collector=sjv-collector --client healthcheck=sjv-healthcheck
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" \
            "${work}/extra.passwd" "${work}/extra.json"

    printf '%s\n' \
        'sjv-admin:$7$1000$a$a' \
        'sjv-collector:$7$1000$b$b' > "${work}/missing.passwd"
    chmod 600 "${work}/missing.passwd"
    : > "${work}/missing.json"
    t_expect_fail "assemble rejects missing account in password file" "Missing account" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            python3 "$2" assemble --passwd-file "$3" --out "$4" \
                --client admin=sjv-admin --client collector=sjv-collector --client healthcheck=sjv-healthcheck
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" \
            "${work}/missing.passwd" "${work}/missing.json"

    ln -s "${work}/hashed.passwd" "${work}/plain-link.passwd"
    t_expect_fail "write-plain refuses existing symlink" "symlink" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "%s\n" "secret" | python3 "$2" write-plain --out "$3" --username alice
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" "${work}/plain-link.passwd"

    : > "${work}/plain-exists.passwd"
    chmod 600 "${work}/plain-exists.passwd"
    t_expect_fail "write-plain refuses existing file" "overwrite existing path" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            printf "%s\n" "secret" | python3 "$2" write-plain --out "$3" --username alice
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" "${work}/plain-exists.passwd"

    ln -s "${work}/out.json" "${work}/out-link.json"
    t_expect_fail "assemble refuses symlink output path" "symlink" \
        bash -c '
            set -Eeuo pipefail
            export PYTHONPATH="$1"
            python3 "$2" assemble --passwd-file "$3" --out "$4" \
                --client admin=sjv-admin --client collector=sjv-collector --client healthcheck=sjv-healthcheck
        ' _ "${REPO_ROOT}/scripts/lib/mosquitto" "${DYNSEC_ASSEMBLE}" \
            "${work}/hashed.passwd" "${work}/out-link.json"
}

test_dynsec_bootstrap_offline() {
    print_section "Dynsec bootstrap offline"
    local target before after out path secrets

    secrets=()
    mapfile -t secrets < <(dynsec_boot_canaries)

    t_check "init-mosquitto-dynsec.sh exists" test -f "${DYNSEC_INIT}"
    t_check "bootstrap library exists" test -f "${DYNSEC_BOOT_LIB}"
    t_check "assembler exists" test -f "${DYNSEC_ASSEMBLE}"
    t_check "fake docker fixture exists" test -f "${DYNSEC_FAKE_DOCKER}"

    dynsec_boot_prepare_base create
    target="$(dynsec_boot_target)"
    t_expect_ok "missing target is created exclusively" dynsec_boot_run_init
    t_check "target JSON exists after bootstrap" test -f "${target}"
    t_check "installed mode is 640" test "$(file_mode "${target}")" = 640
    t_expect_ok "installed JSON passes validator" \
        env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" \
        bash "${REPO_ROOT}/scripts/check-mosquitto-dynsec.sh" "${target}" --expect-from-env

    before="$(stat -c '%i %s %Y %a' "${target}")"
    t_expect_ok "existing valid JSON skips without rewrite" dynsec_boot_run_init
    after="$(stat -c '%i %s %Y %a' "${target}")"
    t_check "SKIP leaves inode and bytes unchanged" test "${before}" = "${after}"

    dynsec_boot_prepare_base invalid
    target="$(dynsec_boot_target)"
    install -m 640 "${DYNSEC_BOOT_FIX}/democlient.json" "${target}"
    before="$(stat -c '%i %s %Y' "${target}")"
    t_run dynsec_boot_run_init
    out="${T_OUT}"
    t_check "invalid existing JSON fails" test "${T_RC}" -ne 0
    t_check "invalid existing message refuses overwrite" t_contains "${out}" "Refusing to overwrite"
    after="$(stat -c '%i %s %Y' "${target}")"
    t_check "invalid existing JSON is not rewritten" test "${before}" = "${after}"
    t_check "invalid-path output omits canary passwords" t_no_secret_in "${out}" "${secrets[@]}"

    dynsec_boot_prepare_base empty
    target="$(dynsec_boot_target)"
    : > "${target}"
    chmod 640 "${target}"
    t_expect_fail "empty existing JSON fails" "empty" dynsec_boot_run_init
    t_check "empty file still present" test -f "${target}" -a ! -s "${target}"

    dynsec_boot_prepare_base symlink-file
    target="$(dynsec_boot_target)"
    ln -s /etc/hosts "${target}"
    t_expect_fail "symlink target fails" "symlink" dynsec_boot_run_init

    dynsec_boot_prepare_base symlink-dir
    if [[ -d "$(dynsec_boot_data_dir)" && ! -L "$(dynsec_boot_data_dir)" ]]; then
        find "$(dynsec_boot_data_dir)" -mindepth 1 -delete
        rmdir "$(dynsec_boot_data_dir)"
    fi
    ln -s "${T_RUN_DIR}" "$(dynsec_boot_data_dir)"
    t_expect_fail "symlink data directory fails" "symlink" dynsec_boot_run_init

    dynsec_boot_prepare_base hashfail
    target="$(dynsec_boot_target)"
    path="$(dynsec_boot_path_with_fake_docker)"
    t_run env SJV_FAKE_DOCKER_FAIL=1 NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${path}" \
        bash "${DYNSEC_INIT}"
    out="${T_OUT}"
    t_check "hash failure exits non-zero" test "${T_RC}" -ne 0
    t_check "hash failure installs nothing" test ! -e "${target}"
    t_check "hash failure output omits canaries" t_no_secret_in "${out}" "${secrets[@]}"

    dynsec_boot_prepare_base unpinned
    set_env_value "$(dynsec_boot_stack_dir)/.env" MOSQUITTO_IMAGE \
        "docker.io/library/eclipse-mosquitto:2.1.2-alpine"
    t_run dynsec_boot_run_init
    t_check "unpinned image is rejected" test "${T_RC}" -ne 0
    t_check "unpinned image leaves no JSON" test ! -e "$(dynsec_boot_target)"

    dynsec_boot_prepare_base wrongtag
    set_env_value "$(dynsec_boot_stack_dir)/.env" MOSQUITTO_IMAGE \
        "docker.io/library/eclipse-mosquitto:2.1.1-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98"
    t_run dynsec_boot_run_init
    t_check "wrong Mosquitto tag is rejected" test "${T_RC}" -ne 0

    # Alternate 64-hex digest must be refused before any docker invocation.
    dynsec_boot_prepare_base wrongdigest
    set_env_value "$(dynsec_boot_stack_dir)/.env" MOSQUITTO_IMAGE \
        "${DYNSEC_WRONG_DIGEST_IMAGE}"
    mkdir -p "${T_RUN_DIR}/wrongdigest-bin"
    chmod 700 "${T_RUN_DIR}/wrongdigest-bin"
    cat > "${T_RUN_DIR}/wrongdigest-bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "DOCKER_WAS_INVOKED" >&2
exit 99
EOF
    chmod +x "${T_RUN_DIR}/wrongdigest-bin/docker"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${T_RUN_DIR}/wrongdigest-bin:${PATH}" \
        bash "${DYNSEC_INIT}"
    out="${T_OUT}"
    t_check "wrong digest exits non-zero" test "${T_RC}" -ne 0
    t_check "wrong digest leaves no JSON" test ! -e "$(dynsec_boot_target)"
    t_check "wrong digest is rejected before docker" \
        bash -c '[[ "$1" != *DOCKER_WAS_INVOKED* ]]' _ "${out}"
    t_check "wrong digest message names exact pin" \
        t_contains "${out}" "must be exactly"

    dynsec_boot_prepare_base nodocker
    local nodocker_path="" part shadow shadow_index=0 entry base
    mkdir -p "${T_RUN_DIR}/nodocker-bin"
    chmod 700 "${T_RUN_DIR}/nodocker-bin"
    # Hide only the docker command. Directories that also provide it are
    # replaced by a shadow dir of the other commands, so check_environment
    # still finds awk, findmnt and the rest.
    IFS=':' read -r -a _path_parts <<<"${PATH}"
    for part in "${_path_parts[@]}"; do
        [[ -n "${part}" ]] || continue
        if [[ -x "${part}/docker" ]]; then
            shadow="${T_RUN_DIR}/nodocker-shadow-${shadow_index}"
            shadow_index=$((shadow_index + 1))
            mkdir -p "${shadow}"
            chmod 700 "${shadow}"
            for entry in "${part}"/*; do
                [[ -e "${entry}" || -L "${entry}" ]] || continue
                base="${entry##*/}"
                [[ "${base}" == "docker" ]] && continue
                ln -s "${entry}" "${shadow}/${base}"
            done
            nodocker_path="${nodocker_path:+${nodocker_path}:}${shadow}"
        else
            nodocker_path="${nodocker_path:+${nodocker_path}:}${part}"
        fi
    done
    nodocker_path="${T_RUN_DIR}/nodocker-bin:${nodocker_path}"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${nodocker_path}" bash "${DYNSEC_INIT}"
    t_check "missing docker fails" test "${T_RC}" -ne 0
    t_check "missing docker message" t_contains "${T_OUT}" "Required command not found: docker"

    dynsec_boot_prepare_base lock
    target="$(dynsec_boot_target)"
    path="$(dynsec_boot_path_with_fake_docker)"
    (
        env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash -c '
            set -Eeuo pipefail
            SCRIPT_DIR="$1"
            source "${SCRIPT_DIR}/config.sh"
            source "${SCRIPT_DIR}/lib/logging.sh"
            source "${SCRIPT_DIR}/lib/common.sh"
            acquire_lock "${MOSQUITTO_DIR}/data/.dynsec-init.lock" 1
            sleep 3
        ' _ "${REPO_ROOT}/scripts"
    ) &
    local lock_pid=$!
    sleep 0.2
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${path}" bash "${DYNSEC_INIT}"
    wait "${lock_pid}" || true
    t_check "concurrent init fails while lock is held" test "${T_RC}" -ne 0
    t_check "concurrent init did not install JSON" test ! -e "${target}"

    dynsec_boot_prepare_base afterlock
    target="$(dynsec_boot_target)"
    t_expect_ok "bootstrap succeeds after lock released" dynsec_boot_run_init
    t_check "no leftover sjv-dynsec workdirs in /dev/shm" \
        bash -c 'compgen -G /dev/shm/sjv-dynsec.* >/dev/null && exit 1 || exit 0'

    dynsec_boot_prepare_base argv
    path="$(dynsec_boot_path_with_fake_docker)"
    # Replace the symlink (do not write through it — that would clobber the fixture).
    rm -f "${T_RUN_DIR}/fake-bin/docker"
    cat > "${T_RUN_DIR}/fake-bin/docker" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
log="${SJV_DOCKER_ARGV_LOG:?}"
{
    printf 'ARGV:'
    printf ' %q' "$@"
    printf '\n'
    printf 'ENV:'
    env | awk -F= '/^MQTT_/ {print $1"="}' | sort | tr '\n' ' '
    printf '\n'
    for key in MQTT_ADMIN_PASSWORD MQTT_COLLECTOR_PASSWORD MQTT_HEALTHCHECK_PASSWORD; do
        if [[ -n "${!key+x}" ]]; then
            printf 'ENVSET:%s\n' "${key}"
        else
            printf 'ENVUNSET:%s\n' "${key}"
        fi
    done
} >> "${log}"
exec "${SJV_REAL_FAKE_DOCKER}" "$@"
EOF
    chmod +x "${T_RUN_DIR}/fake-bin/docker"
    : > "${T_RUN_DIR}/docker-argv.log"
    t_expect_ok "bootstrap with argv logger" \
        env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${T_RUN_DIR}/fake-bin:${PATH}" \
        SJV_REAL_FAKE_DOCKER="${DYNSEC_FAKE_DOCKER}" SJV_DOCKER_ARGV_LOG="${T_RUN_DIR}/docker-argv.log" \
        MQTT_ADMIN_PASSWORD="CANARY-admin-passwd-0001-do-not-print" \
        MQTT_COLLECTOR_PASSWORD="CANARY-collector-passwd-0002-do-not-print" \
        MQTT_HEALTHCHECK_PASSWORD="CANARY-health-passwd-0003-do-not-print" \
        bash "${DYNSEC_INIT}"
    out="$(<"${T_RUN_DIR}/docker-argv.log")"
    t_check "docker argv log omits canary passwords" t_no_secret_in "${out}" "${secrets[@]}"
    t_check "docker CLI process environment omits MQTT password exports" \
        bash -c '[[ "$1" != *MQTT_ADMIN_PASSWORD=* && "$1" != *MQTT_COLLECTOR_PASSWORD=* && "$1" != *MQTT_HEALTHCHECK_PASSWORD=* && "$1" != *ENVSET:MQTT_ADMIN_PASSWORD* && "$1" != *ENVSET:MQTT_COLLECTOR_PASSWORD* && "$1" != *ENVSET:MQTT_HEALTHCHECK_PASSWORD* ]]' _ "${out}"
    t_check "docker CLI process environment unset MQTT_ADMIN_PASSWORD" \
        bash -c '[[ "$1" == *ENVUNSET:MQTT_ADMIN_PASSWORD* ]]' _ "${out}"
    t_check "docker CLI process environment unset MQTT_COLLECTOR_PASSWORD" \
        bash -c '[[ "$1" == *ENVUNSET:MQTT_COLLECTOR_PASSWORD* ]]' _ "${out}"
    t_check "docker CLI process environment unset MQTT_HEALTHCHECK_PASSWORD" \
        bash -c '[[ "$1" == *ENVUNSET:MQTT_HEALTHCHECK_PASSWORD* ]]' _ "${out}"
    t_check "docker argv uses -U and sha512-pbkdf2" \
        bash -c '[[ "$1" == *"sha512-pbkdf2"* && "$1" == *"-U"* ]]' _ "${out}"
    t_check "docker argv does not use -b" \
        bash -c '[[ "$1" != *" -b "* && "$1" != *" -b" && "$1" != "-b "* ]]' _ "${out}"
    t_check "docker argv includes --network none" \
        bash -c '[[ "$1" == *"--network none"* || "$1" == *"--network"*"none"* ]]' _ "${out}"
    t_check "docker argv includes --read-only" \
        bash -c '[[ "$1" == *"--read-only"* ]]' _ "${out}"
    t_check "docker argv uses exact approved image" \
        bash -c '[[ "$1" == *"$2"* ]]' _ "${out}" "${DYNSEC_APPROVED_IMAGE}"
    t_check "docker argv bind-mounts /dev/shm/sjv-dynsec.*/work" \
        bash -c '[[ "$1" == *"/dev/shm/sjv-dynsec."*":/work:rw"* ]]' _ "${out}"
    t_check "docker argv has no -e password flags" \
        bash -c '[[ "$1" != *" -e "* && "$1" != *"--env"* ]]' _ "${out}"

    t_check "bootstrap stages with mktemp in target dir" \
        bash -c 'grep -q "mktemp -p" "$1" && ! grep -E "staging\\.\\\$\\\$" "$1"' _ "${DYNSEC_BOOT_LIB}"
    t_check "docker helper requires exact approved image string" \
        bash -c 'grep -Fq "$2" "$1"' _ \
        "${REPO_ROOT}/scripts/lib/deploy/docker.sh" "${DYNSEC_APPROVED_IMAGE}"
    t_check "fake docker requires exact approved image string" \
        bash -c 'grep -Fq "$2" "$1"' _ "${DYNSEC_FAKE_DOCKER}" "${DYNSEC_APPROVED_IMAGE}"

    t_check "deploy.sh does not call init-mosquitto-dynsec" \
        bash -c '! grep -n "init-mosquitto-dynsec" "$1"' _ "${REPO_ROOT}/scripts/deploy.sh"
    t_check "deploy.sh still starts only traefik crowdsec sjv-backup" \
        bash -c 'grep -qx "docker_compose up -d traefik crowdsec sjv-backup" "$1"' _ "${REPO_ROOT}/scripts/deploy.sh"
    t_check "deploy.sh compose up line excludes mosquitto" \
        bash -c 'grep -qx "docker_compose up -d traefik crowdsec sjv-backup" "$1" && ! grep -E "sjv-mosquitto|init-mosquitto-dynsec" "$1"' _ "${REPO_ROOT}/scripts/deploy.sh"
}

test_dynsec_bootstrap_workdir_cleanup_on_error() {
    print_section "Dynsec bootstrap workdir cleanup"
    local path
    dynsec_boot_prepare_base cleanup
    path="$(dynsec_boot_path_with_fake_docker)"
    t_run env SJV_FAKE_DOCKER_FAIL=1 NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${path}" \
        bash "${DYNSEC_INIT}"
    t_check "failed bootstrap leaves no /dev/shm workdirs" \
        bash -c 'compgen -G /dev/shm/sjv-dynsec.* >/dev/null && exit 1 || exit 0'
}

test_dynsec_bootstrap_atomic_race() {
    print_section "Dynsec bootstrap atomic install race"
    local target path
    dynsec_boot_prepare_base race
    target="$(dynsec_boot_target)"
    path="$(dynsec_boot_path_with_fake_docker)"
    mkdir -p "${T_RUN_DIR}/race-bin"
    chmod 700 "${T_RUN_DIR}/race-bin"
    cat > "${T_RUN_DIR}/race-bin/ln" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "$#" -ge 2 ]]; then
  dest="${*: -1}"
  if [[ "${dest}" == *dynamic-security.json && ! -e "${dest}" ]]; then
    : > "${dest}"
  fi
fi
exec /bin/ln "$@"
EOF
    chmod +x "${T_RUN_DIR}/race-bin/ln"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" \
        PATH="${T_RUN_DIR}/race-bin:${path}" bash "${DYNSEC_INIT}"
    t_check "atomic race fails closed" test "${T_RC}" -ne 0
}

test_dynsec_bootstrap_staging_symlink() {
    print_section "Dynsec bootstrap staging safety"
    local data target hashed
    dynsec_boot_prepare_base staging-symlink
    data="$(dynsec_boot_data_dir)"
    target="$(dynsec_boot_target)"
    hashed="${T_RUN_DIR}/staging-symlink.passwd"
    printf '%s\n' \
        'sjv-admin:$7$1000$a$a' \
        'sjv-collector:$7$1000$b$b' \
        'sjv-healthcheck:$7$1000$c$c' > "${hashed}"
    chmod 600 "${hashed}"

    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"
        dynsec_seize_data_dir
        staged="$(dynsec_make_staging_file "$2")"
        rm -f -- "${staged}"
        ln -s /etc/hosts "${staged}"
        export PYTHONPATH="${SCRIPT_DIR}/lib/mosquitto"
        python3 "${SCRIPT_DIR}/lib/mosquitto/dynsec_assemble.py" assemble \
            --passwd-file "$3" --out "${staged}" \
            --client admin=sjv-admin \
            --client collector=sjv-collector \
            --client healthcheck=sjv-healthcheck
    ' _ "${REPO_ROOT}/scripts" "${data}" "${hashed}"
    t_check "assemble into swapped staging symlink fails" test "${T_RC}" -ne 0
    t_check "assemble symlink failure mentions symlink" t_contains "${T_OUT}" "symlink"
    t_check "target JSON was not installed via symlink staging" test ! -e "${target}"

    # Leftover staging symlink must not be followed/removed into /etc/hosts.
    shopt -s nullglob
    for staged in "${data}"/.dynamic-security.json.staging.*; do
        [[ -L "${staged}" ]] || continue
        rm -f -- "${staged}"
    done
    shopt -u nullglob
}

test_dynsec_bootstrap_staging_toctou() {
    print_section "Dynsec bootstrap staging TOCTOU (dir seize)"
    local data target victim victim_before path attack_log
    local can_drop_to_1883=0

    t_check "bootstrap arms EXIT trap before seize before staging" \
        bash -c '
            awk "
                /^dynsec_bootstrap_run\\(\\)/ { in_fn=1 }
                in_fn && /^}/ { in_fn=0 }
                in_fn { print }
            " "$1" | awk "
                /trap .*dynsec_bootstrap_cleanup/ { trapn=NR }
                /dynsec_seize_data_dir/ { seize=NR }
                /dynsec_make_staging_file/ { stage=NR }
                END { exit !(trapn > 0 && seize > trapn && stage > seize) }
            "
        ' _ "${DYNSEC_BOOT_LIB}"
    t_check "staging helpers require seized data dir" \
        bash -c 'grep -q "Refusing to create staging without a seized" "$1" && grep -q "Refusing to install without a seized" "$1" && grep -q "dynsec_data_dir_excludes_broker_uid" "$1"' _ "${DYNSEC_BOOT_LIB}"

    dynsec_boot_prepare_base staging-toctou
    data="$(dynsec_boot_data_dir)"
    target="$(dynsec_boot_target)"
    victim="${T_RUN_DIR}/toctou-victim"
    attack_log="${T_RUN_DIR}/toctou-attack.log"
    printf 'victim-before-bootstrap\n' > "${victim}"
    chmod 600 "${victim}"
    victim_before="$(stat -c '%a %u %g %i %s' "${victim}")"
    : > "${attack_log}"

    # Without seize, staging must refuse closed.
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"
        dynsec_make_staging_file "$2"
    ' _ "${REPO_ROOT}/scripts" "${data}"
    t_check "make_staging without seize fails" test "${T_RC}" -ne 0
    t_check "make_staging without seize names the guard" t_contains "${T_OUT}" "without a seized"

    # Unlocked directory: replace staging with a symlink between the regular-file
    # check and chmod/ln. GNU chmod does not follow symlinks, but ln hardlinks the
    # referent — so the victim inode is installed as dynamic-security.json.
    # This documents the TOCTOU impact that directory seize is meant to close.
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" \
        SJV_TOCTOU_VICTIM="${victim}" SJV_TOCTOU_LOG="${attack_log}" bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"
        dynsec_seize_data_dir
        staged="$(dynsec_make_staging_file "$2")"
        printf "{}\n" > "${staged}"
        mkdir -p "$3"
        cat > "$3/chmod" <<EOF
#!/usr/bin/env bash
set -Eeuo pipefail
path="\${*: -1}"
if [[ "\${path}" == *.dynamic-security.json.staging.* ]]; then
  printf "unlocked_attack_attempt\\n" >> "\${SJV_TOCTOU_LOG}"
  rm -f -- "\${path}"
  ln -s "\${SJV_TOCTOU_VICTIM}" "\${path}"
  printf "unlocked_attack_replaced\\n" >> "\${SJV_TOCTOU_LOG}"
fi
exec /bin/chmod "\$@"
EOF
        chmod +x "$3/chmod"
        # Override fail so post-swap verify can return without killing the harness.
        fail() { error "$*"; return 1; }
        rc=0
        PATH="$3:${PATH}" dynsec_atomic_install "${staged}" "$4" || rc=$?
        printf "install_rc=%s\n" "${rc}" >> "${SJV_TOCTOU_LOG}"
    ' _ "${REPO_ROOT}/scripts" "${data}" "${T_RUN_DIR}/toctou-unlocked-bin" "${target}"
    t_check "unlocked TOCTOU harness ran" test "${T_RC}" -eq 0
    t_check "unlocked attack replaced staging during chmod" \
        t_contains "$(<"${attack_log}")" "unlocked_attack_replaced"
    # ln may hardlink the referent or install the symlink itself depending on ln(1).
    # Either outcome proves the TOCTOU: attacker-controlled path becomes the target name.
    t_check "unlocked attack installed victim via target name" \
        bash -c '
            [[ -e "$1" || -L "$1" ]] || exit 1
            if [[ -L "$1" ]]; then
                [[ "$(readlink -- "$1")" == "$2" ]]
            else
                [[ "$(stat -c %i "$1")" == "$(stat -c %i "$2")" ]]
            fi
        ' _ "${target}" "${victim}"
    t_check "unlocked attack log records non-zero install or victim landing" \
        bash -c '[[ "$1" == *install_rc=* && ( "$1" == *install_rc=0* || -e "$2" || -L "$2" ) ]]' _ "$(<"${attack_log}")" "${target}"

    # Reset for the locked-dir proof.
    printf 'victim-before-bootstrap\n' > "${victim}"
    chmod 600 "${victim}"
    victim_before="$(stat -c '%a %u %g %i %s' "${victim}")"
    : > "${attack_log}"
    shopt -s nullglob
    for staged in "${data}"/.dynamic-security.json.staging.*; do
        rm -f -- "${staged}"
    done
    shopt -u nullglob
    rm -f -- "${target}"

    if [[ "${EUID}" -ne 0 ]]; then
        # Non-root cannot chown the data dir to root:1883. Prove the helper
        # contract and that a non-writable directory blocks the swap.
        t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" bash -c '
            set -Eeuo pipefail
            SCRIPT_DIR="$1"
            source "${SCRIPT_DIR}/config.sh"
            source "${SCRIPT_DIR}/lib/logging.sh"
            source "${SCRIPT_DIR}/lib/common.sh"
            source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"
            dynsec_seize_data_dir
            staged="$(dynsec_make_staging_file "$2")"
            printf "{}\n" > "${staged}"
            # Drop directory write for everyone including owner: same effective
            # exclusion uid 1883 has under root:1883 mode 0700 (no write bit).
            # Keep a root-like writer unavailable; only verify the swap fails.
            chmod 555 "$2"
            if rm -f -- "${staged}" 2>/dev/null; then
                printf "unexpected_rm_succeeded\n"
                chmod 700 "$2"
                exit 1
            fi
            printf "swap_blocked\n"
            chmod 700 "$2"
            rm -f -- "${staged}"
            dynsec_restore_data_dir
        ' _ "${REPO_ROOT}/scripts" "${data}"
        t_check "directory without write blocks staging swap" test "${T_RC}" -eq 0
        t_check "directory without write reports swap_blocked" t_contains "${T_OUT}" "swap_blocked"
        t_check "victim untouched after blocked swap" \
            test "$(stat -c '%a %u %g %i %s' "${victim}")" = "${victim_before}"
        t_skip "full uid 1883 TOCTOU bootstrap needs root to seize data as root:1883"
        return
    fi

    # Root: production-shaped seize. Data starts 1883:1883; during install it is
    # root:1883 mode 0700 so a uid 1883 helper cannot replace staging.
    dynsec_boot_prepare_base staging-toctou-root
    data="$(dynsec_boot_data_dir)"
    target="$(dynsec_boot_target)"
    chown 1883:1883 "${data}"
    chmod 700 "${data}"
    path="$(dynsec_boot_path_with_fake_docker)"
    mkdir -p "${T_RUN_DIR}/toctou-root-bin"
    : > "${attack_log}"
    printf 'victim-root\n' > "${victim}"
    chmod 600 "${victim}"
    victim_before="$(stat -c '%a %u %g %i %s' "${victim}")"

    if command -v setpriv >/dev/null 2>&1 && setpriv --reuid=1883 --regid=1883 --clear-groups -- true 2>/dev/null; then
        can_drop_to_1883=1
    fi

    if [[ "${can_drop_to_1883}" -eq 1 ]]; then
        cat > "${T_RUN_DIR}/toctou-root-bin/chmod" <<EOF
#!/usr/bin/env bash
set -Eeuo pipefail
path="\${*: -1}"
if [[ "\${path}" == *.dynamic-security.json.staging.* ]]; then
  printf "root_attack_attempt\\n" >> "${attack_log}"
  if setpriv --reuid=1883 --regid=1883 --clear-groups -- rm -f -- "\${path}" 2>>"${attack_log}"; then
    if setpriv --reuid=1883 --regid=1883 --clear-groups -- ln -s "${victim}" "\${path}" 2>>"${attack_log}"; then
      printf "root_attack_replaced\\n" >> "${attack_log}"
    else
      printf "root_attack_symlink_failed\\n" >> "${attack_log}"
    fi
  else
    printf "root_attack_rm_failed\\n" >> "${attack_log}"
  fi
fi
if [[ -L "\${path}" ]]; then
  printf "chmod_saw_symlink\\n" >> "${attack_log}"
fi
exec /bin/chmod "\$@"
EOF
        cat > "${T_RUN_DIR}/toctou-root-bin/chown" <<EOF
#!/usr/bin/env bash
set -Eeuo pipefail
path="\${*: -1}"
if [[ -L "\${path}" ]]; then
  printf "chown_followed_symlink\\n" >> "${attack_log}"
fi
exec /bin/chown "\$@"
EOF
        chmod +x "${T_RUN_DIR}/toctou-root-bin/chmod" "${T_RUN_DIR}/toctou-root-bin/chown"
        t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" \
            PATH="${T_RUN_DIR}/toctou-root-bin:${path}" bash "${DYNSEC_INIT}"
        t_check "root bootstrap survives uid 1883 staging swap attempt" test "${T_RC}" -eq 0
        t_check "root bootstrap restores data dir to 1883:1883" \
            test "$(stat -c '%u:%g' "${data}")" = "1883:1883"
        t_check "root bootstrap data dir mode remains 700" \
            test "$(stat -c '%a' "${data}")" = "700"
        t_check "installed JSON is regular file mode 640" \
            bash -c '[[ -f "$1" && ! -L "$1" && "$(stat -c %a "$1")" == 640 ]]' _ "${target}"
        t_check "root bootstrap victim unchanged" \
            test "$(stat -c '%a %u %g %i %s' "${victim}")" = "${victim_before}"
        t_check "uid 1883 attempted staging swap during chmod" \
            t_contains "$(<"${attack_log}")" "root_attack_attempt"
        t_check "uid 1883 could not replace staging while dir seized" \
            t_contains "$(<"${attack_log}")" "root_attack_rm_failed"
        t_check "chmod/chown did not operate on a symlink" \
            bash -c '[[ "$1" != *chmod_saw_symlink* && "$1" != *chown_followed_symlink* && "$1" != *root_attack_replaced* ]]' _ "$(<"${attack_log}")"
    else
        t_skip "uid 1883 TOCTOU drop needs setpriv --reuid=1883"
        t_expect_ok "root bootstrap with seized data dir" \
            env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" PATH="${path}" bash "${DYNSEC_INIT}"
        t_check "root bootstrap restored data dir to 1883:1883" \
            test "$(stat -c '%u:%g' "${data}")" = "1883:1883"
    fi
}

test_dynsec_bootstrap_wrong_mode_dir() {
    print_section "Dynsec bootstrap layout refusals"
    dynsec_boot_prepare_base badmode
    chmod 755 "$(dynsec_boot_data_dir)"
    t_expect_fail "data directory mode 755 is refused" "must be 700" dynsec_boot_run_init
}

test_dynsec_pinned_image_smoke() {
    print_section "Dynsec pinned-image smoke (needs Docker)"
    local image work probe_user="sjv-smoke-user" probe_pass="sjv-smoke-password-not-production"
    local line encoded file err

    if ! docker_cli_available; then
        t_skip "NEEDS_DOCKER: docker CLI / compose is not available for pinned-image smoke"
        return
    fi

    image="$(awk -F= '$1=="MOSQUITTO_IMAGE" {print $2; exit}' "${REPO_ROOT}/.env.example")"
    [[ "${image}" == "${DYNSEC_APPROVED_IMAGE}" ]] \
        || { t_fail "MOSQUITTO_IMAGE in .env.example is not the exact approved pin"; return; }

    if ! findmnt -T /dev/shm -n -o FSTYPE 2>/dev/null | grep -qx tmpfs; then
        t_skip "NEEDS_DOCKER: /dev/shm tmpfs unavailable for smoke workdir"
        return
    fi

    work="$(mktemp -d /dev/shm/sjv-dynsec.XXXXXX)"
    chmod 700 "${work}"
    err="${work}/smoke.err"

    env PYTHONPATH="${REPO_ROOT}/scripts/lib/mosquitto" \
        python3 "${DYNSEC_ASSEMBLE}" write-plain \
        --out "${work}/probe.passwd" \
        --username "${probe_user}" \
        <<<"${probe_pass}"

    if ! docker_mosquitto_passwd_u "${image}" "${work}" "probe.passwd" >/dev/null 2>"${err}"; then
        if grep -Eqi 'Unable to find image|pull access denied|Cannot connect to the Docker daemon|Is the docker daemon running' "${err}"; then
            shopt -s nullglob
            for file in "${work}"/*; do rm -f -- "${file}"; done
            shopt -u nullglob
            rmdir -- "${work}" 2>/dev/null || true
            t_skip "NEEDS_DOCKER: pinned Mosquitto image or daemon unavailable (pull not attempted)"
            return
        fi
        shopt -s nullglob
        for file in "${work}"/*; do rm -f -- "${file}"; done
        shopt -u nullglob
        rmdir -- "${work}" 2>/dev/null || true
        t_fail "pinned-image mosquitto_passwd -U failed"
        return
    fi

    line="$(<"${work}/probe.passwd")"
    encoded="${line#*:}"
    shopt -s nullglob
    for file in "${work}"/*; do rm -f -- "${file}"; done
    shopt -u nullglob
    rmdir -- "${work}" 2>/dev/null || true

    if [[ "${line}" == "${probe_user}:"* && "${encoded}" == \$7\$* ]]; then
        t_pass "pinned-image smoke: mosquitto_passwd -H sha512-pbkdf2 -U yields \$7\$ hash"
    else
        t_fail "pinned-image smoke: unexpected hash output shape"
    fi
}

test_dynsec_bootstrap_seize_restore_failures() {
    print_section "Dynsec seize/restore/cleanup failure paths"
    local data

    t_check "seize sets restore flags before chown in source" \
        bash -c '
            awk "
                /^dynsec_seize_data_dir\\(\\)/ { in_fn=1 }
                in_fn && /^}/ { in_fn=0 }
                in_fn { print }
            " "$1" | awk "
                /DYNSEC_DATA_DIR_SEIZED=1/ && flag == 0 { flag=NR }
                /chown root:1883/ && ch == 0 { ch=NR }
                END { exit !(flag > 0 && ch > flag) }
            "
        ' _ "${DYNSEC_BOOT_LIB}"
    t_check "restore enforces mode 700 before chown back to 1883" \
        bash -c '
            awk "
                /^dynsec_restore_data_dir\\(\\)/ { in_fn=1 }
                in_fn && /^}/ { in_fn=0 }
                in_fn { print }
            " "$1" | awk "
                /chmod 700/ { mode=NR }
                /chown \"\\\$\{wanted\}\"/ { ch=NR }
                END { exit !(mode > 0 && ch > mode) }
            "
        ' _ "${DYNSEC_BOOT_LIB}"

    dynsec_boot_prepare_base seize-partial
    data="$(dynsec_boot_data_dir)"

    # A: chown root:1883 succeeds, following chmod fails; EXIT cleanup must restore.
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" SJV_TEST_SEIZE_AS_ROOT=1 bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        DATA="$2"
        LOG="$3"
        : > "${LOG}"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"

        DYNSEC_OWNER_UID=1883
        DYNSEC_OWNER_GID=1883
        DYNSEC_OWNER_MODE=700
        file_owner() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_UID}"; else stat -c %u "$1"; fi
        }
        file_mode() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_MODE}"; else stat -c %a "$1"; fi
        }
        stat() {
            if [[ "$1" == "-c" && "$2" == "%g" && "$3" == "${DATA}" ]]; then
                printf "%s\n" "${DYNSEC_OWNER_GID}"
                return 0
            fi
            command stat "$@"
        }
        chown() {
            local spec="$1" path="$2"
            if [[ "${path}" == "${DATA}" ]]; then
                printf "chown %s\n" "${spec}" >> "${LOG}"
                case "${spec}" in
                    root:1883)
                        DYNSEC_OWNER_UID=0
                        DYNSEC_OWNER_GID=1883
                        printf "seized_flag_before_return=%s restore=%s\n" \
                            "${DYNSEC_DATA_DIR_SEIZED}" "${DYNSEC_DATA_DIR_RESTORE_OWNER}" >> "${LOG}"
                        return 0
                        ;;
                    1883:1883)
                        DYNSEC_OWNER_UID=1883
                        DYNSEC_OWNER_GID=1883
                        printf "restore_chown_ok\n" >> "${LOG}"
                        return 0
                        ;;
                    *)
                        return 1
                        ;;
                esac
            fi
            command chown "$@"
        }
        chmod() {
            local mode="$1" path="${*: -1}"
            if [[ "${path}" == "${DATA}" ]]; then
                printf "chmod %s\n" "${mode}" >> "${LOG}"
                if [[ "${mode}" == "700" && "${DYNSEC_OWNER_UID}" == "0" && "${SJV_SEIZE_CHMOD_FAIL:-0}" == "1" ]]; then
                    printf "seize_chmod_failed\n" >> "${LOG}"
                    SJV_SEIZE_CHMOD_FAIL=0
                    return 1
                fi
                DYNSEC_OWNER_MODE="${mode}"
                return 0
            fi
            command chmod "$@"
        }

        trap "dynsec_bootstrap_cleanup" EXIT
        SJV_SEIZE_CHMOD_FAIL=1
        # fail() exits; EXIT cleanup must still restore because SEIZED was set pre-chown.
        dynsec_seize_data_dir
    ' _ "${REPO_ROOT}/scripts" "${data}" "${T_RUN_DIR}/seize-partial.log"
    t_check "A: partial seize fails closed" test "${T_RC}" -ne 0
    t_check "A: partial seize left restore intent before chmod failure" \
        bash -c '[[ "$1" == *seized_flag_before_return=1* && "$1" == *restore=1883:1883* && "$1" == *seize_chmod_failed* ]]' _ "$(<"${T_RUN_DIR}/seize-partial.log")"
    t_check "A: EXIT cleanup restored ownership to 1883:1883 in shim" \
        bash -c '[[ "$1" == *restore_chown_ok* ]]' _ "$(<"${T_RUN_DIR}/seize-partial.log")"
    t_check "A: data dir mode 700 on disk after partial seize cleanup" \
        test "$(stat -c %a "${data}")" = "700"

    # B: cleanup rm failure must not skip restore; bootstrap/cleanup ends in error.
    dynsec_boot_prepare_base cleanup-rm-fail
    data="$(dynsec_boot_data_dir)"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" SJV_TEST_SEIZE_AS_ROOT=1 bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        DATA="$2"
        LOG="$3"
        : > "${LOG}"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"

        DYNSEC_OWNER_UID=1883
        DYNSEC_OWNER_GID=1883
        DYNSEC_OWNER_MODE=700
        file_owner() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_UID}"; else stat -c %u "$1"; fi
        }
        file_mode() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_MODE}"; else stat -c %a "$1"; fi
        }
        stat() {
            if [[ "$1" == "-c" && "$2" == "%g" && "$3" == "${DATA}" ]]; then
                printf "%s\n" "${DYNSEC_OWNER_GID}"
                return 0
            fi
            command stat "$@"
        }
        chown() {
            local spec="$1" path="$2"
            if [[ "${path}" == "${DATA}" ]]; then
                printf "chown %s\n" "${spec}" >> "${LOG}"
                case "${spec}" in
                    root:1883) DYNSEC_OWNER_UID=0; DYNSEC_OWNER_GID=1883; return 0 ;;
                    1883:1883) DYNSEC_OWNER_UID=1883; DYNSEC_OWNER_GID=1883; printf "restore_chown_ok\n" >> "${LOG}"; return 0 ;;
                    *) return 1 ;;
                esac
            fi
            command chown "$@"
        }
        chmod() {
            local mode="$1" path="${*: -1}"
            if [[ "${path}" == "${DATA}" ]]; then
                DYNSEC_OWNER_MODE="${mode}"
                return 0
            fi
            command chmod "$@"
        }
        rm() {
            {
                printf "rm"
                printf " %q" "$@"
                printf "\n"
            } >> "${LOG}"
            if [[ "$*" == *".dynamic-security.json.staging."* ]]; then
                printf "rm_staging_failed\n" >> "${LOG}"
                return 1
            fi
            command rm "$@"
        }

        trap "dynsec_bootstrap_cleanup" EXIT
        dynsec_seize_data_dir
        staged="$(dynsec_make_staging_file "${DATA}")"
        DYNSEC_STAGED_FILE="${staged}"
        printf "{}\n" > "${staged}"
        set +e
        dynsec_bootstrap_cleanup
        rc=$?
        set -e
        printf "cleanup_rc=%s owner=%s mode=%s seized=%s\n" \
            "${rc}" "${DYNSEC_OWNER_UID}:${DYNSEC_OWNER_GID}" "${DYNSEC_OWNER_MODE}" "${DYNSEC_DATA_DIR_SEIZED}" >> "${LOG}"
        [[ "${rc}" -ne 0 ]]
        [[ "${DYNSEC_OWNER_UID}:${DYNSEC_OWNER_GID}" == "1883:1883" ]]
        [[ "${DYNSEC_OWNER_MODE}" == "700" ]]
        [[ "${DYNSEC_DATA_DIR_SEIZED}" -eq 0 ]]
        trap - EXIT
        exit 0
    ' _ "${REPO_ROOT}/scripts" "${data}" "${T_RUN_DIR}/cleanup-rm-fail.log"
    t_check "B: cleanup rm failure still restored 1883:1883 mode 700" test "${T_RC}" -eq 0
    t_check "B: cleanup logged staging rm failure and restore" \
        bash -c '[[ "$1" == *rm_staging_failed* && "$1" == *restore_chown_ok* && "$1" == *cleanup_rc=1* ]]' _ "$(<"${T_RUN_DIR}/cleanup-rm-fail.log")"

    # C: first restore fails, flag stays set; cleanup retries; repeated failure is CRITICAL.
    dynsec_boot_prepare_base restore-fail
    data="$(dynsec_boot_data_dir)"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" SJV_TEST_SEIZE_AS_ROOT=1 bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        DATA="$2"
        LOG="$3"
        : > "${LOG}"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"

        DYNSEC_OWNER_UID=1883
        DYNSEC_OWNER_GID=1883
        DYNSEC_OWNER_MODE=700
        RESTORE_FAILS_LEFT=1
        file_owner() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_UID}"; else stat -c %u "$1"; fi
        }
        file_mode() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_MODE}"; else stat -c %a "$1"; fi
        }
        stat() {
            if [[ "$1" == "-c" && "$2" == "%g" && "$3" == "${DATA}" ]]; then
                printf "%s\n" "${DYNSEC_OWNER_GID}"
                return 0
            fi
            command stat "$@"
        }
        chown() {
            local spec="$1" path="$2"
            if [[ "${path}" == "${DATA}" ]]; then
                printf "chown %s\n" "${spec}" >> "${LOG}"
                case "${spec}" in
                    root:1883) DYNSEC_OWNER_UID=0; DYNSEC_OWNER_GID=1883; return 0 ;;
                    1883:1883)
                        printf "restore_attempt seized=%s\n" "${DYNSEC_DATA_DIR_SEIZED}" >> "${LOG}"
                        if [[ "${RESTORE_FAILS_LEFT}" -gt 0 ]]; then
                            RESTORE_FAILS_LEFT=$((RESTORE_FAILS_LEFT - 1))
                            printf "restore_chown_fail\n" >> "${LOG}"
                            return 1
                        fi
                        DYNSEC_OWNER_UID=1883
                        DYNSEC_OWNER_GID=1883
                        printf "restore_chown_ok\n" >> "${LOG}"
                        return 0
                        ;;
                    *) return 1 ;;
                esac
            fi
            command chown "$@"
        }
        chmod() {
            local mode="$1" path="${*: -1}"
            if [[ "${path}" == "${DATA}" ]]; then
                DYNSEC_OWNER_MODE="${mode}"
                return 0
            fi
            command chmod "$@"
        }

        dynsec_seize_data_dir
        set +e
        dynsec_restore_data_dir
        first_rc=$?
        set -e
        printf "first_restore_rc=%s seized=%s restore_owner=%s\n" \
            "${first_rc}" "${DYNSEC_DATA_DIR_SEIZED}" "${DYNSEC_DATA_DIR_RESTORE_OWNER}" >> "${LOG}"
        [[ "${first_rc}" -ne 0 ]]
        [[ "${DYNSEC_DATA_DIR_SEIZED}" -eq 1 ]]
        [[ "${DYNSEC_DATA_DIR_RESTORE_OWNER}" == "1883:1883" ]]

        set +e
        dynsec_bootstrap_cleanup
        cleanup_rc=$?
        set -e
        printf "cleanup_rc=%s seized=%s owner=%s\n" \
            "${cleanup_rc}" "${DYNSEC_DATA_DIR_SEIZED}" "${DYNSEC_OWNER_UID}:${DYNSEC_OWNER_GID}" >> "${LOG}"
        [[ "${cleanup_rc}" -eq 0 ]]
        [[ "${DYNSEC_DATA_DIR_SEIZED}" -eq 0 ]]
        [[ "${DYNSEC_OWNER_UID}:${DYNSEC_OWNER_GID}" == "1883:1883" ]]
    ' _ "${REPO_ROOT}/scripts" "${data}" "${T_RUN_DIR}/restore-retry.log"
    t_check "C: first restore failure keeps seize flag for retry" test "${T_RC}" -eq 0
    t_check "C: cleanup retried restore after first failure" \
        bash -c '[[ "$1" == *restore_chown_fail* && "$1" == *restore_chown_ok* && "$1" == *first_restore_rc=1* && "$1" == *seized=1*restore_owner=1883:1883* ]]' _ "$(<"${T_RUN_DIR}/restore-retry.log")"

    # C repeated failure: restore always fails → CRITICAL fail-closed.
    dynsec_boot_prepare_base restore-critical
    data="$(dynsec_boot_data_dir)"
    t_run env NO_COLOR=1 SJV_TEST_BASE_DIR="${T_BASE}" SJV_TEST_SEIZE_AS_ROOT=1 bash -c '
        set -Eeuo pipefail
        SCRIPT_DIR="$1"
        DATA="$2"
        source "${SCRIPT_DIR}/config.sh"
        source "${SCRIPT_DIR}/lib/logging.sh"
        source "${SCRIPT_DIR}/lib/common.sh"
        source "${SCRIPT_DIR}/lib/mosquitto/dynsec_bootstrap.sh"

        DYNSEC_OWNER_UID=1883
        DYNSEC_OWNER_GID=1883
        DYNSEC_OWNER_MODE=700
        file_owner() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_UID}"; else stat -c %u "$1"; fi
        }
        file_mode() {
            if [[ "$1" == "${DATA}" ]]; then printf "%s\n" "${DYNSEC_OWNER_MODE}"; else stat -c %a "$1"; fi
        }
        stat() {
            if [[ "$1" == "-c" && "$2" == "%g" && "$3" == "${DATA}" ]]; then
                printf "%s\n" "${DYNSEC_OWNER_GID}"
                return 0
            fi
            command stat "$@"
        }
        chown() {
            local spec="$1" path="$2"
            if [[ "${path}" == "${DATA}" ]]; then
                case "${spec}" in
                    root:1883) DYNSEC_OWNER_UID=0; DYNSEC_OWNER_GID=1883; return 0 ;;
                    1883:1883) return 1 ;;
                    *) return 1 ;;
                esac
            fi
            command chown "$@"
        }
        chmod() {
            local mode="$1" path="${*: -1}"
            if [[ "${path}" == "${DATA}" ]]; then
                DYNSEC_OWNER_MODE="${mode}"
                return 0
            fi
            command chmod "$@"
        }

        dynsec_seize_data_dir
        dynsec_bootstrap_cleanup
    ' _ "${REPO_ROOT}/scripts" "${data}"
    t_check "C: repeated restore failure exits non-zero" test "${T_RC}" -ne 0
    t_check "C: repeated restore failure prints CRITICAL" t_contains "${T_OUT}" "CRITICAL"
    t_check "C: CRITICAL names manual chown fix" t_contains "${T_OUT}" "chown 1883:1883"
}

run_dynsec_bootstrap_tests() {
    print_header "Mosquitto Dynamic Security bootstrap"
    chmod +x "${DYNSEC_FAKE_DOCKER}" "${DYNSEC_INIT}" 2>/dev/null || true
    test_dynsec_assemble_unit
    test_dynsec_bootstrap_offline
    test_dynsec_bootstrap_workdir_cleanup_on_error
    test_dynsec_bootstrap_atomic_race
    test_dynsec_bootstrap_staging_symlink
    test_dynsec_bootstrap_staging_toctou
    test_dynsec_bootstrap_seize_restore_failures
    test_dynsec_bootstrap_wrong_mode_dir
    test_dynsec_pinned_image_smoke
}
