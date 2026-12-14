"""Terrain layers for QGIS maps: a multidirectional hillshade and 10 ft contours, county-wide.

Input: the 10 m USGS 3DEP DEM from fetch_county_dem.py (downloaded first if missing).
Outputs (git-ignored, rebuildable), all EPSG:26915:
  data/derived/terrain/hillshade_multi_10m.tif   Byte hillshade, Cloud-Optimized GeoTIFF
  data/derived/terrain/contours_10ft.gpkg        layer contours_10ft: elev_m, elev_ft, is_index (every 50 ft)
Style: scripts/qgis/styles/hillshade_light.qml (pale "shade only" greys, Multiply blend, so it can
sit under the FEMA flood zones without muddying them).

Each output is skipped if it already exists; --force rebuilds them. --preview PNG also renders the
hillshade and the study boundary to a PNG for a visual check.

Run with the QGIS Python, from the repo root, with PostgreSQL running:
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\terrain.py
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\terrain.py --preview %TEMP%\\hillshade.png
"""
import argparse
import tempfile
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr

from fetch_county_dem import NODATA, fetch_county_dem, log
from render_basemap import REPO, pg_layer, start_qgis

from qgis.core import (  # noqa: E402
    QgsColorRampShader, QgsFillSymbol, QgsMapRendererParallelJob, QgsMapSettings, QgsRasterLayer,
    QgsRasterShader, QgsRuleBasedRenderer, QgsSimpleLineSymbolLayer, QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtCore import QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor, QPainter  # noqa: E402

# --- Config -----------------------------------------------------------------------------------
OUT_DIR = REPO / 'data' / 'derived' / 'terrain'
HILLSHADE = OUT_DIR / 'hillshade_multi_10m.tif'
CONTOURS = OUT_DIR / 'contours_10ft.gpkg'
CONTOUR_LAYER = 'contours_10ft'
STYLE = REPO / 'scripts' / 'qgis' / 'styles' / 'hillshade_light.qml'

FT = 0.3048                 # meters per international foot (3DEP heights are meters)
CONTOUR_FT = 10             # contour interval
INDEX_FT = 50               # every 5th line is an index contour
MIN_CONTOUR_M = 50          # drop lines shorter than 5 cells: tiny loops from LiDAR micro-relief
SIMPLIFY_M = 1.0            # Douglas-Peucker tolerance for the contour lines (a tenth of a cell)

# Hillshade look ("shade only"): the darkest slopes get SHADE_DARK, flat ground and sunlit slopes
# get white. With the Multiply blend mode white leaves whatever is underneath unchanged, so only
# the shadowed side of slopes tints the map. Kept pale on purpose: the flood zones go on top.
SHADE_DARK = '#9a9a9a'
SHADE_PERCENTILE = 1        # the hillshade value this low percentile maps to SHADE_DARK
OPACITY = 0.8
PAPER = '#f7f6f2'           # same land color as the hydro basemap
BOUNDARY = '#5c626b'        # same gray as the mono basemap county line
PREVIEW_WIDTH = 1600

gdal.UseExceptions()


def run_alg(alg_id, params):
    """Run a Processing algorithm and return its result dict."""
    import processing
    from qgis.core import QgsProcessingFeedback
    return processing.run(alg_id, params, feedback=QgsProcessingFeedback())


# --- Build -------------------------------------------------------------------------------------


def make_hillshade(dem, dest, z_factor=1.0):
    """Multidirectional hillshade as a COG. z-factor 1 = true relief (ground units and heights are
    both meters); the atlas map book uses 1.5 to lift the low St. Louis bluffs a little."""
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / 'hillshade.tif'
        run_alg('gdal:hillshade', {
            'INPUT': str(dem), 'BAND': 1, 'Z_FACTOR': z_factor, 'SCALE': 1.0,
            'ALTITUDE': 45.0, 'MULTIDIRECTIONAL': True,   # light from several azimuths, no "flip"
            'COMPUTE_EDGES': True,   # shade the outermost cells too, instead of leaving them nodata
            'OUTPUT': str(raw),
        })
        part = dest.with_name(dest.name + '.part')
        gdal.Translate(str(part), str(raw), format='COG',
                       creationOptions=['COMPRESS=DEFLATE', 'PREDICTOR=2', 'BLOCKSIZE=512',
                                        'RESAMPLING=AVERAGE', 'NUM_THREADS=ALL_CPUS'])
    part.replace(dest)


def make_contours(dem, dest):
    """10 ft contours from the meter DEM: elevation in meters and feet, an index flag, no short bits."""
    # Intermediate results go to Processing's own temp folder (TEMPORARY_OUTPUT), which QGIS
    # cleans up on exit. (A tempfile folder fails here: Processing keeps the GeoPackage open.)
    raw = run_alg('gdal:contour', {
        'INPUT': str(dem), 'BAND': 1, 'FIELD_NAME': 'elev_m',
        'INTERVAL': CONTOUR_FT * FT, 'OFFSET': 0.0,   # levels fall on whole multiples of 10 ft
        'IGNORE_NODATA': False, 'CREATE_3D': False,
        'OUTPUT': 'TEMPORARY_OUTPUT',
    })['OUTPUT']
    elev_ft = f'round("elev_m" / {FT})'
    with_fields = run_alg('native:refactorfields', {
        'INPUT': raw,
        'FIELDS_MAPPING': [  # type: 6 = double, 2 = integer, 1 = boolean
            {'name': 'elev_m', 'type': 6, 'length': 0, 'precision': 3, 'expression': 'round("elev_m", 3)'},
            {'name': 'elev_ft', 'type': 2, 'length': 0, 'precision': 0, 'expression': elev_ft},
            {'name': 'is_index', 'type': 1, 'length': 0, 'precision': 0,
             'expression': f'{elev_ft} % {INDEX_FT} = 0'},
        ],
        'OUTPUT': 'TEMPORARY_OUTPUT',
    })['OUTPUT']
    # gdal_contour puts a vertex at every cell edge it crosses; a 1 m Douglas-Peucker pass drops
    # the near-collinear ones (about half), invisible at map-book scales.
    simpler = run_alg('native:simplifygeometries', {
        'INPUT': with_fields, 'METHOD': 0, 'TOLERANCE': SIMPLIFY_M, 'OUTPUT': 'TEMPORARY_OUTPUT',
    })['OUTPUT']
    part = dest.with_name(dest.stem + '_part.gpkg')
    part.unlink(missing_ok=True)  # leftover of an interrupted run of this script
    run_alg('native:extractbyexpression', {
        'INPUT': simpler, 'EXPRESSION': f'length($geometry) >= {MIN_CONTOUR_M}',  # planar meters
        'OUTPUT': f'ogr:dbname=\'{part}\' table="{CONTOUR_LAYER}" (geom)',
    })
    part.replace(dest)


# --- Checks ------------------------------------------------------------------------------------


def raster_stats(path, nodata=NODATA, edge_cells=10):
    """Size, dims and value stats of a one-band raster; nodata counted overall and in the interior."""
    ds = gdal.Open(str(path))
    a = ds.GetRasterBand(1).ReadAsArray()
    missing = (a == nodata) | np.isnan(a) if a.dtype.kind == 'f' else (a == nodata)
    interior = missing[edge_cells:-edge_cells, edge_cells:-edge_cells]
    valid = a[~missing].astype('float64')
    return {
        'path': path, 'mb': path.stat().st_size / 1e6, 'width': ds.RasterXSize, 'height': ds.RasterYSize,
        'cell': ds.GetGeoTransform()[1], 'min': valid.min(), 'max': valid.max(), 'mean': valid.mean(),
        'p': np.percentile(valid, [0.1, 1, 50, 99]), 'nodata': int(missing.sum()),
        'nodata_interior': int(interior.sum()),
    }


def report_dem(stats):
    """Print the DEM stats and warn if they fall outside the expected St. Louis range."""
    s = stats
    log(f"DEM {s['path'].relative_to(REPO)}: {s['width']} x {s['height']} @ {s['cell']:g} m, {s['mb']:.1f} MB")
    log(f"  elevation min {s['min']:.1f}  max {s['max']:.1f}  mean {s['mean']:.1f} m; "
        f"p0.1/p1/p50/p99 = {' / '.join(f'{v:.1f}' for v in s['p'])} m")
    log(f"  nodata cells: {s['nodata']} ({s['nodata_interior']} more than 10 cells from the edge)")
    if s['nodata_interior']:
        log('  WARNING: nodata inside the DEM, not only at the edges')
    if not (100 <= s['p'][0] and s['p'][-1] <= 300):
        log('  WARNING: elevations outside the expected ~115-280 m')
    if s['min'] < 100:
        log('  note: the few cells below 100 m are open-pit quarries (see docs/qgis-terrain.md)')


def report_contours(path):
    """Print the contour count, the elevation range in feet and the file size."""
    ds = ogr.Open(str(path))
    layer = ds.GetLayerByName(CONTOUR_LAYER)
    result = ds.ExecuteSQL(f'SELECT MIN(elev_ft) AS lo, MAX(elev_ft) AS hi FROM {CONTOUR_LAYER}')
    row = result.GetNextFeature()
    lo, hi = row.GetField('lo'), row.GetField('hi')
    ds.ReleaseResultSet(result)
    log(f'contours {path.relative_to(REPO)}: {layer.GetFeatureCount()} lines, {lo}-{hi} ft, '
        f'{path.stat().st_size / 1e6:.1f} MB')


# --- Style and preview -------------------------------------------------------------------------


def hillshade_layer(path):
    """The hillshade as a QGIS layer in the pale shade-only style; also saves the style as QML."""
    layer = QgsRasterLayer(str(path), 'Hillshade (3DEP 10 m, multidirectional)')
    if not layer.isValid():
        raise RuntimeError(f'Could not open {path}')
    ds = gdal.Open(str(path))  # keep a name for it: GDAL frees the band if the dataset is gone
    values = ds.GetRasterBand(1).ReadAsArray()
    values = values[values > 0]                    # 0 is the hillshade's nodata
    dark, flat = np.percentile(values, [SHADE_PERCENTILE, 50])  # most of the county is near-flat
    shader_fn = QgsColorRampShader(float(dark), 255.0)
    shader_fn.setColorRampType(QgsColorRampShader.Type.Interpolated)
    shader_fn.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(float(dark), QColor(SHADE_DARK), 'shadow'),
        QgsColorRampShader.ColorRampItem(float(flat), QColor('#ffffff'), 'flat'),
        QgsColorRampShader.ColorRampItem(255.0, QColor('#ffffff'), 'sunlit'),
    ])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(shader_fn)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader))
    layer.renderer().setOpacity(OPACITY)
    layer.setBlendMode(QPainter.CompositionMode.CompositionMode_Multiply)
    STYLE.parent.mkdir(parents=True, exist_ok=True)
    layer.saveNamedStyle(str(STYLE))
    log(f'hillshade style: shadow {dark:.0f} -> {SHADE_DARK}, flat {flat:.0f} -> white; '
        f'saved {STYLE.relative_to(REPO)}')
    return layer


def boundary_layer():
    """Study-area outline (City + County) as a thin solid gray line."""
    layer = pg_layer('core.study_boundary', 'Study area')
    outline = QgsSimpleLineSymbolLayer(QColor(BOUNDARY), 0.5)  # mm
    root = QgsRuleBasedRenderer.Rule(None)
    root.appendChild(QgsRuleBasedRenderer.Rule(QgsFillSymbol([outline]), label='study area'))
    layer.setRenderer(QgsRuleBasedRenderer(root))
    return layer


def render_preview(hillshade, dest, width=PREVIEW_WIDTH):
    """Render hillshade + study boundary over the paper color to a PNG `width` px wide."""
    shade = hillshade_layer(hillshade)
    boundary = boundary_layer()
    extent = shade.extent()
    height = round(width * extent.height() / extent.width())
    settings = QgsMapSettings()
    settings.setLayers([boundary, shade])            # top first
    settings.setDestinationCrs(shade.crs())
    settings.setExtent(extent)
    settings.setOutputSize(QSize(width, height))
    settings.setBackgroundColor(QColor(PAPER))
    job = QgsMapRendererParallelJob(settings)
    job.start()
    job.waitForFinished()
    dest.parent.mkdir(parents=True, exist_ok=True)
    job.renderedImage().save(str(dest), 'PNG')
    log(f'preview {dest} ({width} x {height} px)')


# --- Main --------------------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--force', action='store_true', help='rebuild hillshade and contours')
    parser.add_argument('--preview', type=Path, help='also render a preview PNG to this path')
    args = parser.parse_args()

    app = start_qgis()
    try:
        dem = fetch_county_dem()
        report_dem(raster_stats(dem))
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        for dest, build in ((HILLSHADE, make_hillshade), (CONTOURS, make_contours)):
            if dest.exists() and not args.force:
                log(f'exists, skipped (use --force to rebuild): {dest.relative_to(REPO)}')
            else:
                log(f'building {dest.relative_to(REPO)}')
                build(dem, dest)
        hs = raster_stats(HILLSHADE, nodata=0)
        log(f"hillshade {HILLSHADE.relative_to(REPO)}: {hs['width']} x {hs['height']}, {hs['mb']:.1f} MB, "
            f"values {hs['min']:.0f}-{hs['max']:.0f}, nodata (0) cells {hs['nodata']}")
        report_contours(CONTOURS)
        if args.preview:
            render_preview(HILLSHADE, args.preview)
    finally:
        app.exitQgis()


if __name__ == '__main__':
    main()
