"""Download a 10 m USGS 3DEP DEM for the whole study area (St. Louis City + County).

Groundwork for the QGIS terrain layers (scripts/qgis/terrain.py). Uses the same 3DEP exportImage
request as fetch_dem() in etl/12_flood_context.py, but at 10 m and for the study boundary plus a
2 km buffer. The area is too big to ask for comfortably in one image (the service allows 8,000 px
per side), so it is fetched in tiles of TILE_PX cells and mosaicked with GDAL into one compressed,
Cloud-Optimized GeoTIFF:

  data/raw/dem/county_3dep_10m_<xmin>_<ymin>_<xmax>_<ymax>.tif   (EPSG:26915, float32 meters)

Cached: if that file exists the script only prints its path. Tiles are cached too
(data/raw/dem/county_tiles_10m/), so an interrupted run resumes where it stopped.

Run with the QGIS Python (it has GDAL), from the repo root, with PostgreSQL running:
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\fetch_county_dem.py
"""
import math
import sys
import time

import requests
from osgeo import gdal

# render_basemap loads .env and starts QGIS the same way this script needs to; reuse it.
from render_basemap import REPO, pg_layer, start_qgis

# --- Config -----------------------------------------------------------------------------------
DEM_EXPORT = 'https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage'
SRID = 26915            # NAD83 / UTM zone 15N, meters (same as the database)
CELL_M = 10             # 10 m grid resampled by the service from 3DEP 1 m bare-earth LiDAR
BUFFER_M = 2000         # past the study boundary, so hillshade and contours don't stop at the edge
TILE_PX = 2500          # cells per tile side (service maximum is 8,000)
NODATA = -9999.0
DEM_DIR = REPO / 'data' / 'raw' / 'dem'
TILE_DIR = DEM_DIR / 'county_tiles_10m'
USER_AGENT = 'gis-portfolio-etl/0.1'

gdal.UseExceptions()


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def study_bbox_26915(buffer_m=BUFFER_M, cell=CELL_M):
    """(xmin, ymin, xmax, ymax) of core.study_boundary plus a buffer, snapped outwards to the grid.

    Same snapping as load_urban_drainage() in etl/12_flood_context.py, so cell edges fall on
    whole multiples of the cell size.
    """
    layer = pg_layer('core.study_boundary', 'Study area')
    boxes = [f.geometry().boundingBox() for f in layer.getFeatures()]
    if not boxes:
        sys.exit('core.study_boundary is empty. Run etl/01_boundaries.py first.')
    xmin = min(b.xMinimum() for b in boxes) - buffer_m
    ymin = min(b.yMinimum() for b in boxes) - buffer_m
    xmax = max(b.xMaximum() for b in boxes) + buffer_m
    ymax = max(b.yMaximum() for b in boxes) + buffer_m
    return (math.floor(xmin / cell) * cell, math.floor(ymin / cell) * cell,
            math.ceil(xmax / cell) * cell, math.ceil(ymax / cell) * cell)


def tile_boxes(bbox, cell=CELL_M, tile_px=TILE_PX):
    """Split bbox into tiles of at most tile_px x tile_px cells (the last row/column is smaller)."""
    xmin, ymin, xmax, ymax = bbox
    step = cell * tile_px
    tiles = []
    for y0 in range(ymin, ymax, step):
        for x0 in range(xmin, xmax, step):
            tiles.append((x0, y0, min(x0 + step, xmax), min(y0 + step, ymax)))
    return tiles


def fetch_tile(box, tries=4):
    """Download one tile as a float32 GeoTIFF (cached). Same request as fetch_dem() in etl/12."""
    xmin, ymin, xmax, ymax = box
    dest = TILE_DIR / f'tile_{xmin}_{ymin}_{xmax}_{ymax}.tif'
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    params = {
        'bbox': f'{xmin},{ymin},{xmax},{ymax}',
        'bboxSR': SRID, 'imageSR': SRID,
        'size': f'{(xmax - xmin) // CELL_M},{(ymax - ymin) // CELL_M}',
        'format': 'tiff', 'pixelType': 'F32',
        'interpolation': 'RSP_BilinearInterpolation',
        'f': 'image',
    }
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(DEM_EXPORT, params=params, timeout=300, headers={'User-Agent': USER_AGENT})
            r.raise_for_status()
            if r.content[:2] not in (b'II', b'MM'):  # an error comes back as JSON/HTML, not a TIFF
                raise RuntimeError(f'3DEP export did not return a TIFF: {r.text[:200]}')
            break
        except (requests.RequestException, RuntimeError) as e:
            if attempt == tries:
                raise
            log(f'  tile {dest.name} failed ({str(e)[:120]}); retry {attempt}/{tries - 1}')
            time.sleep(10 * attempt)
    tmp = dest.with_suffix('.tif.part')
    tmp.write_bytes(r.content)
    tmp.replace(dest)
    return dest


def check_tile(path, box):
    """Fail if a tile isn't on the expected grid (wrong cell size or origin)."""
    ds = gdal.Open(str(path))
    x0, dx, _, y0, _, dy = ds.GetGeoTransform()
    if abs(dx - CELL_M) > 0.01 or abs(dy + CELL_M) > 0.01 or abs(x0 - box[0]) > 0.5 or abs(y0 - box[3]) > 0.5:
        raise RuntimeError(f'{path.name} is off-grid: origin ({x0}, {y0}), cell ({dx}, {dy})')


def mosaic(tiles, bbox, dest):
    """Mosaic the tiles into one Cloud-Optimized GeoTIFF (DEFLATE, float predictor, overviews)."""
    vrt = TILE_DIR / 'mosaic.vrt'
    xmin, ymin, xmax, ymax = bbox
    gdal.BuildVRT(str(vrt), [str(t) for t in tiles], outputBounds=(xmin, ymin, xmax, ymax),
                  xRes=CELL_M, yRes=CELL_M, outputSRS=f'EPSG:{SRID}', VRTNodata=NODATA)
    tmp = dest.with_suffix('.tif.part')
    gdal.Translate(str(tmp), str(vrt), format='COG', outputSRS=f'EPSG:{SRID}', noData=NODATA,
                   creationOptions=['COMPRESS=DEFLATE', 'PREDICTOR=FLOATING_POINT', 'LEVEL=9',
                                    'BLOCKSIZE=512', 'RESAMPLING=AVERAGE', 'NUM_THREADS=ALL_CPUS'])
    tmp.replace(dest)


def fetch_county_dem():
    """Return the path of the county DEM, downloading and mosaicking it first if needed.

    Needs a running QgsApplication (for the PostGIS layer). Don't exit QGIS before the GDAL work:
    exitQgis() unregisters GDAL's drivers ("No driver registered").
    """
    bbox = study_bbox_26915()
    dest = DEM_DIR / f'county_3dep_{CELL_M}m_{bbox[0]}_{bbox[1]}_{bbox[2]}_{bbox[3]}.tif'
    if dest.exists() and dest.stat().st_size > 0:
        log(f'cached: {dest.relative_to(REPO)} ({dest.stat().st_size / 1e6:.1f} MB)')
        return dest

    TILE_DIR.mkdir(parents=True, exist_ok=True)
    boxes = tile_boxes(bbox)
    w, h = (bbox[2] - bbox[0]) // CELL_M, (bbox[3] - bbox[1]) // CELL_M
    log(f'bbox {bbox} (EPSG:{SRID}) = {w} x {h} cells @ {CELL_M} m, {len(boxes)} tiles')
    tiles = []
    for i, box in enumerate(boxes, 1):
        path = fetch_tile(box)
        check_tile(path, box)
        tiles.append(path)
        log(f'  tile {i}/{len(boxes)}: {path.name} ({path.stat().st_size / 1e6:.1f} MB)')
    mosaic(tiles, bbox, dest)
    log(f'saved {dest.relative_to(REPO)} ({dest.stat().st_size / 1e6:.1f} MB)')
    return dest


def main():
    app = start_qgis()
    try:
        fetch_county_dem()
    finally:
        app.exitQgis()


if __name__ == '__main__':
    main()
