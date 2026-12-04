### crashreporter: relay budget header, 429 back-off, unknown outcomes are not resent (2026-12-03)

- `report_core.py` sends `X-Relay-Budget-Ms: 12000` with its 15 s timeout. The
  relay held a rate-limited post for up to 30 s, so the daemon timed out, wrote
  `discord_posted: false`, the relay posted anyway, and the next safety scan
  posted the same crash again (with `@here`), up to five times.
- A `429` from the relay records `retry_not_before` from `Retry-After`; the core
  is resent on a safety scan after that time.
- A timeout after the request was sent, or a `502`/`504` with
  `may_have_posted: true`, is recorded as `delivery: "unknown"` and is not
  resent. A connect timeout or any other failure is still retried as before.
- New `.reported` field `delivery`: `posted`, `failed` or `unknown`.
  `discord_posted` is kept and is true only for `posted`.
- Takes effect on a host only when `/usr/local/bin/ktp-report-core` is
  reinstalled and `ktp-crashreporter` restarted; the budget header does nothing
  until the relay change (KTPDiscordRelay `X-Relay-Budget-Ms`) is deployed.
