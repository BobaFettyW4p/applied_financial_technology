// Upload state.json to the R2 bucket in wrangler.jsonc. Pattern copied from
// assignment_5/scripts/upload_data.mjs.
//   node scripts/upload_state.mjs --local  [file]   writes to this computer's local R2 only
//   node scripts/upload_state.mjs --remote [file]   writes to Cloudflare
// file defaults to final/agent/state.json (T11's output) if it exists, else stub/state.json.
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { validateState } from '../src/portfolio.js';
import { STATE_KEY } from '../src/poppy.js';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const [mode, fileArg] = process.argv.slice(2);
if (!['--local', '--remote'].includes(mode) || process.argv.length > 4) {
  throw new Error('Choose --local or --remote, then optionally a file. Example: npm run data:local');
}
const real = resolve(root, 'state.json');
const file = fileArg ? resolve(fileArg) : existsSync(real) ? real : resolve(root, 'stub/state.json');
const state = validateState(JSON.parse(readFileSync(file, 'utf8')));
const parsed = JSON.parse(readFileSync(resolve(root, 'wrangler.jsonc'), 'utf8').replace(/^\s*\/\/.*$/gm, ''));
const bucket = parsed.r2_buckets[0].bucket_name;

const wrangler = resolve(root, 'node_modules/wrangler/bin/wrangler.js');
const args = [wrangler, 'r2', 'object', 'put', `${bucket}/${STATE_KEY}`,
  '--file', file, '--content-type', 'application/json', mode];
if (mode === '--local') args.push('--persist-to', resolve(root, '.wrangler/state'));
console.log(`Uploading ${file} (data_date ${state.data_date}${state.note ? ', STUB' : ''}) to ${mode === '--local' ? 'local R2' : 'Cloudflare R2'} as ${bucket}/${STATE_KEY}`);
const result = spawnSync(process.execPath, args, { cwd: root, stdio: 'inherit' });
if (result.error) throw result.error;
process.exit(result.status ?? 1);
