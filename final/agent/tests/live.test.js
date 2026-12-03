// Round trip against a running worker with the official MCP client.
// Start `npm run dev` (after `npm run data:local`), then: npm run test:live
// Skipped unless MCP_URL is set, so `npm test` needs no server.
import assert from 'node:assert/strict';
import test from 'node:test';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';

const base = process.env.MCP_URL;

test('live worker: poppy.json and MCP round trip', { skip: !base && 'set MCP_URL to run' }, async () => {
  const poppyRes = await fetch(`${base}/.well-known/poppy.json`, { headers: { 'Poppy-Version': '1.0' } });
  assert.equal(poppyRes.status, 200);
  const poppy = await poppyRes.json();
  assert.equal(poppy.organization.domain, new URL(base).host);
  const mcpUrl = poppy.apis.find(a => a.type === 'mcp').url;
  assert.equal(mcpUrl, `${base}/mcp`);

  const client = new Client({ name: 'live-test', version: '1.0.0' });
  const transport = new StreamableHTTPClientTransport(new URL(mcpUrl), {
    requestInit: { headers: { 'Poppy-Session': 'eyJhbGciOiJFUzI1NiJ9.e30.unverified', 'Poppy-Version': '1.0' } },
  });
  await client.connect(transport);
  const { tools } = await client.listTools();
  assert.equal(tools.length, 5);
  const result = await client.callTool({ name: 'get_signal', arguments: {} });
  assert.notEqual(result.isError, true);
  assert.ok(result.structuredContent.as_of && result.structuredContent.data_date);
  const ret = await client.callTool({ name: 'get_return_to_date', arguments: {} });
  assert.ok(Number.isFinite(ret.structuredContent.portfolio.cumulative_return));
  await client.close();
});
