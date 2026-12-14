// Where the services live. By default these are paths on the site itself:
//   production  Caddy sends /tiles/* to pg_tileserv and /api/* to the API (deploy/Caddyfile)
//   npm run dev the Vite dev server does the same, to localhost:7800 and :8000 (vite.config.js)
// To point at services somewhere else, set VITE_TILES_URL / VITE_API_URL in web/.env.local.
const TILES_BASE = import.meta.env.VITE_TILES_URL || '/tiles';
const API_BASE = import.meta.env.VITE_API_URL || '/api';

// MapLibre loads tiles in a web worker, which can't resolve a relative URL like "/tiles", so
// turn each base into a full URL. An absolute override (http://...) passes through unchanged.
const absolute = (base) => new URL(base, window.location.origin).href.replace(/\/$/, '');
export const TILES_URL = absolute(TILES_BASE);
export const API_URL = absolute(API_BASE);

export const REPO_URL = 'https://github.com/brodyb-dev/gis-portfolio';
export const repoFile = (path) => `${REPO_URL}/blob/main/${path}`;

export const CONTACT_EMAIL = 'brodyg.maps@gmail.com';

// Contact details: a name and an email only. Nothing else personal goes on the site.
export const PROFILE = {
  name: 'Brody G.',
  email: CONTACT_EMAIL,
};

// Grid QC cross-check: SQL findings (76 dangles + 63 voltage mismatches + 116 substations with no
// line) that the QGIS model also found. From the comparison table in docs/qgis-grid-qc.md
// ("Same features" column, 0 "Only SQL"). That report is regenerated: re-read it after a rerun.
export const GRID_QC_MATCHED = { sql: 255, qgis: 255 };

// ---- Map book (QGIS Atlas PDF) ------------------------------------------------------------
// scripts/qgis/build_atlas.py writes the PDF to web/public/docs/ and six thumbnails to
// web/public/img/atlas/page-XX.png. Keep MAPBOOK_READY false until both exist, so the site never
// ships a broken link; every map book block on the site hides itself while it is false.
export const MAPBOOK_READY = true;
export const MAPBOOK_PDF = `${import.meta.env.BASE_URL}docs/substation-floodplain-atlas.pdf`;
export const MAPBOOK_PAGES = 36;      // cover + index + 33 maps + notes (docs/atlas-facts.md, Build checks)
export const MAPBOOK_SIZE_MB = 18.3;  // measured 2026-12-14 (build_atlas.py prints it)

/** "Open the map book (PDF, 11×17, N MB)" style labels; the size is left out until it is known. */
export const mapbookSize = () => (MAPBOOK_SIZE_MB ? `, ${MAPBOOK_SIZE_MB} MB` : '');

// Thumbnails rendered from the PDF. VERIFY the page numbers against the "Per page" table in
// docs/atlas-facts.md after each atlas build (values below are from the 2026-12-11 report).
const atlasThumb = (page, alt) => ({
  file: `${import.meta.env.BASE_URL}img/atlas/page-${String(page).padStart(2, '0')}.png`, page, alt });
export const MAPBOOK_THUMBS = {
  cover: atlasThumb(1, 'Map book cover: Substations and FEMA Flood Zones'),
  index: atlasThumb(2, 'Map book page 2: index map of all 33 substations'),
  floodway: atlasThumb(3, 'Map book page 3: substation in the Regulatory Floodway, Castle Point'),
  waldron: atlasThumb(11, 'Map book page 11: Waldron Substation, 100-year floodplain, road access cut off'),
  levee: atlasThumb(27, 'Map book page 27: substation behind a levee, Champ'),
};

// Study area: St. Louis City + County.
export const STUDY_BOUNDS = [[-90.74, 38.383], [-90.114, 38.9]];
export const MAX_BOUNDS = [[-91.15, 38.2], [-89.7, 39.1]];

/** A vector tile source for one pg_tileserv layer, optionally limited to some properties. */
export function tileSource(layer, { properties, minzoom = 0, maxzoom = 16 } = {}) {
  const q = properties?.length ? `?properties=${properties.join(',')}` : '';
  return {
    type: 'vector',
    tiles: [`${TILES_URL}/${layer}/{z}/{x}/{y}.pbf${q}`],
    minzoom,
    maxzoom,
  };
}
