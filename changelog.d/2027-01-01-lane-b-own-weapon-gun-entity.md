### Lane B: the own-weapon scenario follows A's gun instead of looking for it (2027-01-01)

- `own_weapon_kill_scenario` still failed some runs with "no gun in 8 s". Two of the nine full runs
  on the older-gun version did, both from the fixture:
  - **The wrong box.** The drive took the first weapon box whose owner was A. A had died 20 s earlier
    and that life's box was still on the ground with a lower entity number, 3,411 units from A's
    body. The drive moved it to the spot, the game removed it half a second later, and B stood
    over nothing. (52692073551)
  - **A pile of guns.** B let go of its gun where others lay. It took a kar, then a carbine, then its
    own BAR back, used up both re-drops, and a player holding a gun cannot take A's. (52821062780)
- The drive now records the weapon entity A holds before it dies and follows that one through its
  box to B. It removes every other gun within 512 units of B and of A's gun, B's own included, and
  drops anything B still took at any point in the window. C's gun is always removed, because B could
  take it in place of A's and then a missing line would be blamed on the pipeline.
- A pickup counts only when B holds A's own gun entity. If B holds it and `dod_client_weaponpickup`
  never fired, the verdict is now `pipeline`; it used to read as "no gun". If the gun leaves the
  ground without B, the drive stops at once and says so.
- No wait is longer and no status is softer: a missing line is still `pipeline`, and a run that could
  not stage the kill still fails the nightly.
- The server crash on the first start is not related. Every run read, passing or failing, has it: the
  first `SteamAPI_Init` in a fresh container fails and the process exits before the match begins.
