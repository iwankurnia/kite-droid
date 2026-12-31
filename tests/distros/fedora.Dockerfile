# Fedora 43 with Mesa and what `doctor`
# looks for, for `kd test distros`.
FROM docker.io/library/fedora:43@sha256:3a515a26e06ffe17847b46f2f71a45140180ba2e39206d9c83fde648f0767cad
RUN dnf install -y -q --setopt=install_weak_deps=False \
        python3 mesa-libEGL mesa-libGLES mesa-libgbm mesa-dri-drivers libva pipewire-libs \
        bubblewrap passt nftables python3-gobject gobject-introspection gtk4 \
        xdg-desktop-portal dbus-daemon >/dev/null \
    && dnf clean all -q
