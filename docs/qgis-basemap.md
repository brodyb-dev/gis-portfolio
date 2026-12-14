# QGIS raster basemap (Flood Exposure and Power Grid pages)

The Flood Exposure and Power Grid maps sit on a basemap rendered in QGIS as PNG tiles. The other map pages
(Transit Access, Building Density) keep the vector basemap that MapLibre draws in the browser.

## What gets rendered
`scripts/qgis/render_basemap.py` styles the PostGIS layers in code and renders them with the
QGIS Processing tool `native:tilesxyzdirectory`:

| Variant | Page | Look |
|---|---|---|
| `hydro` | Flood | warm paper, pale blue water with a shoreline, sage parks, cream motorways |
| `mono` | Utilities | grayscale, so the power lines and flood zones carry the color |

Each variant has two tile sets:
- **`base`**: background, land, parks, water and streams. The map draws it under the flood-zone fills.
- **`ref`**: roads by class (with casings), rail and the city/county line, on a transparent
  background. The map draws it above the fills, so roads stay crisp on top of the flood zones.

One more set is shared by both pages:
- **`hillshade`**: shade-only terrain from `data/derived/terrain/hillshade_multi_10m.tif` (USGS
  3DEP 10 m, see [qgis-terrain.md](qgis-terrain.md)). Flat and sunlit ground (hillshade value 180
  and up; flat ground is about 181) is fully transparent; shaded slopes are black with alpha rising
  to 0.55 at value 90 (`HILLSHADE_RAMP` in the script). MapLibre has no multiply blend, so the alpha
  is what darkens the basemap under it. The script first clips the hillshade to
  `core.study_boundary` (written to `data/derived/terrain/hillshade_multi_10m_study_area.tif`,
  rebuilt each run; the source file is only read), so the shading ends where the land fill does
  instead of at the straight edges of the source box. The map draws it directly on `base` and below the flood
  fills, so the zone colors stay true and the terrain shows faintly through them. Each page has a
  "Terrain shading" checkbox (sub-label "QGIS hillshade") with a Strength slider (MapLibre `raster-opacity`): on at 60%
  on Flood, off on Utilities. These tiles are saved as palette PNGs where palette index N is black
  at alpha N, with alpha rounded to multiples of 4 (`ALPHA_STEP`; about 30% smaller, under one gray
  level of difference on screen). Output: `web/public/qgis-tiles/hillshade/`.

Labels (streets, highways, towns, rivers, landmarks) stay live vector layers, so the Labels button
still works and text stays sharp. Tiles are 512 px at 192 DPI, shown at 256 px (sharp on HiDPI
screens), saved as 256-color PNGs. Zooms 8-12 cover the whole pannable area; zooms 13-15 cover the
study area. MapLibre enlarges the zoom-15 tiles when you zoom in further.

Output: `web/public/qgis-tiles/{variant}-{set}/{z}/{x}/{y}.png`. Git ignores this folder.

## Rebuild the tiles
Needs QGIS 3.44 LTR (it brings its own Python with PyQGIS and Pillow) and PostgreSQL running. From
the repo root in PowerShell:
```powershell
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\qgis\render_basemap.py
```
It takes a few minutes and prints the tile count, size and time per set. Rerunning overwrites the
same tiles. Options: `--variant hydro`, `--set ref` (or `--set hillshade` for only the terrain
tiles; it ignores `--variant`), `--test-zoom 14` (one zoom into a temp folder
with a red debug label showing the computed zoom and scale), `--project-only`.

Rerender after a change to the basemap data (an ETL rerun of roads, water or parks) or to the
styles in the script. If you change the extents or zooms, delete `web/public/qgis-tiles/` first so
old tiles don't linger.

## Deploying
Vite copies everything in `web/public/` into `web/dist/` during `npm run build`, so **render the
tiles first, then build**. The tiles then ship as plain static files with the rest of the site
(Caddy serves them; no tile server needed).

## Opening the styled project in QGIS
The script also saves `scripts/qgis/basemap.qgz`: one group per variant and set, in EPSG:3857.
The layer connections name only the database (`stl_gis`), never a user or password. When you open
the project, QGIS asks for the database user name and password; or start QGIS from a shell where
`PGHOST`, `PGUSER` and `PGPASSWORD` are set. Edits made in QGIS desktop are not used by the
script, which rebuilds the styles in code each run; copy any change you like back into the
palette tables in the script.

## Terrain (hillshade and contours)
County-wide 3DEP terrain for QGIS print maps is built by `scripts/qgis/terrain.py`; see
[qgis-terrain.md](qgis-terrain.md). The website's `hillshade` tile set is rendered from the same
hillshade file, so rerun `render_basemap.py --set hillshade` after rebuilding it.
