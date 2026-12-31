# Arch Linux with Mesa and what `doctor`
# looks for, for `kd test distros`. It has no versions: these are one day's packages.
FROM docker.io/library/archlinux@sha256:2ae190ae22928877ca9c8c3b6f4843db3462597fea2c376958402e05715f731c
RUN echo 'Server=https://archive.archlinux.org/repos/2026/12/28/$repo/os/$arch' >/etc/pacman.d/mirrorlist \
    && pacman -Syu --noconfirm --needed python mesa libglvnd libva pipewire \
        bubblewrap passt nftables python-gobject gtk4 xdg-desktop-portal dbus >/dev/null \
    && rm -rf /var/cache/pacman/pkg/*
