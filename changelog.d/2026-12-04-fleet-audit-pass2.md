### fleet audits: an unjudged host keeps its items; partial coverage is RED (2026-12-04)

- `audit-fleet-drift.py`: the HLTV pairing check reports which hosts it judged,
  and the weekly state carries forward the `hltv|` items of every host it did not
  judge, not only hosts that failed SSH. An unmappable host before a reachable
  one, or a snapshot with no HLTV section, no longer reads as "resolved" and
  returns the next week as new.
- `audit-fleet-drift.py`: with no `ports` in the inventory, a host's instance
  ports come from `ktp_fleet_topology` (matched by address) before the
  directories a snapshot found, so one missing instance is reported by name
  instead of shifting every later host's expected HLTV port.
- `ktp-soak-verify.py`: a runtime leg where any instance did not answer rcon is
  RED, so `--quiet-yellow` cannot hide it. A counted pipeline whose first stage
  failed (a `find` on a missing directory) is "could not count", not zero.
- `fleet-audit-gate.sh`: a restart-drift `REPO:` line is part of the transition
  baseline, so a repo-side regression in the generated restart script is news.
