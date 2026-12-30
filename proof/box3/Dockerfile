FROM kite-tests:51612d48f0bc
USER root
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends pipewire pipewire-bin wireplumber gstreamer1.0-pipewire gstreamer1.0-tools xdg-desktop-portal-gtk xdg-desktop-portal-wlr sway grim wlr-randr xdotool fuse3 >/dev/null && rm -rf /var/lib/apt/lists/*
