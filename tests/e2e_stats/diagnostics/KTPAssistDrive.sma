/**
 * KTPAssistDrive -- deterministic assist-attribution regression scenario.
 *
 * DODX can report a degraded killer for projectile deaths even though the
 * immediately preceding damage forward named the real attacker. This stages
 * exactly that sequence with three live bots. It never performs a real kill.
 * Lane B compiles and loads this diagnostic only inside its disposable server.
 */

#include <amxmodx>
#include <dodx>
#include <reapi>

#define PLUGIN  "KTP Assist Drive"
#define VERSION "0.1"
#define AUTHOR  "KTP"

public plugin_init() {
	register_plugin(PLUGIN, VERSION, AUTHOR)
	register_srvcmd("ktp_ad_run", "cmd_run")
	register_srvcmd("ktp_ad_postmatch_frag", "cmd_postmatch_frag")
	register_srvcmd("ktp_ad_postmatch_damage", "cmd_postmatch_damage")
	register_srvcmd("ktp_vc_run", "cmd_voice")
	register_srvcmd("ktp_vm_run", "cmd_voice_menu")
	register_srvcmd("ktp_ow_run", "cmd_own_weapon")
	register_srvcmd("ktp_dd_run", "cmd_door")
	register_srvcmd("ktp_dd_live", "cmd_door_live")
	register_srvcmd("ktp_dd_hold", "cmd_door_hold")
	register_srvcmd("ktp_dd_close", "cmd_door_close")
	register_srvcmd("ktp_dd_free", "cmd_door_free")
	register_event("TextMsg", "on_textmsg", "b")
	log_amx("[AD] loaded -- NOT FOR PRODUCTION")
}

stock ad_player_str(id, out[], len) {
	new name[32], authid[32], team[16]
	get_user_name(id, name, charsmax(name))
	get_user_authid(id, authid, charsmax(authid))
	get_user_info(id, "team", team, charsmax(team))
	if (team[0] >= 'a' && team[0] <= 'z')
		team[0] -= 32
	formatex(out, len, "%s<%d><%s><%s>", name, get_user_userid(id), authid, team)
}

public cmd_postmatch_frag() {
	new players[32], num, killer = 0, victim = 0
	get_players(players, num, "a")
	for (new i = 0; i < num && !victim; i++) {
		for (new j = 0; j < num; j++) {
			if (get_user_team(players[i]) != get_user_team(players[j])) {
				killer = players[i]
				victim = players[j]
				break
			}
		}
	}
	if (!killer || !victim) {
		log_amx("[AD] POSTMATCH ABORT need two live opponents")
		return PLUGIN_HANDLED
	}

	new kstr[96], vstr[96]
	ad_player_str(killer, kstr, charsmax(kstr))
	ad_player_str(victim, vstr, charsmax(vstr))
	log_amx("[AD] POSTMATCH FRAG killer=%d victim=%d", killer, victim)
	log_message("^"%s^" killed ^"%s^" with ^"garand^"", kstr, vstr)
	return PLUGIN_HANDLED
}

stock ad_flush_stats_capture() {
	if (callfunc_begin("ksc_flush_task", "stats_logging.amxx") == 1)
		callfunc_end()
}

// Run after a clean match end: one self-inflicted hit through the real damage
// forward. Self-damage earns no assist credit, so it leaves the next match alone.
public cmd_postmatch_damage() {
	new players[32], num
	get_players(players, num, "a")
	if (!num) {
		log_amx("[AD] PMDMG ABORT need one live player")
		return PLUGIN_HANDLED
	}

	new id = players[0]
	log_amx("[AD] PMDMG BEGIN userid=%d", get_user_userid(id))
	dodx_test_dispatch_damage(id, id, 1, 27, 0, 0)
	ad_flush_stats_capture()
	log_amx("[AD] PMDMG END")
	return PLUGIN_HANDLED
}

public cmd_run() {
	new players[32], num
	get_players(players, num, "a")

	new victim = 0, killer = 0, assister = 0
	for (new i = 0; i < num && !victim; i++) {
		new candidate = players[i]
		new victim_team = get_user_team(candidate)
		if (victim_team != 1 && victim_team != 2)
			continue

		for (new j = 0; j < num; j++) {
			new enemy = players[j]
			if (get_user_team(enemy) == victim_team)
				continue
			if (!killer)
				killer = enemy
			else if (enemy != killer) {
				assister = enemy
				victim = candidate
				break
			}
		}
		if (!victim)
			killer = 0
	}

	if (!victim || !killer || !assister) {
		log_amx("[AD] ABORT need one victim and two live enemies")
		return PLUGIN_HANDLED
	}

	new vname[32], kname[32], aname[32]
	get_user_name(victim, vname, charsmax(vname))
	get_user_name(killer, kname, charsmax(kname))
	get_user_name(assister, aname, charsmax(aname))

	log_amx("[AD] BEGIN victim=%d vname=%s killer=%d kname=%s assister=%d aname=%s",
		victim, vname, killer, kname, assister, aname)

	// A third party crosses the assist threshold, then the real killer lands
	// the final hit. The death callback deliberately degrades killer to zero,
	// reproducing the projectile path that credited the killer as an assister.
	dodx_test_dispatch_client_spawn(victim)
	dodx_test_dispatch_damage(assister, victim, 60, 6, 2, 0)
	dodx_test_dispatch_damage(killer, victim, 100, 27, 2, 0)
	dodx_test_dispatch_client_death(0, victim, 27, 2, 0)

	// Force the capture buffer into the log before END, giving the Python
	// assertion exact boundaries despite the normal five-second flush task.
	ad_flush_stats_capture()
	log_amx("[AD] END")
	return PLUGIN_HANDLED
}

// Five live bots: three pick a voice-menu command, two give a hand signal. amxclient_cmd runs the
// command server-side exactly as a real pick arrives: the client_command
// forward fires once (stats_logging's hook logs the line) and the game DLL
// then handles it. Bots never do this on their own, so without this the
// voice check is never exercised and reports not_exercised forever.
public cmd_voice() {
	new const cmds[][] = { "voice_negative", "voice_grenade", "voice_sniper", "signal_yes", "signal_grenade" }
	new players[32], num, issued = 0
	get_players(players, num, "a")
	for (new i = 0; i < num && issued < sizeof(cmds); i++) {
		new team = get_user_team(players[i])
		if (team != 1 && team != 2)
			continue
		amxclient_cmd(players[i], cmds[issued++])
	}
	ad_flush_stats_capture()
	log_amx("[VC] END issued=%d", issued)
	return PLUGIN_HANDLED
}

// Voice MENU drive (stats_logging 1.33.0). Bots open voice menu N and pick slot K for all 27
// slots, one pick every 1.5 s rotating through the live bots of both teams so the game's own voice
// cooldown never swallows a pick. Each pick is bracketed by a [VM] PICK line; every
// #Voice_subtitle_* TextMsg the game sends to teammates is logged as [VM] SUB, which is the game's
// own statement of which voice that slot played.
new g_vmBots[32], g_vmNumBots, g_vmPick

public cmd_voice_menu() {
	new players[32], num
	get_players(players, num, "a")
	g_vmNumBots = 0
	for (new i = 0; i < num; i++) {
		new t = get_user_team(players[i])
		if (t == 1 || t == 2)
			g_vmBots[g_vmNumBots++] = players[i]
	}
	if (g_vmNumBots < 2) {
		log_amx("[VM] ABORT need two live bots on teams")
		return PLUGIN_HANDLED
	}
	g_vmPick = 0
	set_task(1.5, "vm_next", 77301)
	return PLUGIN_HANDLED
}

public vm_next() {
	if (g_vmPick >= 27) {
		ad_flush_stats_capture()
		log_amx("[VM] END picks=%d", g_vmPick)
		return
	}
	new bot = g_vmBots[g_vmPick % g_vmNumBots]
	if (!is_user_connected(bot)) {
		log_amx("[VM] ABORT bot %d left", bot)
		return
	}
	new menu = g_vmPick / 9 + 1, slot = g_vmPick % 9 + 1, name[32], cmd[16], arg[4]
	get_user_name(bot, name, charsmax(name))
	g_vmPick++
	log_amx("[VM] PICK n=%d bot=%d bname=%s menu=%d slot=%d", g_vmPick, bot, name, menu, slot)
	formatex(cmd, charsmax(cmd), "voice_menu%d", menu)
	amxclient_cmd(bot, cmd)
	num_to_str(slot, arg, charsmax(arg))
	amxclient_cmd(bot, "menuselect", arg)
	ad_flush_stats_capture()
	set_task(1.5, "vm_next", 77301)
}

public on_textmsg(id) {
	new arg[64]
	for (new i = 2; i <= read_datanum() && i <= 6; i++) {
		read_data(i, arg, charsmax(arg))
		if (equal(arg, "#Voice_subtitle_", 16)) {
			log_amx("[VM] SUB to=%d text=%s", id, arg)
			return
		}
	}
}

// Own-weapon kill drive (stats_logging 1.35.0). Two live teammates A and B carrying different
// primaries. A dies for real (user_kill), so the game drops A's gun; B presses the drop key and is
// put on that dropped gun (not A's body, which it can land well away from), so the game's own touch
// hands B that gun. Every dod_client_weaponpickup the
// DODX poll fires for B is logged as [OW] FWD -- the game-side claim this scenario exists to
// observe. If B never gets the gun in 8 s, stats_logging's handler is called directly instead
// ([OW] SYNTHETIC) and the verdict says the engine half was not tested.
// A's gun is the entity A held before it died, never one found by owner, kind or distance: a box
// from A's last life has the same three, and the game removes that one under B's feet.
// The kill itself is a dispatched TEAMKILL: no frag_context marker, so no expected no-row diagnostic.
// A's gun must not have reached it as a pickup: after a round restart the primary is handed out at
// round-live, DODX reports that as one, and stats_logging then holds the gun as nobody's.
// First a third player C with A's kind of gun dies where B will take A's, and A dies well away from
// there, so C's older gun is the nearer one at the pickup. A ledger that goes by position gives B
// C's gun and logs nothing; one that follows the gun logs A.
new g_owA, g_owB, g_owWpn, g_owPolls, g_owBits, bool:g_owActive, bool:g_owPicked
new g_owGunA, g_owGunC   // the weapon entities A and C held when they were killed
new Float:g_owADeath[3], g_owRedrops, bool:g_owGodAdded[33]
new g_owC, bool:g_owOlder, Float:g_owSpot[3]
// Guns each player received through dod_client_weaponpickup since its last dod_client_spawn,
// read from the same two forwards, in the same order, as stats_logging's ledger.
new g_owLifePick[33], Float:g_owSpawnAt[33]
#define OW_MAX_REDROPS 2
#define OW_AWAY 160.0   // A must die at least this far from the spot where B takes the gun
#define OW_CLEAR 512.0   // farther than B can run between letting go of its gun and being put on A's
#define OW_WATCHDOG 18.0   // longer than every step together, shorter than the harness waits

stock bool:ow_is_primary(w) {
	switch (w) {
		case DODW_GARAND, DODW_SCOPED_KAR, DODW_THOMPSON, DODW_STG44, DODW_SPRINGFIELD,
			DODW_KAR, DODW_BAR, DODW_MP40, DODW_M1_CARBINE, DODW_GREASEGUN, DODW_FG42, DODW_K43:
			return true
	}
	return false
}

stock ow_bits(id) {
	new wpns[32], num
	return get_user_weapons(id, wpns, num)
}

stock ow_primary(id) {
	new wpns[32], num
	new bits = get_user_weapons(id, wpns, num)
	for (new w = 1; w < 32; w++)
		if ((bits & (1 << w)) && ow_is_primary(w))
			return w
	return 0
}

// get_entvar reads a removed entity, but set_entvar stops the plugin on one. A removed entity keeps
// its owner and classname; the engine sets nextthink to -1 on it, which no live gun or box has.
// Not is_entity(): it makes a CS vtable call and crashes the DoD server.
stock bool:ow_writable(e) {
	if (e >= 1 && e <= get_maxplayers())
		return bool:is_user_connected(e)
	new ec[4], Float:next
	ec[0] = 0
	if (e < 1)
		return false
	get_entvar(e, var_classname, ec, charsmax(ec))
	get_entvar(e, var_nextthink, next)
	return ec[0] != 0 && next != -1.0
}

// The entity this player holds as that weapon.
stock ow_held_gun(id, wpn) {
	new logname[32], want[40], ec[40]
	xmod_get_wpnlogname(wpn, logname, charsmax(logname))
	formatex(want, charsmax(want), "weapon_%s", logname)
	for (new e = get_maxplayers() + 1; e < 900; e++) {
		if (get_entvar(e, var_owner) != id || !ow_writable(e))
			continue
		get_entvar(e, var_classname, ec, charsmax(ec))
		if (equal(ec, want))
			return e
	}
	return 0
}

stock bool:ow_is_box(e) {
	new ec[40]
	if (e <= get_maxplayers() || !ow_writable(e) || (get_entvar(e, var_flags) & FL_KILLME))
		return false
	get_entvar(e, var_classname, ec, charsmax(ec))
	return bool:equal(ec, "weaponbox")
}

// The game packs the same weapon entity into the box and hands it on, moving only its owner.
stock ow_gun_owner(gun) {
	return ow_writable(gun) ? get_entvar(gun, var_owner) : 0
}

stock ow_box_with(gun) {
	new box = ow_gun_owner(gun)
	return ow_is_box(box) ? box : 0
}

stock bool:ow_b_has_a_gun() {
	return ow_gun_owner(g_owGunA) == g_owB
}

// The box and the gun packed in it, the way the game removes them: both leave together.
stock ow_remove_box(box) {
	for (new e = get_maxplayers() + 1; e < 900; e++)
		if ((e == box || get_entvar(e, var_owner) == box) && ow_writable(e))
			set_entvar(e, var_flags, get_entvar(e, var_flags) | FL_KILLME)
}

// A player holding any gun cannot take A's, so B must find nothing else to pick up.
stock ow_clear_guns(const Float:at[3]) {
	new keep = ow_box_with(g_owGunA), cleared = 0
	for (new e = get_maxplayers() + 1; e < 900; e++) {
		if (e == keep || !ow_is_box(e))
			continue
		new Float:o[3]
		get_entvar(e, var_origin, o)
		if (get_distance_f(o, at) < OW_CLEAR) {
			ow_remove_box(e)
			cleared++
		}
	}
	return cleared
}

// A box at rest is not relinked, so a small push up makes the engine move it from here.
stock bool:ow_move_box(box, const Float:to[3]) {
	if (!ow_writable(box))
		return false
	new Float:v[3]
	v[2] = 20.0
	set_entvar(box, var_origin, to)
	set_entvar(box, var_velocity, v)
	return true
}

stock ow_put_still(id, Float:to[3]) {
	if (!ow_writable(id))
		return
	new Float:still[3]
	dodx_set_user_origin(id, to)
	set_entvar(id, var_velocity, still)
}

// The gun can still be sliding when B arrives, so every move re-reads where it is.
stock ow_put_b_on_gun() {
	new box = ow_box_with(g_owGunA), Float:o[3]
	if (!box)
		return
	get_entvar(box, var_origin, o)
	dodx_set_user_origin(g_owB, o)
}

public dod_client_spawn(id) {
	if (id < 1 || id > 32)
		return
	g_owLifePick[id] = 0
	g_owSpawnAt[id] = get_gametime()
}

// Enemy fire must not end a turn mid-window; only a flag this drive set is cleared again.
// The SHIELD lines tell the hit-registration check which hits could not do damage.
stock ow_shield(id, bool:on) {
	if (!ow_writable(id)) {
		if (id >= 1 && id <= 32)
			g_owGodAdded[id] = false
		return
	}
	new flags = get_entvar(id, var_flags)
	if (on == g_owGodAdded[id] || (on && (flags & FL_GODMODE)))
		return
	g_owGodAdded[id] = on
	set_entvar(id, var_flags, on ? (flags | FL_GODMODE) : (flags & ~FL_GODMODE))
	new name[32]
	get_user_name(id, name, charsmax(name))
	log_amx("[OW] SHIELD %s id=%d name=%s t=%.3f", on ? "on" : "off", id, name, get_gametime())
}

// A step that hits a run time error never schedules the next one, so nothing else would end the window.
public ow_watchdog() {
	if (!g_owActive)
		return
	remove_task(77302)
	ow_end_window()
	log_amx("[OW] ABORT the drive did not finish in %.0f s", OW_WATCHDOG)
}

stock ow_end_window() {
	remove_task(77303)
	ow_shield(g_owA, false)
	ow_shield(g_owB, false)
	g_owActive = false
}

// Another live player holding the gun it spawned with, of A's kind.
stock ow_find_c(const players[], num) {
	for (new i = 0; i < num; i++) {
		new id = players[i]
		if (id != g_owA && id != g_owB && ow_primary(id) == g_owWpn && !(g_owLifePick[id] & (1 << g_owWpn)))
			return id
	}
	return 0
}

public cmd_own_weapon() {
	new players[32], num
	get_players(players, num, "a")
	g_owA = g_owB = g_owC = 0
	new skipped = 0
	// Keep looking past a pair with no third player for it, but take that pair if none has one.
	for (new i = 0; i < num && !g_owC; i++) {
		new wa = ow_primary(players[i]), t = get_user_team(players[i])
		if (!wa || (t != 1 && t != 2))
			continue
		if (g_owLifePick[players[i]] & (1 << wa)) {
			skipped++
			continue
		}
		for (new j = 0; j < num; j++) {
			new wb = ow_primary(players[j])
			if (j != i && get_user_team(players[j]) == t && wb && wb != wa) {
				new a = g_owA, b = g_owB, wpn = g_owWpn
				g_owA = players[i]
				g_owB = players[j]
				g_owWpn = wa
				g_owC = ow_find_c(players, num)
				if (!g_owC && b) {
					g_owA = a
					g_owB = b
					g_owWpn = wpn
				}
				break
			}
		}
	}
	if (!g_owB) {
		log_amx("[OW] ABORT need two live teammates carrying different primaries, A on its spawn loadout (%d skipped)", skipped)
		return PLUGIN_HANDLED
	}
	new aname[32], bname[32], wname[32]
	get_user_name(g_owA, aname, charsmax(aname))
	get_user_name(g_owB, bname, charsmax(bname))
	xmod_get_wpnlogname(g_owWpn, wname, charsmax(wname))
	log_amx("[OW] BEGIN a=%d aname=%s b=%d bname=%s wpn=%s", g_owA, aname, g_owB, bname, wname)
	if (skipped)
		log_amx("[OW] SKIPPED %d teammate(s) holding a picked-up primary", skipped)
	g_owActive = true
	g_owPicked = false
	g_owRedrops = 0
	g_owOlder = false
	set_task(OW_WATCHDOG, "ow_watchdog", 77303)
	ow_shield(g_owB, true)
	if (!g_owC) {
		log_amx("[OW] OLDER off no third player holds that gun")
		ow_kill_a()
		return PLUGIN_HANDLED
	}
	ow_shield(g_owA, true)
	new cname[32], Float:push[3]
	get_user_name(g_owC, cname, charsmax(cname))
	dodx_get_user_origin(g_owA, g_owSpot)
	g_owGunC = ow_held_gun(g_owC, g_owWpn)
	// A dead player's gun leaves with the player's own speed: throw C's clear of the spot.
	push[0] = 300.0
	push[2] = 100.0
	dodx_set_user_origin(g_owC, g_owSpot)
	if (ow_writable(g_owC))
		set_entvar(g_owC, var_velocity, push)
	user_kill(g_owC)
	g_owOlder = true
	log_amx("[OW] OLDER c=%d cname=%s at %.0f %.0f %.0f", g_owC, cname, g_owSpot[0], g_owSpot[1], g_owSpot[2])
	set_task(1.0, "ow_kill_a", 77302)
	return PLUGIN_HANDLED
}

stock ow_older_off(const why[]) {
	g_owOlder = false
	log_amx("[OW] OLDER off %s", why)
}

// The live player farthest from the spot marks ground A can stand on.
stock bool:ow_send_a_away() {
	new players[32], num, Float:at[3], Float:far[3], Float:dist = OW_AWAY, bool:found = false
	get_players(players, num, "a")
	for (new i = 0; i < num; i++) {
		if (!dodx_get_user_origin(players[i], at))
			continue
		new Float:d = get_distance_f(at, g_owSpot)
		if (d >= dist) {
			dist = d
			far = at
			found = true
		}
	}
	if (found)
		ow_put_still(g_owA, far)
	return found
}

public ow_kill_a() {
	if (!is_user_alive(g_owA) || !is_user_alive(g_owB) || ow_primary(g_owA) != g_owWpn
			|| (g_owLifePick[g_owA] & (1 << g_owWpn))) {
		ow_end_window()
		log_amx("[OW] ABORT a or b died or changed guns before a's turn")
		return
	}
	if (g_owOlder) {
		// Where C dropped it is what a ledger by position remembers; the gun itself must go,
		// because B could take it instead and it is the same kind as A's.
		new box = ow_box_with(g_owGunC), Float:o[3], Float:d = -1.0
		if (box) {
			get_entvar(box, var_origin, o)
			d = get_distance_f(o, g_owSpot)
			ow_remove_box(box)
		}
		log_amx("[OW] OLDER_GUN ent=%d dist=%.0f", box, d)
		if (!ow_send_a_away())
			ow_older_off("nobody stands far enough from the spot")
	}
	g_owGunA = ow_held_gun(g_owA, g_owWpn)
	if (!g_owGunA) {
		ow_end_window()
		log_amx("[OW] ABORT a's gun has no entity in a's hands")
		return
	}
	ow_shield(g_owA, false)
	dodx_get_user_origin(g_owA, g_owADeath)
	user_kill(g_owA)
	set_task(0.3, "ow_drop", 77302)
}

stock ow_press_drop() {
	// dod.so's drop takes the entity classname; DODX's log name is its suffix.
	new cls[40], logname[32]
	xmod_get_wpnlogname(ow_primary(g_owB), logname, charsmax(logname))
	formatex(cls, charsmax(cls), "weapon_%s", logname)
	g_owBits = ow_bits(g_owB)
	new Float:at[3]
	dodx_get_user_origin(g_owB, at)
	log_amx("[OW] DROP b=%d bits_before=%d cls=%s cleared=%d", g_owB, g_owBits, cls, ow_clear_guns(at))
	// Extension mode has no Cmd_Argv override, so dod.so reads the engine's last tokenized line,
	// not amxclient_cmd's arguments: tokenize the same line first or the game sees another command.
	server_cmd("drop %s", cls)
	server_exec()
	amxclient_cmd(g_owB, "drop", cls)
	// And B's own gun, or B can take that one back.
	ow_clear_guns(at)
	set_task(0.5, "ow_touch", 77302)
}

// B holds a gun that is not A's, so it cannot take A's until it lets go.
stock bool:ow_redrop() {
	new held = ow_primary(g_owB)
	if (!held || ow_b_has_a_gun() || g_owRedrops >= OW_MAX_REDROPS || !is_user_alive(g_owB))
		return false
	g_owRedrops++
	log_amx("[OW] REDROP b=%d held=%d", g_owB, held)
	ow_press_drop()
	return true
}

public ow_drop() {
	if (!is_user_connected(g_owA) || !is_user_connected(g_owB)) {
		ow_end_window()
		log_amx("[OW] ABORT a or b left")
		return
	}
	new box = ow_box_with(g_owGunA)
	if (!box) {
		ow_end_window()
		log_amx("[OW] ABORT a's gun was not lying in a box after a died (owner=%d)", ow_gun_owner(g_owGunA))
		return
	}
	if (g_owOlder && !ow_move_box(box, g_owSpot))
		ow_older_off("a's gun could not be moved")
	new Float:o[3]
	get_entvar(box, var_origin, o)
	log_amx("[OW] GUN ent=%d gun=%d at %.0f %.0f %.0f cleared=%d", box, g_owGunA, o[0], o[1], o[2], ow_clear_guns(o))
	g_owPolls = 0
	ow_press_drop()
}

public ow_touch() {
	log_amx("[OW] DROPPED b=%d bits_after=%d", g_owB, ow_bits(g_owB))
	if (ow_redrop())
		return
	ow_put_b_on_gun()
	new Float:at[3]
	dodx_get_user_origin(g_owB, at)
	log_amx("[OW] TOUCH b=%d at %.0f %.0f %.0f", g_owB, at[0], at[1], at[2])
	set_task(0.25, "ow_poll", 77302)
}

public ow_poll() {
	// Bot AI walks B off the gun; keep it standing on the gun for the whole window.
	new bits = ow_bits(g_owB)
	if (bits != g_owBits) {
		log_amx("[OW] BITS b=%d bits=%d", g_owB, bits)
		g_owBits = bits
	}
	new bool:holds = ow_b_has_a_gun()
	if (!g_owPicked && !holds && !ow_box_with(g_owGunA)) {
		ow_end_window()
		log_amx("[OW] ABORT a's gun left the ground without b (owner=%d)", ow_gun_owner(g_owGunA))
		return
	}
	if (!g_owPicked && ++g_owPolls < 32) {
		if (ow_redrop())
			return
		ow_put_b_on_gun()
		set_task(0.25, "ow_poll", 77302)
		return
	}
	if (!g_owPicked && !holds) {
		log_amx("[OW] SYNTHETIC no real pickup in 8 s, b holds %d", ow_primary(g_owB))
		if (callfunc_begin("dod_client_weaponpickup", "stats_logging.amxx") == 1) {
			callfunc_push_int(g_owB)
			callfunc_push_int(g_owWpn)
			callfunc_push_int(1)
			callfunc_end()
		}
	}
	dodx_test_dispatch_client_death(g_owB, g_owA, g_owWpn, 2, 1)
	ad_flush_stats_capture()
	ow_end_window()
	log_amx("[OW] END mode=%s", g_owPicked ? "real" : (holds ? "unreported" : "synthetic"))
}

public dod_client_weaponpickup(id, weapon, value) {
	if (id < 1 || id > 32)
		return
	if (value && weapon >= 1 && weapon < 32) {
		g_owLifePick[id] |= (1 << weapon)
		if (ow_is_primary(weapon))
			log_amx("[OW] PICK id=%d wpn=%d since_spawn=%.2f", id, weapon, get_gametime() - g_owSpawnAt[id])
	}
	if (!g_owActive || id != g_owB)
		return
	new Float:at[3]
	dodx_get_user_origin(id, at)
	if (g_owOlder)
		log_amx("[OW] FWD id=%d wpn=%d value=%d from_death=%.0f from_older=%.0f a_gun=%d", id, weapon, value,
			get_distance_f(at, g_owADeath), get_distance_f(at, g_owSpot), ow_b_has_a_gun())
	else
		log_amx("[OW] FWD id=%d wpn=%d value=%d from_death=%.0f a_gun=%d", id, weapon, value, get_distance_f(at, g_owADeath),
			ow_b_has_a_gun())
	if (value && weapon == g_owWpn && ow_b_has_a_gun())
		g_owPicked = true
}

// Door hold on dod_thunder2: the door at hinge (-152 -920 -66) is opened from the north by one
// bot, which is then stood south of it, in the leaf's closing arc, facing the given yaw. The
// rotating-door design note (KTP-ReHLDS) models this spot: facing 180 holds, facing 0 does not.
// The bot opens the door and is the door's activator, so its facing is the one DoorGoUp reads.
new const Float:DD_HINGE[3] = { -152.0, -920.0, -66.0 }
new const Float:DD_OPENER[3] = { -124.0, -880.0, -76.0 }
new const Float:DD_VICTIM[3] = { -111.0, -964.0, -76.0 }
// Far enough north that the leaf, finishing a swing to +90 once released, clears the bot.
new const Float:DD_PARK[3] = { -124.0, -820.0, -76.0 }
#define DD_TASK 77303
#define DD_HOLD_TASK 77304
#define DD_SAMPLES 32
#define DD_IN_ATTACK (1<<0)
// Reported, not acted on: a held player this close to the hinge may stand in the leaf's sweep.
#define DD_NEAR 160.0

new g_ddDoor, g_ddBot, g_ddBotUserid, g_ddLeft, Float:g_ddYaw
new bool:g_ddHolding, bool:g_ddWalking
// Facing south as he walks into the leaf is what makes the door swing away from him, to -90.
#define DD_OPEN_YAW -90.0
new HookChain:g_ddPin, Float:g_ddPinYaw
// The flag bits this drive set on each slot, so freeing it never clears someone else's.
new g_ddAdded[33], g_ddAddedUserid[33]

stock dd_find_door() {
	for (new e = get_maxplayers() + 1; e < 900; e++) {
		new ec[32]
		ec[0] = 0
		get_entvar(e, var_classname, ec, charsmax(ec))
		if (!equal(ec, "func_door_rotating"))
			continue
		new Float:o[3]
		get_entvar(e, var_origin, o)
		if (get_distance_f(o, DD_HINGE) < 2.0)
			return e
	}
	return 0
}

stock Float:dd_door_yaw() {
	new Float:a[3]
	get_entvar(g_ddDoor, var_angles, a)
	return a[1]
}

// fixangle stops the engine taking a bot's yaw from its usercmd, and nothing clears it for a
// bot because no client data is ever sent to one.
stock dd_face(id, Float:yaw) {
	new Float:a[3]
	a[1] = yaw
	set_entvar(id, var_angles, a)
	set_entvar(id, var_v_angle, a)
	set_entvar(id, var_fixangle, 1)
}

stock dd_put(id, const Float:at[3]) {
	new Float:o[3], Float:still[3]
	o[0] = at[0]
	o[1] = at[1]
	o[2] = at[2]
	dodx_set_user_origin(id, o)
	set_entvar(id, var_velocity, still)
}

// new_bot turns its bot toward the next waypoint before each move, so a yaw set once is gone a
// frame later. This hook runs inside that move, after the turn and before the door's pusher frame
// reads its activator's facing; fixangle keeps the engine from copying the move's angles back.
public dd_pin_facing(const entity, const client) {
	if (client != g_ddBot)
		return HC_CONTINUE
	dd_face(client, g_ddPinYaw)
	if (g_ddWalking) {
		new Float:avel[3]
		get_entvar(g_ddDoor, var_avelocity, avel)
		// Freeze him the moment the leaf moves, or his AI walks him after it into its sweep.
		// Origin and velocity are not written here: the move in progress copies its own back.
		if (avel[1] != 0.0 || floatabs(dd_door_yaw()) > 1.0) {
			g_ddWalking = false
			dd_set(client, FL_GODMODE | FL_FROZEN)
			log_amx("[DD] TOUCHED door_yaw=%.1f door_avel=%.1f", dd_door_yaw(), avel[1])
		}
	}
	return HC_CONTINUE
}

stock dd_pin_on(Float:yaw) {
	g_ddPinYaw = yaw
	if (g_ddPin)
		EnableHookChain(g_ddPin)
	else
		g_ddPin = RegisterHookChain(RH_SV_AllowPhysent, "dd_pin_facing")
	if (!g_ddPin)
		log_amx("[DD] PIN unavailable, the bot's AI keeps its facing")
}

stock dd_pin_off() {
	if (g_ddPin)
		DisableHookChain(g_ddPin)
}

stock bool:dd_bot_ok() {
	return g_ddBot > 0 && is_user_alive(g_ddBot) && get_user_userid(g_ddBot) == g_ddBotUserid
}

stock dd_track(id) {
	new userid = get_user_userid(id)
	if (g_ddAddedUserid[id] != userid) {
		g_ddAddedUserid[id] = userid
		g_ddAdded[id] = 0
	}
}

stock dd_set(id, bits) {
	dd_track(id)
	new flags = get_entvar(id, var_flags)
	g_ddAdded[id] |= bits & ~flags
	set_entvar(id, var_flags, flags | bits)
	// FL_FROZEN stops movement, not firing; FL_GODMODE is what keeps every shot harmless.
	set_entvar(id, var_button, get_entvar(id, var_button) & ~DD_IN_ATTACK)
	set_entvar(id, var_oldbuttons, get_entvar(id, var_oldbuttons) & ~DD_IN_ATTACK)
}

stock dd_clear(id, bits) {
	dd_track(id)
	new mine = g_ddAdded[id] & bits
	if (!mine)
		return
	set_entvar(id, var_flags, get_entvar(id, var_flags) & ~mine)
	g_ddAdded[id] &= ~mine
}

stock dd_count_near() {
	new players[32], num, near = 0
	get_players(players, num, "a")
	for (new i = 0; i < num; i++) {
		new Float:o[3]
		get_entvar(players[i], var_origin, o)
		if (players[i] != g_ddBot && get_distance_f(o, DD_HINGE) < DD_NEAR)
			near++
	}
	return near
}

// Re-applied every 0.1 s because a respawn resets entity flags.
public dd_hold() {
	new Float:still[3]
	new players[32], num
	get_players(players, num, "a")
	for (new i = 0; i < num; i++) {
		new id = players[i]
		if (id == g_ddBot && get_user_userid(id) == g_ddBotUserid) {
			if (g_ddWalking) {
				dd_set(id, FL_GODMODE)
				dd_clear(id, FL_FROZEN)
			} else {
				dd_set(id, FL_GODMODE | FL_FROZEN)
			}
			continue
		}
		set_entvar(id, var_velocity, still)
		dd_set(id, FL_GODMODE | FL_FROZEN)
	}
}

// Nothing else may kill the drive's bot, open the door or walk into the leaf's sweep.
stock bool:dd_hold_start() {
	if (!dd_bot_ok()) {
		new players[32], num
		get_players(players, num, "a")
		if (!num)
			return false
		g_ddBot = players[0]
		g_ddBotUserid = get_user_userid(g_ddBot)
	}
	g_ddWalking = false
	dd_hold()
	if (!g_ddHolding) {
		g_ddHolding = true
		set_task(0.1, "dd_hold", DD_HOLD_TASK, .flags="b")
	}
	return true
}

// Parked frozen: a drive bot left to roam between legs walks into the arc and blocks the next.
stock dd_release(const reason[]) {
	g_ddWalking = false
	dd_pin_off()
	if (is_user_connected(g_ddBot)) {
		set_entvar(g_ddBot, var_fixangle, 0)
		dd_put(g_ddBot, DD_PARK)
		dd_set(g_ddBot, FL_GODMODE | FL_FROZEN)
	}
	log_amx("[DD] %s", reason)
}

// RCON reply, so the harness can wait for the bot it added after the changelevel.
public cmd_door_live() {
	new players[32], num
	get_players(players, num, "a")
	server_print("[DD] LIVE n=%d", num)
	return PLUGIN_HANDLED
}

public cmd_door_hold() {
	if (!dd_hold_start()) {
		server_print("[DD] HOLD bot=0 held=0 near=0")
		return PLUGIN_HANDLED
	}
	new players[32], num
	get_players(players, num, "a")
	server_print("[DD] HOLD bot=%d held=%d near=%d", g_ddBotUserid, num - 1, dd_count_near())
	log_amx("[DD] HOLD bot=%d held=%d near=%d", g_ddBotUserid, num - 1, dd_count_near())
	return PLUGIN_HANDLED
}

public cmd_door_free() {
	remove_task(DD_HOLD_TASK)
	remove_task(DD_TASK)
	dd_pin_off()
	g_ddHolding = false
	g_ddWalking = false
	new players[32], num
	get_players(players, num)
	for (new i = 0; i < num; i++)
		dd_clear(players[i], FL_GODMODE | FL_FROZEN)
	server_print("[DD] FREE")
	return PLUGIN_HANDLED
}

// Closes the door through its own return: an open, resting door has its wait cut short, so
// the game swings it shut and relinks it. The harness polls this until it reads closed.
public cmd_door_close() {
	g_ddDoor = dd_find_door()
	if (!g_ddDoor) {
		server_print("[DD] DOOR state=missing door_yaw=0.0 door_avel=0.0 near=0")
		return PLUGIN_HANDLED
	}
	new Float:avel[3], st[12]
	get_entvar(g_ddDoor, var_avelocity, avel)
	new Float:yaw = dd_door_yaw()
	if (floatabs(yaw) <= 1.0 && avel[1] == 0.0) {
		copy(st, charsmax(st), "closed")
	} else if (avel[1] != 0.0) {
		copy(st, charsmax(st), "moving")
	} else {
		set_entvar(g_ddDoor, var_nextthink, Float:get_entvar(g_ddDoor, var_ltime) + 0.1)
		copy(st, charsmax(st), "prompted")
	}
	server_print("[DD] DOOR state=%s door_yaw=%.1f door_avel=%.1f near=%d",
		st, yaw, avel[1], dd_count_near())
	return PLUGIN_HANDLED
}

public cmd_door() {
	new arg[16]
	read_argv(1, arg, charsmax(arg))
	g_ddYaw = str_to_float(arg)
	remove_task(DD_TASK)

	g_ddDoor = dd_find_door()
	if (!g_ddDoor) {
		log_amx("[DD] ABORT door not found at the thunder2 hinge")
		return PLUGIN_HANDLED
	}
	if (!dd_hold_start()) {
		log_amx("[DD] ABORT need one live player")
		return PLUGIN_HANDLED
	}
	new Float:avel[3]
	get_entvar(g_ddDoor, var_avelocity, avel)
	if (floatabs(dd_door_yaw()) > 1.0 || avel[1] != 0.0) {
		log_amx("[DD] ABORT door not closed door_yaw=%.1f door_avel=%.1f", dd_door_yaw(), avel[1])
		return PLUGIN_HANDLED
	}

	log_amx("[DD] BEGIN userid=%d team=%d door=%d yaw=%.1f", g_ddBotUserid,
		get_user_team(g_ddBot), g_ddDoor, g_ddYaw)
	// Walk the bot into the closed leaf from the north, facing south: the touch opens it
	// away from him, to -90, and makes him the activator.
	g_ddWalking = true
	dd_clear(g_ddBot, FL_FROZEN)
	dd_put(g_ddBot, DD_OPENER)
	dd_face(g_ddBot, DD_OPEN_YAW)
	dd_pin_on(DD_OPEN_YAW)
	new Float:push[3]
	push[1] = -400.0
	set_entvar(g_ddBot, var_velocity, push)
	set_task(1.5, "dd_place", DD_TASK)
	return PLUGIN_HANDLED
}

public dd_place() {
	g_ddWalking = false
	if (!dd_bot_ok()) {
		dd_pin_off()
		log_amx("[DD] ABORT the bot died or left")
		return
	}
	new Float:yaw = dd_door_yaw()
	if (yaw > -85.0) {
		dd_release("ABORT door did not open to the south side")
		log_amx("[DD] door_yaw=%.1f", yaw)
		return
	}
	log_amx("[DD] OPENED door_yaw=%.1f", yaw)
	dd_put(g_ddBot, DD_VICTIM)
	dd_face(g_ddBot, g_ddYaw)
	g_ddPinYaw = g_ddYaw
	// Frozen in the leaf's arc: the door may still push him, his own AI may not walk him off.
	dd_set(g_ddBot, FL_GODMODE | FL_FROZEN)
	log_amx("[DD] PLACED yaw=%.1f", g_ddYaw)
	g_ddLeft = DD_SAMPLES
	set_task(0.5, "dd_sample", DD_TASK)
}

public dd_sample() {
	if (!dd_bot_ok()) {
		dd_pin_off()
		log_amx("[DD] ABORT the bot died or left")
		return
	}
	new Float:o[3], Float:a[3], Float:davel[3]
	get_entvar(g_ddBot, var_origin, o)
	get_entvar(g_ddBot, var_angles, a)
	get_entvar(g_ddDoor, var_avelocity, davel)
	log_amx("[DD] SAMPLE door_yaw=%.2f door_avel=%.1f bot=%.1f %.1f %.1f bot_yaw=%.1f",
		dd_door_yaw(), davel[1], o[0], o[1], o[2], a[1])
	if (--g_ddLeft > 0) {
		set_task(0.5, "dd_sample", DD_TASK)
		return
	}
	dd_release("END")
}
