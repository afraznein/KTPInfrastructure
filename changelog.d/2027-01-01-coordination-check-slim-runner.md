### CI: coordination check runs on the one-core hosted runner (2027-01-01)

- `coordination-check-reusable.yml` runs on `ubuntu-slim` with a five-minute limit. Steps, verdicts and the check name
  `check / check` are unchanged. Callers pin a commit, so each keeps the old runner until its pin moves.
