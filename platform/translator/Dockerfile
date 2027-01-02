# What the translator is built in. The compiler itself is Android's own and comes with the pinned sources
# (sources.toml); Debian only gives the small programs around it, and the C library for the tools that run
# here.
FROM docker.io/library/debian:trixie@sha256:db311a288aef4e4e0a3c2c1de9a948150774c7a16ac449fc117c899faff8902c
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        gcc golang-go libc6-dev ninja-build python3 git ca-certificates >/dev/null \
    && rm -rf /var/lib/apt/lists/*
