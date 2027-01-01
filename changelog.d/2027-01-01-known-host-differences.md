### Fleet audit: declared per-host differences (2027-01-01)

- New `provision/known-host-differences.conf` lists host-to-host differences that were checked and left in place. The
  audit counts them as declared instead of reporting them every week. A declared line on another host, or with another
  value, is still a finding.
- First entries: the sysctl lines and boot flags the hosting company's install image left on Denver. They do not affect
  game traffic. No host was changed.
