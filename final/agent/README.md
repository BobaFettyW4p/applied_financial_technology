# Noise portfolio agent service (T10)

An agent-facing service for the noise-timed portfolio, following the
[Personal Agent Protocol ("Poppy") 1.0](https://personalagentprotocol.org/docs/1.0/spec). It runs
on a Cloudflare Worker and has two parts:

- `GET /.well-known/poppy.json`: the discovery document. It is built from the request host, so
  `organization.domain` always matches the host that serves it (with the port when not 443).
- `POST /mcp`: a read-only MCP server (Streamable HTTP, stateless, JSON responses; MCP 2025-06-18
  and 2025-11-25) that reads `state.json` from R2.

It offers signed-out access only: no `auth`, no sign-in, no cookies. Agents can send
`Poppy-Session` and `Poppy-Version`. They aren't required or verified, because no tool uses Session
identity or state (spec 5.3 and 7). Tokens in a URL query are refused with 400. There is no rate
limit; if one is added, answer 429 with `Retry-After`.

**Data.** `stub/state.json` is SYNTHETIC (see its `note` field), made by `npm run stub`
(`scripts/make_stub.mjs`, seeded). T11 writes the real `final/agent/state.json`; the upload script
prefers that file when it exists.

**Storage.** A new R2 bucket, `noise-portfolio-data`, separate from assignment 5's
`treasury-pricing-data`, on the same Cloudflare account. The object key is `state.json`.

**Backtest history (optional).** `python final/backtest/export_backtest.py` writes
`final/agent/backtest.json`: daily 2006-2025 signals (noise_bp, z, held weight), a simulated $1M
portfolio vs market vs T-bills, and the 60 trades, from the authors' series and the frozen weekly
binary rule (gross of costs). `npm run data:local|data:remote` uploads it to R2 as `backtest.json`
when it exists. The Worker uses it only for dates before the live start: `get_signal(date)` returns it
with `source: "backtest"`, `get_history(start before 2026-01-02)` adds `backtest_nav` and
`backtest_trades` next to the live rows, and `decide_allocation` refuses backtest dates. Every such
answer says BACKTEST, not live. A missing or invalid `backtest.json` is ignored.

**Dashboard:** `GET /dashboard` serves a self-contained HTML page (inline SVG, no external requests, nonce CSP) rendered from the same `state.json`: holding, value, return vs market and T-bills with the T-bill weeks shaded, z-score vs the threshold, table views and the trade list (`src/dashboard.js`).

`final/agent/whatif_data.json` (`uv run python final/backtest/export_backtest.py` writes it with `backtest.json`) holds the authors' daily noise and market / T-bill returns for `what_if`; `npm run data:*` uploads it as `whatif_data.json`. Without it, `what_if` and `get_backtest_stats` say the data is not loaded and the other tools are unaffected. `tests/whatif.test.js` checks the JavaScript rule against the Python T9b numbers.

## Tools

| Tool | Answers |
|---|---|
| `get_signal(date?)` | noise_bp, z, threshold and a one-line reading, latest or on/before `date` |
| `decide_allocation(date?)` | target `w_market`/`w_rf` from the frozen rule named by `state.strategy` (`binary` live, `binary_z` stub), the reason, whether it differs from holdings, next signal and trade dates. It never trades |
| `get_current_allocation()` | weights, last rebalance, last trade, portfolio value |
| `get_return_to_date(since?)` | cumulative and annualized return, annualized vol, Sharpe (vs rf), max drawdown for portfolio, market and rf |
| `get_history(start?, end?)` | the nav rows and trades between two dates |
| `explain_signal(date?)` | noise, trailing-window mean and sd, z, the noise level that triggers T-bills and the headroom |
| `what_if(k?, window_weeks?, cost_bp?)` | BACKTEST: re-runs the weekly binary rule on 1990-2025 with other settings, next to the live rule, the frozen T8 rule and buy-and-hold. Needs `whatif_data.json` |
| `get_backtest_stats()` | BACKTEST: the window-comparison table (T9b) with caveats. Needs `whatif_data.json` |

Every answer includes `as_of` and `data_date`. Two rules are known (`RULES` in
`src/portfolio.js`), picked by `state.strategy`:

- `binary` (T8's frozen rule, used by the real `state.json`): w_market = 1 if z < k, else 0, so
  z == k means T-bills, exactly as in `final/backtest/strategy.py`.
- `binary_z` (the stub's): w_market = 0 when z > threshold, else 1.

The schedule follows `state.schedule`: `monthly` (the live portfolio; signal at the month's last
FedInvest price date, trade at the next trading day's close) or weekly by default (signal at
Wednesday close, trade at Thursday close, next trading day if that is a holiday).

**Daily job (T11).** `uv run python final/agent/daily_run.py` (from the repo root) updates
`state.json`; `--backfill 2026-01-02` rebuilds it from inception and `--upload local` then runs
`npm run data:local`. See `final/reports/t11_daily_run.md`. `get_signal(date)` and `decide_allocation(date)` for past dates use the
optional `signal_history` list in `state.json` (see `final/PLAN.md`).

## Local development

```sh
cd final/agent
npm ci
npm run data:local      # upload stub/state.json (or state.json) to local R2 in .wrangler/state
npm run dev             # http://127.0.0.1:8787
```

Then:

```sh
curl http://127.0.0.1:8787/.well-known/poppy.json
npm run test:live       # MCP client round trip against the running worker
```

Connect Claude Code to the local server:

```sh
claude mcp add --transport http noise-portfolio http://127.0.0.1:8787/mcp
```

Locally, `poppy.json` lists an `http://` MCP URL because the host is loopback. Anywhere else the
Worker lists `https://` URLs and redirects plain-HTTP GETs to HTTPS.

## Tests

```sh
npm test
```

`tests/worker.test.js` runs the Worker in Node with a fake R2 bucket: each tool on the stub, the
poppy.json fields and domain matching, Poppy headers accepted, tokens in URLs refused, and an MCP
initialize, tools/list and tools/call round trip. `tests/live.test.js` uses the official MCP client
against a running worker and is skipped unless `MCP_URL` is set (`npm run test:live` sets it).

To check a deployed `poppy.json` with the Poppy kit's validator, download the kit from
<https://personalagentprotocol.org/kit/company> and run
`node <kit>/validate/index.ts check https://<your-host> --milestone interfaces`.

## Deploy (needs the Cloudflare account owner)

```sh
cd final/agent
npx wrangler login
npx wrangler r2 bucket create noise-portfolio-data   # once
npm run data:remote                                    # upload state.json (or the stub)
npm run deploy
```

The service is then at `https://noise-portfolio-agent.<account-subdomain>.workers.dev`. Check
`/.well-known/poppy.json` there and connect a client with
`claude mcp add --transport http noise-portfolio https://<host>/mcp`.
For a custom domain, add a route in `wrangler.jsonc`; poppy.json follows the host automatically.
