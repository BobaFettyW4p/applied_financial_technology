// Poppy (Personal Agent Protocol 1.0) service for the noise-timed portfolio.
//   GET  /.well-known/poppy.json  discovery document, built from the request host
//   POST /mcp                     MCP over Streamable HTTP, stateless, JSON responses
// Signed-out access only: no issuer, no sign-in, no cookies. The Poppy-Session and Poppy-Version
// headers are accepted and ignored, because no tool uses Session identity or state (spec 5.3, 7).
import { WebStandardStreamableHTTPServerTransport } from '@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js';
import { renderDashboard } from './dashboard.js';
import { createMcpServer } from './mcp.js';
import { validateBacktest, validateState } from './portfolio.js';
import { validateWhatIf, WHATIF_KEY } from './whatif.js';
import { BACKTEST_KEY, MCP_PATH, ORGANIZATION_NAME, STATE_KEY, buildPoppy, isLoopback } from './poppy.js';

// Parameter names that would carry a token or Session JWT. Spec 5.6: never accepted in a URL.
const TOKEN_PARAMS = new Set(['access_token', 'token', 'id_token', 'refresh_token', 'poppy_session', 'poppy-session', 'session']);

function json(body, status = 200, headers = {}) {
  return new Response(JSON.stringify(body, null, 2), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'x-content-type-options': 'nosniff', ...headers },
  });
}

async function loadState(env) {
  const object = await env.NOISE_BUCKET.get(STATE_KEY);
  if (!object) throw new Error('state.json is missing from storage. Upload it with npm run data:local or data:remote.');
  const state = validateState(await object.json());
  // The backtest history is optional. A missing or invalid file must never break the live tools.
  try {
    const bt = await env.NOISE_BUCKET.get(BACKTEST_KEY);
    if (bt) state.backtest = validateBacktest(await bt.json());
  } catch { /* serve live data only */ }
  try {
    const wi = await env.NOISE_BUCKET.get(WHATIF_KEY);
    if (wi) state.whatif = validateWhatIf(await wi.json());
  } catch { /* what_if and get_backtest_stats then say the data is not loaded */ }
  return state;
}

async function handleMcp(request, env) {
  const server = createMcpServer(() => loadState(env));
  const transport = new WebStandardStreamableHTTPServerTransport({
    sessionIdGenerator: undefined, // stateless: every POST stands alone
    enableJsonResponse: true,
  });
  await server.connect(transport);
  const response = await transport.handleRequest(request);
  const headers = new Headers(response.headers);
  headers.set('cache-control', 'no-store');
  return new Response(response.body, { status: response.status, headers });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.protocol !== 'https:' && !isLoopback(url)) {
      if (request.method === 'GET' || request.method === 'HEAD') {
        url.protocol = 'https:';
        return Response.redirect(url.toString(), 308);
      }
      return json({ error: 'invalid_request', error_description: 'Use HTTPS.' }, 400);
    }
    for (const name of url.searchParams.keys()) {
      if (TOKEN_PARAMS.has(name.toLowerCase())) {
        return json({ error: 'invalid_request', error_description: 'Tokens and Session JWTs are never accepted in URLs.' }, 400);
      }
    }

    if (url.pathname === '/.well-known/poppy.json') {
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        return json({ error: 'method_not_allowed' }, 405, { allow: 'GET, HEAD' });
      }
      const response = json(buildPoppy(url), 200, {
        'cache-control': 'public, max-age=300',
        'access-control-allow-origin': '*',
      });
      return request.method === 'HEAD' ? new Response(null, response) : response;
    }

    if (url.pathname === MCP_PATH) {
      // Stateless server: no standalone SSE stream (GET) and no sessions to delete (DELETE).
      if (request.method !== 'POST') {
        return json({ jsonrpc: '2.0', error: { code: -32000, message: 'Method not allowed. Send MCP messages with POST.' }, id: null },
          405, { allow: 'POST' });
      }
      try {
        return await handleMcp(request, env);
      } catch {
        return json({ jsonrpc: '2.0', error: { code: -32603, message: 'Internal error' }, id: null }, 500);
      }
    }

    if (url.pathname === '/dashboard') {
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        return json({ error: 'method_not_allowed' }, 405, { allow: 'GET, HEAD' });
      }
      let state;
      try {
        state = await loadState(env);
      } catch {
        return json({ error: 'unavailable', error_description: 'The portfolio state could not be read.' }, 503);
      }
      const nonce = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16))));
      const response = new Response(request.method === 'HEAD' ? null : renderDashboard(state, nonce), {
        headers: {
          'content-type': 'text/html; charset=utf-8',
          'cache-control': 'public, max-age=300',
          'x-content-type-options': 'nosniff',
          'content-security-policy': `default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-${nonce}'; base-uri 'none'; form-action 'none'`,
        },
      });
      return response;
    }

    if (url.pathname === '/' && (request.method === 'GET' || request.method === 'HEAD')) {
      return json({
        service: ORGANIZATION_NAME,
        discovery: '/.well-known/poppy.json',
        mcp: MCP_PATH,
        dashboard: '/dashboard',
        note: 'Agent-facing service. Connect an MCP client to the mcp path with the Streamable HTTP transport.',
      });
    }

    return json({ error: 'not_found' }, 404);
  },
};
