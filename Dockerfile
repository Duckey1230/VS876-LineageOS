FROM ubuntu:20.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git git-lfs curl wget gnupg flex bison gperf \
    build-essential zip unzip bc gcc-multilib g++-multilib libc6-dev-i386 \
    lib32ncurses5-dev lib32z1-dev libncurses5 libx11-dev libgl1-mesa-dev \
    libxml2-utils xsltproc zlib1g-dev libssl-dev openjdk-8-jdk \
    python2 python3 python-is-python2 lzop schedtool rsync imagemagick \
    liblz4-tool libcurl4-openssl-dev libpcre3-dev ccache \
    && rm -rf /var/lib/apt/lists/*
# Legacy Jack server uses local TLS; scope the compatibility change to this disposable container.
RUN sed -i -E '/^jdk\.tls\.disabledAlgorithms=/ s/\bTLSv1(\.1)?,[[:space:]]*//g' /etc/java-8-openjdk/security/java.security
ARG BUILD_UID=1001
ARG BUILD_GID=1001
RUN if ! getent group "$BUILD_GID" >/dev/null; then groupadd -g "$BUILD_GID" androidbuild; fi \
    && if ! getent passwd "$BUILD_UID" >/dev/null; then useradd -u "$BUILD_UID" -g "$BUILD_GID" -d /project/work/home -s /bin/bash androidbuild; fi
ENV JAVA_HOME=/usr/lib/jvm/java-8-openjdk-amd64
ENV PATH="$JAVA_HOME/bin:$PATH"
WORKDIR /project
