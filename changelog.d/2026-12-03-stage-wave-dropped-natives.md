### `stage-wave.py`: refuse a module that drops a native a live plugin calls (2026-12-03)

- New gate for waves that stage a `.so` into the AMXX tree (dodx, reapi, curl,
  core). The native-resolution gate only reads plugins and returned early on a
  module-only wave, so a module that dropped or renamed a native staged cleanly
  and every plugin calling it failed to load at the swap. The gate reads each
  target instance's live plugins and modules, keeps the natives some outgoing
  module offered that nothing on the instance offers after the swap, and refuses
  when a live plugin calls one, naming plugin, native, module and instance.
- A plugin staged in the same wave is judged by its incoming build. An
  unreadable instance, or one with no plugins, refuses rather than passes.
- `--allow-dropped-natives "<reason>"` overrides; the reason is recorded in the
  wave ledger as `dropped_natives`.
