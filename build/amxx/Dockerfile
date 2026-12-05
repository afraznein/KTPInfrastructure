# KTPAMXX Builder
# Builds KTPAMXX (AMX Mod X fork) - scripting platform and plugin compiler

FROM ktp-base:latest

# Copy KTPAMXX source and dependencies. Metamod headers are vendored
# inside KTPAMXX/third_party/metamod/ since 2026-04-29 (KTPAMXX 2.7.14)
# and no longer require a sibling metamod-am checkout.
COPY KTPAMXX /build/KTPAMXX
COPY KTPhlsdk /build/KTPhlsdk

WORKDIR /build/KTPAMXX

# Fetch AMBuild (support/ambuild is .gitignored in KTPAMXX, so it must be
# populated before building — this mirrors what support/checkout-deps.sh does)
# Remove any existing support/ambuild first — local checkouts may already
# have it populated from a prior host-side build.
# Pinned: AMBuild builds ktpamx_i386.so and amxxpc, so an upstream change must
# arrive as a diff here, not silently on the next build.
ARG AMBUILD_COMMIT=5b0aa725beef33c9cf6a1b00659a010c3d9120d3
RUN rm -rf support/ambuild && \
    git init -q support/ambuild && \
    git -C support/ambuild fetch -q --depth 1 https://github.com/alliedmodders/ambuild "$AMBUILD_COMMIT" && \
    git -C support/ambuild checkout -q --detach FETCH_HEAD && \
    test "$(git -C support/ambuild rev-parse HEAD)" = "$AMBUILD_COMMIT"

# Set up Python virtual environment and install AMBuild
RUN python3 -m venv /opt/ambuild-venv && \
    . /opt/ambuild-venv/bin/activate && \
    pip install --upgrade pip && \
    cd support/ambuild && \
    pip install . && \
    cd ../..

# Set environment variables for build
ENV HLSDK=/build/KTPhlsdk

# Fix any line ending issues
RUN find . -name "*.sh" -exec sed -i 's/\r$//' {} \;

# Configure and build
# --no-plugins: Skip plugin compilation (done separately)
# --no-mysql: Not needed for KTP
RUN . /opt/ambuild-venv/bin/activate && \
    python3 configure.py --enable-optimize --no-mysql --no-plugins && \
    cd obj-linux && \
    python3 $(which ambuild)

# Create output directory with artifacts
RUN mkdir -p /output/ktpamx/dlls /output/ktpamx/modules /output/ktpamx/scripting/include /output/ktpamx/data && \
    # Main binary (required)
    cp obj-linux/packages/base/addons/ktpamx/dlls/ktpamx_i386.so /output/ktpamx/dlls/ && \
    # DODX module (required for KTP)
    cp obj-linux/packages/dod/addons/ktpamx/modules/dodx_ktp_i386.so /output/ktpamx/modules/ && \
    # Optional modules (copy if they exist). Each `|| true` is grouped: bare, it
    # would also swallow a failed copy of everything before it in this chain.
    { cp obj-linux/packages/base/addons/ktpamx/modules/fun_ktp_i386.so /output/ktpamx/modules/ 2>/dev/null || true; } && \
    { cp obj-linux/packages/base/addons/ktpamx/modules/engine_ktp_i386.so /output/ktpamx/modules/ 2>/dev/null || true; } && \
    { cp obj-linux/packages/base/addons/ktpamx/modules/fakemeta_ktp_i386.so /output/ktpamx/modules/ 2>/dev/null || true; } && \
    # Compiler (required)
    cp obj-linux/packages/base/addons/ktpamx/scripting/amxxpc /output/ktpamx/scripting/ && \
    cp obj-linux/packages/base/addons/ktpamx/scripting/amxxpc32.so /output/ktpamx/scripting/ && \
    # Include files
    cp -r plugins/include/* /output/ktpamx/scripting/include/ && \
    # Data files: gamedata/, lang/, GeoLite2 — DODX needs gamedata for
    # g_pGameRules lookup (else scoreboard score natives are disabled);
    # AMXX core needs lang/ for FCOS_LANG_* string lookups. Without these,
    # boot logs spam "Failed to open dictionary file" warnings. Production
    # gets these via the standard install; the docker build was missing them.
    cp -r obj-linux/packages/base/addons/ktpamx/data/* /output/ktpamx/data/ && \
    test -n "$(ls -A /output/ktpamx/data/gamedata 2>/dev/null)" && \
    # Set permissions
    chmod +x /output/ktpamx/dlls/* /output/ktpamx/modules/* /output/ktpamx/scripting/amxxpc && \
    # List what was built
    echo "Built artifacts:" && ls -la /output/ktpamx/dlls/ /output/ktpamx/modules/ /output/ktpamx/data/

CMD ["ls", "-laR", "/output/ktpamx/"]
