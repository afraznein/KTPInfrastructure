### `ktp-data-server-health.sh`: certificate expiry for `api` and `hltv-api` (2026-12-02)

- New leg reads `/etc/letsencrypt/live/<name>/fullchain.pem` with
  `openssl x509 -enddate` for `api.ktpdod.com` and `hltv-api.ktpdod.com`
  (`CERT_EXPIRY_NAMES`). Under 21 days left it reports
  `cert:<name>=expiring`; under 10 it adds `cert:<name>=expiring-critical`
  beside it, so the escalation pages without a false recovery.
- A cert file that is missing or unreadable reports `cert:<name>=unreadable`,
  and one openssl cannot date reports `cert:<name>=unparsable`. Neither passes
  quietly.
- Not live until the script is installed on the data server with `ktp-install`.
