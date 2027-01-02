# Fedora with rpm-build, for `kd package rpm`. FROM and one RUN.
FROM docker.io/library/fedora:43@sha256:3a515a26e06ffe17847b46f2f71a45140180ba2e39206d9c83fde648f0767cad
RUN dnf install -y --setopt=install_weak_deps=False rpm-build python3 >/dev/null \
    && dnf clean all >/dev/null
