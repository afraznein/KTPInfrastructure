# KTPAmxxCurl Builder
# Builds the non-blocking HTTP module for KTPAMXX with the module's own build_linux.sh.
#
# libcurl, OpenSSL, c-ares and zlib are the module repo's committed deps/, the
# libraries the shipped module links. Building another stack here would test a
# module the fleet never runs; only that repo's build_deps.sh rebuilds deps/.

FROM ktp-base:latest

COPY KTPAmxxCurl /build/KTPAmxxCurl

WORKDIR /build/KTPAmxxCurl

RUN find . -name "*.sh" -exec sed -i 's/\r$//' {} \;

# Gate on the script's success sentinel as well as its exit code, as the module repo does.
RUN KTP_NO_STAGE=1 bash build_linux.sh > /tmp/build.log 2>&1; rc=$?; cat /tmp/build.log; \
    [ "$rc" -eq 0 ] && grep -q '^\[KTP-BUILD\] OK: KTPAmxxCurl build_linux.sh$' /tmp/build.log

RUN mkdir -p /output/ktpamx/modules && \
    cp build/amxxcurl_ktp_i386.so /output/ktpamx/modules/ && \
    chmod +x /output/ktpamx/modules/*

CMD ["ls", "-la", "/output/ktpamx/modules/"]
