### build: the curl module image builds against the module's shipped `deps/` (2026-12-06)

- `build/curl/Dockerfile` no longer downloads and builds its own curl 8.11.1, OpenSSL 3.3.2, c-ares
  1.34.4 and zlib. It runs the module repo's `build_linux.sh` (`KTP_NO_STAGE=1`), which links the
  committed `deps/` (curl 8.23.0, OpenSSL 3.5.10, c-ares 1.34.9, zlib 1.3.2), and requires the
  script's `[KTP-BUILD] OK` sentinel as well as its exit code. CI now tests the stack the fleet runs.
