### `lan-web`: SteamIDs on registration are proven by a Steam sign-in (2026-12-03)

Creating a team and accepting an invite no longer take a typed SteamID. The player signs in through
Steam (OpenID 2.0, no API key) and the roster row carries the id Steam named. The callback checks
the assertion against the flow that asked for it, has Steam confirm it with `check_authentication`,
refuses any repeated `openid.*` parameter, and spends the response nonce so an assertion works once.
The proof lasts half an hour in the session and is bound to the Discord account that made it.

Migration `0030_steam_openid.sql` adds `steam_verified_at` to `lan_players` and `lan_free_agents`, and the
`lan_steam_openid_nonces` table; apply it before the deploy. Staff-typed SteamIDs (add player,
re-bind) still work as an override and are labelled as not proven; a re-bind clears the mark.

New staff page `/admin/registration/steam-check`: rostered players whose SteamID the league has
no record of, with proven or typed beside each, and free agents whose listing predates the sign-in.

A free-agent listing needs the same Steam sign-in. `lan_free_agents.steam_verified_at` (also in
0030) records it, staff placement copies it onto the roster row, and an edit with no fresh sign-in
keeps an already proven id and reads nothing typed.
