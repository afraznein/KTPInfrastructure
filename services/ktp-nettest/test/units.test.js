'use strict';
const test = require('node:test');
const assert = require('node:assert');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { mint, verify } = require('../lib/ticket');
const { liveInText, makeBusy } = require('../lib/busy');
const { summarizeStall, summarizePing } = require('../client');

const S = 'test-secret';
const NOW = 1_800_000_000;
const tk = (o = {}) => mint(S, { jti: 'a', pid: 7, region: 'NY', exp: NOW + 300, ...o });

test('ticket: good ticket verifies', () => {
  const v = verify(S, tk(), { region: 'NY', now: NOW });
  assert.ok(v.ok);
  assert.strictEqual(v.t.pid, 7);
});

test('ticket: rejects missing, forged, expired, wrong region, no secret', () => {
  assert.strictEqual(verify(S, undefined, { region: 'NY', now: NOW }).why, 'missing ticket');
  assert.strictEqual(verify('other', tk(), { region: 'NY', now: NOW }).why, 'bad signature');
  const [body, sig] = tk().split('.');
  const forged = Buffer.from(JSON.stringify({ jti: 'a', pid: 8, region: 'NY', exp: NOW + 300 })).toString('base64url');
  assert.strictEqual(verify(S, `${forged}.${sig}`, { region: 'NY', now: NOW }).why, 'bad signature');
  assert.strictEqual(verify(S, `${body}.`, { region: 'NY', now: NOW }).why, 'bad signature');
  assert.strictEqual(verify(S, tk({ exp: NOW }), { region: 'NY', now: NOW }).why, 'expired ticket');
  assert.strictEqual(verify(S, tk(), { region: 'CHI', now: NOW }).why, 'ticket is for another region');
  assert.strictEqual(verify('', tk(), { region: 'NY', now: NOW }).ok, false);
});

test('ticket: one run per player per 10 minutes, same ticket reusable within its run', () => {
  const spent = new Map();
  assert.ok(verify(S, tk(), { region: 'NY', now: NOW, spent }).ok);
  assert.ok(verify(S, tk(), { region: 'NY', now: NOW + 60, spent }).ok, 'same ticket, later request in the run');
  const second = verify(S, tk({ jti: 'b' }), { region: 'NY', now: NOW + 120, spent });
  assert.strictEqual(second.status, 429);
  assert.ok(verify(S, tk({ jti: 'c', pid: 9 }), { region: 'NY', now: NOW + 120, spent }).ok, 'other player unaffected');
  assert.ok(verify(S, tk({ jti: 'd', exp: NOW + 900 }), { region: 'NY', now: NOW + 601, spent }).ok, 'after cooldown');
});

const L = (d, msg) => {
  const p = (n) => String(n).padStart(2, '0');
  return `L ${p(d.getMonth() + 1)}/${p(d.getDate())}/${d.getFullYear()} - ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}: ${msg}`;
};

test('busy: live from KTP_MATCH_START until KTP_MATCH_END or 2 h', () => {
  const t0 = new Date(2026, 9, 25, 20, 0, 0);
  const now = t0.getTime() / 1000;
  const start = L(t0, '"KTP_MATCH_START" (matchid "1.3-1-NY1")');
  const end = L(new Date(t0.getTime() + 1800e3), '"KTP_MATCH_END" (matchid "1.3-1-NY1")');
  assert.strictEqual(liveInText('', now), false);
  assert.strictEqual(liveInText(start, now + 60), true);
  assert.strictEqual(liveInText(`${start}\n${end}`, now + 1900), false);
  assert.strictEqual(liveInText(start, now + 2 * 3600 + 1), false, 'crashed match stops blocking');
  const restart = L(new Date(t0.getTime() + 2000e3), '"KTP_MATCH_START" (matchid "1.3-2-NY1")');
  assert.strictEqual(liveInText(`${start}\n${end}\n${restart}`, now + 2100), true, 'second match on same log');
});

test('busy: newest log per dir, unreadable or unconfigured counts as busy', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nettest-'));
  const t0 = new Date();
  fs.writeFileSync(path.join(dir, 'L1025000.log'), L(t0, '"KTP_MATCH_START"') + '\n');
  const old = path.join(dir, 'L1024000.log');
  fs.writeFileSync(old, '');
  fs.utimesSync(old, new Date(0), new Date(0));
  assert.strictEqual(makeBusy([dir])(), true);
  fs.appendFileSync(path.join(dir, 'L1025000.log'), L(t0, '"KTP_MATCH_END"') + '\n');
  assert.strictEqual(makeBusy([dir])(), false);
  assert.strictEqual(makeBusy([path.join(dir, 'nope')])(), true);
  assert.strictEqual(makeBusy([])(), true);
  fs.rmSync(dir, { recursive: true });
});

test('stall summary: loss, gaps over 250 ms, duplicates ignored', () => {
  const echoes = [];
  for (let i = 0; i < 100; i++) {
    if (i >= 40 && i < 80) continue;  // 400 ms hole
    echoes.push({ seq: i, rtt: 30 + (i % 2) * 4, at: i * 10 });
  }
  echoes.push({ seq: 5, rtt: 99, at: 999 });
  const s = summarizeStall(100, echoes, 1);
  assert.strictEqual(s.stall_loss_pct, 40);
  assert.strictEqual(s.stall_gaps_250, 1);
  assert.strictEqual(s.stall_worst_gap_ms, 410);
  assert.strictEqual(s.stall_rtt_ms, 32);
  assert.strictEqual(s.stall_jitter_ms, 4);
  assert.deepStrictEqual(summarizePing([]), { ping_ms: null, jitter_ms: null });
  assert.deepStrictEqual(summarizePing([20, 30, 20]), { ping_ms: 20, jitter_ms: 10 });
});

test('stall summary: a sender paused by timer throttling is not a line stall', () => {
  // The 60/60 shape: a 1 Hz clamped timer sends 100 packets per wake-up, and every echo arrives
  // within a few ms of being sent. The old meter counted each second between bursts as a stall.
  const sendAt = [], echoes = [];
  for (let s = 0; s < 60; s++) {
    for (let j = 0; j < 100; j++) {
      const seq = s * 100 + j, sent = 1000 * s + j * 0.01;
      sendAt.push(sent);
      echoes.push({ seq, rtt: 30, at: sent + 30 });
    }
  }
  const s = summarizeStall(6000, echoes, 60, sendAt);
  assert.strictEqual(s.stall_recv_gaps_250, 59, 'raw receive gaps: what the old meter reported');
  assert.strictEqual(s.stall_send_gaps_250, 59);
  assert.ok(s.stall_send_worst_gap_ms >= 999, String(s.stall_send_worst_gap_ms));
  assert.strictEqual(s.stall_gaps_250, 0);
  assert.ok(s.stall_worst_gap_ms < 5, String(s.stall_worst_gap_ms));
  assert.strictEqual(s.stall_loss_pct, 0);
});

test('stall summary: a hole while the sender kept pace is still a line stall', () => {
  const sendAt = [], echoes = [];
  for (let i = 0; i < 300; i++) {
    sendAt.push(i * 10);
    if (i >= 100 && i < 160) continue;  // 600 ms of echoes lost while sending stayed at 100/s
    echoes.push({ seq: i, rtt: 30, at: i * 10 + 30 });
  }
  const s = summarizeStall(300, echoes, 3, sendAt);
  assert.strictEqual(s.stall_send_gaps_250, 0);
  assert.strictEqual(s.stall_gaps_250, 1);
  assert.strictEqual(s.stall_recv_gaps_250, 1);
  assert.strictEqual(s.stall_worst_gap_ms, 600);
  assert.strictEqual(s.stall_loss_pct, 20);
});

test('busy: first half START in previous log keeps the box busy through the map change', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nettest-'));
  const t0 = new Date();
  const h1 = path.join(dir, 'L1025000.log');
  fs.writeFileSync(h1, L(t0, '"KTP_MATCH_START"') + '\n');
  fs.utimesSync(h1, new Date(Date.now() - 60e3), new Date(Date.now() - 60e3));
  fs.writeFileSync(path.join(dir, 'L1025001.log'), L(t0, 'Loading map "dod_anzio"') + '\n');
  assert.strictEqual(makeBusy([dir])(), true);
  fs.rmSync(dir, { recursive: true });
});

test('busy: a tail truncated past its START cannot report not-live', () => {
  const t0 = new Date(2026, 9, 25, 20, 0, 0);
  const now = t0.getTime() / 1000;
  const start = L(t0, '"KTP_MATCH_START" (matchid "1.3-1-NY1")');
  const end = L(new Date(t0.getTime() + 1800e3), '"KTP_MATCH_END" (matchid "1.3-1-NY1")');
  // What the window actually held mid-half once the log outgrew it: the START scrolled out.
  const midHalf = L(t0, 'World triggered "Round_Win"');

  assert.strictEqual(liveInText(midHalf, now + 60, true), true, 'truncated, no START: cannot tell');
  // The control that makes the line above a test and not a constant. 92% of this fleet's logs
  // carry no START at all, so a marker-free COMPLETE read has to stay not-busy -- otherwise the
  // node reports busy on an idle host and never serves a test.
  assert.strictEqual(liveInText(midHalf, now + 60, false), false, 'complete, no START: idle');
  // A truncated read is not trustworthy even when what it did see looks finished: the START it
  // missed could be anywhere in the part it never read.
  assert.strictEqual(liveInText(`${start}\n${end}`, now + 1900, true), true);
  assert.strictEqual(liveInText(`${start}\n${end}`, now + 1900, false), false);
});

test('busy: an idle host whose newest logs carry no marker is not busy', () => {
  // Measured 2026-10-28 on newyork 27015: 2998 of 3261 logs contain no KTP_MATCH_START, and the
  // two newest had none. Treating that as busy would make the node permanently unavailable.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nettest-'));
  const t0 = new Date();
  fs.writeFileSync(path.join(dir, 'L1028069.log'), L(t0, 'Loading map "dod_donner"') + '\n');
  fs.writeFileSync(path.join(dir, 'L1028070.log'), L(t0, 'Started map "dod_donner"') + '\n');
  assert.strictEqual(makeBusy([dir])(), false);
  fs.rmSync(dir, { recursive: true });
});

test('busy: a half whose log outgrew the window still blocks', () => {
  // The bug as it occurred: a START at the top of a half, then more log than the window holds
  // and no END yet. This is the only case here that exercises the real file read, so it is the
  // one that would have caught the 2 MB window.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nettest-'));
  const t0 = new Date();
  const f = path.join(dir, 'L1028100.log');
  fs.writeFileSync(f, L(t0, '"KTP_MATCH_START"') + '\n');
  const filler = (L(t0, 'World triggered "Round_Win"') + '\n').repeat(4096);
  for (let i = 0; i < 110; i++) fs.appendFileSync(f, filler);
  assert.ok(fs.statSync(f).size > 16 * 1024 * 1024, 'fixture must exceed the window to mean anything');
  assert.strictEqual(makeBusy([dir])(), true);
  fs.rmSync(dir, { recursive: true });
});

test('frame page escapes the configured origin', () => {
  const { framePage } = require('../server');
  const html = framePage('https://a.example"><script>x</script>');
  assert.ok(!html.includes('"><script>x'), html);
  assert.ok(html.includes('&#34;&#62;&#60;script&#62;'), html);
});

// frame.js against a fake window: only the site's own parent window may start a run.
function loadFrame(runTest) {
  const vm = require('node:vm');
  const sent = [], listeners = [];
  // JSON round trip: objects built inside the vm context have that realm's prototypes.
  const parent = { postMessage: (msg, origin) => sent.push({ msg: JSON.parse(JSON.stringify(msg)), origin }) };
  class Busy extends Error {}
  const window = {
    parent,
    addEventListener: (ev, fn) => ev === 'message' && listeners.push(fn),
    KtpNettest: { runTest, Busy, VERSION: 'v-test' },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', 'frame.js'), 'utf8'), {
    window,
    location: { origin: 'https://ny.node.test' },
    document: { querySelector: () => ({ content: 'https://ktpleague.gg' }) },
  });
  const post = (data, { origin = 'https://ktpleague.gg', source = parent } = {}) =>
    Promise.all(listeners.map((fn) => fn({ data, origin, source })));
  return { sent, post, Busy };
}

test('frame: announces ready, runs only for the site parent, reports result and busy', async () => {
  const calls = [];
  const f = loadFrame(async (o) => { calls.push(o); o.onProgress({ phase: 'stall', done: 0.5 }); return { busy_skipped: false }; });
  assert.deepStrictEqual(f.sent[0], { msg: { type: 'ktp-nettest:ready', version: 'v-test' }, origin: 'https://ktpleague.gg' });

  await f.post({ type: 'ktp-nettest:run', ticket: 't1' }, { origin: 'https://evil.test' });
  await f.post({ type: 'ktp-nettest:run', ticket: 't1' }, { source: {} });
  await f.post({ type: 'ktp-nettest:run', ticket: 7 });
  assert.strictEqual(calls.length, 0, 'wrong origin, wrong source and a non-string ticket start nothing');

  await f.post({ type: 'ktp-nettest:run', ticket: 't1' });
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].base, 'https://ny.node.test');
  assert.strictEqual(calls[0].ticket, 't1');
  assert.ok(f.sent.every((s) => s.origin === 'https://ktpleague.gg'), 'every reply targets the site origin only');
  assert.deepStrictEqual(f.sent.slice(1).map((s) => s.msg.type), ['ktp-nettest:progress', 'ktp-nettest:result']);

  const b = loadFrame(async () => { throw new b.Busy('match in progress'); });
  await b.post({ type: 'ktp-nettest:run', ticket: 't2' });
  assert.deepStrictEqual(b.sent.at(-1).msg, { type: 'ktp-nettest:error', busy: true, message: 'match in progress' });
});

test('startup: refuses a missing secret, the shipped example placeholder, and a short secret', () => {
  const { startupProblem, config } = require('../server');
  const env = fs.readFileSync(path.join(__dirname, '..', 'deploy', 'nettest.env.example'), 'utf8');
  const shipped = /^KTP_NETTEST_TICKET_SECRET=(.*)$/m.exec(env);
  assert.ok(shipped && shipped[1], 'the example must carry a secret line for this test to mean anything');
  assert.match(startupProblem({ region: 'NY', secret: shipped[1] }), /placeholder/);
  assert.match(startupProblem({ region: 'NY', secret: '' }), /required/);
  assert.match(startupProblem({ region: '', secret: 'a'.repeat(64) }), /required/);
  assert.match(startupProblem({ region: 'NY', secret: 'a'.repeat(31) }), /shorter than 32/);
  assert.strictEqual(startupProblem({ ...config({}), region: 'NY', secret: crypto.randomBytes(32).toString('hex') }), null, 'a generated secret starts');
});

test('startup: refuses a limit that is not a positive integer', () => {
  const { startupProblem, config } = require('../server');
  const ok = { region: 'NY', secret: crypto.randomBytes(32).toString('hex') };
  assert.strictEqual(startupProblem({ ...config({}), ...ok }), null);
  assert.match(startupProblem({ ...config({ KTP_NETTEST_MAX_STALLS: 'four' }), ...ok }), /KTP_NETTEST_MAX_STALLS/);
  assert.match(startupProblem({ ...config({ KTP_NETTEST_MAX_TRANSFERS: '0' }), ...ok }), /KTP_NETTEST_MAX_TRANSFERS/);
  assert.match(startupProblem({ ...config({ KTP_NETTEST_MAX_TRANSFERS: '1.5' }), ...ok }), /KTP_NETTEST_MAX_TRANSFERS/);
});

test('ticket: refuses an expiry further ahead than one run needs', () => {
  const { MAX_TTL_S } = require('../lib/ticket');
  assert.ok(verify(S, tk({ exp: NOW + MAX_TTL_S }), { region: 'NY', now: NOW }).ok);
  assert.strictEqual(verify(S, tk({ exp: NOW + MAX_TTL_S + 1 }), { region: 'NY', now: NOW }).why, 'ticket expiry too far ahead');
  assert.strictEqual(verify(S, tk({ exp: NOW + 86400 * 365 }), { region: 'NY', now: NOW }).why, 'ticket expiry too far ahead');
});

test('busy: only server-origin marker lines count, never chat or names', () => {
  const t0 = new Date(2026, 9, 25, 20, 0, 0);
  const now = t0.getTime() / 1000 + 60;
  // The shape KTPMatchHandler logs on the fleet: the marker is unquoted.
  const start = L(t0, 'KTP_MATCH_START (matchid "1.3-1-NY1") (map "dod_anzio") (half "1st half")');
  const end = L(t0, 'KTP_MATCH_END (matchid "1.3-1-NY1")');
  assert.strictEqual(liveInText(start, now), true, 'unquoted server line starts a match');
  assert.strictEqual(liveInText(`${start}
${end}`, now), false, 'unquoted server line ends it');
  assert.strictEqual(liveInText(`${start}
${end}`, now), false, 'CRLF log lines still match');
  const chatEnd = L(t0, '"Someone<3><STEAM_0:0:1><Allies>" say "KTP_MATCH_END"');
  const teamChatEnd = L(t0, '"Someone<3><STEAM_0:0:1><Axis>" say_team "KTP_MATCH_END (matchid x)"');
  const nameEnd = L(t0, '"KTP_MATCH_END<4><STEAM_0:0:2><>" connected, address "x"');
  for (const fake of [chatEnd, teamChatEnd, nameEnd]) {
    assert.strictEqual(liveInText(`${start}
${fake}`, now), true, `stays live past: ${fake}`);
  }
  const chatStart = L(t0, '"Someone<3><STEAM_0:0:1><Allies>" say "KTP_MATCH_START"');
  assert.strictEqual(liveInText(chatStart, now), false, 'chat cannot block the region');
  assert.strictEqual(liveInText(L(t0, 'KTP_MATCH_STARTED'), now), false, 'a longer token is not the marker');
});

test('deploy kit: install.sh never enables or starts the service; the env example binds loopback', () => {
  const deploy = path.join(__dirname, '..', 'deploy');
  const sh = fs.readFileSync(path.join(deploy, 'install.sh'), 'utf8')
    .split('\n').filter((l) => !/^\s*#/.test(l)).join('\n');
  assert.match(sh, /systemctl daemon-reload/, 'positive control: the scan sees systemctl calls');
  assert.doesNotMatch(sh, /systemctl\s+(--now\s+)?(enable|start|restart|reload-or-restart|try-restart)\b/);
  const env = fs.readFileSync(path.join(deploy, 'nettest.env.example'), 'utf8');
  assert.match(env, /^KTP_NETTEST_BIND=127\.0\.0\.1$/m);
  const unit = fs.readFileSync(path.join(deploy, 'ktp-nettest.service'), 'utf8');
  assert.match(unit, /^ProtectHome=tmpfs$/m);
  // werift's host-candidate gathering needs getifaddrs, which is a netlink socket.
  const families = unit.match(/^RestrictAddressFamilies=(.*)$/m);
  assert.ok(families, 'unit restricts address families');
  assert.ok(families[1].split(/\s+/).includes('AF_NETLINK'), families[1]);
});

test('offer filter: drops .local candidates and end-of-candidates, keeps every other line', () => {
  const { dropMdnsCandidates } = require('../server');
  const host = 'a=candidate:2 1 udp 2113937151 192.0.2.7 51235 typ host';
  const sdp = ['v=0', 'a=candidate:1 1 udp 2113937151 3f1c-9a.local 51234 typ host', host,
    'a=end-of-candidates', 'a=ice-ufrag:ab', ''].join('\r\n');
  assert.strictEqual(dropMdnsCandidates(sdp), ['v=0', host, 'a=ice-ufrag:ab', ''].join('\r\n'));
  const plain = ['v=0', host, 'a=end-of-candidates', ''].join('\r\n');
  assert.strictEqual(dropMdnsCandidates(plain), plain, 'an offer with no .local candidate is untouched');
});
