// GET /dashboard: a self-contained HTML page rendered from the same state.json the MCP tools read.
// No external requests (CSP: default-src 'none'); charts are inline SVG, hover readouts a small nonce'd script.
// Palette: dataviz reference slots 1-3 (validated for adjacent pairs in light and dark); the lines are direct-labelled
// and every chart has a table view, which the light-mode orange/aqua contrast warning requires.

const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const day = d => Date.parse(`${d}T00:00:00Z`) / 86400000;
const pct = (x, digits = 2) => `${x >= 0 ? '+' : '\u2212'}${Math.abs(x * 100).toFixed(digits)}%`;
const usd = x => `$${Math.round(x).toLocaleString('en-US')}`;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const short = d => `${MONTHS[Number(d.slice(5, 7)) - 1]} ${Number(d.slice(8, 10))}`;

const W = 920; const H = 300;
const M = { l: 52, r: 96, t: 14, b: 28 };

function niceTicks(lo, hi, n = 5) {
  const raw = (hi - lo) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v / step) * step);
  return out;
}

// series: [{ key, name, cls, pts: [[date, value]], width }], bands: [[from, to, label]], ref: { value, label }
function lineChart({ id, title, subtitle, series, fmt, bands = [], ref, yTickFmt }) {
  const all = series.flatMap(s => s.pts);
  const x0 = Math.min(...all.map(p => day(p[0]))); const x1 = Math.max(...all.map(p => day(p[0])));
  let lo = Math.min(...all.map(p => p[1]), ref ? ref.value : Infinity);
  let hi = Math.max(...all.map(p => p[1]), ref ? ref.value : -Infinity);
  const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const ticks = niceTicks(lo, hi);
  const sx = d => M.l + ((day(d) - x0) / (x1 - x0 || 1)) * (W - M.l - M.r);
  const sy = v => H - M.b - ((v - lo) / (hi - lo)) * (H - M.t - M.b);
  const parts = [];
  for (const [from, to, label] of bands) {
    const a = sx(from); const b = Math.max(sx(to), a + 2);
    parts.push(`<rect class="band" x="${a.toFixed(1)}" y="${M.t}" width="${(b - a).toFixed(1)}" height="${H - M.t - M.b}"><title>${esc(label)}</title></rect>`);
  }
  for (const t of ticks) {
    parts.push(`<line class="grid" x1="${M.l}" x2="${W - M.r}" y1="${sy(t).toFixed(1)}" y2="${sy(t).toFixed(1)}"/>` +
      `<text class="tick" x="${M.l - 8}" y="${(sy(t) + 4).toFixed(1)}" text-anchor="end">${esc((yTickFmt ?? fmt)(t))}</text>`);
  }
  const months = new Set();
  for (const p of series[0].pts) months.add(p[0].slice(0, 7));
  for (const m of months) {
    const first = series[0].pts.find(p => p[0].startsWith(m));
    if (m.endsWith('-01') || ['01', '04', '07', '10'].includes(m.slice(5))) {
      parts.push(`<text class="tick" x="${sx(first[0]).toFixed(1)}" y="${H - 8}" text-anchor="middle">${MONTHS[Number(m.slice(5)) - 1]}${m.endsWith('-01') ? ` ${m.slice(0, 4)}` : ''}</text>`);
    }
  }
  if (ref) {
    parts.push(`<line class="ref" x1="${M.l}" x2="${W - M.r}" y1="${sy(ref.value).toFixed(1)}" y2="${sy(ref.value).toFixed(1)}"/>` +
      `<text class="label-ref" x="${W - M.r + 8}" y="${(sy(ref.value) + 4).toFixed(1)}">${esc(ref.label)}</text>`);
  }
  for (const s of [...series].reverse()) { // first series painted last, so it sits on top
    const d = s.pts.map((p, i) => `${i ? 'L' : 'M'}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join('');
    parts.push(`<path class="line ${s.cls}" d="${d}"${s.width ? ` stroke-width="${s.width}"` : ''}/>`);
    const last = s.pts.at(-1);
    parts.push(`<circle class="dot ${s.cls}" cx="${sx(last[0]).toFixed(1)}" cy="${sy(last[1]).toFixed(1)}" r="4"/>`);
  }
  // Direct labels at the right edge, nudged apart so they never overlap.
  const ends = series.map(s => ({ s, y: sy(s.pts.at(-1)[1]) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i += 1) if (ends[i].y - ends[i - 1].y < 15) ends[i].y = ends[i - 1].y + 15;
  if (series.length > 1) {
    for (const e of ends) parts.push(`<text class="label" x="${sx(e.s.pts.at(-1)[0]) + 10}" y="${(e.y + 4).toFixed(1)}">${esc(e.s.name)}</text>`);
  }
  const data = {
    dates: series[0].pts.map(p => p[0]),
    x: series[0].pts.map(p => Number(sx(p[0]).toFixed(1))),
    rows: series.map(s => ({ name: s.name, cls: s.cls, v: s.pts.map(p => p[1]) })),
    fmt: series.map(() => 0),
  };
  const legend = series.length > 1
    ? `<ul class="legend">${series.map(s => `<li><span class="key ${s.cls}"></span>${esc(s.name)}</li>`).join('')}</ul>` : '';
  return `<figure class="chart" id="${id}">
<figcaption><h2>${esc(title)}</h2><p>${esc(subtitle)}</p>${legend}</figcaption>
<div class="plot"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}">${parts.join('')}
<line class="cross" y1="${M.t}" y2="${H - M.b}" x1="-10" x2="-10"/></svg><div class="tip" hidden></div></div>
<script type="application/json" data-for="${id}">${JSON.stringify({ ...data, fmtName: id }).replace(/</g, '\\u003c')}</script>
</figure>`;
}

function tile(label, value, note, cls = '') {
  return `<div class="tile"><div class="tile-label">${esc(label)}</div><div class="tile-value ${cls}">${esc(value)}</div><div class="tile-note">${esc(note)}</div></div>`;
}

export function renderDashboard(state, nonce) {
  const perf = state.performance ?? {};
  const nav = state.nav;
  const first = nav[0]; const last = nav.at(-1);
  const ret = k => nav.map(r => [r.date, r[k] / first[k] - 1]);
  // Spells in T-bills, from the trade list.
  const bands = [];
  let from = null;
  for (const t of [...state.trades].sort((a, b) => a.date.localeCompare(b.date))) {
    if (t.to_w === 0) from = t.date; else if (from) { bands.push([from, t.date, `In T-bills ${from} to ${t.date}`]); from = null; }
  }
  if (from) bands.push([from, last.date, `In T-bills since ${from}`]);
  const hist = (state.signal_history ?? []).filter(h => Number.isFinite(h.z));
  const k = state.signal.threshold;
  const sig = state.signal;
  const holding = state.w_market >= 0.5 ? 'Stock market' : 'T-bills';
  const stressed = sig.z >= k;
  const navChart = lineChart({
    id: 'nav', title: 'Return since inception', subtitle: `Portfolio, stock market and T-bills, ${first.date} to ${last.date}. Shaded: weeks the portfolio held T-bills.`,
    series: [
      { name: 'Portfolio', cls: 's1', pts: ret('portfolio'), width: 2.5 },
      { name: 'Market', cls: 's2', pts: ret('market') },
      { name: 'T-bills', cls: 's3', pts: ret('rf') },
    ], bands, fmt: v => pct(v, 1),
  });
  const zChart = hist.length > 1 ? lineChart({
    id: 'z', title: 'Noise z-score vs the threshold', subtitle: `Weekly Wednesday readings. The rule holds T-bills when z is at or above ${k.toFixed(1)}.`,
    series: [{ name: 'z-score', cls: 's1', pts: hist.map(h => [h.date, h.z]) }],
    ref: { value: k, label: `k = ${k.toFixed(1)}` }, fmt: v => v.toFixed(2), yTickFmt: v => v.toFixed(1),
  }) : '';
  const trades = [...state.trades].sort((a, b) => a.date.localeCompare(b.date));
  const tradeRows = trades.length
    ? trades.map(t => `<tr><td>${esc(t.date)}</td><td>${t.from_w ? 'market' : 'T-bills'} to ${t.to_w ? 'market' : 'T-bills'}</td><td class="num">${usd(t.cost)}</td></tr>`).join('')
    : '<tr><td colspan="3">No trades yet.</td></tr>';
  const sigRows = hist.slice(-12).reverse().map(h =>
    `<tr><td>${esc(h.date)}</td><td class="num">${h.noise_bp.toFixed(2)}</td><td class="num">${h.z.toFixed(2)}</td><td>${h.w_target ? 'market' : 'T-bills'}</td></tr>`).join('');
  const navRows = nav.filter((r, i) => i % 5 === 0 || i === nav.length - 1).slice(-14).reverse().map(r =>
    `<tr><td>${esc(r.date)}</td><td class="num">${usd(r.portfolio)}</td><td class="num">${usd(r.market)}</td><td class="num">${usd(r.rf)}</td></tr>`).join('');
  const rule = `k = ${k.toFixed(1)}${state.rule?.window_weeks ? `, ${state.rule.window_weeks}-week window` : ''}`;
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Noise-timed portfolio</title>
<style>
:root{color-scheme:light dark;--surface:#fff;--page:#f7f7f7;--text:#191919;--text2:#666;--grid:#e6e6e6;--rule:#d0d0d0;--s1:#257de0;--s2:#f47230;--s3:#00b894;--band:rgba(25,25,25,.07);--alert:#b3261e}
@media (prefers-color-scheme:dark){:root{--surface:#191919;--page:#101010;--text:#efefef;--text2:#9c9c9c;--grid:#2c2c2c;--rule:#3a3a3a;--s1:#338ced;--s2:#e76624;--s3:#00a888;--band:rgba(239,239,239,.09);--alert:#f2b8b5}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--text);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 48px}header h1{font-size:22px;margin:0 0 2px}header p{margin:0;color:var(--text2)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:20px 0}
.tile{background:var(--surface);border:1px solid var(--rule);border-radius:10px;padding:14px 16px}
.tile-label{color:var(--text2);font-size:13px}.tile-value{font-size:26px;font-weight:650;margin:2px 0;font-variant-numeric:tabular-nums}.tile-note{color:var(--text2);font-size:13px}
.tile-value.alert{color:var(--alert)}
.chart{background:var(--surface);border:1px solid var(--rule);border-radius:10px;padding:14px 16px 8px;margin:0 0 16px}
.chart h2{font-size:16px;margin:0}.chart figcaption p{margin:2px 0 8px;color:var(--text2);font-size:13px}
.legend{display:flex;gap:16px;list-style:none;margin:0 0 4px;padding:0;font-size:13px}.legend li{display:flex;align-items:center;gap:6px}
.key{display:inline-block;width:18px;height:0;border-top:3px solid}.key.s1{border-color:var(--s1)}.key.s2{border-color:var(--s2)}.key.s3{border-color:var(--s3)}
.plot{position:relative}svg{width:100%;height:auto;display:block}
.grid{stroke:var(--grid);stroke-width:1}.ref{stroke:var(--text2);stroke-width:1.5;stroke-dasharray:5 4}.band{fill:var(--band)}
.tick{fill:var(--text2);font-size:11px}.label{fill:var(--text);font-size:12px}.label-ref{fill:var(--text2);font-size:12px}
.line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.line.s1,.dot.s1{stroke:var(--s1)}.line.s2,.dot.s2{stroke:var(--s2)}.line.s3,.dot.s3{stroke:var(--s3)}
.dot{fill:var(--surface);stroke-width:2}.cross{stroke:var(--text2);stroke-width:1;opacity:0}
.tip{position:absolute;top:8px;pointer-events:none;background:var(--surface);border:1px solid var(--rule);border-radius:8px;padding:8px 10px;font-size:13px;box-shadow:0 2px 8px rgba(0,0,0,.15);white-space:nowrap}
.tip b{font-variant-numeric:tabular-nums}.tip .d{color:var(--text2);margin-bottom:4px}.tip .r{display:flex;align-items:center;gap:6px}
details{background:var(--surface);border:1px solid var(--rule);border-radius:10px;padding:10px 16px;margin:0 0 12px}summary{cursor:pointer;font-weight:600}
table{border-collapse:collapse;width:100%;margin-top:8px;font-size:13px}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--grid)}td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.note{color:var(--text2);font-size:13px;margin-top:20px}a{color:var(--s1)}
</style></head><body><main>
<header><h1>Noise-timed portfolio</h1>
<p>Switches between the US stock market and T-bills on a Treasury illiquidity signal. Started ${esc(state.inception.date)} with ${usd(state.inception.capital)}. Data through ${esc(state.data_date)} (published ${esc(state.as_of)}).</p></header>
<section class="tiles" aria-label="Summary">
${tile('Holding now', holding, `last rebalance ${state.last_rebalance ?? 'none'}`)}
${tile('Portfolio value', usd(last.portfolio), `${pct(perf.portfolio_return ?? last.portfolio / first.portfolio - 1)} since inception`)}
${tile('Stock market (buy and hold)', pct(perf.market_return ?? last.market / first.market - 1), `${usd(last.market)}; T-bills ${pct(perf.rf_return ?? last.rf / first.rf - 1)}`)}
${tile('Latest signal', `z = ${sig.z < 0 ? '\u2212' : ''}${Math.abs(sig.z).toFixed(2)}`, `${sig.date}, noise ${sig.noise_bp.toFixed(2)} bp; ${stressed ? 'at or above' : 'below'} k = ${k.toFixed(1)}`, stressed ? 'alert' : '')}
</section>
${navChart}
${zChart}
<details><summary>Table view: portfolio value</summary><table><thead><tr><th>Date</th><th class="num">Portfolio</th><th class="num">Market</th><th class="num">T-bills</th></tr></thead><tbody>${navRows}</tbody></table></details>
<details><summary>Table view: recent signals</summary><table><thead><tr><th>Signal date</th><th class="num">Noise (bp)</th><th class="num">z</th><th>Target</th></tr></thead><tbody>${sigRows}</tbody></table></details>
<details><summary>Trades (${trades.length})</summary><table><thead><tr><th>Date</th><th>Move</th><th class="num">Cost</th></tr></thead><tbody>${tradeRows}</tbody></table></details>
<p class="note">Rule: hold the market while the weekly noise z-score is below the threshold (${esc(rule)}), otherwise T-bills; signal at Wednesday's close, trade at the next close. One live year with a handful of trades says little about skill: in the 2006-2025 backtest almost all of the edge came from 2008 and March 2020. Simulations, not advice. The same data is available to AI agents at <a href="/.well-known/poppy.json">/.well-known/poppy.json</a> (MCP).</p>
</main>
<script nonce="${nonce}">
for (const el of document.querySelectorAll('script[type="application/json"]')) {
  const d = JSON.parse(el.textContent); const fig = document.getElementById(el.dataset.for);
  const svg = fig.querySelector('svg'), tip = fig.querySelector('.tip'), cross = fig.querySelector('.cross'), vb = svg.viewBox.baseVal;
  const fmt = d.fmtName === 'nav' ? v => (v >= 0 ? '+' : '\\u2212') + Math.abs(v * 100).toFixed(1) + '%' : v => v.toFixed(2);
  const show = clientX => {
    const r = svg.getBoundingClientRect(), x = (clientX - r.left) / r.width * vb.width;
    let i = 0; for (let j = 1; j < d.x.length; j++) if (Math.abs(d.x[j] - x) < Math.abs(d.x[i] - x)) i = j;
    cross.setAttribute('x1', d.x[i]); cross.setAttribute('x2', d.x[i]); cross.style.opacity = 1;
    tip.replaceChildren(); const head = document.createElement('div'); head.className = 'd'; head.textContent = d.dates[i]; tip.append(head);
    for (const s of d.rows) {
      const row = document.createElement('div'); row.className = 'r';
      const key = document.createElement('span'); key.className = 'key ' + s.cls; const val = document.createElement('b'); val.textContent = fmt(s.v[i]);
      const name = document.createElement('span'); name.textContent = s.name; row.append(key, val, name); tip.append(row);
    }
    tip.hidden = false; const left = d.x[i] / vb.width * r.width; tip.style.left = Math.min(left + 12, r.width - tip.offsetWidth - 4) + 'px';
  };
  svg.addEventListener('pointermove', e => show(e.clientX));
  svg.addEventListener('pointerleave', () => { tip.hidden = true; cross.style.opacity = 0; });
}
</script></body></html>`;
}
