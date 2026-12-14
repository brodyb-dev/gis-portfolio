import { useEffect, useState } from 'react';
import MapView, { clickPopup, setVisible } from '../components/MapView.jsx';
import { Link } from 'react-router-dom';
import { Disclosure, Legend, MapPanel, Segmented, Stat, TerrainControl, Toggle } from '../components/Panel.jsx';
import { MapbookPanel } from '../components/MapBook.jsx';
import { FLOOD_DARK, GRID_QC, POWER } from '../map/palette.js';
import { MEDIUM, mapCredits, REGULAR, setHillshade } from '../map/basemap.js';
import { addFloodZones, isClass } from '../map/floodZones.js';
import { GRID_QC_MATCHED, tileSource } from '../config.js';
import { fmt, useApi } from '../api.js';

// kv_max is a numeric column, which arrives in the tile as a string, hence to-number.
const KV = ['to-number', ['get', 'kv_max'], 0];
const isVClass = (...classes) => ['in', ['get', 'voltage_class'], ['literal', classes]];
const zoomRamp = (...stops) => ['interpolate', ['linear'], ['zoom'], ...stops];

// Line styles by voltage, drawn bottom to top. w = line width at zoom 9, 13 and 17. The width
// steps are the cue that doesn't depend on color, so keep them distinct.
const TIERS = [
  { id: 'minor', label: 'Distribution / minor line (zoom 13+)', color: POWER.minor, w: [0.8, 0.8, 1.6], minzoom: 13,
    casing: false, filter: isVClass('minor_unknown', 'distribution') },
  { id: 'untagged', label: 'Voltage not tagged', color: POWER.untagged, w: [1.2, 1.6, 2.5], dots: true,
    filter: isVClass('line_unknown') },
  { id: 'kv34', label: '34.5 kV', color: POWER.kv34, w: [1.2, 2, 3.5], filter: isVClass('subtransmission'),
    labelColor: POWER.kv34Label, labelMinzoom: 13.5 },
  { id: 'kv138', label: '138 kV', color: POWER.kv138, w: [1.8, 3, 5], labelMinzoom: 12,
    filter: ['all', isVClass('transmission'), ['<', KV, 300]] },
  { id: 'kv345', label: '345 kV', color: POWER.kv345, w: [2.5, 4, 7], labelMinzoom: 11,
    filter: ['all', isVClass('transmission'), ['>=', KV, 300]] },
];
const hasCasing = (t) => t.casing !== false;
const LEGEND_WIDTH = { kv345: 4, kv138: 3, kv34: 2, untagged: 1.6, minor: 1 };

// This page focuses strictly on FEMA's high-risk 100-year floodplain (1% annual chance / SFHA).
const HIGH_RISK = isClass('100-yr');
const HIGH_RISK_LABEL = '100-year floodplain (1% annual chance, high risk)';

const width = ([w9, w13, w17], extra = 0) => zoomRamp(9, w9 + extra, 13, w13 + extra, 17, w17 + extra);
const NETWORK_LAYERS = TIERS.map((t) => `pl-${t.id}`);
const NETWORK_CASES = TIERS.filter(hasCasing).map((t) => `pl-${t.id}-case`);
const EXPOSED_LAYERS = TIERS.flatMap((t) => (hasCasing(t) ? [`gfl-${t.id}-case`, `gfl-${t.id}`] : [`gfl-${t.id}`]));
const EXPOSED_LINES = TIERS.map((t) => `gfl-${t.id}`);  // line layers only, for the popup `unless` lists
const LINE_LABELS = TIERS.filter((t) => t.labelMinzoom).map((t) => `pl-label-${t.id}`);
const ZONE_LAYERS = ['zones-fill', 'zones-line'];
const HIDDEN_ZONE_LAYERS = ['zones-levee-fill', 'zones-levee', 'zones-500-line'];
const SUB_LAYERS = ['sub-hit', 'sub-icon', 'sub-label', 'sub-yard', 'sub-yard-line'];
const QC_LAYERS = ['grid-qc-unmapped', 'grid-qc-dangle', 'grid-qc-mismatch-halo', 'grid-qc-mismatch'];
const QC_GROUPS = {
  dangle: ['grid-qc-dangle'],
  mismatch: ['grid-qc-mismatch-halo', 'grid-qc-mismatch'],
  unmapped: ['grid-qc-unmapped'],
};
const OVERLAYS = {
  lines: [...NETWORK_LAYERS, ...NETWORK_CASES, ...EXPOSED_LAYERS, ...LINE_LABELS],
  subs: SUB_LAYERS,
  flood: ZONE_LAYERS,
};
const PAGE_VIEWS = [{ value: 'flood', label: 'Flood risk' }, { value: 'qc', label: 'Grid QC' }];
const DETAIL_ZOOM = 13;  // distribution lines and substation yards appear here

// This page only: clean black-and-white / grayscale basemap so power lines and FEMA flood zones
// carry all the color. Applied after addFloodZones so `flood-water` is also grayscaled.
// The page uses the QGIS 'mono' raster basemap (same colors, baked into the tiles), so the
// ground and road entries find no layer and are skipped by setPaints; the label recolors apply.
const MONO_BASEMAP = [
  ['background', 'background-color', '#e5e7ea'],
  ['land', 'fill-color', '#f9fafb'],
  ['parks', 'fill-color', ['match', ['get', 'kind'], 'golf', '#eff0f2', 'cemetery', '#eceef0', '#eceef0']],
  ['water', 'fill-color', '#d5d9de'],
  ['flood-water', 'fill-color', '#d5d9de'],
  ['streams', 'line-color', '#c4c9cf'],
  ['road-path', 'line-color', '#d0d3d8'],
  ['road-service', 'line-color', '#e0e3e7'],
  ['road-local-case', 'line-color', '#e2e5e9'],
  ['road-local', 'line-color', '#ffffff'],
  ['road-minor-case', 'line-color', '#d4d8dd'],
  ['road-minor', 'line-color', '#ffffff'],
  ['road-major-case', 'line-color', '#c2c7ce'],
  ['road-major', 'line-color', '#ffffff'],
  ['road-motorway-case', 'line-color', '#9fa6b0'],
  ['road-motorway', 'line-color', '#e6e8ec'],
  ['rail', 'line-color', '#a5aab2'],
  ['county-line', 'line-color', '#5c626b'],
  ['label-water', 'text-color', '#5a616b'],
  ['label-park', 'text-color', '#686e77'],
  ['label-street-minor', 'text-color', '#666c75'],
  ['label-street-major', 'text-color', '#454a52'],
  ['label-highway', 'text-color', '#2b2f36'],
  ['label-highway', 'text-halo-color', '#e6e8ec'],
  ['label-neighborhood', 'text-color', '#686e77'],
  ['label-town', 'text-color', '#22252a'],
  ['landmark-dot', 'circle-color', '#5c626b'],
  ['label-landmark', 'text-color', '#454a52'],
];

// This page only: 100-year high-risk floodplain as light context under the grid.
const ZONE_LIGHT = [
  ['zones-fill', 'fill-opacity', zoomRamp(9, 0.4, 15, 0.4)],
  ['zones-line', 'line-color', '#2f6ea8'],
  ['zones-line', 'line-width', zoomRamp(9, 0.75, 15, 1.25)],
  ['zones-line', 'line-opacity', ['step', ['zoom'], 0.55, 12, 0.9]],
];

// Substation squares. In the 100-year high-risk floodplain: dark blue fill, dark border, drawn
// about 1.3x larger. Outside it: white (hollow) with a light gray border, so the exposed ones stand out.
// `size` is the canvas size in px at pixelRatio 2 (28 px canvas = a 14 px square on screen).
const SUB_STYLE = {
  'sub-out': { fill: '#ffffff', border: '#8a9099', size: 28 },
  'sub-100': { fill: FLOOD_DARK['100-yr'], border: POWER.substation, size: 36 },
};

const LINE_PROPS = ['osm_id', 'power', 'location', 'circuits', 'voltage_class', 'kv_max', 'voltage', 'name', 'ref', 'operator'];
const osmLink = (type, id) => `<a href="https://www.openstreetmap.org/${type}/${id}" target="_blank" rel="noreferrer">View in OpenStreetMap</a>`;
const kvText = (volts) => `${fmt.num(volts / 1000, 2).replace(/\.?0+$/, '')} kV`;
const key = (text) => `<span class="pop-k">${text}</span>`;
const ACCESS_LABEL = {
  in_100yr_severed: 'Approach roads flooded in 100-yr event',
  in_100yr_accessible: 'Dry approach road available',
  dry_isolated: 'Dry yard · cut off by flooded roads',
  accessible: 'Dry road access',
};
const subDisplayName = (s) => s.name || (s.location_label ? `Unnamed (${s.location_label})` : 'Unnamed substation');

/** Volts from one OSM voltage value: "138000" -> 138000, "13.8kV" -> 13800, text -> NaN. */
function toVolts(value) {
  const m = value.trim().match(/^(\d+(?:\.\d+)?)\s*(kv)?$/i);  // the same rule as etl/11_power.py
  if (!m) return NaN;
  return m[2] ? Number(m[1]) * 1000 : Number(m[1]);
}

/** The distinct voltages in an OSM voltage list such as "138000;138000;34500", highest first. */
function voltages(voltage) {
  return [...new Set(String(voltage || '').split(/[;,]/).map(toVolts).filter((v) => v > 0))]
    .sort((a, b) => b - a);
}

/** "138 kV · also carries 34.5 kV", or "Voltage not tagged". */
function voltageText(voltage) {
  const [top, ...rest] = voltages(voltage);
  if (!top) return 'Voltage not tagged';
  return kvText(top) + (rest.length ? ` · also carries ${rest.map(kvText).join(', ')}` : '');
}

/** The popup title for a line: "345 kV transmission line", "34.5 kV subtransmission line", ... */
function lineTitle(p, top) {
  const word = {
    transmission: 'transmission line',
    subtransmission: 'subtransmission line',
    distribution: 'distribution line',
  }[p.voltage_class] || 'line';
  if (top) return `${kvText(top)} ${word}`;
  return p.voltage_class === 'minor_unknown'
    ? 'Minor / distribution line, voltage not tagged'
    : 'Power line, voltage not tagged';
}

function linePopup(p) {
  const [top, ...rest] = voltages(p.voltage);
  const rows = [`<strong>${lineTitle(p, top)}</strong>`];
  if (rest.length) rows.push(`also carries ${rest.map(kvText).join(', ')}`);
  const meta = [];
  if (p.power === 'cable' || p.location === 'underground') meta.push('Underground cable');
  if (p.circuits) meta.push(`${p.circuits} circuit${String(p.circuits) === '1' ? '' : 's'} tagged`);
  if (meta.length) rows.push(meta.join(' · '));
  const nameOrRef = [p.name, p.ref].filter(Boolean).join(' · ');
  if (nameOrRef) rows.push(`${key('Name or ref:')} ${nameOrRef}`);
  rows.push(`${key('Operator:')} ${p.operator || 'not tagged in OSM'}`);
  if (p.flood_class === '100-yr') {  // only the 100-yr exposed pieces (gfl-*) carry a zone and a length
    const fw = p.is_floodway ? ' · Regulatory Floodway' : '';
    rows.push(`${key('Flood zone:')} ${HIGH_RISK_LABEL} · ${fmt.dist(p.length_m)} in this zone${fw}`);
  }
  rows.push(osmLink('way', p.osm_id));
  return rows.join('<br>');
}

function substationPopup(p) {
  const details = [p.operator, p.voltage && voltageText(p.voltage), p.substation_type]
    .filter(Boolean).join(' · ') || 'Operator and voltage not tagged in OSM';
  let zone = 'Outside the 100-year high-risk floodplain';
  if (p.flood_class === '100-yr') {
    const sharePct = 100 * Number(p.share_in_zone);
    const extent = p.osm_type === 'node'
      ? 'mapped as a point in this zone'
      : `${sharePct > 0 && sharePct < 1 ? '< 1%' : `${fmt.int(sharePct)}%`} of the yard in this zone`;
    const fw = p.is_floodway ? ' · Regulatory Floodway' : '';
    zone = `${key('Flood zone:')} ${HIGH_RISK_LABEL} · ${extent}${fw}`;
  }
  const rows = [`<strong>${subDisplayName(p)}</strong>`, details, zone];
  if (p.flood_access && ACCESS_LABEL[p.flood_access]) {
    rows.push(`${key('100-yr road access:')} ${ACCESS_LABEL[p.flood_access]}`);
  }
  rows.push(`${fmt.int(p.bldg_half_mi)} buildings within ½ mi (not customers served)`);
  rows.push(osmLink(p.osm_type, p.osm_id));
  return rows.join('<br>');
}

function qcPopup(p) {
  const kind = p.category === 'topology' ? 'Topology issue' : 'OSM completeness gap';
  return [`<strong>${p.title}</strong>`, `${key('Category:')} ${kind}`, p.detail, osmLink(p.osm_type, p.osm_id)].join('<br>');
}

/** One line layer per voltage tier (plus a white casing under it), for the network or the 100-yr exposed pieces. */
function addLines(map, source, layer, prefix, extraFilter = null) {
  for (const t of TIERS) {
    const filter = extraFilter ? ['all', t.filter, extraFilter] : t.filter;
    const base = { type: 'line', source, 'source-layer': layer, filter,
                   layout: { 'line-cap': 'round', 'line-join': 'round' } };
    if (t.minzoom) base.minzoom = t.minzoom;
    if (hasCasing(t)) {  // a white halo keeps each line at 3:1 or better over the zone fills and roads
      map.addLayer({ ...base, id: `${prefix}-${t.id}-case`,
        paint: { 'line-color': '#ffffff', 'line-opacity': 0.9, 'line-width': width(t.w, 2) } }, 'top-anchor');
    }
    map.addLayer({ ...base, id: `${prefix}-${t.id}`,
      paint: { 'line-color': t.color, 'line-width': width(t.w),
               ...(t.dots ? { 'line-dasharray': [1, 1.5] } : {}) } }, 'top-anchor');
  }
}

/** Voltage labels along the transmission and subtransmission lines, one layer per tier. */
function addLineLabels(map) {
  for (const t of TIERS.filter((tier) => tier.labelMinzoom)) {
    map.addLayer({ id: `pl-label-${t.id}`, type: 'symbol', source: 'plines', 'source-layer': 'core.power_lines',
      minzoom: t.labelMinzoom, filter: t.filter,
      // kv_max is already in kV; to-number then to-string drops trailing zeros ("138.00" -> "138").
      layout: { 'symbol-placement': 'line', 'text-field': ['concat', ['to-string', KV], ' kV'],
                'text-font': MEDIUM, 'text-size': 11, 'symbol-spacing': 500, 'text-max-angle': 30,
                'text-padding': 4 },
      paint: { 'text-color': t.labelColor || t.color, 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 } });
  }
}

/**
 * The square substation symbols, drawn on a canvas and added as map images (like the levee
 * hatch). Each is a white margin, a border, then the fill (see SUB_STYLE). Margin and border
 * are 1 and 2 screen px, so 2 and 4 canvas px at pixelRatio 2.
 */
function addSubstationImages(map) {
  const margin = 2;
  const border = 4;
  for (const [id, { fill, border: borderColor, size }] of Object.entries(SUB_STYLE)) {
    if (map.hasImage(id)) continue;
    const canvas = document.createElement('canvas');
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, size, size);
    ctx.fillStyle = borderColor;
    ctx.fillRect(margin, margin, size - 2 * margin, size - 2 * margin);
    ctx.fillStyle = fill;
    const inset = margin + border;
    ctx.fillRect(inset, inset, size - 2 * inset, size - 2 * inset);
    map.addImage(id, ctx.getImageData(0, 0, size, size), { pixelRatio: 2 });
  }
}

function addSubstations(map) {
  const yards = { source: 'subyards', 'source-layer': 'analysis.grid_flood_substations',
                  minzoom: DETAIL_ZOOM, filter: HIGH_RISK };
  const points = { source: 'subpts', 'source-layer': 'analysis.substation_pts' };

  map.addLayer({ id: 'sub-yard', type: 'fill', ...yards,
    paint: { 'fill-color': POWER.substation, 'fill-opacity': 0.08 } }, 'top-anchor');
  map.addLayer({ id: 'sub-yard-line', type: 'line', ...yards,
    paint: { 'line-color': POWER.substation, 'line-width': 1, 'line-dasharray': [2, 1] } }, 'top-anchor');
  // An invisible, generous click target: the squares are small at low zooms.
  map.addLayer({ id: 'sub-hit', type: 'circle', ...points,
    paint: { 'circle-radius': 12, 'circle-opacity': 0, 'circle-stroke-opacity': 0 } }, 'top-anchor');
  addSubstationImages(map);
  map.addLayer({ id: 'sub-icon', type: 'symbol', ...points,
    layout: { 'icon-image': ['case', HIGH_RISK, 'sub-100', 'sub-out'],
              'icon-size': zoomRamp(9, 0.6, 12, 0.85, 15, 1),
              'icon-allow-overlap': true,
              'symbol-sort-key': ['case', HIGH_RISK, 1, 0] } }, 'top-anchor');
}

/** Substation names on top of everything: 100-yr ones from zoom 11, every named one from 12. */
function addSubstationLabels(map) {
  map.addLayer({ id: 'sub-label', type: 'symbol', source: 'subpts', 'source-layer': 'analysis.substation_pts',
    minzoom: 11, filter: ['all', ['has', 'name'], ['any', HIGH_RISK, ['>=', ['zoom'], 12]]],
    layout: { 'text-field': ['get', 'name'], 'text-font': REGULAR,
              'text-size': zoomRamp(12, 11.5, 16, 13), 'text-max-width': 8,
              'text-variable-anchor': ['left', 'right', 'top', 'bottom'], 'text-radial-offset': 1.1,
              'text-optional': true },
    paint: { 'text-color': POWER.substation, 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 } });
}

/** Restyle a list of [layer, paint property, value] on this map only. */
function setPaints(map, changes) {
  for (const [id, prop, value] of changes) {
    if (map.getLayer(id)) map.setPaintProperty(id, prop, value);
  }
}

function setup(map) {
  // Line and substation popups win over the zone popup under them. (A yard has no popup of its
  // own, so a click on a yard away from its square still shows the zone.)
  addFloodZones(map, { popupUnless: [...NETWORK_LAYERS, ...EXPOSED_LINES, 'sub-hit'] });
  // Restrict this map to FEMA's high-risk 100-year floodplain only (hide 500-yr and levee layers).
  map.setFilter('zones-fill', HIGH_RISK);
  map.setFilter('zones-line', HIGH_RISK);
  setVisible(map, HIDDEN_ZONE_LAYERS, false);
  setPaints(map, MONO_BASEMAP);
  setPaints(map, ZONE_LIGHT);
  map.setLayerZoomRange('zones-line', 9, 24);

  map.addSource('plines', tileSource('core.power_lines', { properties: LINE_PROPS }));
  map.addSource('gflines', tileSource('analysis.grid_flood_lines', { properties: [...LINE_PROPS, 'flood_class', 'is_floodway', 'length_m'] }));
  map.addSource('subpts', tileSource('analysis.substation_pts', {
    properties: ['osm_id', 'osm_type', 'name', 'location_label', 'operator', 'voltage', 'substation_type',
                 'flood_class', 'is_floodway', 'flood_access', 'share_in_zone', 'bldg_half_mi'] }));
  map.addSource('subyards', tileSource('analysis.grid_flood_substations', { properties: ['flood_class'], minzoom: 12 }));
  map.addSource('gridqc', tileSource('qc.grid_findings', {
    properties: ['finding_type', 'category', 'title', 'detail', 'osm_type', 'osm_id'], maxzoom: 15 }));

  // The whole network, then the 100-yr stretches drawn the same way on top: they look
  // identical in "All lines" and carry the flood-aware popup. Then substations, then QC, then labels.
  addLines(map, 'plines', 'core.power_lines', 'pl');
  addLines(map, 'gflines', 'analysis.grid_flood_lines', 'gfl', HIGH_RISK);
  addSubstations(map);

  // Power Grid QC layers (cool spectrum so markers separate cleanly from warm power lines; shown only in Grid QC view).
  map.addLayer({ id: 'grid-qc-unmapped', type: 'circle', source: 'gridqc', 'source-layer': 'qc.grid_findings',
    layout: { visibility: 'none' }, filter: ['==', ['get', 'finding_type'], 'unmapped_feed'],
    paint: { 'circle-radius': zoomRamp(9, 3.5, 14, 6), 'circle-color': GRID_QC.unmapped,
             'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.2 } }, 'top-anchor');
  map.addLayer({ id: 'grid-qc-dangle', type: 'circle', source: 'gridqc', 'source-layer': 'qc.grid_findings',
    layout: { visibility: 'none' }, filter: ['==', ['get', 'finding_type'], 'dangle'],
    paint: { 'circle-radius': zoomRamp(9, 4, 14, 6.5), 'circle-color': GRID_QC.dangle,
             'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5 } }, 'top-anchor');
  map.addLayer({ id: 'grid-qc-mismatch-halo', type: 'circle', source: 'gridqc', 'source-layer': 'qc.grid_findings',
    layout: { visibility: 'none' }, filter: ['==', ['get', 'finding_type'], 'voltage_mismatch'],
    paint: { 'circle-radius': zoomRamp(9, 5, 14, 7.5), 'circle-color': 'rgba(0,0,0,0)',
             'circle-stroke-color': '#ffffff', 'circle-stroke-width': 4.5 } }, 'top-anchor');
  map.addLayer({ id: 'grid-qc-mismatch', type: 'circle', source: 'gridqc', 'source-layer': 'qc.grid_findings',
    layout: { visibility: 'none' }, filter: ['==', ['get', 'finding_type'], 'voltage_mismatch'],
    paint: { 'circle-radius': zoomRamp(9, 5, 14, 7.5), 'circle-color': 'rgba(0,0,0,0)',
             'circle-stroke-color': GRID_QC.mismatch, 'circle-stroke-width': 2.5 } }, 'top-anchor');

  addLineLabels(map);
  addSubstationLabels(map);

  for (const id of ['grid-qc-unmapped', 'grid-qc-dangle', 'grid-qc-mismatch']) clickPopup(map, id, qcPopup);
  clickPopup(map, 'sub-hit', substationPopup, { unless: QC_LAYERS });
  for (const t of TIERS) {
    clickPopup(map, `gfl-${t.id}`, linePopup, { unless: [...QC_LAYERS, 'sub-hit'] });
    clickPopup(map, `pl-${t.id}`, linePopup, { unless: [...QC_LAYERS, 'sub-hit', ...EXPOSED_LINES] });
  }
}

/**
 * "All lines" shows the network at full strength; "Flood-exposed" fades the lines, voltage
 * labels and substations outside the 100-year high-risk floodplain (the gfl-* pieces stay full strength).
 */
function applyLineView(map, mode) {
  if (!map.style) return;  // map already removed (unmount, or a dev hot reload)
  const exposed = mode === 'exposed';
  const fadeOutside = exposed ? ['case', HIGH_RISK, 1, 0.35] : 1;
  setPaints(map, [
    ...NETWORK_LAYERS.map((id) => [id, 'line-opacity', exposed ? 0.3 : 1]),
    ...NETWORK_CASES.map((id) => [id, 'line-opacity', exposed ? 0 : 0.9]),
    ...LINE_LABELS.map((id) => [id, 'text-opacity', exposed ? 0.3 : 1]),
    ['sub-icon', 'icon-opacity', fadeOutside],
    ['sub-label', 'text-opacity', fadeOutside],
  ]);
}

const LINE_VIEWS = [{ value: 'exposed', label: 'Floodplain only' }, { value: 'all', label: 'All lines' }];

const LINE_LEGEND = [...TIERS].reverse().map((t) => ({
  color: t.color, label: t.label, width: LEGEND_WIDTH[t.id], kind: t.dots ? 'dots' : 'line' }));
const STUDY_TOTAL = 'Study area total';  // the API's whole-study-area row in grid.zones

const SUB_LEGEND = [
  { color: SUB_STYLE['sub-100'].fill, outline: SUB_STYLE['sub-100'].border, width: 15, label: 'In 100-year floodplain (high risk)' },
  { color: SUB_STYLE['sub-out'].fill, outline: SUB_STYLE['sub-out'].border, label: 'Outside 100-year floodplain', key: 'out' },
  { color: POWER.substation, label: 'Exposed substation yard outline (zoom 13+)', kind: 'dash' },
];
// Swatch matches the light 100-yr fill blended over the grayscale basemap's #f9fafb land color.
const FLOOD_LEGEND = [
  { color: '#a8c2da', outline: '#2f6ea8', kind: 'zone', label: HIGH_RISK_LABEL },
];

/** The page's one-line message, from the same grid summary as the stat cards (nothing while loading). */
function GridTakeaway({ grid }) {
  const z100 = grid?.zones.find((z) => z.zone === '100-yr');
  const total = grid?.zones.find((z) => z.zone === STUDY_TOTAL);
  if (!z100 || !total) return null;
  return <>{fmt.int(z100.substations)} of {fmt.int(total.substations)} substations and {fmt.num(z100.transmission_mi)} mi
    of high-voltage line sit in FEMA’s 100-year floodplain.</>;
}

/** The three headline numbers for the 100-year high-risk floodplain, with placeholders while loading. */
function GridStats({ grid, error }) {
  if (error) return <p className="error" role="alert">Couldn't load the grid summary.</p>;
  const z100 = grid ? grid.zones.find((z) => z.zone === '100-yr') : null;
  const total = grid ? grid.zones.find((z) => z.zone === STUDY_TOTAL) : null;
  const txShare = z100 && total && total.transmission_mi > 0
    ? (100 * z100.transmission_mi) / total.transmission_mi
    : null;
  // Screen readers skip the dashes; aria-busy says the numbers are still on their way.
  const placeholder = <span aria-hidden="true">—</span>;
  return (
    <div className="stats" aria-busy={!grid}>
      <Stat value={z100 && total ? `${fmt.int(z100.substations)} of ${fmt.int(total.substations)}` : placeholder}
            label="substations in 100-year floodplain" />
      <Stat value={z100 ? `${fmt.num(z100.transmission_mi)} mi` : placeholder}
            label="of 138 & 345 kV line in 100-year floodplain" />
      <Stat value={txShare != null ? fmt.pct(txShare) : placeholder}
            label="of study-area transmission miles in 100-year zone" />
    </div>
  );
}

export default function Utilities() {
  const [map, setMap] = useState(null);
  const [view, setView] = useState('flood');
  const [show, setShow] = useState({ lines: true, subs: true, flood: true });
  const [qcShow, setQcShow] = useState({ dangle: true, mismatch: true, unmapped: true });
  const [mode, setMode] = useState('exposed');
  const [terrain, setTerrain] = useState({ on: false, strength: 60 });  // QGIS hillshade, off: the grid carries this map
  const [zoomedOut, setZoomedOut] = useState(true);  // below the zoom where detail appears
  const { data: grid, error } = useApi('/stats/grid-flood');

  useEffect(() => { if (map) setHillshade(map, terrain); }, [map, terrain]);

  useEffect(() => {
    if (!map) return;
    const isQc = view === 'qc';
    setVisible(map, OVERLAYS.lines, isQc ? true : show.lines);
    setVisible(map, OVERLAYS.subs, isQc ? true : show.subs);
    setVisible(map, OVERLAYS.flood, isQc ? false : show.flood);
    Object.entries(QC_GROUPS).forEach(([k, ids]) => setVisible(map, ids, isQc && qcShow[k]));
    applyLineView(map, isQc ? 'all' : mode);
  }, [map, view, show, qcShow, mode]);
  useEffect(() => {  // track the zoom for the "zoom in" chip
    if (!map) return undefined;
    const onZoom = () => setZoomedOut(map.getZoom() < DETAIL_ZOOM);
    onZoom();
    map.on('zoom', onZoom);
    return () => map.off('zoom', onZoom);
  }, [map]);
  const toggle = (k) => (on) => setShow((s) => ({ ...s, [k]: on }));
  const toggleQc = (k) => (on) => setQcShow((s) => ({ ...s, [k]: on }));
  const flyToSub = (s) => {
    if (map && s.lon != null && s.lat != null) {
      map.flyTo({ center: [s.lon, s.lat], zoom: 15, duration: 700 });
    }
  };

  const z100 = grid ? grid.zones.find((z) => z.zone === '100-yr') : null;
  const summaryRows = grid
    ? grid.zones
        .filter((z) => z.zone === '100-yr' || z.zone === STUDY_TOTAL)
        .map((z) => ({ ...z, label: z.zone === '100-yr' ? '100-year (high risk)' : z.zone }))
    : [];

  return (
    <div className="map-page">
      <MapView setup={setup} onReady={setMap} label="Power grid and high-risk flood map" raster="mono"
               title={view === 'qc'
                 ? 'Power grid topology & OSM completeness QC'
                 : mode === 'exposed'
                   ? 'Power lines and substations in FEMA’s 100-year high-risk floodplain'
                   : 'Power lines and substations, with FEMA 100-year high-risk flood zones'}
               credits={mapCredits('FEMA NFHL', 'Overture Maps', 'Basemap rendered in QGIS', 'Hillshade: USGS 3DEP via QGIS')}>
        {map && view === 'flood' && zoomedOut && <div className="map-chip">Zoom in to see distribution/minor lines and exposed substation yards</div>}
      </MapView>
      <MapPanel
        title="Power Grid & Flood Risk"
        takeaway={grid && <GridTakeaway grid={grid} />}
        lede="OpenStreetMap power lines and substations checked against FEMA’s 100-year floodplain."
        credits="FEMA NFHL, Overture Maps buildings (ODbL). Basemap rendered in QGIS. Hillshade: USGS 3DEP via QGIS."
        how={view === 'qc' ? <>
          <p>The same kind of topology checks I ran on the streets, run on power lines (<code>etl/grid_qc.py</code>). A dangling end is a 138–345 kV or 34.5 kV line that stops farther than 2 m from any other line, 35 m from a substation yard, 100 m from a power plant and 15 m from the study-area edge. 138/345 kV transmission ends and 34.5 kV subtransmission ends are counted separately in <code>docs/grid-qc.md</code>.</p>
          <p>Voltage mismatches flag connected lines outside a substation yard that have no tagged voltage in common. Multi-circuit underbuild taps (such as a 138/34.5 kV line branching to 34.5 kV) are allowed. Substations with no mapped OSM lines within 35 m are listed separately as a completeness gap, since underground and local distribution feeders are rarely mapped in OSM.</p>
        </> : <>
          <p>Power lines and substations come from OpenStreetMap, which is volunteer-mapped public data rather than a utility's internal GIS. Lines are grouped by their highest tagged voltage (345 kV and 138 kV transmission, 34.5 kV subtransmission, distribution/minor lines, and untagged lines). Internal yard busbars, bays, and disused lines are left out.</p>
          <p>This map shows only FEMA's 100-year Special Flood Hazard Area (Zones A, AE, AH, and AO: a 1% annual chance, or about 26% over 30 years) and flags the Regulatory Floodway separately in popups and summaries. The 500-year and levee-protected zones are on the Flood Exposure page. Overhead river spans are clipped out over open water while underground cables are kept. Road access checks whether a substation can still reach the dry street network after removing non-bridge roads with more than 10 m inside the 100-year zone.</p>
          <p>OpenStreetMap transmission lines were checked against the federal HIFLD dataset: 98.9% of HIFLD transmission length lies within 60 m of an OSM line. Illinois, across the river, is not analyzed.</p>
          <p>Public data doesn't include raised equipment pads, site floodwalls, or feeder service boundaries, so treat these counts as a first-pass map of exposure. "Buildings within ½ mile" counts nearby structures, not actual customers served.</p>
        </>}
      >
        <Segmented label="Utilities view" variant="primary" options={PAGE_VIEWS} value={view} onChange={setView} />

        {view === 'flood' && <>
          <GridStats grid={grid} error={error} />

          <Segmented label="Line view" options={LINE_VIEWS} value={mode} onChange={setMode} />

          <div className="toggles toggles-tall">
            <Toggle checked={show.lines} onChange={toggle('lines')}>Power lines</Toggle>
            <Toggle checked={show.subs} onChange={toggle('subs')}>Substations</Toggle>
            <Toggle checked={show.flood} onChange={toggle('flood')}>High-risk flood zone (100-yr)</Toggle>
            <TerrainControl value={terrain} onChange={setTerrain} />
          </div>

          <Legend title="Power lines (OSM), by voltage" kind="line" items={LINE_LEGEND} />
          <Legend title="Substations" kind="square"
                  items={SUB_LEGEND.map((it) => (it.key === 'out' && mode === 'exposed' ? { ...it, faded: true } : it))} />
          <Legend title="FEMA high-risk flood zone" items={FLOOD_LEGEND}
                  note="St. Louis City and County only." />

          <MapbookPanel />

          {grid && (
            <Disclosure summary="Exposure & crew access table">
              <table className="data">
                {/* The summary above is the visible heading, so the caption is for screen readers only. */}
                <caption className="sr-only">Grid assets in FEMA’s 100-year floodplain vs. study area</caption>
                {/* Short headers so five columns fit the panel; the note below spells them out. */}
                <thead><tr>
                  <th>Area</th><th><abbr title="Substations">Subs.</abbr></th>
                  <th><abbr title="Transmission (138 and 345 kV) miles">Trans. mi</abbr></th>
                  <th>34.5 kV mi</th><th><abbr title="Other and untagged miles">Other mi</abbr></th>
                </tr></thead>
                <tbody>
                  {summaryRows.map((z) => (
                    <tr key={z.zone}>
                      <td>{z.label}</td><td>{fmt.int(z.substations)}</td><td>{fmt.num(z.transmission_mi)}</td>
                      <td>{fmt.num(z.subtransmission_mi)}</td><td>{fmt.num(z.other_mi)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {grid.floodway && (
                <p className="fine">
                  <strong>Regulatory Floodway:</strong> {fmt.int(grid.floodway.substations)} substations
                  and {fmt.num(grid.floodway.transmission_mi)} mi of 138/345 kV transmission line.
                </p>
              )}
              {grid.access_100yr && (
                <p className="fine">
                  <strong>100-yr road access:</strong> {fmt.int(grid.access_100yr.subs_100yr_severed)}
                  {z100 ? ` of ${fmt.int(z100.substations)}` : ''} flooded substations lose drivable road access,
                  along with {fmt.int(grid.access_100yr.subs_dry_isolated)} dry-land substations cut off by flooded approach roads.
                </p>
              )}
              <p className="fine">
                Subs. = substations; Trans. = 138 and 345 kV corridor miles; Other = distribution and untagged lines.
                Miles are over land; river spans (overhead) and substation busbars are excluded. Moderate-risk 500-year
                and levee flood zones are mapped on the Flood Exposure page, and full multi-zone substation totals are
                in the analysis report on GitHub.
              </p>
            </Disclosure>
          )}
          {grid && (
            <Disclosure summary="Top 5 flooded substations" count="click to zoom">
              <table className="data">
                <caption className="sr-only">100-year substations with the most buildings within ½ mile</caption>
                <thead><tr><th>Substation</th><th>Buildings within ½ mi</th></tr></thead>
                <tbody>
                  {grid.top_substations.map((s, i) => (
                    <tr key={i}>
                      <td>
                        {s.lon != null && s.lat != null ? (
                          <button type="button" className="link-btn" onClick={() => flyToSub(s)}
                                  title="Zoom to this substation on the map">
                            {subDisplayName(s)} ↗
                          </button>
                        ) : subDisplayName(s)}
                        {s.operator ? <span className="fine"> · {s.operator}</span> : null}
                        {s.is_floodway ? <span className="badge-warn">Floodway</span> : null}
                        {s.flood_access === 'in_100yr_severed' ? <span className="badge-warn">Access cut off</span> : null}
                      </td>
                      <td>{fmt.int(s.buildings_half_mi)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="fine">Ranked by buildings within ½ mile. Click a substation to zoom to its yard. Counts reflect nearby buildings, not customers served.</p>
            </Disclosure>
          )}
        </>}

        {view === 'qc' && <>
          <p className="hint">Click any marker for details on the topology issue or OSM completeness gap.</p>
          {error && <p className="error" role="alert">Couldn't load the grid QC summary.</p>}
          {!error && (
            <div className="stats" aria-busy={!grid}>
              <Stat value={grid?.qc ? fmt.int(grid.qc.subtx_dangles ?? grid.qc.dangles) : <span aria-hidden="true">—</span>}
                    label={grid?.qc ? `34.5 kV dangling ends (${fmt.int(grid.qc.tx_dangles ?? 0)} at 138/345 kV)` : 'dangling ends'} />
              <Stat value={grid?.qc ? fmt.int(grid.qc.voltage_mismatches) : <span aria-hidden="true">—</span>}
                    label="voltage mismatches outside yards" />
              <Stat value={grid?.qc ? fmt.int(grid.qc.unmapped_feeds) : <span aria-hidden="true">—</span>}
                    label="substations without mapped OSM lines" />
            </div>
          )}
          <p className="qc-pointer">
            Cross-checked with a QGIS model: all {GRID_QC_MATCHED.sql} SQL findings matched.{' '}
            <Link to="/methods#check">How I check data →</Link>
          </p>
          <div className="toggles toggles-tall">
            <Toggle checked={qcShow.dangle} onChange={toggleQc('dangle')}>Dangling ends</Toggle>
            <Toggle checked={qcShow.mismatch} onChange={toggleQc('mismatch')}>Voltage mismatches</Toggle>
            <Toggle checked={qcShow.unmapped} onChange={toggleQc('unmapped')}>Unmapped feeds</Toggle>
          </div>
          <Legend title="Power grid QC findings" kind="circle" items={[
            { color: GRID_QC.dangle, label: 'Dangling subtransmission end (topology)' },
            { color: GRID_QC.mismatch, label: 'Voltage mismatch outside substation (topology)', kind: 'ring' },
            { color: GRID_QC.unmapped, label: 'No mapped OSM lines within 35 m (completeness gap)' },
          ]} note="Substations without mapped lines are typically unmapped distribution or underground feeds in OSM." />
          <Legend title="Power lines (OSM), by voltage" kind="line" items={LINE_LEGEND} />
        </>}
      </MapPanel>
    </div>
  );
}
