# The test desktop with what this experiment needs besides: a compiler, and Vulkan, which GTK 4 prefers.
# run.py passes the desktop's image in, and that one is pinned by tools/container/desk.Dockerfile.
ARG DESK
FROM ${DESK}
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        gcc libc6-dev libgbm-dev libegl-dev libgles-dev libdrm-dev mesa-vulkan-drivers >/dev/null \
    && rm -rf /var/lib/apt/lists/*
