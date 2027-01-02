#!/usr/bin/env bash
# The only file allowed to invoke docker. Every call is a fixed subcommand
# against this project's networks and the containers sjv-traefik,
# sjv-crowdsec and sjv-backup. PostgreSQL is not on that allow-list.
# backup.sh reaches it only through the fixed commands below.
# Setting the sjv_provision password uses only the dedicated helpers
# docker_postgres_provision_role_state and
# docker_postgres_set_provision_password. Those helpers keep the container
# sjv-postgresql, the database PG_DB, the bootstrap user PG_BOOTSTRAP_USER
# and the role sjv_provision fixed. They do not widen docker_require_service
# or docker_postgres_exec.
# Setting the sjv_decode_d5 password uses only the dedicated helpers
# docker_postgres_decode_d5_role_state and
# docker_postgres_set_decode_d5_password. Those helpers keep the container
# sjv-postgresql, the database PG_DB, the bootstrap user PG_BOOTSTRAP_USER
# and the role sjv_decode_d5 fixed. They do not widen docker_require_service
# or docker_postgres_exec.
# Dynsec bootstrap may call docker_mosquitto_passwd_u (network-none,
# read-only, digest-pinned mosquitto_passwd -U). ESP account administration
# may call docker_mqtt_users: one-shot sjv-collector:local on sjv-mqtt-admin,
# request JSON on stdin, no database credentials and no dynsec JSON mount.
# Nothing here removes a network, a volume or another project.
# The N2 restore test may call the docker_n2_* helpers below. Those helpers
# inspect the live PostgreSQL container read-only and create or remove only
# containers named sjv-n2-restore-* or sjv-n2-dump-*. They do not change the
# production service allow-list.
# The N4 snapshot restore test may call the docker_n4_* helpers below. Those
# helpers read the Restic repository through a one-shot sjv-backup container
# and create or remove only containers named sjv-n4-restic-*, sjv-n4-restore-*
# or sjv-n4-dump-*. They do not mount the live PGDATA or the live repository.
# wmbusmeters build and one-shot image checks use only the fixed helpers
# docker_build_wmbusmeters and docker_wmbusmeters_*. Callers cannot choose
# the image, the tag, the build context or extra Docker options.
# Collector build and start use only the fixed helpers docker_build_collector,
# docker_compose_up_collector, docker_collector_assert_compose,
# docker_collector_running and docker_collector_logs. Those helpers accept
# only container sjv-collector and image sjv-collector:local. They do not
# widen docker_require_service.
# D5 URL preparation may call docker_postgres_decode_d5_ipv4. That helper
# inspects only sjv-postgresql and sjv-internal and prints one current IPv4.
# NetworkSettings.Networks is a map of network name to EndpointSettings.
# EndpointSettings.IPAMConfig is a nullable EndpointIPAMConfig struct with
# IPv4Address, IPv6Address and LinkLocalIPs. It is not a slice. Current
# Docker does not provide NetworkSettings.SecondaryIPAddresses, so that
# field is not inspected. A failed inspect template is a failure, not empty
# success. The helper returns 1 immediately on inspect or validation
# failure and does not rely on errexit or on fail() exiting the process.
# Callers must check the helper status; a later IPv4 print must never
# replace a failed inspect. The helper does not change containers,
# networks or addresses.

docker_require_managed_name() {
    case "$1" in
        sjv-proxy|sjv-internal|sjv-mqtt|sjv-mqtt-admin|sjv-egress) ;;
        *) fail "Refusing to touch Docker network ${1}." ;;
    esac
}

docker_require_service() {
    case "$1" in
        sjv-traefik|sjv-crowdsec|sjv-backup) ;;
        *) fail "Refusing to touch container ${1}." ;;
    esac
}

docker_network_exists() {
    docker_require_managed_name "$1"
    docker network inspect "$1" >/dev/null 2>&1
}

docker_network_ls_names() {
    docker network ls --format '{{.Name}}'
}

docker_network_subnet() {
    docker network inspect --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}' "$1"
}

docker_network_gateway() {
    docker network inspect --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}' "$1"
}

docker_network_internal() {
    local value
    value="$(docker network inspect --format '{{.Internal}}' "$1")"
    if [[ "${value}" == true ]]; then
        printf '%s\n' yes
    else
        printf '%s\n' no
    fi
}

docker_network_label() {
    local name="$1" key="$2"
    docker network inspect --format "{{index .Labels \"${key}\"}}" "${name}"
}

docker_network_create() {
    local name="$1" subnet="$2" gateway="$3" internal="$4"
    docker_require_managed_name "${name}"
    if [[ "${internal}" == yes ]]; then
        docker network create --driver bridge --internal \
            --subnet "${subnet}" --gateway "${gateway}" \
            --label "${NETWORK_LABEL}=true" \
            --label "${NETWORK_ROLE_LABEL}=${name}" \
            "${name}" >/dev/null
    else
        docker network create --driver bridge \
            --subnet "${subnet}" --gateway "${gateway}" \
            --label "${NETWORK_LABEL}=true" \
            --label "${NETWORK_ROLE_LABEL}=${name}" \
            "${name}" >/dev/null
    fi
}

docker_container_project() {
    docker_require_service "$1"
    docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$1"
}

docker_exec() {
    docker_require_service "$1"
    docker exec "$@"
}

docker_exec_timeout() {
    local seconds="$1"
    shift
    docker_require_service "$1"
    command -v timeout >/dev/null 2>&1 || fail "Required command not found: timeout."
    timeout -k 1 "${seconds}" docker exec "$@"
}

docker_container_running() {
    docker_require_service "$1"
    docker inspect -f '{{.State.Running}}' "$1"
}

docker_container_started() {
    docker_require_service "$1"
    docker inspect -f '{{.State.StartedAt}}' "$1"
}

docker_restart() {
    docker_require_service "$1"
    docker restart "$1" >/dev/null
}

# Compose is always pointed at this stack. Callers pass only "up -d" and the
# service names; they cannot select another project from this function.
docker_cli_available() {
    command -v docker >/dev/null 2>&1 || return 1
    docker compose version >/dev/null 2>&1
}

# Engine check for the wmbusmeters image scripts. Compose is not required.
docker_engine_available() {
    command -v docker >/dev/null 2>&1 || return 1
    docker info >/dev/null 2>&1
}

# TRAEFIK_PROXY_ADDRESS is computed at render time and is intentionally absent
# from .env. Compose fails closed without it, so the rendered file is the only
# value passed into the compose process.
docker_read_proxy_address() {
    local file="${RUNTIME_DIR}/traefik-proxy-address" address octet
    [[ ! -L "${file}" ]] || fail "Traefik proxy address file is a symlink. Refusing to read it."
    [[ -f "${file}" ]] \
        || fail "Traefik proxy address file is missing. Render the runtime configuration first."
    address="$(<"${file}")"
    [[ "${address}" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] \
        || fail "Traefik proxy address file does not contain an IPv4 address."
    for octet in "${BASH_REMATCH[@]:1}"; do
        [[ "${octet}" == 0 || "${octet}" != 0* ]] \
            || fail "Traefik proxy address file does not contain an IPv4 address."
        (( 10#${octet} <= 255 )) \
            || fail "Traefik proxy address file does not contain an IPv4 address."
    done
    printf '%s\n' "${address}"
}

docker_compose() {
    local address
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot run docker compose."
    case "${1:-}" in
        up) ;;
        *) fail "Refusing docker compose ${1:-<empty>}." ;;
    esac
    address="$(docker_read_proxy_address)"
    TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
        --project-name "${STACK_NAME}" \
        --project-directory "${STACK_DIR}" \
        -f "${STACK_DIR}/compose.yml" \
        "$@"
}

# One-shot repository initialization. The arguments are fixed: callers cannot
# choose a service, a command, or extra Docker options. Compose reads the
# stack directory, so the backup image builds from the synced context
# ${STACK_DIR}/backup and not from the Git checkout. The service command
# replaces the image default. The permanent scheduler is not started.
docker_compose_init_backup() {
    local address
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot run docker compose."
    address="$(docker_read_proxy_address)"
    TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
        --project-name "${STACK_NAME}" \
        --project-directory "${STACK_DIR}" \
        -f "${STACK_DIR}/compose.yml" \
        run --build --rm --no-deps sjv-backup init-repository
}

# Project client identity for local socket commands inside sjv-postgresql.
# Names come from the already parsed runtime environment. Passwords are not
# read here: docker exec uses the container unix socket, and that socket is
# trust for project roles. The OS account postgres is not a database role.
docker_postgres_client_user() {
    local user="${RUNTIME_ENV[PG_BOOTSTRAP_USER]:-}"
    [[ "${user}" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] \
        || fail "PostgreSQL bootstrap user is missing or invalid."
    [[ "${user}" != postgres && "${user}" != pg_* ]] \
        || fail "PostgreSQL bootstrap user is not a project role."
    printf '%s\n' "${user}"
}

docker_postgres_client_db() {
    local db="${RUNTIME_ENV[PG_DB]:-}"
    [[ "${db}" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] \
        || fail "PostgreSQL database name is missing or invalid."
    printf '%s\n' "${db}"
}

# Fixed commands in the already running PostgreSQL container. Passwords are
# not accepted as arguments. pg_dump, pg_isready and psql run as the OS user
# postgres and connect as PG_BOOTSTRAP_USER to PG_DB. pgBackRest keeps the OS
# user postgres and its current peer authentication. The general allow-list
# still refuses restart and arbitrary exec against this container.
docker_postgres_exec() {
    local user="" db=""
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot run docker."
    case "$1" in
        pg_isready)
            [[ $# -eq 1 ]] || fail "Refusing pg_isready arguments."
            user="$(docker_postgres_client_user)"
            db="$(docker_postgres_client_db)"
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" \
                pg_isready -d "${db}" -U "${user}" -q
            ;;
        pgbackrest)
            case "${2:-}" in
                info)
                    [[ $# -eq 3 && "${3:-}" == "--output=json" ]] || fail "Refusing pgbackrest info arguments."
                    ;;
                stanza-create|check)
                    [[ $# -eq 2 ]] || fail "Refusing pgbackrest arguments."
                    ;;
                backup)
                    [[ $# -eq 3 && ( "${3:-}" == "--type=full" || "${3:-}" == "--type=diff" ) ]] \
                        || fail "Refusing pgbackrest backup arguments."
                    ;;
                *) fail "Refusing pgbackrest command." ;;
            esac
            shift
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" pgbackrest --stanza=sjv "$@"
            ;;
        pg_dump)
            db="$(docker_postgres_client_db)"
            [[ $# -eq 4 && "${2:-}" == "-Fc" && "${3:-}" == "--no-password" && "${4:-}" == "--dbname=${db}" ]] \
                || fail "Refusing pg_dump arguments."
            user="$(docker_postgres_client_user)"
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" \
                pg_dump -Fc --no-password -U "${user}" --dbname="${db}"
            ;;
        psql)
            [[ $# -eq 1 ]] || fail "Refusing psql arguments."
            user="$(docker_postgres_client_user)"
            db="$(docker_postgres_client_db)"
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" \
                psql -d "${db}" -U "${user}" -v ON_ERROR_STOP=1 -Atqc \
                "SELECT CASE WHEN to_regclass('public.meter_aes_keys') IS NOT NULL THEN CASE WHEN EXISTS (SELECT 1 FROM meter_aes_keys) THEN 'present' ELSE 'none' END WHEN to_regclass('public.meters') IS NULL THEN 'absent' WHEN EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'meters' AND column_name = 'aes_key_enc') AND EXISTS (SELECT 1 FROM meters WHERE aes_key_enc IS NOT NULL) THEN 'present' ELSE 'none' END"
            ;;
        *)
            fail "Refusing postgres command."
            ;;
    esac
}

# Live PostgreSQL stays outside docker_require_service. These helpers never
# accept a container name, a role name, SQL text or extra Docker options.
# The password itself is not an argument: docker_postgres_set_provision_password
# reads two stdin lines and forwards them to psql \password.
# PostgreSQL 19 REL_19_STABLE psql \password calls simple_prompt_extended,
# which opens /dev/tty first and falls back to stdin only when that open fails.
# docker exec uses -i and never -t, so this helper does not allocate a
# pseudo-TTY. Whether /dev/tty is then unavailable inside sjv-postgresql is a
# live Docker property and is not established by this source reading.
# PQchangePassword encrypts on the client and sends ALTER USER with the verifier.

docker_postgres_require_provision_target() {
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot run docker."
    [[ "${POSTGRES_CONTAINER}" == "sjv-postgresql" ]] \
        || fail "PostgreSQL container is not sjv-postgresql."
}

docker_postgres_require_running() {
    local running=""
    docker_postgres_require_provision_target
    running="$(docker inspect -f '{{.State.Running}}' sjv-postgresql 2>/dev/null || true)"
    [[ "${running}" == true ]] || fail "sjv-postgresql is not running."
}

# Prints missing, unready, unset or set. Never prints a password verifier.
docker_postgres_provision_role_state() {
    local user="" db="" state=""
    [[ $# -eq 0 ]] || fail "Provision role state helper accepts no arguments."
    docker_postgres_require_running
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    state="$(
        docker exec -u postgres -e LC_ALL=C sjv-postgresql \
            psql -d "${db}" -U "${user}" --no-psqlrc --no-password \
            -v ON_ERROR_STOP=1 -Atqc \
            "SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_provision') THEN 'missing' WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_provision' AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls AND NOT rolinherit) THEN 'unready' WHEN EXISTS (SELECT 1 FROM pg_auth_members AS membership JOIN pg_roles AS granted ON granted.oid = membership.roleid JOIN pg_roles AS member ON member.oid = membership.member WHERE granted.rolname = 'sjv_owner' AND member.rolname = 'sjv_provision') THEN 'unready' WHEN EXISTS (SELECT 1 FROM pg_authid WHERE rolname = 'sjv_provision' AND rolpassword IS NOT NULL) THEN 'set' ELSE 'unset' END"
    )" || fail "Unable to read the sjv_provision role state."
    case "${state}" in
        missing|unready|unset|set)
            printf '%s\n' "${state}"
            ;;
        *)
            fail "sjv_provision role state is unusable."
            ;;
    esac
}

# Sets only sjv_provision. stdin must carry the new password twice.
# Extra arguments are refused. Success is the psql exit status, not a log line.
docker_postgres_set_provision_password() {
    local user="" db="" first="" second="" rc=0
    [[ $# -eq 0 ]] || fail "Provision password helper accepts no arguments."
    docker_postgres_require_running
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    IFS= read -r first || fail "Provision password input is incomplete."
    IFS= read -r second || fail "Provision password confirmation is incomplete."
    [[ -n "${first}" && "${first}" == "${second}" ]] \
        || fail "Provision password confirmation failed."
    printf '%s\n%s\n' "${first}" "${second}" \
        | docker exec -i -u postgres -e LC_ALL=C -e PSQL_HISTORY=/dev/null sjv-postgresql \
            psql -d "${db}" -U "${user}" --no-psqlrc --no-password \
            -v ON_ERROR_STOP=1 -c '\password sjv_provision' || rc=$?
    first=""
    second=""
    return "${rc}"
}

# Live PostgreSQL stays outside docker_require_service. These helpers never
# accept a container name, a role name, SQL text or extra Docker options.
# The password itself is not an argument: docker_postgres_set_decode_d5_password
# reads two stdin lines and forwards them to psql \password.
# docker exec uses -i and never -t, so this helper does not allocate a
# pseudo-TTY. Role readiness follows migration 0042: LOGIN, NOSUPERUSER,
# NOCREATEDB, NOCREATEROLE, NOINHERIT, NOBYPASSRLS, and no membership in
# either direction.

# Prints missing, unready, unset or set. Never prints a password verifier.
docker_postgres_decode_d5_role_state() {
    local user="" db="" state=""
    [[ $# -eq 0 ]] || fail "Decode D5 role state helper accepts no arguments."
    docker_postgres_require_running
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    state="$(
        docker exec -u postgres -e LC_ALL=C sjv-postgresql \
            psql -d "${db}" -U "${user}" --no-psqlrc --no-password \
            -v ON_ERROR_STOP=1 -Atqc \
            "SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_decode_d5') THEN 'missing' WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sjv_decode_d5' AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit AND NOT rolbypassrls) THEN 'unready' WHEN EXISTS (SELECT 1 FROM pg_auth_members AS membership JOIN pg_roles AS member ON member.oid = membership.member WHERE member.rolname = 'sjv_decode_d5') OR EXISTS (SELECT 1 FROM pg_auth_members AS membership JOIN pg_roles AS granted ON granted.oid = membership.roleid WHERE granted.rolname = 'sjv_decode_d5') THEN 'unready' WHEN EXISTS (SELECT 1 FROM pg_authid WHERE rolname = 'sjv_decode_d5' AND rolpassword IS NOT NULL) THEN 'set' ELSE 'unset' END"
    )" || fail "Unable to read the sjv_decode_d5 role state."
    case "${state}" in
        missing|unready|unset|set)
            printf '%s\n' "${state}"
            ;;
        *)
            fail "sjv_decode_d5 role state is unusable."
            ;;
    esac
}

# Sets only sjv_decode_d5. stdin must carry the new password twice.
# Extra arguments are refused. Success is the psql exit status, not a log line.
docker_postgres_set_decode_d5_password() {
    local user="" db="" first="" second="" rc=0
    [[ $# -eq 0 ]] || fail "Decode D5 password helper accepts no arguments."
    docker_postgres_require_running
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    IFS= read -r first || fail "Decode D5 password input is incomplete."
    IFS= read -r second || fail "Decode D5 password confirmation is incomplete."
    [[ -n "${first}" && "${first}" == "${second}" ]] \
        || fail "Decode D5 password confirmation failed."
    printf '%s\n%s\n' "${first}" "${second}" \
        | docker exec -i -u postgres -e LC_ALL=C -e PSQL_HISTORY=/dev/null sjv-postgresql \
            psql -d "${db}" -U "${user}" --no-psqlrc --no-password \
            -v ON_ERROR_STOP=1 -c '\password sjv_decode_d5' || rc=$?
    first=""
    second=""
    return "${rc}"
}

# Runs a fixed docker inspect format against sjv-postgresql.
# A non-zero inspect status is a failure. Empty output is not treated as
# success for that failure. Extra arguments are refused. The helper returns
# 1 immediately after a failed inspect and never lets later output turn
# that failure into success. It does not rely on set -e or on fail().
docker_postgres_decode_d5_inspect_format() {
    local format="$1" out="" inspect_rc=0
    if [[ $# -ne 1 ]]; then
        error "Decode D5 inspect helper accepts one format."
        return 1
    fi
    out="$(docker inspect -f "${format}" sjv-postgresql)" || inspect_rc=$?
    if [[ "${inspect_rc}" -ne 0 ]]; then
        error "Docker inspect of sjv-postgresql failed."
        return 1
    fi
    printf '%s' "${out}"
}

# Runs a fixed docker network inspect format against sjv-internal.
# A non-zero inspect status is a failure. The helper returns 1 immediately
# and never lets later output turn that failure into success.
docker_postgres_decode_d5_network_format() {
    local format="$1" out="" inspect_rc=0
    if [[ $# -ne 1 ]]; then
        error "Decode D5 network inspect helper accepts one format."
        return 1
    fi
    out="$(docker network inspect -f "${format}" sjv-internal)" || inspect_rc=$?
    if [[ "${inspect_rc}" -ne 0 ]]; then
        error "Docker network inspect of sjv-internal failed."
        return 1
    fi
    printf '%s' "${out}"
}

# Read-only discovery of the current PostgreSQL endpoint for D5.
# Prints one IPv4. Extra arguments are refused. Does not print secrets.
# Compose does not pin the PostgreSQL IPv4, so a null IPAMConfig is the
# unpinned case and is accepted. A present IPAMConfig must carry a valid
# IPv4Address equal to the assigned IPAddress.
docker_postgres_decode_d5_ipv4() {
    local running="" networks="" net="" ip="" ipam="" ipam_state="" line=""
    local subnet="" gateway="" count=0 ip_count=0 host_int="" net_int="" bcast_int="" gw_int=""
    local -a seen_ips=()

    if [[ $# -ne 0 ]]; then
        error "Decode D5 endpoint helper accepts no arguments."
        return 1
    fi
    if [[ "${POSTGRES_CONTAINER}" != "sjv-postgresql" ]]; then
        error "PostgreSQL container is not sjv-postgresql."
        return 1
    fi
    if [[ "${NETWORK_INTERNAL}" != "sjv-internal" ]]; then
        error "Internal network is not sjv-internal."
        return 1
    fi

    if ! docker inspect sjv-postgresql >/dev/null; then
        error "sjv-postgresql does not exist."
        return 1
    fi
    if ! running="$(docker_postgres_decode_d5_inspect_format '{{.State.Running}}')"; then
        error "Docker inspect of sjv-postgresql failed."
        return 1
    fi
    if [[ "${running}" != true ]]; then
        error "sjv-postgresql is not running."
        return 1
    fi
    if ! docker network inspect sjv-internal >/dev/null; then
        error "Docker network sjv-internal is missing."
        return 1
    fi

    # shellcheck disable=SC2016 # Docker templates must keep $name unexpanded by the shell
    if ! networks="$(docker_postgres_decode_d5_inspect_format '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}')"; then
        error "Docker inspect of sjv-postgresql failed."
        return 1
    fi
    while IFS= read -r net || [[ -n "${net}" ]]; do
        [[ -n "${net}" ]] || continue
        count=$((count + 1))
        if [[ "${net}" != "sjv-internal" ]]; then
            error "sjv-postgresql is not connected only to sjv-internal."
            return 1
        fi
    done <<< "${networks}"
    if [[ "${count}" -ne 1 ]]; then
        error "sjv-postgresql network attachment is missing or ambiguous."
        return 1
    fi

    if ! ip="$(docker_postgres_decode_d5_inspect_format '{{with index .NetworkSettings.Networks "sjv-internal"}}{{.IPAddress}}{{end}}')"; then
        error "Docker inspect of sjv-postgresql failed."
        return 1
    fi
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ -n "${line}" ]] || continue
        ip_count=$((ip_count + 1))
        seen_ips+=("${line}")
    done <<< "${ip}"
    if [[ "${ip_count}" -ne 1 ]]; then
        error "sjv-postgresql IPv4 address is missing or ambiguous."
        return 1
    fi
    ip="${seen_ips[0]}"
    if [[ -z "${ip}" ]]; then
        error "sjv-postgresql has no IPv4 address on sjv-internal."
        return 1
    fi
    if ! env_ipv4_ok "${ip}"; then
        error "sjv-postgresql IPv4 address is invalid."
        return 1
    fi

    if ! ipam_state="$(docker_postgres_decode_d5_inspect_format '{{with index .NetworkSettings.Networks "sjv-internal"}}{{if .IPAMConfig}}present{{else}}absent{{end}}{{end}}')"; then
        error "Docker inspect of sjv-postgresql failed."
        return 1
    fi
    case "${ipam_state}" in
        absent) ;;
        present)
            if ! ipam="$(docker_postgres_decode_d5_inspect_format '{{with index .NetworkSettings.Networks "sjv-internal"}}{{with .IPAMConfig}}{{.IPv4Address}}{{end}}{{end}}')"; then
                error "Docker inspect of sjv-postgresql failed."
                return 1
            fi
            if [[ -z "${ipam}" ]]; then
                error "sjv-postgresql IPAMConfig is missing an IPv4 address."
                return 1
            fi
            if ! env_ipv4_ok "${ipam}"; then
                error "sjv-postgresql IPAMConfig IPv4 address is invalid."
                return 1
            fi
            if [[ "${ipam}" != "${ip}" ]]; then
                error "sjv-postgresql IPAMConfig IPv4 address does not match the assigned address."
                return 1
            fi
            ;;
        *)
            error "sjv-postgresql IPAMConfig state is missing or invalid."
            return 1
            ;;
    esac

    if ! subnet="$(docker_postgres_decode_d5_network_format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"; then
        error "Docker network inspect of sjv-internal failed."
        return 1
    fi
    if ! gateway="$(docker_postgres_decode_d5_network_format '{{range .IPAM.Config}}{{.Gateway}}{{end}}')"; then
        error "Docker network inspect of sjv-internal failed."
        return 1
    fi
    if ! env_cidr_ok "${subnet}"; then
        error "sjv-internal subnet is invalid."
        return 1
    fi
    if ! env_cidr_contains_ip "${subnet}" "${ip}"; then
        error "sjv-postgresql IPv4 address is outside sjv-internal."
        return 1
    fi
    if ! host_int="$(env_ipv4_to_int "${ip}")"; then
        error "sjv-postgresql IPv4 address is invalid."
        return 1
    fi
    if ! net_int="$(env_ipv4_to_int "${subnet%/*}")"; then
        error "sjv-internal network address is invalid."
        return 1
    fi
    if ! bcast_int="$(env_cidr_broadcast_int "${subnet}")"; then
        error "sjv-internal broadcast address is invalid."
        return 1
    fi
    if (( host_int == net_int )); then
        error "sjv-postgresql IPv4 address is the sjv-internal network address."
        return 1
    fi
    if (( host_int == bcast_int )); then
        error "sjv-postgresql IPv4 address is the sjv-internal broadcast address."
        return 1
    fi
    if env_ipv4_ok "${gateway}"; then
        if ! gw_int="$(env_ipv4_to_int "${gateway}")"; then
            error "sjv-internal gateway address is invalid."
            return 1
        fi
        if (( host_int == gw_int )); then
            error "sjv-postgresql IPv4 address is the sjv-internal gateway."
            return 1
        fi
    fi
    printf '%s\n' "${ip}"
    return 0
}

# One-shot mosquitto_passwd -U inside the pinned Mosquitto image.
# Used by dynsec bootstrap only. No -e, no password argv, network none,
# read-only root, bind-mount limited to an /dev/shm work directory.
# Inherited MQTT password variables are removed from the Docker CLI
# environment before the process starts. Passwords stay on the hashed
# file, not in Docker argv or the Docker process environment.
docker_mosquitto_passwd_u() {
    local image="$1" work_dir="$2" passwd_file_name="$3"
    local approved_image="docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98"
    [[ "${image}" == "${approved_image}" ]] \
        || fail "Refusing mosquitto_passwd image that is not the approved pin."
    case "${work_dir}" in
        /dev/shm/sjv-dynsec.*)
            [[ -d "${work_dir}" && ! -L "${work_dir}" ]] \
                || fail "mosquitto_passwd work directory is missing."
            ;;
        *)
            fail "mosquitto_passwd work directory must be under /dev/shm/sjv-dynsec.*"
            ;;
    esac
    [[ "${passwd_file_name}" != /* && "${passwd_file_name}" != *..* && "${passwd_file_name}" != */* ]] \
        || fail "Unsafe mosquitto password file name."
    env -u MQTT_ADMIN_PASSWORD \
        -u MQTT_COLLECTOR_PASSWORD \
        -u MQTT_HEALTHCHECK_PASSWORD \
        docker run --rm \
        --network none \
        --read-only \
        --user "${EUID}:$(id -g)" \
        --tmpfs '/tmp:rw,noexec,nosuid,size=8m' \
        -v "${work_dir}:/work:rw" \
        --entrypoint /usr/bin/mosquitto_passwd \
        "${image}" \
        -H sha512-pbkdf2 \
        -U "/work/${passwd_file_name}"
}

# One-shot ESP account administration. The collector image already contains
# the locked paho-mqtt 2.2.0 runtime. Secrets travel only on stdin. The
# container joins only sjv-mqtt-admin, mounts the helper read-only, and never
# receives PostgreSQL settings or the live dynamic-security.json.
# sjv-mosquitto stays reachable for Traefik and the collector on sjv-internal.
docker_mqtt_users() {
    local image="sjv-collector:local"
    local helper_dir="${GIT_DIR}/scripts/lib/mosquitto"
    local running internal mosq_nets pg_nets members member_count member
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode cannot run docker."
    [[ -d "${helper_dir}" && ! -L "${helper_dir}" ]] \
        || fail "MQTT account helper directory is missing."
    [[ -f "${helper_dir}/dynsec_users.py" && ! -L "${helper_dir}/dynsec_users.py" ]] \
        || fail "MQTT account helper is missing."
    docker image inspect "${image}" >/dev/null 2>&1 \
        || fail "Collector image ${image} is missing. Build it before managing ESP accounts."
    running="$(docker inspect -f '{{.State.Running}}' sjv-mosquitto 2>/dev/null || true)"
    [[ "${running}" == true ]] || fail "sjv-mosquitto is not running."
    docker network inspect sjv-mqtt-admin >/dev/null 2>&1 \
        || fail "sjv-mqtt-admin is missing or is not an internal network."
    internal="$(docker network inspect --format '{{.Internal}}' sjv-mqtt-admin 2>/dev/null || true)"
    [[ "${internal}" == true ]] || fail "sjv-mqtt-admin is missing or is not an internal network."
    # shellcheck disable=SC2016 # Docker templates must keep $name unexpanded by the shell
    mosq_nets="$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' sjv-mosquitto 2>/dev/null || true)"
    printf '%s\n' "${mosq_nets}" | grep -qx 'sjv-mqtt-admin' \
        || fail "sjv-mosquitto is not attached to sjv-mqtt-admin."
    printf '%s\n' "${mosq_nets}" | grep -qx 'sjv-internal' \
        || fail "sjv-mosquitto is not attached to sjv-internal."
    if docker inspect sjv-postgresql >/dev/null 2>&1; then
        # shellcheck disable=SC2016 # Docker templates must keep $name unexpanded by the shell
        pg_nets="$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' sjv-postgresql 2>/dev/null || true)"
        [[ -n "${pg_nets}" ]] || fail "sjv-postgresql network membership is ambiguous."
        if printf '%s\n' "${pg_nets}" | grep -qx 'sjv-mqtt-admin'; then
            fail "sjv-postgresql must not join sjv-mqtt-admin."
        fi
    fi
    members="$(docker network inspect -f '{{range .Containers}}{{println .Name}}{{end}}' sjv-mqtt-admin 2>/dev/null || true)"
    member_count=0
    member=""
    while IFS= read -r line; do
        [[ -n "${line}" ]] || continue
        member_count=$((member_count + 1))
        member="${line}"
    done <<< "${members}"
    [[ "${member_count}" -eq 1 && "${member}" == sjv-mosquitto ]] \
        || fail "sjv-mqtt-admin must contain only sjv-mosquitto before account administration."
    docker run --rm \
        -i \
        --network sjv-mqtt-admin \
        --read-only \
        --user 10002:10002 \
        --security-opt no-new-privileges:true \
        --cap-drop ALL \
        --tmpfs '/tmp:rw,noexec,nosuid,size=8m' \
        -v "${helper_dir}:/opt/sjv-mqtt-users:ro" \
        --entrypoint /opt/sjv-venv/bin/python \
        "${image}" \
        /opt/sjv-mqtt-users/dynsec_users.py stdio
}

# Read-only resolution. It does not create containers or networks.
docker_compose_config() {
    local address
    address="$(docker_read_proxy_address)"
    TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
        --project-directory "${STACK_DIR}" \
        -f "${STACK_DIR}/compose.yml" \
        config
}

# --- N2 one-shot restore test ------------------------------------------------
# Live PostgreSQL stays outside docker_require_service. These helpers never
# mount the live PGDATA and never mount the pgBackRest repository writable.
# Callers must source scripts/lib/restore/n2.sh first.
# The names below are defined by that library or by restore-test.sh.
# shellcheck disable=SC2154

docker_n2_require_test_container() {
    local name="$1" run_id="$2"
    n2_container_name_valid "${name}" "${run_id}" \
        || fail "Refusing Docker container ${name}."
}

docker_n2_require_work_path() {
    local path="$1" run_id="$2" root=""
    root="$(n2_work_root "${run_id}")" || fail "Invalid N2 run id."
    [[ "${path}" == "${root}" || "${path}" == "${root}/"* ]] \
        || fail "N2 path is outside the run directory."
    [[ "${path}" != *..* ]] || fail "N2 path is unsafe."
    [[ "${path}" != "${POSTGRES_DIR}" && "${path}" != "${POSTGRES_DIR}/"* ]] \
        || fail "N2 path must not be the live PostgreSQL directory."
    [[ "${path}" != "${BACKUP_LOCAL_DIR}/pgbackrest" && "${path}" != "${BACKUP_LOCAL_DIR}/pgbackrest/"* ]] \
        || fail "N2 path must not be the pgBackRest repository."
}

docker_n2_live_inspect() {
    docker inspect -f '{{.Id}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.Image}}' \
        "${POSTGRES_CONTAINER}"
}

docker_n2_live_ports() {
    docker port "${POSTGRES_CONTAINER}"
}

docker_n2_image_id() {
    docker image inspect -f '{{.Id}}' "${N2_IMAGE}"
}

docker_n2_live_version() {
    case "$1" in
        postgres)
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" postgres --version
            ;;
        pgbackrest)
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" pgbackrest version
            ;;
        *)
            fail "Refusing version command."
            ;;
    esac
}

docker_n2_live_info_json() {
    docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" \
        pgbackrest --stanza=sjv info --output=json
}

docker_n2_sql() {
    local target="$1" name="$2" port="$3" query_id="$4" sql="" user="" db=""
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    case "${query_id}" in
        version) sql="SELECT version()" ;;
        alembic) sql="SELECT version_num FROM alembic_version" ;;
        tables) sql="$(n2_table_count_sql)" ;;
        recovery) sql="SELECT pg_is_in_recovery()" ;;
        archive_mode) sql="SELECT current_setting('archive_mode')" ;;
        port) sql="SELECT current_setting('port')" ;;
        *) fail "Refusing SQL query." ;;
    esac
    case "${target}" in
        live)
            [[ "${name}" == "${POSTGRES_CONTAINER}" && "${port}" == "5432" ]] \
                || fail "Refusing live SQL target."
            ;;
        restore|dump)
            docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
            if [[ "${target}" == restore ]]; then
                [[ "${port}" == "${N2_RESTORE_PORT}" ]] || fail "Refusing restore SQL port."
            else
                [[ "${port}" == "5432" ]] || fail "Refusing dump SQL port."
            fi
            ;;
        *)
            fail "Refusing SQL target."
            ;;
    esac
    docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc "${sql}"
}

# Restore-only recovery control. docker_n2_sql can address live, restore and
# dump, so pause inspection and pg_wal_replay_resume stay in helpers that
# accept only the N2 restore container and the restore port.
docker_n2_restore_only() {
    local name="$1" port="$2"
    [[ "${name}" == sjv-n2-restore-"${N2_RUN_ID}" ]] \
        || fail "WAL replay control is allowed only in the restore container."
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    [[ "${port}" == "${N2_RESTORE_PORT}" ]] || fail "Refusing restore SQL port."
}

docker_n2_restore_pause_state() {
    local name="$1" port="$2" user="" db=""
    docker_n2_restore_only "${name}" "${port}"
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc \
        "SELECT pg_get_wal_replay_pause_state()"
}

docker_n2_replay_resume() {
    local name="$1" port="$2" user="" db=""
    docker_n2_restore_only "${name}" "${port}"
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc \
        "SELECT pg_wal_replay_resume()"
}

docker_n2_restore_backup() {
    local name="$1" pgdata="$2" repo="$3"
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    docker_n2_require_work_path "${pgdata}" "${N2_RUN_ID}"
    [[ "${repo}" == "${BACKUP_LOCAL_DIR}/pgbackrest" ]] \
        || fail "N2 restore repository path is not the project repository."
    [[ -d "${pgdata}" && ! -L "${pgdata}" ]] || fail "N2 restore directory is missing."
    [[ -d "${repo}" && ! -L "${repo}" ]] || fail "pgBackRest repository is missing."
    # Keep the container after exit. Cleanup, not --rm, owns removal so an
    # interrupt during restore still leaves a labeled container to verify.
    docker run -d \
        --name "${name}" \
        --network none \
        --user 999:999 \
        --label "${N2_LABEL_KEY}=1" \
        --label "${N2_RUN_LABEL_KEY}=${N2_RUN_ID}" \
        -v "${pgdata}:/var/lib/postgresql" \
        -v "${repo}:/backup/pgbackrest:ro" \
        --entrypoint pgbackrest \
        "${N2_IMAGE}" \
        --stanza=sjv \
        --pg1-path=/var/lib/postgresql/19/docker \
        --set=20261220-120257F \
        --type=immediate \
        restore >/dev/null
    local _attempt status="" code=""
    for _attempt in $(seq 1 3600); do
        status="$(docker inspect -f '{{.State.Status}}' "${name}")"
        if [[ "${status}" == "exited" || "${status}" == "dead" ]]; then
            code="$(docker inspect -f '{{.State.ExitCode}}' "${name}")"
            [[ "${code}" == "0" ]] || return 1
            return 0
        fi
        sleep 1
    done
    return 1
}

docker_n2_start_restore() {
    local name="$1" pgdata="$2" repo="$3"
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    docker_n2_require_work_path "${pgdata}" "${N2_RUN_ID}"
    [[ "${repo}" == "${BACKUP_LOCAL_DIR}/pgbackrest" ]] \
        || fail "N2 restore repository path is not the project repository."
    docker run -d \
        --name "${name}" \
        --network none \
        --label "${N2_LABEL_KEY}=1" \
        --label "${N2_RUN_LABEL_KEY}=${N2_RUN_ID}" \
        -v "${pgdata}:/var/lib/postgresql" \
        -v "${repo}:/backup/pgbackrest:ro" \
        "${N2_IMAGE}" \
        postgres -c archive_mode=off -c port=55432
}

docker_n2_start_dump() {
    local name="$1" pgdata="$2" env_file="$3" dump_file="$4"
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    docker_n2_require_work_path "${pgdata}" "${N2_RUN_ID}"
    docker_n2_require_work_path "${env_file}" "${N2_RUN_ID}"
    docker_n2_require_work_path "${dump_file}" "${N2_RUN_ID}"
    [[ -f "${env_file}" && ! -L "${env_file}" ]] || fail "N2 dump environment file is missing."
    [[ -f "${dump_file}" && ! -L "${dump_file}" ]] || fail "N2 dump copy is missing."
    docker run -d \
        --name "${name}" \
        --network none \
        --label "${N2_LABEL_KEY}=1" \
        --label "${N2_RUN_LABEL_KEY}=${N2_RUN_ID}" \
        --env-file "${env_file}" \
        -v "${pgdata}:/var/lib/postgresql" \
        -v "${dump_file}:/n2/sjv.dump:ro" \
        "${N2_IMAGE}" \
        postgres -c archive_mode=off
}

docker_n2_ready() {
    local name="$1" port="$2" user="" db=""
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        pg_isready -d "${db}" -U "${user}" -p "${port}" -q
}

docker_n2_pg_restore() {
    local name="$1" user="" db=""
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    [[ "${name}" == sjv-n2-dump-"${N2_RUN_ID}" ]] || fail "pg_restore is allowed only in the dump container."
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        pg_restore --no-password --exit-on-error -U "${user}" --dbname="${db}" /n2/sjv.dump
}

docker_n2_amcheck() {
    local name="$1" port="$2" user="" db=""
    [[ "${name}" == sjv-n2-restore-"${N2_RUN_ID}" ]] \
        || fail "amcheck is allowed only in the restore container."
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    [[ "${port}" == "${N2_RESTORE_PORT}" ]] || fail "Refusing restore SQL port."
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    if ! docker exec -u postgres -e LC_ALL=C "${name}" sh -c 'command -v pg_amcheck >/dev/null'; then
        printf '%s\n' unavailable
        return 0
    fi
    if ! docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc \
        "CREATE EXTENSION IF NOT EXISTS amcheck;"; then
        printf '%s\n' "CREATE EXTENSION amcheck failed in the restore container." >&2
        return 1
    fi
    if ! docker exec -u postgres -e LC_ALL=C "${name}" \
        pg_amcheck -d "${db}" -U "${user}" -p "${port}"; then
        printf '%s\n' "pg_amcheck failed in the restore container." >&2
        return 1
    fi
    printf '%s\n' ok
}

docker_n2_logs() {
    local name="$1"
    docker_n2_require_test_container "${name}" "${N2_RUN_ID}"
    docker logs --tail 80 "${name}"
}

# Removes a container only when its run label matches this test run.
# Returns 0 only after the owned container is verified gone. A missing
# container, a foreign label or an inspect error returns 1 and removes nothing
# that could not be proven to belong to this run.
docker_n2_remove_owned() {
    local name="$1" run_id="$2" label="" err="" rc=0
    docker_n2_require_test_container "${name}" "${run_id}"
    err="$(docker inspect -f "{{index .Config.Labels \"${N2_RUN_LABEL_KEY}\"}}" "${name}" 2>&1)" || rc=$?
    if [[ "${rc}" -ne 0 ]]; then
        printf '%s\n' "Cannot verify ${name}: ${err}" >&2
        return 1
    fi
    label="${err}"
    if [[ "${label}" != "${run_id}" ]]; then
        printf '%s\n' "Refusing to remove ${name}: run label does not match." >&2
        return 1
    fi
    docker stop --time 20 "${name}" >/dev/null || true
    docker rm -f "${name}" >/dev/null || return 1
    rc=0
    err="$(docker inspect -f '{{.Id}}' "${name}" 2>&1)" || rc=$?
    if [[ "${rc}" -eq 0 ]]; then
        printf '%s\n' "Container ${name} is still present after removal." >&2
        return 1
    fi
    if ! grep -qiE 'no such object:|no such container:' <<<"${err}"; then
        printf '%s\n' "Cannot confirm removal of ${name}: ${err}" >&2
        return 1
    fi
    return 0
}

# --- N4 one-shot snapshot restore test ---------------------------------------
# Live PostgreSQL stays outside docker_require_service. These helpers never
# mount the live PGDATA and never mount the live pgBackRest repository.
# Callers must source scripts/lib/restore/n4.sh first.
# The names below are defined by that library or by restore-snapshot-test.sh.
# shellcheck disable=SC2154

docker_n4_require_test_container() {
    local name="$1" run_id="$2"
    n4_container_name_valid "${name}" "${run_id}" \
        || fail "Refusing Docker container ${name}."
}

docker_n4_require_work_path() {
    local path="$1" run_id="$2" root=""
    root="$(n4_work_root "${run_id}")" || fail "Invalid N4 run id."
    [[ "${path}" == "${root}" || "${path}" == "${root}/"* ]] \
        || fail "N4 path is outside the run directory."
    [[ "${path}" != *..* ]] || fail "N4 path is unsafe."
    [[ "${path}" != "${POSTGRES_DIR}" && "${path}" != "${POSTGRES_DIR}/"* ]] \
        || fail "N4 path must not be the live PostgreSQL directory."
    [[ "${path}" != "${BACKUP_LOCAL_DIR}/pgbackrest" && "${path}" != "${BACKUP_LOCAL_DIR}/pgbackrest/"* ]] \
        || fail "N4 path must not be the live pgBackRest repository."
}

docker_n4_live_inspect() {
    docker inspect -f '{{.Id}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.Image}}' \
        "${POSTGRES_CONTAINER}"
}

docker_n4_live_ports() {
    docker port "${POSTGRES_CONTAINER}"
}

docker_n4_pg_image_id() {
    docker image inspect -f '{{.Id}}' "${N4_PG_IMAGE}"
}

docker_n4_backup_image_id() {
    docker image inspect -f '{{.Id}}' "${N4_BACKUP_IMAGE}"
}

docker_n4_live_version() {
    case "$1" in
        postgres)
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" postgres --version
            ;;
        pgbackrest)
            docker exec -u postgres -e LC_ALL=C "${POSTGRES_CONTAINER}" pgbackrest version
            ;;
        *)
            fail "Refusing version command."
            ;;
    esac
}

docker_n4_sql() {
    local target="$1" name="$2" port="$3" query_id="$4" sql="" user="" db=""
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    case "${query_id}" in
        version) sql="SELECT version()" ;;
        alembic) sql="SELECT version_num FROM alembic_version" ;;
        tables) sql="$(n4_table_count_sql)" ;;
        recovery) sql="SELECT pg_is_in_recovery()" ;;
        archive_mode) sql="SELECT current_setting('archive_mode')" ;;
        port) sql="SELECT current_setting('port')" ;;
        *) fail "Refusing SQL query." ;;
    esac
    case "${target}" in
        live)
            [[ "${name}" == "${POSTGRES_CONTAINER}" && "${port}" == "5432" ]] \
                || fail "Refusing live SQL target."
            ;;
        restore|dump)
            docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
            if [[ "${target}" == restore ]]; then
                [[ "${port}" == "${N4_RESTORE_PORT}" ]] || fail "Refusing restore SQL port."
            else
                [[ "${port}" == "5432" ]] || fail "Refusing dump SQL port."
            fi
            ;;
        *)
            fail "Refusing SQL target."
            ;;
    esac
    docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc "${sql}"
}

docker_n4_restore_only() {
    local name="$1" port="$2"
    [[ "${name}" == sjv-n4-restore-"${N4_RUN_ID}" ]] \
        || fail "WAL replay control is allowed only in the restore container."
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    [[ "${port}" == "${N4_RESTORE_PORT}" ]] || fail "Refusing restore SQL port."
}

docker_n4_restore_pause_state() {
    local name="$1" port="$2" user="" db=""
    docker_n4_restore_only "${name}" "${port}"
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc \
        "SELECT pg_get_wal_replay_pause_state()"
}

docker_n4_replay_resume() {
    local name="$1" port="$2" user="" db=""
    docker_n4_restore_only "${name}" "${port}"
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc \
        "SELECT pg_wal_replay_resume()"
}

# One-shot Restic client. Only snapshots and restore of the pinned snapshot
# are allowed. The live repository and the live PGDATA are not mounted.
docker_n4_restic() {
    local action="$1" name="$2" work="$3"
    local repo_url="" username="" cache="" out="" target=""
    local -a repo_parts=()
    local cert="${SECRETS_DIR}/restic-rest-server.crt"
    local key="${SECRETS_DIR}/restic-key-password"
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    [[ "${name}" == sjv-n4-restic-"${N4_RUN_ID}" ]] \
        || fail "Restic is allowed only in the N4 restic container."
    case "${action}" in
        snapshots|restore) ;;
        *) fail "Refusing Restic action." ;;
    esac
    docker_n4_require_work_path "${work}" "${N4_RUN_ID}"
    n4_snapshot_id_allowed "${N4_SNAPSHOT_ID}" || fail "Refusing snapshot id."
    mapfile -t repo_parts < <(n4_split_repository "${RUNTIME_ENV[RESTIC_REPOSITORY]:-}") \
        || fail "Restic repository URL is missing or invalid."
    [[ "${#repo_parts[@]}" -eq 2 && -n "${repo_parts[0]}" ]] \
        || fail "Restic repository URL is missing or invalid."
    repo_url="${repo_parts[0]}"
    username="${repo_parts[1]}"
    [[ -f "${cert}" && ! -L "${cert}" && -s "${cert}" ]] || fail "Restic certificate is missing."
    [[ -f "${key}" && ! -L "${key}" && -s "${key}" ]] || fail "Restic key file is missing."
    [[ -n "${RUNTIME_ENV[RESTIC_REST_PASSWORD]:-}" ]] || fail "Restic repository password is missing."
    export RESTIC_REST_PASSWORD="${RUNTIME_ENV[RESTIC_REST_PASSWORD]}"
    cache="${work}/restic-cache"
    out="${work}/restic-out"
    target="${work}/restore-target"
    docker_n4_require_work_path "${cache}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${out}" "${N4_RUN_ID}"
    [[ -d "${cache}" && ! -L "${cache}" ]] || fail "N4 Restic cache directory is missing."
    [[ -d "${out}" && ! -L "${out}" ]] || fail "N4 Restic output directory is missing."
    docker_require_managed_name "${NETWORK_EGRESS}"
    # Keep the container after exit. Cleanup, not --rm, owns removal.
    if [[ "${action}" == snapshots ]]; then
        docker run -d \
            --name "${name}" \
            --network "${NETWORK_EGRESS}" \
            --user 0:0 \
            --cap-drop ALL \
            --security-opt no-new-privileges:true \
            --read-only \
            --tmpfs /tmp \
            --label "${N4_LABEL_KEY}=1" \
            --label "${N4_RUN_LABEL_KEY}=${N4_RUN_ID}" \
            -e RESTIC_REPOSITORY="${repo_url}" \
            -e RESTIC_REST_USERNAME="${username}" \
            -e RESTIC_REST_PASSWORD \
            -e RESTIC_PASSWORD_FILE=/run/secrets/restic-key-password \
            -e RESTIC_CACHE_DIR=/cache \
            -v "${cert}:/certs/rest-server.crt:ro" \
            -v "${key}:/run/secrets/restic-key-password:ro" \
            -v "${cache}:/cache" \
            -v "${out}:/out" \
            --entrypoint /bin/bash \
            "${N4_BACKUP_IMAGE}" \
            -c 'restic --cacert /certs/rest-server.crt snapshots --json > /out/snapshots.json' >/dev/null
    else
        docker_n4_require_work_path "${target}" "${N4_RUN_ID}"
        [[ -d "${target}" && ! -L "${target}" ]] || fail "N4 restore target is missing."
        docker run -d \
            --name "${name}" \
            --network "${NETWORK_EGRESS}" \
            --user 0:0 \
            --cap-drop ALL \
            --security-opt no-new-privileges:true \
            --read-only \
            --tmpfs /tmp \
            --label "${N4_LABEL_KEY}=1" \
            --label "${N4_RUN_LABEL_KEY}=${N4_RUN_ID}" \
            -e RESTIC_REPOSITORY="${repo_url}" \
            -e RESTIC_REST_USERNAME="${username}" \
            -e RESTIC_REST_PASSWORD \
            -e RESTIC_PASSWORD_FILE=/run/secrets/restic-key-password \
            -e RESTIC_CACHE_DIR=/cache \
            -v "${cert}:/certs/rest-server.crt:ro" \
            -v "${key}:/run/secrets/restic-key-password:ro" \
            -v "${cache}:/cache" \
            -v "${target}:/restore" \
            --entrypoint /bin/bash \
            "${N4_BACKUP_IMAGE}" \
            -c 'restic --cacert /certs/rest-server.crt restore "$1" --target /restore' \
            bash "${N4_SNAPSHOT_ID}" >/dev/null
    fi
    local _attempt status="" code=""
    for _attempt in $(seq 1 3600); do
        status="$(docker inspect -f '{{.State.Status}}' "${name}")"
        if [[ "${status}" == "exited" || "${status}" == "dead" ]]; then
            code="$(docker inspect -f '{{.State.ExitCode}}' "${name}")"
            [[ "${code}" == "0" ]] || return 1
            return 0
        fi
        sleep 1
    done
    return 1
}

docker_n4_restore_backup() {
    local name="$1" pgdata="$2" repo="$3"
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${pgdata}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${repo}" "${N4_RUN_ID}"
    n4_source_repo_allowed "${repo}" "${N4_RUN_ID}" "${BACKUP_LOCAL_DIR}/pgbackrest" \
        || fail "N4 restore repository path is not the restored snapshot repository."
    [[ -d "${pgdata}" && ! -L "${pgdata}" ]] || fail "N4 restore directory is missing."
    [[ -d "${repo}" && ! -L "${repo}" ]] || fail "Restored pgBackRest repository is missing."
    docker run -d \
        --name "${name}" \
        --network none \
        --user 999:999 \
        --label "${N4_LABEL_KEY}=1" \
        --label "${N4_RUN_LABEL_KEY}=${N4_RUN_ID}" \
        -v "${pgdata}:/var/lib/postgresql" \
        -v "${repo}:/backup/pgbackrest:ro" \
        --entrypoint pgbackrest \
        "${N4_PG_IMAGE}" \
        --stanza=sjv \
        --pg1-path=/var/lib/postgresql/19/docker \
        --set=20261220-120257F \
        --type=immediate \
        restore >/dev/null
    local _attempt status="" code=""
    for _attempt in $(seq 1 3600); do
        status="$(docker inspect -f '{{.State.Status}}' "${name}")"
        if [[ "${status}" == "exited" || "${status}" == "dead" ]]; then
            code="$(docker inspect -f '{{.State.ExitCode}}' "${name}")"
            [[ "${code}" == "0" ]] || return 1
            return 0
        fi
        sleep 1
    done
    return 1
}

docker_n4_start_restore() {
    local name="$1" pgdata="$2" repo="$3"
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${pgdata}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${repo}" "${N4_RUN_ID}"
    n4_source_repo_allowed "${repo}" "${N4_RUN_ID}" "${BACKUP_LOCAL_DIR}/pgbackrest" \
        || fail "N4 restore repository path is not the restored snapshot repository."
    docker run -d \
        --name "${name}" \
        --network none \
        --label "${N4_LABEL_KEY}=1" \
        --label "${N4_RUN_LABEL_KEY}=${N4_RUN_ID}" \
        -v "${pgdata}:/var/lib/postgresql" \
        -v "${repo}:/backup/pgbackrest:ro" \
        "${N4_PG_IMAGE}" \
        postgres -c archive_mode=off -c port=55432
}

docker_n4_start_dump() {
    local name="$1" pgdata="$2" env_file="$3" dump_file="$4"
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${pgdata}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${env_file}" "${N4_RUN_ID}"
    docker_n4_require_work_path "${dump_file}" "${N4_RUN_ID}"
    [[ -f "${env_file}" && ! -L "${env_file}" ]] || fail "N4 dump environment file is missing."
    [[ -f "${dump_file}" && ! -L "${dump_file}" ]] || fail "N4 dump copy is missing."
    docker run -d \
        --name "${name}" \
        --network none \
        --label "${N4_LABEL_KEY}=1" \
        --label "${N4_RUN_LABEL_KEY}=${N4_RUN_ID}" \
        --env-file "${env_file}" \
        -v "${pgdata}:/var/lib/postgresql" \
        -v "${dump_file}:/n4/sjv.dump:ro" \
        "${N4_PG_IMAGE}" \
        postgres -c archive_mode=off
}

docker_n4_ready() {
    local name="$1" port="$2" user="" db=""
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        pg_isready -d "${db}" -U "${user}" -p "${port}" -q
}

docker_n4_pg_restore() {
    local name="$1" user="" db=""
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    [[ "${name}" == sjv-n4-dump-"${N4_RUN_ID}" ]] || fail "pg_restore is allowed only in the dump container."
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    docker exec -u postgres -e LC_ALL=C "${name}" \
        pg_restore --no-password --exit-on-error -U "${user}" --dbname="${db}" /n4/sjv.dump
}

docker_n4_amcheck() {
    local name="$1" port="$2" user="" db=""
    [[ "${name}" == sjv-n4-restore-"${N4_RUN_ID}" ]] \
        || fail "amcheck is allowed only in the restore container."
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    [[ "${port}" == "${N4_RESTORE_PORT}" ]] || fail "Refusing restore SQL port."
    user="$(docker_postgres_client_user)"
    db="$(docker_postgres_client_db)"
    if ! docker exec -u postgres -e LC_ALL=C "${name}" sh -c 'command -v pg_amcheck >/dev/null'; then
        printf '%s\n' unavailable
        return 0
    fi
    if ! docker exec -u postgres -e LC_ALL=C "${name}" \
        psql -d "${db}" -U "${user}" -p "${port}" -v ON_ERROR_STOP=1 -Atqc \
        "CREATE EXTENSION IF NOT EXISTS amcheck;"; then
        printf '%s\n' "CREATE EXTENSION amcheck failed in the restore container." >&2
        return 1
    fi
    if ! docker exec -u postgres -e LC_ALL=C "${name}" \
        pg_amcheck -d "${db}" -U "${user}" -p "${port}"; then
        printf '%s\n' "pg_amcheck failed in the restore container." >&2
        return 1
    fi
    printf '%s\n' ok
}

docker_n4_logs() {
    local name="$1"
    docker_n4_require_test_container "${name}" "${N4_RUN_ID}"
    docker logs --tail 80 "${name}"
}

# Prints absent, owned, foreign or unknown. Ownership requires both
# sjv.n4-restore=1 and sjv.n4-restore.run=<run_id>. It never removes a container.
docker_n4_ownership() {
    local name="$1" run_id="$2" err="" rc=0 main="" run=""
    docker_n4_require_test_container "${name}" "${run_id}"
    err="$(docker inspect -f "{{index .Config.Labels \"${N4_LABEL_KEY}\"}}|{{index .Config.Labels \"${N4_RUN_LABEL_KEY}\"}}" "${name}" 2>&1)" || rc=$?
    if [[ "${rc}" -ne 0 ]]; then
        if grep -qiE 'no such object:|no such container:' <<<"${err}"; then
            printf '%s\n' absent
            return 0
        fi
        printf '%s\n' unknown
        return 0
    fi
    main="${err%%|*}"
    run="${err#*|}"
    if [[ "${err}" != *"|"* || "${main}" == "${err}" ]]; then
        printf '%s\n' unknown
        return 0
    fi
    if [[ "${main}" == "1" && "${run}" == "${run_id}" ]]; then
        printf '%s\n' owned
    else
        printf '%s\n' foreign
    fi
}

# Removes a container only when both N4 labels match this test run.
docker_n4_remove_owned() {
    local name="$1" run_id="$2" ownership="" err="" rc=0
    docker_n4_require_test_container "${name}" "${run_id}"
    ownership="$(docker_n4_ownership "${name}" "${run_id}")" || ownership="unknown"
    if [[ "${ownership}" != "owned" ]]; then
        printf '%s\n' "Refusing to remove ${name}: ownership is ${ownership}." >&2
        return 1
    fi
    docker stop --time 20 "${name}" >/dev/null || true
    docker rm -f "${name}" >/dev/null || return 1
    err="$(docker inspect -f '{{.Id}}' "${name}" 2>&1)" || rc=$?
    if [[ "${rc}" -eq 0 ]]; then
        printf '%s\n' "Container ${name} is still present after removal." >&2
        return 1
    fi
    if ! grep -qiE 'no such object:|no such container:' <<<"${err}"; then
        printf '%s\n' "Cannot confirm removal of ${name}: ${err}" >&2
        return 1
    fi
    return 0
}

# Fixed custom image. Callers cannot pass another tag or context.
SJV_WMBUSMETERS_IMAGE="infrastructure-sjv/wmbusmeters:3.1.1-sontex868"
SJV_WMBUSMETERS_BASE_IMAGE="docker.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"
SJV_WMBUSMETERS_PUBLIC_TELEGRAM="AF46EE4D2827282716087A80000000_046D040A9F2A036E770000426CE1F7436E660000525900008288016C61258388016E0000008D8801EE1E3533FE00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000005FF2D0000803F8520FF2D0000803F0259AD0A0265D8041259AD0A8310FD3100000082106C01018110FD610082206C9F2A0BFD0F01030102FF2C000002FD66AC08"

docker_wmbusmeters_refuse_test_mode() {
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode refuses wmbusmeters Docker operations."
}

# Builds only from the synced runtime context. No caller arguments.
docker_build_wmbusmeters() {
    local context pins_file base_image image_name
    [[ $# -eq 0 ]] || fail "docker_build_wmbusmeters accepts no arguments."
    docker_wmbusmeters_refuse_test_mode
    context="${STACK_DIR}/wmbusmeters"
    [[ "${context}" == "${STACK_DIR}/wmbusmeters" ]] || fail "Refusing an unexpected wmbusmeters build context."
    [[ -d "${context}" && ! -L "${context}" ]] || fail "wmbusmeters build context is missing. Run ./scripts/init.sh first."
    pins_file="${context}/pins"
    [[ -f "${pins_file}" && ! -L "${pins_file}" ]] || fail "wmbusmeters pins are missing. Run ./scripts/init.sh first."
    base_image="$(sed -n 's/^BASE_IMAGE=//p' "${pins_file}")"
    image_name="$(sed -n 's/^IMAGE_NAME=//p' "${pins_file}")"
    [[ "${base_image}" == "${SJV_WMBUSMETERS_BASE_IMAGE}" ]] \
        || fail "BASE_IMAGE is not the pinned Debian digest."
    [[ "${image_name}" == "${SJV_WMBUSMETERS_IMAGE}" ]] \
        || fail "IMAGE_NAME is not the approved wmbusmeters tag."
    [[ "${base_image}" == *@sha256:* ]] || fail "BASE_IMAGE is a floating tag."
    docker build \
        --pull=false \
        --build-arg "BASE_IMAGE=${base_image}" \
        -t infrastructure-sjv/wmbusmeters:3.1.1-sontex868 \
        "${context}"
}

docker_wmbusmeters_image_present() {
    [[ $# -eq 0 ]] || fail "docker_wmbusmeters_image_present accepts no arguments."
    docker_wmbusmeters_refuse_test_mode
    docker image inspect infrastructure-sjv/wmbusmeters:3.1.1-sontex868 >/dev/null
}

docker_wmbusmeters_image_user() {
    [[ $# -eq 0 ]] || fail "docker_wmbusmeters_image_user accepts no arguments."
    docker_wmbusmeters_refuse_test_mode
    docker image inspect -f '{{.Config.User}}' infrastructure-sjv/wmbusmeters:3.1.1-sontex868
}

# One-shot smoke and decode runs. The image, network, privileges and user
# come from this helper. Extra Docker options are not accepted.

# Fixed collector identity. Callers cannot pass a container, image, context,
# Dockerfile, Compose service or extra Docker options.
SJV_COLLECTOR_CONTAINER="sjv-collector"
SJV_COLLECTOR_IMAGE="sjv-collector:local"
SJV_COLLECTOR_DOCKERFILE="app/collector/Dockerfile"
SJV_COLLECTOR_TEST_HOST="sjv-monitoring"

docker_collector_refuse_test_mode() {
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || fail "Test mode refuses collector Docker operations."
}

docker_require_collector_name() {
    [[ "${1:-}" == "${SJV_COLLECTOR_CONTAINER}" ]] \
        || fail "Refusing to touch container ${1:-<empty>}."
}

docker_collector_require_runtime_files() {
    local dockerfile="${STACK_DIR}/${SJV_COLLECTOR_DOCKERFILE}"
    [[ "${STACK_DIR}" == "${STACKS_DIR}/${STACK_NAME}" ]] \
        || fail "STACK_DIR is not the project runtime stack."
    [[ -d "${STACK_DIR}" && ! -L "${STACK_DIR}" ]] \
        || fail "Runtime stack directory is missing. Run ./scripts/init.sh first."
    [[ -f "${STACK_DIR}/compose.yml" && ! -L "${STACK_DIR}/compose.yml" ]] \
        || fail "Runtime compose.yml is missing. Run ./scripts/init.sh first."
    [[ -f "${STACK_DIR}/compose/60-collector.yml" && ! -L "${STACK_DIR}/compose/60-collector.yml" ]] \
        || fail "Runtime collector Compose fragment is missing. Run ./scripts/init.sh first."
    [[ -f "${dockerfile}" && ! -L "${dockerfile}" ]] \
        || fail "Collector Dockerfile is missing. Run ./scripts/init.sh first."
}

docker_collector_require_test_host() {
    local host=""
    [[ "${SJV_TEST_MODE}" -eq 0 ]] || return 0
    host="$(hostname -s 2>/dev/null || hostname)"
    [[ "${host}" == "${SJV_COLLECTOR_TEST_HOST}" ]] \
        || fail "Collector deploy is allowed only on the test VPS ${SJV_COLLECTOR_TEST_HOST}."
}

# Read-only Compose check. It does not print the rendered configuration.
docker_collector_assert_compose() {
    local address config="" block=""
    docker_collector_refuse_test_mode
    docker_collector_require_runtime_files
    grep -q 'context: \.\.' "${STACK_DIR}/compose/60-collector.yml" \
        || fail "Runtime collector Compose context is not .."
    grep -q "dockerfile: ${SJV_COLLECTOR_DOCKERFILE}" "${STACK_DIR}/compose/60-collector.yml" \
        || fail "Runtime collector Dockerfile is not ${SJV_COLLECTOR_DOCKERFILE}."
    grep -q "image: ${SJV_COLLECTOR_IMAGE}" "${STACK_DIR}/compose/60-collector.yml" \
        || fail "Runtime collector image is not ${SJV_COLLECTOR_IMAGE}."
    grep -q "container_name: ${SJV_COLLECTOR_CONTAINER}" "${STACK_DIR}/compose/60-collector.yml" \
        || fail "Runtime collector container is not ${SJV_COLLECTOR_CONTAINER}."
    address="$(docker_read_proxy_address)"
    config="$(
        TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
            --project-name "${STACK_NAME}" \
            --project-directory "${STACK_DIR}" \
            -f "${STACK_DIR}/compose.yml" \
            config
    )" || fail "Unable to read the Compose configuration."
    block="$(printf '%s\n' "${config}" | awk '
        $0 ~ /^[[:space:]]*sjv-collector:[[:space:]]*$/ { in_svc=1; print; next }
        in_svc && $0 ~ /^[[:space:]]*[A-Za-z0-9._-]+:[[:space:]]*$/ && $0 !~ /^[[:space:]]{4,}/ { exit }
        in_svc { print }
    ')"
    [[ -n "${block}" ]] || fail "Compose configuration does not define sjv-collector."
    printf '%s\n' "${block}" | grep -q "image: ${SJV_COLLECTOR_IMAGE}" \
        || fail "Compose collector image is not ${SJV_COLLECTOR_IMAGE}."
    printf '%s\n' "${block}" | grep -q "dockerfile: ${SJV_COLLECTOR_DOCKERFILE}" \
        || fail "Compose collector Dockerfile is not ${SJV_COLLECTOR_DOCKERFILE}."
    printf '%s\n' "${block}" | grep -Eq "context: ${STACK_DIR}$" \
        || fail "Compose collector build context is not the runtime stack."
}

# PostgreSQL and Mosquitto must already run. This helper never starts or
# restarts them and never adds them to docker_require_service.
docker_collector_require_dependencies() {
    local postgres_running="" mosquitto_running=""
    [[ $# -eq 0 ]] || fail "docker_collector_require_dependencies accepts no arguments."
    docker_collector_refuse_test_mode
    postgres_running="$(docker inspect -f '{{.State.Running}}' sjv-postgresql 2>/dev/null || true)"
    mosquitto_running="$(docker inspect -f '{{.State.Running}}' sjv-mosquitto 2>/dev/null || true)"
    [[ "${postgres_running}" == true ]] || fail "sjv-postgresql is not running."
    [[ "${mosquitto_running}" == true ]] || fail "sjv-mosquitto is not running."
}

docker_build_collector() {
    local address
    [[ $# -eq 0 ]] || fail "docker_build_collector accepts no arguments."
    docker_collector_refuse_test_mode
    docker_collector_require_test_host
    docker_collector_require_runtime_files
    docker_collector_assert_compose
    address="$(docker_read_proxy_address)"
    TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
        --project-name "${STACK_NAME}" \
        --project-directory "${STACK_DIR}" \
        -f "${STACK_DIR}/compose.yml" \
        build sjv-collector
}

docker_compose_up_collector() {
    local address
    [[ $# -eq 0 ]] || fail "docker_compose_up_collector accepts no arguments."
    docker_collector_refuse_test_mode
    docker_collector_require_test_host
    docker_collector_require_runtime_files
    address="$(docker_read_proxy_address)"
    TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
        --project-name "${STACK_NAME}" \
        --project-directory "${STACK_DIR}" \
        -f "${STACK_DIR}/compose.yml" \
        up -d --no-deps sjv-collector
}

docker_collector_running() {
    [[ $# -eq 0 ]] || fail "docker_collector_running accepts no arguments."
    docker_collector_refuse_test_mode
    docker_require_collector_name "${SJV_COLLECTOR_CONTAINER}"
    docker inspect -f '{{.State.Running}}' "${SJV_COLLECTOR_CONTAINER}"
}

docker_collector_image() {
    [[ $# -eq 0 ]] || fail "docker_collector_image accepts no arguments."
    docker_collector_refuse_test_mode
    docker_require_collector_name "${SJV_COLLECTOR_CONTAINER}"
    docker inspect -f '{{.Config.Image}}' "${SJV_COLLECTOR_CONTAINER}"
}

# Last collector logs with secret-like lines removed. The raw stream is not printed.
docker_collector_logs() {
    [[ $# -eq 0 ]] || fail "docker_collector_logs accepts no arguments."
    docker_collector_refuse_test_mode
    docker_require_collector_name "${SJV_COLLECTOR_CONTAINER}"
    docker logs --tail 80 "${SJV_COLLECTOR_CONTAINER}" 2>&1 \
        | grep -Eiv 'password|passwd|secret|token|postgresql://|SJV_DATABASE_URL|MQTT_COLLECTOR_PASSWORD|PG_COLLECTOR_PASSWORD' \
        || true
}

# One-shot smoke and decode runs. The image, network, privileges and user
# come from this helper. Extra Docker options are not accepted.
docker_wmbusmeters_run() {
    local arg
    docker_wmbusmeters_refuse_test_mode
    for arg in "$@"; do
        case "${arg}" in
            --help|--version|--listdrivers=sontex868|--printdriver=sontex868|--format=json|--silent) ;;
            "${SJV_WMBUSMETERS_PUBLIC_TELEGRAM}") ;;
            MyHeatCoster|sontex868|27282728|NOKEY) ;;
            *) fail "Refusing an unexpected wmbusmeters argument." ;;
        esac
    done
    docker run --rm \
        --network none \
        --read-only \
        --cap-drop ALL \
        --security-opt no-new-privileges:true \
        infrastructure-sjv/wmbusmeters:3.1.1-sontex868 \
        "$@"
}
