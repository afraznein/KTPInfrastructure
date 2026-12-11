### ci: the C++ module smoke caches its build toolchain image (2026-12-10)

- `smoke-callable.yml` (fast path, `cpp_module`) restores `ktp-base:latest` from an Actions cache keyed
  on the hash of `build/base/`, loads it, and runs `make build-base` with `KTP_BASE_PREBUILT=1`, which
  skips the rebuild. A miss builds as before and saves the image. Any change under `build/base/`
  changes the key. The image holds only Ubuntu packages, so a fork PR reading the cache sees nothing
  that is not already public.
