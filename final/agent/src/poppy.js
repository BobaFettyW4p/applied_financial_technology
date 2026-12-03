// The Poppy discovery document and shared constants. Kept out of src/index.js because a Worker's
// entry module may export only handlers.

export const STATE_KEY = 'state.json';
export const BACKTEST_KEY = 'backtest.json'; // optional: simulated 2006-2025 history, labelled backtest
export const MCP_PATH = '/mcp';
export const ORGANIZATION_NAME = 'Noise-Timed Portfolio';
const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]']);

// Plain HTTP is allowed only on loopback, for `wrangler dev`.
export const isLoopback = url => LOOPBACK.has(url.hostname);

// The /.well-known/poppy.json document for the host that received the request.
export function buildPoppy(url) {
  // url.host is lowercase and omits the scheme's default port, so it is the serving host
  // "with its port when that isn't 443" (spec 3.1) for HTTPS requests.
  const origin = `${isLoopback(url) ? url.protocol : 'https:'}//${url.host}`;
  return {
    protocol_version: '1.0',
    organization: { name: ORGANIZATION_NAME, domain: url.host },
    apis: [{
      type: 'mcp',
      url: `${origin}${MCP_PATH}`,
      description: 'Read-only MCP server for a live portfolio that switches between US stocks and T-bills on a Treasury noise illiquidity signal: current signal, the rule\'s target allocation, current holdings, returns and risk since inception, and daily history.',
    }],
  };
}
