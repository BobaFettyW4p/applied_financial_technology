import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import test from 'node:test';
import { ToolError, validateBacktest, validateState } from '../src/portfolio.js';
import { evaluate, explainSignal, getBacktestStats, validateWhatIf, weights, whatIf } from '../src/whatif.js';

const read = p => JSON.parse(readFileSync(new URL(p, import.meta.url)));
const have = ['../whatif_data.json', '../state.json', '../backtest.json'].every(p => existsSync(new URL(p, import.meta.url)));
const skip = !have && 'whatif_data.json or state.json missing';

function load() {
  const state = validateState(read('../state.json'));
  state.whatif = validateWhatIf(read('../whatif_data.json'));
  state.backtest = validateBacktest(read('../backtest.json'));
  return state;
}

test('what_if reproduces the Python T9b backtest (52w, 104w, 151w, 5 bp)', { skip }, () => {
  const state = load();
  const cmp = state.whatif.window_comparison;
  for (const weeks of [52, 104, 151]) {
    const w = weights(state.whatif, { k: cmp.k, windowWeeks: weeks });
    const test = evaluate(state.whatif, w, state.whatif.test, cmp.cost_bp);
    const train = evaluate(state.whatif, w, state.whatif.train, cmp.cost_bp);
    const py = cmp.rows[`${weeks}w`];
    assert.ok(Math.abs(test.sharpe - py.test.sharpe) < 0.005, `${weeks}w test sharpe ${test.sharpe} vs ${py.test.sharpe}`);
    assert.ok(Math.abs(train.sharpe - py.train.sharpe) < 0.005, `${weeks}w train sharpe ${train.sharpe} vs ${py.train.sharpe}`);
    assert.ok(Math.abs(test.max_drawdown - py.test.max_dd) < 0.005, `${weeks}w max dd`);
    assert.ok(Math.abs(test.switches - py.test.n_switches) <= 1, `${weeks}w switches ${test.switches} vs ${py.test.n_switches}`);
  }
});

test('what_if answer: labelled backtest, live and frozen rows alongside, input limits', { skip }, () => {
  const state = load();
  const out = whatIf(state, { k: 1.5, window_weeks: 104, cost_bp: 10 });
  assert.equal(out.source, 'backtest');
  assert.match(out.note, /BACKTEST/);
  assert.match(out.warning, /data mining/);
  assert.deepEqual(Object.keys(out.variants), ['asked', 'live_rule', 'frozen_t8_rule', 'buy_and_hold']);
  assert.equal(out.variants.asked.k, 1.5);
  assert.equal(out.variants.live_rule.window_weeks, 52);
  assert.equal(out.variants.frozen_t8_rule.window_weeks, 151);
  assert.equal(out.variants.buy_and_hold.test.switches, 0);
  assert.equal(out.as_of, state.as_of);
  assert.equal(out.data_date, state.data_date);
  // default call asks about the live rule
  const d = whatIf(state);
  assert.deepEqual(d.variants.asked.test, d.variants.live_rule.test);
  assert.throws(() => whatIf(state, { k: 99 }), ToolError);
  assert.throws(() => whatIf(state, { window_weeks: 2 }), ToolError);
  assert.throws(() => whatIf(state, { cost_bp: -1 }), ToolError);
  assert.throws(() => whatIf({ ...state, whatif: undefined }), /not loaded/);
});

test('explain_signal: window mean/sd reproduce z and the trigger level', { skip }, () => {
  const state = load();
  const out = explainSignal(state);
  assert.equal(out.source, 'live');
  assert.ok(Math.abs((out.noise_bp - out.window_mean_bp) / out.window_sd_bp - out.z) < 0.01);
  assert.ok(Math.abs(out.trigger_noise_bp - (out.window_mean_bp + out.threshold_z * out.window_sd_bp)) < 1e-3);
  assert.match(out.explanation, /standard deviation/);
  // a past live signal and a backtest date
  const mar = explainSignal(state, { date: '2026-03-25' });
  assert.equal(mar.signal_date, '2026-03-25');
  assert.equal(mar.stressed, true);
  assert.match(mar.explanation, /past it/);
  const bt = explainSignal(state, { date: '2008-10-15' });
  assert.equal(bt.source, 'backtest');
  assert.throws(() => explainSignal(state, { date: 'tomorrow' }), ToolError);
});

test('get_backtest_stats returns the comparison rows and caveats', { skip }, () => {
  const state = load();
  const out = getBacktestStats(state);
  assert.equal(out.source, 'backtest');
  assert.ok(out.rows['52w'] && out.rows['151w'] && out.rows.buy_and_hold);
  assert.ok(out.caveats.length >= 3);
  assert.throws(() => getBacktestStats({ ...state, whatif: undefined }), /not loaded/);
});

test('the Worker serves what_if from the R2 whatif_data.json and degrades without it', { skip }, async () => {
  const { default: worker } = await import('../src/index.js');
  const files = { 'state.json': read('../state.json'), 'whatif_data.json': read('../whatif_data.json') };
  const env = present => ({ NOISE_BUCKET: { async get(key) {
    return key in files && present.includes(key) ? { async json() { return structuredClone(files[key]); } } : null;
  } } });
  const rpc = (e, name, args) => worker.fetch(new Request('https://agent.example.com/mcp', {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } }),
  }), e).then(r => r.json());
  const ok = await rpc(env(['state.json', 'whatif_data.json']), 'what_if', { k: 1.5 });
  assert.notEqual(ok.result.isError, true);
  assert.equal(ok.result.structuredContent.source, 'backtest');
  const missing = await rpc(env(['state.json']), 'what_if', {});
  assert.equal(missing.result.isError, true);
  assert.match(missing.result.content[0].text, /not loaded/);
  const live = await rpc(env(['state.json']), 'explain_signal', {});
  assert.notEqual(live.result.isError, true);
});
