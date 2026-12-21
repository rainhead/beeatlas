// Loader contract tests for _data/notes.js, which reads the notes in content/notes/
// (ADR 0051) and exports a Record<canonical_name, Note[]>.

import { describe, test, expect } from 'vitest';
// @ts-expect-error -- _data/*.js is plain ESM consumed by Eleventy; no .d.ts
import notes from '../../_data/notes.js';

describe('_data/notes.js', () => {
  test('default export is an object (not null, not array)', () => {
    expect(notes).toBeDefined();
    expect(typeof notes).toBe('object');
    expect(notes).not.toBeNull();
    expect(Array.isArray(notes)).toBe(false);
  });

  test('reads the committed notes', () => {
    expect(Object.keys(notes).length).toBeGreaterThan(0);
  });

  test('each entry value is an array of Note objects (D-13 shape)', () => {
    for (const [canonicalName, entries] of Object.entries(notes as Record<string, any>)) {
      expect(Array.isArray(entries), `${canonicalName}: value must be an array`).toBe(true);
      for (const note of entries as any[]) {
        expect(typeof note.id, `${canonicalName}: note.id must be string`).toBe('string');
        expect(typeof note.html, `${canonicalName}: note.html must be string`).toBe('string');
        expect(typeof note.created, `${canonicalName}: note.created must be string`).toBe('string');
        expect(typeof note.updated, `${canonicalName}: note.updated must be string`).toBe('string');
        expect(typeof note.byline, `${canonicalName}: note.byline must be object`).toBe('object');
        expect(typeof note.byline.login, `${canonicalName}: byline.login must be string`).toBe('string');
        expect(
          note.byline.display_name === null || typeof note.byline.display_name === 'string',
          `${canonicalName}: byline.display_name must be string or null`,
        ).toBe(true);
        expect(
          note.byline.collector_url === null || typeof note.byline.collector_url === 'string',
          `${canonicalName}: byline.collector_url must be string or null`,
        ).toBe(true);
      }
    }
  });
});
