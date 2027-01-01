# The desktop's media side (kite-droid-media): the compiler and libraries that make bridge/media into
# libkd_media.so, and build the slim FFmpeg and dav1d from the pinned tarballs of cache/downloads (M5.3).
# Debian 12's glibc, 2.36, is the oldest we support (D7), so what is built here loads on all of them.
# Only what compiling needs; FROM and one RUN.
FROM docker.io/library/debian:bookworm@sha256:b67460dbc208490b4a9bc304fbf64bdbba683ac535343686e2fe5639eeffd9e6
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        gcc libc6-dev make pkg-config nasm meson ninja-build xz-utils \
        libva-dev libdrm-dev python3 ffmpeg >/dev/null \
    && rm -rf /var/lib/apt/lists/*
