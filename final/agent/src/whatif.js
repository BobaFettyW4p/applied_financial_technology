// Extension tools: explain_signal, what_if and get_backtest_stats.
// what_if re-runs the weekly binary rule on the authors' backtest data (whatif_data.json, written by
// final/backtest/export_backtest.py). It is read-only, labelled BACKTEST, and always returns the live rule and
// the frozen T8 rule next to the variant asked about. Parity with the Python backtest is tested in tests/whatif.test.js.
import { addDays, isIsoDate, weekday } from './calendar.js';
import { ToolError, signalOn, stamp } from './portfolio.js';

export const WHATIF_KEY = 'whatif_data.json';
const ANN = 252;
const LIMITS = { k: [0.25, 4], window_weeks: [8, 260], cost_bp: [0, 100] };

export function validateWhatIf(d) {
  const fail = msg => { throw new Error(`whatif_data.json is invalid: ${msg}`); };
  if (!d || !Array.isArray(d.dates) || !d.dates.length) fail('dates missing');
  const n = d.dates.length;
  for (const key of ['rm', 'rf', 'noise']) if (!Array.isArray(d[key]) || d[key].length !== n) fail(`${key} must match dates`);
  if (!d.dates.every((x, i) => isIsoDate(x) && (i === 0 || x > d.dates[i - 1]))) fail('dates must be increasing ISO dates');
  if (!d.test || !d.train || !d.frozen) fail('periods or frozen rule missing');
  return d;
}

// Weekly schedule, as final/backtest/strategy.py schedule(): signal on Wednesday's close (or the last trading day
// before it), trade at the next trading day's close.
function schedule(dates) {
  const n = dates.length;
  const first = dates[0];
  let wed = addDays(first, (3 - weekday(first) + 7) % 7) // weekday(): 0 = Sunday, so 3 = Wednesday;
  const rows = [];
  let p = 0;
  for (; wed <= dates[n - 1]; wed = addDays(wed, 7)) {
    while (p + 1 < n && dates[p + 1] <= wed) p += 1;
    if (dates[p] > wed || p + 1 >= n) continue;
    if (dates[p] <= addDays(wed, -7)) continue; // whole week closed: no signal
    if (rows.length && rows.at(-1).sig === p) continue;
    rows.push({ sig: p, trade: p + 1 });
  }
  return rows;
}

// Weight held after each close (1 = market). z over the trailing `windowWeeks` weekly samples that have a value.
export function weights(data, { k, windowWeeks }) {
  const n = data.dates.length;
  const w = new Array(n).fill(1);
  const samples = [];
  const changes = [];
  for (const { sig, trade } of schedule(data.dates)) {
    const x = data.noise[sig];
    if (x === null || x === undefined) continue;
    samples.push(x);
    let target = 1; // warm-up: hold the market
    if (samples.length >= windowWeeks) {
      const win = samples.slice(-windowWeeks);
      const mean = win.reduce((a, b) => a + b, 0) / windowWeeks;
      const sd = Math.sqrt(win.reduce((a, b) => a + (b - mean) ** 2, 0) / (windowWeeks - 1));
      target = (x - mean) / sd < k ? 1 : 0;
    }
    changes.push([trade, target]);
  }
  let cur = 1;
  let ci = 0;
  for (let i = 0; i < n; i += 1) {
    while (ci < changes.length && changes[ci][0] === i) { cur = changes[ci][1]; ci += 1; }
    w[i] = cur;
  }
  return w;
}

export function evaluate(data, w, [start, end], costBp) {
  const c = costBp / 1e4;
  const ex = [];
  let wealth = 1; let peak = 0; let maxDd = 0; let switches = 0; let inMkt = 0;
  for (let i = 1; i < data.dates.length; i += 1) {
    const d = data.dates[i];
    if (d < start || d > end) continue;
    const held = w[i - 1];
    const trade = Math.abs(w[i] - w[i - 1]);
    const rp = held * data.rm[i] + (1 - held) * data.rf[i] - c * trade;
    ex.push(rp - data.rf[i]);
    wealth *= 1 + rp;
    peak = Math.max(peak, wealth);
    maxDd = Math.min(maxDd, wealth / peak - 1);
    if (trade > 1e-12) switches += 1;
    inMkt += held;
  }
  const days = ex.length;
  const mean = ex.reduce((a, b) => a + b, 0) / days;
  const sd = Math.sqrt(ex.reduce((a, b) => a + (b - mean) ** 2, 0) / (days - 1));
  const r = v => Math.round(v * 1e4) / 1e4;
  return {
    sharpe: r((mean / sd) * Math.sqrt(ANN)), max_drawdown: r(maxDd),
    annualized_return: r(wealth ** (ANN / days) - 1), switches, pct_in_market: r(inMkt / days),
  };
}

function checked(name, value, fallback) {
  if (value === undefined || value === null) return fallback;
  const [lo, hi] = LIMITS[name];
  if (!Number.isFinite(value) || value < lo || value > hi) throw new ToolError(`${name} must be between ${lo} and ${hi}.`);
  return value;
}

export function whatIf(state, args = {}) {
  const data = state.whatif;
  if (!data) throw new ToolError('Backtest data for what_if is not loaded in this service.');
  const live = { k: state.signal.threshold, window_weeks: state.rule?.window_weeks ?? data.frozen.window_weeks };
  const k = checked('k', args.k, live.k);
  const windowWeeks = Math.round(checked('window_weeks', args.window_weeks, live.window_weeks));
  const costBp = checked('cost_bp', args.cost_bp, 5);
  const run = (kk, ww) => {
    const w = weights(data, { k: kk, windowWeeks: ww });
    return { train: evaluate(data, w, data.train, costBp), test: evaluate(data, w, data.test, costBp) };
  };
  const ones = new Array(data.dates.length).fill(1);
  const frozen = { k: data.frozen.k, window_weeks: data.frozen.window_weeks };
  return {
    ...stamp(state),
    source: 'backtest',
    note: 'BACKTEST on the authors\' noise series, weekly Wednesday signal, trade at the next close; not live results and not a forecast. ' +
      `train = ${data.train[0]} to ${data.train[1]}, test = ${data.test[0]} to ${data.test[1]}. cost_bp is per unit of turnover.`,
    warning: 'The frozen T8 rule was chosen on the train period only. Trying other k or window values and looking at the test result is data mining: the more variants tried, the less the best one means. Compare with frozen_t8_rule, not with buy_and_hold alone.',
    variants: {
      asked: { k, window_weeks: windowWeeks, cost_bp: costBp, ...run(k, windowWeeks) },
      live_rule: { ...live, ...run(live.k, live.window_weeks) },
      frozen_t8_rule: { ...frozen, ...run(frozen.k, frozen.window_weeks) },
      buy_and_hold: { train: evaluate(data, ones, data.train, costBp), test: evaluate(data, ones, data.test, costBp) },
    },
  };
}

export function explainSignal(state, { date } = {}) {
  if (date !== undefined && !isIsoDate(date)) throw new ToolError(`date must be YYYY-MM-DD, got ${JSON.stringify(date)}`);
  const sig = signalOn(state, date);
  const live = sig.source !== 'backtest';
  const current = state.signal.date ?? state.data_date;
  const row = !live ? null : sig.date === current ? state.signal : (state.signal_history ?? []).find(h => h.date === sig.date);
  const out = {
    ...stamp(state), signal_date: sig.date, source: live ? 'live' : 'backtest',
    noise_bp: sig.noise_bp, z: sig.z, threshold_z: sig.threshold, stressed: sig.z >= sig.threshold,
  };
  if (row?.window_mean_bp !== undefined) {
    const trigger = row.window_mean_bp + sig.threshold * row.window_sd_bp;
    const headroom = trigger - sig.noise_bp;
    Object.assign(out, {
      window_weeks: row.window_weeks, window_mean_bp: row.window_mean_bp, window_sd_bp: row.window_sd_bp,
      trigger_noise_bp: Math.round(trigger * 1e4) / 1e4, headroom_bp: Math.round(headroom * 1e4) / 1e4,
    });
    out.explanation = `Noise was ${sig.noise_bp.toFixed(2)} bp. Over the previous ${row.window_weeks} weekly readings it averaged ` +
      `${row.window_mean_bp.toFixed(2)} bp with a standard deviation of ${row.window_sd_bp.toFixed(2)} bp, so z = ${sig.z.toFixed(2)}. ` +
      `The rule moves to T-bills when z reaches ${sig.threshold.toFixed(1)}, i.e. noise of about ${trigger.toFixed(2)} bp; ` +
      (headroom >= 0 ? `that is ${headroom.toFixed(2)} bp above that reading.` : `that reading is ${(-headroom).toFixed(2)} bp past it.`);
  } else {
    out.explanation = `Noise was ${sig.noise_bp.toFixed(2)} bp (z = ${sig.z.toFixed(2)}, threshold ${sig.threshold.toFixed(1)}). ` +
      (live ? 'Window statistics are not recorded for this date.' : 'This is a backtest date (z over a 756-day window); window statistics are not shown.');
  }
  return out;
}

export function getBacktestStats(state) {
  const cmp = state.whatif?.window_comparison;
  if (!cmp) throw new ToolError('Backtest statistics are not loaded in this service.');
  return {
    ...stamp(state), source: 'backtest',
    note: `BACKTEST, weekly binary rule, k = ${cmp.k}, ${cmp.cost_bp} bp per unit turnover. Not live results.`,
    rows: cmp.rows,
    columns: 'Each row: train, test and full period metrics (sharpe, max_dd, ann_return, n_switches, pct_in_market); test_jk_p_vs_bh is the Jobson-Korkie/Memmel two-sided p-value for the Sharpe difference against buy-and-hold in the test period; test_ex_gfc_covid_sharpe drops Sep 2008-Feb 2009 and Mar-Apr 2020. 52w is the live rule; 151w and frozen_daily_756 are the rule T8 froze.',
    caveats: [
      'Almost all of the edge comes from 2008-09 and March 2020; without them the Sharpe ratios are about equal.',
      'The rule did worse than buy-and-hold in the training period.',
      'The p-values are not adjusted for the several rules and windows tried.',
      'The 1-year (52-week) window used live was chosen after seeing results and is the weakest of the variants.',
    ],
  };
}
