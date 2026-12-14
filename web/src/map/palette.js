// One palette for every map and legend, so the site reads as one cartographic system.
// The basemap is a warm, quiet "paper" so the thematic layers carry the color.

export const BASE = {
  // Muted, park-map tones (sage, slate blue, soft gold) kept light so thematic layers read on top.
  outside: '#e9e7e1',     // land outside the study area
  land: '#f7f6f2',
  water: '#a9c1d3',
  waterLine: '#8fadc4',
  waterLabel: '#3f5f80',
  park: '#dbe6c9',
  golf: '#e2ead3',
  cemetery: '#e3e6da',
  parkLabel: '#4d6b45',
  boundary: '#7a7268',
  motorway: '#f3d88f',    // soft gold, like the highway color on a printed city map
  motorwayCase: '#c9a24c',
  major: '#ffffff',
  majorCase: '#b8b2a8',
  minor: '#ffffff',
  minorCase: '#cdc7bd',
  local: '#ffffff',
  localCase: '#dcd6cc',
  path: '#c9c2b6',
  rail: '#9b948b',
  building: '#ddd8cf',
  label: '#3b3a36',
  labelSoft: '#6d6a63',
  halo: 'rgba(255,255,255,0.9)',
  landmark: '#a5525f',    // dusty rose, from the same printed-map palette
};

// The QGIS-rendered raster basemaps (Flood = hydro, Utilities = mono). Their full palettes live in
// scripts/qgis/render_basemap.py; these are the few colors the live vector layers must match.
export const RASTER_BASE = {
  hydro: { outside: '#e4e0d7', water: '#dce6ed', shieldHalo: '#fbf3dc' },
  mono: { outside: '#e5e7ea', water: '#d5d9de', shieldHalo: '#e6e8ec' },
};

// Sequential ramps, light to dark, six classes each. ColorBrewer (Cynthia Brewer, Penn State):
// light, perceptually ordered and colorblind-safe.
export const RAMP = {
  brick: ['#ffffd4', '#fee391', '#fec44f', '#fe9929', '#d95f0e', '#993404'],  // YlOrBr: buildings
  teal: ['#a8ddb5', '#7bccc4', '#4eb3d3', '#2b8cbe', '#0868ac', '#084081'],   // GnBu 9-class, classes 4-9: transit access
  plum: ['#feebe2', '#fcc5c0', '#fa9fb5', '#f768a1', '#c51b8a', '#7a0177'],   // RdPu: overstatement
  // Walk distance per building (Transportation dots), close = dark. Own ramp so the two closest
  // classes differ in lightness (L* 13 vs 43); checked with CIEDE2000 + CVD, every step >= 12.
  walk: ['#081d58', '#0868ac', '#2b8cbe', '#4eb3d3', '#7bccc4', '#a8ddb5'],
  slate:['#f1eef6', '#d0d1e6', '#a6bddb', '#74a9cf', '#2b8cbe', '#045a8d'],  // PuBu: street network
};

export const FLOOD = {
  '100-yr': '#2f6ea8',
  '500-yr': '#e5a64b',    // FEMA / NYT warm amber: separates cleanly from river blue and levee lavender (CVD-safe)
  levee: '#b39bc8',       // soft lavender fill for the levee-protected zone
  leveeHatch: '#6b4c8c',  // fine purple diagonals drawn over the lavender fill
  floodwall: '#2a2622',   // dark charcoal barrier line so levees separate from behind-levee purple roads
  cso: '#6b645c',         // muted slate for the MoDNR combined-sewer basin
  drainage: '#1a6d6e',    // muted teal for 3DEP topographic drainage screening (distinct from river blue)
  drainageSub: '#5a9495', // lighter teal for secondary tributary paths
};

// Exposed features in each zone, drawn darker than the zone fill for >=3.8:1 contrast.
export const FLOOD_DARK = {
  '100-yr': '#0e3257',
  '500-yr': '#8a4b08',
  levee: '#6a51a3',
};

// Power lines by voltage (Utilities page only), dark red to orange: the higher the voltage, the
// darker and wider, so width still tells the tiers apart without color. Lines with no voltage
// tag and minor lines use muted browns.
export const POWER = {
  kv345: '#7f0000',
  kv138: '#b8261b',
  kv34: '#dd5a35',
  kv34Label: '#a8321c',   // 34.5 kV label text, darker than the line so it reads at 11 px
  untagged: '#8a6a5e',
  minor: '#7a5d53',       // no casing, so dark enough for 3.9:1 on the 100-yr fill (5.5:1 on land)
  substation: '#2a2622',  // substation square border, yard outline and labels
};

export const ISO = { 5: '#54278f', 10: '#807dba', 15: '#9e9ac8' };  // ColorBrewer Purples

// Street Network QC palette (Okabe-Ito-aligned separation; >=3.7:1 contrast on paper land).
export const QC = {
  dead_end: '#b86b00',
  near_miss: '#b3261e',
  crossing: '#b3261e',
  overlap: '#6d28d9',
  island: '#3e5266',
  trap: '#0072b2',
};

// Power Grid QC palette (cool spectrum so markers separate cleanly from warm red/orange power lines).
export const GRID_QC = {
  dangle: '#0077b6',
  mismatch: '#7b2cbf',
  unmapped: '#3d4f5f',
};

// Transit lines: a charcoal core on a cream casing, so routes read on top of any color ramp.
export const TRANSIT = { bus: '#3a3530', casing: '#fbfaf6', MLR: '#cc0033', MLB: '#333399', stop: '#3a3530' };

// Neutral gray for "no data / not applicable" areas.
export const NO_DATA = '#e3e0d9';

/** A MapLibre `step` expression mapping `value` into a ramp at the given breaks. */
export function stepColor(value, breaks, ramp) {
  const expr = ['step', value, ramp[0]];
  breaks.forEach((b, i) => expr.push(b, ramp[i + 1]));
  return expr;
}

/** Legend rows for the same classes: "< b0", "b0–b1", ..., "≥ bn". */
export function stepLegend(breaks, ramp, fmt = (v) => v) {
  return ramp.map((color, i) => ({
    color,
    label: i === 0 ? `< ${fmt(breaks[0])}`
      : i === breaks.length ? `≥ ${fmt(breaks[i - 1])}`
        : `${fmt(breaks[i - 1])} – ${fmt(breaks[i])}`,
  }));
}
