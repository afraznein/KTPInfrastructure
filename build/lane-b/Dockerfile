# KTP Lane B — stats-capture end-to-end test runtime
#
# FROM the nightly runtime image, plus the three things Lane B needs that a
# game server does not: a database, the Perl DBI stack for hlstats.pl, and the
# 32-bit runtime a third-party bot .so wants.
#
# Why this image exists at all, when the earlier design used a copied
# serverfiles tree and a hand-rolled second mysqld on the Tier 2 runner:
#
#   1. amxxpc is ALREADY in the base image at
#      /opt/hlds/dod/addons/ktpamx/scripting/amxxpc, and smoke-callable.yml
#      already compiles plugins by docker-running it. The "no AMXX toolchain"
#      blocker was self-inflicted.
#   2. The container filesystem is ephemeral and isolated by construction, so
#      the fleet-matching serverfiles tree cannot be contaminated — no copy, no
#      hardlink write-through hazard, no integrity guard needed.
#   3. It pins glibc. The runtime base image is Ubuntu 24.04.4 (glibc 2.39) —
#      note that is NOT the same as build/base/Dockerfile's Ubuntu 22.04; the
#      runtime image is built separately, and 2.39 is what `ldd --version`
#      reports inside it. Still below the 2.41 threshold where the loader
#      refuses shared libraries needing an executable stack, which is the
#      single most likely reason a 20-year-old DoD bot .so fails to load on a
#      current host. Pinning it is a real advantage, but the margin is one
#      release — if the base image moves to a glibc >= 2.41 distro, expect the
#      bot to stop loading and reach for `execstack -c` below.
#   4. Lane B can then run on a GitHub-hosted runner and never touch the data
#      server — which also runs production HLStatsX and is deliberately
#      Docker-free.
#
# ## What this image is NOT
#
# It is a RECONSTRUCTION of the fleet, not the fleet. The production fleet is
# bare metal (5 hosts, artifacts staged as `.new` and swapped at the 03:00 ET
# restart — docs/DEPLOYING.md). This image is built from repo refs, so it
# mirrors the REPOS, not what is currently deployed. That is the right target
# for testing a branch, but "green in Lane B" is weaker evidence than "green on
# a fleet-matching tree", and nothing here should be read as retiring the
# Tier 2 runner's drift tripwire.
#
# ## The bot is NOT baked in
#
# Marine Bot / new_bot are third-party and not ours to redistribute, and baking
# one into an image that gets pushed to GHCR would publish it. It is mounted at
# runtime instead:
#
#   docker run -v "$PWD/bot-kit:/opt/bot-kit:ro" ...
#
# That also keeps the quarantine property intact — the image is publishable and
# carries no bot, and the fleet consumes no images at all.

ARG BASE_IMAGE=ghcr.io/afraznein/ktp-runtime-test-base:latest
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=C.UTF-8

# i386 may already be enabled by the base build image; `dpkg --add-architecture`
# is idempotent, so re-asserting it costs nothing and makes this image
# independent of that assumption.
RUN dpkg --add-architecture i386 && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
      # Database for the ephemeral instance. MySQL, NOT MariaDB — this must
      # match production, which is MySQL 8.0.46 on the data server.
      #
      # This is not a preference. `sql/ktp_schema.sql` in KTPHLStatsX uses
      # `ADD COLUMN IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`, which is
      # MariaDB-only syntax that MySQL rejects at every version — the file's own
      # header documents this and warns that a FRESH install (LAN data-server
      # provisioning) is where it silently applies almost nothing. On MariaDB
      # those statements succeed, so a MariaDB-backed lane would go green on
      # exactly the migration hazard it exists to catch, and would keep doing so
      # right up until someone provisioned a real server.
      mysql-server \
      mysql-client \
      # hlstats.pl's DB layer. `perl -c hlstats.pl` aborts at `use DBI`
      # without these, so their absence would surface as a daemon that dies
      # three steps into a run rather than as a clear message.
      perl \
      libdbi-perl \
      libdbd-mysql-perl \
      # Required by upstream's HLstats_Server.pm / HLstats_Player.pm, which the
      # delta-only fork does not vendor. Not optional and not lazily loaded:
      # `use Syntax::Keyword::Try` fails at compile time, so the daemon exits
      # before printing anything about itself.
      libsyntax-keyword-try-perl \
      # Sys::Hostname and Scalar::Util are core; POSIX and Encode are core.
      # Geo::IP::PurePerl is NOT installed on purpose — hlstats.pl wraps it in
      # eval (line 1903) precisely so it can be absent, and geolocating a bot
      # at 127.0.0.1 is meaningless anyway.
      # Test driver. pytest comes from apt rather than pip: Ubuntu 24.04 marks
      # the system Python as externally-managed (PEP 668), so `pip install`
      # fails outright, and --break-system-packages would be exactly the kind
      # of "make the error go away" fix that bites later. The harness itself is
      # stdlib-only; pytest is only needed to run the test files.
      python3 \
      python3-pytest \
      # The artifact build extracts every file with `git show <ref>:<path>`, so
      # git is a runtime dependency of the lane, not just a build-host one. The
      # runtime base image does not carry it.
      git \
      # 32-bit runtime for a third-party bot .so. hlds itself is 32-bit so most
      # of this is present already; listed explicitly because a missing
      # libstdc++6:i386 shows up as an unhelpful "cannot open shared object".
      libc6:i386 \
      libstdc++6:i386 \
      libgcc-s1:i386 \
      # Only needed if a bot .so requires an executable stack. The base image's
      # glibc 2.39 does not enforce the 2.41 restriction, so this is here for
      # diagnosis rather than routine use.
      execstack \
      # new_bot ships as a .zip
      unzip \
      ca-certificates \
      curl \
    && rm -rf /var/lib/apt/lists/*

# ---------------------------------------------------------------------------
# new_bot — the DoD 1.3 bot AI, downloaded and installed at build time.
#
# Source: https://dayofdefeat.home.blog/installer-2/ (0.2.2, changelog dated
# 13-07-2026 — actively maintained, not abandonware).
#
# ## Checksum-pinned on purpose
#
# The upstream link is a Google Drive share, which has no version in the URL,
# no published checksum, and no guarantee of stability. Pinning SHA-256 means a
# changed or replaced artifact FAILS THE BUILD instead of silently swapping the
# bot under a test lane whose whole job is trusting what it ran. If upstream
# publishes 0.2.3, this build breaks loudly and someone updates both values
# deliberately — which is the correct amount of friction for a third-party
# binary in a test rig.
#
# Vendored override, for when the Drive link rots or the build host has no
# outbound internet: drop the archive at build/lane-b/vendor/new_bot.zip and the
# fetch below prefers it. The sha256 pin still has to match, so this is an
# availability escape hatch and not a way around the checksum.
#
# ## Redistribution
#
# This image now CONTAINS a third-party binary that is not ours to redistribute,
# so it must not be pushed to a public registry. It is a local/CI build
# artifact. The fleet consumes no images at all, so nothing here can reach
# production by accident.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Vendored copies of the build-time downloads, if the builder supplied any.
#
# Every fetch below is a single point of failure on a remote host: the
# Metamod-R release asset answered 504 for an entire retry budget one night and
# failed PRs that touched nothing related to it. CI now restores these files
# from an actions/cache keyed on the pinned sha256s below, and each fetch block
# prefers the local copy.
#
# Committed empty on purpose. A COPY whose source matches nothing fails the
# build, so the directory has to exist even for a builder that populates
# nothing -- that builder falls through to curl and behaves exactly as before.
# ---------------------------------------------------------------------------
COPY vendor/ /tmp/vendor/

ARG NEW_BOT_VERSION=0.2.2
ARG NEW_BOT_URL=https://drive.google.com/uc?export=download&id=1KWxlqTNOe_yTXPZ3CLL13qTiz-cL-WYu
ARG NEW_BOT_SHA256=8f659fe14af21377c61e8c4645e2f0380d70cb33e4caf6f1f5caf4ed2d594f49

RUN set -eux; \
    # A vendored copy beats retrying here: Drive throttles under load and serves
    # interstitial HTML, and no retry budget outlasts a host-side outage.
    if [ -f /tmp/vendor/new_bot.zip ]; then \
      cp /tmp/vendor/new_bot.zip /tmp/new_bot.zip; \
    else \
      # Retry transient Drive hiccups/rate-limits instead of failing an unrelated
      # PR outright; sha256sum below still catches a payload that downloads fine
      # but isn't the right bytes (an HTML rate-limit page, a moved file).
      curl -fsSL --retry 20 --retry-all-errors --retry-delay 5 --retry-max-time 120 \
        "$NEW_BOT_URL" -o /tmp/new_bot.zip; \
    fi; \
    # Deliberately outside the branch: a cache is a transport, never a reason to
    # trust bytes, so the pin is checked whichever way the archive arrived.
    echo "${NEW_BOT_SHA256}  /tmp/new_bot.zip" | sha256sum -c -; \
    # The archive is rooted at `dod/`, and the game tree is /opt/hlds/dod, so
    # extracting at /opt/hlds lands every file exactly where it belongs.
    unzip -q -o /tmp/new_bot.zip -d /opt/hlds; \
    rm -f /tmp/new_bot.zip; \
    # Drop the Windows DLL: dead weight in a Linux image, and shipping a second
    # platform's binary invites someone to think this image is portable.
    rm -f /opt/hlds/dod/new_bot/new_bot_mm.dll; \
    test -f /opt/hlds/dod/new_bot/new_bot_mm.so; \
    # Ships 0644. dlopen does not require +x, but some HL plugin loaders check
    # it, and a missing exec bit is an annoying thing to debug through an
    # engine that just says "couldn't load".
    chmod 0755 /opt/hlds/dod/new_bot/new_bot_mm.so; \
    echo "new_bot ${NEW_BOT_VERSION}: $(ls /opt/hlds/dod/new_bot/waypoints | wc -l) waypoint files"

# Deliberately NOT activated here. new_bot is a Metamod plugin and the KTP
# stack runs Metamod-free (ReHLDS extension mode — addons/extensions.ini loads
# ktpamx directly, and liblist.gam points gamedll_linux at the game DLL).
# Installing the files is safe and inert; wiring it into a plugin loader is a
# change to the stack under test and belongs to the harness, at run time, where
# it is visible in a report rather than baked into a layer.
LABEL ktp.new_bot.version="${NEW_BOT_VERSION}"
LABEL ktp.new_bot.activated="false — activated at run time by tests/e2e_stats/metamod.py"

# ---------------------------------------------------------------------------
# dod_thunder2 — the map the door-hold scenario runs on.
#
# Not a stock map, so steamcmd never installs it. The scenario
# (tests/e2e_stats/door_hold_scenario.py) reports not_exercised without it.
#
# Fetched from our own FastDL, which serves the same bytes the fleet runs, and
# sha256-pinned the same way as the two archives above: a changed file fails
# the build rather than quietly moving the door the scenario measures.
#
# The two models ride along because the server precaches every env_model, and
# a model that is missing at precache stops the changelevel outright. They are
# the map's only server-side references absent from the stock depot list
# (scripts/data/dod-depot31-stock-paths.txt). Sounds, sprites, the sky and the
# overview are stock or client-only.
#
# A file the base image already carries must match its pin too. Overwriting it
# would replace content the rest of the lane was built against.
# ---------------------------------------------------------------------------
ARG FASTDL_URL=https://fastdl.ktpdod.com/dod
ARG THUNDER2_BSP_SHA256=0c9d4ae5799484debbd51199aa8fd3bf5769ae676dc4bf2e44086b058613c733
ARG THUNDER2_FLO_TREE_SHA256=612629fd6f00700ef000d404470c07b1091646aa8760693ab3cf21672011e6ba
ARG THUNDER2_PARKBENCH_SHA256=ae5de48e5a4ed9902677a5fbfe6ad60bd2eacb9abad10a0dc10c4edc6f88d6da

RUN set -eux; \
    install_pinned() { \
      rel=$1; sha=$2; dest="/opt/hlds/dod/$rel"; vendored="/tmp/vendor/$(basename "$rel")"; \
      if [ -e "$dest" ]; then \
        echo "$sha  $dest" | sha256sum -c -; \
        return 0; \
      fi; \
      mkdir -p "$(dirname "$dest")"; \
      if [ -f "$vendored" ]; then \
        cp "$vendored" "$dest"; \
      else \
        curl -fsSL --retry 20 --retry-all-errors --retry-delay 5 --retry-max-time 120 \
          "$FASTDL_URL/$rel" -o "$dest"; \
      fi; \
      echo "$sha  $dest" | sha256sum -c -; \
      chmod 0644 "$dest"; \
    }; \
    install_pinned maps/dod_thunder2.bsp "$THUNDER2_BSP_SHA256"; \
    install_pinned models/mapmodels/flo_tree.mdl "$THUNDER2_FLO_TREE_SHA256"; \
    install_pinned models/mapmodels/m3_parkbench.mdl "$THUNDER2_PARKBENCH_SHA256"

LABEL ktp.door_map="dod_thunder2"

# Our own dod_thunder2 waypoints: new_bot ships none, and without them `addbot`
# on this map never yields a live player. Generated from waypoints/dod_thunder2.json
# by scripts/lane_b_waypoints.py, which a unit test holds byte-identical.
# new_bot looks for <map>.wpt in this directory, so it must come after the unzip.
COPY waypoints/dod_thunder2.wpt /opt/hlds/dod/new_bot/waypoints/dod_thunder2.wpt
RUN chmod 0644 /opt/hlds/dod/new_bot/waypoints/dod_thunder2.wpt

# ---------------------------------------------------------------------------
# The fleet's game DLL — dlls/dod_i386.so, the file every instance's
# liblist.gam loads.
#
# Steam's depot ships the stock dlls/dod.so, which is a different build, and
# steamcmd cannot supply dod_i386.so at all (it is not in
# scripts/data/dod-depot31-stock-paths.txt). Without this layer Lane B tested a
# game DLL the fleet does not run, and anything keyed to the fleet build (the
# engine's door reversal guard, DODX's offsets) refused or guessed.
#
# Committed beside this Dockerfile rather than fetched, so it is in the build
# context and never passes through the vendor cache. Pinned by sha256: other
# bytes fail the build. The md5 is 4f4727b2390d3a0ed6f5ad862dd6d4be, the
# identity the fleet and KTP-ReHLDS's door guard key on.
#
# Installed BEFORE the Metamod layer, which snapshots liblist.gam as the
# production copy that restore_production() puts back.
# ---------------------------------------------------------------------------
ARG GAMEDLL_SHA256=c6090f0cb2b8b64cd1df11d473be82d031d1ecfee26a63a54992b9347369a9d3

COPY gamedll/dod_i386.so /opt/hlds/dod/dlls/dod_i386.so

RUN set -eux; \
    echo "${GAMEDLL_SHA256}  /opt/hlds/dod/dlls/dod_i386.so" | sha256sum -c -; \
    chmod 0755 /opt/hlds/dod/dlls/dod_i386.so; \
    sed -i -E 's|^([[:space:]]*gamedll_linux[[:space:]]+)"[^"]*"|\1"dlls/dod_i386.so"|' \
      /opt/hlds/dod/liblist.gam; \
    # Exactly one gamedll_linux line, and it names the fleet DLL.
    test "$(grep -cE '^[[:space:]]*gamedll_linux[[:space:]]' /opt/hlds/dod/liblist.gam)" = 1; \
    grep -qE '^[[:space:]]*gamedll_linux[[:space:]]+"dlls/dod_i386\.so"' /opt/hlds/dod/liblist.gam

LABEL ktp.gamedll="dlls/dod_i386.so md5 4f4727b2390d3a0ed6f5ad862dd6d4be"

# ---------------------------------------------------------------------------
# Metamod-R — the plugin loader new_bot needs.
#
# Metamod-R rather than stock Metamod or metamod-p, because it is the ReHLDS
# fork and KTP runs KTP-ReHLDS. (Its own README is blunt the other way round:
# "Metamod-r is incompatible with original HLDS. It's necessary to have
# installed ReHLDS (API 3.1+)".)
#
# ## Why this is not as invasive as it first looks
#
# `ktpamx_i386.so` already contains Meta_Attach / Meta_Query / Meta_Detach — it
# IS a Metamod plugin binary, which AMX Mod X normally is. KTP just loads it
# through ReHLDS's `extensions.ini` instead. So the bot topology is the
# ordinary, well-travelled one (Metamod as gamedll, ktpamx + new_bot both in
# plugins.ini) rather than an exotic hybrid of two loaders.
#
# ## Why it is still not free
#
# It is a different loader topology than production, and the difference is
# behavioural, not just structural: under Metamod, `fakemeta` becomes
# available, and several of this stack's constraints (no CreateFakeClient, the
# DODX dispatch primitives) exist precisely BECAUSE extension mode lacks it. So
# a Lane B pass means "works under Metamod", and the A/B differential in
# scripts/spike_metamod_ab.py is what bounds the distance from production.
#
# Installed but NOT activated: nothing here edits liblist.gam, plugins.ini or
# extensions.ini. The harness does that at run time, in the ephemeral tree,
# where it is visible in a report.
# ---------------------------------------------------------------------------
ARG METAMOD_VERSION=1.3.0.149
ARG METAMOD_URL=https://github.com/rehlds/Metamod-R/releases/download/1.3.0.149/metamod-bin-1.3.0.149.zip
ARG METAMOD_SHA256=ede7f59c4e0220afe8c02aa348a130cce527f87d36ffdb674e37a501ce57be94

RUN set -eux; \
    # This is the asset whose 504 motivated the vendor cache.
    if [ -f /tmp/vendor/metamod.zip ]; then \
      cp /tmp/vendor/metamod.zip /tmp/metamod.zip; \
    else \
      curl -fsSL --retry 20 --retry-all-errors --retry-delay 5 --retry-max-time 120 \
        "$METAMOD_URL" -o /tmp/metamod.zip; \
    fi; \
    # Deliberately outside the branch, for the same reason as the bot archive.
    echo "${METAMOD_SHA256}  /tmp/metamod.zip" | sha256sum -c -; \
    # Archive is rooted at `addons/`, so extract into the game dir.
    unzip -q -o /tmp/metamod.zip 'addons/*' -d /opt/hlds/dod; \
    rm -f /tmp/metamod.zip /opt/hlds/dod/addons/metamod/metamod.dll; \
    test -f /opt/hlds/dod/addons/metamod/metamod_i386.so; \
    chmod 0755 /opt/hlds/dod/addons/metamod/metamod_i386.so; \
    # Keep a pristine copy of the production loader config. The harness swaps
    # topologies in place, and boot A has to be able to get back to exactly
    # what production runs, byte for byte, or the A/B diff means nothing.
    cp /opt/hlds/dod/liblist.gam        /opt/hlds/dod/liblist.gam.production; \
    cp /opt/hlds/dod/addons/extensions.ini /opt/hlds/dod/addons/extensions.ini.production; \
    # Last consumer of the vendor dir, so it is cleared here rather than left behind.
    rm -rf /tmp/vendor

LABEL ktp.metamod.version="${METAMOD_VERSION}"
LABEL ktp.metamod.activated="false — run-time only, see tests/e2e_stats/metamod.py"

# Steam client stub. The engine dlopen()s `steamclient.so` by bare name and
# also probes ~/.steam/sdk32; the runtime image has the library at /opt/hlds but
# no sdk32 directory, so SteamAPI_Init() fails. Usually that is survivable
# (`sv_lan 1` → "VAC secure mode disabled") but it is a RACE: observed booting
# fine three times and dying with
#   [S_API FAIL] SteamAPI_Init() failed ... FATAL ERROR: Unable to initialize Steam
# on a fourth with identical arguments, sometimes taking a SIGSEGV with it.
# An intermittent boot failure in a nightly lane is indistinguishable from a
# real regression, so fix the lookup rather than retry around it.
RUN mkdir -p /root/.steam/sdk32 /root/.steam/sdk64 \
 && ln -sf /opt/hlds/steamclient.so /root/.steam/sdk32/steamclient.so \
 && ln -sf /opt/hlds/linux64/steamclient.so /root/.steam/sdk64/steamclient.so

# Repos are bind-mounted from the host and owned by the host user, while the
# container runs as root, so git refuses them with "detected dubious ownership"
# and the artifact build fails before reading a single file.
#
# Waived rather than worked around, deliberately: the alternatives are worse.
# Running the container as the host uid breaks writes to /opt/hlds and the
# mysqld-as-root path; adding directories one at a time breaks the moment a
# repo moves. This is a throwaway test container with read-only repo mounts —
# the ownership check is protecting against a threat that does not exist here.
RUN git config --system --add safe.directory '*'

# MariaDB's packaging creates /var/lib/mysql and a system unit we never use —
# the harness runs mysqld directly on a private datadir under /tmp. Make sure
# the package's own instance can never start and confuse a run.
RUN rm -f /etc/init.d/mariadb /etc/init.d/mysql || true

# The harness lives here; mounted read-only at run time so an edit does not
# need an image rebuild during development.
WORKDIR /work

# Where the bot kit is expected. Empty in the image on purpose (see above).
RUN mkdir -p /opt/bot-kit

LABEL maintainer="KTP Infrastructure"
LABEL description="Lane B stats-capture e2e runtime: KTP stack + MariaDB + Perl DBI + 32-bit bot runtime"
LABEL ktp.lane="B"
LABEL ktp.production="never — test-only image, carries no bot, fleet consumes no images"

# Reset the inherited ENTRYPOINT. The runtime base image sets
# ENTRYPOINT ["/entrypoint.sh"], which boots hlds_linux — so anything passed to
# `docker run` lands as ARGUMENTS TO THE GAME SERVER instead of running.
#
# This is not hypothetical: the first real run of this image booted a DoD
# server and silently never executed the build script, and `docker top` showed
# the whole python command line appended to the hlds_linux argv.
# smoke-callable.yml sidesteps it per-invocation with `--entrypoint bash`;
# clearing it here means callers cannot forget.
#
# Lane B starts hlds itself, through the harness, when it wants a server —
# with the bot's `+localinfo mm_gamedll` argument and a test cfg the base
# entrypoint knows nothing about.
ENTRYPOINT []

CMD ["bash", "-lc", "python3 -m pytest tests/e2e_stats -q"]
