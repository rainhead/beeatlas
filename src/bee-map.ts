import { css, html, LitElement, unsafeCSS, type PropertyValues } from 'lit';
import { customElement, property, query } from 'lit/decorators.js';
// MapLibre v6 is ESM-only and has NO DEFAULT EXPORT, so this is a namespace
// import rather than the `import maplibregl from …` Mapbox allowed (beeatlas-26q).
import * as maplibregl from 'maplibre-gl';
import maplibreCssText from 'maplibre-gl/dist/maplibre-gl.css?raw';
import { Protocol } from 'pmtiles';
import { loadOccurrenceGeoJSON } from './features.ts';
import { markMapReady } from './ready.ts';
import { type FilterState, emptyFilterState, getOccurrences, type OccurrenceProperties } from './filter.ts';
import type { BoundaryMode } from './boundary-mode.ts';
import { labelAnchors } from './polygon-label.ts';
import type { FeatureCollection, Point } from 'geojson';
import {
  RECENCY_COLORS,
  boundaryFillLayerSpec,
  boundaryLineLayerSpec,
  clusterCircleLayerSpec,
  clusterCountLayerSpec,
  ghostPointLayerSpec,
  placeFillLayerSpec,
  placeLabelLayerSpec,
  placeLineLayerSpec,
  selectedOccurrencesLayerSpec,
  unclusteredPointLayerSpec,
  wildernessFillLayerSpec,
  wildernessLabelLayerSpec,
  wildernessLineLayerSpec,
} from './style.ts';
import { resolveDataUrl } from './manifest.ts';
import {
  blankBasemapStyle,
  buildBasemapStyle,
  type BasemapManifest,
} from './basemap-style.ts';
import { drawableManifest, loadBasemapManifest, registerPrimedArchives } from './basemap-cache.ts';

// Default Washington State view
const DEFAULT_LON = -120.5;
const DEFAULT_LAT = 47.5;
const DEFAULT_ZOOM = 7;

/**
 * How far out the map can be zoomed (beeatlas-pwm).
 *
 * `pmtiles extract` keeps every tile that INTERSECTS Washington and keeps them
 * WHOLE — tile contents are never clipped to the region. At low zoom one tile is
 * a continent, so the tile holding WA also holds its entire quadrant for free:
 * measured, z1 draws Greenland and Montreal, z2.5 still draws Kansas, and the
 * bonus geography retreats toward WA as each step halves the tile. Below the
 * coverage the background shows through, so the view degrades into a hard-edged
 * rectangle of map floating in grey.
 *
 * 5 rather than 6, because this is a floor for every viewport and the small ones
 * decide it: at z6 a 393px phone sees 8.6° of longitude against Washington's 7.9°,
 * which fits the state edge to edge with no margin at all. z5 gives it 12.2°.
 *
 * This bounds the ugliness; it does not remove it — a wide desktop at z5 still
 * reaches past the archive. Making the beyond read as deliberate (a mask, or
 * maxBounds) is a separate call with real trade-offs: maxBounds would also fence
 * off the ~15 records whose coordinates land outside the state, which are data
 * errors worth being able to see. Deliberately NOT bundled in here.
 */
const MIN_ZOOM = 5;

// Framing a search result (beeatlas-7nx.1). The cap matters most for the degenerate
// case: one record is a zero-area box, and an uncapped fitBounds answers it with
// maximum zoom — a street view of a single pin with no context around it. 12 is the
// zoom the catalog lookup already picked for landing on one specimen.
const FIT_MAX_ZOOM = 12;
const FIT_PADDING_PX = 48;

/**
 * Where MapLibre's worker is served from — copied out of node_modules by an
 * Eleventy passthrough (see eleventy.config.js, which carries the full why).
 *
 * The short version: MapLibre locates its worker by deriving a sibling URL from
 * its own `import.meta.url`, which stops being true the moment it is bundled.
 * It then requests a worker next to OUR chunk, gets a 404, and reports nothing —
 * tiles stay in `loading`, `load` never fires, and since the occurrence layers
 * are added in that handler the map renders blank with a clean console. So the
 * URL is handed over explicitly rather than derived.
 *
 * A plain page-tree path, not a hashed asset: the worker is not part of the
 * bundle graph, and the page tree is served `max-age=0`, so a version bump
 * cannot leave a stale worker paired with a new bundle.
 *
 * INSIDE THE SERVICE WORKER'S SCOPE FOR OFFLINE (beeatlas-6rs), not for tidiness.
 * A dedicated worker is its own service-worker client: whether its script load is
 * intercepted is decided by THIS URL, not by the page that spawned it. Outside the
 * scope the request misses the cache entirely and goes to the network — offline that
 * is a blank map and an empty console, with the file sitting precached and
 * unreachable.
 *
 * This read `/app/basemap/…` while the scope was `/app/`. ADR 0029 moved the app and
 * the scope to the origin, so it now sits with the rest of the vendored renderer.
 * src/tests/basemap-precache.test.ts checks the containment against the scope
 * src/sw-registration.ts actually registers, rather than against a path spelled here.
 */
const MAPLIBRE_WORKER_URL = '/basemap/maplibre/maplibre-gl-worker.mjs';

/** One rung of the click priority chain — see BeeMap._clickTargets. */
type ClickTarget = {
  layerId: string;
  handle: (feature: maplibregl.MapGeoJSONFeature, e: maplibregl.MapMouseEvent) => void;
};

/**
 * The two pieces of MapLibre setup that are GLOBAL rather than per-map, and both
 * of which must happen before a map is constructed:
 *
 *  - the worker URL, because MapLibre's own way of finding its worker does not
 *    survive bundling (see MAPLIBRE_WORKER_URL);
 *  - the pmtiles:// protocol handler, because the style names that scheme.
 *
 * One shared Protocol instance is also what lets its directory cache survive
 * across maps (re-mounts, HMR), so this is deliberately module-level rather than
 * per-element. It holds no reactive state — <bee-map> stays a pure presenter.
 */
let pmtilesProtocol: Protocol | null = null;
function configureRenderer(): Protocol {
  if (pmtilesProtocol) return pmtilesProtocol;
  pmtilesProtocol = new Protocol();
  maplibregl.setWorkerUrl(MAPLIBRE_WORKER_URL);
  maplibregl.addProtocol('pmtiles', pmtilesProtocol.tile as maplibregl.AddProtocolAction);
  return pmtilesProtocol;
}


@customElement('bee-map')
export class BeeMap extends LitElement {
  @query('#map')
  mapElement!: HTMLDivElement;

  // --- @property inputs from bee-atlas ---
  @property({ attribute: false }) boundaryMode: BoundaryMode = 'off';
  @property({ attribute: false }) visibleIds: Set<string> | null = null;
  @property({ attribute: false }) filteredGeoJSON: FeatureCollection<Point, OccurrenceProperties> | null = null;
  @property({ attribute: false }) selectedOccIds: Set<string> | null = null;
  @property({ attribute: false }) countyOptions: string[] = [];
  @property({ attribute: false }) ecoregionOptions: string[] = [];
  @property({ attribute: false }) viewState: { lon: number; lat: number; zoom: number } | null = null;
  /**
   * Frame this extent (beeatlas-7nx.1). A one-shot camera COMMAND, distinct from
   * `viewState`, which is where the camera IS.
   *
   * It has to cross the boundary as an extent rather than a resolved centre+zoom
   * because turning a bbox into a camera depends on the container's pixel size, and
   * this element is the only thing that knows it.
   *
   * Replaces the never-wired `panTo`: that property was declared and implemented
   * here but set by nobody (row-pan goes through viewState), so keeping both would
   * leave this presenter with three camera channels, one of them a decoy.
   */
  @property({ attribute: false }) fitBounds: {
    west: number; south: number; east: number; north: number;
  } | null = null;
  @property({ attribute: false }) filterState: FilterState = emptyFilterState();

  @property({ attribute: false }) hiddenTiers: Set<string> = new Set();
  @property({ attribute: false }) intendedFilterActive = false;
  @property({ attribute: false }) offline = false;
  /**
   * Whether the basemap archives are on this device (beeatlas-6rs).
   *
   * Changes what "offline" MEANS for the map. Before, offline always meant no
   * basemap, so the label was unconditional — and its copy was Mapbox-era
   * ("pan here while online to cache tiles for an area"), describing a
   * tile-by-tile cache that no longer exists and that Mapbox's terms did not
   * license anyway (docs/adr/0001). Now a primed device has a full basemap
   * offline and must be told nothing at all; only an unprimed one gets a pointer
   * to where the download lives. A device holding an older download counts as primed:
   * the map draws from it (drawableManifest).
   */
  @property({ attribute: false }) basemapPrimed = false;

  // MapLibre GL JS map instance
  private _map: maplibregl.Map | null = null;

  // The Phase 152 GeolocateControl — stored on the instance so <bee-atlas> can
  // trigger it via requestUserLocation() (D-06 seam for near-me). NOT @state;
  // <bee-map> is a pure presenter and holds no reactive location state.
  private _geolocate: maplibregl.GeolocateControl | null = null;


  // Full unfiltered GeoJSON for setData-based filtering
  private _fullGeoJSON: FeatureCollection<Point, OccurrenceProperties> | null = null;
  // Resolves when occurrence data has loaded (or failed) — independent of the
  // basemap style, so an offline cold-start doesn't hang waiting for map 'load'.
  private _dataReady: Promise<void> | null = null;

  private _resizeObserver: ResizeObserver | null = null;

  // The manifest the current style was built from, kept so a prime that finishes
  // mid-session can be picked up without re-resolving it (see _onBasemapPrimed).
  private _basemapManifest: BasemapManifest | null = null;

  private _countyIdMap: Map<number, string> = new Map();
  private _ecoregionIdMap: Map<number, string> = new Map();
  private _placeIdMap: Map<number, string> = new Map();
  private _ecoregionL4IdMap: Map<number, string> = new Map();
  private _clickConsumed = false;


  /**
   * The click priority chain: layers hit-tested in order, each with what to do
   * when it wins. The first layer with a feature under the cursor takes the click
   * and nothing below it is consulted; if none match, the click is empty.
   *
   * This replaces Mapbox's `addInteraction` chain — five handlers whose
   * `preventDefault()` stopped propagation to the next — which MapLibre has no
   * equivalent for. It is ONE list rather than a list of ids plus a switch on
   * those ids, because two encodings of the same five-way ordering drift: the
   * point of the chain is that order and membership are decided in exactly one
   * place.
   *
   * `queryRenderedFeatures` returns features only from layers that are actually
   * RENDERED, so a boundary layer at `visibility: none` is skipped. That, not any
   * explicit check, is what preserved the old chain's "fires only when the layer
   * is visible" property.
   */
  private readonly _clickTargets: readonly ClickTarget[] = [
    // Cluster: expand to all its leaves and show them through the
    // selected-occurrences overlay.
    { layerId: 'clusters',          handle: f => void this._handleClusterClick(f) },
    { layerId: 'unclustered-point', handle: f => void this._handlePointClick(f) },
    { layerId: 'county-fill',       handle: (f, e) => this._handleRegionClick(f, 'NAME', e) },
    { layerId: 'ecoregion-fill',    handle: (f, e) => this._handleRegionClick(f, 'NA_L3NAME', e) },
    // emits 'place-selected' with { slug }. Level IV ecoregions ARE places, so
    // they go through the same handler rather than 'map-click-region'.
    { layerId: 'place-fill',        handle: f => this._handlePlaceClick(f) },
    { layerId: 'ecoregion-l4-fill', handle: f => this._handlePlaceClick(f) },
  ];

  // Shift-drag rectangle gesture (SEL-01, SEL-02)
  private _rectStart: maplibregl.Point | null = null;
  private _rectBox: HTMLDivElement | null = null;

  static _maplibreCss = unsafeCSS(maplibreCssText);

  static styles = css`
:host {
  display: flex;
  flex-grow: 1;
  position: relative;
}
#map {
  flex-grow: 1;
}
.selection-box {
  background: rgba(56, 135, 190, 0.1);
  border: 2px solid #3887be;
  position: absolute;
  top: 0;
  left: 0;
  width: 0;
  height: 0;
  pointer-events: none;
}
.offline-basemap-label {
  position: absolute;
  bottom: 1.5rem;
  left: 0.5rem;
  background: rgba(255, 255, 255, 0.85);
  color: #333;
  font-size: 0.75rem;
  padding: 0.3rem 0.6rem;
  border-radius: 4px;
  max-width: 220px;
  pointer-events: none;
  z-index: 3;
}
  `;

  private _emit<T>(name: string, detail?: T) {
    this.dispatchEvent(new CustomEvent(name, {
      bubbles: true, composed: true, detail,
    }));
  }

  render() {
    return html`
      <style>${BeeMap._maplibreCss}</style>
      <div id="map"></div>
      ${this.offline && !this.basemapPrimed
        ? html`<div class="offline-basemap-label">No basemap offline. Download it from the account menu while on WiFi.</div>`
        : ''}
    `;
  }

  // --- Shift-drag rectangle gesture handlers (SEL-01, SEL-02) ---

  private _onRectMouseDown = (e: MouseEvent) => {
    if (!(e.shiftKey && e.button === 0)) return;
    this._clickConsumed = true;
    this._map!.dragPan.disable();
    this._map!.getCanvasContainer().style.cursor = 'crosshair';
    document.addEventListener('mousemove', this._onRectMouseMove);
    document.addEventListener('mouseup', this._onRectMouseUp);
    this._rectStart = this._mousePos(e);
  };

  private _onRectMouseMove = (e: MouseEvent) => {
    if (!this._rectStart) return;
    const current = this._mousePos(e);
    if (!this._rectBox) {
      this._rectBox = document.createElement('div');
      this._rectBox.className = 'selection-box';
      this._map!.getCanvasContainer().appendChild(this._rectBox);
    }
    const minX = Math.min(this._rectStart.x, current.x);
    const maxX = Math.max(this._rectStart.x, current.x);
    const minY = Math.min(this._rectStart.y, current.y);
    const maxY = Math.max(this._rectStart.y, current.y);
    this._rectBox.style.transform = `translate(${minX}px, ${minY}px)`;
    this._rectBox.style.width = `${maxX - minX}px`;
    this._rectBox.style.height = `${maxY - minY}px`;
  };

  private _onRectMouseUp = (e: MouseEvent) => {
    this._rectFinish(e);
  };

  private _rectFinish(e: MouseEvent) {
    document.removeEventListener('mousemove', this._onRectMouseMove);
    document.removeEventListener('mouseup', this._onRectMouseUp);
    if (this._rectBox) {
      this._rectBox.remove();
      this._rectBox = null;
    }
    this._map!.dragPan.enable();
    this._map!.getCanvasContainer().style.cursor = '';

    if (!this._rectStart) return;
    const end = this._mousePos(e);
    const dx = Math.abs(end.x - this._rectStart.x);
    const dy = Math.abs(end.y - this._rectStart.y);
    if (dx < 5 && dy < 5) {
      this._rectStart = null;
      return; // accidental click — no emission
    }

    const minX = Math.min(this._rectStart.x, end.x);
    const maxX = Math.max(this._rectStart.x, end.x);
    const minY = Math.min(this._rectStart.y, end.y);
    const maxY = Math.max(this._rectStart.y, end.y);

    // Y-axis inversion: SW = (minX, maxY), NE = (maxX, minY)
    const sw = this._map!.unproject([minX, maxY]);
    const ne = this._map!.unproject([maxX, minY]);
    this._emit('selection-drawn', {
      west: sw.lng, south: sw.lat, east: ne.lng, north: ne.lat,
    });
    this._rectStart = null;
  }

  // Whether the attribution has been auto-collapsed since it last became
  // compact. See _collapseCompactAttribution.
  private _attributionCollapsed = false;

  /**
   * Collapse the attribution the first time it becomes compact.
   *
   * MapLibre and Mapbox differ here, and the swap changed the behaviour. Both
   * make the attribution collapsible below a 640px canvas; MapLibre's
   * `_updateCompact` then also adds `maplibregl-compact-show`, so it renders
   * OPEN and is minimized only by the first `drag`. On a phone that is two lines
   * of legalese across 95% of the width, over the bottom of the map, at every
   * launch. Mapbox started collapsed.
   *
   * There is no option — `compact: true` takes the same branch and is about
   * WHETHER to collapse, not whether to start collapsed — and no public API to
   * minimize, so this removes the class MapLibre itself keys on. Leaving
   * `maplibregl-compact` keeps the ⓘ toggle, so the attribution stays one tap
   * away and no attribution requirement is weakened.
   *
   * The LATCH is the whole subtlety. The classes are not applied at construction:
   * with no sources yet the control is `maplibregl-attrib-empty`, which
   * `_updateCompact` skips, so they appear only when the first attribution text
   * arrives — on `sourcedata`. But `sourcedata` also fires continuously while
   * panning, and collapsing on every one of those would fight a user who has
   * deliberately opened the thing. So: collapse once per transition INTO compact,
   * and re-arm only when MapLibre has taken `maplibregl-compact` back off (the
   * canvas went wide again).
   */
  private _collapseCompactAttribution = () => {
    const el = this.mapElement?.querySelector('.maplibregl-ctrl-attrib');
    if (!el?.classList.contains('maplibregl-compact')) {
      this._attributionCollapsed = false;
      return;
    }
    if (this._attributionCollapsed) return;
    el.classList.remove('maplibregl-compact-show');
    this._attributionCollapsed = true;
  };

  private _mousePos(e: MouseEvent): maplibregl.Point {
    const canvas = this._map!.getCanvasContainer();
    const rect = canvas.getBoundingClientRect();
    const scaling = canvas.offsetWidth === rect.width ? 1 : canvas.offsetWidth / rect.width;
    return new maplibregl.Point(
      (e.clientX - rect.left) * scaling,
      (e.clientY - rect.top) * scaling,
    );
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener('basemap-state-changed', this._onBasemapPrimed);
  }

  /**
   * A download finished while the map was already up. Re-register, so the rest of
   * this session reads locally instead of waiting for a relaunch.
   *
   * Cheap on purpose: `Protocol.add` replaces the memoized PMTiles instance for
   * that URL, so every tile requested from here on comes off the Blob. Tiles
   * already on screen keep whatever they were fetched with, which is fine — they
   * are the same bytes. Deliberately NOT a `setStyle`, which would tear down and
   * re-cluster 98k occurrence features for no visible gain.
   */
  private _onBasemapPrimed = () => {
    if (!this._basemapManifest || !this._map) return;
    void registerPrimedArchives(configureRenderer(), this._basemapManifest, { origin: location.origin });
  };

  disconnectedCallback() {
    window.removeEventListener('basemap-state-changed', this._onBasemapPrimed);
    // Clean up any in-progress rectangle gesture
    if (this._rectBox) {
      this._rectBox.remove();
      this._rectBox = null;
    }
    if (this._rectStart) {
      this._map?.dragPan.enable();
      this._rectStart = null;
    }
    const canvas = this._map?.getCanvasContainer();
    canvas?.removeEventListener('mousedown', this._onRectMouseDown, true);
    document.removeEventListener('mousemove', this._onRectMouseMove);
    document.removeEventListener('mouseup', this._onRectMouseUp);
    this._map?.remove();
    this._resizeObserver?.disconnect();
    super.disconnectedCallback();
  }

  updated(changedProperties: PropertyValues) {
    super.updated(changedProperties);

    // visibleIds, filteredGeoJSON, or intendedFilterActive changed: rebuild source data
    if (changedProperties.has('visibleIds') || changedProperties.has('filteredGeoJSON') || changedProperties.has('intendedFilterActive')) {
      this._applyVisibleIds();
    }

    // selectedOccIds changed: update selected-occurrences overlay
    if (changedProperties.has('selectedOccIds')) {
      this._applySelection();
    }

    // View state restore (from popstate)
    if (changedProperties.has('viewState') && this.viewState && this._map) {
      this._map.jumpTo({
        center: [this.viewState.lon, this.viewState.lat],
        zoom: this.viewState.zoom,
      });
    }

    // Frame a search result's extent (beeatlas-7nx.1, ADR 0028).
    //
    // maxZoom is load-bearing: a single-record result is a zero-area box, and
    // fitBounds on one goes to maximum zoom — a street-level view of one pin, from
    // which the reader cannot tell where they are. FIT_MAX_ZOOM matches the
    // catalog lookup's own choice for the same situation.
    if (changedProperties.has('fitBounds') && this.fitBounds && this._map) {
      const { west, south, east, north } = this.fitBounds;
      this._map.fitBounds([[west, south], [east, north]], {
        padding: FIT_PADDING_PX,
        maxZoom: FIT_MAX_ZOOM,
        duration: 400,
      });
    }

    // Boundary mode changed: toggle visibility and re-apply selection
    if (changedProperties.has('boundaryMode')) {
      this._applyBoundaryMode();
      this._applyBoundarySelection();
    }

    // Filter state changed: re-apply boundary selection highlighting
    if (changedProperties.has('filterState')) {
      this._applyBoundarySelection();
    }

    // Tier visibility changed: re-set source data so clusters + points honor the hidden-tier set
    if (changedProperties.has('hiddenTiers')) {
      this._applyTierFilter();
    }
  }

  /**
   * Load occurrence data (boots the SQLite worker, builds the GeoJSON) and emit
   * `data-loaded` so <bee-atlas> clears the loading curtain and renders the table.
   * Deliberately NOT gated on the map's 'load' event — nor on the basemap
   * manifest. The cached data must render even when no basemap can,
   * and this is kicked off before anything is awaited so the two never queue.
   */
  private async _loadOccurrenceData(): Promise<void> {
    try {
      const { geojson } = await loadOccurrenceGeoJSON();
      this._fullGeoJSON = geojson;
      // Bare signal — the summary is owned by bee-atlas._loadSummaryFromSQLite.
      this._emit('data-loaded', {});
    } catch (err) {
      console.error('Failed to load occurrence data:', err);
      this._emit('data-error', { message: err instanceof Error ? err.message : String(err) });
    }
  }

  /**
   * Build the field style from the current manifest, or null when the basemap is
   * unavailable — never fetched and never cached, a 404 from a site whose
   * /basemap/tiles Alias is not configured, or a payload that does not parse.
   *
   * As of beeatlas-6rs the manifest can come from Cache Storage when the network
   * cannot supply it, so "offline" is no longer automatically null; see
   * basemap-cache.ts, which owns the fetch policy and its timeout.
   *
   * Nothing structural waits on this. The map, its controls and the GPS all exist
   * before it is called; what it delays is the OCCURRENCE LAYERS, which are
   * installed once the style is final so they are not added, torn down by
   * `setStyle`, and re-clustered a second time.
   *
   * The failure is logged but never surfaced as an error to <bee-atlas>: a
   * missing basemap degrades the map, it does not break the app, and the
   * occurrence layers render either way.
   */
  private async _resolveBasemapStyle(): Promise<maplibregl.StyleSpecification | null> {
    const published = await loadBasemapManifest();
    if (!published) return null;
    // What this device has downloaded, where that is older than what is published.
    const manifest = await drawableManifest(published, { origin: location.origin });
    this._basemapManifest = manifest;
    try {
      const style = buildBasemapStyle(manifest, { origin: location.origin });
      // Before the style is handed to MapLibre, and therefore before a single
      // tile is requested: point the pmtiles protocol at whichever archives this
      // device has already downloaded. Protocol memoizes a PMTiles instance per
      // URL on first use, so doing this afterwards would leave the tiles already
      // in flight on the network path. A device that has primed nothing registers
      // nothing and everything below is unchanged.
      const primed = await registerPrimedArchives(
        configureRenderer(), manifest, { origin: location.origin },
      );
      if (primed > 0) console.info(`[basemap] reading ${primed} archive(s) from local storage`);
      return style;
    } catch (err) {
      console.warn('Basemap manifest names no usable region, rendering without it:', err);
      return null;
    }
  }

  public firstUpdated(_changedProperties: PropertyValues): void {
    // Load occurrence data INDEPENDENT of the basemap. Kicked off FIRST, before
    // anything is awaited, so the cached data + table still render (the "Loading…"
    // curtain clears via the data-loaded event) on a cold start where the basemap
    // never arrives. [Phase 151 iOS offline fix]
    this._dataReady = this._loadOccurrenceData();

    // Before any map is constructed or any style naming pmtiles:// is loaded.
    configureRenderer();

    // Constructed SYNCHRONOUSLY, with the blank style, and given the real basemap
    // afterwards by _applyBasemap.
    //
    // The style is data now — the archive filename is date-stamped, so the
    // manifest naming the current one has to be fetched before a style can name a
    // source — and an earlier cut therefore awaited that fetch before constructing
    // anything. That put the whole map, its controls and the GPS behind a network
    // request, which is the wrong thing to make conditional on a network: the
    // offline blue dot is a field requirement (LOC-01 SC-2) and the map chrome has
    // no reason to wait. Everything below is local and cannot fail, so it happens
    // now; only the basemap waits on the basemap.
    this._map = new maplibregl.Map({
      container: this.mapElement,
      style: blankBasemapStyle({ origin: location.origin }),
      center: [this.viewState?.lon ?? DEFAULT_LON, this.viewState?.lat ?? DEFAULT_LAT],
      zoom: this.viewState?.zoom ?? DEFAULT_ZOOM,
      minZoom: MIN_ZOOM,
      // `true` is not a MapLibre option — the control is on by default and
      // configured by an options object. It carries the OSM/Protomaps notice
      // from the vector source and the Bee Atlas notice from the occurrence
      // source, both of which are required attribution.
      attributionControl: {},
    });

    // The attribution starts COLLAPSED on narrow screens, which MapLibre will
    // not do on its own. These are the three events after which it can have
    // (re-)applied compact mode — see _collapseCompactAttribution, which latches
    // so the sourcedata firehose does not keep slamming it shut.
    this._map.on('sourcedata', this._collapseCompactAttribution);
    this._map.on('styledata', this._collapseCompactAttribution);
    this._map.on('resize', this._collapseCompactAttribution);

    // Add GeolocateControl immediately after map construction — NOT inside 'load'.
    // The blue dot + accuracy circle are DOM Markers (appended to getCanvasContainer()),
    // not style layers, so they render offline without the style having loaded.
    // Gating this behind 'load' would break offline GPS (LOC-01 SC-2). [Phase 151 / Phase 152]
    this._geolocate = new maplibregl.GeolocateControl({
      trackUserLocation: true,
      positionOptions: { enableHighAccuracy: true },
      showAccuracyCircle: true,
    });
    // Place top-left: the top-right corner is occupied by the custom region
    // control (relocated to <bee-atlas> in Phase 157, but still painted over the
    // map's top-right via a sibling z-index). top-left is otherwise empty.
    this._map.addControl(this._geolocate, 'top-left');

    this._geolocate.on('geolocate', e => {
      this._emit('user-location-changed', {
        lat: e.coords.latitude,
        lon: e.coords.longitude,
        accuracy: e.coords.accuracy,
      });
    });

    // Where a DENIED permission now surfaces. MapLibre's trigger() starts the
    // watch regardless of permission state and lets the Geolocation API's own
    // error callback fire this — see _triggerGeolocate for why that matters.
    this._geolocate.on('error', e => {
      this._emit('user-location-changed', { error: { code: e.code, message: e.message } });
    });

    // auto-trigger only if geolocation permission is already granted.
    // Deferred into a resolved .then() because the control's `_setup` flag is set
    // asynchronously, in the continuation of its own checkGeolocationSupport()
    // permissions query; a synchronous trigger() finds _setup===false and no-ops.
    if (navigator.permissions) {
      navigator.permissions
        .query({ name: 'geolocation' as PermissionName })
        .then(status => { if (status.state === 'granted') this._triggerGeolocate(); })
        .catch(() => {});
    }

    // Disable default shift-drag box-zoom so the custom rectangle gesture can claim it
    this._map.boxZoom.disable();

    // Attach canvas mousedown in capture phase to intercept shift-drag before other handlers
    const rectCanvas = this._map.getCanvasContainer();
    rectCanvas.addEventListener('mousedown', this._onRectMouseDown, true);

    // moveend: emit view-moved event (fires for all moves)
    this._map.on('moveend', () => {
      const center = this._map!.getCenter();
      const zoom = this._map!.getZoom();
      this._emit('view-moved', { lon: center.lng, lat: center.lat, zoom });
    });

    // --- Click interaction priority chain (see _clickTargets) ---
    // The event contract to <bee-atlas> is unchanged.
    //
    // _clickConsumed is still the shift-drag guard: the rectangle gesture sets
    // it on mousedown, and a drag that ends over a point must not also select
    // that point.
    this._map.on('mousedown', () => { this._clickConsumed = false; });

    this._map.on('click', e => {
      if (this._clickConsumed) return;
      const hit = this._topFeatureAt(e.point);
      if (!hit) {
        this._emit('map-click-empty');
        return;
      }
      this._clickConsumed = true;
      hit.target.handle(hit.feature, e);
    });

    // ResizeObserver to handle container dimension changes (e.g., table-mode toggle)
    this._resizeObserver = new ResizeObserver(() => this._map?.resize());
    this._resizeObserver.observe(this.mapElement);

    // Everything above is local and synchronous. The basemap and the occurrence
    // layers are not, and follow in order — see _initMapContent.
    void this._initMapContent();
  }

  /**
   * The map's content, as an ordered sequence rather than a web of listeners,
   * because the ORDER is the point: install before the basemap swap and the
   * layers are torn down by setStyle and re-clustered, and 98k features is not a
   * thing to do twice for cosmetic reasons.
   *
   * Unlike under Mapbox — where the style came from api.mapbox.com, so an offline
   * cold start never reached 'load' at all — every style this map can be given is
   * local, including the blank fallback. So this runs to completion offline too
   * and the occurrence layers render over blank paper. The data load stays
   * decoupled regardless (firstUpdated owns it); do not re-couple them.
   */
  private async _initMapContent(): Promise<void> {
    try {
      await new Promise<void>(resolve => this._map!.once('load', () => resolve()));
      // Signal the map-readiness barrier (ready.ts). Fires off the BLANK style, so
      // it no longer waits on the basemap being reachable.
      markMapReady();
      await this._applyBasemap();
      await this._installMapContent();
    } catch (err) {
      // The map and its controls work either way; a failure here costs the
      // occurrence layers, not the app. Never a data-error — the table is fed by
      // _loadOccurrenceData, which has already reported for itself.
      console.error('Failed to set up map layers:', err);
    }
  }

  /**
   * Give the map the real basemap, if it can be had. A no-op when the manifest is
   * unreachable, which leaves the blank style already in place.
   *
   * `diff: false` because the two styles share nothing — diffing a 69-layer theme
   * against a single background layer is pure work. Resolving on `style.load`
   * rather than returning straight away is what lets the caller install the
   * occurrence layers exactly once, onto the final style.
   */
  private async _applyBasemap(): Promise<void> {
    const style = await this._resolveBasemapStyle();
    if (!style || !this._map || !this.isConnected) return;
    await new Promise<void>(resolve => {
      this._map!.once('style.load', () => resolve());
      this._map!.setStyle(style, { diff: false });
    });
  }

  /**
   * Add the occurrence and boundary sources and layers to the current style.
   * Waits on the occurrence data, which loads independently of all of this.
   */
  private async _installMapContent(): Promise<void> {
    await this._dataReady;
    const geojson = this._fullGeoJSON;
    if (!geojson || !this._map) return;

    // Add clustered GeoJSON source for occurrences
    this._map!.addSource('occurrences', {
      type: 'geojson',
      data: geojson,
      cluster: true,
      clusterRadius: 20,
      clusterMinPoints: 2,
      clusterMaxZoom: 14,
      clusterProperties: {
        thisYearCount: ['+', ['case', ['==', ['get', 'recencyTier'], 'thisYear'], 1, 0]],
        lastYearCount: ['+', ['case', ['==', ['get', 'recencyTier'], 'lastYear'], 1, 0]],
        earlierCount:  ['+', ['case', ['==', ['get', 'recencyTier'], 'earlier'], 1, 0]],
      },
      attribution: '<a href="https://agr.wa.gov/departments/insects-pests-and-weeds/insects/apiary-pollinators/pollinator-health/bee-atlas/" target="_blank">Washington Bee Atlas</a>',
    });

    // Add unclustered ghost source for filtered-out features
    this._map!.addSource('occurrences-ghost', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
    });

    // Boundary GeoJSON sources with generateId for feature-state support
    this._map!.addSource('counties', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
      generateId: true,
    });
    this._map!.addSource('ecoregions', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
      generateId: true,
    });
    this._map!.addSource('places', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
      generateId: true,
    });
    this._map!.addSource('ecoregions_l4', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
      generateId: true,
    });
    // Label-ONLY companion to the source above: one derived Point per ecoregion.
    // MapLibre anchors a polygon label to every POLYGON of a MultiPolygon, and these
    // are dissolved from the EPA's per-patch source — "Loess Islands" is 58 patches,
    // so labelling the polygons stamped the state with 58 copies of its name.
    this._map!.addSource('ecoregions_l4_labels', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
    });
    // Wilderness no-collect overlay: no generateId — it has no click-to-select
    // feature-state (a constant warning fill), unlike the boundary sources above.
    this._map!.addSource('wilderness', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [] },
    });

    // --- Layers in render order ---
    // Compute initial visibility from URL-restored boundaryMode so layers
    // are correct from creation — avoids relying on a later setLayoutProperty
    // call that may be blocked by isStyleLoaded() returning false.
    const countyVis = this.boundaryMode === 'counties' ? 'visible' as const : 'none' as const;
    const ecoVis = this.boundaryMode === 'ecoregions' ? 'visible' as const : 'none' as const;
    const placesVis = this.boundaryMode === 'places' ? 'visible' as const : 'none' as const;
    const ecoL4Vis = this.boundaryMode === 'ecoregions_l4' ? 'visible' as const : 'none' as const;
    const wildernessVis = this.boundaryMode === 'wilderness' ? 'visible' as const : 'none' as const;

    this._map!.addLayer(boundaryFillLayerSpec('ecoregions', 'ecoregion-fill', ecoVis));
    this._map!.addLayer(boundaryLineLayerSpec('ecoregions', 'ecoregion-line', ecoVis));
    this._map!.addLayer(boundaryFillLayerSpec('counties', 'county-fill', countyVis));
    this._map!.addLayer(boundaryLineLayerSpec('counties', 'county-line', countyVis));
    // Level IV ecoregions render UNDER the collecting sites: they tile the whole
    // state, so a site polygon drawn beneath one would be invisible on the rare
    // occasion both are on.
    this._map!.addLayer(placeFillLayerSpec(ecoL4Vis, 'ecoregions_l4', 'ecoregion-l4-fill'));
    this._map!.addLayer(placeLineLayerSpec(ecoL4Vis, 'ecoregions_l4', 'ecoregion-l4-line'));
    this._map!.addLayer(placeLabelLayerSpec(ecoL4Vis, 'ecoregions_l4_labels', 'ecoregion-l4-label'));
    this._map!.addLayer(placeFillLayerSpec(placesVis));
    this._map!.addLayer(placeLineLayerSpec(placesVis));
    this._map!.addLayer(placeLabelLayerSpec(placesVis));
    this._map!.addLayer(wildernessFillLayerSpec(wildernessVis));
    this._map!.addLayer(wildernessLineLayerSpec(wildernessVis));
    this._map!.addLayer(wildernessLabelLayerSpec(wildernessVis));

    // Ghost points: low-opacity gray dots for filtered-out features
    this._map!.addLayer(ghostPointLayerSpec());

    // Clusters: recency-colored circles
    this._map!.addLayer(clusterCircleLayerSpec(RECENCY_COLORS));

    // Cluster count labels
    this._map!.addLayer(clusterCountLayerSpec(RECENCY_COLORS));

    // Unclustered individual points
    this._map!.addLayer(unclusteredPointLayerSpec(RECENCY_COLORS));

    // selected-occurrences: non-clustered overlay of selected features.
    // Renders at exact coordinates regardless of zoom, so selected points
    // are visible even when merged into a cluster in the main source.
    // Updated via setData on selection or filter change — no async needed.
    this._map!.addSource('selected-occurrences', {
      type: 'geojson',
      cluster: false,
      data: { type: 'FeatureCollection', features: [] },
    });
    this._map!.addLayer(selectedOccurrencesLayerSpec(RECENCY_COLORS));

    // Fetch boundary GeoJSON (deferred after occurrence data)
    this._loadBoundaryData();

    // Apply initial source data once sources exist. Fire when visibleIds is set OR
    // intendedFilterActive is true — otherwise a hide-all that arrived before load
    // would not be applied (the map would flash full data on load before the query resolves).
    if (this.visibleIds !== null || this.intendedFilterActive) {
      this._applyVisibleIds();
    }

    // Apply initial selection if set before load completed
    if (this.selectedOccIds !== null) {
      this._applySelection();
    }

    // Apply initial tier filter if hiddenTiers was set before map loaded
    if (this.hiddenTiers.size > 0) {
      this._applyTierFilter();
    }
  }


  /**
   * D-06 seam: ask the existing Phase 152 GeolocateControl to start a location fix.
   * The blue dot + accuracy ring will appear; the resulting position is relayed upward
   * via `user-location-changed` so the state-owner (<bee-atlas>) can compute the
   * near-me bounding box (plan 153-03). This method does NOT store the position —
   * <bee-map> remains a pure presenter. Safe to call before the map exists (no-op).
   */
  public requestUserLocation(): void {
    this._triggerGeolocate();
  }

  /**
   * Start a location fix, tolerating the control not being ready yet.
   *
   * D-08 / the Phase 152 toast fix used to synthesise a `code: 1` denial here,
   * because under Mapbox trigger() returned false for an already-denied
   * permission and the control then fired no 'error' event of its own.
   * MapLibre's trigger() returns false for ONE reason — the control has not
   * finished being added to a map — and on a denied permission it starts the
   * watch anyway and lets the Geolocation API's error callback fire 'error',
   * which reaches the banner through the normal listener. So synthesising a
   * denial here would now mean reporting "permission denied" for a control that
   * was merely a beat too early. Retry once instead; the setup it is waiting on
   * is a settled promise's continuation, so one task is enough.
   *
   * If the retry ALSO refuses, say so. Dropping it silently is the one outcome
   * that is worse than a wrong message: the user taps near-me, the map does
   * nothing, and nothing explains why. Code 2 is the Geolocation API's
   * POSITION_UNAVAILABLE, which is what this is — the fix could not be started.
   */
  private _triggerGeolocate(): void {
    if (!this._geolocate) return;
    if (this._geolocate.trigger()) return;
    setTimeout(() => {
      if (!this._geolocate || this._geolocate.trigger()) return;
      this._emit('user-location-changed', {
        error: { code: 2, message: 'Location is not available yet — try again in a moment.' },
      });
    }, 0);
  }

  // --- Private helpers ---

  /**
   * The highest-priority rendered feature under a click, with the target that
   * claimed it — or null when the click landed on empty map.
   *
   * getLayer() guards each query because the layers are added only once the
   * style is final, and a click can land before that; querying an unknown layer
   * id is an error in MapLibre, not an empty result.
   */
  private _topFeatureAt(
    point: maplibregl.Point,
  ): { target: ClickTarget; feature: maplibregl.MapGeoJSONFeature } | null {
    if (!this._map) return null;
    for (const target of this._clickTargets) {
      if (!this._map.getLayer(target.layerId)) continue;
      const [feature] = this._map.queryRenderedFeatures(point, { layers: [target.layerId] });
      if (feature) return { target, feature };
    }
    return null;
  }

  // Drop features whose tier the user has unchecked (Phase 170, PROV-02). Applied to the
  // source DATA (not a layer filter) so the renderer re-clusters without them — a layer
  // filter can't hide cluster bubbles, which aggregate at the source level.
  private _visibleByTier(
    features: FeatureCollection<Point, OccurrenceProperties>['features']
  ): FeatureCollection<Point, OccurrenceProperties>['features'] {
    if (this.hiddenTiers.size === 0) return features;
    return features.filter(f => !this.hiddenTiers.has(f.properties.tier));
  }

  private _applyVisibleIds() {
    if (!this._map || !this._fullGeoJSON) return;

    const occSource = this._map.getSource('occurrences') as maplibregl.GeoJSONSource | undefined;
    const ghostSource = this._map.getSource('occurrences-ghost') as maplibregl.GeoJSONSource | undefined;
    if (!occSource || !ghostSource) return;

    if (this.intendedFilterActive) {
      // Filter intended: render filteredGeoJSON if available, otherwise empty (hide-all).
      // Using ?? guarantees "filter intended but data not yet ready" renders empty — the
      // structural anti-flash guarantee (SC-3). filteredGeoJSON !== null is NOT the decision
      // criterion; intendedFilterActive is.
      const activeFeatures = (this.filteredGeoJSON ?? { type: 'FeatureCollection' as const, features: [] }).features;
      occSource.setData({
        type: 'FeatureCollection',
        features: this._visibleByTier(activeFeatures),
      });
      // Ghost: full set minus visible IDs. Only computable once filtered set + visibleIds arrive.
      if (this.filteredGeoJSON !== null && this.visibleIds !== null) {
        const ghostFeatures = this._visibleByTier(
          this._fullGeoJSON.features.filter(f => !this.visibleIds!.has(f.properties.occId))
        );
        ghostSource.setData({ type: 'FeatureCollection', features: ghostFeatures });
      } else {
        ghostSource.setData({ type: 'FeatureCollection', features: [] });
      }
    } else {
      // No filter intended -- render full set and clear ghost
      occSource.setData({
        type: 'FeatureCollection',
        features: this._visibleByTier(this._fullGeoJSON.features),
      });
      ghostSource.setData({ type: 'FeatureCollection', features: [] });
    }

    this._applySelection();
  }

  private _applySelection() {
    if (!this._map) return;
    const selectedSource = this._map.getSource('selected-occurrences') as maplibregl.GeoJSONSource | undefined;
    if (!selectedSource || !this._fullGeoJSON) return;

    const hasSelection = this.selectedOccIds !== null && this.selectedOccIds.size > 0;

    // Dim background layers when a selection is active so selected dots stand out.
    const dimOpacity = hasSelection ? 0.3 : 1;
    if (this._map.getLayer('clusters')) {
      this._map.setPaintProperty('clusters', 'circle-opacity', dimOpacity);
      this._map.setPaintProperty('clusters', 'circle-stroke-opacity', dimOpacity);
    }
    if (this._map.getLayer('cluster-count')) {
      this._map.setPaintProperty('cluster-count', 'text-opacity', dimOpacity);
    }
    if (this._map.getLayer('unclustered-point')) {
      this._map.setPaintProperty('unclustered-point', 'circle-opacity', dimOpacity);
      this._map.setPaintProperty('unclustered-point', 'circle-stroke-opacity', dimOpacity);
    }

    if (!hasSelection) {
      selectedSource.setData({ type: 'FeatureCollection', features: [] });
      return;
    }

    const features = this._visibleByTier(this._fullGeoJSON.features).filter(f => {
      const id = f.properties.occId;
      if (!this.selectedOccIds!.has(id)) return false;
      return this.visibleIds === null || this.visibleIds.has(id);
    });
    selectedSource.setData({ type: 'FeatureCollection', features });
  }

  private _applyTierFilter() {
    // Re-set the source data so clusters AND unclustered points both honor the
    // hidden-tier set. _applyVisibleIds runs _visibleByTier over the data
    // and re-clusters; _applySelection drops hidden-tier points from the
    // selection overlay.
    this._applyVisibleIds();
    this._applySelection();
  }


  private async _loadBoundaryData() {
    try {
      const [countiesResp, ecoregionsResp, placesUrl, ecoregionsL4Url, wildernessUrl] = await Promise.all([
        resolveDataUrl('counties').then(url => fetch(url!)),
        resolveDataUrl('ecoregions').then(url => fetch(url!)),
        resolveDataUrl('places'),
        resolveDataUrl('ecoregions_l4'),
        resolveDataUrl('wilderness'),
      ]);
      const countiesData = await countiesResp.json();
      const ecoregionsData = await ecoregionsResp.json();
      const placesData = placesUrl
        ? await fetch(placesUrl).then(r => r.json())
        : { type: 'FeatureCollection', features: [] };
      // Absent key = a manifest published before this overlay existed; the layer
      // stays empty and its toggle draws nothing, rather than the whole boundary
      // load failing and taking counties/ecoregions/places down with it.
      const ecoregionsL4Data = ecoregionsL4Url
        ? await fetch(ecoregionsL4Url).then(r => r.json())
        : { type: 'FeatureCollection', features: [] };
      const wildernessData = wildernessUrl
        ? await fetch(wildernessUrl).then(r => r.json())
        : { type: 'FeatureCollection', features: [] };

      // Build ID-to-name maps (generateId assigns sequential integers)
      this._countyIdMap = new Map(
        (countiesData.features as { properties?: { NAME?: string } }[]).map(
          (f, i) => [i, f.properties?.NAME ?? '']
        )
      );
      this._ecoregionIdMap = new Map(
        (ecoregionsData.features as { properties?: { NA_L3NAME?: string } }[]).map(
          (f, i) => [i, f.properties?.NA_L3NAME ?? '']
        )
      );
      // _placeIdMap maps feature id (generateId sequential int) → slug
      this._placeIdMap = new Map(
        (placesData.features as { properties?: { slug?: string } }[]).map(
          (f, i) => [i, f.properties?.slug ?? '']
        )
      );
      this._ecoregionL4IdMap = new Map(
        (ecoregionsL4Data.features as { properties?: { slug?: string } }[]).map(
          (f, i) => [i, f.properties?.slug ?? '']
        )
      );

      (this._map!.getSource('counties') as maplibregl.GeoJSONSource).setData(countiesData);
      (this._map!.getSource('ecoregions') as maplibregl.GeoJSONSource).setData(ecoregionsData);
      (this._map!.getSource('places') as maplibregl.GeoJSONSource).setData(placesData);
      (this._map!.getSource('ecoregions_l4') as maplibregl.GeoJSONSource).setData(ecoregionsL4Data);
      (this._map!.getSource('ecoregions_l4_labels') as maplibregl.GeoJSONSource)
        .setData(labelAnchors(ecoregionsL4Data));
      (this._map!.getSource('wilderness') as maplibregl.GeoJSONSource).setData(wildernessData);

      // Apply visibility and selection for URL-restored state
      this._applyBoundaryMode();
      this._applyBoundarySelection();
    } catch (err) {
      console.error('Failed to load boundary GeoJSON:', err);
    }
  }

  private _applyBoundaryMode() {
    if (!this._map?.getLayer('county-fill')) return;
    const countyVis = this.boundaryMode === 'counties' ? 'visible' : 'none';
    const ecoVis = this.boundaryMode === 'ecoregions' ? 'visible' : 'none';
    const placesVis = this.boundaryMode === 'places' ? 'visible' : 'none';
    const ecoL4Vis = this.boundaryMode === 'ecoregions_l4' ? 'visible' : 'none';
    const wildernessVis = this.boundaryMode === 'wilderness' ? 'visible' : 'none';
    this._map.setLayoutProperty('county-fill', 'visibility', countyVis);
    this._map.setLayoutProperty('county-line', 'visibility', countyVis);
    this._map.setLayoutProperty('ecoregion-fill', 'visibility', ecoVis);
    this._map.setLayoutProperty('ecoregion-line', 'visibility', ecoVis);
    this._map.setLayoutProperty('place-fill', 'visibility', placesVis);
    this._map.setLayoutProperty('place-line', 'visibility', placesVis);
    this._map.setLayoutProperty('place-label', 'visibility', placesVis);
    this._map.setLayoutProperty('ecoregion-l4-fill', 'visibility', ecoL4Vis);
    this._map.setLayoutProperty('ecoregion-l4-line', 'visibility', ecoL4Vis);
    this._map.setLayoutProperty('ecoregion-l4-label', 'visibility', ecoL4Vis);
    this._map.setLayoutProperty('wilderness-fill', 'visibility', wildernessVis);
    this._map.setLayoutProperty('wilderness-line', 'visibility', wildernessVis);
    this._map.setLayoutProperty('wilderness-label', 'visibility', wildernessVis);
  }

  private _applyBoundarySelection() {
    if (!this._map?.getSource('counties') || !this._map?.getSource('ecoregions')) return;

    // Clear all feature-state on all boundary sources
    this._map.removeFeatureState({ source: 'counties' });
    this._map.removeFeatureState({ source: 'ecoregions' });
    this._map.removeFeatureState({ source: 'places' });
    this._map.removeFeatureState({ source: 'ecoregions_l4' });

    if (this.boundaryMode === 'counties') {
      for (const [id, name] of this._countyIdMap.entries()) {
        if (this.filterState.selectedCounties.has(name)) {
          this._map.setFeatureState({ source: 'counties', id }, { selected: true });
        }
      }
    } else if (this.boundaryMode === 'ecoregions') {
      for (const [id, name] of this._ecoregionIdMap.entries()) {
        if (this.filterState.selectedEcoregions.has(name)) {
          this._map.setFeatureState({ source: 'ecoregions', id }, { selected: true });
        }
      }
    } else if (this.boundaryMode === 'places') {
      // highlight matching polygon when mode=places and filter active
      for (const [id, slug] of this._placeIdMap.entries()) {
        if (this.filterState.selectedPlace === slug) {
          this._map.setFeatureState({ source: 'places', id }, { selected: true });
        }
      }
    } else if (this.boundaryMode === 'ecoregions_l4') {
      // same slug-keyed highlight — a Level IV ecoregion is a place (beeatlas-8gcw)
      for (const [id, slug] of this._ecoregionL4IdMap.entries()) {
        if (this.filterState.selectedPlace === slug) {
          this._map.setFeatureState({ source: 'ecoregions_l4', id }, { selected: true });
        }
      }
    }
  }

  private async _handleClusterClick(feature: maplibregl.MapGeoJSONFeature) {
    if (!this._map) return;

    const clusterId = feature.properties?.cluster_id as number | undefined;
    const pointCount = feature.properties?.point_count as number | undefined;
    if (clusterId == null || pointCount == null) return;

    const source = this._map.getSource('occurrences') as maplibregl.GeoJSONSource;

    try {
      // Promise-based in MapLibre; the Mapbox signature took a callback.
      const leaves = await source.getClusterLeaves(clusterId, pointCount, 0);

      const toShow = this.visibleIds !== null
        ? leaves.filter(f => this.visibleIds!.has(f.properties?.occId))
        : leaves;
      if (toShow.length === 0) return;

      const toShowIds = toShow.map(f => f.properties!.occId as string);
      const occurrences = await getOccurrences(toShowIds);
      this._emit('map-click-occurrence', { occurrences, occIds: toShowIds });
    } catch (err) {
      console.error('Failed to get cluster leaves:', err);
    }
  }

  private async _handlePointClick(feature: maplibregl.MapGeoJSONFeature) {
    const occId = feature.properties?.occId as string;
    if (!occId) return;

    // Skip ghost features (filtered out)
    if (this.visibleIds !== null && !this.visibleIds.has(occId)) return;

    const occurrences = await getOccurrences([occId]);
    if (occurrences.length === 0) return;
    this._emit('map-click-occurrence', { occurrences, occIds: [occId] });
  }

  private _handleRegionClick(
    feature: maplibregl.MapGeoJSONFeature,
    nameProperty: string,
    e: maplibregl.MapMouseEvent,
  ) {
    const name = feature.properties?.[nameProperty] as string | undefined;
    if (!name) return;

    // shiftKey toggles the region into/out of a multi-region selection, and this
    // only ever sees a shift-CLICK — but NOT because _clickConsumed guards it.
    // The capture-phase _onRectMouseDown sets that flag and MapLibre's own
    // map-level 'mousedown' handler clears it a moment later, which is precisely
    // what lets a shift-click reach the chain at all. What keeps a shift-DRAG out
    // is MapLibre: past its click tolerance it fires no 'click' event. Verified
    // by UAT (beeatlas-ecn, A7/A8 and B3), so do not "fix" the ordering to make
    // the flag survive — that would kill shift-click region selection outright.
    this._emit('map-click-region', {
      name,
      shiftKey: (e.originalEvent as MouseEvent).shiftKey,
    });
  }

  private _handlePlaceClick(feature: maplibregl.MapGeoJSONFeature) {
    const slug = feature.properties?.['slug'] as string | undefined;
    if (!slug) return;

    this._emit('place-selected', { slug });
  }
}
