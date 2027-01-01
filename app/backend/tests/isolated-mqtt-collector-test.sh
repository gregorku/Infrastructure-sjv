#!/usr/bin/env bash
# Isolated MQTT collector checks. Starts disposable PostgreSQL 19.0 and
# Mosquitto containers owned by this run. Does not use the project Compose
# stack, the live sjv-mosquitto broker, production DB, or runtime .env secrets.
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
BACKEND="${REPO_ROOT}/app/backend"
PG_IMAGE="docker.io/library/postgres:19.0@sha256:bb6e70add742cd868fb62cb3b2f67d1dd2bdd2b65a521e778420748753687c60"
MQTT_IMAGE="docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98"
DOCKERFILE_TEST="${BACKEND}/Dockerfile.test"
# eclipse-mosquitto:2.1.2-alpine creates user/group mosquitto as 1883:1883.
MOSQUITTO_UID=1883
MOSQUITTO_GID=1883

if [[ "${REPO_ROOT}" == /docker-data || "${REPO_ROOT}" == /docker-data/* ]]; then
    printf '%s\n' "Refusing to run from /docker-data." >&2
    exit 1
fi
if [[ -n "${SJV_DATABASE_URL-}" ]]; then
    printf '%s\n' "Refusing a database URL from the environment." >&2
    exit 1
fi
if [[ -n "${MQTT_HOST-}" && "${MQTT_HOST}" == "sjv-mosquitto" ]]; then
    printf '%s\n' "Refusing the live SJV broker host." >&2
    exit 1
fi

RUN_ID="$(python3 -c 'import uuid; print(uuid.uuid4().hex[:10])')"
NETWORK="sjv-mqtt-net-${RUN_ID}"
PG_CONTAINER="sjv-mqtt-pg-${RUN_ID}"
MQTT_CONTAINER="sjv-mqtt-broker-${RUN_ID}"
TEST_IMAGE="sjv-mqtt-collector-test:${RUN_ID}"
WORKDIR="$(mktemp -d "/tmp/sjv-mqtt-collector-${RUN_ID}.XXXXXX")"
PG_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(16))')"
MQTT_PASSWORD="collector-test-pass"

random_secret() {
    python3 -c 'import secrets; print(secrets.token_hex(32))'
}

# Fresh role passwords for this isolated run only. Values are never printed.
POSTGRES_SJV_OWNER_PASSWORD="$(random_secret)"
POSTGRES_SJV_API_PASSWORD="$(random_secret)"
POSTGRES_SJV_COLLECTOR_PASSWORD="$(random_secret)"
POSTGRES_SJV_WORKER_PASSWORD="$(random_secret)"
POSTGRES_SJV_MAINTENANCE_PASSWORD="$(random_secret)"
POSTGRES_SJV_READONLY_PASSWORD="$(random_secret)"
POSTGRES_SJV_PROVISION_PASSWORD="$(random_secret)"
POSTGRES_SJV_DECODE_D5_PASSWORD="$(random_secret)"
export POSTGRES_SJV_OWNER_PASSWORD
export POSTGRES_SJV_API_PASSWORD
export POSTGRES_SJV_COLLECTOR_PASSWORD
export POSTGRES_SJV_WORKER_PASSWORD
export POSTGRES_SJV_MAINTENANCE_PASSWORD
export POSTGRES_SJV_READONLY_PASSWORD
export POSTGRES_SJV_PROVISION_PASSWORD
export POSTGRES_SJV_DECODE_D5_PASSWORD

cleanup() {
    local rc=$?

    if [[ "$rc" -ne 0 ]]; then
        echo
        echo "=== DIAGNOSTICS: EXIT_CODE=$rc ==="

        echo
        echo "=== CONTAINERS ==="
        docker ps -a --no-trunc \
            --filter "name=${PG_CONTAINER}" \
            --filter "name=${MQTT_CONTAINER}" || true

        echo
        echo "=== POSTGRES LOG ==="
        docker logs "${PG_CONTAINER}" 2>&1 || true

        echo
        echo "=== MOSQUITTO LOG ==="
        docker logs "${MQTT_CONTAINER}" 2>&1 || true

        echo
        echo "=== NETWORK ==="
        docker network inspect "${NETWORK}" 2>&1 || true
    fi

    docker rm -f "${PG_CONTAINER}" "${MQTT_CONTAINER}" >/dev/null 2>&1 || true
    docker network rm "${NETWORK}" >/dev/null 2>&1 || true
    docker rmi -f "${TEST_IMAGE}" >/dev/null 2>&1 || true
    if [[ -n "${WORKDIR-}" && -d "${WORKDIR}" ]]; then rm -rf "${WORKDIR}"; fi

    return "$rc"
}
trap cleanup EXIT

# mktemp -d is 0700 for the invoking user. Mosquitto UID 1883 must still
# traverse WORKDIR to reach the bind-mounted config and data directories.
chmod 0711 "${WORKDIR}"

mkdir -p "${WORKDIR}/mosquitto/data" "${WORKDIR}/mosquitto/config"
cat > "${WORKDIR}/mosquitto/config/mosquitto.conf" <<'EOF'
listener 1883
allow_anonymous false
password_file /mosquitto/config/passwd
acl_file /mosquitto/config/acl
persistence true
persistence_location /mosquitto/data/
EOF
cat > "${WORKDIR}/mosquitto/config/acl" <<'EOF'
user collector-test
topic readwrite sjv/v1/#
EOF

docker network create "${NETWORK}" >/dev/null

docker run -d --name "${PG_CONTAINER}" --network "${NETWORK}" \
    -e POSTGRES_USER=sjv_bootstrap \
    -e POSTGRES_PASSWORD="${PG_PASSWORD}" \
    -e POSTGRES_DB=sjv \
    -e POSTGRES_SJV_OWNER_PASSWORD \
    -e POSTGRES_SJV_API_PASSWORD \
    -e POSTGRES_SJV_COLLECTOR_PASSWORD \
    -e POSTGRES_SJV_WORKER_PASSWORD \
    -e POSTGRES_SJV_MAINTENANCE_PASSWORD \
    -e POSTGRES_SJV_READONLY_PASSWORD \
    -e POSTGRES_SJV_PROVISION_PASSWORD \
    -e POSTGRES_SJV_DECODE_D5_PASSWORD \
    -v "${REPO_ROOT}/postgresql/docker-entrypoint-initdb.d:/docker-entrypoint-initdb.d:ro" \
    "${PG_IMAGE}" >/dev/null

docker run --rm --network none --entrypoint mosquitto_passwd \
    -v "${WORKDIR}/mosquitto/config:/mosquitto/config" \
    "${MQTT_IMAGE}" -b -c /mosquitto/config/passwd collector-test "${MQTT_PASSWORD}" >/dev/null

# mosquitto_passwd runs as root and mktemp/umask leave host-owned 0600 files.
# Give UID/GID 1883 traverse and read/write access without world-readable secrets.
docker run --rm --network none --user root --entrypoint /bin/sh \
    -v "${WORKDIR}/mosquitto:/work" \
    "${MQTT_IMAGE}" \
    -c "chown -R ${MOSQUITTO_UID}:${MOSQUITTO_GID} /work && chmod 0750 /work /work/config /work/data && chmod 0640 /work/config/mosquitto.conf /work/config/acl /work/config/passwd" >/dev/null

docker run -d --name "${MQTT_CONTAINER}" --network "${NETWORK}" \
    -v "${WORKDIR}/mosquitto/config:/mosquitto/config:ro" \
    -v "${WORKDIR}/mosquitto/data:/mosquitto/data" \
    "${MQTT_IMAGE}" >/dev/null

for _ in $(seq 1 30); do
    if docker exec "${PG_CONTAINER}" pg_isready -U sjv_bootstrap -d sjv >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
docker exec "${PG_CONTAINER}" pg_isready -U sjv_bootstrap -d sjv >/dev/null

docker build -t "${TEST_IMAGE}" -f "${DOCKERFILE_TEST}" "${BACKEND}" >/dev/null

URL="postgresql://sjv_bootstrap:${PG_PASSWORD}@${PG_CONTAINER}:5432/sjv"
docker run --rm --network "${NETWORK}" \
    -e SJV_DATABASE_URL="${URL}" \
    "${TEST_IMAGE}" \
    alembic upgrade head

docker run --rm --network "${NETWORK}" \
    -e SJV_DATABASE_URL="${URL}" \
    -e MQTT_TEST_HOST="${MQTT_CONTAINER}" \
    -e MQTT_TEST_PORT=1883 \
    -e MQTT_COLLECTOR_USER=collector-test \
    -e MQTT_COLLECTOR_PASSWORD="${MQTT_PASSWORD}" \
    "${TEST_IMAGE}" \
    python tests/mqtt_collector_tests.py

docker run --rm --network "${NETWORK}" \
    -e MQTT_TEST_HOST="${MQTT_CONTAINER}" \
    -e MQTT_TEST_PORT=1883 \
    -e MQTT_COLLECTOR_USER=collector-test \
    -e MQTT_COLLECTOR_PASSWORD="${MQTT_PASSWORD}" \
    -e MQTT_TEST_P6_CLIENT_ID="p6-${RUN_ID}" \
    -e SJV_DATABASE_URL="${URL}" \
    "${TEST_IMAGE}" \
    python tests/mqtt_collector_tests.py --p6-arm

docker restart "${MQTT_CONTAINER}" >/dev/null
sleep 3

docker run --rm --network "${NETWORK}" \
    -e MQTT_TEST_HOST="${MQTT_CONTAINER}" \
    -e MQTT_TEST_PORT=1883 \
    -e MQTT_COLLECTOR_USER=collector-test \
    -e MQTT_COLLECTOR_PASSWORD="${MQTT_PASSWORD}" \
    -e MQTT_TEST_P6_CLIENT_ID="p6-${RUN_ID}" \
    -e MQTT_TEST_BROKER_RESTARTED=1 \
    -e SJV_DATABASE_URL="${URL}" \
    "${TEST_IMAGE}" \
    python tests/mqtt_collector_tests.py --p6

printf '%s\n' "PASS isolated-mqtt-collector-test"
