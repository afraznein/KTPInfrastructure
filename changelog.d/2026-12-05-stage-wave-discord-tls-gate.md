### scripts: stage-wave refuses a plugin built with the certificate-verifying ktp_discord.inc onto an old curl module (2026-12-05)

- `scripts/stage-wave.py`: the module-dependency gate now also binds any `.amxx` whose debug symbols carry
  `ktp_discord_curl_tls`, the TLS helper `ktp_discord.inc` gains when it starts verifying the relay's
  certificate. Such a build is refused onto any instance that will not run KTPAMXXCurl 1.4.0 after the swap,
  because on the older module every Discord call fails with curl code 77. This covers KTPHLTVRecorder,
  KTPCvarChecker, KTPFileChecker, KTPAdminAudit and any later consumer of the include.
- A plugin that calls curl natives but carries no readable debug block is refused rather than passed, since
  the gate cannot tell which include it was built with. `--allow-module-mismatch "<reason>"` still overrides.
- A plugin the gate cannot read whole (not an AMXX container, or fewer sections decompress than its header
  declares) is refused by the module-dependency gate and by both native gates, instead of reading as a build
  with no symbols and no natives.
- `tests/unit/test_stage_wave_discord_tls_dependency.py`: each consumer refused on a mixed fleet and staged on
  an all-1.4.0 fleet or with the module in the same wave; the old include unaffected; lookalike symbol names,
  missing or truncated debug blocks, and MatchHandler matching both rows.
