// The last step of `npm run build`: a brotli copy beside every text file of
// the build, which scripts/serve_dashboard.py sends to a client that takes
// it. Quality 11 is too slow for a request and costs the build a fraction of
// a second.
//
// The server skips a copy older than its file. These are written after the
// build, so each is newer than what it copies, and `astro build` empties
// dist/ first, so none is left over from the build before.
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { extname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { brotliCompressSync, constants } from 'node:zlib';

const TYPES = new Set(['.html', '.js', '.css', '.svg', '.json']);
const dist = process.argv[2] || fileURLToPath(new URL('../dist', import.meta.url));

let before = 0;
let after = 0;
for (const entry of readdirSync(dist, { recursive: true, withFileTypes: true })) {
  if (!entry.isFile() || !TYPES.has(extname(entry.name))) continue;
  const file = join(entry.parentPath, entry.name);
  const body = readFileSync(file);
  const copy = brotliCompressSync(body, {
    params: { [constants.BROTLI_PARAM_QUALITY]: 11, [constants.BROTLI_PARAM_SIZE_HINT]: body.length },
  });
  writeFileSync(`${file}.br`, copy);
  before += body.length;
  after += copy.length;
}
console.log(`brotli copies: ${before} -> ${after} bytes`);
