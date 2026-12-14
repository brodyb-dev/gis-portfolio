import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import MapView, { clickPopup, setVisible } from '../components/MapView.jsx';
import { Disclosure, Legend, MapPanel, Stat, TerrainControl, Toggle } from '../components/Panel.jsx';
import { FLOOD, FLOOD_DARK, RASTER_BASE } from '../map/palette.js';
import { mapCredits, setHillshade } from '../map/basemap.js';
import { addFloodZones, byClass, ZONE_LABEL as LABEL, ZONE_LEGEND, ZONES } from '../map/floodZones.js';
import { tileSource } from '../config.js';
import { fmt, useApi } from '../api.js';

const OVERLAYS = {
  buildings: ['flood-bldg'],
  roads: ['flood-roads-case', 'flood-roads'],
  stops: ['flood-stops'],
  levees: ['flood-levees-case', 'flood-levees'],
  cso: ['cso-fill', 'cso-line'],
  drainage: ['drainage-sub', 'drainage-main'],
};
const BLDG_MIN_ZOOM = 12;
const ROAD_MIN_ZOOM = 12;  // below this the exposed roads read as a tangle over the zone fills
const HOTSPOTS = [
  { label: 'Downtown floodwall', center: [-90.189, 38.626], zoom: 13.5 },
  { label: 'Mill Creek / Forest Park', center: [-90.248, 38.630], zoom: 12, enable: ['cso', 'drainage'] },
  { label: 'Chesterfield Valley', center: [-90.618, 38.666], zoom: 12.5 },
  { label: 'Valley Park (Meramec)', center: [-90.489, 38.553], zoom: 13.5 },
];
const formatClass = (cls) => {
  if (!cls) return 'Building';
  const clean = String(cls).replace(/_/g, ' ');
  return clean.charAt(0).toUpperCase() + clean.slice(1);
};

function setup(map) {
  // Zone fills and the river water on top of them (shared with the Utilities page), then context
  // layers (combined-sewer basin, 3DEP drainage paths, levee lines) and exposed features.
  const popupTop = ['flood-bldg', 'flood-roads', 'flood-stops', 'flood-levees', 'drainage-main', 'drainage-sub'];
  addFloodZones(map, { popupUnless: popupTop, waterColor: RASTER_BASE.hydro.water });
  map.addSource('cso', tileSource('core.cso_area', { properties: ['name', 'area_km2'] }));
  map.addSource('drainage', tileSource('core.urban_drainage', { properties: ['tier', 'drainage_km2', 'length_m'] }));
  map.addSource('levees', tileSource('core.flood_levees', { properties: ['name', 'water_name', 'kind', 'length_m', 'system_length_m'] }));
  map.addSource('fbldg', tileSource('analysis.flood_buildings', {
    properties: ['flood_class', 'is_floodway', 'bldg_class', 'height_m', 'area_m2'], minzoom: BLDG_MIN_ZOOM }));
  map.addSource('froads', tileSource('analysis.flood_roads', { properties: ['flood_class', 'road_class', 'name', 'length_m'] }));
  map.addSource('fstops', tileSource('analysis.flood_stops', { properties: ['flood_class', 'stop_name', 'routes', 'weekday_departures', 'is_rail'] }));

  // Combined-sewer basin sits below flood-water so open river channels stay blue; 3DEP paths sit below roads.
  map.addLayer({ id: 'cso-fill', type: 'fill', source: 'cso', 'source-layer': 'core.cso_area',
    layout: { visibility: 'none' },
    paint: { 'fill-color': FLOOD.cso, 'fill-opacity': 0.1 } }, 'flood-water');
  map.addLayer({ id: 'cso-line', type: 'line', source: 'cso', 'source-layer': 'core.cso_area',
    layout: { visibility: 'none' },
    paint: { 'line-color': FLOOD.cso, 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 1.4, 14, 2.4],
             'line-dasharray': [5, 3], 'line-opacity': 0.85 } }, 'flood-water');
  map.addLayer({ id: 'drainage-sub', type: 'line', source: 'drainage', 'source-layer': 'core.urban_drainage',
    layout: { visibility: 'none', 'line-cap': 'round', 'line-join': 'round' },
    filter: ['==', ['get', 'tier'], 'secondary'],
    paint: { 'line-color': FLOOD.drainageSub, 'line-dasharray': [3, 2], 'line-opacity': 0.85,
             'line-width': ['interpolate', ['linear'], ['zoom'], 9, 1.1, 14, 2.2] } }, 'roads-anchor');
  map.addLayer({ id: 'drainage-main', type: 'line', source: 'drainage', 'source-layer': 'core.urban_drainage',
    layout: { visibility: 'none', 'line-cap': 'round', 'line-join': 'round' },
    filter: ['==', ['get', 'tier'], 'primary'],
    paint: { 'line-color': FLOOD.drainage, 'line-opacity': 0.9,
             'line-width': ['interpolate', ['linear'], ['zoom'], 9, 1.8, 14, 3.6] } }, 'roads-anchor');

  // Levee and floodwall lines sit on top of roads and zone fills, just under exposed features.
  map.addLayer({ id: 'flood-levees-case', type: 'line', source: 'levees', 'source-layer': 'core.flood_levees',
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': '#ffffff', 'line-opacity': 0.85,
             'line-width': ['interpolate', ['linear'], ['zoom'], 9, 3.2, 14, 5.4] } }, 'top-anchor');
  map.addLayer({ id: 'flood-levees', type: 'line', source: 'levees', 'source-layer': 'core.flood_levees',
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': FLOOD.floodwall,
             'line-width': ['interpolate', ['linear'], ['zoom'], 9, 1.8, 14, 3.4] } }, 'top-anchor');

  // White casing beneath exposed roads keeps them crisp over dark zone fills and levee hatching.
  map.addLayer({ id: 'flood-roads-case', type: 'line', source: 'froads', 'source-layer': 'analysis.flood_roads',
    minzoom: ROAD_MIN_ZOOM, layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': '#ffffff', 'line-opacity': 0.85,
             'line-width': ['interpolate', ['exponential', 1.5], ['zoom'], 9, 2.6, 13, 3.8, 17, 8.8] } }, 'top-anchor');
  map.addLayer({ id: 'flood-roads', type: 'line', source: 'froads', 'source-layer': 'analysis.flood_roads',
    minzoom: ROAD_MIN_ZOOM, layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': byClass(FLOOD_DARK),
             'line-width': ['interpolate', ['exponential', 1.5], ['zoom'], 9, 0.8, 13, 2, 17, 7] } }, 'top-anchor');
  map.addLayer({ id: 'flood-bldg', type: 'fill', source: 'fbldg', 'source-layer': 'analysis.flood_buildings', minzoom: BLDG_MIN_ZOOM,
    paint: { 'fill-color': byClass(FLOOD_DARK), 'fill-outline-color': '#ffffff' } }, 'top-anchor');
  map.addLayer({ id: 'flood-stops', type: 'circle', source: 'fstops', 'source-layer': 'analysis.flood_stops',
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 9, 3, 15, 7], 'circle-color': '#ffffff',
             'circle-stroke-color': byClass(FLOOD_DARK), 'circle-stroke-width': 2.5 } }, 'top-anchor');

  clickPopup(map, 'flood-stops', (p) => `<strong>${p.stop_name}</strong><br>${LABEL[p.flood_class]}<br>${fmt.int(p.weekday_departures)} weekday departures · Routes: ${p.routes || '—'}`);
  clickPopup(map, 'flood-bldg', (p) => {
    const where = p.flood_class === 'levee'
      ? 'behind a levee (reduced risk)'
      : `in the ${LABEL[p.flood_class].toLowerCase()}`;
    const fw = p.is_floodway ? ' · Regulatory Floodway' : '';
    return `<strong>${formatClass(p.bldg_class)}</strong> ${where}${fw}<br>${fmt.sqft(p.area_m2)} footprint${p.height_m ? `, ${fmt.ft(p.height_m)} tall` : ''}`;
  }, { unless: ['flood-stops'] });
  clickPopup(map, 'flood-roads', (p) => `<strong>${p.name || p.road_class}</strong><br>${LABEL[p.flood_class]}`,
    { unless: ['flood-stops', 'flood-bldg'] });
  clickPopup(map, 'flood-levees', (p) => `<strong>${p.name}</strong><br>${p.water_name ? `${p.water_name} · ` : ''}${fmt.mi(p.system_length_m || p.length_m)} · FEMA NFHL`,
    { unless: ['flood-stops', 'flood-bldg', 'flood-roads'] });
  const drainagePopup = (p) => `<strong>Topographic drainage path</strong> (screening only)<br>Drains ${fmt.sqmi(p.drainage_km2, 2)} upstream · USGS 3DEP<br><span class="pop-k">Ground elevation only; not a FEMA flood zone or sewer model.</span>`;
  clickPopup(map, 'drainage-main', drainagePopup, { unless: ['flood-stops', 'flood-bldg', 'flood-roads', 'flood-levees'] });
  clickPopup(map, 'drainage-sub', drainagePopup, { unless: ['flood-stops', 'flood-bldg', 'flood-roads', 'flood-levees', 'drainage-main'] });
}

export default function Flood() {
  const [map, setMap] = useState(null);
  const [show, setShow] = useState({ buildings: true, roads: true, stops: true, levees: true, cso: false, drainage: false });
  const [terrain, setTerrain] = useState({ on: true, strength: 60 });  // QGIS hillshade, on by default (visitors can turn it off)
  // "More context layers" is controlled here so a jump chip that turns on its layers can open it:
  // a drawn layer always needs its legend in view.
  const [contextOpen, setContextOpen] = useState(false);
  const [zoomedOut, setZoomedOut] = useState(true);
  const flood = useApi('/stats/flood').data;

  useEffect(() => {
    if (map) Object.entries(OVERLAYS).forEach(([k, ids]) => setVisible(map, ids, show[k]));
  }, [map, show]);
  useEffect(() => { if (map) setHillshade(map, terrain); }, [map, terrain]);
  useEffect(() => {
    if (!map) return undefined;
    const onZoom = () => setZoomedOut(map.getZoom() < BLDG_MIN_ZOOM);
    onZoom();
    map.on('zoom', onZoom);
    return () => map.off('zoom', onZoom);
  }, [map]);
  const toggle = (k) => (on) => setShow((s) => ({ ...s, [k]: on }));
  const z100 = flood ? flood.zones.find((z) => z.zone === '100-yr') : null;
  const placeholder = <span aria-hidden="true">—</span>;

  return (
    <div className="map-page">
      <MapView setup={setup} onReady={setMap} label="Flood exposure map" raster="hydro"
               title="FEMA flood zones and the buildings, roads and stops in them"
               credits={mapCredits('Overture Maps', 'FEMA NFHL', 'Metro Transit GTFS', 'MoDNR', 'USGS 3DEP', 'Basemap rendered in QGIS', 'Hillshade: USGS 3DEP via QGIS')}>
        {map && (show.buildings || show.roads) && zoomedOut && <div className="map-chip">Zoom in to see individual flood-exposed buildings and roads</div>}
      </MapView>
      <MapPanel
        title="Flood Exposure"
        takeaway={z100 && <>{fmt.int(z100.buildings)} buildings and {fmt.int(z100.transit_stops)} transit stops sit in FEMA's
          100-year floodplain.</>}
        lede="FEMA flood zones and the buildings, roads and stops inside them."
        credits="FEMA National Flood Hazard Layer, Overture Maps buildings (ODbL), Metro St. Louis GTFS, Missouri DNR (combined-sewer basin), USGS 3DEP Elevation. Basemap rendered in QGIS. Hillshade: USGS 3DEP via QGIS."
        how={<>
          <p>FEMA's National Flood Hazard Layer for St. Louis City and County is grouped into three classes: the 100-year zone (Special Flood Hazard Areas A, AE, AH, and AO), the 500-year zone (Zone X, 0.2% annual chance), and Zone X areas with reduced risk behind levees.</p>
          <p>A building counts as exposed if any part of its footprint touches a flood zone, using its highest-risk zone. Road miles measure drivable streets clipped to each zone, leaving out bridges and service roads (driveways and parking aisles). The 500-year row in the table includes the 100-year zone.</p>
          <p>Three extra layers explain the blank center of St. Louis City: levee and floodwall lines from FEMA NFHL (layer 23), Missouri DNR's combined-sewer basin (99.3% of the City plus inner-ring County municipalities), and non-regulatory surface drainage paths derived from USGS 3DEP bare-earth LiDAR (15 m grid, Priority-Flood filling, and D8 flow routing). River channels are drawn on top of the flood polygons so the shading you see is land.</p>
        </>}
      >
        <div className="stats" aria-busy={!flood}>
          <Stat value={z100 ? fmt.int(z100.buildings) : placeholder} label="buildings in 100-year zone" />
          <Stat value={z100 ? `${fmt.num(z100.road_miles)} mi` : placeholder} label="roads in 100-year zone" />
          <Stat value={z100 ? fmt.int(z100.transit_stops) : placeholder} label="transit stops in 100-year zone" />
        </div>
        <div className="jumps">
          <span>Jump to:</span>
          {HOTSPOTS.map((h) => (
            <button key={h.label} type="button" className="jump-btn"
                    onClick={() => {
                      if (h.enable) {
                        setShow((s) => ({ ...s, ...Object.fromEntries(h.enable.map((k) => [k, true])) }));
                        setContextOpen(true);
                      }
                      map?.flyTo({ center: h.center, zoom: h.zoom, duration: 700 });
                    }}>
              {h.label}
            </button>
          ))}
        </div>
        {/* Levees are on by default, so their row sits with the zones (the legend matches the map). */}
        <Legend title="FEMA flood zone" items={show.levees
          ? [...ZONE_LEGEND, { color: FLOOD.floodwall, label: 'Levee or floodwall (FEMA)', kind: 'line' }]
          : ZONE_LEGEND} />
        <Legend title="Exposed features, colored by zone" items={[
          { colors: ZONES.map((k) => FLOOD_DARK[k]), label: 'Building (zoom 12+)' },
          { colors: ZONES.map((k) => FLOOD_DARK[k]), label: 'Road (zoom 12+)', kind: 'line' },
          { colors: ZONES.map((k) => FLOOD_DARK[k]), label: 'Transit stop', kind: 'ring' },
        ]} note="Left to right: 100-year, 500-year, behind a levee." />
        <div className="toggles">
          <Toggle checked={show.buildings} onChange={toggle('buildings')}>Buildings</Toggle>
          <Toggle checked={show.roads} onChange={toggle('roads')}>Roads</Toggle>
          <Toggle checked={show.stops} onChange={toggle('stops')}>Transit stops</Toggle>
          <Toggle checked={show.levees} onChange={toggle('levees')}>Levees and floodwalls</Toggle>
          <TerrainControl value={terrain} onChange={setTerrain} />
        </div>

        <Disclosure id="flood-context" summary="More context layers" count="sewer basin, drainage paths"
                    open={contextOpen} onToggle={(e) => setContextOpen(e.currentTarget.open)}>
          <p className="hint">Why the City looks dry: its old creeks now run in buried sewers, where FEMA maps no surface floodplain.</p>
          <div className="toggles">
            <Toggle checked={show.cso} onChange={toggle('cso')}>Combined-sewer basin (MoDNR)</Toggle>
            <Toggle checked={show.drainage} onChange={toggle('drainage')}>Surface drainage paths (3DEP, screening only)</Toggle>
          </div>
          <Legend title="Context layers" items={[
            { color: FLOOD.cso, label: 'Combined-sewer basin (MoDNR)', kind: 'dash' },
            { color: FLOOD.drainage, label: 'Primary drainage path (≥ 0.8 sq mi)', kind: 'line' },
            { color: FLOOD.drainageSub, label: 'Secondary drainage path (0.2–0.8 sq mi)', kind: 'dash' },
          ]} />
        </Disclosure>

        {flood && (
          <Disclosure summary="What's exposed: table">
            <table className="data">
              {/* The summary above is the visible heading, so the caption is for screen readers only. */}
              <caption className="sr-only">What's exposed, by flood zone</caption>
              <thead><tr><th>Zone</th><th>Buildings</th><th>Road mi</th><th>Stops</th><th>Routes</th></tr></thead>
              <tbody>
                {flood.zones.map((z) => (
                  <tr key={z.zone}>
                    <td>{z.zone}</td><td>{fmt.int(z.buildings)}</td><td>{fmt.num(z.road_miles)}</td>
                    <td>{fmt.int(z.transit_stops)}</td><td>{fmt.int(z.transit_routes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="fine">
              Road miles exclude bridges and service roads (driveways and parking aisles). Transit route counts include river bridge crossings because GTFS shapes do not flag bridges.
              {flood.floodway_buildings != null && <> Within the 100-year zone, <strong>{fmt.int(flood.floodway_buildings)}</strong> buildings sit in FEMA's Regulatory Floodway.</>}
              {flood.access_100yr && <> If the whole 100-year floodplain flooded at once, another <strong>{fmt.int(flood.access_100yr.isolated_dry_buildings)}</strong> buildings on dry land would be cut off from the main road network. Read that as an upper bound: OSM bridge tags sometimes miss raised approach roads.</>}
            </p>
          </Disclosure>
        )}
        <p className="more-link"><Link to="/methods#flood-history">Flood history and method →</Link></p>
      </MapPanel>
    </div>
  );
}
