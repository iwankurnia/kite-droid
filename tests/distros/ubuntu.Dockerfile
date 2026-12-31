# Ubuntu 24.04 with Mesa and what `doctor` looks for, for `kd test distros`.
FROM docker.io/library/ubuntu:24.04@sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        python3 libegl1 libegl-mesa0 libgles2 libgbm1 libgl1-mesa-dri \
        libva-drm2 libpipewire-0.3-0t64 \
        bubblewrap passt nftables python3-gi gir1.2-gtk-4.0 xdg-desktop-portal dbus >/dev/null \
    && rm -rf /var/lib/apt/lists/*
