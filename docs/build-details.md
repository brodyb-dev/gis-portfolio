# Build details, repo layout and data sources

## How it's built (full list)

- I loaded Overture buildings, OpenStreetMap roads, Metro GTFS, FEMA NFHL, USGS NHD and Census TIGER into one PostGIS database in one meter-based projection (EPSG:26915), clipped to the study area with written rules for edge cases.
- Scripted checks cover geometry, SRID, row counts and features outside the study area. Known issues, like a ~1 m datum shift, are written down in the report.
- I checked buildings, road miles (bridges left out), transit stops, substations and transmission lines against FEMA flood zones and Regulatory Floodways. I also modeled which places lose road access in a 100-year flood, and compared OSM transmission lines with the federal HIFLD dataset (98.9% of HIFLD length is within 60 m of an OSM line).
- Street and power-line topology checks (dead ends, unconnected crossings, duplicate ways, one-way traps, dangling 34.5 kV ends, voltage mismatches). Each result is saved as a map layer an editor could work through.
- `pgr_dijkstraCost` turned out about 15× faster than `pgr_drivingDistance` for a 15-minute drive. One multi-source Dijkstra run gives all 500,066 buildings a walk distance to transit.
- pg_tileserv serves 38 vector tile layers. The slowest sample tile renders in 0.56 s.
- The website reads the database through two read-only roles, `tiles_reader` and `api_reader`. Attempts to write or to read raw tables are denied for both.
- A FastAPI app serves the isochrones and stats, caches responses, and returns a clear 4xx error for bad input such as a click outside the study area.
- Six pages: four maps, Home and Methods, built with React and MapLibre GL JS. The Transit Access and Building Density maps use a vector basemap styled from the project's data. The Flood Exposure and Power Grid maps use raster tiles rendered in QGIS ([`qgis-basemap.md`](qgis-basemap.md)). Colors come from ColorBrewer ramps, and units are US (miles, feet).
- One script rebuilds the database from the downloads, and it's safe to rerun.

- Transit walk access counts **building footprints**, not people. Overture footprints include detached garages and sheds, which are common in the City, and any stop with weekday service counts however often it is served. The measure is the nearest stop on the street network, not the same stop the straight-line buffer found. Census blocks or dasymetric population would be the next step.
- Road access in a flood is a **worst-case screen**: it assumes the whole 100-year floodplain floods at once, which the Meramec, Missouri and Coldwater Creek don't do together. Method and caveats: [analysis-results.md](analysis-results.md), section 7.

## More results

- Isochrone walk queries return in 0.20 s or less in the database.
- 500,066 building footprints in hexagons about ⅓ mile across: 1,831 buildings per sq mi in the City vs. 723 in the County.
- The 457,247-edge routable network has no broken links or lost length. QC flags 40,309 dead ends (1,962 near misses), 56 crossings with no shared node and 784 one-way traps for review ([network-qc.md](network-qc.md)).
- The QGIS grid QC model also raises some extra flags beyond the 255 SQL findings; [qgis-grid-qc.md](qgis-grid-qc.md) explains them one by one. It is run by `scripts/qgis/run_grid_qc.py`.
- The hillshade is a "Terrain shading" toggle on the Flood Exposure and Power Grid maps.

## Stack and architecture

| Layer | Tools |
|---|---|
| Data | OpenStreetMap (Geofabrik), Overture Maps buildings, FEMA NFHL, Metro St. Louis GTFS, USGS NHD & 3DEP, Missouri DNR CSO, Census TIGER/Line |
| Database | PostgreSQL 18, PostGIS 3.6, pgRouting 4.0 |
| ETL | Python 3.11, GDAL/ogr2ogr, osm2pgsql, psycopg ([`etl/`](../etl/)) |
| Serving | pg_tileserv (vector tiles), FastAPI (isochrones and stats, [`api/`](../api/)) |
| Website | React 18, Vite 6, MapLibre GL JS 5 ([`web/`](../web/)) |
| Cartography | QGIS 3.44 LTR: Print Layout + Atlas, Graphical Modeler, PyQGIS ([`scripts/qgis/`](../scripts/qgis/)) |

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
| Terrain (hillshade, map book elevation profiles) | USGS 3DEP 10 m DEM, resampled by the 3DEP Elevation ImageServer from 1 m bare-earth lidar (`scripts/qgis/fetch_county_dem.py`) | Public domain | Retrieved Dec 11, 2026 |
| Urban drainage screening | USGS 3DEP Elevation ImageServer (1 m bare-earth LiDAR, 15 m grid) | Public domain | Pulled Dec 8, 2026 |
| Water | USGS National Hydrography Dataset, plus OpenStreetMap `natural=water` for park lakes NHD doesn't map | Public domain / ODbL | NHD downloaded Nov 2, 2026; OSM extract of Nov 1, 2026 |
| Power lines, substations, plants | OpenStreetMap `power=*` features (same extract, read with GDAL) | ODbL | Extract of Nov 1, 2026 |
| Transmission check only (not mapped) | HIFLD Electric Power Transmission Lines (public ArcGIS feature service) | None stated on the layer; U.S. government open data (HIFLD Open) | Data last edited Sep 5, 2023; downloaded Nov 23, 2026 |
| Label font | Noto Sans (Protomaps basemaps-assets) | SIL Open Font License | |

Map data © OpenStreetMap contributors. More detail is on the site's Methods page.
