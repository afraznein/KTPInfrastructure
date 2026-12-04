### `lan-web`: a player can change their own alias until rosters lock (2026-12-03)

Only staff could change an alias, and the invite form pre-fills whatever label the captain typed,
so that label became the player's public name. A rostered player can now change their own alias
on `/me`. It stops when rosters lock: the roster-lock time in the edition record. With no time
set nothing is locked, and staff lock rosters by setting one. Each change is one transaction with
a staff-log row (`player_alias_self`, old and new alias, attributed to the player). The route
writes the alias and nothing else; a SteamID or Discord change is refused there and stays with
staff. No migration of its own; it reads `lan_editions` from 0032.
