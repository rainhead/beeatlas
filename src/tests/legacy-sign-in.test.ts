import { describe, it, expect, beforeEach } from 'vitest';
import { eraseLegacySignInRecords, LEGACY_SIGN_IN_KEYS } from '../legacy-sign-in.ts';

describe('eraseLegacySignInRecords', () => {
  beforeEach(() => localStorage.clear());

  it('removes both old sign-in records and leaves other keys alone', () => {
    localStorage.setItem('beeatlas.auth.lastKnown', '{"login":"someone"}');
    localStorage.setItem('beeatlas.auth.pendingSignOut', '1');
    localStorage.setItem('beeatlas-basemap-offline', 'off');
    eraseLegacySignInRecords();
    for (const key of LEGACY_SIGN_IN_KEYS) expect(localStorage.getItem(key)).toBeNull();
    expect(localStorage.getItem('beeatlas-basemap-offline')).toBe('off');
  });

  it('does nothing when there is nothing to erase', () => {
    expect(() => eraseLegacySignInRecords()).not.toThrow();
  });
});
