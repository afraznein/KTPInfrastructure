### Tier 2: KTPPracticeMode enter/exit cases; test-build versions compare by base (2026-12-05)

- New `tests/integration/test_practice_mode_enter_exit.py`: enter practice through
  the test-mode `amx_ktp_prac_test_enter`, check `hostname`, `mp_timelimit` and
  `sv_cheats`, exit, and check all three return; and a ` - KTP - PENDING`
  hostname written during practice is left alone by the exit. Both skip until the
  KTPPracticeMode 1.4.12+ test-mode build is staged on the runner (baselined in
  `skip_baseline.json`), and fail once the manifest says it is.
- `_stage_manifest.as_tuple` reads each part's leading digits, so `1.1.9-test`
  is `(1, 1, 9)`, not `(1, 1, 0)` below a `1.1.7` floor.
- The KTPPracticeMode version pin accepts a `+test`/`-test` marker on the
  reported version (`_stage_manifest.same_build_version`) and still rejects a
  different base.
