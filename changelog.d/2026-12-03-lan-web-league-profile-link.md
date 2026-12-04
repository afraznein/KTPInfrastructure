### `lan-web`: public rosters link a proven player to their league profile (2026-12-03)

On a team's page and on the registered-teams list, a player's name links to their ktpleague.gg
profile when two things hold: their SteamID was proven by a Steam sign-in, and the league's
player-history route returns a `profilePath` for it. A typed SteamID is never asked about and
never linked, because the link states in public that a LAN alias and a league alias are one
person. Only a plain `/player/<alias>` path is accepted, joined to the `https` origin of the
configured league URL. No path, an unexpected one, a league outage or an unconfigured league all
leave the name as plain text; the page renders either way. A team awaiting approval gets no
links. No migration.

Until the league-side change that adds `profilePath` is deployed, nothing links.
