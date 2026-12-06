# Where a Linux release's programs are built (scripts/make_release.py): Ubuntu 22.04, so
# they run on any distribution with its C library (glibc 2.35) or a newer one. Rust is
# installed by the build itself, into the release cache, at the version the script names.
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential clang libclang-dev pkg-config curl ca-certificates git \
        libasound2-dev libdbus-1-dev liblilv-dev \
        libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-util1 \
        libxcb-xkb1 libxcb-shape0 libxcb-xinerama0 \
    && rm -rf /var/lib/apt/lists/*
