# Gateway Atlas

**St. Louis, mapped by Brody G.** Interactive web maps and spatial analyses of St. Louis City and County, built on a PostGIS database from public data.

I studied environmental science before moving into GIS, so the questions I keep coming back to are physical ones: which buildings, roads, and power substations sit in the floodplain, and who can actually walk to a bus. I work as a GIS analyst in the St. Louis area and built Gateway Atlas from public data to answer them myself: Python to load the data, SQL in PostGIS for the analysis, and vector tiles and web maps to show it.

Short on time? Start with the 36-page QGIS map book, [Substations in the Floodplain (PDF)](web/public/docs/substation-floodplain-atlas.pdf).

Runs locally; see [Quick start](#quick-start-windows).

![Map book page 11, Waldron Substation: one sheet with its 1:12,000 map, elevation profile and flood facts](web/public/img/atlas/page-11.png)

## Featured work

Besides the web maps (Power Grid, Flood Exposure, Transit Access, Building Density), I made three things in QGIS:

- **QGIS map book (Atlas).** "Substations in the Floodplain": a 36-page 11×17 PDF with one sheet for each of the 33 substations that touch a FEMA flood zone, each with a 1:12,000 or 1:24,000 map and an elevation profile. PDF: [`web/public/docs/substation-floodplain-atlas.pdf`](web/public/docs/substation-floodplain-atlas.pdf). Built by [`scripts/qgis/build_atlas.py`](scripts/qgis/build_atlas.py); method in [`docs/qgis-atlas.md`](docs/qgis-atlas.md); a generated report, [`docs/atlas-facts.md`](docs/atlas-facts.md), lists every number it prints.
- **QGIS Graphical Modeler grid QC.** A 24-step model ([`scripts/qgis/grid_qc.model3`](scripts/qgis/grid_qc.model3), run by [`run_grid_qc.py`](scripts/qgis/run_grid_qc.py)) checks the OSM power network a second way. It finds all 255 findings from the SQL checks, plus some extra flags that [`docs/qgis-grid-qc.md`](docs/qgis-grid-qc.md) explains one by one.
- **Terrain.** A USGS 3DEP 10 m hillshade and contours built in QGIS ([`docs/qgis-terrain.md`](docs/qgis-terrain.md)). The hillshade is a "Terrain shading" toggle on the Flood Exposure and Power Grid maps.

## What it shows

- **Transit access is much lower than buffers suggest.** A ¼-mile straight-line buffer puts 42.5% of buildings near a weekday stop, while walking real streets reaches 28.9% (a 13.6-point gap). Almost a third (**32%**) of the buildings inside the straight-line buffer can't actually walk to that stop in ¼ mile.
- 6,680 buildings touch FEMA's 100-year floodplain ([details](docs/analysis-results.md)).
- 15 of 201 OpenStreetMap substations have a yard in the 100-year floodplain, and 4 of those 15 lose road access if the whole 100-year floodplain floods at once ([details](docs/analysis-results.md)).
- Scripted topology and completeness checks flag 255 findings for review, from dangling lines to substations with no mapped lines ([`docs/grid-qc.md`](docs/grid-qc.md)).
- Click the map and pgRouting computes 5-, 10-, and 15-minute walk or drive areas on the fly, along with live counts of reachable buildings and transit stops. Walk queries return in 0.20 s or less in the database.
- 500,066 building footprints in hexagons about ⅓ mile across: 1,831 buildings per sq mi in the City vs. 723 in the County.
- The 457,247-edge routable network has no broken links or lost length. QC flags 40,309 dead ends (1,962 near misses), 56 crossings with no shared node and 784 one-way traps for review.

Full numbers are in [`docs/analysis-results.md`](docs/analysis-results.md) and the QC reports listed under [Checks](#checks).

## How it's built

- I loaded Overture buildings, OpenStreetMap roads, Metro GTFS, FEMA NFHL, USGS NHD and Census TIGER into one PostGIS database in one meter-based projection (EPSG:26915), clipped to the study area with written rules for edge cases.
- Scripted checks cover geometry, SRID, row counts and features outside the study area. Known issues, like a ~1 m datum shift, are written down in the report.
- I checked buildings, road miles (bridges left out), transit stops, substations and transmission lines against FEMA flood zones and Regulatory Floodways. I also modeled which places lose road access in a 100-year flood, and compared OSM transmission lines with the federal HIFLD dataset (98.9% of HIFLD length is within 60 m of an OSM line).
- Street and power-line topology checks (dead ends, unconnected crossings, duplicate ways, one-way traps, dangling 34.5 kV ends, voltage mismatches). Each result is saved as a map layer an editor could work through.
- `pgr_dijkstraCost` turned out about 15× faster than `pgr_drivingDistance` for a 15-minute drive. One multi-source Dijkstra run gives all 500,066 buildings a walk distance to transit.
- pg_tileserv serves 38 vector tile layers. The slowest sample tile renders in 0.56 s.
- The website reads the database through two read-only roles, `tiles_reader` and `api_reader`. Attempts to write or to read raw tables are denied for both.
- A FastAPI app serves the isochrones and stats, caches responses, and returns a clear 4xx error for bad input such as a click outside the study area.
- Six pages: four maps, Home and Methods, built with React and MapLibre GL JS. The Transit Access and Building Density maps use a vector basemap styled from the project's data. The Flood Exposure and Power Grid maps use raster tiles rendered in QGIS ([`docs/qgis-basemap.md`](docs/qgis-basemap.md)). Colors come from ColorBrewer ramps, and units are US (miles, feet).
- One script rebuilds the database from the downloads, and it's safe to rerun.

## Screenshots

| | |
|---|---|
| ![Buildings per square mile by hexagon](docs/img/buildings.png) | ![FEMA flood zones with exposed buildings, roads and stops](docs/img/flood.png) |
| **Buildings:** density, ground coverage and height by hexagon | **Flood exposure:** buildings, roads and transit stops in FEMA zones |
| ![5, 10 and 15-minute walk isochrone from Skinker-DeBaliviere / DeBaliviere Place, by Forest Park](docs/img/isochrone.png) | ![Metro bus and MetroLink routes drawn by weekday trips](docs/img/transit-network.png) |
| **Isochrones:** 5, 10 and 15-minute walk from a clicked point near Forest Park | **Transit network:** Metro bus and MetroLink routes by weekday trips |

## Stack

| Layer | Tools |
|---|---|
| Data | OpenStreetMap (Geofabrik), Overture Maps buildings, FEMA NFHL, Metro St. Louis GTFS, USGS NHD & 3DEP, Missouri DNR CSO, Census TIGER/Line |
| Database | PostgreSQL 18, PostGIS 3.6, pgRouting 4.0 |
| ETL | Python 3.11, GDAL/ogr2ogr, osm2pgsql, psycopg ([`etl/`](etl/)) |
| Serving | pg_tileserv (vector tiles), FastAPI (isochrones and stats, [`api/`](api/)) |
| Website | React 18, Vite 6, MapLibre GL JS 5 ([`web/`](web/)) |
| Cartography | QGIS 3.44 LTR: Print Layout + Atlas, Graphical Modeler, PyQGIS ([`scripts/qgis/`](scripts/qgis/)) |

All data is stored and analyzed in **EPSG:26915** (NAD83 / UTM zone 15N), so distances and areas are in meters (UTM scale error is well under 0.1% here). The site shows them in miles, feet and square miles. The map book is laid out in **EPSG:26996** (NAD83 / Missouri East State Plane, meters).

```mermaid
flowchart LR
    src["Public data<br/>OSM, Overture, FEMA NFHL,<br/>Metro GTFS, USGS NHD, TIGER"]
    etl["Python ETL<br/>etl/run_all.py"]
    db[("PostgreSQL + PostGIS<br/>+ pgRouting<br/>EPSG:26915")]
    tiles["pg_tileserv<br/>vector tiles :7800"]
    api["FastAPI<br/>isochrones + stats :8000"]
    web["React + Vite + MapLibre GL JS<br/>localhost:5173"]
    src --> etl --> db
    db --> tiles --> web
    db --> api --> web
```

## Quick start (Windows)

You need PostgreSQL 18 with PostGIS 3.6 (the Stack Builder bundle, which includes pgRouting and GDAL), osm2pgsql, pg_tileserv, Python 3.11 and Node.js 20 or newer. [`docs/setup.md`](docs/setup.md) has the exact versions and install steps.

1. Copy `.env.example` to `.env` and set `PGPASSWORD`. Also set `PG_BIN`, `OSM2PGSQL` and `PG_TILESERV` if your tools aren't at the defaults.
2. Create the Python environment and check the database setup:
   ```powershell
   py -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   powershell -ExecutionPolicy Bypass -File scripts\m1-verify.ps1
   ```
3. Load the data and run the analyses. The first run downloads about 600 MB and takes about 15 minutes. Rerunning is safe.
   ```powershell
   .venv\Scripts\python etl\run_all.py
   ```
4. Install the website packages, then start pg_tileserv, the API and the site with one script (Ctrl+C stops it all):
   ```powershell
   cd web; npm install; cd ..
   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
   ```
5. Open **http://localhost:5173**. API docs are at http://localhost:8000/docs.

## Checks

Each report is generated by a script, not written by hand.

- [`docs/data-qc.md`](docs/data-qc.md): geometry, SRID, row counts and study-area checks for every table, plus a check that park lakes are present.
- [`docs/network-qc.md`](docs/network-qc.md): routable network checks, plus findings flagged for review.
- [`docs/grid-qc.md`](docs/grid-qc.md): power grid topology and OSM completeness checks (`etl/grid_qc.py`), browsable under Grid QC on the Power Grid page.
- [`docs/qgis-grid-qc.md`](docs/qgis-grid-qc.md): the same grid checks as a QGIS Graphical Modeler model (`scripts/qgis/run_grid_qc.py`), compared feature by feature with the SQL results (255 of 255 found).
- [`docs/atlas-facts.md`](docs/atlas-facts.md): every number printed in the map book, plus its build checks (`scripts/qgis/atlas_data.py`).
- [`docs/serving-check.md`](docs/serving-check.md): tile layers, API endpoints, isochrone speed, CORS and read-only roles.
- [`docs/hifld-check.md`](docs/hifld-check.md): OSM power lines compared with the federal HIFLD transmission lines (`scripts/hifld_check.py`).

## What I'd do next

- **Deploy it.** Host the full stack on one small server with Docker Compose, so the live isochrones work from a link.
- **Elevation & demographics.** Combine USGS 3DEP 1 m LiDAR with FEMA Base Flood Elevations to estimate substation freeboard, and allocate Census ACS and CDC SVI data down to building footprints instead of whole tracts.
- **Better drive times.** Drive times are free-flow right now. Turn penalties and signal delays would make them more realistic.

## Repo layout

```
gis-portfolio/
├── api/          FastAPI app (isochrones, stats)
├── db/
│   ├── analysis/ the analyses, in SQL
│   ├── qc/       data QC checks
│   └── serving/  read-only web roles, tile functions
├── deploy/       Docker Compose, Caddy and restore files for a planned server (not deployed yet; docs/deploy.md)
├── docs/         setup and deploy guides, results and QC reports, screenshots
├── etl/          Python load scripts (run_all.py runs them in order)
├── scripts/      start.ps1, setup, serving and HIFLD checks, database dump; QGIS basemap render, map book, grid QC model and terrain (qgis/)
├── serving/      pg_tileserv config
├── web/          React + Vite + MapLibre site
└── data/         downloads (git-ignored)
```

## Data sources

| Layer | Source | License | Data date |
|---|---|---|---|
| Boundaries | U.S. Census Bureau TIGER/Line counties | Public domain | 2024 |
| Roads, paths, rail | OpenStreetMap via Geofabrik (Missouri extract) | ODbL | Extract of Nov 1, 2026 |
| Buildings | Overture Maps Foundation buildings theme | ODbL | Release 2026-10-21.0 |
| Transit | Metro St. Louis GTFS feed | Metro open data terms | Service Nov 2–29, 2026 |
| Flood zones | FEMA National Flood Hazard Layer (layer 28) | Public domain | Pulled Nov 2, 2026 |
| Levees and floodwalls | FEMA National Flood Hazard Layer (layer 23, `S_Levee`) | Public domain | Pulled Dec 8, 2026 |
| Combined-sewer basin | Missouri DNR `WASTE_CSO_AREAS` (MSD boundary) | Public domain | Pulled Dec 8, 2026 |
| Terrain (hillshade, map book elevation profiles) | USGS 3DEP 1/3 arc-second (10 m) DEM | Public domain | Retrieved Dec 11, 2026 |
| Urban drainage screening | USGS 3DEP Elevation ImageServer (1 m bare-earth LiDAR, 15 m grid) | Public domain | Pulled Dec 8, 2026 |
| Water | USGS National Hydrography Dataset, plus OpenStreetMap `natural=water` for park lakes NHD doesn't map | Public domain / ODbL | NHD downloaded Nov 2, 2026; OSM extract of Nov 1, 2026 |
| Power lines, substations, plants | OpenStreetMap `power=*` features (same extract, read with GDAL) | ODbL | Extract of Nov 1, 2026 |
| Transmission check only (not mapped) | HIFLD Electric Power Transmission Lines (public ArcGIS feature service) | None stated on the layer; U.S. government open data (HIFLD Open) | Data last edited Sep 5, 2023; downloaded Nov 23, 2026 |
| Label font | Noto Sans (Protomaps basemaps-assets) | SIL Open Font License | |

Map data © OpenStreetMap contributors. More detail is on the site's Methods page.

## License

Code is under the [MIT License](LICENSE). The data keeps its own source licenses, listed above.

## Contact

Brody G. · brodyg.maps@gmail.com
