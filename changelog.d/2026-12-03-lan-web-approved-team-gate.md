### `lan-web`: upload, vote and contact rights start at staff approval (2026-12-03)

Photo uploads, demo uploads, award votes and the free agents' Discord handles now need the
signed-in player's team to be approved by staff in the running edition (or added by staff), not
only a roster row. One helper, `auth.approved_identity`, decides it for all four; staff keep the
access they had. A pending player is told the right opens at approval, and the registration and
free-agent pages say "approved" where they said "registered". The turnout denominator counts
approved teams only.

Demo uploads gain a per-account cap and an hourly limit per edition (staff exempt), and a file is
stored only if it starts with the GoldSrc `HLDEMO` header or is a zip holding nothing but such
files; the check runs before any row or file is written. A `.zip` name no longer counts as proof
of a zip. No migration.
