// Pure functions behind the MCP tools. Each takes the parsed state.json (PLAN.md contract) and
// returns a plain object that always carries as_of and data_date.
import { addDays, isIsoDate, isTradingDay, nextTradingDay, nextWednesday, tradeDateForSignal, weekday } from './calendar.js';

export const TRADING_DAYS_PER_YEAR = 252;

export class ToolError extends Error {}

// ---------- state validation ----------

export function validateState(state) {
  const fail = msg => { throw new Error(`state.json is invalid: ${msg}`); };
  if (!state || typeof state !== 'object') fail('not a JSON object');
  for (const key of ['as_of', 'data_date', 'last_rebalance']) {
    if (state[key] !== null && !isIsoDate(state[key])) fail(`${key} is not an ISO date`);
  }
  if (typeof state.strategy !== 'string') fail('strategy is missing');
  if (!isIsoDate(state.inception?.date) || !(state.inception?.capital > 0)) fail('inception is missing');
  if (!(state.w_market >= 0 && state.w_market <= 1)) fail('w_market must be between 0 and 1');
  const s = state.signal;
  if (!s || ![s.noise_bp, s.z, s.threshold].every(Number.isFinite)) fail('signal needs noise_bp, z, threshold');
  if (!Array.isArray(state.nav) || !state.nav.length) fail('nav is empty');
  let prev = '';
  for (const row of state.nav) {
    if (!isIsoDate(row?.date) || row.date <= prev) fail('nav dates must be ISO dates in increasing order');
    if (![row.portfolio, row.market, row.rf].every(v => Number.isFinite(v) && v > 0)) {
      fail(`nav values on ${row.date} must be positive numbers`);
    }
    prev = row.date;
  }
  if (!Array.isArray(state.trades)) fail('trades must be a list');
  for (const t of state.trades) {
    if (!isIsoDate(t?.date) || ![t.from_w, t.to_w, t.cost].every(Number.isFinite)) fail('a trade is malformed');
  }
  if (state.signal_history !== undefined) {
    if (!Array.isArray(state.signal_history)) fail('signal_history must be a list');
    prev = '';
    for (const row of state.signal_history) {
      if (!isIsoDate(row?.date) || row.date <= prev || ![row.noise_bp, row.z].every(Number.isFinite)) {
        fail('signal_history rows need increasing dates, noise_bp and z');
      }
      prev = row.date;
    }
  }
  return state;
}

// The optional backtest.json: simulated history before the live start (see final/backtest/export_backtest.py).
export function validateBacktest(bt) {
  const fail = msg => { throw new Error(`backtest.json is invalid: ${msg}`); };
  if (!bt || !Array.isArray(bt.signals) || !Array.isArray(bt.nav) || !Array.isArray(bt.trades)) fail('signals, nav and trades are required lists');
  if (!bt.signals.length || !bt.nav.length) fail('signals and nav must not be empty');
  for (const [name, rows] of [['signals', bt.signals], ['nav', bt.nav]]) {
    let prev = '';
    for (const row of rows) {
      if (!isIsoDate(row?.date) || row.date <= prev) fail(`${name} dates must be ISO dates in increasing order`);
      prev = row.date;
    }
  }
  if (!bt.signals.every(r => [r.noise_bp, r.z, r.w_market].every(Number.isFinite))) fail('a signal row is malformed');
  if (!bt.nav.every(r => [r.portfolio, r.market, r.rf].every(v => Number.isFinite(v) && v > 0))) fail('a nav row is malformed');
  return bt;
}

const BACKTEST_LABEL = 'BACKTEST, not live: simulated with the authors\' noise series and the frozen weekly binary rule, gross of costs.';

// ---------- helpers ----------

const r4 = x => (x === null || !Number.isFinite(x) ? null : Math.round(x * 1e4) / 1e4);
const r6 = x => (x === null || !Number.isFinite(x) ? null : Math.round(x * 1e6) / 1e6);
const pct = x => `${(x * 100).toFixed(2)}%`;

export function stamp(state) {
  return { as_of: state.as_of, data_date: state.data_date };
}

function checkDate(name, value) {
  if (value !== undefined && value !== null && !isIsoDate(value)) {
    throw new ToolError(`${name} must be a date in YYYY-MM-DD form, got ${JSON.stringify(value)}`);
  }
}

// The signal on `date` (the latest observation on or before it), or the current one.
export function signalOn(state, date) {
  const threshold = state.signal.threshold;
  // A monthly state's current signal is dated by its own `date` (the month's FedInvest file), which
  // can be before data_date; a weekly/daily state's current signal is dated data_date.
  const current = state.signal.date ?? state.data_date;
  if (!date || date >= state.data_date) {
    if (date && date > state.data_date) {
      // Asking about the future: answer with the latest data and say so.
      return { date: current, noise_bp: state.signal.noise_bp, z: state.signal.z, threshold, requested_after_data: true };
    }
    return { date: current, noise_bp: state.signal.noise_bp, z: state.signal.z, threshold };
  }
  const history = state.signal_history ?? [];
  const first = history[0]?.date;
  if (!first || date < first) {
    const bt = state.backtest?.signals ?? [];
    if (bt.length && date >= bt[0].date) {
      let b = bt[0];
      for (const h of bt) { if (h.date <= date) b = h; else break; }
      return { date: b.date, noise_bp: b.noise_bp, z: b.z, threshold: state.backtest.rule?.k ?? threshold,
        source: 'backtest', backtest_w_market: b.w_market };
    }
    throw new ToolError(first
      ? `No signal before ${bt.length ? bt[0].date : first}. Signal history covers ${bt.length ? `${bt[0].date} (backtest) and ${first} (live)` : first} to ${state.data_date}.`
      : `This state.json has only the current signal (${state.data_date}); no history is available.`);
  }
  let row = history[0];
  for (const h of history) { if (h.date <= date) row = h; else break; }
  return { date: row.date, noise_bp: row.noise_bp, z: row.z, threshold };
}

// Market weight held after the close of `date`, from the trade list.
function holdingsOn(state, date) {
  if (!date || date >= state.data_date) return state.w_market;
  const trades = [...state.trades].sort((a, b) => a.date.localeCompare(b.date));
  const before = trades.filter(t => t.date <= date);
  if (before.length) return before.at(-1).to_w;
  return trades.length ? trades[0].from_w : state.w_market;
}

const WEEKLY_TEXT = 'Signal at Wednesday close, trade at Thursday close (next trading day if Thursday is a holiday).';
const MONTHLY_TEXT = 'Monthly: the signal is read on the last FedInvest price date of each month (z over the trailing 36 monthly samples) and traded at the next trading day\'s close; a month with no price file means no rebalance.';

// `stressed(z, k)` is true when the rule holds T-bills. The two rules differ only at z == k.
export const RULES = {
  // T8's frozen rule (final/backtest/strategy.py): w = 1 if z < k else 0, so z == k means T-bills.
  binary: {
    text: 'binary: hold the market (w_market = 1) when the noise z-score is below the threshold k; hold T-bills (w_market = 0) when z is at or above it.',
    stressed: (z, k) => z >= k,
    words: ['at or above', 'below'],
  },
  binary_z: {
    text: 'binary_z: hold the market (w_market = 1) when the noise z-score is at or below the threshold; hold T-bills (w_market = 0) when z is above it.',
    stressed: (z, k) => z > k,
    words: ['above', 'at or below'],
  },
};
for (const rule of Object.values(RULES)) rule.target = (z, k) => (rule.stressed(z, k) ? 0 : 1);

function ruleFor(state) {
  const rule = RULES[state.strategy];
  if (!rule) throw new ToolError(`Strategy ${state.strategy} has no allocation rule in this service.`);
  return rule;
}

const isMonthly = state => state.schedule === 'monthly' || state.rule?.schedule === 'monthly';

function lastTradingDayOfMonth(month) { // month = 'YYYY-MM'
  const [y, m] = month.split('-').map(Number);
  let d = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
  while (!isTradingDay(d)) d = addDays(d, -1);
  return d;
}

function monthAfter(date) {
  const [y, m] = date.split('-').map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, '0')}`;
}

function reading(sig, state) {
  const rule = RULES[state?.strategy];
  const stressed = rule ? rule.stressed(sig.z, sig.threshold) : sig.z > sig.threshold;
  const level = stressed
    ? `${rule ? rule.words[0] : 'above'} the threshold: Treasury market illiquidity is elevated (stress), which the rule treats as a signal to hold T-bills`
    : sig.z > 0
      ? 'above its average but below the threshold, so liquidity is normal enough to hold the stock market'
      : 'below its average: Treasury markets are calm and liquid, so the rule holds the stock market';
  return `Noise is ${sig.noise_bp.toFixed(2)} bp on ${sig.date} (z = ${sig.z.toFixed(2)}, threshold ${sig.threshold.toFixed(2)}), ${level}.`;
}

// ---------- tools ----------

export function getSignal(state, { date } = {}) {
  checkDate('date', date);
  const sig = signalOn(state, date);
  return {
    ...stamp(state),
    requested_date: date ?? null,
    signal_date: sig.date,
    noise_bp: sig.noise_bp,
    z: sig.z,
    threshold: sig.threshold,
    above_threshold: sig.z > sig.threshold,
    reading: reading(sig, state) + (sig.requested_after_data ? ` (${date} is after the latest data; this is the latest signal.)` : ''),
    ...(sig.source === 'backtest' ? {
      source: 'backtest',
      backtest_w_market: sig.backtest_w_market,
      note: `${BACKTEST_LABEL} backtest_w_market is the weight the rule held after that close.`,
    } : {}),
  };
}

export function decideAllocation(state, { date } = {}) {
  checkDate('date', date);
  const rule = ruleFor(state);
  const sig = signalOn(state, date);
  if (sig.source === 'backtest') {
    throw new ToolError(`${date} is in the backtest period (before the live start ${state.inception.date}). decide_allocation describes the live rule; use get_signal for the simulated signal and weight on that date.`);
  }
  const target = rule.target(sig.z, sig.threshold);
  const current = holdingsOn(state, date ?? state.data_date);
  const monthly = isMonthly(state);
  let isSignalDay, signalDay, tradeDay;
  if (monthly) {
    // The current signal is the latest month's file; the next one is expected at the end of the
    // month after it (or of the month asked about, if later). Shown: that month's last trading day.
    const ref = date ?? state.data_date;
    isSignalDay = Boolean(date) && sig.date === date;
    let month = monthAfter(sig.date);
    if (ref.slice(0, 7) > month) month = ref.slice(0, 7);
    signalDay = lastTradingDayOfMonth(month);
    tradeDay = nextTradingDay(signalDay);
  } else {
    // The signal is "today's" only when it is dated at the reference day; an older Wednesday signal means
    // the next one is the following Wednesday (possibly the data date itself, pending its prices).
    isSignalDay = weekday(sig.date) === 3 && isTradingDay(sig.date) && sig.date >= (date ?? state.data_date);
    signalDay = isSignalDay ? sig.date : nextWednesday(sig.date);
    tradeDay = tradeDateForSignal(signalDay);
  }
  const stressed = rule.stressed(sig.z, sig.threshold);
  const cmp = rule.words[stressed ? 0 : 1];
  return {
    ...stamp(state),
    requested_date: date ?? null,
    signal_date: sig.date,
    strategy: state.strategy,
    schedule: monthly ? 'monthly' : 'weekly',
    rule: `${rule.text} ${monthly ? MONTHLY_TEXT : WEEKLY_TEXT}`,
    target_w_market: target,
    target_w_rf: 1 - target,
    current_w_market: current,
    current_w_rf: r6(1 - current),
    differs_from_current: target !== current,
    reason: `z = ${sig.z.toFixed(2)} is ${cmp} the threshold ${sig.threshold.toFixed(2)}, so the rule targets ${target === 1 ? 'the stock market (w_market = 1)' : 'T-bills (w_market = 0)'}.` +
      (target === current ? ' That matches current holdings, so no trade is needed.' : ` Current holdings are w_market = ${current}, so a rebalance would trade.`),
    is_signal_day: isSignalDay,
    next_signal_date: signalDay,
    trade_date_for_that_signal: tradeDay,
    ...(monthly ? { next_signal_note: 'Estimate: the monthly signal is the last FedInvest price date of the month, shown here as the month\'s last trading day.' } : {}),
    executes_trades: false,
    note: 'This tool only reports what the rule says. It does not trade; a separate daily job executes rebalances on the schedule above.',
  };
}

export function getCurrentAllocation(state) {
  const latest = state.nav.at(-1);
  const lastTrade = [...state.trades].sort((a, b) => a.date.localeCompare(b.date)).at(-1) ?? null;
  return {
    ...stamp(state),
    strategy: state.strategy,
    w_market: state.w_market,
    w_rf: r6(1 - state.w_market),
    last_rebalance: state.last_rebalance,
    last_trade: lastTrade,
    portfolio_value: latest.portfolio,
    value_date: latest.date,
    inception: state.inception,
  };
}

function seriesStats(values, rfValues) {
  const rets = [];
  const excess = [];
  for (let i = 1; i < values.length; i++) {
    const r = values[i] / values[i - 1] - 1;
    rets.push(r);
    excess.push(r - (rfValues[i] / rfValues[i - 1] - 1));
  }
  const mean = xs => xs.reduce((a, b) => a + b, 0) / xs.length;
  const sd = xs => {
    if (xs.length < 2) return null;
    const m = mean(xs);
    return Math.sqrt(xs.reduce((a, x) => a + (x - m) ** 2, 0) / (xs.length - 1));
  };
  const n = rets.length;
  const cumulative = values.at(-1) / values[0] - 1;
  const vol = sd(rets);
  const exSd = sd(excess);
  let peak = values[0];
  let maxDd = 0;
  for (const v of values) { peak = Math.max(peak, v); maxDd = Math.min(maxDd, v / peak - 1); }
  return {
    start_value: values[0],
    end_value: values.at(-1),
    cumulative_return: r6(cumulative),
    annualized_return: n ? r6((1 + cumulative) ** (TRADING_DAYS_PER_YEAR / n) - 1) : null,
    annualized_vol: vol === null ? null : r6(vol * Math.sqrt(TRADING_DAYS_PER_YEAR)),
    sharpe: exSd ? r4((mean(excess) / exSd) * Math.sqrt(TRADING_DAYS_PER_YEAR)) : null,
    max_drawdown: r6(maxDd),
  };
}

export function getReturnToDate(state, { since } = {}) {
  checkDate('since', since);
  const nav = state.nav;
  if (since && since > nav.at(-1).date) {
    throw new ToolError(`since ${since} is after the latest data (${nav.at(-1).date}).`);
  }
  // Base: the last close on or before `since` (inception if earlier or absent).
  let start = 0;
  if (since) nav.forEach((row, i) => { if (row.date <= since) start = i; });
  const rows = nav.slice(start);
  const rfVals = rows.map(r => r.rf);
  const portfolio = seriesStats(rows.map(r => r.portfolio), rfVals);
  const market = seriesStats(rows.map(r => r.market), rfVals);
  const rf = seriesStats(rfVals, rfVals);
  rf.sharpe = null; // excess return of rf over itself is zero
  return {
    ...stamp(state),
    requested_since: since ?? null,
    start_date: rows[0].date,
    end_date: rows.at(-1).date,
    trading_days: rows.length - 1,
    portfolio,
    market,
    rf,
    portfolio_minus_market: r6(portfolio.cumulative_return - market.cumulative_return),
    method: 'From the daily nav series. cumulative_return = end/start - 1. Vol and Sharpe annualized with 252 trading days; Sharpe uses daily returns in excess of the rf series. max_drawdown is the worst peak-to-trough fall over the window. Portfolio values are after trading costs.',
    summary: `From ${rows[0].date} to ${rows.at(-1).date}: portfolio ${pct(portfolio.cumulative_return)}, market ${pct(market.cumulative_return)}, T-bills ${pct(rf.cumulative_return)}.`,
  };
}

export const MAX_HISTORY_ROWS = 400;

export function getHistory(state, { start, end } = {}) {
  checkDate('start', start);
  checkDate('end', end);
  const from = start ?? state.inception.date;
  const to = end ?? state.data_date;
  if (from > to) throw new ToolError(`start ${from} is after end ${to}.`);
  const nav = state.nav.filter(r => r.date >= from && r.date <= to);
  const trades = state.trades.filter(t => t.date >= from && t.date <= to);
  const truncated = nav.length > MAX_HISTORY_ROWS;
  let backtest = {};
  const bt = state.backtest;
  if (bt && from < state.inception.date) {
    const btNav = bt.nav.filter(r => r.date >= from && r.date <= to);
    const btTrades = bt.trades.filter(t => t.date >= from && t.date <= to);
    const btTruncated = btNav.length > MAX_HISTORY_ROWS;
    backtest = {
      backtest_nav_rows: btNav.length,
      backtest_nav: btTruncated ? btNav.slice(-MAX_HISTORY_ROWS) : btNav,
      backtest_truncated: btTruncated,
      backtest_trades: btTrades,
      backtest_note: `${BACKTEST_LABEL} Starts at $${bt.capital.toLocaleString('en-US')} on ${bt.start}, separate from the live portfolio. Covers ${bt.start} to ${bt.end}.`,
    };
  }
  return {
    ...stamp(state),
    start: from,
    end: to,
    nav_rows: nav.length,
    nav: truncated ? nav.slice(-MAX_HISTORY_ROWS) : nav,
    truncated,
    trades,
    ...backtest,
    columns: 'nav rows hold the closing value in dollars of the portfolio, a market buy-and-hold and a T-bill (rf) account, all starting at the inception capital. trades: from_w and to_w are market weights, cost is in dollars.',
  };
}
