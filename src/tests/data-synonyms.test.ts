// The renames the pipeline takes from iNaturalist come from the export, not from a dbt
// seed (ADR 0052): the nightly sends the export with its build, so a new rename cannot
// make the build differ from the checkout it is published to.
import { describe, test, expect, beforeEach, afterEach, vi } from 'vitest';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const priorExportDir = process.env.EXPORT_DIR;
let dir: string;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'synonyms-'));
  writeFileSync(join(dir, 'species.json'), JSON.stringify([{
    scientificName: 'Testbee newname', canonical_name: 'testbee newname', slug: 'Testbee/newname',
    genus: 'Testbee', specific_epithet: 'newname', on_checklist: true,
    occurrence_count: 1, specimen_count: 1, inat_obs_count: 0,
  }]));
  writeFileSync(join(dir, 'seasonality.json'), '{}');
  writeFileSync(join(dir, 'higher_taxa.json'), '[]');
  // _data/ modules read their files when imported, so each test imports them afresh.
  process.env.EXPORT_DIR = dir;
  vi.resetModules();
});

afterEach(() => {
  if (priorExportDir === undefined) delete process.env.EXPORT_DIR;
  else process.env.EXPORT_DIR = priorExportDir;
  rmSync(dir, { recursive: true, force: true });
  vi.restoreAllMocks();
});

// @ts-expect-error -- _data/*.js is plain ESM consumed by Eleventy; no .d.ts
const redirects = async () => (await import('../../_data/synonyms.js')).default.redirects;

describe('_data/synonyms.js', () => {
  test('a rename in the export redirects the old species URL', async () => {
    writeFileSync(join(dir, 'auto_synonyms.csv'),
      'synonym,accepted_name,source\ntestbee oldname,testbee newname,inat-inactive-remap:1\n');
    expect(await redirects()).toEqual([{
      fromSlug: 'Testbee/oldname', fromName: 'Testbee oldname',
      toSlug: 'Testbee/newname', toName: 'Testbee newname',
      reason: 'inat-inactive-remap:1',
    }]);
  });

  test('an export without the file still renders, and says what is missing', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(await redirects()).toEqual([]);
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('auto_synonyms.csv'));
  });

  test('no generated synonyms file sits among the seeds the build receipt hashes', () => {
    expect(existsSync(join(ROOT, 'data/dbt/seeds/auto_synonyms.csv'))).toBe(false);
  });
});
