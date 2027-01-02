#!/bin/sh
# In a fresh container of one system, as root: installs our package with what the system's own repositories
# bring for it, and starts the test. `tools/kd package --test` runs it.
set -eu
system=$1
packages=/src/build/packages
case "$system" in
    debian | ubuntu)
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq
        # Without what is only recommended: what is required has to be enough.
        apt-get install -y -qq --no-install-recommends "$packages"/kite-droid_*.deb >/dev/null
        ;;
    fedora)
        dnf install -y -q --setopt=install_weak_deps=False "$packages"/kite-droid-[0-9]*.rpm >/dev/null
        ;;
    arch)
        # pacman itself fills in \$repo and \$arch.
        # shellcheck disable=SC2016
        echo 'Server=https://archive.archlinux.org/repos/2026/12/28/$repo/os/$arch' >/etc/pacman.d/mirrorlist
        # The archive is slow at times: a second try goes on with what the first one left.
        pacman -Syu --noconfirm --disable-download-timeout >/dev/null ||
            pacman -Syu --noconfirm --disable-download-timeout >/dev/null
        pacman -U --noconfirm --disable-download-timeout "$packages"/kite-droid-[0-9]*.pkg.tar.zst >/dev/null
        ;;
    *)
        echo "start.sh: no such system: $system" >&2
        exit 2
        ;;
esac
exec python3 /src/tests/package/test_install.py "$system"
