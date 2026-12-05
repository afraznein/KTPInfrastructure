'use strict';
// Real server, real werift answer, client.js driving it with werift standing in for the browser.
const test = require('node:test');
const assert = require('node:assert');
const werift = require('werift');
const { createServer } = require('../server');
const { mint } = require('../lib/ticket');
const { runTest } = require('../client');

// Browser-shaped facade over werift: ArrayBuffer in and out, on* properties.
class BrowserPC {
  constructor() { this.pc = new werift.RTCPeerConnection(); }
  createDataChannel(label, opts) {
    const dc = this.pc.createDataChannel(label, opts);
    const face = {
      get readyState() { return dc.readyState; },
      onopen: null, onmessage: null,
      send: (b) => dc.send(Buffer.from(b)),
      close: () => dc.close(),
    };
    dc.stateChanged.subscribe((s) => { if (s === 'open' && face.onopen) face.onopen(); });
    dc.onMessage.subscribe((m) => {
      if (face.onmessage) face.onmessage({ data: m.buffer.slice(m.byteOffset, m.byteOffset + m.byteLength) });
    });
    return face;
  }
  get iceGatheringState() { return this.pc.iceGatheringState; }
  get localDescription() { return this.pc.localDescription; }
  addEventListener(ev, fn) { if (ev === 'icegatheringstatechange') this.pc.iceGatheringStateChange.subscribe(fn); }
  createOffer() { return this.pc.createOffer(); }
  setLocalDescription(d) { return this.pc.setLocalDescription(d); }
  setRemoteDescription(d) { return this.pc.setRemoteDescription(d); }
  close() { this.pc.close(); }
}

async function withServer(opts, fn) {
  const cfg = { region: 'NY', secret: 's', origin: 'https://ktpleague.gg', maxStalls: 4, maxTransfers: 2 };
  const srv = createServer(cfg, opts);
  await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
  try { return await fn(`http://127.0.0.1:${srv.address().port}`); } finally { srv.close(); srv.closeAllConnections(); }
}
const ticket = (pid = 1, jti = 'x') => mint('s', { jti, pid, region: 'NY', exp: Date.now() / 1000 + 300 });

test('full run: stall, ping, bandwidth', { timeout: 60000 }, () => withServer({ isBusy: () => false }, async (base) => {
  const phases = new Set();
  const r = await runTest({ base, ticket: ticket(), stallSeconds: 2, mb: 2, RTCPeerConnection: BrowserPC, fetch, onProgress: (p) => phases.add(p.phase) });
  assert.strictEqual(r.stall_sent, 200);
  assert.ok(r.stall_loss_pct < 5, `loopback loss ${r.stall_loss_pct}%`);
  assert.strictEqual(r.stall_gaps_250, 0);
  assert.ok(r.ping_ms !== null && r.down_mbps > 0 && r.up_mbps > 0, JSON.stringify(r));
  assert.strictEqual(r.busy_skipped, false);
  assert.deepStrictEqual([...phases], ['stall', 'ping', 'download', 'upload', 'done']);
}));

// Chrome's 1 Hz wake-up alignment for page timers in a hidden tab or a display:none cross-origin
// frame, which is how the site embeds /frame.
const alignedOneHzClock = (onTick) => {
  let t = null, live = true;
  const loop = () => { if (!live) return; onTick(); t = setTimeout(loop, 1000 - (Date.now() % 1000)); };
  t = setTimeout(loop, 1000 - (Date.now() % 1000));
  return () => { live = false; clearTimeout(t); };
};

test('stall: a 1 Hz throttled sender is reported as the browser pausing, not as line stalls', { timeout: 60000 }, () => withServer({ isBusy: () => false }, async (base) => {
  const r = await runTest({ base, ticket: ticket(5, 'th'), stallSeconds: 4, mb: 1, RTCPeerConnection: BrowserPC, fetch, clock: alignedOneHzClock });
  assert.strictEqual(r.stall_sent, 400);
  assert.ok(r.stall_send_gaps_250 >= 3, `send gaps ${r.stall_send_gaps_250}`);
  assert.ok(r.stall_recv_gaps_250 >= 3, `the old meter's count: ${r.stall_recv_gaps_250}`);
  assert.strictEqual(r.stall_gaps_250, 0, JSON.stringify(r));
  assert.strictEqual(r.client_version, 'ktp-nettest-client/2');
}));

test('stall: echoes lost while the sender kept pace still count as a line stall', { timeout: 60000 }, () => withServer({ isBusy: () => false }, async (base) => {
  let t0 = 0;
  class LossyPC extends BrowserPC {
    createDataChannel(label, opts) {
      const face = super.createDataChannel(label, opts);
      let inner = null;
      Object.defineProperty(face, 'onmessage', {
        get: () => inner,
        set: (fn) => {
          inner = (ev) => {
            if (!t0) t0 = Date.now();
            const dt = Date.now() - t0;
            if (dt > 800 && dt < 1500) return;  // 700 ms outage on the line
            fn(ev);
          };
        },
      });
      return face;
    }
  }
  const r = await runTest({ base, ticket: ticket(6, 'ls'), stallSeconds: 3, mb: 1, RTCPeerConnection: LossyPC, fetch });
  assert.strictEqual(r.stall_send_gaps_250, 0, JSON.stringify(r));
  assert.strictEqual(r.stall_gaps_250, 1, JSON.stringify(r));
  assert.ok(r.stall_worst_gap_ms >= 600, String(r.stall_worst_gap_ms));
}));

test('tick.js: the stall pacing worker is served', () => withServer({ isBusy: () => false }, async (base) => {
  const r = await fetch(`${base}/tick.js`);
  assert.strictEqual(r.status, 200);
  assert.match(r.headers.get('content-type'), /^text\/javascript/);
  assert.match(await r.text(), /setInterval\(\(\) => postMessage\(0\), 10\)/);
}));

test('stall: one ticket may open two stall sessions, then 429, and other tickets still get a slot', () => withServer({ isBusy: () => false }, async (base) => {
  const offer = (t) => fetch(`${base}/stall/offer?t=${t}`, { method: 'POST', body: 'not an sdp' });
  const t = ticket(7, 'st');
  assert.strictEqual((await offer(t)).status, 400);
  assert.strictEqual((await offer(t)).status, 400);
  const third = await offer(t);
  assert.strictEqual(third.status, 429);
  assert.deepStrictEqual(await third.json(), { error: 'this ticket has run its stall tests' });
  assert.strictEqual((await offer(ticket(8, 'su'))).status, 400, 'another ticket is not refused');
}));

let busy = false;
test('gates: no ticket 401, busy 409, second run inside 10 min 429, busy route open', () => withServer({ isBusy: () => busy }, async (base) => {
  assert.strictEqual((await fetch(`${base}/ping`)).status, 401);
  assert.strictEqual((await fetch(`${base}/ping?t=${ticket(2, 'a')}`)).status, 204);
  assert.strictEqual((await fetch(`${base}/ping?t=${ticket(2, 'b')}`)).status, 429);
  busy = true;
  assert.strictEqual((await fetch(`${base}/ping?t=${ticket(3, 'c')}`)).status, 409);
  const b = await fetch(`${base}/busy`);
  busy = false;
  assert.strictEqual((await fetch(`${base}/ping?t=${ticket(3, 'd')}`)).status, 204, 'busy refusal did not spend the slot');
  busy = true;
  assert.strictEqual(b.headers.get('access-control-allow-origin'), 'https://ktpleague.gg');
  assert.deepStrictEqual(await b.json(), { region: 'NY', busy: true });
  assert.strictEqual((await fetch(`${base}/client.js`)).status, 200);
  assert.strictEqual((await fetch(`${base}/up?t=${ticket(3, 'c')}`, { method: 'GET' })).status, 404);
}));

test('region turning busy after the stall test skips the rest, keeps the stall result', { timeout: 60000 }, () => {
  let calls = 0;
  // Busy from the first non-stall request onward.
  return withServer({ isBusy: () => calls++ > 0 }, async (base) => {
    const r = await runTest({ base, ticket: ticket(4), stallSeconds: 1, mb: 1, RTCPeerConnection: BrowserPC, fetch });
    assert.strictEqual(r.busy_skipped, true);
    assert.strictEqual(r.stall_sent, 100);
    assert.strictEqual(r.down_mbps, undefined);
  });
});

test('frame: served for the site to embed, names the site as its only parent and embedder', () => withServer({ isBusy: () => false }, async (base) => {
  const r = await fetch(`${base}/frame`);
  assert.strictEqual(r.status, 200);
  assert.match(r.headers.get('content-type'), /^text\/html/);
  const csp = r.headers.get('content-security-policy');
  assert.match(csp, /frame-ancestors https:\/\/ktpleague\.gg$/);
  assert.match(csp, /script-src 'self'/);
  const html = await r.text();
  assert.match(html, /<meta name="ktp-parent-origin" content="https:\/\/ktpleague\.gg">/);
  assert.match(html, /<script src="\/client\.js"><\/script><script src="\/frame\.js"><\/script>/);
  const js = await fetch(`${base}/frame.js`);
  assert.strictEqual(js.status, 200);
  assert.match(await js.text(), /e\.origin !== parentOrigin/);
}));

const http = require('node:http');
const rawRequest = (base, opts) => new Promise((ok, no) => {
  const u = new URL(base);
  const req = http.request({ host: u.hostname, port: u.port, ...opts }, (res) => { res.resume(); res.on('end', () => ok(res.statusCode)); });
  req.on('error', no);
  req.end();
});

test('bad requests: an unparseable URL and an aborted upload do not take the node down', () => withServer({ isBusy: () => false }, async (base) => {
  const rejections = [];
  const onRejection = (e) => rejections.push(e);
  process.on('unhandledRejection', onRejection);
  try {
    assert.strictEqual(await rawRequest(base, { path: '//' }), 400);
    assert.strictEqual(await rawRequest(base, { path: '//[' }), 400);

    const u = new URL(base);
    await new Promise((ok) => {
      const req = http.request({ host: u.hostname, port: u.port, method: 'POST', path: `/up?t=${encodeURIComponent(ticket())}` });
      req.on('error', () => ok());
      req.write(Buffer.alloc(256 * 1024));
      setTimeout(() => { req.destroy(); ok(); }, 100);
    });
    await new Promise((ok) => setTimeout(ok, 200));

    const busy = await fetch(`${base}/busy`);
    assert.strictEqual(busy.status, 200, 'node still answers');
    assert.deepStrictEqual(rejections, []);
  } finally { process.off('unhandledRejection', onRejection); }
}));

test('ticket budget: one ticket cannot repeat full transfers at will', () => withServer({ isBusy: () => false }, async (base) => {
  const { TICKET_BUDGET } = require('../server');
  const t = encodeURIComponent(ticket(5, 'budget'));
  const runs = Math.ceil(TICKET_BUDGET / (25 * 1024 * 1024));
  for (let i = 0; i < runs; i++) {
    const r = await fetch(`${base}/down?mb=25&t=${t}`);
    assert.strictEqual(r.status, 200);
    await r.arrayBuffer();
  }
  const refused = await fetch(`${base}/down?mb=25&t=${t}`);
  assert.strictEqual(refused.status, 429);
  const up = await fetch(`${base}/up?t=${t}`, { method: 'POST', body: new Uint8Array(1024) });
  assert.strictEqual(up.status, 429);
  const other = await fetch(`${base}/down?mb=1&t=${encodeURIComponent(ticket(6, 'fresh'))}`);
  assert.strictEqual(other.status, 200, 'another ticket is unaffected');
  await other.arrayBuffer();
}));
