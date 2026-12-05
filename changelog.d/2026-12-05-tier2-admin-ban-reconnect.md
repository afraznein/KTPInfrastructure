### Tier 2: KTPAdminAudit ban-on-reconnect case, waiting on test hooks (2026-12-05)

- New `tests/integration/test_admin_ban_reconnect.py`: an id banned in-game is
  refused at join, still refused after a map change, and let in after `.unban`;
  an unbanned control id is let in. Tier 2 has no client with a SteamID, so the
  case runs through KTPAdminAudit test-mode hooks (`amx_ktp_audit_test_ban`,
  `_join`, `_unban`) that no build has yet. It skips at whichever gate it meets
  first (plugin not loaded, version below 2.10.0, hooks absent) and is baselined
  in `skip_baseline.json`.
