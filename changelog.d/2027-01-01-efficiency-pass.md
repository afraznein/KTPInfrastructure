### CI: Tier 1 unit step runs on every core (2027-01-01)

- `config-tests.yml` runs its main pytest step through pytest-xdist (`-n auto --dist loadfile`, pinned `3.9.0`). The
  collected paths are unchanged. Locally the per-test results match a serial run exactly, also with two cores for four
  workers.
