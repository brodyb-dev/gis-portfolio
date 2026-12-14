# QGIS terrain layers (hillshade and contours)

County-wide terrain for QGIS maps, such as the map book of flood-exposed substations. The website
uses only the hillshade, as shade-only tiles rendered by `scripts/qgis/render_basemap.py --set
hillshade` (see [qgis-basemap.md](qgis-basemap.md)), which also writes a copy clipped to the study
boundary, `hillshade_multi_10m_study_area.tif`. The contours are QGIS-only.

## What gets built
| File | What it is |
|---|---|
| `data/raw/dem/county_3dep_10m_695360_4250240_752290_4310130.tif` | USGS 3DEP bare-earth DEM, 10 m, EPSG:26915, float32 meters, Cloud-Optimized GeoTIFF (DEFLATE), nodata -9999. Covers the study boundary (St. Louis City + County) plus 2 km. The numbers in the name are its bounding box. |
| `data/derived/terrain/hillshade_multi_10m.tif` | Multidirectional hillshade (GDAL `-multidirectional`, altitude 45, z-factor 1), Byte, Cloud-Optimized GeoTIFF |
| `data/derived/terrain/contours_10ft.gpkg` | Layer `contours_10ft`: 10 ft contours with `elev_m`, `elev_ft` and `is_index` (true every 50 ft). Lines shorter than 50 m are dropped, and the lines are simplified at 1 m. |
| `scripts/qgis/styles/hillshade_light.qml` | The hillshade style: shade only (flat ground and sunlit slopes are white, the darkest slopes `#9a9a9a`), 80% opacity, Multiply blend. White leaves whatever is underneath unchanged, so the hillshade can sit under the FEMA flood zones. |

Git ignores everything under `data/`; the scripts and the QML style are tracked.

Source: USGS 3D Elevation Program, 3DEPElevation ImageServer `exportImage` (the same request as
`etl/12_flood_context.py`), resampled by the service from the 1 m LiDAR with bilinear interpolation.
Downloaded 2026-12-11; the service's copyright text was dated November 24, 2026. Public domain.

## Rebuild
Needs QGIS 3.44 LTR (its Python has PyQGIS, GDAL and `requests`) and PostgreSQL running (the
bounding box comes from `core.study_boundary`). From the repo root in PowerShell:
```powershell
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\qgis\terrain.py
```
It downloads the DEM if it is missing (through `fetch_county_dem.py`), then builds the hillshade
and contours, and prints the checks below. Each step is skipped when its file already exists.
- `--force` rebuilds the hillshade and contours (about 30 s). It never re-downloads the DEM.
- `--preview C:\path\preview.png` also renders the hillshade and study boundary to a 1600 px PNG.
- Only the DEM: `scripts\qgis\fetch_county_dem.py`. The service allows at most 8,000 px per side,
  so the script fetches nine tiles of up to 2,500 x 2,500 cells (cached in
  `data/raw/dem/county_tiles_10m/`, so an interrupted download resumes) and mosaics them with GDAL.
  Downloading took about 2 minutes. To get a fresh copy, delete the county DEM and its tiles folder.

## Checks (2026-12-11 build)
- DEM: 5,693 x 5,989 cells at 10 m, 105.5 MB. Elevation min 32.0, max 289.5, mean 159.4 m;
  0.1st percentile 113.3 m, 1st percentile 119.0 m, median 155.4 m, 99th percentile 247.0 m.
  No nodata cells (3DEP covers the whole box).
- The few cells below about 110 m (about 18,000 of 34 million) are open-pit quarries, not errors:
  Maryland Heights (around -90.45, 38.75), Oakville/Telegraph Road (-90.28, 38.47), north of
  I-270 (-90.23, 38.83) and Columbia/Dupo, Illinois (-90.17, 38.54). Otherwise the range matches
  St. Louis: Mississippi floodplain around 115-125 m, upland ridges up to about 290 m.
- Hillshade: 5,693 x 5,989, values 1-237, no nodata at the edges, 25.2 MB.
- Contours: 49,825 lines, 160-940 ft, 100.0 MB. In 300 sampled lines, every `elev_m` lies within
  the DEM values around that spot, and every level is a whole multiple of 10 ft.

## Using it in QGIS
- Add the hillshade, then load the style: Layer Properties > Symbology > Style > Load Style >
  `scripts/qgis/styles/hillshade_light.qml`. In PyQGIS use `layer.loadNamedStyle(path)`.
- Draw the 10 ft contours only at large scales (about 1:24,000 or larger). On the flat
  Mississippi, Missouri and Meramec floodplains they pick up levees, road embankments and grading.
  At smaller scales show only `is_index` (50 ft) lines.
