#!/usr/bin/env node
// Compare two origins serving the same build, path by path (ADR 0051, Stage 2, the
// trial): every file in a built _site is fetched from both, and the status,
// Cache-Control, Content-Type and the SHA-256 of the decoded body must agree. A page
// at <folder>/index.html is fetched by its folder URL too, since the site links to
// species pages that way and R2 answers them only through the zone's rewrite rule.
//
//   node scripts/compare-origins.mjs <_site> <origin A> <origin B>
//   node scripts/compare-origins.mjs ~/beeatlas-nightly/site https://beeatlas.net https://trial.beeatlas.net
//
// Run it when both origins serve the same build (compare their /data/manifest.json
// build_id first; the script refuses otherwise). Encodings are not compared: Caddy
// chooses gzip and Cloudflare Brotli, and fetch() decodes either. fly/serving-matrix.sh
// checks encodings against each origin's own policy.
//
// Exit status: 0 when every path was fetched from both and agrees, 1 otherwise.

import { createHash } from 'node:crypto';
import { readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const [site, a, b] = process.argv.slice(2);
if (!site || !a || !b) {
  console.error('usage: compare-origins.mjs <_site> <origin A> <origin B>');
  process.exit(2);
}
const origins = [a, b].map((o) => o.replace(/\/$/, ''));
const NOT_SERVED = new Set(['species-redirects.map']);
const CONCURRENCY = 16;
// Per attempt, reading the body included: a response that never ends must not hang the run.
const DEADLINE_MS = 60_000;

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [relative(site, path).split('\\').join('/')];
  });
}

const keys = walk(site).filter(
  (k) => !NOT_SERVED.has(k) && !/^data\/[^/]+-[0-9a-f]{12}\.[A-Za-z0-9]+\.(br|gz)$/.test(k),
);
const paths = keys.flatMap((k) => {
  const url = '/' + k.split('/').map(encodeURIComponent).join('/');
  return k.endsWith('/index.html') || k === 'index.html' ? [url, url.slice(0, -'index.html'.length)] : [url];
});

async function get(origin, path) {
  for (let attempt = 1; ; attempt++) {
    try {
      const res = await fetch(origin + path, { redirect: 'manual', signal: AbortSignal.timeout(DEADLINE_MS) });
      const body = Buffer.from(await res.arrayBuffer());
      return {
        status: res.status,
        cache: res.headers.get('cache-control'),
        type: res.headers.get('content-type'),
        sha: createHash('sha256').update(body).digest('hex').slice(0, 16),
      };
    } catch (err) {
      if (attempt === 3) return { status: `error: ${err.cause?.code ?? err.message}` };
      await new Promise((r) => setTimeout(r, 1000 * attempt));
    }
  }
}

const builds = await Promise.all(
  origins.map(async (o) => (await (await fetch(`${o}/data/manifest.json`, { signal: AbortSignal.timeout(DEADLINE_MS) })).json()).build_id),
);
if (!builds[0] || !builds[1]) {
  console.error(`an origin's /data/manifest.json has no build_id: ${builds.join(' and ')}`);
  process.exit(2);
}
if (builds[0] !== builds[1]) {
  console.error(`the origins serve different builds: ${builds.join(' and ')}`);
  process.exit(2);
}
console.log(`build ${builds[0]}: ${paths.length} paths from ${keys.length} files`);

const differences = [];
const failures = [];
let next = 0;
async function worker() {
  while (next < paths.length) {
    const path = paths[next++];
    const [x, y] = await Promise.all(origins.map((o) => get(o, path)));
    if (typeof x.status !== 'number' || typeof y.status !== 'number') {
      failures.push(`${path}: ${x.status} | ${y.status}`);
      continue;
    }
    const fields = ['status', 'cache', 'type', 'sha'].filter((f) => x[f] !== y[f]);
    if (fields.length) differences.push({ path, fields, x, y });
  }
}
await Promise.all(Array.from({ length: CONCURRENCY }, worker));

// Group by which fields differ and how, so that one cause reads as one line.
const groups = new Map();
for (const d of differences) {
  const sig = d.fields.map((f) => (f === 'sha' ? 'body' : `${f}: ${d.x[f]} | ${d.y[f]}`)).join('; ');
  if (!groups.has(sig)) groups.set(sig, []);
  groups.get(sig).push(d.path);
}
for (const [sig, list] of [...groups].sort((p, q) => q[1].length - p[1].length)) {
  console.log(`\n${list.length} paths differ in ${sig}`);
  for (const p of list.slice(0, 5)) console.log(`  ${p}`);
  if (list.length > 5) console.log(`  … and ${list.length - 5} more`);
}
console.log(`\n${differences.length} of ${paths.length} paths differ (${origins[0]} | ${origins[1]})`);
if (failures.length) {
  console.log(`${failures.length} paths could not be fetched, so were not compared:`);
  for (const f of failures.slice(0, 10)) console.log(`  ${f}`);
}
// exitCode, not exit(): exit() can drop a long report still being written to a pipe.
process.exitCode = differences.length || failures.length ? 1 : 0;
