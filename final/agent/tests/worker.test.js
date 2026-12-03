import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import test from 'node:test';
import worker from '../src/index.js';
import { buildPoppy } from '../src/poppy.js';
import { TOOLS } from '../src/mcp.js';
import {
  RULES, decideAllocation, getCurrentAllocation, getHistory, getReturnToDate, getSignal, validateBacktest, validateState,
} from '../src/portfolio.js';
import { isTradingDay, tradeDateForSignal } from '../src/calendar.js';

const state = JSON.parse(readFileSync(new URL('../stub/state.json', import.meta.url)));
const envWith = (doc = state, backtest = null) => ({ NOISE_BUCKET: { async get(key) {
  assert.ok(['state.json', 'backtest.json'].includes(key), `unexpected key ${key}`);
  const d = key === 'state.json' ? doc : backtest;
  return d === null ? null : { async json() { return structuredClone(d); } };
} } });

const MCP_HEADERS = {
  'content-type': 'application/json',
  accept: 'application/json, text/event-stream',
  'mcp-protocol-version': '2025-06-18',
};
async function rpc(body, { headers = {}, env = envWith(), base = 'https://agent.example.com' } = {}) {
  const response = await worker.fetch(new Request(`${base}/mcp`, {
    method: 'POST', headers: { ...MCP_HEADERS, ...headers }, body: JSON.stringify(body),
  }), env);
  return { response, body: response.status === 200 ? await response.json() : await response.text() };
}
const call = (name, args = {}, opts) =>
  rpc({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name, arguments: args } }, opts);

// ---------- stub data ----------

test('stub state follows the PLAN.md schema and is labelled synthetic', () => {
  assert.doesNotThrow(() => validateState(state));
  assert.match(state.note, /SYNTHETIC/);
  assert.equal(state.inception.date, '2026-01-02');
  assert.equal(state.inception.capital, 1_000_000);
  assert.equal(state.nav[0].date, '2026-01-02');
  assert.equal(state.nav.at(-1).date, '2026-11-30');
  assert.equal(state.data_date, '2026-11-30');
  assert.deepEqual(state.nav[0], { date: '2026-01-02', portfolio: 1e6, market: 1e6, rf: 1e6 });
  assert.ok(state.nav.every(r => isTradingDay(r.date)), 'nav has only NYSE trading days');
  assert.ok(state.trades.length >= 2);
  for (const t of state.trades) {
    // Every trade is on the trade date for a Wednesday signal, and the weights chain.
    const sig = state.signal_history.filter(s => s.date < t.date).at(-1);
    assert.equal(tradeDateForSignal(sig.date), t.date);
    assert.equal(t.to_w, sig.z > state.signal.threshold ? 0 : 1);
  }
  assert.equal(state.trades.at(-1).to_w, state.w_market);
  assert.ok(!isTradingDay('2026-11-26') && state.last_rebalance === '2026-11-27', 'Thanksgiving trade moves to Friday');
});

// ---------- tools on the stub ----------

test('get_signal returns the latest signal with a plain-English reading', () => {
  const out = getSignal(state);
  assert.equal(out.as_of, '2026-12-01');
  assert.equal(out.data_date, '2026-11-30');
  assert.equal(out.signal_date, '2026-11-30');
  assert.equal(out.noise_bp, state.signal.noise_bp);
  assert.equal(out.z, state.signal.z);
  assert.equal(out.threshold, 1.5);
  assert.equal(out.above_threshold, false);
  assert.match(out.reading, /^Noise is \d+\.\d\d bp on 2026-11-30/);
  assert.ok(!out.reading.includes('\n'));
});

test('get_signal by date uses the last observation on or before it', () => {
  const stressed = getSignal(state, { date: '2026-03-11' });
  assert.equal(stressed.signal_date, '2026-03-11');
  assert.equal(stressed.above_threshold, true);
  assert.match(stressed.reading, /above the threshold/);
  const weekend = getSignal(state, { date: '2026-03-14' }); // Saturday
  assert.equal(weekend.signal_date, '2026-03-13');
  assert.throws(() => getSignal(state, { date: '2025-12-31' }), /No signal before 2026-01-02/);
  assert.throws(() => getSignal(state, { date: '2026-13-01' }), /YYYY-MM-DD/);
});

test('decide_allocation applies the binary_z rule and compares with holdings', () => {
  const now = decideAllocation(state);
  assert.equal(now.target_w_market, 1);
  assert.equal(now.target_w_rf, 0);
  assert.equal(now.current_w_market, 1);
  assert.equal(now.differs_from_current, false);
  assert.equal(now.executes_trades, false);
  assert.match(now.reason, /at or below the threshold 1\.50/);
  assert.equal(now.next_signal_date, '2026-12-02');
  assert.equal(now.trade_date_for_that_signal, '2026-12-03');
  assert.equal(now.as_of, state.as_of);
  assert.equal(now.data_date, state.data_date);

  // 2026-03-11 (Wednesday): stressed signal while still holding the market -> switch.
  const switchDay = decideAllocation(state, { date: '2026-03-11' });
  assert.equal(switchDay.is_signal_day, true);
  assert.equal(switchDay.target_w_market, 0);
  assert.equal(switchDay.current_w_market, 1);
  assert.equal(switchDay.differs_from_current, true);
  assert.equal(switchDay.trade_date_for_that_signal, '2026-03-12');
  assert.equal(state.trades[0].date, '2026-03-12');
});

test('get_current_allocation reports weights, last rebalance and as_of', () => {
  const out = getCurrentAllocation(state);
  assert.equal(out.w_market, 1);
  assert.equal(out.w_rf, 0);
  assert.equal(out.last_rebalance, '2026-11-27');
  assert.deepEqual(out.last_trade, state.trades.at(-1));
  assert.equal(out.portfolio_value, state.nav.at(-1).portfolio);
  assert.equal(out.as_of, '2026-12-01');
  assert.equal(out.data_date, '2026-11-30');
});

test('get_return_to_date matches the nav series', () => {
  const out = getReturnToDate(state);
  const first = state.nav[0], last = state.nav.at(-1);
  assert.equal(out.start_date, '2026-01-02');
  assert.equal(out.end_date, '2026-11-30');
  assert.equal(out.trading_days, state.nav.length - 1);
  for (const key of ['portfolio', 'market', 'rf']) {
    assert.ok(Math.abs(out[key].cumulative_return - (last[key] / first[key] - 1)) < 1e-6, key);
    assert.ok(out[key].max_drawdown <= 0);
  }
  assert.ok(out.portfolio.annualized_vol > 0.05 && out.portfolio.annualized_vol < 0.4);
  assert.ok(out.market.max_drawdown < -0.05);
  assert.equal(out.rf.annualized_vol, 0);
  assert.equal(out.rf.sharpe, null);
  assert.ok(Number.isFinite(out.portfolio.sharpe) && Number.isFinite(out.market.sharpe));

  // Max drawdown by brute force.
  let worst = 0;
  state.nav.forEach((a, i) => state.nav.slice(i).forEach(b => { worst = Math.min(worst, b.market / a.market - 1); }));
  assert.ok(Math.abs(out.market.max_drawdown - worst) < 1e-6);

  const since = getReturnToDate(state, { since: '2026-06-30' });
  assert.equal(since.start_date, '2026-06-30');
  const base = state.nav.find(r => r.date === '2026-06-30');
  assert.ok(Math.abs(since.portfolio.cumulative_return - (last.portfolio / base.portfolio - 1)) < 1e-6);
  assert.equal(getReturnToDate(state, { since: '2026-07-04' }).start_date, '2026-07-02'); // holiday weekend
  assert.throws(() => getReturnToDate(state, { since: '2027-01-01' }), /after the latest data/);
});

test('get_history returns the nav and trades slice', () => {
  const out = getHistory(state, { start: '2026-03-01', end: '2026-04-30' });
  assert.ok(out.nav.every(r => r.date >= '2026-03-01' && r.date <= '2026-04-30'));
  assert.equal(out.nav[0].date, '2026-03-02');
  assert.equal(out.nav.at(-1).date, '2026-04-30');
  assert.deepEqual(out.trades.map(t => t.date), ['2026-03-12', '2026-04-09']);
  assert.equal(out.as_of, state.as_of);
  assert.equal(out.data_date, state.data_date);
  assert.equal(getHistory(state).nav.length, state.nav.length);
  assert.throws(() => getHistory(state, { start: '2026-05-01', end: '2026-04-01' }), /after end/);
});

test('every tool answer states as_of and data_date', () => {
  const needsBacktestData = new Set(['what_if', 'get_backtest_stats']); // covered in tests/whatif.test.js
  for (const tool of TOOLS.filter(t => !needsBacktestData.has(t.name))) {
    const out = tool.fn(state, {});
    assert.equal(out.as_of, state.as_of, tool.name);
    assert.equal(out.data_date, state.data_date, tool.name);
  }
});

// ---------- poppy.json ----------

test('poppy.json has the required fields and no auth', async () => {
  const response = await worker.fetch(new Request('https://noise-portfolio-agent.example.workers.dev/.well-known/poppy.json'), envWith());
  assert.equal(response.status, 200);
  assert.match(response.headers.get('content-type'), /^application\/json/);
  assert.ok(response.headers.get('cache-control'));
  assert.equal(response.headers.get('set-cookie'), null);
  const doc = await response.json();
  assert.deepEqual(Object.keys(doc).sort(), ['apis', 'organization', 'protocol_version']);
  assert.equal(doc.protocol_version, '1.0');
  assert.equal(doc.organization.domain, 'noise-portfolio-agent.example.workers.dev');
  assert.ok(doc.organization.name.length > 0);
  assert.equal(doc.apis.length, 1);
  assert.equal(doc.apis[0].type, 'mcp');
  assert.equal(doc.apis[0].url, 'https://noise-portfolio-agent.example.workers.dev/mcp');
  assert.ok(doc.apis[0].description.length > 20);
  assert.equal('auth' in doc, false);
});

test('poppy.json domain matches the serving host, with a non-443 port', () => {
  assert.equal(buildPoppy(new URL('https://Agent.Example.com/.well-known/poppy.json')).organization.domain, 'agent.example.com');
  assert.equal(buildPoppy(new URL('https://agent.example.com:443/.well-known/poppy.json')).organization.domain, 'agent.example.com');
  const custom = buildPoppy(new URL('https://agent.example.com:8443/.well-known/poppy.json'));
  assert.equal(custom.organization.domain, 'agent.example.com:8443');
  assert.equal(custom.apis[0].url, 'https://agent.example.com:8443/mcp');
  const local = buildPoppy(new URL('http://127.0.0.1:8787/.well-known/poppy.json'));
  assert.equal(local.organization.domain, '127.0.0.1:8787');
  assert.equal(local.apis[0].url, 'http://127.0.0.1:8787/mcp');
});

test('HEAD poppy.json has headers and no body; writes are refused', async () => {
  const head = await worker.fetch(new Request('https://a.example/.well-known/poppy.json', { method: 'HEAD' }), envWith());
  assert.equal(head.status, 200);
  assert.equal(await head.text(), '');
  const post = await worker.fetch(new Request('https://a.example/.well-known/poppy.json', { method: 'POST' }), envWith());
  assert.equal(post.status, 405);
});

test('plain HTTP is redirected to HTTPS except on loopback', async () => {
  const r = await worker.fetch(new Request('http://a.example/.well-known/poppy.json'), envWith());
  assert.equal(r.status, 308);
  assert.equal(r.headers.get('location'), 'https://a.example/.well-known/poppy.json');
  const mcp = await worker.fetch(new Request('http://a.example/mcp', { method: 'POST', body: '{}' }), envWith());
  assert.equal(mcp.status, 400);
});

test('issuerless: no protected resource metadata, unknown paths 404', async () => {
  const prm = await worker.fetch(new Request('https://a.example/.well-known/oauth-protected-resource'), envWith());
  assert.equal(prm.status, 404);
});

// ---------- MCP over Streamable HTTP ----------

test('MCP initialize -> tools/list -> tools/call round trip', async () => {
  const init = await rpc({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {
    protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'test', version: '1' } } });
  assert.equal(init.response.status, 200);
  assert.equal(init.body.result.protocolVersion, '2025-06-18');
  assert.equal(init.body.result.serverInfo.name, 'noise-portfolio');
  assert.ok(init.body.result.capabilities.tools);
  assert.equal(init.response.headers.get('mcp-session-id'), null, 'stateless');
  assert.equal(init.response.headers.get('set-cookie'), null);

  const note = await worker.fetch(new Request('https://agent.example.com/mcp', { method: 'POST', headers: MCP_HEADERS,
    body: JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) }), envWith());
  assert.equal(note.status, 202);

  const list = await rpc({ jsonrpc: '2.0', id: 2, method: 'tools/list' });
  const tools = list.body.result.tools;
  assert.deepEqual(tools.map(t => t.name).sort(),
    ['decide_allocation', 'explain_signal', 'get_backtest_stats', 'get_current_allocation', 'get_history',
      'get_return_to_date', 'get_signal', 'what_if']);
  for (const t of tools) {
    assert.ok(t.description.length > 80, `${t.name} description`);
    assert.equal(t.annotations.readOnlyHint, true);
  }
  assert.deepEqual(Object.keys(tools.find(t => t.name === 'get_history').inputSchema.properties).sort(), ['end', 'start']);

  for (const [name, args] of [['get_signal', {}], ['decide_allocation', { date: '2026-03-11' }],
    ['get_current_allocation', {}], ['get_return_to_date', { since: '2026-06-30' }],
    ['get_history', { start: '2026-03-01', end: '2026-03-31' }]]) {
    const res = await call(name, args);
    assert.equal(res.response.status, 200, name);
    const result = res.body.result;
    assert.notEqual(result.isError, true, name);
    assert.equal(result.structuredContent.as_of, '2026-12-01', name);
    assert.equal(result.structuredContent.data_date, '2026-11-30', name);
    assert.deepEqual(JSON.parse(result.content[0].text), result.structuredContent, name);
  }
});

test('MCP accepts Poppy-Session and Poppy-Version headers without requiring them', async () => {
  const headers = { 'poppy-session': 'eyJhbGciOiJFUzI1NiJ9.e30.not-verified', 'poppy-version': '1.0' };
  const withHeaders = await call('get_current_allocation', {}, { headers });
  assert.equal(withHeaders.response.status, 200);
  assert.equal(withHeaders.body.result.structuredContent.w_market, 1);
  const without = await call('get_current_allocation');
  assert.deepEqual(without.body.result, withHeaders.body.result);
  const poppy = await worker.fetch(new Request('https://a.example/.well-known/poppy.json', { headers }), envWith());
  assert.equal(poppy.status, 200);
});

test('tokens in URLs are refused', async () => {
  for (const q of ['access_token=abc', 'poppy_session=abc']) {
    const r = await worker.fetch(new Request(`https://a.example/mcp?${q}`, { method: 'POST', headers: MCP_HEADERS, body: '{}' }), envWith());
    assert.equal(r.status, 400);
    assert.equal((await r.json()).error, 'invalid_request');
  }
});

test('MCP errors: bad arguments, missing state, GET without SSE', async () => {
  const bad = await call('get_signal', { date: 'yesterday' });
  assert.equal(bad.body.result.isError, true);
  const outOfRange = await call('get_signal', { date: '2025-06-01' });
  assert.equal(outOfRange.body.result.isError, true);
  assert.match(outOfRange.body.result.content[0].text, /No signal before/);
  const missing = await call('get_signal', {}, { env: envWith(null) });
  assert.equal(missing.body.result.isError, true);
  assert.match(missing.body.result.content[0].text, /state\.json is missing/);
  const get = await worker.fetch(new Request('https://a.example/mcp', { headers: { accept: 'text/event-stream' } }), envWith());
  assert.equal(get.status, 405);
  assert.equal(get.headers.get('allow'), 'POST');
});

// ---------- T8's `binary` rule and the real state.json (T11) ----------

test('binary rule matches T8 (w = 1 if z < k else 0), including z == k', () => {
  const { binary, binary_z } = RULES;
  assert.equal(binary.target(1.99, 2.0), 1);
  assert.equal(binary.target(2.0, 2.0), 0, 'T8: z == k is not < k, so T-bills');
  assert.equal(binary.target(2.01, 2.0), 0);
  assert.equal(binary_z.target(2.0, 2.0), 1, 'binary_z keeps its own convention at z == k');
  const s = structuredClone(state);
  s.strategy = 'binary';
  s.signal = { ...s.signal, z: 1.5 }; // threshold 1.5: at the boundary
  const out = decideAllocation(s);
  assert.equal(out.target_w_market, 0);
  assert.match(out.reason, /at or above the threshold 1\.50/);
  assert.match(getSignal(s).reading, /at or above the threshold/);
});

const realPath = new URL('../state.json', import.meta.url);
const real = existsSync(realPath) ? JSON.parse(readFileSync(realPath)) : null;

test('real state.json (T11 daily_run) is valid and every tool answers on it', { skip: !real && 'no final/agent/state.json' }, () => {
  assert.doesNotThrow(() => validateState(real));
  assert.equal(real.strategy, 'binary');
  assert.equal(real.schedule, 'weekly');
  assert.doesNotMatch(real.note, /SYNTHETIC/);
  assert.deepEqual(real.inception, { date: '2026-01-02', capital: 1000000 });
  assert.equal(real.nav[0].date, '2026-01-02');
  assert.equal(real.nav.at(-1).date, real.data_date);
  assert.ok(real.nav.every(r => isTradingDay(r.date)), 'nav has only NYSE trading days');
  // Each signal's trade follows the rule; actual trades are on a signal's trade date.
  for (const h of real.signal_history) {
    assert.equal(h.w_target, RULES.binary.target(h.z, real.signal.threshold));
    if (h.trade_date) assert.ok(h.trade_date > h.date && isTradingDay(h.trade_date));
  }
  for (const t of real.trades) {
    const sig = real.signal_history.find(h => h.trade_date === t.date);
    assert.ok(sig, `trade on ${t.date} has a signal`);
    assert.equal(t.to_w, sig.w_target);
  }
  const sig = getSignal(real);
  assert.equal(sig.signal_date, real.signal.date);
  const dec = decideAllocation(real);
  assert.equal(dec.schedule, 'weekly');
  assert.equal(dec.target_w_market, real.signal.w_target);
  // Weekly: the next signal day is after the latest signal unless that signal is dated at data_date.
  if (real.signal.date < real.data_date) assert.ok(dec.next_signal_date > real.signal.date);
  else assert.ok(dec.next_signal_date >= real.signal.date);
  assert.ok(isTradingDay(dec.next_signal_date));
  assert.ok(dec.trade_date_for_that_signal > dec.next_signal_date);
  // A date in a week with no file answers with the latest earlier signal.
  const mid = decideAllocation(real, { date: '2026-03-15' });
  assert.ok(mid.signal_date <= '2026-03-15');
  assert.equal(getCurrentAllocation(real).w_market, real.w_market);
  const ret = getReturnToDate(real);
  assert.ok(Math.abs(ret.portfolio.cumulative_return - real.performance.portfolio_return) < 1e-5);
  assert.ok(Math.abs(ret.market.cumulative_return - real.performance.market_return) < 1e-5);
  assert.equal(getHistory(real).nav_rows, real.nav.length);
});


// ---------- backtest history (backtest.json) ----------

const backtest = {
  note: 'BACKTEST, NOT LIVE (test fixture)',
  rule: { name: 'binary', k: 2 },
  start: '2019-12-31',
  end: '2020-04-02',
  capital: 1_000_000,
  signals: [
    { date: '2020-03-04', noise_bp: 2.17, z: 2.11, w_market: 1 },
    { date: '2020-03-11', noise_bp: 3.41, z: 5.42, w_market: 0 },
    { date: '2020-03-18', noise_bp: 4.43, z: 7.68, w_market: 0 },
  ],
  nav: [
    { date: '2019-12-31', portfolio: 1e6, market: 1e6, rf: 1e6 },
    { date: '2020-03-18', portfolio: 1.2e6, market: 0.9e6, rf: 1.003e6 },
  ],
  trades: [{ date: '2020-03-05', from_w: 1, to_w: 0, cost: 0 }],
};

test('backtest.json is validated', () => {
  assert.doesNotThrow(() => validateBacktest(backtest));
  assert.throws(() => validateBacktest({ ...backtest, signals: [] }), /backtest\.json is invalid/);
  assert.throws(() => validateBacktest({ ...backtest, nav: [{ date: 'x', portfolio: 1, market: 1, rf: 1 }] }), /ISO dates/);
});

test('get_signal for a backtest date is labelled backtest and carries the simulated weight', () => {
  const out = getSignal({ ...state, backtest }, { date: '2020-03-18' });
  assert.equal(out.source, 'backtest');
  assert.equal(out.signal_date, '2020-03-18');
  assert.equal(out.noise_bp, 4.43);
  assert.equal(out.above_threshold, true);
  assert.equal(out.backtest_w_market, 0);
  assert.match(out.note, /BACKTEST, not live/);
  // between observations: the last one on or before the date
  assert.equal(getSignal({ ...state, backtest }, { date: '2020-03-15' }).signal_date, '2020-03-11');
  // live signals are unchanged and unlabelled
  assert.equal(getSignal({ ...state, backtest }).source, undefined);
  assert.throws(() => getSignal({ ...state, backtest }, { date: '2019-01-01' }), /No signal before 2020-03-04/);
});

test('without backtest.json, pre-live dates still error exactly as before', () => {
  assert.throws(() => getSignal(state, { date: '2019-01-01' }), /No signal before/);
});

test('decide_allocation refuses backtest dates and points to get_signal', () => {
  assert.throws(() => decideAllocation({ ...state, backtest }, { date: '2020-03-18' }), /backtest period.*get_signal/);
});

test('get_history before inception returns the labelled backtest series separately from live', () => {
  const out = getHistory({ ...state, backtest }, { start: '2020-01-01', end: '2020-12-31' });
  assert.equal(out.nav_rows, 0);
  assert.equal(out.backtest_nav_rows, 1);
  assert.equal(out.backtest_trades.length, 1);
  assert.match(out.backtest_note, /BACKTEST, not live/);
  // default range (from inception) has no backtest keys
  assert.equal(getHistory({ ...state, backtest }).backtest_nav, undefined);
});

test('the Worker serves backtest data when backtest.json is in storage, and ignores a broken one', async () => {
  const withBt = await call('get_signal', { date: '2020-03-18' }, { env: envWith(state, backtest) });
  assert.equal(withBt.body.result.structuredContent.source, 'backtest');
  const broken = await call('get_signal', { date: '2020-03-18' }, { env: envWith(state, { signals: 'nope' }) });
  assert.equal(broken.body.result.isError, true); // no backtest: error, but live tools still work
  const live = await call('get_signal', {}, { env: envWith(state, { signals: 'nope' }) });
  assert.notEqual(live.body.result.isError, true);
});

// ---------- dashboard ----------

test('GET /dashboard renders the state as self-contained HTML with a nonce CSP', async () => {
  const res = await worker.fetch(new Request('https://agent.example.com/dashboard'), envWith());
  assert.equal(res.status, 200);
  assert.match(res.headers.get('content-type'), /^text\/html/);
  const csp = res.headers.get('content-security-policy');
  assert.match(csp, /default-src 'none'/);
  const nonce = /script-src 'nonce-([^']+)'/.exec(csp)[1];
  const html = await res.text();
  assert.ok(html.includes(`<script nonce="${nonce}">`));
  assert.ok(!/https?:\/\/(?!agent\.example)/.test(html.replace(/https?:\/\/www\.w3\.org\/2000\/svg/g, '')), 'no external URLs');
  assert.match(html, /Noise-timed portfolio/);
  assert.match(html, new RegExp(`Data through ${state.data_date}`));
  assert.match(html, /<svg[^>]*role="img"/);
  assert.match(html, /Table view/);
  const head = await worker.fetch(new Request('https://agent.example.com/dashboard', { method: 'HEAD' }), envWith());
  assert.equal(head.status, 200);
  assert.equal(await head.text(), '');
  const post = await worker.fetch(new Request('https://agent.example.com/dashboard', { method: 'POST' }), envWith());
  assert.equal(post.status, 405);
});

test('GET /dashboard is a 503 without state and escapes text', async () => {
  const empty = { NOISE_BUCKET: { async get() { return null; } } };
  const res = await worker.fetch(new Request('https://agent.example.com/dashboard'), empty);
  assert.equal(res.status, 503);
  const evil = structuredClone(state);
  evil.inception.date = '2026-01-02<img src=x onerror=alert(1)>';
  const { renderDashboard } = await import('../src/dashboard.js');
  assert.ok(!renderDashboard(evil, 'n').includes('<img src=x'));
});
