// Upload state.json to the R2 bucket in wrangler.jsonc. Pattern copied from
// assignment_5/scripts/upload_data.mjs.
//   node scripts/upload_state.mjs --local  [file]   writes to this computer's local R2 only
//   node scripts/upload_state.mjs --remote [file]   writes to Cloudflare
// file defaults to final/agent/state.json (T11's output) if it exists, else stub/state.json.
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { validateBacktest, validateState } from '../src/portfolio.js';
import { BACKTEST_KEY, STATE_KEY } from '../src/poppy.js';
import { WHATIF_KEY, validateWhatIf } from '../src/whatif.js';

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
if (result.status !== 0) process.exit(result.status ?? 1);

// Optional: the labelled backtest history (python final/backtest/export_backtest.py writes it).
const btFile = resolve(root, 'backtest.json');
if (!fileArg && existsSync(btFile)) {
  const bt = validateBacktest(JSON.parse(readFileSync(btFile, 'utf8')));
  const btArgs = [wrangler, 'r2', 'object', 'put', `${bucket}/${BACKTEST_KEY}`,
    '--file', btFile, '--content-type', 'application/json', mode];
  if (mode === '--local') btArgs.push('--persist-to', resolve(root, '.wrangler/state'));
  console.log(`Uploading ${btFile} (BACKTEST ${bt.start} to ${bt.end}) as ${bucket}/${BACKTEST_KEY}`);
  const r2 = spawnSync(process.execPath, btArgs, { cwd: root, stdio: 'inherit' });
  if (r2.error) throw r2.error;
  if (r2.status !== 0) process.exit(r2.status ?? 1);
}

// Optional: the what_if data (python final/backtest/export_backtest.py writes it).
const wiFile = resolve(root, 'whatif_data.json');
if (!fileArg && existsSync(wiFile)) {
  const wi = validateWhatIf(JSON.parse(readFileSync(wiFile, 'utf8')));
  const wiArgs = [wrangler, 'r2', 'object', 'put', `${bucket}/${WHATIF_KEY}`,
    '--file', wiFile, '--content-type', 'application/json', mode];
  if (mode === '--local') wiArgs.push('--persist-to', resolve(root, '.wrangler/state'));
  console.log(`Uploading ${wiFile} (BACKTEST data ${wi.start} to ${wi.end}) as ${bucket}/${WHATIF_KEY}`);
  const r3 = spawnSync(process.execPath, wiArgs, { cwd: root, stdio: 'inherit' });
  if (r3.error) throw r3.error;
  process.exit(r3.status ?? 1);
}
