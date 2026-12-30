FROM docker.io/library/debian:trixie
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends openjdk-21-jdk-headless e2fsprogs erofs-utils 7zip android-sdk-libsparse-utils strace binutils unzip python3 aapt >/dev/null && rm -rf /var/lib/apt/lists/*
