# Everything that builds or tests kite-droid runs in this image. `tools/kd` tags it with a hash of this file,
# so any change here rebuilds it. Keep it to FROM and one RUN: more instructions leave unnamed images behind.
# ruff is not in Debian 13: it is the official wheel from PyPI (MIT), pinned by version and checksum.
FROM docker.io/library/debian:trixie@sha256:db311a288aef4e4e0a3c2c1de9a948150774c7a16ac449fc117c899faff8902c
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        openjdk-21-jdk-headless gcc libc6-dev make pkg-config python3 python3-gi python3-pytest \
        bubblewrap passt iproute2 nftables strace shellcheck \
        erofs-utils e2fsprogs unzip aapt binutils ca-certificates \
        libva2 libva-drm2 libdrm2 intel-media-va-driver i965-va-driver >/dev/null \
    && rm -rf /var/lib/apt/lists/* \
    && wheel=ruff-0.17.8-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl \
    && pypi=https://files.pythonhosted.org/packages \
    && path=7e/b2/8c90754ea9ee2adb2b91b2fcf9f38f5e2ca85b8f71c9dbc41f0c01c2fccb \
    && python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' \
        "$pypi/$path/$wheel" /tmp/ruff.whl \
    && sum=c7bd5ecaa7d7546b337e0219be60a935b1bb9ef390fa337c7879b691bc022824 \
    && echo "$sum  /tmp/ruff.whl" | sha256sum -c - \
    && unzip -p /tmp/ruff.whl ruff-0.17.8.data/scripts/ruff >/usr/local/bin/ruff \
    && chmod 755 /usr/local/bin/ruff \
    && rm /tmp/ruff.whl
