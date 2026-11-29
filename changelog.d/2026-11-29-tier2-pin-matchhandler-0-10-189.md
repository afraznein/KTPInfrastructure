### `ci`: Tier-2 gate tests the live KTPMatchHandler 0.10.189 (2026-11-29)

`tier2-integration.yml` pinned `KTP_MATCHHANDLER_SHA` to `d69c0be` (0.10.187) while the
fleet moved to 0.10.189. The pin now names `bffaef4`, the merge of `KTPMatchHandler`#75
and the exact commit the live 0.10.189 build was cut from, so the gate again tests what
the fleet runs.
