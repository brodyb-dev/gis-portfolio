# Local setup (Windows)

How to set up the project on Windows with native installers (no Docker).
Versions were confirmed on 2026-11-02 with `scripts/m1-verify.ps1`.

Paths below (`A:\gis-portfolio`, `A:\gis-tools`, `A:\PostGRE_Data`) are this machine's examples, not
requirements. Clone and install wherever you like, then point `.env` at your tools with `PG_BIN`,
`OSM2PGSQL` and `PG_TILESERV` (see `.env.example`). The scripts find the repo from their own location.

## Confirmed versions
| Component | Version | Location (this machine) |
|---|---|---|
| PostgreSQL | 18.6 (x86_64-windows, msvc) | `C:\Program Files\PostgreSQL\18`, data dir `A:\PostGRE_Data` |
| PostGIS | 3.6.2 (GEOS 3.14.1dev, PROJ 8.2.1) | Stack Builder bundle |
| pgRouting | 4.0.1 | Stack Builder bundle |
| GDAL / ogr2ogr | 3.9.2 (no PostgreSQL driver; ETL writes PGDUMP into `psql`) | `C:\Program Files\PostgreSQL\18\bin` (not on `PATH`) |
| osm2pgrouting | bundled with PostGIS | `C:\Program Files\PostgreSQL\18\bin` |
| osm2pgsql | 2.3.1 (Libosmium 2.23.1, PROJ 9.8.1, Lua 5.5.0) | `A:\gis-tools\osm2pgsql\osm2pgsql-bin\` |
| pg_tileserv | "latest" snapshot build, dated 2025-12-11 (it reports no version number) | `A:\gis-tools\pg_tileserv\` |
| Website packages | React 18.3.1, React Router 6.30.1, MapLibre GL JS 5.6.0, Vite 6.3.5 (Node.js 20.12.2, npm 10.5.0) | `web\node_modules\` |
| QGIS | 3.44.15 LTR (map book, grid QC model, terrain and raster basemap tiles; its own Python with PyQGIS and Pillow) | `C:\Program Files\QGIS 3.44.15` |
| Python packages | fastapi 0.162.0, psycopg 3.3.6, psycopg-pool 3.3.3, uvicorn 0.54.0, python-dotenv 1.2.4, requests 2.34.2, overturemaps 1.0.2, pyarrow 26.0.0 | `.venv\` |

## Steps
1. **PostgreSQL 18:** install it with the EDB Windows installer. Use port 5432; the data directory can go anywhere (this machine uses `A:\PostGRE_Data`).
   The service name is `postgresql-x64-18`.
2. **PostGIS bundle:** in Stack Builder, choose Spatial Extensions → PostGIS 3.6 bundle. It includes pgRouting and GDAL/ogr2ogr.
3. **osm2pgsql and pg_tileserv:** download the Windows zips and unzip them anywhere (this machine uses `A:\gis-tools\`).
4. **Python environment:**
   ```powershell
   cd A:\gis-portfolio   # your clone of the repo
   py -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
5. **Connection settings:** copy `.env.example` to `.env` and set `PGPASSWORD`. If your PostgreSQL bin folder,
   osm2pgsql or pg_tileserv aren't at the defaults shown there, set `PG_BIN`, `OSM2PGSQL` and `PG_TILESERV`.
   Git ignores `.env`, so never commit it.
6. **Database and extensions:** run the verify script. It checks the tool versions, creates `stl_gis` if it's missing, and enables
   `postgis` and `pgrouting`. You can run it again safely.
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\m1-verify.ps1
   ```
   It saves a report to `data\m1-verify.txt` (git-ignored). The password is never printed.
7. **Load the data:** this downloads every source into `data\raw\` (about 600 MB, cached) and builds the
   `raw` and `core` schemas plus the display-only `basemap` reference layers, builds the routable network (`net` schema, about 1 minute), runs the
   analyses in `db\analysis\` (`analysis` schema, about 1.5 minutes, writes `docs\analysis-results.md`),
   then writes `docs\data-qc.md` and `docs\network-qc.md`. A first run takes about 15 minutes, mostly the FEMA
   service. Rerunning is safe.
   ```powershell
   .venv\Scripts\python etl\run_all.py
   ```
8. **Website packages:** needs Node.js 20 or newer (confirmed with 20.12.2; Vite is pinned to 6.x because Vite 7 needs Node 20.19+).
   ```powershell
   cd web
   npm install
   ```
9. **Start everything:** this checks PostgreSQL, refreshes the read-only web roles, then starts
   pg_tileserv (map layers, http://localhost:7800), the API (http://localhost:8000, docs at `/docs`) and the
   website (**http://localhost:5173**). Press Ctrl+C to stop everything; logs are in `logs\`. Add `-NoWeb` to skip the website.
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
   ```
   The first run creates two database roles, `tiles_reader` and `api_reader`, and saves random passwords
   for them to `.env` (`TILES_DB_PASSWORD`, `API_DB_PASSWORD`). To check the running services, run
   `.venv\Scripts\python scripts\m5_verify.py` in a second shell; it writes `docs\serving-check.md`.
10. **QGIS basemap tiles (Flood and Utilities pages):** install QGIS 3.44 LTR, then render the tiles
    into `web\public\qgis-tiles\` (git-ignored). Render before `npm run build`, which copies them into `web\dist\`.
    Details in [qgis-basemap.md](qgis-basemap.md).
    ```powershell
    & "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\qgis\render_basemap.py
    ```

## Quirks of the bundled tools
- The PostGIS bundle's GDAL has no PostgreSQL driver and can't read snappy-compressed Parquet. `etl/common.py`
  pipes `ogr2ogr -f PGDUMP` into `psql`, and `etl/03_buildings.py` rewrites the Overture file uncompressed.
- That GDAL uses PROJ 8 (`share\contrib\postgis-3.6\proj`). osm2pgsql ships PROJ 9 with its own `proj.db`.
  `etl/common.py` sets `PROJ_DATA` separately for each tool.
- metrostlouis.org returns 403 to non-browser user agents, so the GTFS download sends a browser one.

## Conventions
- Study area: St. Louis City + St. Louis County (FIPS 29510, 29189).
- Analysis CRS: EPSG:26915 (NAD83 / UTM 15N).
- Project data can go on any local drive.
