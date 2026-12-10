/**
 * KTPGrenadeDrive -- catch a real bot grenade around KTPGrenadeLoadout's spawn window.
 *
 * Loadout sets an absolute grenade count a short delay after each spawn, and has
 * to subtract a throw made inside that delay. 1.0.13 counted detonations instead
 * (`dod_grenade_entity_tracked` comes from the Detonate TraceLine), and a test built
 * on the dodx dispatch natives would have encoded the same mistake. So every grenade
 * here is a real one, thrown by a bot's own AI: no server-side weapon switch reaches a
 * new_bot bot (weapon_*, `use weapon_*`, amxclient_cmd and engclient_cmd were all
 * tried), so the drive waits for a throw rather than forcing one.
 *
 * The only thing the drive changes about a caught grenade is WHEN it goes off: while
 * held, its nextthink is pushed forward every poll; releasing it sets dmgtime and
 * nextthink to now, and the game's own Detonate path explodes it.
 *
 *   ktp_gd_run a <configured>   catch a throw, kill the thrower, hold the grenade
 *                               until he respawns, detonate it while he is queued:
 *                               his count must be <configured>
 *   ktp_gd_run b <configured>   widen the window (test-mode Loadout), catch a throw
 *                               made inside it, hold the grenade past the task: the
 *                               count must be <configured> minus the throws
 *   ktp_gd_run c 1              measure how soon after dod_client_spawn a count
 *                               written with dodx_set_grenade_ammo sticks: Loadout
 *                               off, kill one bot per offset (spawn frame, next
 *                               frame, 0.1 s, 0.5 s), write a count different from
 *                               the class default, read it back a second later
 *
 * Every line is `[GD] ...`; grenade_loadout_scenario.py judges them together with
 * Loadout's own debug line. Diagnostic only, appended to plugins.ini by Lane B.
 */

#include <amxmodx>
#include <dodx>
#include <dodconst>
#include <reapi>

#define PLUGIN  "KTP Grenade Drive"
#define VERSION "0.3"
#define AUTHOR  "KTP"

#define GD_TASK          77410
#define GD_POLL          0.1
#define GD_WATCH_A_POLLS 1200
#define GD_WATCH_B_POLLS 3600
#define GD_SPAWN_POLLS   450
#define GD_TEST_DELAY    10.0
#define GD_MAX_ENT       2048

#define PH_IDLE          0
#define PH_WATCH_A       1
#define PH_A_HOLD        2
#define PH_A_WAIT        3
#define PH_WATCH_B       4
#define PH_B_HOLD        5
#define PH_C_WAIT        6
#define PH_C_READ        7

#define GD_C_TASK        77411
#define GD_C_READ_AFTER  1.0
#define GD_C_FRAME       -1.0

// The spawn frame, the next frame, set_task's floor, and Loadout's shipped delay as the control.
new const Float:GD_C_OFFSETS[] = { 0.0, GD_C_FRAME, 0.1, 0.5 }

new g_leg
new g_phase = PH_IDLE
new g_bot
new g_type
new g_configured
new g_polls
new g_throws
new g_ent
new Float:g_spawnTime
new Float:g_resultAt
new Float:g_legStart
new Float:g_spawnAt[33]
new bool:g_seen[GD_MAX_ENT]
new g_oldDebug
new Float:g_oldDelay
new g_oldEnabled = 1
new g_cIdx
new g_cBefore
new g_cTarget
new bool:g_cWritten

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
	if ((g_leg != 'a' && g_leg != 'b' && g_leg != 'c') || g_configured < 1) {
		log_amx("[GD] ABORT usage: ktp_gd_run <a|b|c> <configured>=1>")
		return PLUGIN_HANDLED
	}

	new delayPtr = get_cvar_pointer("ktp_grenade_loadout_test_delay")
	if (g_leg == 'b' && !delayPtr) {
		log_amx("[GD] ABORT leg=b Loadout is not a test-mode build (no ktp_grenade_loadout_test_delay)")
		return PLUGIN_HANDLED
	}

	g_bot = 0
	g_ent = 0
	g_throws = 0
	g_polls = 0
	g_spawnTime = 0.0
	g_legStart = get_gametime()
	for (new i = 0; i <= 32; i++)
		g_spawnAt[i] = 0.0
	gd_scan_new()

	if (g_leg == 'c') {
		gd_c_begin()
		return PLUGIN_HANDLED
	}

	g_oldDebug = get_cvar_num("ktp_grenade_loadout_debug")
	set_cvar_num("ktp_grenade_loadout_debug", 1)
	if (delayPtr) {
		g_oldDelay = get_pcvar_float(delayPtr)
		set_pcvar_float(delayPtr, g_leg == 'b' ? GD_TEST_DELAY : 0.5)
	}

	log_amx("[GD] BEGIN leg=%c configured=%d window=%.2f", g_leg, g_configured,
		g_leg == 'b' ? GD_TEST_DELAY : 0.5)
	g_phase = g_leg == 'a' ? PH_WATCH_A : PH_WATCH_B
	set_task(GD_POLL, "gd_poll", GD_TASK, _, _, "b")
	return PLUGIN_HANDLED
}

public dod_client_spawn(id) {
	if (id < 1 || id > 32 || g_phase == PH_IDLE)
		return
	g_spawnAt[id] = get_gametime()
	if (id == g_bot && g_phase == PH_C_WAIT) {
		gd_c_spawned()
		return
	}
	if (id != g_bot || g_phase != PH_A_HOLD)
		return

	g_spawnTime = g_spawnAt[id]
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
}

public dod_grenade_entity_tracked(owner, entindex, serial, Float:pos[3], wpnid, Float:gametime) {
	if (g_phase == PH_IDLE || !g_ent || entindex != g_ent)
		return
	log_amx("[GD] TRACKED leg=%c ent=%d owner=%d wpn=%d since_spawn=%.3f",
		g_leg, entindex, owner, wpnid, g_spawnTime > 0.0 ? gametime - g_spawnTime : -1.0)
}

public gd_poll() {
	g_polls++
	switch (g_phase) {
		case PH_WATCH_A: {
			new e = gd_scan_new()
			if (e && gd_catch(e, false))
				return
			if (g_polls > GD_WATCH_A_POLLS)
				gd_abort("no bot threw a grenade while watched")
		}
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
		case PH_WATCH_B: {
			new e = gd_scan_new()
			if (e && gd_catch(e, true))
				return
			if (g_polls > GD_WATCH_B_POLLS)
				gd_abort("no bot threw inside the widened spawn window while watched")
		}
		case PH_C_WAIT: {
			if (!is_user_connected(g_bot)) {
				gd_abort("the sampled bot left")
				return
			}
			if (g_polls > GD_SPAWN_POLLS)
				gd_abort("no respawn for the next write sample")
		}
		case PH_C_READ: {
			if (g_cWritten && get_gametime() >= g_resultAt)
				gd_c_read()
			else if (g_polls > GD_SPAWN_POLLS)
				gd_abort("the write for this sample never ran")
		}
		case PH_B_HOLD: {
			if (!is_user_connected(g_bot)) {
				gd_abort("thrower left")
				return
			}
			if (gd_ent_alive())
				gd_hold()
			new e = gd_scan_new()
			if (e && get_entvar(e, var_owner) == g_bot && get_gametime() < g_spawnTime + GD_TEST_DELAY - 0.2)
				g_throws++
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

// Leg a takes any live thrower; leg b only one whose spawn window is still open.
bool:gd_catch(e, bool:inWindow) {
	new owner = get_entvar(e, var_owner)
	if (owner < 1 || owner > 32 || !is_user_alive(owner))
		return false
	new team = get_user_team(owner)
	if (team != 1 && team != 2)
		return false
	new Float:now = get_gametime()
	if (inWindow) {
		if (g_spawnAt[owner] <= g_legStart || now - g_spawnAt[owner] >= GD_TEST_DELAY - 0.5)
			return false
		g_spawnTime = g_spawnAt[owner]
	}

	g_bot = owner
	g_ent = e
	g_type = gd_grenade_type(owner)
	g_throws = 1
	gd_hold()
	new name[32]
	get_user_name(owner, name, charsmax(name))
	if (inWindow)
		log_amx("[GD] SPAWN leg=b id=%d", owner)
	log_amx("[GD] THROWN leg=%c id=%d name=%s team=%d class=%d ent=%d ammo=%d since_spawn=%.3f",
		g_leg, owner, name, team, dod_get_user_class(owner), e,
		dodx_get_grenade_ammo(owner, g_type), inWindow ? now - g_spawnTime : -1.0)

	g_polls = 0
	if (inWindow) {
		// Frozen zeroes the bot's buttons, so it cannot throw again before the task.
		gd_protect(owner, true, true)
		g_resultAt = g_spawnTime + GD_TEST_DELAY + 1.0
		g_phase = PH_B_HOLD
	} else {
		gd_protect(owner, false, false)
		dod_user_kill(owner)
		g_phase = PH_A_HOLD
	}
	return true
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

gd_c_begin() {
	g_oldEnabled = get_cvar_num("ktp_grenade_loadout")
	// Loadout off for the leg, so the drive's write is the only one after a spawn.
	set_cvar_num("ktp_grenade_loadout", 0)
	g_cIdx = 0
	for (new id = 1; id <= get_maxplayers(); id++) {
		new team = is_user_alive(id) ? get_user_team(id) : 0
		if (is_user_bot(id) && (team == 1 || team == 2)) {
			g_bot = id
			break
		}
	}
	log_amx("[GD] BEGIN leg=c samples=%d read_after=%.2f bot=%d", sizeof(GD_C_OFFSETS),
		GD_C_READ_AFTER, g_bot)
	set_task(GD_POLL, "gd_poll", GD_TASK, _, _, "b")
	if (!g_bot) {
		gd_abort("no live bot on a team to sample")
		return
	}
	gd_c_next()
}

gd_c_next() {
	g_polls = 0
	g_cWritten = false
	g_phase = PH_C_WAIT
	gd_protect(g_bot, false, false)
	dod_user_kill(g_bot)
}

gd_c_spawned() {
	g_spawnTime = g_spawnAt[g_bot]
	// God and frozen: a death or a throw before the read would change the count.
	gd_protect(g_bot, true, true)
	g_type = gd_grenade_type(g_bot)
	g_cBefore = dodx_get_grenade_ammo(g_bot, g_type)
	g_cTarget = g_cBefore == 1 ? 2 : 1
	g_polls = 0
	g_phase = PH_C_READ
	new Float:offset = GD_C_OFFSETS[g_cIdx]
	if (offset == 0.0)
		gd_c_write()
	else if (offset == GD_C_FRAME)
		RequestFrame("gd_c_frame")
	else
		set_task(offset, "gd_c_task", GD_C_TASK)
}

public gd_c_frame() {
	gd_c_write()
}

public gd_c_task() {
	gd_c_write()
}

gd_c_write() {
	if (g_phase != PH_C_READ || !is_user_alive(g_bot)) {
		gd_abort("the sampled bot died before the write")
		return
	}
	new ok = dodx_set_grenade_ammo(g_bot, g_type, g_cTarget)
	log_amx("[GD] WRITE leg=c sample=%d offset=%.2f since_spawn=%.3f before=%d target=%d ok=%d",
		g_cIdx, GD_C_OFFSETS[g_cIdx], get_gametime() - g_spawnTime, g_cBefore, g_cTarget, ok)
	g_resultAt = get_gametime() + GD_C_READ_AFTER
	g_cWritten = true
}

gd_c_read() {
	new ammo = dodx_get_grenade_ammo(g_bot, g_type)
	log_amx("[GD] SAMPLE leg=c sample=%d offset=%.2f since_spawn=%.3f before=%d target=%d ammo=%d stuck=%d",
		g_cIdx, GD_C_OFFSETS[g_cIdx], get_gametime() - g_spawnTime, g_cBefore, g_cTarget, ammo,
		ammo == g_cTarget)
	if (++g_cIdx < sizeof(GD_C_OFFSETS)) {
		gd_c_next()
		return
	}
	gd_cleanup()
	log_amx("[GD] END leg=c")
}

gd_cleanup() {
	remove_task(GD_TASK)
	remove_task(GD_C_TASK)
	if (g_leg == 'c') {
		set_cvar_num("ktp_grenade_loadout", g_oldEnabled)
		if (g_bot && is_user_connected(g_bot))
			gd_protect(g_bot, false, false)
		g_phase = PH_IDLE
		g_spawnTime = 0.0
		return
	}
	if (gd_ent_alive()) {
		new Float:now = get_gametime()
		set_entvar(g_ent, var_dmgtime, now)
		set_entvar(g_ent, var_nextthink, now + 0.01)
	}
	if (g_bot && is_user_connected(g_bot))
		gd_protect(g_bot, false, false)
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
	return g_ent > 0 && gd_is_live_grenade(g_ent) && get_entvar(g_ent, var_owner) == g_bot
}

// Not is_entity(): it makes a CS vtable call and crashes the DoD server. FClassnameIs is
// bounds-checked, and a freed edict keeps its classname but has modelindex 0.
bool:gd_is_live_grenade(e) {
	if (!FClassnameIs(e, "grenade") && !FClassnameIs(e, "grenade2"))
		return false
	return get_entvar(e, var_modelindex) != 0
}

// Marks every live grenade seen and returns the first one not seen before, or 0.
gd_scan_new() {
	new found = 0
	for (new e = get_maxplayers() + 1; e < GD_MAX_ENT; e++) {
		if (!gd_is_live_grenade(e)) {
			g_seen[e] = false
			continue
		}
		if (!g_seen[e]) {
			g_seen[e] = true
			if (!found)
				found = e
		}
	}
	return found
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

gd_grenade_type(id) {
	if (get_user_team(id) == 2)
		return DODW_STICKGRENADE
	new class = dod_get_user_class(id)
	if (class >= 21 && class <= 25)
		return DODW_MILLS_BOMB
	return DODW_HANDGRENADE
}
