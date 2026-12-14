import { useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { GRID_QC_MATCHED, MAPBOOK_PAGES, MAPBOOK_READY, mapbookSize, repoFile, REPO_URL } from '../config.js';
import ImageLightbox from '../components/ImageLightbox.jsx';
import { MapbookButton } from '../components/MapBook.jsx';

const img = (name) => `${import.meta.env.BASE_URL}img/${name}`;

// Grid QC, SQL vs the QGIS model: [check, SQL count, QGIS count, matched]. From the comparison
// table in docs/qgis-grid-qc.md (generated 2026-12-11 19:06); re-read it after a rerun.
const GRID_QC_COMPARE = [
  ['Dangling 34.5–345 kV end', 76, 81, 76],
  ['Voltage mismatch outside a yard', 63, 77, 63],
  ['Substation with no line within 35 m', 116, 131, 116],
];

// "On this page" jump links: [id, label].
const ON_THIS_PAGE = [
  ['check', 'How I check data'],
  ['data-sources', 'Data sources'],
  ['analyses', 'Analyses'],
  ['limits', 'Limits'],
  ['flood-history', 'Flood history'],
];

// When each source was captured. Update these when the data is refreshed.
const DATE_TIGER = '2024';
const DATE_OSM = 'Extract of Nov 1, 2026';
const DATE_OVERTURE = 'Release 2026-10-21.0 (downloaded Nov 2, 2026)';
const DATE_GTFS = 'Downloaded Nov 2, 2026; service Nov 2–29, 2026; sample weekday Wed, Nov 11';
const DATE_NFHL = 'Pulled Nov 2, 2026';
const DATE_NHD = 'Downloaded Nov 2, 2026';
const DATE_HIFLD = 'Data last edited Sep 5, 2023; downloaded Nov 23, 2026';
const DATE_CONTEXT = 'Pulled Dec 8, 2026';
const DATE_DEM = 'Retrieved Dec 11, 2026';

// [layer, source, license, date, loader script]
const SOURCES = [
  ['Boundaries', 'U.S. Census Bureau TIGER/Line counties, 2024', 'Public domain', DATE_TIGER, 'etl/01_boundaries.py'],
  ['Roads, paths, rail', 'OpenStreetMap via Geofabrik (Missouri extract), loaded with osm2pgsql', 'ODbL', DATE_OSM, 'etl/02_osm.py'],
  ['Buildings', 'Overture Maps Foundation buildings theme (footprints and heights)', 'ODbL', DATE_OVERTURE, 'etl/03_buildings.py'],
  ['Transit', 'Metro St. Louis GTFS feed (stops, routes, one sample weekday of departures)', 'Metro open data terms', DATE_GTFS, 'etl/04_gtfs.py'],
  ['Flood zones', 'FEMA National Flood Hazard Layer (map service, layer 28)', 'Public domain', DATE_NFHL, 'etl/05_flood.py'],
  ['Levees and floodwalls', 'FEMA National Flood Hazard Layer (map service, layer 23, S_Levee)', 'Public domain', DATE_CONTEXT, 'etl/12_flood_context.py'],
  ['Combined-sewer basin', 'Missouri DNR WASTE_CSO_AREAS (Metropolitan St. Louis Sewer District boundary)', 'Public domain', DATE_CONTEXT, 'etl/12_flood_context.py'],
  ['Urban drainage screening', 'USGS 3DEP Elevation ImageServer (1 m bare-earth LiDAR resampled to 15 m; Priority-Flood + D8)', 'Public domain', DATE_CONTEXT, 'etl/12_flood_context.py'],
  ['Terrain: hillshade and atlas elevation profiles', 'USGS 3DEP 10 m DEM, resampled by the Elevation ImageServer from 1 m lidar', 'Public domain', DATE_DEM, 'scripts/qgis/fetch_county_dem.py'],
  ['Power lines and substations', 'OpenStreetMap power=line, minor_line, cable, substation, and plant (same extract, read with GDAL; plants loaded for context only)', 'ODbL', DATE_OSM, 'etl/11_power.py'],
  ['Transmission check (not mapped)', 'HIFLD Electric Power Transmission Lines (public ArcGIS feature service), used only to check OSM completeness', 'None stated on the layer; U.S. government open data (HIFLD Open)', DATE_HIFLD, 'scripts/hifld_check.py'],
  ['Water', 'USGS NHD (HUC8 GeoPackages, analysis) + OpenStreetMap natural=water (basemap park lakes)', 'Public domain / ODbL', `NHD: ${DATE_NHD}. OSM: ${DATE_OSM}`, 'etl/06_hydro.py'],
  ['Basemap reference: parks, place names, landmarks, whole rivers', 'OpenStreetMap (same extract, read with GDAL) and USGS NHD', 'ODbL / public domain', `OSM: ${DATE_OSM}; NHD: ${DATE_NHD}`, 'etl/10_context.py'],
  ['Label font', 'Noto Sans glyphs (Protomaps basemaps-assets)', 'SIL Open Font License', '—', 'web/public/fonts/README.md'],
];
const SOURCE_COLUMNS = ['Layer', 'Source', 'License', 'Data date', 'Loader'];

// Crest stages from the National Weather Service (Mississippi at St. Louis, gauge EADM7; Meramec
// at Valley Park and Arnold). Flood stage at St. Louis is 30 ft; the floodwall is built to 52 ft.
// (Moved here from the Flood page so that map's panel stays short.)
const CRESTS = [
  { year: '1785', stage: '42.0 ft', text: <>Remembered as "l'année des grandes eaux," the year of the great waters, about 20 years after St. Louis was founded. It is the oldest crest on the Weather Service's list.</> },
  { year: '1844', stage: '41.3 ft', text: <>The Great Flood of 1844 crested in late June. No flood carried more water past St. Louis until 1993.</> },
  { year: '1973', stage: '43.2 ft', text: <>A new record on April 28, 1973. The city's 11-mile riverfront floodwall, begun in 1959 and built to hold back 52 ft, was dedicated the next year.</> },
  { year: '1993', stage: '49.6 ft', text: <>The Great Flood: the record crest of 49.58 ft on August 1. The floodwall held downtown. On the Missouri River a levee break flooded the Chesterfield Valley, which was rebuilt behind a bigger levee. That valley is the largest hatched area on the Flood Exposure map.</> },
  { year: '2015', stage: 'Meramec', text: <>After record December rain, the Meramec set new records on New Year's Eve at Valley Park (44.1 ft) and Arnold (47.3 ft). In May 2017 it rose to the second-highest crest on record at both. Much of that damage was outside the Mississippi floodplain people usually picture.</> },
  { year: '2019', stage: '46.0 ft', text: <>The second-highest crest on record at St. Louis, on June 8, 2019.</> },
  { year: '2022', stage: '9.07 in rain', text: <>On July 26, 2022, a record 9.07 inches of rain fell at Lambert Airport in one day (FEMA DR-4665-MO). Much of the damage hit low spots along buried creeks and combined sewers outside FEMA's mapped river floodplains.</> },
];

const ANALYSES = [
  ['Hexagon grid', 'db/analysis/01_hex_grid.sql'],
  ['Building density and character', 'db/analysis/02_building_density.sql'],
  ['Street network metrics', 'db/analysis/03_network_metrics.sql'],
  ['Transit walk access (network vs. straight line)', 'db/analysis/04_transit_access.sql'],
  ['Isochrones', 'db/analysis/05_isochrones.sql'],
  ['Flood exposure', 'db/analysis/06_flood_exposure.sql'],
  ['Grid flood exposure (substations and power lines)', 'db/analysis/07_grid_flood.sql'],
  ['100-year flood road access (buildings and substations)', 'db/analysis/08_flood_access.sql'],
];

/** "etl/08_analyses.py" -> ["etl", "/", <wbr />, "08_analyses.py"]: a line may break after a slash, never inside a name. */
const withSlashBreaks = (path) => path.split('/').flatMap((part, i) => (i === 0 ? [part] : ['/', <wbr key={i} />, part]));

const File = ({ path }) => (
  <a href={repoFile(path)} target="_blank" rel="noreferrer"><code>{withSlashBreaks(path)}</code></a>
);

/**
 * Scroll to the section named in the URL hash (for example /methods#flood-history). A plain
 * browser jump doesn't happen here, because React draws the page after the URL changes.
 */
function useScrollToHash() {
  const { hash } = useLocation();
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);
}

export default function Methods() {
  useScrollToHash();
  return (
    <article className="prose">
      <h1>Methods</h1>
      <p className="lede">
        Everything here is built from public data with open-source tools. One script rebuilds the database from scratch,
        and every analysis is plain SQL in the <a href={REPO_URL} target="_blank" rel="noreferrer">GitHub repository</a>.
      </p>

      <nav className="on-this-page" aria-label="On this page">
        On this page:{' '}
        {ON_THIS_PAGE.map(([id, label], i) => (
          <span key={id}>{i > 0 && ' · '}<Link to={{ hash: `#${id}` }}>{label}</Link></span>
        ))}
      </nav>

      <h2 id="check">How I check data</h2>

      <h3>Grid QC, checked two ways</h3>
      <p>
        I checked the OpenStreetMap power network twice: once with SQL in PostGIS and once with a separate QGIS Graphical
        Modeler model. Both found the same {GRID_QC_MATCHED.sql} findings.
      </p>
      <div className="table-scroll">
        <table className="data">
          <caption className="sr-only">Grid QC findings: SQL (PostGIS) vs the QGIS model</caption>
          <thead><tr>
            <th>Check</th><th className="num">SQL (PostGIS)</th><th className="num">QGIS model</th><th className="num">Matched</th>
          </tr></thead>
          <tbody>
            {GRID_QC_COMPARE.map(([check, sql, qgis, matched]) => (
              <tr key={check}>
                <td>{check}</td><td className="num">{sql}</td><td className="num">{qgis}</td>
                <td className="num">{matched} of {sql}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="fine">
        QGIS flags more: its dangle check has no 2 m snap, it keeps line pairs that touch end-to-end and also cross
        somewhere else (PostGIS doesn't count those as touching), and it measures from a substation's center instead of
        its yard outline. Every extra is explained in the report.
        The Power Grid map shows the SQL counts.
      </p>

      <figure>
        <ImageLightbox src={img('qgis-grid-qc-errors.png')} width={1600} height={1000} title="QGIS grid QC error map"
                       alt="Map of St. Louis City and County power lines with QC flags: dangling line ends, voltage mismatches, substations with no nearby line, and line crossings." />
        <figcaption>Error map exported from the QGIS model. Click to enlarge.</figcaption>
      </figure>

      <div className="qc-model">
        <figure>
          <ImageLightbox src={img('qgis-grid-qc-model.png')} width={3928} height={2602} title="QGIS grid QC model" badge
                         alt="QGIS Graphical Modeler diagram of the grid QC model: input layers and tolerance settings on the left feed 24 steps that end in 9 QC outputs on the right." />
          <figcaption>QGIS model: 24 steps, from inputs (left) to 9 QC outputs (right). Click to enlarge.</figcaption>
        </figure>
        <div>
          <p><strong>What the model checks</strong></p>
          <ul>
            <li>Geometry validity: invalid lines and substation yards, duplicates, self-intersections</li>
            <li>Topology: dangling line ends and voltage mismatches where lines meet</li>
            <li>Completeness: substations with no line within 35 m</li>
          </ul>
          <p>Full comparison report: <File path="docs/qgis-grid-qc.md" /></p>
        </div>
      </div>

      <h3>Data and network QC</h3>
      <ul>
        <li>
          <strong>Data QC:</strong> every table has valid geometry, the expected SRID, at least one row and nothing outside
          the study area (<File path="db/qc/qc_functions.sql" />, report in <File path="docs/data-qc.md" />).
        </li>
        <li>
          <strong>Network QC:</strong> the street build lost no length and the main walk and drive components hold almost
          all of the network. Dead-end near misses, crossings with no shared node, duplicated ways, islands and one-way
          traps are saved as map layers (<File path="etl/network_qc.py" />, report in <File path="docs/network-qc.md" />).
        </li>
        <li>
          <strong>Grid QC (SQL):</strong> dangling subtransmission ends, voltage mismatches outside substation yards (valid
          multi-circuit underbuild taps allowed) and substations with no mapped OSM line nearby
          (<File path="etl/grid_qc.py" />, report in <File path="docs/grid-qc.md" />). They are on the map
          under <Link to="/utilities">Power Grid</Link>, Grid QC.
        </li>
      </ul>
      <p>
        <Link to="/transportation?mode=qc">Browse the street-network errors on the map → Transit Access, More analyses, Network QC</Link>
      </p>

      {MAPBOOK_READY && <>
        <h3>Map book production checks</h3>
        <ul>
          <li>The atlas has 33 features, matching the 15 / 9 / 9 flood-class counts in the database.</li>
          <li>Pages reviewed for label collisions and legend fit; review notes in <File path="docs/qgis-atlas.md" />.</li>
          <li>Fonts embedded; {MAPBOOK_PAGES} pages{mapbookSize()}.</li>
        </ul>
        <p>A generated report lists every number in the book: <File path="docs/atlas-facts.md" /></p>
        <p><MapbookButton /></p>
      </>}

      <h2>Study area and projection</h2>
      <p>
        St. Louis City and St. Louis County, Missouri (FIPS 29510 and 29189), about 590 square miles. Every analysis layer is
        clipped to this boundary. Basemap layers (rivers, parks, place and road labels) extend past it for the map only and
        aren't used in any analysis. Data is stored in <strong>NAD83 / UTM zone 15N (EPSG:26915)</strong>, so distances and
        areas are in true meters. The site shows them in miles, feet and square miles, and layers are reprojected to Web
        Mercator only when tiles are drawn.
      </p>

      <h2 id="data-sources">Data sources</h2>
      {/* On a phone each row stacks into a card; data-label supplies the column name (see styles.css). */}
      <table className="data table-stack">
        <thead><tr>{SOURCE_COLUMNS.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>
          {SOURCES.map(([layer, src, lic, date, path]) => (
            <tr key={layer}>
              <td data-label="Layer">{layer}</td>
              <td data-label="Source">{src}</td>
              <td data-label="License">{lic}</td>
              <td data-label="Data date">{date}</td>
              <td data-label="Loader"><File path={path} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Park lakes and ponds that NHD doesn't map come from OpenStreetMap (<File path="etl/10_context.py" />). OSM polygons
        more than 50% covered by NHD are skipped. River des Peres under Forest Park is buried and is not drawn.
      </p>
      <p>The whole pipeline runs from <File path="etl/run_all.py" />, using shared helpers in <File path="etl/common.py" />.</p>

      <h2 id="analyses">Analyses</h2>
      <p>Each analysis is a SQL file run by <File path="etl/08_analyses.py" />, which also writes the <File path="docs/analysis-results.md" /> report.</p>
      <ul>
        {ANALYSES.map(([name, path]) => <li key={path}>{name}: <File path={path} /></li>)}
      </ul>

      <h3>Network</h3>
      <p>
        The walk and drive network comes from OpenStreetMap roads, split only where ways share a node and wired together with
        pgRouting (<File path="etl/07_network.py" />). Splitting this way keeps overpasses from joining the roads below them.
        Walking is 3 mph (1.34 m/s) on any walkable way. Driving uses posted speeds where tagged, road-class defaults elsewhere,
        and one-way streets.
      </p>

      <h3 id="transit-access">Transit walk access</h3>
      <p>
        On the Transit Access page, the last column of the walking-distance table is the share of buffer-counted buildings
        that aren't within that walking distance (with the percentage-point gap). For the typical building, walking to the
        nearest stop takes about <strong>1.4×</strong> the straight-line distance. The share of routes that run every
        15 minutes or better at AM peak is shown under More analyses, Transit network.
      </p>

      <h2 id="limits">Limits</h2>
      <ul>
        <li>Drive times are free-flow: no traffic, signals, or turn penalties.</li>
        <li>Isochrone polygons are smoothed concave hulls of reachable network vertices, so they can bridge narrow barriers like creeks or rail corridors when both sides are reachable.</li>
        <li>Transit access counts stops with weekday service on one sample day. It doesn't weigh route frequency or destinations.</li>
        <li>Transit access counts buildings, not people, so garages and sheds count the same as houses and apartment buildings.</li>
        <li>About 6% of Overture buildings have no height in the source (clustered in industrial and urban pockets like Champ and parts of St. Louis City), and heights come from several sources with varying accuracy.</li>
        <li>FEMA zones show regulatory flood hazard, not a forecast for any specific storm, and levees reduce flood risk without removing it. St. Louis City (DFIRM 290385, effective May 2011) and St. Louis County (29189C, effective Feb 2015) are mapped on separate schedules. Downtown sits behind an accredited 11-mile floodwall (mapped as levee-protected Zone X), and buried creeks like Mill Creek have no mapped surface floodplain, so FEMA doesn't capture combined-sewer flash flooding.</li>
        <li>The 3DEP surface drainage paths inside the combined-sewer basin are a non-regulatory topographic screening layer, not a flood hazard zone. They trace where runoff collects from bare-earth elevation alone (15 m grid) and don't model underground pipes, street inlets, sewer capacity, or floodwall pump stations. Depression filling also treats highway and rail embankments as barriers, which can produce straight-line segments across filled low spots instead of culvert-breached flow.</li>
        <li>
          <strong>~1 m datum offset:</strong> <code>osm2pgsql</code> transformed OpenStreetMap data using PROJ's fallback
          WGS84-to-NAD83 shift (accurate to about 1 m) without a NAD83 grid file, while other layers were transformed by
          GDAL/PostGIS. That ~1 m offset is noted in <File path="docs/data-qc.md" /> and is too small to affect city- and
          county-wide summaries.
        </li>
        <li>
          Power lines and substations come from volunteer-mapped OpenStreetMap data, so they work for regional overviews,
          not as a replacement for a utility's internal records. Transmission corridors (138 to 345 kV) line up closely with
          the federal HIFLD dataset (Sep 2023): 98.9% of HIFLD line length in the study area falls within 60 m of an OSM
          line (<File path="scripts/hifld_check.py" />, report in <File path="docs/hifld-check.md" />). Total HIFLD length
          (373.9 mi) is higher than OSM transmission length (247.7 mi over land) mainly because HIFLD often splits parallel
          circuits in the same right-of-way into separate lines, while OSM maps one corridor centerline. Local distribution
          and underground urban lines (especially in St. Louis City) are mostly missing in OSM, so those totals are a lower bound.
        </li>
        <li>151 of 201 substations and 429 of 948 power line ways have no voltage tag. The map labels them "Voltage not tagged."</li>
        <li>There are no feeder or service-area boundaries in public data. "Buildings within ½ mile" of a substation describes the surrounding neighborhood, not the customers it serves.</li>
        <li>A substation counts as exposed if any part of its fenced yard touches a flood zone. Raised equipment pads, floodwalls, and other site hardening aren't known from public data.</li>
        <li>The study area is St. Louis City and County only. The Illinois side of the Mississippi River is not analyzed.</li>
      </ul>

      <h2 id="basemaps">Basemaps and terrain</h2>
      <p>
        The Flood Exposure and Power Grid maps sit on a raster basemap rendered in <strong>QGIS 3.44</strong> by a PyQGIS
        script (<File path="scripts/qgis/render_basemap.py" />). The Transit Access and Building Density maps
        use a vector basemap that MapLibre draws in the browser from the project's own database. Rendering the hazard
        basemaps in QGIS lets me use its symbology and blending; their labels stay live vector text. The vector basemap stays sharp at every zoom and can be restyled live, which suits the maps you
        zoom into building by building.
      </p>
      <p>
        The <strong>Terrain shading</strong> toggle on those two maps adds a QGIS-rendered hillshade from the USGS 3DEP
        10 m bare-earth elevation model. It is on by default on Flood Exposure (60%) and off on Power Grid; a Strength slider sets how strongly it shows.
      </p>

      <h2>Tools and performance</h2>
      <ul>
        <li><strong>Database:</strong> PostgreSQL 18, PostGIS 3.6, pgRouting 4.0</li>
        <li><strong>Loading:</strong> Python, GDAL/ogr2ogr, osm2pgsql</li>
        <li><strong>Serving:</strong> pg_tileserv for vector tiles, FastAPI for live isochrones and statistics (<File path="api/main.py" />)</li>
        <li><strong>Web maps:</strong> React, Vite and MapLibre GL JS, with a basemap styled from the project's own data</li>
      </ul>

      <details className="how">
        <summary>Performance notes</summary>
        <ul>
          <li>Live isochrones use <code>pgr_dijkstraCost</code> on a speed-limited window of edges instead of <code>pgr_drivingDistance</code>, which made 15-minute drive queries about 15× faster on pgRouting 4.0.</li>
          <li>Each isochrone is split into small pieces with <code>ST_Subdivide</code> before it counts reachable buildings and transit stops. In the serving check, the slowest uncached 15-minute walk call took 0.15 s over HTTP. In a separate timing run inside PostGIS, walk queries took 0.20 s or less.</li>
          <li>One virtual start point is linked to every weekday stop, so a single multi-source Dijkstra run measures the real walking distance for all 500,066 buildings.</li>
          <li><code>tiles_reader</code> and <code>api_reader</code> can only read the published tables and views. Attempts to write or to read raw tables are denied for both roles (see <File path="docs/serving-check.md" />).</li>
          <li>Tile functions (<File path="db/serving/02_tile_functions.sql" />) simplify FEMA polygons and filter road classes by zoom. The slowest sample tile across 38 layers renders in 0.56 s.</li>
        </ul>
      </details>

      <h2 id="flood-history">St. Louis flood history</h2>
      <h3>What "500-year" means</h3>
      <p>The names describe odds, not a schedule. Land in the <strong>100-year</strong> zone has a 1% chance of flooding in any year, about <strong>26%</strong> over a 30-year mortgage. The <strong>500-year</strong> zone has between a 0.2% and 1% chance a year, about <strong>6%</strong> or more over 30 years. Land behind a levee is mapped separately because a levee can be overtopped or fail.</p>
      <h3>Why the City looks so dry</h3>
      <p>FEMA maps very little 100- or 500-year floodplain inside the City, and the creek floodplains in the County stop short at the City line. The data isn't missing. The riverfront sits behind an 11-mile floodwall, so FEMA maps it as reduced risk behind a levee (the hatched strip) instead of open floodplain. Inland, the City's old creeks, including Mill Creek (buried in the 1800s) and the middle reach of River des Peres (enclosed in tunnels from 1924 to 1933), run underground inside the combined sewer system, where FEMA doesn't map a surface floodplain. River des Peres comes back to the surface as a concrete channel along South City before joining the Mississippi. Turn on the combined-sewer basin and 3DEP drainage paths on the Flood Exposure map to see where those buried valleys still show up in the terrain. 3DEP drainage paths are non-regulatory screening from ground elevation only. They do not model underground pipes or inlets.</p>
      <h3>Major floods in St. Louis</h3>
      <ol className="timeline">
        {CRESTS.map((c) => (
          <li key={c.year}>
            <span className="tl-year">{c.year}</span>
            <span className="tl-stage">{c.stage}</span>
            <p>{c.text}</p>
          </li>
        ))}
      </ol>
      <p className="fine">Stages are Mississippi River crests at the St. Louis gauge (flood stage 30 ft) unless noted. Source: National Weather Service St. Louis (historic crests; Great Flood of 1993; December 2015 flooding report); USGS Fact Sheet FS-188-95.</p>

      <h2>Other maps</h2>
      <p><Link to="/buildings">Building density: 500,066 footprints in ⅓-mile hexagons →</Link></p>
    </article>
  );
}
