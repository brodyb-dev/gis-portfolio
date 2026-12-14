// The FEMA flood zone layers shared by the Flood Exposure and Utilities pages, so both maps
// draw the zones, the levee hatch and the river water the same way.
import { clickPopup } from '../components/MapView.jsx';
import { FLOOD, FLOOD_DARK } from './palette.js';
import { WATER_FILTER } from './basemap.js';
import { tileSource } from '../config.js';

export const ZONES = ['100-yr', '500-yr', 'levee'];
export const ZONE_LABEL = { '100-yr': '100-year floodplain (1% annual chance)', '500-yr': '500-year floodplain (0.2%)',
                            levee: 'Reduced risk behind a levee' };

/** A MapLibre `match` on flood_class: one color per zone, gray for anything else. */
export const byClass = (colors, other = '#999999') => ['match', ['get', 'flood_class'],
  '100-yr', colors['100-yr'], '500-yr', colors['500-yr'], 'levee', colors.levee, other];
export const isClass = (k) => ['==', ['get', 'flood_class'], k];

/** Legend rows for the three zones (use with <Legend title="FEMA flood zone" />). */
export const ZONE_LEGEND = [
  { color: FLOOD['100-yr'], label: ZONE_LABEL['100-yr'] },
  { color: FLOOD['500-yr'], label: ZONE_LABEL['500-yr'] },
  { color: FLOOD.leveeHatch, outline: FLOOD.levee, label: ZONE_LABEL.levee, kind: 'hatch' },
];

/**
 * A small diagonal-hatch image for the levee zone, drawn on a canvas and added to the map as a
 * fill pattern. Drawn at 2x (16 px for an 8 px tile) and registered with pixelRatio 2, so it stays crisp.
 */
function addHatch(map, id, color) {
  const size = 16;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  ctx.strokeStyle = color;
  ctx.globalAlpha = 0.55;
  ctx.lineWidth = 1.5;
  // One diagonal plus the two corner pieces, so the tiles join into continuous lines.
  for (const [x0, y0, x1, y1] of [[0, size, size, 0], [-size / 2, size / 2, size / 2, -size / 2],
                                  [size / 2, size * 1.5, size * 1.5, size / 2]]) {
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  }
  if (!map.hasImage(id)) map.addImage(id, ctx.getImageData(0, 0, size, size), { pixelRatio: 2 });
}

/**
 * Add the zone fills, outlines and levee hatch below the roads, then the river water on top of
 * them (the rivers are inside the 100-year zone but shouldn't read as floodplain). A click on a
 * zone opens a zone popup unless one of the `popupUnless` layers is also under the click.
 * `waterColor` should match the basemap water, so a river keeps one color across the study edge.
 */
export function addFloodZones(map, { popupUnless = [], waterColor = '#c4d7e5' } = {}) {
  addHatch(map, 'levee-hatch', FLOOD.leveeHatch);
  map.addSource('zones', tileSource('core.flood_z', { maxzoom: 15 }));

  map.addLayer({ id: 'zones-fill', type: 'fill', source: 'zones', 'source-layer': 'core.flood_z',
    filter: ['!=', ['get', 'flood_class'], 'levee'],
    paint: { 'fill-color': byClass(FLOOD), 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 9, 0.72, 15, 0.52] } }, 'roads-anchor');
  // Levee zone: a soft lavender fill so it reads as an area, with a fine hatch on top.
  map.addLayer({ id: 'zones-levee-fill', type: 'fill', source: 'zones', 'source-layer': 'core.flood_z',
    filter: isClass('levee'),
    paint: { 'fill-color': FLOOD.levee, 'fill-opacity': ['interpolate', ['linear'], ['zoom'], 9, 0.7, 15, 0.45] } }, 'roads-anchor');
  map.addLayer({ id: 'zones-levee', type: 'fill', source: 'zones', 'source-layer': 'core.flood_z',
    filter: isClass('levee'),
    paint: { 'fill-pattern': 'levee-hatch' } }, 'roads-anchor');
  map.addLayer({ id: 'zones-500-line', type: 'line', source: 'zones', 'source-layer': 'core.flood_z', minzoom: 10,
    filter: isClass('500-yr'),
    paint: { 'line-color': FLOOD_DARK['500-yr'], 'line-width': 0.65, 'line-opacity': 0.7 } }, 'roads-anchor');
  map.addLayer({ id: 'zones-line', type: 'line', source: 'zones', 'source-layer': 'core.flood_z', minzoom: 12,
    filter: ['!=', ['get', 'flood_class'], '500-yr'],
    paint: { 'line-color': byClass(FLOOD_DARK), 'line-width': 0.6, 'line-opacity': 0.6 } }, 'roads-anchor');
  // 'water' is the basemap's own source (basemap.hydro_context), reused here in a paler tint so
  // open river channels stay clearly distinct from the blue 100-year floodplain at high zooms.
  map.addLayer({ id: 'flood-water', type: 'fill', source: 'water', 'source-layer': 'basemap.hydro_context',
    filter: WATER_FILTER,
    paint: { 'fill-color': waterColor } }, 'roads-anchor');

  const zonePopup = (p) => `<strong>${ZONE_LABEL[p.flood_class]}</strong><br>FEMA zone ${p.fld_zone}${p.zone_subty ? ` · ${p.zone_subty.toLowerCase()}` : ''}`;
  const unless = ['flood-water', ...popupUnless];
  clickPopup(map, 'zones-fill', zonePopup, { unless });
  clickPopup(map, 'zones-levee', zonePopup, { unless });
}
