# The hidden test desktop (image kite-droid-desk), made by tests/desk/desk.py inside it. FROM and one RUN.
FROM docker.io/library/debian:trixie@sha256:db311a288aef4e4e0a3c2c1de9a948150774c7a16ac449fc117c899faff8902c
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        sway grim wtype wlr-randr xwayland dbus pipewire wireplumber xdg-desktop-portal \
        xdg-desktop-portal-gtk xdg-desktop-portal-wlr gir1.2-gtk-4.0 python3-gi tesseract-ocr \
        tesseract-ocr-eng fonts-dejavu-core python3-pytest libgl1-mesa-dri libegl-mesa0 \
        bubblewrap passt iproute2 nftables desktop-file-utils erofs-utils e2fsprogs \
        libva2 libva-drm2 libdrm2 intel-media-va-driver i965-va-driver >/dev/null \
    && rm -rf /var/lib/apt/lists/*
