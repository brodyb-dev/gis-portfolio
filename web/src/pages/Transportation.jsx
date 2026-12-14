import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import MapView, { clickPopup, setVisible } from '../components/MapView.jsx';
import { Disclosure, Legend, MapPanel, Segmented, Stat, Toggle } from '../components/Panel.jsx';
import { ISO, NO_DATA, QC, RAMP, TRANSIT, stepColor, stepLegend } from '../map/palette.js';
import { MEDIUM, mapCredits } from '../map/basemap.js';
import { tileSource } from '../config.js';
import { M_PER_MI, SQMI_PER_KM2, fmt, getJSON, useApi } from '../api.js';

// The representative weekday the GTFS trips and departures were counted on (feed service Nov 2-29, 2026).
const GTFS_SAMPLE_DAY = 'Wednesday, Nov 11, 2026';

// The page opens on walk access ('transit'). The other four modes sit behind "More analyses";
// each one's `label` becomes the panel title and `text` its one-line description.
// ?mode=iso (etc.) in the URL opens a mode directly.
const MODES = [
  { value: 'transit', label: 'Transit Walk Access' },
  { value: 'routes', label: 'Transit network', text: 'Metro routes by weekday trips' },
  { value: 'iso', label: 'Live isochrones', text: 'Click the map for a 5–15 min walk or drive area' },
  { value: 'network', label: 'Street network', text: 'Intersection density and dead ends' },
  { value: 'qc', label: 'Network QC', text: 'Topology errors in the street graph' },
];
const MORE_MODES = MODES.filter((m) => m.value !== 'transit');
const BLDG_ZOOM = 14;  // per-building walk dots (and their legend) appear from here
const LAYERS = {
  transit: ['transit-hex', 'transit-bldg'],
  routes: ['routes-bus-hit'],
  iso: ['iso-fill', 'iso-line', 'iso-start'],
  network: ['net-hex'],
  qc: ['qc-islands', 'qc-overlaps', 'qc-dead', 'qc-near', 'qc-cross-halo', 'qc-cross', 'qc-traps'],
};
const ALL = Object.values(LAYERS).flat();
const ROUTE_LAYERS = ['routes-bus-casing', 'routes-bus', 'routes-rail-casing', 'routes-rail', 'stops',
  'routes-bus-label', 'rail-stop-blocker'];
// Whether routes and stops start out shown in each mode. They are the subject of the transit modes
// but clash with the QC symbols, crowd the street-network hexes and hide the access colors.
const ROUTES_DEFAULT = { transit: false, routes: true, iso: true, network: false, qc: false };
const HEX_FADE_ZOOM = 14.5;  // hexes are fully faded out past this zoom

// Transit access shares, per hex.
const DIST = { q: { label: '¼ mile', adj: '¼-mile', short: '¼ mi', net: 'q_mile_net', eucl: 'q_mile_eucl' },
               h: { label: '½ mile', adj: '½-mile', short: '½ mi', net: 'h_mile_net', eucl: 'h_mile_eucl' } };
const SHARE_BREAKS = [0.1, 0.25, 0.5, 0.75, 0.9];
const GAP_BREAKS = [0.05, 0.1, 0.2, 0.3, 0.4];  // share difference, shown as percentage points
// Walk distance classes: 1/8, 1/4, 1/2, 1 and 2 miles (stored in meters).
const WALK_MILES = [0.125, 0.25, 0.5, 1, 2];
const WALK_BREAKS = WALK_MILES.map((mi) => mi * M_PER_MI);
const MILE_LABEL = { 0.125: '⅛ mi', 0.25: '¼ mi', 0.5: '½ mi', 1: '1 mi', 2: '2 mi' };
const num = (prop) => ['to-number', ['get', prop], 0];

// Hexes with only a few buildings swing between 0% and 100% on one building, so draw them faded.
const FEW_BUILDINGS = 5;
const FADED = 0.35;  // the site's "faded" opacity (legend swatches use the same value)
const fewOpacity = (full) => ['case', ['<', num('buildings'), FEW_BUILDINGS], ['*', full, FADED], full];
// Hexes hold one strong opacity until zoom 13.5, then fade out by HEX_FADE_ZOOM.
const HEX_OPACITY = ['interpolate', ['linear'], ['zoom'], 9, 0.85, 12, 0.85, 13.5, 0.85, HEX_FADE_ZOOM, 0];

const share = (prop) => ['/', num(prop), ['max', num('buildings'), 1]];

/**
 * Transit hex opacity. In the access views the lowest class (< 10%) is drawn faded so it recedes
 * and the well-served areas carry the message (CIEDE2000 vs land 10.3; vs the next class 14.6).
 */
function transitOpacity(measure, dist) {
  const d = DIST[dist];
  const full = measure === 'gap' ? 0.85
    : ['case', ['<', share(measure === 'net' ? d.net : d.eucl), SHARE_BREAKS[0]], 0.85 * FADED, 0.85];
  const o = fewOpacity(full);
  return ['interpolate', ['linear'], ['zoom'], 9, o, 12, o, 13.5, o, HEX_FADE_ZOOM, 0];
}
function transitColor(measure, dist) {
  const d = DIST[dist];
  let expr;
  if (measure === 'gap') {
    // No stop within the distance even in a straight line: nothing to overstate, so draw it gray.
    expr = ['case', ['==', num(d.eucl), 0], NO_DATA,
      stepColor(['-', share(d.eucl), share(d.net)], GAP_BREAKS, RAMP.plum)];
  } else {
    expr = stepColor(share(measure === 'net' ? d.net : d.eucl), SHARE_BREAKS, RAMP.teal);
  }
  return ['case', ['>', num('buildings'), 0], expr, 'rgba(0,0,0,0)'];
}
const pctFmt = (v) => `${Math.round(v * 100)}%`;
const ptsFmt = (v) => `${Math.round(v * 100)} pts`;

// Street network metrics, per hex.
const NET = {
  inter: { label: 'Intersections', title: 'Intersections per square mile', prop: 'intersections_per_km2',
           scale: 1 / SQMI_PER_KM2, breaks: [25, 50, 100, 150, 250], fmt: (v) => v },
  dead: { label: 'Dead ends', title: 'Dead-end share of street nodes', prop: 'dead_end_share',
          breaks: [0.05, 0.1, 0.2, 0.33, 0.5], fmt: pctFmt },
};
const netColor = (k) => ['case',
  k === 'dead' ? ['>', ['+', num('intersections'), num('dead_ends')], 0] : ['>', num('intersections'), 0],
  stepColor(['*', num(NET[k].prop), NET[k].scale || 1], NET[k].breaks, RAMP.slate), 'rgba(0,0,0,0)'];

// Bus route widths, scaled by weekday trips: under 40, 40-99 and 100+.
const TRIP_BREAKS = [40, 100];
const tripScale = ['step', ['to-number', ['coalesce', ['get', 'weekday_trips'], 50]], 0.8, 40, 1.0, 100, 1.6];
const busWidth = (z9, z12, z15) => ['interpolate', ['linear'], ['zoom'],
  9, ['*', z9, tripScale], 12, ['*', z12, tripScale], 15, ['*', z15, tripScale]];

/** Approximate headway, assuming an ~18-hour service day split over two directions. */
function headwayMinutes(trips) {
  if (!trips) return null;
  return Math.round((18 * 60) / (trips / 2));
}

const ISO_EMPTY = { type: 'FeatureCollection', features: [] };

function setup(map) {
  // This page only: one quiet gray-green for every park, so green parks don't compete with the GnBu ramp.
  if (map.getLayer('parks')) map.setPaintProperty('parks', 'fill-color', '#e3e6da');

  // Transit
  map.addSource('hex-transit', tileSource('analysis.hex_transit', {
    properties: ['buildings', 'q_mile_net', 'q_mile_eucl', 'h_mile_net', 'h_mile_eucl', 'median_net_m', 'median_detour_ratio'],
    maxzoom: 14 }));
  map.addSource('bldg-transit', tileSource('analysis.building_transit', { properties: ['net_m', 'eucl_m'], minzoom: 14 }));
  map.addSource('routes', tileSource('core.transit_routes', {
    properties: ['route_short_name', 'route_long_name', 'mode', 'weekday_trips',
                 'am_peak_headway_min', 'midday_headway_min', 'sat_midday_headway_min'], maxzoom: 14 }));
  map.addSource('stops', tileSource('core.transit_stops', { properties: ['stop_name', 'is_rail', 'weekday_departures', 'routes'], maxzoom: 14 }));
  map.addLayer({ id: 'transit-hex', type: 'fill', source: 'hex-transit', 'source-layer': 'analysis.hex_transit',
    maxzoom: HEX_FADE_ZOOM,
    paint: { 'fill-color': transitColor('net', 'q'), 'fill-opacity': transitOpacity('net', 'q') } }, 'roads-anchor');
  map.addLayer({ id: 'transit-bldg', type: 'circle', source: 'bldg-transit', 'source-layer': 'analysis.building_transit',
    minzoom: 14,
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 14, 2, 17, 5],
             'circle-color': stepColor(['get', 'net_m'], WALK_BREAKS, RAMP.walk),
             'circle-stroke-color': '#ffffff', 'circle-stroke-width': 0.5 } }, 'top-anchor');

  // Network metrics
  map.addSource('hex-network', tileSource('analysis.hex_network', {
    properties: ['intersections', 'dead_ends', 'intersections_per_km2', 'dead_end_share', 'street_km_per_km2'],
    maxzoom: 14 }));
  map.addLayer({ id: 'net-hex', type: 'fill', source: 'hex-network', 'source-layer': 'analysis.hex_network',
    layout: { visibility: 'none' },
    paint: { 'fill-color': netColor('inter'), 'fill-opacity': HEX_OPACITY } }, 'roads-anchor');

  // QC findings
  const qc = (id, layer, props, extra) => {
    map.addSource(id, tileSource(layer, { properties: props, maxzoom: 15 }));
    map.addLayer({ id, source: id, 'source-layer': layer, layout: { visibility: 'none' }, ...extra }, 'top-anchor');
  };
  qc('qc-islands', 'qc.net_islands', ['mode', 'edges', 'length_m'], { type: 'line',
    paint: { 'line-color': QC.island, 'line-width': 2.2, 'line-dasharray': [2, 1] } });
  qc('qc-overlaps', 'qc.net_overlaps', ['class_a', 'class_b', 'overlap_m'], { type: 'line',
    paint: { 'line-color': QC.overlap, 'line-width': 4, 'line-opacity': 0.8 } });
  qc('qc-dead', 'qc.net_dead_ends', ['road_class', 'name', 'near_miss_m', 'at_boundary'], { type: 'circle',
    minzoom: 12, filter: ['all', ['!', ['to-boolean', ['get', 'at_boundary']]], ['!', ['has', 'near_miss_m']]],
    paint: { 'circle-radius': 2.6, 'circle-color': QC.dead_end, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 0.8 } });
  // Near misses (likely missing connections) at every zoom, from the same tiles.
  map.addLayer({ id: 'qc-near', type: 'circle', source: 'qc-dead', 'source-layer': 'qc.net_dead_ends',
    layout: { visibility: 'none' },
    filter: ['all', ['!', ['to-boolean', ['get', 'at_boundary']]], ['has', 'near_miss_m']],
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 9, 2.5, 15, 5.5], 'circle-color': QC.near_miss,
             'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1 } }, 'top-anchor');
  qc('qc-cross', 'qc.net_unnoded_crossings', ['kind', 'class_a', 'class_b'], { type: 'circle',
    paint: { 'circle-radius': 6, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': QC.crossing,
             'circle-stroke-width': 2.5 } });
  map.addLayer({ id: 'qc-cross-halo', type: 'circle', source: 'qc-cross', 'source-layer': 'qc.net_unnoded_crossings',
    layout: { visibility: 'none' },
    paint: { 'circle-radius': 6, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#ffffff',
             'circle-stroke-width': 4.5 } }, 'qc-cross');
  qc('qc-traps', 'qc.net_oneway_traps', ['vertex_id'], { type: 'circle',
    paint: { 'circle-radius': 4, 'circle-color': QC.trap, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1 } });

  // Routes and stops sit on top. Each line is a cream casing under a darker core, so it stays
  // readable over any hex color. Bus lines get wider with more weekday trips.
  const bus = ['==', ['get', 'mode'], 'bus'];
  const rail = ['==', ['get', 'mode'], 'rail'];
  const lineLayout = { 'line-join': 'round', 'line-cap': 'round' };
  map.addLayer({ id: 'routes-bus-casing', type: 'line', source: 'routes', 'source-layer': 'core.transit_routes',
    filter: bus, layout: lineLayout,
    paint: { 'line-color': TRANSIT.casing, 'line-opacity': 0.9, 'line-width': busWidth(2.0, 3.4, 6) } }, 'top-anchor');
  map.addLayer({ id: 'routes-bus', type: 'line', source: 'routes', 'source-layer': 'core.transit_routes',
    filter: bus, layout: lineLayout,
    paint: { 'line-color': TRANSIT.bus, 'line-opacity': 0.9, 'line-width': busWidth(0.9, 1.5, 3) } }, 'top-anchor');
  map.addLayer({ id: 'routes-rail-casing', type: 'line', source: 'routes', 'source-layer': 'core.transit_routes',
    filter: rail, layout: lineLayout,
    paint: { 'line-color': TRANSIT.casing, 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 3.5, 15, 8] } }, 'top-anchor');
  map.addLayer({ id: 'routes-rail', type: 'line', source: 'routes', 'source-layer': 'core.transit_routes',
    filter: rail, layout: lineLayout,
    paint: { 'line-color': ['match', ['get', 'route_short_name'], 'MLR', TRANSIT.MLR, 'MLB', TRANSIT.MLB, TRANSIT.bus],
             'line-width': ['interpolate', ['linear'], ['zoom'], 9, 2, 15, 5] } }, 'top-anchor');
  // An invisible, wider copy of all transit routes so bus and MetroLink lines are easy to click (Transit network mode only).
  map.addLayer({ id: 'routes-bus-hit', type: 'line', source: 'routes', 'source-layer': 'core.transit_routes',
    layout: { visibility: 'none' },
    paint: { 'line-color': '#000000', 'line-opacity': 0, 'line-width': 12 } }, 'top-anchor');
  map.addLayer({ id: 'stops', type: 'circle', source: 'stops', 'source-layer': 'core.transit_stops', minzoom: 11,
    paint: { 'circle-radius': ['interpolate', ['linear'], num('weekday_departures'), 0, 1.8, 100, 3.5, 400, 7],
             'circle-color': ['case', ['to-boolean', ['get', 'is_rail']], '#ffffff', TRANSIT.stop],
             'circle-stroke-color': ['case', ['to-boolean', ['get', 'is_rail']], '#1d1d1d', TRANSIT.casing],
             'circle-stroke-width': ['case', ['to-boolean', ['get', 'is_rail']], 2, 0.8] } }, 'top-anchor');
  // Route numbers along the bus lines from zoom 13.
  map.addLayer({ id: 'routes-bus-label', type: 'symbol', source: 'routes', 'source-layer': 'core.transit_routes',
    minzoom: 13, filter: bus,
    layout: { 'symbol-placement': 'line', 'text-field': ['get', 'route_short_name'], 'text-font': MEDIUM,
              'text-size': 11, 'symbol-spacing': 400 },
    paint: { 'text-color': TRANSIT.bus, 'text-halo-color': TRANSIT.casing, 'text-halo-width': 1.5 } });
  // A "collision blocker": an invisible letter on each rail station. Circles don't take part in
  // label placement, but symbols do, so this keeps landmark labels from landing on a station.
  map.addLayer({ id: 'rail-stop-blocker', type: 'symbol', source: 'stops', 'source-layer': 'core.transit_stops',
    minzoom: 11, filter: ['to-boolean', ['get', 'is_rail']],
    layout: { 'text-field': 'O', 'text-font': MEDIUM, 'text-size': 16, 'text-allow-overlap': true },
    paint: { 'text-opacity': 0 } });

  // Isochrones (filled by the click tool)
  map.addSource('iso', { type: 'geojson', data: ISO_EMPTY });
  map.addSource('iso-start', { type: 'geojson', data: ISO_EMPTY });
  map.addLayer({ id: 'iso-fill', type: 'fill', source: 'iso', layout: { visibility: 'none' },
    paint: { 'fill-color': ['match', ['get', 'minutes'], 5, ISO[5], 10, ISO[10], ISO[15]], 'fill-opacity': 0.48 } }, 'roads-anchor');
  map.addLayer({ id: 'iso-line', type: 'line', source: 'iso', layout: { visibility: 'none' },
    paint: { 'line-color': ISO[5], 'line-width': 1.2 } }, 'top-anchor');
  map.addLayer({ id: 'iso-start', type: 'circle', source: 'iso-start', layout: { visibility: 'none' },
    paint: { 'circle-radius': 7, 'circle-color': '#ffffff', 'circle-stroke-color': ISO[5], 'circle-stroke-width': 3 } }, 'top-anchor');

  // Popups
  clickPopup(map, 'stops', (p) => `<strong>${p.stop_name}</strong><br>${fmt.int(p.weekday_departures)} weekday departures<br>Routes: ${p.routes || '—'}`);
  clickPopup(map, 'routes-bus-hit', routePopup, { unless: ['stops'] });
  clickPopup(map, 'transit-hex', (p) => p.buildings > 0 ? `
    <strong>${fmt.int(p.buildings)} buildings</strong><br>
    ¼ mi: ${pctFmt(p.q_mile_net / p.buildings)} walking vs. ${pctFmt(p.q_mile_eucl / p.buildings)} straight line<br>
    ½ mi: ${pctFmt(p.h_mile_net / p.buildings)} walking vs. ${pctFmt(p.h_mile_eucl / p.buildings)} straight line<br>
    Typical walk to a stop: ${fmt.dist(p.median_net_m)} (${fmt.num(p.median_detour_ratio, 2)}× straight line)` : 'No buildings',
    { unless: ['transit-bldg', 'stops'] });
  clickPopup(map, 'transit-bldg', (p) => `Walk to nearest stop: <strong>${fmt.dist(p.net_m)}</strong><br>Straight line: ${fmt.dist(p.eucl_m)}`,
    { unless: ['stops'] });
  // street km per km2 x 1.609 = street miles per square mile
  clickPopup(map, 'net-hex', (p) => {
    const shareTxt = p.dead_end_share != null ? ` (${pctFmt(p.dead_end_share)} dead-end share)` : '';
    return `<strong>${fmt.int(p.intersections)} intersections</strong>, ${fmt.int(p.dead_ends)} dead ends${shareTxt}<br>${fmt.int(p.intersections_per_km2 / SQMI_PER_KM2)} intersections per sq mi · ${fmt.num(p.street_km_per_km2 * 1.609344)} street mi per sq mi`;
  }, { unless: ['stops'] });
  const deadPopup = (p) => `<strong>Dead end</strong> on ${p.name || p.road_class}<br>${p.near_miss_m != null ? `Near miss: ${fmt.dist(p.near_miss_m)} from another street (likely a missing connection)` : 'No other street within 10 ft'}`;
  clickPopup(map, 'qc-dead', deadPopup, { unless: ['stops'] });
  clickPopup(map, 'qc-near', deadPopup, { unless: ['stops'] });
  clickPopup(map, 'qc-cross', (p) => `<strong>Crossing with no shared node</strong><br>${p.kind}: ${p.class_a} × ${p.class_b}`,
    { unless: ['stops'] });
  clickPopup(map, 'qc-overlaps', (p) => `<strong>Duplicated way</strong><br>${p.class_a} / ${p.class_b}, ${fmt.ft(p.overlap_m)} overlap`,
    { unless: ['qc-dead', 'qc-near', 'qc-cross', 'qc-traps', 'stops'] });
  clickPopup(map, 'qc-islands', (p) => `<strong>${p.mode} island</strong><br>${fmt.int(p.edges)} edges, ${fmt.mi(p.length_m, 2)}, not joined to the main network`,
    { unless: ['qc-dead', 'qc-near', 'qc-cross', 'qc-traps', 'qc-overlaps', 'stops'] });
  clickPopup(map, 'qc-traps', () => '<strong>One-way trap</strong><br>Reachable by car but no legal way back out (or the reverse)',
    { unless: ['stops'] });
}

function routePopup(p) {
  const isRail = p.mode === 'rail';
  const name = isRail
    ? (p.route_long_name || (p.route_short_name === 'MLR' ? 'MetroLink Red Line' : p.route_short_name === 'MLB' ? 'MetroLink Blue Line' : p.route_short_name))
    : [p.route_short_name, p.route_long_name].filter(Boolean).join(' ');
  const trips = Number(p.weekday_trips);
  const am = Number(p.am_peak_headway_min);
  const mid = Number(p.midday_headway_min);
  const sat = Number(p.sat_midday_headway_min);
  const parts = [];
  if (am > 0) parts.push(`AM peak: every ${am} min`);
  if (mid > 0) parts.push(`Midday: every ${mid} min`);
  if (sat > 0) parts.push(`Sat: every ${sat} min`);
  const fallback = headwayMinutes(trips);
  const vehicle = isRail ? 'train' : 'bus';
  const freq = parts.length
    ? parts.join(' · ')
    : (fallback ? `Roughly a ${vehicle} every ${fallback} min each way` : 'Schedule headway not available');
  const tripLine = trips > 0 ? `${fmt.int(trips)} weekday trips<br>` : '';
  return `<strong>${name || 'Transit route'}</strong><br>${tripLine}${freq}`;
}

/** The chip at the top of the map that says what it shows. */
function mapTitle({ mode, measure, dist, travel, netMetric }) {
  const d = DIST[dist];
  if (mode === 'transit') {
    if (measure === 'net') return `Share of buildings within a ${d.adj} walk of a weekday stop`;
    if (measure === 'eucl') return `Share of buildings within ${d.label} of a stop, straight line`;
    return `How far a straight-line ${d.adj} buffer overstates walk access (percentage points)`;
  }
  if (mode === 'routes') return 'Metro bus and MetroLink routes, by weekday trips';
  if (mode === 'iso') return `How far you can ${travel} in 5, 10 and 15 minutes`;
  if (mode === 'network') return NET[netMetric].title;
  return 'Street network QC findings';
}

/** Show the API's 1/4 and 1/2 as the single characters used everywhere else on the site. */
const niceFraction = (label) => label.replace('1/4', '¼').replace('1/2', '½');

export default function Transportation() {
  const [searchParams, setSearchParams] = useSearchParams();
  const paramMode = searchParams.get('mode');
  const initialMode = MODES.some((m) => m.value === paramMode) ? paramMode : 'transit';
  const [map, setMap] = useState(null);
  const [mode, setMode] = useState(initialMode);

  useEffect(() => {
    setMode(MODES.some((m) => m.value === paramMode) ? paramMode : 'transit');
  }, [paramMode]);
  const [measure, setMeasure] = useState('net');
  const [dist, setDist] = useState('q');
  const [netMetric, setNetMetric] = useState('inter');
  const [travel, setTravel] = useState('walk');
  const [iso, setIso] = useState({ status: 'idle' });
  const [routesOn, setRoutesOn] = useState(ROUTES_DEFAULT);
  const [zoomedIn, setZoomedIn] = useState(false);  // past the zoom where hexes fade out
  const [bldgZoom, setBldgZoom] = useState(false);  // at or past BLDG_ZOOM
  const titleRef = useRef(null);
  const focusTitle = useRef(false);  // set by the back button: focus the h1 after the next render
  const access = useApi('/stats/transit-access').data;
  const network = useApi('/stats/network').data;
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const travelRef = useRef(travel);
  travelRef.current = travel;
  const lastClick = useRef(null);

  // Routes are the subject of Transit network mode, so they're always on there.
  const showRoutes = mode === 'routes' || routesOn[mode];
  const setShowRoutes = (on) => setRoutesOn((s) => ({ ...s, [mode]: on }));

  useEffect(() => {
    if (!map) return;
    setVisible(map, ALL, false);
    setVisible(map, LAYERS[mode], true);
    // In Transit network mode, show stops one zoom level earlier.
    if (map.getLayer('stops')) map.setLayerZoomRange('stops', mode === 'routes' ? 10 : 11, 24);
  }, [map, mode]);
  useEffect(() => {
    if (!map) return;
    map.setPaintProperty('transit-hex', 'fill-color', transitColor(measure, dist));
    map.setPaintProperty('transit-hex', 'fill-opacity', transitOpacity(measure, dist));
  }, [map, measure, dist]);
  useEffect(() => { if (map) map.setPaintProperty('net-hex', 'fill-color', netColor(netMetric)); }, [map, netMetric]);
  useEffect(() => { if (map) setVisible(map, ROUTE_LAYERS, showRoutes); }, [map, showRoutes]);

  useEffect(() => {  // track whether the hexes have faded out, for the "zoom out" chip
    if (!map) return undefined;
    const onZoom = () => {
      const z = map.getZoom();
      setZoomedIn(z > HEX_FADE_ZOOM);  // React skips the re-render when a value didn't change
      setBldgZoom(z >= BLDG_ZOOM);
    };
    onZoom();
    map.on('zoom', onZoom);
    return () => map.off('zoom', onZoom);
  }, [map]);

  async function runIso(lngLat, how) {
    lastClick.current = lngLat;
    setIso({ status: 'loading', mode: how });
    try {
      const d = await getJSON('/isochrone', { lon: lngLat.lng.toFixed(6), lat: lngLat.lat.toFixed(6), mode: how, minutes: '5,10,15' });
      map.getSource('iso').setData(d);
      map.getSource('iso-start').setData({ type: 'Feature', geometry: d.start, properties: {} });
      const outer = d.features[0]?.geometry;  // largest band first
      if (outer) {
        const pts = (outer.type === 'Polygon' ? [outer.coordinates] : outer.coordinates).flat(2);
        const b = [Infinity, Infinity, -Infinity, -Infinity];
        for (const [x, y] of pts) {
          b[0] = Math.min(b[0], x); b[1] = Math.min(b[1], y);
          b[2] = Math.max(b[2], x); b[3] = Math.max(b[3], y);
        }
        map.fitBounds([[b[0], b[1]], [b[2], b[3]]],
                      { padding: 60, maxZoom: 15, duration: 600 });
      }
      setIso({ status: 'done', mode: how, data: d });
    } catch (e) {
      // The API answers a bad spot (outside the counties, too far from a street) with a 400 and a
      // plain-English `detail`, which getJSON passes on as the message. A TypeError means no answer at all.
      const message = e instanceof TypeError
        ? "Couldn't reach the isochrone service. Is the API running?"
        : e.message;
      map.getSource('iso')?.setData(ISO_EMPTY);
      map.getSource('iso-start')?.setData(ISO_EMPTY);
      setIso({ status: 'error', mode: how, error: message });
    }
  }

  useEffect(() => {
    if (!map) return undefined;
    const onClick = (e) => { if (modeRef.current === 'iso') runIso(e.lngLat, travelRef.current); };
    map.on('click', onClick);
    return () => map.off('click', onClick);
  }, [map]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {  // re-run for the new travel mode on the same point
    if (map && lastClick.current && mode === 'iso') runIso(lastClick.current, travel);
  }, [travel]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (map) map.getCanvas().style.cursor = mode === 'iso' ? 'crosshair' : '';
  }, [map, mode]);

  /** Switch mode and keep ?mode= in the URL in step, so each view can be linked and Back works. */
  function chooseMode(value) {
    setMode(value);
    setSearchParams(value === 'transit' ? {} : { mode: value });
  }
  function backToWalk() {
    focusTitle.current = true;
    chooseMode('transit');
  }
  useEffect(() => {  // after "← Walk access", put keyboard focus on the new h1
    if (focusTitle.current && mode === 'transit') {
      focusTitle.current = false;
      titleRef.current?.focus();
    }
  }, [mode]);

  const d = DIST[dist];
  const current = MODES.find((m) => m.value === mode);
  const isWalk = mode === 'transit';
  return (
    <div className="map-page">
      <MapView setup={setup} onReady={setMap} label="Transit access map"
               title={mapTitle({ mode, measure, dist, travel, netMetric })}
               credits={mapCredits('Overture Maps', 'Metro Transit GTFS')}>
        {mode === 'iso' && iso.status === 'idle' && <div className="map-chip map-chip-action">Click the map to see how far you can walk or drive in 5, 10 and 15 minutes</div>}
        {iso.status === 'loading' && mode === 'iso' && (
          <div className="map-chip"><span className="spinner" aria-hidden="true" />
            Computing {iso.mode === 'drive' ? 'drive (a couple of seconds)' : 'walk'}…</div>
        )}
        {mode === 'network' && zoomedIn && <div className="map-chip">Zoom out to see the hexagons</div>}
      </MapView>
      <MapPanel
        title={current.label}
        titleRef={titleRef}
        top={!isWalk && (
          <p className="back-row">
            <button type="button" className="link-btn" onClick={backToWalk}>← Walk access</button>
          </p>
        )}
        takeaway={isWalk && access && <AccessTakeaway access={access} />}
        lede={isWalk ? 'Walking distance to Metro stops measured on real streets, not straight-line circles.' : current.text}
        credits="Metro St. Louis GTFS (weekday service), Overture Maps buildings (ODbL)."
        how={<HowTransport mode={mode} />}
      >

        {mode === 'transit' && <>
          <Segmented label="Distance" value={dist} onChange={setDist}
                     options={[{ value: 'q', label: '¼ mile' }, { value: 'h', label: '½ mile' }]} />
          <Segmented label="Measure" value={measure} onChange={setMeasure}
                     options={[{ value: 'net', label: 'Network walk' }, { value: 'eucl', label: 'Straight line' },
                               { value: 'gap', label: 'Difference' }]} />
          {measure === 'gap'
            ? <Legend title={`How much a ${d.adj} straight-line buffer overstates walk access (percentage points)`}
                      columns={2}
                      items={[...stepLegend(GAP_BREAKS, RAMP.plum, ptsFmt),
                              { color: NO_DATA, label: `No stop within ${d.short} either way` }]}
                      note={`Faded hexes have fewer than ${FEW_BUILDINGS} buildings.`} />
            : <Legend title={`Share of buildings within ${d.label} of a stop (${measure === 'net' ? 'walking the network' : 'straight line'})`}
                      columns={2}
                      items={stepLegend(SHARE_BREAKS, RAMP.teal, pctFmt).map((it, i) => (i === 0 ? { ...it, faded: true } : it))}
                      note={`Other faded hexes have fewer than ${FEW_BUILDINGS} buildings.`} />}
          {/* The building dots only draw from BLDG_ZOOM, so their legend only shows from there too. */}
          {bldgZoom
            ? <Legend title="Each building's walk to the nearest stop" kind="circle" columns={2}
                      items={stepLegend(WALK_MILES, RAMP.walk, (v) => MILE_LABEL[v])} />
            : <p className="fine">Zoom in to see each building's walk distance.</p>}
          {access && <AccessTable access={access} />}
        </>}

        {mode === 'routes' && <>
          {access?.frequent_routes != null && (
            <p>Only <strong>{access.frequent_routes} of {access.total_routes}</strong> Metro routes run every 15 minutes or better at AM peak.</p>
          )}
          <p className="hint">Click any bus route or MetroLink line for its weekday trips and scheduled headways. Bus route numbers appear from zoom 13.</p>
        </>}

        {mode === 'iso' && <>
          <Segmented label="Travel mode" value={travel} onChange={setTravel}
                     options={[{ value: 'walk', label: 'Walk' }, { value: 'drive', label: 'Drive' }]} />
          <p className="hint">Click anywhere in St. Louis City or County. The start snaps to the nearest street.</p>
          <div className="jumps">
            <span>Try an example:</span>
            <button type="button" className="jump-btn"
                    onClick={() => map && runIso({ lng: -90.261, lat: 38.644 }, travel)}>
              Central West End
            </button>
            <button type="button" className="jump-btn"
                    onClick={() => map && runIso({ lng: -90.1925, lat: 38.631 }, travel)}>
              Downtown
            </button>
          </div>
          <Legend title={`${travel === 'walk' ? 'Walking' : 'Driving'} time from the start`}
                  items={[
                    ...[5, 10, 15].map((m) => ({ color: ISO[m], label: `${m} minutes` })),
                    { color: '#ffffff', outline: ISO[5], label: 'Snapped start point', kind: 'ring' },
                  ]} />
          {iso.status === 'error' && <p className="notice" role="status">{iso.error}</p>}
          {iso.status === 'done' && (
            <div className="stats">
              {[...iso.data.features].reverse().map((f) => {
                const { minutes, area_km2, buildings, transit_stops } = f.properties;
                const reach = buildings != null
                  ? ` · ${fmt.int(buildings)} bldgs · ${fmt.int(transit_stops)} stops`
                  : '';
                return (
                  <Stat key={minutes} value={isoArea(area_km2)}
                        label={`within ${minutes} min${reach}`} />
                );
              })}
              <p className="fine">Computed in {iso.data.elapsed_ms} ms{iso.data.cached ? ' (cached)' : ''}; start snapped {fmt.dist(iso.data.snap_distance_m)} to the nearest street.</p>
            </div>
          )}
        </>}

        {mode === 'network' && <>
          <Segmented label="Metric" value={netMetric} onChange={setNetMetric}
                     options={Object.entries(NET).map(([value, x]) => ({ value, label: x.label }))} />
          <Legend title={NET[netMetric].title} columns={2}
                  items={stepLegend(NET[netMetric].breaks, RAMP.slate, NET[netMetric].fmt)}
                  note="Hexagons about ⅓ mile across. Streets exclude driveways, parking aisles and alleys." />
          {network && <div className="stats">
            <Stat value={fmt.int(network.metrics.intersections)} label="intersections" />
            <Stat value={fmt.int(network.metrics.intersections_per_km2 / SQMI_PER_KM2)} label="per sq mi" />
            <Stat value={fmt.pct(network.metrics.dead_end_share_pct)} label="dead-end share" />
          </div>}
        </>}

        {mode === 'qc' && <>
          <Legend title="Network QC findings" kind="circle" items={[
            { color: QC.near_miss, label: 'Near miss: dead end within 10 ft of another street' },
            { color: QC.dead_end, label: 'Other dead end (zoom 12+)' },
            { color: QC.crossing, label: 'Crossing with no shared node', kind: 'ring' },
            { color: QC.trap, label: 'One-way trap' },
            { color: QC.overlap, label: 'Duplicated way', kind: 'line' },
            { color: QC.island, label: 'Island (not joined to main network)', kind: 'dash' },
          ]} />
          {network && <div className="stats">
            <Stat value={fmt.int(network.qc.near_misses)} label="near misses" />
            <Stat value={fmt.int(network.qc.unnoded_crossings)} label="unnoded crossings" />
            <Stat value={fmt.int(network.qc.overlaps)} label="duplicated ways" />
            <Stat value={fmt.int(network.qc.oneway_traps)} label="one-way traps" />
            {network.qc.islands?.drive && <Stat value={fmt.int(network.qc.islands.drive.count)} label="drive islands" />}
            {network.qc.islands?.walk && <Stat value={fmt.int(network.qc.islands.walk.count)} label="walk islands" />}
          </div>}
        </>}

        {mode !== 'routes' && (
          <Toggle checked={showRoutes} onChange={setShowRoutes}>Show transit routes and stops</Toggle>
        )}
        {showRoutes && <TransitLegend />}

        {isWalk && (
          <Disclosure className="more-analyses" summary="More analyses" count={MORE_MODES.length}>
            <ul className="more-list">
              {MORE_MODES.map((m) => (
                <li key={m.value}>
                  <button type="button" onClick={() => chooseMode(m.value)}>
                    <strong>{m.label}</strong>
                    <span>{m.text}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Disclosure>
        )}
      </MapPanel>
    </div>
  );
}

/** Isochrone area, with tiny areas shown as "< 0.01 sq mi" instead of 0.00. */
function isoArea(km2) {
  return km2 * SQMI_PER_KM2 < 0.005 ? '< 0.01 sq mi' : fmt.sqmi(km2);
}

function TransitLegend() {
  return <>
    <Legend title="Bus route, weekday trips" kind="line" items={[
      { color: TRANSIT.bus, width: 2, label: `Under ${TRIP_BREAKS[0]}` },
      { color: TRANSIT.bus, width: 3, label: `${TRIP_BREAKS[0]}–${TRIP_BREAKS[1] - 1}` },
      { color: TRANSIT.bus, width: 5, label: `${TRIP_BREAKS[1]}+` },
    ]} />
    <Legend title="MetroLink and stops" kind="line" items={[
      { color: TRANSIT.MLR, width: 4, label: 'MetroLink Red Line' },
      { color: TRANSIT.MLB, width: 4, label: 'MetroLink Blue Line' },
      { color: '#ffffff', outline: '#1d1d1d', label: 'MetroLink station', kind: 'ring' },
      { color: TRANSIT.stop, label: 'Bus stop (size = weekday departures)', kind: 'circle' },
    ]} />
  </>;
}

function AccessTable({ access }) {
  return (
    <table className="data">
      <caption>Buildings within walking distance of a stop</caption>
      <thead><tr><th>Distance</th><th>Straight line</th><th>Network walk</th><th>Unreachable in buffer</th></tr></thead>
      <tbody>
        {access.distances.map((r) => (
          <tr key={r.label}>
            <td>{niceFraction(r.label)}</td>
            <td>{fmt.pct(r.straight_line.pct)}</td>
            <td>{fmt.pct(r.network.pct)}</td>
            {/* Share of buffer-counted buildings that can't actually walk there, then the gap in percentage points. */}
            <td><strong>{fmt.pct(r.pct_overstated, 0)}</strong> ({fmt.num(r.straight_line.pct - r.network.pct)} pts)</td>
          </tr>
        ))}
      </tbody>
      {/* One sentence here; the full explanation is on the Methods page under "Transit walk access". */}
      <tfoot><tr><td colSpan={4}>
        The typical walk to a stop is <strong>{fmt.num(access.median_detour_ratio, 1)}×</strong> the
        straight-line distance (<Link to="/methods#transit-access">how this is measured</Link>).
      </td></tr></tfoot>
    </table>
  );
}

/** The page's one-line message: the 1/4-mile walk share vs. the straight-line share, from the API. */
function AccessTakeaway({ access }) {
  const q = access?.distances.find((r) => r.label.startsWith('1/4'));
  if (!q) return null;
  return <>Only {fmt.pct(q.network.pct, 0)} of buildings are a ¼-mile walk from a stop,
    vs {fmt.pct(q.straight_line.pct, 0)} by straight-line distance.</>;
}

function HowTransport({ mode }) {
  if (mode === 'routes') return <>
    <p>Routes, stops, and trip counts come from Metro's GTFS feed. Each bus line is drawn wider the more trips it runs on a representative weekday ({GTFS_SAMPLE_DAY}), counting both directions, and stops are scaled by their departures that day.</p>
    <p>Route popups show actual median scheduled headways computed per direction from GTFS <code>stop_times.txt</code> for weekday AM peak (7–9 AM), weekday midday (11 AM–2 PM), and Saturday midday.</p>
  </>;
  if (mode === 'iso') return <>
    <p>The routable network is built in PostGIS from OpenStreetMap ways, split only at shared nodes so overpasses never connect to streets below. Walking uses 3 mph on any walkable way; driving uses posted speed limits (or road-class defaults where untagged) and one-way rules, with free-flow travel times and no traffic or turn delays.</p>
    <p>Each click runs <code>pgr_dijkstraCost</code> from the nearest connected street vertex and wraps the reached nodes in a slightly smoothed concave hull for each time band.</p>
  </>;
  if (mode === 'network') return <p>Intersections are street nodes where three or more streets meet; dead ends have one. Both are summarized per hexagon (about ⅓ mile across) from the routable street network, excluding private driveways, parking aisles, and alleys.</p>;
  if (mode === 'qc') return <p>These checks flag common street-network errors before relying on the graph for routing. Dead ends within 3 m (about 10 ft) of another street mark likely undershoots. Same-layer crossings with no shared node point to a missing intersection or a missing bridge/tunnel tag. Islands are disconnected segments, and one-way traps are nodes a car can enter but can't legally leave. Dead ends created by the study-area clip are hidden.</p>;
  return <>
    <p>Each building footprint snaps to the nearest walkable street. A single multi-source Dijkstra run from every weekday transit stop computes the real walking distance to each building, which is then compared with a standard straight-line buffer.</p>
    <p>Straight-line circles ignore rivers, rail yards, interstate highways, and cul-de-sac subdivisions. Nearly a third of the buildings inside a ¼-mile straight-line buffer can't actually walk to that stop in ¼ mile.</p>
  </>;
}
