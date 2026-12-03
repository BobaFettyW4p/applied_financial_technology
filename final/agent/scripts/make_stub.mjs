// Writes stub/state.json: SYNTHETIC data in the PLAN.md state.json schema, so the agent can be
// built and tested before T11 produces the real file. Deterministic (seeded), so reruns give the
// same file. Run: npm run stub
import { writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isTradingDay, tradeDateForSignal, tradingDays, weekday } from '../src/calendar.js';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');

// mulberry32 PRNG plus Box-Muller normals.
let seed = 20260102;
function uniform() {
  seed = (seed + 0x6D2B79F5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
function normal() {
  const u = Math.max(uniform(), 1e-12);
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * uniform());
}
const round = (x, n) => Math.round(x * 10 ** n) / 10 ** n;

const INCEPTION = '2026-01-02';
const DATA_DATE = '2026-11-30';
const CAPITAL = 1_000_000;
const THRESHOLD = 1.5;
const NOISE_MEAN = 2.0; // stand-in for the frozen training-period mean (bp)
const NOISE_SD = 0.8; // stand-in for the frozen training-period sd (bp)
const COST_BP = 5;
const RF_DAILY = 1.039 ** (1 / 252) - 1;
// Synthetic stress episodes: noise rises and the market falls.
const EPISODES = [['2026-03-05', '2026-03-31', 5.2], ['2026-08-04', '2026-08-21', 4.4]];
const episodePeak = date => EPISODES.find(([a, b]) => date >= a && date <= b)?.[2];

const days = tradingDays(INCEPTION, DATA_DATE);
let noise = NOISE_MEAN;
let w = 1.0; // held over the next day; inception holds the market
let pendingTarget = null; // set by a Wednesday signal, executed on its trade date
let pendingTradeDate = null;
let lastRebalance = null;
const nav = [];
const trades = [];
const signals = [];
let p = CAPITAL, m = CAPITAL, r = CAPITAL;

for (const [i, date] of days.entries()) {
  const peak = episodePeak(date);
  const target = peak ?? NOISE_MEAN;
  noise = Math.max(0.6, noise + 0.25 * (target - noise) + 0.18 * normal());
  const z = (noise - NOISE_MEAN) / NOISE_SD;
  signals.push({ date, noise_bp: round(noise, 2), z: round(z, 2) });

  if (i > 0) {
    const rm = peak ? -0.0025 + 0.017 * normal() : 0.00045 + 0.0085 * normal();
    p *= 1 + w * rm + (1 - w) * RF_DAILY;
    m *= 1 + rm;
    r *= 1 + RF_DAILY;
  }
  if (date === pendingTradeDate) {
    lastRebalance = date;
    if (pendingTarget !== w) {
      const cost = round(p * Math.abs(pendingTarget - w) * COST_BP / 10_000, 2);
      p -= cost;
      trades.push({ date, from_w: w, to_w: pendingTarget, cost });
      w = pendingTarget;
    }
    pendingTarget = pendingTradeDate = null;
  }
  if (weekday(date) === 3 && isTradingDay(date)) {
    pendingTarget = z > THRESHOLD ? 0.0 : 1.0; // binary_z rule
    pendingTradeDate = tradeDateForSignal(date);
  }
  nav.push({ date, portfolio: round(p, 2), market: round(m, 2), rf: round(r, 2) });
}

const last = signals.at(-1);
const state = {
  note: 'SYNTHETIC STUB DATA for building and testing the agent (T10). Not real prices, signals or trades. T11 replaces this file with the live portfolio state.',
  as_of: '2026-12-01',
  data_date: DATA_DATE,
  strategy: 'binary_z',
  inception: { date: INCEPTION, capital: CAPITAL },
  w_market: w,
  last_rebalance: lastRebalance,
  signal: { noise_bp: last.noise_bp, z: last.z, threshold: THRESHOLD },
  nav,
  trades,
  signal_history: signals,
};
const out = resolve(root, 'stub/state.json');
writeFileSync(out, `${JSON.stringify(state, null, 1)}\n`);
console.log(`Wrote ${out}: ${nav.length} nav rows, ${trades.length} trades, w_market ${w}, last_rebalance ${lastRebalance}`);
