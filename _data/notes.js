// Notes for the species pages (ADR 0051). Each note is a Markdown file in
// content/notes/, written by hand and committed; this loader turns the folder into
// a Record<canonical_name, Note[]>, newest first, where each Note is
//   { id, html, byline: { display_name, login, collector_url|null }, created, updated }
//
// A file is TOML front matter between `+++` lines, then the note in Markdown:
//
//   +++
//   species = "bombus vosnesenskii"     # the species' canonical_name, lower case
//   author = "rainhead"                 # the author's iNaturalist login
//   created = "2026-08-01T01:30:30"     # when it was written, UTC, no zone
//   updated = "2026-09-02T10:00:00"     # optional: when it was last changed
//   +++
//
//   One of our least-variable Bumble Bees.
//
// The file's name is free; by convention it is the species with hyphens, and a
// second note on the same species adds -2. The name is the note's id.
//
// Markdown is rendered here, at build time, with raw HTML off. A byline is the
// author's display name from collectors.json, as the collector pages show it, or
// "@login" when the author has no collector page (the same resolution the old
// notes harvest used; feedback_reuse_display_name_resolution).
//
// Dates are UTC, written as YYYY-MM-DDTHH:MM:SS with optional fractions of a second
// and no zone, as the notes store wrote them; in that one format, text order is time
// order, which is how notes are sorted, newest first.
//
// A note whose species has no species page (not in species.json, or a genus row
// there) fails the build, so that a typo cannot quietly hide a note. When
// species.json is absent (`pnpm test` on a clean checkout), that check is skipped.
//
// Default-export ONLY: Eleventy 3 auto-unwraps the default export of a
// _data/*.js file iff the module has no other named exports (same pitfall as
// _data/photos.js).

import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, basename } from 'node:path';
import TOML from '@iarna/toml';
import MarkdownIt from 'markdown-it';
import { buildDataDir } from '../lib/build-data-dir.js';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, '..');
const notesDir = join(repoRoot, 'content', 'notes');
const dataDir = buildDataDir(repoRoot);

const md = new MarkdownIt({ html: false });

function readJson(path) {
  return existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : null;
}

const collectors = new Map(
  (readJson(join(dataDir, 'collectors.json')) ?? []).map((c) => [c.login, c.display_name]),
);
const species = readJson(join(dataDir, 'species.json'));
// The rows that get a species page: those with an epithet (_data/species.js's speciesList).
const knownSpecies = species
  ? new Set(species.filter((s) => s.specific_epithet !== null).map((s) => s.canonical_name))
  : null;
const DATE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/;

// The format, and a real moment: JavaScript rolls 2026-02-30 over into March, so a
// date that does not exist reads back differently.
function isDate(value) {
  if (!DATE.test(value)) return false;
  const moment = new Date(`${value.slice(0, 19)}Z`);
  return !Number.isNaN(moment.getTime()) && moment.toISOString().slice(0, 19) === value.slice(0, 19);
}

function byline(login) {
  const displayName = collectors.get(login);
  return displayName
    ? { display_name: displayName, login, collector_url: `/collectors/${login}/index.html` }
    : { display_name: `@${login}`, login, collector_url: null };
}

function parse(path) {
  const text = readFileSync(path, 'utf8');
  const match = /^\+\+\+\r?\n([\s\S]*?)\r?\n\+\+\+\r?\n([\s\S]*)$/.exec(text);
  if (!match) throw new Error(`${path}: a note starts with TOML front matter between +++ lines`);
  let front;
  try {
    front = TOML.parse(match[1]);
  } catch (err) {
    throw new Error(`${path}: front matter is not valid TOML: ${err.message}`);
  }
  for (const field of ['species', 'author', 'created']) {
    if (typeof front[field] !== 'string' || front[field] === '') {
      throw new Error(`${path}: front matter needs ${field} as a string`);
    }
  }
  if (front.updated !== undefined && typeof front.updated !== 'string') {
    throw new Error(`${path}: updated, when given, is a string`);
  }
  for (const field of ['created', 'updated']) {
    if (front[field] !== undefined && !isDate(front[field])) {
      throw new Error(`${path}: ${field} must be YYYY-MM-DDTHH:MM:SS in UTC, with no zone`);
    }
  }
  if (knownSpecies && !knownSpecies.has(front.species)) {
    throw new Error(`${path}: "${front.species}" has no species page (not a species in species.json)`);
  }
  return {
    species: front.species,
    note: {
      id: basename(path, '.md'),
      html: md.render(match[2].trim()),
      byline: byline(front.author),
      created: front.created,
      updated: front.updated ?? front.created,
    },
  };
}

const result = {};
if (existsSync(notesDir)) {
  for (const file of readdirSync(notesDir).sort()) {
    if (!file.endsWith('.md')) continue;
    const { species: name, note } = parse(join(notesDir, file));
    (result[name] ??= []).push(note);
  }
  for (const list of Object.values(result)) {
    list.sort((a, b) => b.created.localeCompare(a.created));
  }
}

export default result;
