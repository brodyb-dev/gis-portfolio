# Gateway Atlas

**St. Louis, mapped by Brody G.** Interactive web maps and spatial analyses of St. Louis City and County, built on a PostGIS database from public data.

**What I did:** loaded public flood, transit, building and power data into one PostGIS database, wrote the flood, transit and power-grid analyses in SQL, built the web maps, and made a 36-page QGIS map book from the results.

Short on time? Start with the 36-page QGIS map book, [Substations and FEMA Flood Zones (PDF)](web/public/docs/substation-floodplain-atlas.pdf) ([download](https://github.com/brodyb-dev/gis-portfolio/raw/main/web/public/docs/substation-floodplain-atlas.pdf)).

![Map book cover: all 33 substations that touch a FEMA flood zone in St. Louis City and County, numbered and colored by zone](web/public/img/atlas/page-01.png)

![Map book page 11, Waldron Substation: one sheet with its 1:12,000 map, elevation profile and flood facts](web/public/img/atlas/page-11.png)

I studied environmental science before moving into GIS, so the questions I keep coming back to are physical ones: which buildings, roads, and power substations sit in FEMA flood zones, and who can actually walk to a bus. I work as a GIS analyst in the St. Louis area and built Gateway Atlas from public data to answer them myself: Python to load the data, SQL in PostGIS for the analysis, and vector tiles and web maps to show it.

Runs locally; see [Quick start](#quick-start-windows).

## Featured work

Besides the web maps (Power Grid, Flood Exposure, Transit Access, Building Density), I made three things in QGIS:

- **QGIS map book (Atlas).** "Substations and FEMA Flood Zones": a 36-page 11×17 PDF with one sheet for each of the 33 substations that touch a FEMA flood zone (15 in the 100-year floodplain, 9 in the 500-year floodplain only, 9 behind a levee), each with a 1:12,000 or 1:24,000 map and an elevation profile. Built by [`scripts/qgis/build_atlas.py`](scripts/qgis/build_atlas.py); method in [`docs/qgis-atlas.md`](docs/qgis-atlas.md); [`docs/atlas-facts.md`](docs/atlas-facts.md) lists every number it prints.
- **QGIS Graphical Modeler grid QC.** A 24-step model ([`scripts/qgis/grid_qc.model3`](scripts/qgis/grid_qc.model3)) checks the OSM power network a second way and finds all 255 findings from the SQL checks ([`docs/qgis-grid-qc.md`](docs/qgis-grid-qc.md)).
- **Terrain.** A hillshade and contours from a USGS 3DEP 10 m DEM (resampled by the USGS service from 1 m lidar), built in QGIS ([`docs/qgis-terrain.md`](docs/qgis-terrain.md)).

## What it shows

![Flood Exposure map of St. Louis City and County zooming to Valley Park, the Roads layer turned off and on, then a click near Forest Park on the Transit Access map that draws 5, 10 and 15-minute walk areas with counts of reachable buildings and stops](docs/img/web-demo.gif)

The web maps running locally: flood layers, then a live walk isochrone from a map click.

- **Transit access is lower than buffers suggest.** A ¼-mile straight-line buffer puts 42.5% of building footprints near a weekday stop; walking real streets reaches 28.9%. About a third (**32%**) of the footprints inside the buffer have no stop within a ¼-mile walk. This counts buildings (garages and sheds included), not people, and any stop with weekday service.
- 6,680 buildings touch FEMA's 100-year floodplain ([details](docs/analysis-results.md)).
- 15 of 201 OpenStreetMap substations have a yard in the 100-year floodplain. In a worst-case screen where the whole 100-year floodplain floods at once, 4 of those 15 lose road access ([details](docs/analysis-results.md)).
- Scripted topology and completeness checks flag 255 power-grid findings for review, from dangling lines to substations with no mapped lines ([`docs/grid-qc.md`](docs/grid-qc.md)).
- Click the map and pgRouting computes 5-, 10- and 15-minute walk or drive areas, with live counts of reachable buildings and transit stops.

Full numbers are in [`docs/analysis-results.md`](docs/analysis-results.md).

## How it's built

- Overture buildings, OpenStreetMap roads and power features, Metro GTFS, FEMA NFHL, USGS NHD and Census TIGER, loaded into one PostGIS database in one meter-based projection (EPSG:26915) and checked by script (geometry, SRID, row counts, study-area edges).
- Flood exposure, flood road access, transit walk access and power-grid topology analyses in SQL; isochrones with pgRouting.
- pg_tileserv vector tiles and a FastAPI app behind read-only database roles; a React + MapLibre GL JS site with US units.
- QGIS 3.44 LTR for the raster basemap, terrain, the grid QC model and the map book (laid out in NAD83 / Missouri East, EPSG:26996).

The full list, the stack, an architecture diagram, the repo layout and the data sources table are in [`docs/build-details.md`](docs/build-details.md).

## Screenshots

| | |
|---|---|
| ![Buildings per square mile by hexagon](docs/img/buildings.png) | ![FEMA flood zones with exposed buildings, roads and stops](docs/img/flood.png) |
| **Buildings:** density, ground coverage and height by hexagon | **Flood exposure:** buildings, roads and transit stops in FEMA zones |
| ![5, 10 and 15-minute walk isochrone from Skinker-DeBaliviere / DeBaliviere Place, by Forest Park](docs/img/isochrone.png) | ![Metro bus and MetroLink routes drawn by weekday trips](docs/img/transit-network.png) |
| **Isochrones:** 5, 10 and 15-minute walk from a clicked point near Forest Park | **Transit network:** Metro bus and MetroLink routes by weekday trips |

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

## Data sources

All public: OpenStreetMap (Geofabrik, ODbL), Overture Maps buildings (ODbL), Metro St. Louis GTFS, FEMA National Flood Hazard Layer, USGS NHD and 3DEP, Missouri DNR and US Census TIGER/Line, retrieved November–December 2026. Licenses and data dates for each layer are in [`docs/build-details.md`](docs/build-details.md#data-sources). Map data © OpenStreetMap contributors.

## License

Code is under the [MIT License](LICENSE). The data keeps its own source licenses, listed above.

## Contact

Brody G. · brodyg.maps@gmail.com
