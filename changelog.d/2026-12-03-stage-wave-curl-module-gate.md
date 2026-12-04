### `stage-wave.py`: module-dependency gate (2026-12-03)

- New gate: a plugin build listed in `MODULE_DEPENDENCIES` is refused on any
  target instance that will not run an approved build of the module it depends
  on after the swap. The module is the one staged in the same invocation when
  there is one, otherwise the live file, read per instance before anything is
  pushed. The refusal names every failing instance; an unreadable instance, an
  absent module or an unreadable plugin version is fatal, never a pass.
- First entry: `KTPMatchHandler.amxx` 0.10.192 and later (TLS verification on)
  needs `amxxcurl_ktp_i386.so` md5 `cdbb655bd66d58075eedca627ceffd01`
  (KTPAMXXCurl 1.4.0). Without it every Discord and AC call fails with code 77
  until the next swap.
- `--allow-module-mismatch "<reason>"` overrides; the reason is recorded in the
  wave ledger as `module_mismatch`.
