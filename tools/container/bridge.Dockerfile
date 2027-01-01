# The desktop's side is compiled in this image (kite-droid-bridge). Its glibc, 2.36 of Debian 12, is the
# oldest we support (D7), so what is built here loads on all of them.
# Only what compiling needs; FROM and one RUN.
FROM docker.io/library/debian:bookworm@sha256:b67460dbc208490b4a9bc304fbf64bdbba683ac535343686e2fe5639eeffd9e6
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        gcc libc6-dev make pkg-config libpipewire-0.3-dev >/dev/null \
    && rm -rf /var/lib/apt/lists/*
