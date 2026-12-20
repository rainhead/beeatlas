// lib/trait-sources.js: the site build fails on a trait source the publications
// register lacks (ADR 0049 decision 1).

import { describe, test, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import TOML from '@iarna/toml';
// @ts-expect-error -- lib/*.js is plain ESM; no .d.ts
import { sourceKeys, missingSources } from '../../lib/trait-sources.js';

const reasoning = {
  glossary: {},
  species: {},
  assertions: {
    'osmia integra': [
      { id: 'cane-2007#1.1', source: 'cane-2007', trait: 'nest' },
      {
        id: 'beeatlas#3',
        source: 'beeatlas',
        trait: 'nest',
        correction: { kind: 'replace', reason: 'r', overrules: { id: 'cane-2007#1.2', source: 'cane-2007' } },
      },
    ],
    'nomada bella': [{ id: 'beeatlas#1.1', source: 'beeatlas', trait: 'nesting' }],
    'osmia densa': [
      {
        id: 'beeatlas#4',
        source: 'beeatlas',
        trait: 'nest',
        correction: { kind: 'replace', reason: 'r', overrules: { id: 'old-1999#1.1', source: 'old-1999' } },
      },
    ],
  },
};

describe('trait sources against the publications register', () => {
  test('collects every source, including the source a correction overrules', () => {
    expect(sourceKeys(reasoning)).toEqual(['beeatlas', 'cane-2007', 'old-1999']);
  });

  test('names the keys the register lacks', () => {
    expect(missingSources(reasoning, { beeatlas: {}, 'cane-2007': {} })).toEqual(['old-1999']);
  });

  test('a file from before sourced assertions cites nothing', () => {
    expect(missingSources({ glossary: {}, species: {} }, {})).toEqual([]);
  });

  test('the register itself holds the atlas key', () => {
    const register = TOML.parse(readFileSync(join(__dirname, '../../content/publications.toml'), 'utf8'));
    expect(Object.hasOwn(register, 'beeatlas')).toBe(true);
    for (const [key, entry] of Object.entries(register as Record<string, any>)) {
      expect(typeof entry.citation, `${key} needs a citation`).toBe('string');
      expect(typeof entry.terms, `${key} needs its terms of use`).toBe('string');
    }
  });
});
