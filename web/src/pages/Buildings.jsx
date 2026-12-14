import { useEffect, useState } from 'react';
import MapView, { clickPopup } from '../components/MapView.jsx';
import { Legend, MapPanel, Segmented, Stat } from '../components/Panel.jsx';
import { BASE, RAMP, stepColor, stepLegend } from '../map/palette.js';
import { mapCredits } from '../map/basemap.js';
import { tileSource } from '../config.js';
import { FT_PER_M, SQMI_PER_KM2, fmt, useApi } from '../api.js';

// One set of height classes (feet) for both the hex map and the footprints, so a color means the
// same height at every zoom. Roughly: 1 story, 1-1.5, 2, 2-3, 3-5 and taller.
// Chosen from the data: half of footprints are under 15 ft and the median hex 90th percentile is ~20 ft.
const HEIGHT_BREAKS = [15, 18, 22, 30, 60];
const ftFmt = (v) => `${v} ft`;

const METRICS = {
  density: {
    label: 'Count', title: 'Buildings per square mile', prop: 'bldg_per_km2', scale: 1 / SQMI_PER_KM2,
    breaks: [125, 400, 800, 1500, 2500], fmt: (v) => v.toLocaleString('en-US'),
  },
  coverage: {
    label: 'Area', title: 'Footprint coverage (% of hex)', prop: 'coverage_pct',
    breaks: [2, 5, 10, 15, 20], fmt: (v) => `${v}%`,
  },
  height: {
    label: 'Height', title: 'Tall buildings (90th-percentile height)', prop: 'p90_height_m', scale: FT_PER_M,
    breaks: HEIGHT_BREAKS, fmt: ftFmt, minCount: 10,
  },
};
const HEX_NOTE = 'Hexagons are 500 m (about ⅓ mile) across, ~54 acres each; visible at zoom 9–14.';
const HEX_HEIGHT_NOTE = 'Hexagons are 500 m (about ⅓ mile) across; hexes with fewer than 10 buildings or no height data are left blank.';
const HEX_FADE = ['interpolate', ['linear'], ['zoom'], 13, 0.85, 14.5, 0];

// The API returns Census names ("St. Louis city"); the site capitalizes City like a proper name.
const areaName = (name) => name.replace(/ city$/, ' City');
const formatClass = (cls) => {
  if (!cls) return 'Building';
  const clean = String(cls).replace(/_/g, ' ');
  return clean.charAt(0).toUpperCase() + clean.slice(1);
};

function hexColor(m) {
  const value = ['*', ['to-number', ['get', m.prop], 0], m.scale || 1];
  const color = stepColor(value, m.breaks, RAMP.brick);
  const hasValue = m.prop === 'p90_height_m' ? ['has', m.prop] : true;
  const enough = ['all', ['>=', ['get', 'bldg_count'], m.minCount || 1], hasValue];
  return ['case', enough, color, 'rgba(0,0,0,0)'];
}

function setup(map) {
  map.addSource('hex', tileSource('analysis.hex_buildings', {
    properties: ['bldg_count', 'bldg_per_km2', 'coverage_pct', 'median_height_m', 'p90_height_m'],
    maxzoom: 14,
  }));
  map.addSource('bldg', tileSource('core.buildings', { properties: ['height_m', 'bldg_class'], minzoom: 13 }));
  map.addLayer({
    id: 'hex-fill', type: 'fill', source: 'hex', 'source-layer': 'analysis.hex_buildings',
    maxzoom: 14.5,
    filter: ['>', ['get', 'bldg_count'], 0],
    paint: { 'fill-color': hexColor(METRICS.density), 'fill-opacity': HEX_FADE },
  }, 'roads-anchor');
  map.addLayer({
    id: 'hex-line', type: 'line', source: 'hex', 'source-layer': 'analysis.hex_buildings',
    minzoom: 11, maxzoom: 14.5,
    filter: ['>', ['get', 'bldg_count'], 0],
    paint: { 'line-color': '#8c6d4f', 'line-width': 0.45, 'line-opacity': 0.25 },
  }, 'roads-anchor');
  map.addLayer({
    id: 'bldg-fill', type: 'fill', source: 'bldg', 'source-layer': 'core.buildings', minzoom: 13,
    paint: {
      'fill-color': ['case', ['has', 'height_m'],
        stepColor(['*', ['get', 'height_m'], FT_PER_M], HEIGHT_BREAKS, RAMP.brick), BASE.building],
      'fill-opacity': ['interpolate', ['linear'], ['zoom'], 13, 0, 14, 0.95],
      'fill-outline-color': 'rgba(95,36,18,0.52)',
    },
  }, 'top-anchor');
  clickPopup(map, 'hex-fill', (p) => `
    <strong>${fmt.int(p.bldg_count)} buildings</strong> in this hexagon<br>
    ${fmt.int(p.bldg_per_km2 / SQMI_PER_KM2)} per sq mi · ${fmt.num(p.coverage_pct)}% ground coverage<br>
    Median height ${p.median_height_m ? fmt.ft(p.median_height_m) : '—'} ·
    90th pct ${p.p90_height_m ? fmt.ft(p.p90_height_m) : '—'}`, { unless: ['bldg-fill'] });
  clickPopup(map, 'bldg-fill', (p) => `
    <strong>${formatClass(p.bldg_class)}</strong><br>
    Height: ${p.height_m ? fmt.ft(p.height_m) : 'Not in source'}`);
}

/** The page's one-line message: City vs. County building density, from the API. */
function DensityTakeaway({ areas }) {
  const city = areas.find((a) => / city$/i.test(a.area));
  const county = areas.find((a) => / county$/i.test(a.area));
  if (!city || !county || !county.buildings_per_km2) return null;
  const perSqMi = (a) => a.buildings_per_km2 / SQMI_PER_KM2;
  return <>St. Louis City packs {fmt.int(perSqMi(city))} buildings per square mile,
    about {fmt.num(city.buildings_per_km2 / county.buildings_per_km2)}× the County’s {fmt.int(perSqMi(county))}.</>;
}

export default function Buildings() {
  const [map, setMap] = useState(null);
  const [metric, setMetric] = useState('density');
  const { data } = useApi('/stats/buildings');
  const m = METRICS[metric];

  useEffect(() => {
    if (map) map.setPaintProperty('hex-fill', 'fill-color', hexColor(m));
  }, [map, m]);

  return (
    <div className="map-page">
      <MapView setup={setup} onReady={setMap} label="Building density map"
               title={`${m.title}, by hexagon`}
               credits={mapCredits('Overture Maps', 'US Census TIGER')} />
      <MapPanel
        title="Buildings"
        takeaway={data && <DensityTakeaway areas={data.areas} />}
        lede="Building count, ground coverage and height by ⅓-mile hexagon. Zoom in for individual footprints colored by height."
        credits="Overture Maps buildings (ODbL)."
        how={<>
          <p>500,066 Overture building footprints are loaded into PostGIS in NAD83 / UTM 15N (EPSG:26915) and summarized on a 500 m (about ⅓-mile) <code>ST_HexagonGrid</code> clipped to St. Louis City and County. Each building is assigned by its interior point so footprints on a hex edge are never split or double-counted.</p>
          <p>Ground coverage is total footprint area divided by clipped hex area. Height shows the 90th percentile so a single tall building doesn't skew an entire block, and hexes with fewer than 10 buildings are left blank. Hex areas along the Mississippi and Missouri include open water, so river-edge hexes read lower.</p>
        </>}
      >
        <Segmented label="Hexagon measure" value={metric} onChange={setMetric}
                   options={Object.entries(METRICS).map(([value, x]) => ({ value, label: x.label }))} />
        <Legend title={m.title} items={stepLegend(m.breaks, RAMP.brick, m.fmt)} columns={2}
                note={metric === 'height' ? HEX_HEIGHT_NOTE : HEX_NOTE} />
        <Legend title="Building height, zoom 14+" columns={2}
                items={[...stepLegend(HEIGHT_BREAKS, RAMP.brick, ftFmt),
                        { color: BASE.building, label: 'No height in source' }]} />
        {data && (
          <div className="stats stats-groups">
            {data.areas.map((a) => (
              <div key={a.area} className="stat-group">
                <h2>{areaName(a.area)}</h2>
                <Stat value={fmt.int(a.buildings)} label="buildings" />
                <Stat value={fmt.int(a.buildings_per_km2 / SQMI_PER_KM2)} label="per sq mi" />
                <Stat value={fmt.pct(a.coverage_pct)} label="covered" />
              </div>
            ))}
          </div>
        )}
      </MapPanel>
    </div>
  );
}
