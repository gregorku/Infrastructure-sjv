#!/usr/bin/env bash
# The only file allowed to invoke docker. Every call is a fixed subcommand
# against this project's networks and the containers sjv-traefik,
# sjv-crowdsec and sjv-backup. PostgreSQL is not on that allow-list.
# backup.sh reaches it only through the fixed commands below.
# Dynsec bootstrap may call docker_mosquitto_passwd_u (network-none,
# read-only, digest-pinned mosquitto_passwd -U). Nothing here removes a
# network, a volume or another project.

docker_require_managed_name() {
    case "$1" in
        sjv-proxy|sjv-internal|sjv-mqtt|sjv-egress) ;;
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
                "SELECT CASE WHEN to_regclass('public.meters') IS NULL THEN 'absent' WHEN EXISTS (SELECT 1 FROM meters WHERE aes_key_enc IS NOT NULL) THEN 'present' ELSE 'none' END"
            ;;
        *)
            fail "Refusing postgres command."
            ;;
    esac
}

# One-shot mosquitto_passwd -U inside the pinned Mosquitto image.
# Used by dynsec bootstrap only. No -e, no password argv, network none,
# read-only root, bind-mount limited to an /dev/shm work directory.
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

# Read-only resolution. It does not create containers or networks.
docker_compose_config() {
    local address
    address="$(docker_read_proxy_address)"
    TRAEFIK_PROXY_ADDRESS="${address}" docker compose \
        --project-directory "${STACK_DIR}" \
        -f "${STACK_DIR}/compose.yml" \
        config
}
