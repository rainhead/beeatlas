import { test, expect, describe, vi, afterEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));

// Mock heavy modules that have module-level side effects incompatible with happy-dom
vi.mock('../sqlite.ts', () => ({
  // exec is a no-op that yields no rows: <bee-atlas> boots filter-active now (the default
  // view hides the `other` tier, ADR 0041), so mounting it runs a map query straight away.
  // A bare `sqlite3: {}` made that an unhandled `sqlite3.exec is not a function` rejection.
  getDB: vi.fn(() => Promise.resolve({ sqlite3: { exec: vi.fn(() => Promise.resolve()) }, db: 0 })),
  loadOccurrencesTable: vi.fn(() => Promise.resolve()),
  tablesReady: Promise.resolve(),
}));

vi.mock('../features.ts', () => ({
  loadOccurrenceGeoJSON: vi.fn(() => Promise.resolve({
    geojson: { type: 'FeatureCollection', features: [] },
    summary: { totalSpecimens: 0, speciesCount: 0, genusCount: 0, familyCount: 0, earliestYear: 0, latestYear: 0 },
    taxaOptions: [],
  })),
}));

describe('HDR: bee-header property interface', () => {
  // NOTE: Plan 109-02 removed viewMode property; bee-header no longer has view-switching buttons
  test('BeeHeader no longer has @property declaration for viewMode', async () => {
    const { BeeHeader } = await import('../bee-header.ts');
    const props = (BeeHeader as unknown as { elementProperties: Map<string, unknown> }).elementProperties;
    expect(props.has('viewMode')).toBe(false);
    expect(props.has('layerMode')).toBe(false);
  });

  test('BeeHeader is registered as bee-header custom element', async () => {
    await import('../bee-header.ts');
    const el = document.createElement('bee-header');
    expect(el.tagName.toLowerCase()).toBe('bee-header');
  });

  test('bee-header.ts does NOT contain layerMode, _onLayerClick, or layer-changed', () => {
    const src = readFileSync(resolve(__dirname, '../bee-header.ts'), 'utf-8');
    expect(src).not.toMatch(/layerMode/);
    expect(src).not.toMatch(/_onLayerClick/);
    expect(src).not.toMatch(/layer-changed/);
  });

  test('bee-header.ts does NOT contain viewMode, _onViewClick, or view-changed', () => {
    const src = readFileSync(resolve(__dirname, '../bee-header.ts'), 'utf-8');
    expect(src).not.toMatch(/viewMode/);
    expect(src).not.toMatch(/_onViewClick/);
    expect(src).not.toMatch(/view-changed/);
  });
});

describe('HDR: bee-header event emission', () => {
  // NOTE: Plan 109-02 removed view-changed events; bee-header is now a static display element
  test('bee-header renders species index link', async () => {
    await import('../bee-header.ts');
    const el = document.createElement('bee-header') as any;
    document.body.appendChild(el);
    await el.updateComplete;

    const shadow = el.shadowRoot!;
    const speciesLink = shadow.querySelector('a[aria-label="Species index"]') as HTMLAnchorElement | null;
    expect(speciesLink).not.toBeNull();
    expect(speciesLink!.href).toContain('/species/');

    document.body.removeChild(el);
  });

  test('bee-header renders places link', async () => {
    await import('../bee-header.ts');
    const el = document.createElement('bee-header') as any;
    document.body.appendChild(el);
    await el.updateComplete;

    const shadow = el.shadowRoot!;
    const placesLink = shadow.querySelector('a[aria-label="Places"]') as HTMLAnchorElement | null;
    expect(placesLink).not.toBeNull();

    document.body.removeChild(el);
  });
});

describe('OFF-05: bee-header offline pill', () => {
  let el: HTMLElement & { offline: boolean; updateComplete: Promise<boolean>; shadowRoot: ShadowRoot };

  afterEach(() => {
    if (el && el.isConnected) {
      el.remove();
    }
  });

  test('renders an Offline pill when offline=true', async () => {
    await import('../bee-header.ts');
    el = document.createElement('bee-header') as any;
    (el as any).offline = true;
    document.body.appendChild(el);
    await (el as any).updateComplete;

    const pill = el.shadowRoot!.querySelector('.offline-pill');
    expect(pill).not.toBeNull();
    expect(pill!.textContent!.trim()).toBe('Offline');
    // The label is hidden below 640px so the header fits one row on a phone
    // (beeatlas-ax2), so the accessible name has to come from the element
    // itself rather than from the text — otherwise the pill becomes a
    // decorative icon announcing nothing on exactly the screens that hide it.
    expect(pill!.getAttribute('aria-label')).toBe('Offline');
    expect(pill!.getAttribute('role')).toBe('status');
    expect(pill!.querySelector('svg')).not.toBeNull();
  });

  test('renders no pill when offline=false', async () => {
    await import('../bee-header.ts');
    el = document.createElement('bee-header') as any;
    (el as any).offline = false;
    document.body.appendChild(el);
    await (el as any).updateComplete;

    const pill = el.shadowRoot!.querySelector('.offline-pill');
    expect(pill).toBeNull();
  });
});

// The install control moved out of the header and into the account menu, beside
// the offline UI it is the precondition for (an installed iOS PWA has its own
// storage bucket, beeatlas-93t). On a phone the header row is title + 4 nav icons
// + offline pill + search + account, and this was the sixth control.
describe('bee-header: installing is a row in the account menu, not a header button', () => {
  let el: any;
  afterEach(() => { if (el?.isConnected) el.remove(); });

  const mount = async (props: Record<string, unknown>) => {
    await import('../bee-header.ts');
    el = document.createElement('bee-header') as any;
    Object.assign(el, props);
    document.body.appendChild(el);
    await el.updateComplete;
    return el;
  };
  const openMenu = async () => {
    (el.shadowRoot.querySelector('.account-btn') as HTMLButtonElement).click();
    await el.updateComplete;
  };
  const menuRow = (re: RegExp): HTMLButtonElement =>
    [...el.shadowRoot.querySelectorAll('.account-popover button')]
      .find((b: Element) => re.test(b.textContent || '')) as HTMLButtonElement;

  test('an installable app puts no button in the header', async () => {
    await mount({ installable: true });
    expect(el.shadowRoot.querySelector('.right-group .install-btn'),
      'the header must not grow the control back').toBeNull();
  });

  test('the Install row is in the menu and dispatches install-prompt', async () => {
    await mount({ installable: true });
    await openMenu();
    const row = menuRow(/install app/i);
    expect(row).toBeTruthy();

    const handler = vi.fn();
    document.addEventListener('install-prompt', handler);
    row.click();
    document.removeEventListener('install-prompt', handler);

    expect(handler).toHaveBeenCalledTimes(1);
    const event = handler.mock.calls[0]?.[0] as CustomEvent;
    expect(event.composed).toBe(true);
    expect(event.bubbles).toBe(true);
  });

  test('the iOS steps expand IN PLACE rather than opening a second popover', async () => {
    // A popover opened from inside a popover is two outside-click handlers, two
    // Escape paths and a z-order, for three lines of instructions.
    await mount({ iosInstructable: true });
    await openMenu();
    const row = menuRow(/add to home screen/i);
    expect(row).toBeTruthy();
    expect(row.getAttribute('aria-expanded')).toBe('false');
    expect(el.shadowRoot.querySelector('.menu-steps')).toBeNull();

    row.click();
    await el.updateComplete;

    expect(row.getAttribute('aria-expanded')).toBe('true');
    const steps = el.shadowRoot.querySelector('.menu-steps');
    expect(steps).not.toBeNull();
    expect(steps!.textContent).toContain('Share');
    expect(el.shadowRoot.querySelector('.ios-a2hs-popover'),
      'the separate popover is gone').toBeNull();
  });

  test('closing the menu collapses the steps', async () => {
    // Otherwise the next raise of the menu finds them already open, which reads
    // as the menu having remembered something it has no business remembering.
    await mount({ iosInstructable: true });
    await openMenu();
    menuRow(/add to home screen/i).click();
    await el.updateComplete;
    expect(el.shadowRoot.querySelector('.menu-steps')).not.toBeNull();

    (el.shadowRoot.querySelector('.account-btn') as HTMLButtonElement).click();  // close
    await el.updateComplete;
    await openMenu();                                                            // reopen
    expect(el.shadowRoot.querySelector('.menu-steps')).toBeNull();
  });

  test('neither branch renders a row when the app is already installed', async () => {
    await mount({ installable: false, iosInstructable: false });
    await openMenu();
    expect(menuRow(/install app|add to home screen/i)).toBeUndefined();
  });
});

describe('bee-header app menu', () => {
  let el: HTMLElement & { updateComplete: Promise<boolean>; shadowRoot: ShadowRoot };

  afterEach(() => {
    if (el && el.isConnected) el.remove();
  });

  test('the menu button opens a menu with the source link and no sign-in or sign-out row', async () => {
    await import('../bee-header.ts');
    el = document.createElement('bee-header') as any;
    document.body.appendChild(el);
    await el.updateComplete;

    const btn = el.shadowRoot.querySelector('.account-btn') as HTMLButtonElement;
    expect(btn).not.toBeNull();
    expect(btn.getAttribute('aria-label')).toBe('App menu');
    expect(el.shadowRoot.querySelector('.account-popover')).toBeNull();

    btn.click();
    await el.updateComplete;
    const popover = el.shadowRoot.querySelector('.account-popover')!;
    expect(popover).not.toBeNull();
    expect(popover.textContent).toContain('Source code');
    expect(popover.textContent).not.toMatch(/sign in|sign out/i);
    expect(el.shadowRoot.querySelector('.account-avatar')).toBeNull();
  });
});

describe('the offline-maps row', () => {
  const stored = { available: true, installed: true, primed: false, drawable: false, totalBytes: 303 * 1_048_576, primedBytes: 0, downloading: false };

  const rowText = async (basemapState: object, offline = false) => {
    await import('../bee-header.ts');
    const el = document.createElement('bee-header') as any;
    el.basemapState = { ...stored, ...basemapState };
    el.offline = offline;
    document.body.appendChild(el);
    await el.updateComplete;
    el.shadowRoot.querySelector('.account-btn').click();
    await el.updateComplete;
    const text = el.shadowRoot.querySelector('.account-popover').textContent.replace(/\s+/g, ' ');
    el.remove();
    return text;
  };

  test('nothing stored offers a download, and part of a set offers to resume', async () => {
    expect(await rowText({})).toContain('Download offline maps · 303 MB');
    expect(await rowText({ primedBytes: 200 * 1_048_576 })).toContain('Resume offline maps · 103 MB');
  });

  test('a whole older set offers an update, and says ready when offline', async () => {
    // beeatlas-iylk: the map still draws from the older set, so "resume" would be
    // wrong online, and "connect to WiFi to download" would be wrong in the field.
    const older = { drawable: true, primedBytes: 58 * 1_048_576 };
    expect(await rowText(older)).toContain('Update offline maps · 245 MB');
    const offline = await rowText(older, true);
    expect(offline).toContain('Offline maps ready');
    expect(offline).not.toContain('Connect to WiFi');
  });
});
