# KTP Game Server — Runtime Image
#
# Combines a SteamCMD-installed HLDS DoD 1.3 base with KTP build artifacts
# to produce a complete, runnable game server container.
#
# This mirrors production bare-metal topology:
#   LinuxGSM → SteamCMD installs HLDS app 90 (mod dod) →
#   the KTP stack is overlaid: KTP-ReHLDS + KTPAMXX + DODX + ReAPI + KTPAMXXCurl
#   No Metamod. Same binaries and same install path production uses.
#
# Prerequisites:
#   make build                  # compile all KTP components
#   make extract-artifacts      # extract to artifacts/VERSION/
#
# Usage (via Makefile):
#   make local-build            # build this runtime image
#   make local-up               # start game server(s)
#
# Or directly:
#   docker compose -f docker-compose.local.yml build
#   docker compose -f docker-compose.local.yml up -d

# Base: Ubuntu 24.04 (Noble, glibc 2.39). Matches production fleet exactly
# (Denver 5 / ATL1 / NY1 / Dallas / Chicago / Data all run Ubuntu 24.04.4 LTS
# with glibc 2.39 — verified 2026-04-22). Do NOT downgrade to 22.04: the KTP
# stack binaries built on fleet hosts require GLIBC_2.38+ symbols, and 22.04's
# glibc 2.35 will refuse to dlopen dodx_ktp_i386.so, cascading every KTP
# plugin into "xstats class required" failures.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# --- System dependencies ---
# 32-bit runtime libs needed by HLDS + SteamCMD to download the game data.
# Matches provision/provision-gameserver.sh line 271-296.
RUN dpkg --add-architecture i386 && \
    apt-get update && \
    echo "steamcmd steam/question select I AGREE" | debconf-set-selections && \
    echo "steamcmd steam/license note " | debconf-set-selections && \
    apt-get install -y --no-install-recommends \
        lib32gcc-s1 \
        lib32stdc++6 \
        lib32z1 \
        libc6-i386 \
        libssl3:i386 \
        libcurl4:i386 \
        libsdl2-2.0-0:i386 \
        ca-certificates \
        steamcmd \
    && rm -rf /var/lib/apt/lists/*
# Note: libsdl2-2.0-0:i386 is pulled in transitively on bare-metal installs via
# LinuxGSM dependencies. In this minimal Docker image it must be installed
# explicitly — the HLDS `-console` mode links against SDL2 and boot fails with
# `libSDL2-2.0.so.0: cannot open shared object file` without it.

# --- HLDS DoD 1.3 install via SteamCMD ---
# App 90 is Half-Life Dedicated Server; `mod dod` selects the Day of Defeat mod.
# This is identical to what LinuxGSM runs during `./dodserver auto-install`.
# Installs to /opt/hlds producing the same layout as production Denver 5:
#   /opt/hlds/hlds_linux, /opt/hlds/dod/, /opt/hlds/valve/, Steam runtime .so files
# Retried because Steam intermittently ends the update job in state 0x202 or
# 0x10E (steamcmd exit 8) on a healthy network, and a rerun completes it.
RUN mkdir -p /opt/hlds && \
    for attempt in 1 2 3; do \
        /usr/games/steamcmd \
            +force_install_dir /opt/hlds \
            +login anonymous \
            +app_set_config 90 mod dod \
            +app_update 90 validate \
            +app_set_config 90 mod dod \
            +app_update 90 validate \
            +quit && break; \
        rc=$?; \
        if [ "$attempt" -eq 3 ]; then exit "$rc"; fi; \
        echo "steamcmd exited $rc on attempt $attempt; retrying in 30s" >&2; \
        sleep 30; \
    done

# --- KTP Build Artifacts (overlay on top of stock HLDS) ---
# Engine (KTP-ReHLDS — replaces stock hlds_linux, engine_i486.so, libsteam_api.so)
ARG VERSION=latest
COPY artifacts/${VERSION}/engine/ /opt/hlds/

# KTPAMXX platform (loaded as ReHLDS extension, no Metamod)
COPY artifacts/${VERSION}/ktpamx/dlls/ /opt/hlds/dod/addons/ktpamx/dlls/
COPY artifacts/${VERSION}/ktpamx/modules/ /opt/hlds/dod/addons/ktpamx/modules/

# Data files: gamedata/ for DODX's g_pGameRules lookup (else scoreboard
# score natives disabled); lang/ for FCOS_LANG dictionary strings (else
# boot spams "Failed to open dictionary file" warnings); GeoLite2-Country.mmdb
# for the geoip module. All shipped from the AMXX build artifacts.
COPY artifacts/${VERSION}/ktpamx/data/ /opt/hlds/dod/addons/ktpamx/data/

# KTP application plugins
COPY artifacts/${VERSION}/plugins/ /opt/hlds/dod/addons/ktpamx/plugins/

# AMXX compiler + includes (for compiling custom plugins inside the container)
COPY artifacts/${VERSION}/ktpamx/scripting/ /opt/hlds/dod/addons/ktpamx/scripting/

# extensions.ini — tells KTP-ReHLDS to load KTPAMXX as an engine extension
RUN echo 'addons/ktpamx/dlls/ktpamx_i386.so' > /opt/hlds/dod/addons/extensions.ini

# KTPAMXX config and data directories.
# Listed individually — /bin/sh does not expand brace syntax.
# Must come AFTER all COPY statements so COPY can't remove them.
RUN mkdir -p \
    /opt/hlds/dod/addons/ktpamx/configs \
    /opt/hlds/dod/addons/ktpamx/data \
    /opt/hlds/dod/addons/ktpamx/logs

# Make KTP binaries executable
RUN chmod +x /opt/hlds/hlds_linux /opt/hlds/engine_i486.so /opt/hlds/libsteam_api.so && \
    chmod +x /opt/hlds/dod/addons/ktpamx/dlls/*.so && \
    chmod +x /opt/hlds/dod/addons/ktpamx/modules/*.so && \
    (chmod +x /opt/hlds/dod/addons/ktpamx/scripting/amxxpc 2>/dev/null || true)

# Entrypoint
COPY runtime/entrypoint.sh /entrypoint.sh
# Clean Windows line endings and make executable
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

WORKDIR /opt/hlds

EXPOSE 27015/udp
EXPOSE 27015/tcp
EXPOSE 26900/udp

ENTRYPOINT ["/entrypoint.sh"]
