FROM archlinux:base
ARG DEPENDENCIES
# Dependencies are parsed from .SRCINFO and validated before reaching this argument.
RUN pacman -Syu --noconfirm --needed base-devel git pacman-contrib python python-yaml namcap ${DEPENDENCIES} \
    && pacman -Scc --noconfirm
ARG BUILDER_UID=1000
ARG BUILDER_GID=1000
RUN groupadd -g ${BUILDER_GID} builder && useradd -m -u ${BUILDER_UID} -g builder builder
USER builder
WORKDIR /build/package
ENV HOME=/build/home
ENV PKGEXT=.pkg.tar.zst
ENV CARGO_NET_OFFLINE=false
