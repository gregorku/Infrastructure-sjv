#!/bin/bash
# Builds wmbusmeters 3.1.1 with the SJV sontex868 driver.
# Run inside the Docker build stage. Does not use /opt/wmbus-test.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "${ROOT}/pins"

WORKDIR="${WORKDIR:-/tmp/sjv-wmbusmeters-build}"
PREFIX="${PREFIX:-/opt/wmbusmeters}"

die() {
    echo "build.sh: $*" >&2
    exit 1
}

need() {
    command -v "$1" >/dev/null 2>&1 || die "missing command: $1"
}

need curl
need sha256sum
need tar
need make
need g++
need xz
need pkg-config
need date

REAL_DATE="$(command -v date)"
# generate.sh writes the copyright year with date +%Y. Debian bookworm date
# uses the current clock and does not read SOURCE_DATE_EPOCH. The year is
# therefore taken from the pinned epoch through an explicit date conversion.
epoch_year="$("${REAL_DATE}" -u -d "@${WMBUSMETERS_SOURCE_DATE_EPOCH}" +%Y)"
test -n "${epoch_year}" || die "cannot read year from SOURCE_DATE_EPOCH pin"

export SOURCE_DATE_EPOCH="${WMBUSMETERS_SOURCE_DATE_EPOCH}"
export TZ=UTC

rm -rf "${WORKDIR}"
mkdir -p "${WORKDIR}"
cd "${WORKDIR}"

# Upstream generate.sh and generate_authors.sh stay unchanged. This wrapper
# makes their date +%Y calls read SOURCE_DATE_EPOCH.
mkdir -p "${WORKDIR}/sjv-bin"
cat > "${WORKDIR}/sjv-bin/date" <<EOF
#!/bin/sh
set -eu
real_date="${REAL_DATE}"
if [ -n "\${SOURCE_DATE_EPOCH:-}" ]; then
    explicit=0
    for arg in "\$@"; do
        case "\$arg" in
            -d|--date|--date=*|-f|--file|--file=*|-r|--reference|--reference=*|-s|--set|--set=*)
                explicit=1
                ;;
        esac
    done
    if [ "\$explicit" -eq 0 ]; then
        exec "\$real_date" -u -d "@\${SOURCE_DATE_EPOCH}" "\$@"
    fi
fi
exec "\$real_date" "\$@"
EOF
chmod 755 "${WORKDIR}/sjv-bin/date"

curl -fsSL -o wmbusmeters-src.tar.xz "${WMBUSMETERS_SOURCE_URL}"
echo "${WMBUSMETERS_SOURCE_SHA256}  wmbusmeters-src.tar.xz" | sha256sum -c -
curl -fsSL -o xmq-src.tar.gz "${XMQ_SOURCE_URL}"
echo "${XMQ_SOURCE_SHA256}  xmq-src.tar.gz" | sha256sum -c -

tar -xJf wmbusmeters-src.tar.xz
tar -xzf xmq-src.tar.gz
test -d wmbusmeters-3.1.1 || die "unexpected wmbusmeters source directory"
test -d "xmq-${XMQ_TAG}" || die "unexpected xmq source directory"
test "$(tr -d '\n' < "xmq-${XMQ_TAG}/dist/VERSION")" = "${XMQ_REPORTED_VERSION}" \
    || die "xmq dist/VERSION is not ${XMQ_REPORTED_VERSION}"

install -m 644 "${ROOT}/drivers/sontex868.xmq" wmbusmeters-3.1.1/drivers/src/sontex868.xmq

(
    cd "xmq-${XMQ_TAG}"
    ./configure --with-libxml2=installed --with-libxslt=installed
    make -j"$(nproc)"
)
install -m 755 "xmq-${XMQ_TAG}/build/default/release/xmq" /usr/local/bin/xmq
test "$(xmq --version)" = "xmq: ${XMQ_REPORTED_VERSION}" \
    || die "built xmq reported '$(xmq --version)'"

export PATH="${WORKDIR}/sjv-bin:/usr/local/bin:${PATH}"
test "$(date -u +%Y)" = "${epoch_year}" \
    || die "date wrapper did not return the pinned year ${epoch_year}"

(
    cd wmbusmeters-3.1.1/drivers
    mkdir -p build
    ./generate_library.sh
    # generate.sh writes drivers/build/generated_database.cc from drivers/src/*.xmq.
    ./generate.sh ../build/wmbusmeters
    test -s build/generated_database.cc || die "generated_database.cc was not created"
    grep -F "Copyright (C) 2024-${epoch_year}" build/generated_database.cc >/dev/null \
        || die "generated_database.cc copyright year is not ${epoch_year}"
    grep -F 'sontex868' build/generated_database.cc >/dev/null || die "generated database is missing sontex868"
    grep -F '01.01.' build/generated_database.cc >/dev/null || die "generated database is missing the Set day text 01.01."
    grep -F 'history_17' build/generated_database.cc >/dev/null || die "generated database is missing monthly history fields"
    grep -F 'history_17_date' build/generated_database.cc >/dev/null || die "generated database is missing monthly history dates"
    if grep -Fq '2127-01-01' build/generated_database.cc; then
        die "generated database still contains 2127-01-01"
    fi
    cp build/generated_database.cc ../src/generated_database.cc
    cp build/generated_library.cc ../src/generated_library.cc
)

(
    cd wmbusmeters-3.1.1
    ./configure
    # Command-line variables keep the tarball build on version 3.1.1.
    # BRANCH=master avoids the Makefile prefix that an empty branch would add.
    # COMMIT_HASH is the upstream commit whose file tree matches the pinned
    # Debian orig archive. The download pin remains the archive SHA256.
    make -j"$(nproc)" \
        VERSION="${WMBUSMETERS_VERSION}" \
        TAG="${WMBUSMETERS_VERSION}" \
        BRANCH=master \
        CHANGES= \
        COMMIT_HASH="${WMBUSMETERS_COMMIT}"
    version_line="$(./build/wmbusmeters --help | head -n 1)"
    test "${version_line}" = "wmbusmeters version: ${WMBUSMETERS_VERSION}" \
        || die "built binary reported '${version_line}'"
    version_report="$(./build/wmbusmeters --version)"
    test "${version_report}" = "wmbusmeters: ${WMBUSMETERS_VERSION}
${WMBUSMETERS_COMMIT}" \
        || die "built binary version report was '${version_report}'"
    install -d "${PREFIX}/bin"
    install -m 755 build/wmbusmeters "${PREFIX}/bin/wmbusmeters"
)
