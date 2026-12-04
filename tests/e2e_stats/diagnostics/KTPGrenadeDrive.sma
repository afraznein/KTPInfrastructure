/**
 * KTPGrenadeDrive -- throw a real bot grenade around KTPGrenadeLoadout's spawn window.
 *
 * Loadout sets an absolute grenade count a short delay after each spawn, and has
 * to subtract a throw made inside that delay. 1.0.13 counted detonations instead
 * (`dod_grenade_entity_tracked` comes from the Detonate TraceLine), and a test built
 * on the dodx dispatch natives would have encoded the same mistake. So every grenade
 * here is a real one: the bot draws it, the attack button is pressed and released,
 * the game DLL throws it, and the game's own Detonate path makes it explode.
 *
 * The only thing the drive changes about the grenade is WHEN it goes off: while it
 * is held, its nextthink is pushed forward every poll; releasing it sets dmgtime and
 * nextthink to now. That places the detonation exactly where each leg needs it.
 *
 *   ktp_gd_run a <configured>   thrown before death, detonates just after respawn:
 *                               the respawned count must be <configured>
 *   ktp_gd_run b <configured>   thrown inside a widened spawn window (test-mode
 *                               Loadout), detonates after the task: the count must
 *                               be <configured> minus the throws
 *
 * Every line is `[GD] ...`; grenade_loadout_scenario.py judges them together with
 * Loadout's own debug line. Diagnostic only, appended to plugins.ini by Lane B.
 */

#include <amxmodx>
#include <dodx>
#include <dodconst>
#include <reapi>

#define PLUGIN  "KTP Grenade Drive"
#define VERSION "0.1"
#define AUTHOR  "KTP"

#define GD_TASK          77410
#define GD_POLL          0.1
#define GD_IN_ATTACK     (1<<0)
#define GD_PRESS_POLLS   10
#define GD_THROW_POLLS   80
#define GD_SPAWN_POLLS   450
#define GD_RESULT_POLLS  20
#define GD_TEST_DELAY    4.0
#define GD_MAX_ENT       2048
#define GD_MAX_KNOWN     16

#define PH_IDLE          0
#define PH_THROW         1
#define PH_A_HOLD        2
#define PH_A_WAIT        3
#define PH_B_WAITSPAWN   4
#define PH_B_HOLD        5

new g_leg
new g_phase = PH_IDLE
new g_bot
new g_type
new g_configured
new g_polls
new g_presses
new g_ammoLast
new g_throws
new g_ent
new Float:g_spawnTime
new Float:g_resultAt
new g_known[GD_MAX_KNOWN]
new g_knownNum
new g_oldDebug
new g_lastSwitch = -1
new Float:g_oldDelay

public plugin_init() {
	register_plugin(PLUGIN, VERSION, AUTHOR)
	register_srvcmd("ktp_gd_run", "cmd_run")
}

public cmd_run() {
	if (g_phase != PH_IDLE) {
		log_amx("[GD] ABORT leg already running")
		return PLUGIN_HANDLED
	}
	new arg[8]
	read_argv(1, arg, charsmax(arg))
	g_leg = arg[0]
	read_argv(2, arg, charsmax(arg))
	g_configured = str_to_num(arg)
	if ((g_leg != 'a' && g_leg != 'b') || g_configured < 1) {
		log_amx("[GD] ABORT usage: ktp_gd_run <a|b> <configured>=1>")
		return PLUGIN_HANDLED
	}

	new delayPtr = get_cvar_pointer("ktp_grenade_loadout_test_delay")
	if (g_leg == 'b' && !delayPtr) {
		log_amx("[GD] ABORT leg=b Loadout is not a test-mode build (no ktp_grenade_loadout_test_delay)")
		return PLUGIN_HANDLED
	}

	g_bot = gd_pick_bot()
	if (!g_bot) {
		log_amx("[GD] ABORT leg=%c no live player holding a grenade", g_leg)
		return PLUGIN_HANDLED
	}
	g_type = gd_grenade_type(g_bot)
	g_throws = 0
	g_ent = 0
	g_polls = 0
	g_presses = 0

	g_oldDebug = get_cvar_num("ktp_grenade_loadout_debug")
	set_cvar_num("ktp_grenade_loadout_debug", 1)
	if (delayPtr) {
		g_oldDelay = get_pcvar_float(delayPtr)
		set_pcvar_float(delayPtr, g_leg == 'b' ? GD_TEST_DELAY : 0.5)
	}

	new name[32]
	get_user_name(g_bot, name, charsmax(name))
	log_amx("[GD] BEGIN leg=%c id=%d name=%s team=%d class=%d type=%d configured=%d ammo=%d window=%.2f",
		g_leg, g_bot, name, get_user_team(g_bot), dod_get_user_class(g_bot), g_type,
		g_configured, dodx_get_grenade_ammo(g_bot, g_type), g_leg == 'b' ? GD_TEST_DELAY : 0.5)

	if (g_leg == 'a') {
		gd_protect(g_bot, true, false)
		gd_begin_throw()
	} else {
		gd_protect(g_bot, false, false)
		dod_user_kill(g_bot)
		g_phase = PH_B_WAITSPAWN
	}
	set_task(GD_POLL, "gd_poll", GD_TASK, _, _, "b")
	return PLUGIN_HANDLED
}

public dod_client_spawn(id) {
	if (id != g_bot)
		return
	if (g_phase == PH_A_HOLD) {
		g_spawnTime = get_gametime()
		gd_protect(g_bot, true, true)
		log_amx("[GD] SPAWN leg=a id=%d", id)
		if (!gd_ent_alive()) {
			gd_abort("held grenade was removed before the respawn")
			return
		}
		// Detonate now, while Loadout still has this player queued.
		set_entvar(g_ent, var_dmgtime, g_spawnTime)
		set_entvar(g_ent, var_nextthink, g_spawnTime + 0.01)
		log_amx("[GD] RELEASED leg=a ent=%d", g_ent)
		g_resultAt = g_spawnTime + 2.0
		g_phase = PH_A_WAIT
	} else if (g_phase == PH_B_WAITSPAWN) {
		g_spawnTime = get_gametime()
		gd_protect(g_bot, true, false)
		log_amx("[GD] SPAWN leg=b id=%d", id)
		gd_begin_throw()
	}
}

public dod_grenade_entity_tracked(owner, entindex, serial, Float:pos[3], wpnid, Float:gametime) {
	if (g_phase == PH_IDLE || entindex != g_ent || !g_ent)
		return
	log_amx("[GD] TRACKED leg=%c ent=%d owner=%d wpn=%d since_spawn=%.3f",
		g_leg, entindex, owner, wpnid, g_spawnTime > 0.0 ? gametime - g_spawnTime : -1.0)
}

public gd_poll() {
	g_polls++
	if (g_phase != PH_B_WAITSPAWN && g_phase != PH_A_HOLD && !is_user_connected(g_bot)) {
		gd_abort("player left")
		return
	}

	switch (g_phase) {
		case PH_THROW: gd_poll_throw()
		case PH_A_HOLD: {
			if (!gd_ent_alive()) {
				gd_abort("held grenade went off or was removed before the respawn")
				return
			}
			gd_hold()
			if (g_polls > GD_SPAWN_POLLS)
				gd_abort("no respawn while the grenade was held")
		}
		case PH_A_WAIT: {
			if (get_gametime() >= g_resultAt)
				gd_finish()
		}
		case PH_B_WAITSPAWN: {
			if (g_polls > GD_SPAWN_POLLS)
				gd_abort("no respawn after the kill")
		}
		case PH_B_HOLD: {
			if (gd_ent_alive())
				gd_hold()
			gd_count_throws()
			if (get_gametime() >= g_resultAt) {
				if (gd_ent_alive()) {
					new Float:now = get_gametime()
					set_entvar(g_ent, var_dmgtime, now)
					set_entvar(g_ent, var_nextthink, now + 0.01)
					log_amx("[GD] RELEASED leg=b ent=%d", g_ent)
				}
				gd_finish()
			}
		}
	}
}

gd_begin_throw() {
	g_polls = 0
	g_presses = 0
	g_ammoLast = dodx_get_grenade_ammo(g_bot, g_type)
	g_knownNum = 0
	for (new e = get_maxplayers() + 1; e < GD_MAX_ENT && g_knownNum < GD_MAX_KNOWN; e++) {
		if (gd_is_own_grenade(e))
			g_known[g_knownNum++] = e
	}
	g_phase = PH_THROW
}

gd_poll_throw() {
	if (!is_user_alive(g_bot)) {
		gd_abort("thrower died before the throw")
		return
	}
	if (g_leg == 'b' && get_gametime() > g_spawnTime + GD_TEST_DELAY - 0.5) {
		gd_abort("no throw inside the widened window")
		return
	}
	if (g_polls > GD_THROW_POLLS) {
		gd_abort("bot never threw")
		return
	}

	new ammo = dodx_get_grenade_ammo(g_bot, g_type)
	if (ammo >= 0 && g_ammoLast >= 0 && ammo < g_ammoLast) {
		g_throws += g_ammoLast - ammo
		g_ent = gd_find_new_grenade()
		gd_release_button()
		log_amx("[GD] THROWN leg=%c id=%d ammo=%d->%d ent=%d", g_leg, g_bot, g_ammoLast, ammo, g_ent)
		g_ammoLast = ammo
		if (!g_ent) {
			gd_abort("ammo went down but no grenade entity of this owner appeared")
			return
		}
		gd_hold()
		if (g_leg == 'a') {
			gd_protect(g_bot, false, false)
			dod_user_kill(g_bot)
			g_polls = 0
			g_phase = PH_A_HOLD
		} else {
			// Frozen zeroes the bot's buttons, so it cannot throw again before the task.
			gd_protect(g_bot, true, true)
			g_resultAt = g_spawnTime + GD_TEST_DELAY + 1.0
			g_phase = PH_B_HOLD
		}
		return
	}
	if (ammo >= 0)
		g_ammoLast = ammo

	new held = get_user_weapon(g_bot)
	if (g_polls % 5 == 1) {
		new clip, bpammo
		log_amx("[GD] POLL leg=%c id=%d held=%d dodx_held=%d weapons=%d ammo=%d presses=%d button=%d flags=%d",
			g_leg, g_bot, held, dod_get_user_weapon(g_bot, clip, bpammo), get_entvar(g_bot, var_weapons),
			ammo, g_presses, get_entvar(g_bot, var_button), get_entvar(g_bot, var_flags))
	}
	if (held != DODW_HANDGRENADE && held != DODW_STICKGRENADE && held != DODW_MILLS_BOMB) {
		// Which server-side switch the DLL honours for a bot is not known yet, so rotate
		// through them and log which one lands.
		new cmd[24]
		gd_weapon_cmd(g_bot, cmd, charsmax(cmd))
		switch (g_polls % 4) {
			case 0: amxclient_cmd(g_bot, cmd)
			case 1: engclient_cmd(g_bot, cmd)
			case 2: amxclient_cmd(g_bot, "use", cmd)
			case 3: engclient_cmd(g_bot, "use", cmd)
		}
		g_lastSwitch = g_polls % 4
		return
	}
	if (g_presses == 0)
		log_amx("[GD] DRAWN leg=%c id=%d held=%d via=%d", g_leg, g_bot, held, g_lastSwitch)
	if (g_presses < GD_PRESS_POLLS) {
		g_presses++
		set_entvar(g_bot, var_oldbuttons, get_entvar(g_bot, var_oldbuttons) & ~GD_IN_ATTACK)
		set_entvar(g_bot, var_button, get_entvar(g_bot, var_button) | GD_IN_ATTACK)
	} else {
		gd_release_button()
		// Still holding after a long release: press again.
		if (g_presses++ > GD_PRESS_POLLS + 15)
			g_presses = 0
	}
}

gd_count_throws() {
	new ammo = dodx_get_grenade_ammo(g_bot, g_type)
	if (get_gametime() < g_spawnTime + GD_TEST_DELAY - 0.2 && ammo >= 0 && g_ammoLast >= 0 && ammo < g_ammoLast)
		g_throws += g_ammoLast - ammo
	if (ammo >= 0)
		g_ammoLast = ammo
}

gd_finish() {
	new ammo = dodx_get_grenade_ammo(g_bot, g_type)
	new expected = g_leg == 'a' ? g_configured : g_configured - g_throws
	if (expected < 0)
		expected = 0
	log_amx("[GD] RESULT leg=%c id=%d ammo=%d expected=%d throws=%d", g_leg, g_bot, ammo, expected, g_throws)
	gd_cleanup()
	log_amx("[GD] END leg=%c", g_leg)
}

gd_abort(const reason[]) {
	log_amx("[GD] ABORT leg=%c %s", g_leg, reason)
	gd_cleanup()
	log_amx("[GD] END leg=%c", g_leg)
}

gd_cleanup() {
	remove_task(GD_TASK)
	if (gd_ent_alive()) {
		new Float:now = get_gametime()
		set_entvar(g_ent, var_dmgtime, now)
		set_entvar(g_ent, var_nextthink, now + 0.01)
	}
	if (is_user_connected(g_bot)) {
		gd_release_button()
		gd_protect(g_bot, false, false)
	}
	set_cvar_num("ktp_grenade_loadout_debug", g_oldDebug)
	new delayPtr = get_cvar_pointer("ktp_grenade_loadout_test_delay")
	if (delayPtr)
		set_pcvar_float(delayPtr, g_oldDelay > 0.0 ? g_oldDelay : 0.5)
	g_phase = PH_IDLE
	g_spawnTime = 0.0
}

gd_hold() {
	set_entvar(g_ent, var_nextthink, get_gametime() + 1.0)
}

bool:gd_ent_alive() {
	return g_ent > 0 && gd_is_own_grenade(g_ent)
}

// Not is_entity(): it makes a CS vtable call and crashes the DoD server. FClassnameIs is
// bounds-checked, and a freed edict keeps its classname but has modelindex 0.
bool:gd_is_own_grenade(e) {
	if (!FClassnameIs(e, "grenade") && !FClassnameIs(e, "grenade2"))
		return false
	if (get_entvar(e, var_modelindex) == 0)
		return false
	return get_entvar(e, var_owner) == g_bot
}

gd_find_new_grenade() {
	for (new e = get_maxplayers() + 1; e < GD_MAX_ENT; e++) {
		if (!gd_is_own_grenade(e))
			continue
		new bool:seen = false
		for (new i = 0; i < g_knownNum; i++) {
			if (g_known[i] == e) {
				seen = true
				break
			}
		}
		if (!seen)
			return e
	}
	return 0
}

gd_release_button() {
	set_entvar(g_bot, var_button, get_entvar(g_bot, var_button) & ~GD_IN_ATTACK)
}

gd_protect(id, bool:god, bool:frozen) {
	new flags = get_entvar(id, var_flags) & ~(FL_GODMODE | FL_FROZEN)
	if (god)
		flags |= FL_GODMODE
	if (frozen) {
		flags |= FL_FROZEN
		new Float:stopped[3]
		set_entvar(id, var_velocity, stopped)
	}
	set_entvar(id, var_flags, flags)
}

gd_pick_bot() {
	new players[32], num
	get_players(players, num, "a")
	for (new i = 0; i < num; i++) {
		new id = players[i]
		new team = get_user_team(id)
		if (team != 1 && team != 2)
			continue
		if (dodx_get_grenade_ammo(id, gd_grenade_type(id)) >= 1)
			return id
	}
	return 0
}

gd_grenade_type(id) {
	if (get_user_team(id) == 2)
		return DODW_STICKGRENADE
	new class = dod_get_user_class(id)
	if (class >= 21 && class <= 25)
		return DODW_MILLS_BOMB
	return DODW_HANDGRENADE
}

gd_weapon_cmd(id, out[], len) {
	switch (gd_grenade_type(id)) {
		case DODW_STICKGRENADE: copy(out, len, "weapon_stickgrenade")
		case DODW_MILLS_BOMB: copy(out, len, "weapon_mills_bomb")
		default: copy(out, len, "weapon_handgrenade")
	}
}
