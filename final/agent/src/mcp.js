// The MCP server: eight read-only tools over the portfolio state in R2.
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { CfWorkerJsonSchemaValidator } from '@modelcontextprotocol/sdk/validation/cfworker';
import { z } from 'zod';
import {
  ToolError, decideAllocation, getCurrentAllocation, getHistory, getReturnToDate, getSignal,
} from './portfolio.js';
import { explainSignal, getBacktestStats, whatIf } from './whatif.js';

export const SERVER_INFO = { name: 'noise-portfolio', version: '1.0.0' };

const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD');
const READ_ONLY = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false };

export const INSTRUCTIONS = `Read-only data about a live portfolio (started 2026-01-02 with $1,000,000) that switches between the US stock market and 3-month T-bills using a Treasury market "noise" illiquidity signal (Hu, Pan & Wang 2013). High noise means stressed, illiquid Treasury markets. Every answer states as_of (when the state was published) and data_date (the last market close it covers). None of these tools trade. explain_signal explains a z-score; what_if and get_backtest_stats are BACKTEST simulations, not live results. get_signal and get_history can also return a clearly labelled BACKTEST (simulated, not live) for 2006-2025 when asked about a date before the live start.`;

export const TOOLS = [
  {
    name: 'get_signal',
    fn: getSignal,
    description: 'Get the Treasury noise illiquidity signal: noise in basis points, its z-score, the threshold, and a one-line plain-English reading. Use this to answer "what is the signal / is the market stressed?". Omit date for the latest signal; give a date for the signal on or before that day. Dates from 2006 to 2025 return a simulated BACKTEST signal and weight, labelled source: backtest.',
    inputSchema: { date: isoDate.optional().describe('Date to look up, YYYY-MM-DD. Omit for the latest.') },
  },
  {
    name: 'decide_allocation',
    fn: decideAllocation,
    description: 'Apply the live allocation rule (binary: market when z is below k, otherwise T-bills) to the signal and report the target stock-market and T-bill weights, the reason, and whether that differs from current holdings, plus the next scheduled signal and trade dates. Use this for "what should the portfolio hold?" or "will it switch?". It does NOT place trades; a separate daily job does.',
    inputSchema: { date: isoDate.optional().describe('Apply the rule to the signal on or before this date, YYYY-MM-DD. Omit for the latest.') },
  },
  {
    name: 'get_current_allocation',
    fn: getCurrentAllocation,
    description: 'Get what the portfolio holds now: market weight w_market and T-bill weight w_rf, the last rebalance date, the last trade, and the latest portfolio value. Use this for "what are we holding right now?".',
    inputSchema: {},
  },
  {
    name: 'get_return_to_date',
    fn: getReturnToDate,
    description: 'Get performance: cumulative and annualized return, annualized volatility, Sharpe ratio and maximum drawdown for the portfolio, the stock market and T-bills, from inception (or from a since date) to the latest data. Use this for "how has it done?" or "did it beat the market?".',
    inputSchema: { since: isoDate.optional().describe('Measure from the close of this date, YYYY-MM-DD. Omit to measure from inception.') },
  },
  {
    name: 'get_history',
    fn: getHistory,
    description: 'Get the raw daily values (portfolio, market and T-bill account in dollars) and the trades between two dates, inclusive. Use this when the user wants the time series, a chart, or the list of trades.',
    inputSchema: {
      start: isoDate.optional().describe('First date, YYYY-MM-DD. Defaults to inception. A start before inception also returns the labelled BACKTEST series.'),
      end: isoDate.optional().describe('Last date, YYYY-MM-DD. Defaults to the latest data date.'),
    },
  },
  {
    name: 'explain_signal',
    fn: explainSignal,
    description: 'Explain a signal: the noise reading, the trailing-window mean and standard deviation behind its z-score, the noise level at which the rule would move to T-bills, and how far the reading is from it. Use this for "why is z what it is?" or "how close are we to switching?". Omit date for the latest signal.',
    inputSchema: { date: isoDate.optional().describe('Signal on or before this date, YYYY-MM-DD. Omit for the latest.') },
  },
  {
    name: 'what_if',
    fn: whatIf,
    description: 'BACKTEST ONLY. Re-run the weekly binary rule on the 1990-2025 history with a different threshold k, z-window (weeks) or trading cost, and compare with the live rule, the frozen T8 rule and buy-and-hold. Train and test results are returned for each. Use it to explore sensitivity; the answer is a simulation, not a forecast, and picking the best variant after the fact is data mining.',
    inputSchema: {
      k: z.number().optional().describe('z-score threshold, 0.25 to 4. Default: the live rule\'s k.'),
      window_weeks: z.number().optional().describe('Trailing window of weekly samples for z, 8 to 260. Default: the live rule\'s window.'),
      cost_bp: z.number().optional().describe('Transaction cost in basis points per unit of turnover, 0 to 100. Default 5.'),
    },
  },
  {
    name: 'get_backtest_stats',
    fn: getBacktestStats,
    description: 'BACKTEST ONLY. The backtest comparison table for the weekly binary rule (live 52-week window, 104-week, and the frozen T8 window) with Sharpe, drawdown, switches and a significance test against buy-and-hold, plus plain-language caveats about how thin the evidence is.',
    inputSchema: {},
  },
];

// loadState: async () => validated state.json. Called on each tool call.
export function createMcpServer(loadState) {
  const server = new McpServer(SERVER_INFO, {
    instructions: INSTRUCTIONS,
    jsonSchemaValidator: new CfWorkerJsonSchemaValidator(),
  });
  for (const tool of TOOLS) {
    server.registerTool(tool.name, {
      title: tool.name.replaceAll('_', ' '),
      description: tool.description,
      inputSchema: tool.inputSchema,
      annotations: READ_ONLY,
    }, async args => {
      try {
        const result = tool.fn(await loadState(), args ?? {});
        return { content: [{ type: 'text', text: JSON.stringify(result, null, 2) }], structuredContent: result };
      } catch (error) {
        const message = error instanceof ToolError || /^state\.json/.test(error.message)
          ? error.message
          : 'The portfolio state could not be read. Try again later.';
        return { isError: true, content: [{ type: 'text', text: message }] };
      }
    });
  }
  return server;
}
