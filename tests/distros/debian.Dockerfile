# Debian 13 with Mesa and what `doctor` looks for, for `kd test distros`. FROM and one RUN, like the others.
FROM docker.io/library/debian:trixie@sha256:db311a288aef4e4e0a3c2c1de9a948150774c7a16ac449fc117c899faff8902c
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        python3 libegl1 libegl-mesa0 libgles2 libgbm1 libgl1-mesa-dri \
        libva-drm2 libpipewire-0.3-0t64 \
        bubblewrap passt nftables python3-gi gir1.2-gtk-4.0 xdg-desktop-portal dbus >/dev/null \
    && rm -rf /var/lib/apt/lists/*
