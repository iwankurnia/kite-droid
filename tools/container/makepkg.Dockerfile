# Arch Linux with what makepkg needs, for `kd package arch`. FROM and one RUN; one day's packages.
FROM docker.io/library/archlinux@sha256:2ae190ae22928877ca9c8c3b6f4843db3462597fea2c376958402e05715f731c
RUN echo 'Server=https://archive.archlinux.org/repos/2026/12/28/$repo/os/$arch' >/etc/pacman.d/mirrorlist \
    && pacman -Syu --noconfirm --needed fakeroot python >/dev/null \
    && rm -rf /var/cache/pacman/pkg/*
