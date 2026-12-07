### WSDoD veto: confirm each step, staff undo, team names, the league's decider rule (2026-12-06)

- Each ban button asks first and names its map; a pick asks naming the chosen map and side;
  the decider side asks naming the map. `confirm.js` gains an opt-in `data-confirm-fill`
  that fills `{field}` from the form's current choice.
- Staff get "Undo last step" beside "Reset veto". The prompt names the step, the form posts
  that step's number and the server refuses if the veto has moved on. Undoing a finished
  veto takes its maps off the bracket. Each undo writes a `veto_undo` staff-log row,
  written only while the step still exists.
- The veto log, map tiles and result list name the teams instead of TS/LS.
- The step sequence is now the league's (`ktp.veto_build_sequence` / `buildVetoSequence`):
  back bans alternate from the lower seed and the decider side goes to whoever banned
  last. On the current 7-map pool nothing changes; on other pool sizes the decider can
  move to the other seed.

Deploy: lan-web only, no migration. Do not deploy while a veto is in progress.
