# Custom SJV image: wmbusmeters 3.1.1 with the modified sontex868 driver.
# The official image wmbusmeters/wmbusmeters:release-3.1.1 is only a laboratory
# reference. This Dockerfile does not use that image as the result.
# Build and runtime use the same digest-pinned Debian base so the shared
# libraries installed for the binary stay compatible.
# BASE_IMAGE has no default here. Pass the value from wmbusmeters/pins.
# This image has not been built by the source-preparation step.

ARG BASE_IMAGE

FROM ${BASE_IMAGE} AS build

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        curl \
        pkg-config \
        libxml2-dev \
        libxslt1-dev \
        zlib1g-dev \
        libusb-1.0-0-dev \
        librtlsdr-dev \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY pins build.sh ./
COPY drivers/sontex868.xmq ./drivers/sontex868.xmq
RUN chmod 755 /src/build.sh && /src/build.sh

ARG BASE_IMAGE
FROM ${BASE_IMAGE} AS runtime

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libstdc++6 \
        libxml2 \
        libz1 \
        libusb-1.0-0 \
        librtlsdr0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10003 --home-dir /nonexistent --shell /usr/sbin/nologin wmbusmeters

COPY --from=build /opt/wmbusmeters/bin/wmbusmeters /usr/bin/wmbusmeters
RUN ldd_output="$(ldd /usr/bin/wmbusmeters)" \
    && printf '%s\n' "${ldd_output}" \
    && if printf '%s\n' "${ldd_output}" | grep -F 'not found'; then \
         echo "missing shared libraries for /usr/bin/wmbusmeters" >&2; \
         exit 1; \
       fi

USER wmbusmeters
ENTRYPOINT ["/usr/bin/wmbusmeters"]
CMD ["--help"]
