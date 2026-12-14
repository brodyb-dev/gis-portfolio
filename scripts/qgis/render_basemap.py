"""Render the QGIS raster basemap for the Flood and Utilities pages as XYZ PNG tiles.

Two color variants (hydro for Flood, mono for Utilities) x two tile sets each:
  base  background, land, parks, water, streams       (MapLibre draws it below the thematic fills)
  ref   transparent roads by class, rail, county line  (MapLibre draws it above the fills)
plus one set shared by both pages:
  hillshade  shade-only terrain from the USGS 3DEP 10 m hillshade: flat and sunlit ground is fully
             transparent, shaded slopes are black with alpha up to 0.55 (MapLibre has no multiply
             blend, so the alpha is what darkens the basemap under it)
The design (palettes, line widths, zooms) is described in docs/qgis-basemap.md.

Run with the QGIS Python (it has PyQGIS), from the repo root:
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\render_basemap.py
Options:
  --variant hydro|mono   only one variant (default: both)
  --set base|ref|hillshade  only one tile set (default: all three; hillshade ignores --variant)
  --test-zoom 10         render one zoom into the scratch folder with a debug label (scale check)
  --project-only         only save scripts/qgis/basemap.qgz, render nothing

Credentials: the PG* settings in .env are put into this process's environment, where libpq (used
by QGIS's PostgreSQL provider) reads them. Layer URIs only name the database, so neither the saved
project nor its styles contain a user name or password.
"""
import argparse
import math
import os
import shutil
import sys
import time
from pathlib import Path

# --- Config -----------------------------------------------------------------------------------
REPO = Path(__file__).resolve().parents[2]
ENV_FILE = REPO / '.env'
OUT_DIR = REPO / 'web' / 'public' / 'qgis-tiles'           # {variant}-{set}/{z}/{x}/{y}.png
PROJECT_FILE = REPO / 'scripts' / 'qgis' / 'basemap.qgz'
TEST_DIR = Path(os.environ.get('TEMP', REPO / 'logs')) / 'qgis-tile-test'

TILE_PX = 512          # rendered tile size; MapLibre shows them at tileSize 256 (sharp on HiDPI)
DPI = 192              # 2 x 96, so 512-px tiles cover the same ground as 256-px tiles at 96 DPI
METATILE = 4           # render 4x4 tiles at once so dashes and casings don't break at tile edges
QUANTIZE = True        # save tiles as 256-color PNGs (2.5-5x smaller on disk; see quantize_tiles)

# Same boxes as web/src/config.js (lon/lat): MAX_BOUNDS at low zooms, STUDY_BOUNDS when zoomed in.
MAX_BOUNDS = (-91.15, 38.2, -89.7, 39.1)
STUDY_BOUNDS = (-90.74, 38.383, -90.114, 38.9)
RENDER_PLAN = [(MAX_BOUNDS, 8, 12), (STUDY_BOUNDS, 13, 15)]

# Hillshade (built by scripts/qgis/terrain.py, docs/qgis-terrain.md). Flat ground in it is about 181
# (median 181, quartiles 175-184), so 180 and brighter is fully transparent. Below that the shade
# darkens to black at alpha 0.55 by value 90 (about the 0.5th percentile, the steepest bluffs).
HILLSHADE_FILE = REPO / 'data' / 'derived' / 'terrain' / 'hillshade_multi_10m.tif'
HILLSHADE_CLIPPED = REPO / 'data' / 'derived' / 'terrain' / 'hillshade_multi_10m_study_area.tif'  # made here
HILLSHADE_RAMP = [(90, 0.55), (150, 0.25), (180, 0.0)]   # (hillshade value, alpha of black)
HILLSHADE_KEY = ('terrain', 'hillshade')                  # its group in the project; tiles go to hillshade/
ALPHA_STEP = 4  # round the tile alpha to multiples of 4: about 30% smaller, under 1 gray level on screen

# Web Mercator scale at zoom 0 for a 256-px tile at 96 DPI (0.2646 mm per pixel).
SCALE_Z0 = 591657527.59
MM_PER_PX = 25.4 / 96  # widths are given in 96-DPI pixels and set in mm, so DPI 192 doubles them

# --- Palettes, one table per variant ---------------------------------------
PALETTES = {
    'hydro': {
        'outside': '#e4e0d7', 'land': '#f7f6f2',
        'water': '#dce6ed', 'shoreline': '#8aa6ba', 'stream': '#bccad4',  # pale stream: stays under the flood fills
        'park': '#e1e8d3', 'golf': '#e6ecdb', 'cemetery': '#e6e8de',
        'motorway': ('#fbf3dc', '#a39a8c'), 'major': ('#ffffff', '#b8b2a8'),
        'minor': ('#ffffff', '#cdc7bd'), 'local': ('#ffffff', '#dcd6cc'),
        'service': '#e3ded5', 'rail': '#8f897f', 'county': '#7a7268',
    },
    'mono': {  # = MONO_BASEMAP in web/src/pages/Utilities.jsx
        'outside': '#e5e7ea', 'land': '#f9fafb',
        'water': '#d5d9de', 'shoreline': None, 'stream': '#c9cfd6',
        'park': '#eceef0', 'golf': '#eceef0', 'cemetery': '#eceef0',
        'motorway': ('#e6e8ec', '#9fa6b0'), 'major': ('#ffffff', '#c2c7ce'),
        'minor': ('#ffffff', '#d4d8dd'), 'local': ('#ffffff', '#e2e5e9'),
        'service': '#e0e3e7', 'rail': '#a5aab2', 'county': '#5c626b',
    },
}

# Road classes, low to high so major roads draw on top. `base` is the same number that
# roadWidth()/caseWidth() use in web/src/map/basemap.js, so raster and vector pages match.
ROADS = [
    {'id': 'local', 'classes': ['local'], 'minzoom': 13, 'base': 0.8},
    {'id': 'minor', 'classes': ['secondary', 'tertiary'], 'minzoom': 11, 'base': 1.1},
    {'id': 'major', 'classes': ['primary', 'trunk'], 'minzoom': 0, 'base': 1.5},
    {'id': 'motorway', 'classes': ['motorway'], 'minzoom': 0, 'base': 2.0},
]
SERVICE = {'minzoom': 14, 'base': 0.4}
SHORELINE_MINZOOM = 12
STREAM_MINZOOM = 11
RAIL_MINZOOM = 11

# --- Environment and QGIS start-up -------------------------------------------------------------


def load_env(path):
    """Copy KEY=VALUE lines from .env into os.environ (values are never printed)."""
    if not path.exists():
        sys.exit(f'No .env file at {path}. Copy .env.example to .env first (docs/setup.md).')
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env(ENV_FILE)  # before QGIS starts, so libpq sees PGHOST/PGUSER/PGPASSWORD

from qgis.core import (  # noqa: E402  (QGIS imports must follow the environment set-up)
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsDataSourceUri, QgsFillSymbol,
    QgsLineSymbol, QgsPalLayerSettings, QgsProject, QgsProperty, QgsRuleBasedRenderer,
    QgsSimpleFillSymbolLayer, QgsSimpleLineSymbolLayer, QgsSymbolLayer, QgsTextFormat,
    QgsVectorLayer, QgsVectorLayerSimpleLabeling, QgsFeature, QgsGeometry, QgsPointXY,
)
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402


def start_qgis():
    """Start a headless QgsApplication and the Processing framework."""
    app = QgsApplication([], False)
    app.initQgis()
    sys.path.append(str(Path(QgsApplication.prefixPath()) / 'python' / 'plugins'))
    from processing.core.Processing import Processing
    Processing.initialize()
    return app


# --- Zoom-dependent sizes ----------------------------------------------------------------------

# QGIS has no @zoom for an ordinary map, so derive it from the scale. Checked with --test-zoom.
ZOOM_EXPR = f'log(2, {SCALE_Z0} / @map_scale)'


def scale_at(zoom):
    """Map scale denominator at a (possibly fractional) Web Mercator zoom."""
    return SCALE_Z0 / 2 ** zoom


def interp(stops, base=1.0):
    """A QGIS expression that matches MapLibre's ['interpolate', ['exponential', base], ['zoom'], ...].

    `stops` is [(zoom, value), ...]; base 1 is linear. Below/above the stops the end value holds.
    The result is in 96-DPI pixels.
    """
    parts = [f'WHEN @z <= {stops[0][0]} THEN {stops[0][1]}']
    for (z0, v0), (z1, v1) in zip(stops, stops[1:]):
        if base == 1:
            t = f'(@z - {z0}) / {z1 - z0}'
        else:
            t = f'({base} ^ (@z - {z0}) - 1) / ({base ** (z1 - z0) - 1:.6f})'
        parts.append(f'WHEN @z <= {z1} THEN {v0} + ({v1 - v0}) * {t}')
    parts.append(f'ELSE {stops[-1][1]}')
    return 'CASE ' + ' '.join(parts) + ' END'


def width_mm(px_expr):
    """Wrap a pixel-width expression: bind @z to the current zoom and convert px to mm."""
    return f"with_variable('z', {ZOOM_EXPR}, ({px_expr}) * {MM_PER_PX:.6f})"


def road_width(base):
    """Fill width, as roadWidth() in basemap.js."""
    return interp([(9, base * 0.35), (13, base), (17, base * 6)], 1.6)


def case_width(base):
    """Casing width, as caseWidth() in basemap.js."""
    return interp([(9, base * 0.35 + 0.6), (13, base + 1.4), (17, base * 6 + 2.5)], 1.6)


# --- Layer and symbol helpers ------------------------------------------------------------------


def pg_layer(table, name, key='id', where=''):
    """A PostGIS layer. The URI holds only the database name; libpq supplies host, user, password."""
    schema, tbl = table.split('.')
    uri = QgsDataSourceUri()
    uri.setDatabase(os.environ.get('PGDATABASE', 'stl_gis'))
    uri.setDataSource(schema, tbl, 'geom', where, key)
    uri.setSrid('26915')
    uri.setUseEstimatedMetadata(True)
    layer = QgsVectorLayer(uri.uri(False), name, 'postgres')
    if not layer.isValid():
        sys.exit(f'Could not open {table}. Is PostgreSQL running and .env filled in?')
    return layer


def set_width(symbol_layer, px_expr):
    """Give a line symbol layer a zoom-dependent width (expression in px)."""
    symbol_layer.setDataDefinedProperty(QgsSymbolLayer.Property.StrokeWidth,
                                        QgsProperty.fromExpression(width_mm(px_expr)))


def line(color, px_expr, dash_px=None):
    """A round-capped line symbol layer; `dash_px` is (on, off) in pixels for a dashed line."""
    sl = QgsSimpleLineSymbolLayer(QColor(color))
    sl.setPenCapStyle(Qt.PenCapStyle.RoundCap if not dash_px else Qt.PenCapStyle.FlatCap)
    sl.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
    set_width(sl, px_expr)
    if dash_px:
        sl.setUseCustomDashPattern(True)
        sl.setCustomDashVector([d * MM_PER_PX for d in dash_px])
    return sl


def fill(color, outline=None, outline_px=0.6):
    """A plain fill symbol, optionally with a thin outline."""
    sl = QgsSimpleFillSymbolLayer(QColor(color))
    if outline:
        sl.setStrokeColor(QColor(outline))
        sl.setStrokeWidth(outline_px * MM_PER_PX)
    else:
        sl.setStrokeStyle(Qt.PenStyle.NoPen)
    return QgsFillSymbol([sl])


def rule(symbol, label, expr='', minzoom=None):
    """A rule for a rule-based renderer, visible from `minzoom` (scale range) if given."""
    r = QgsRuleBasedRenderer.Rule(symbol, filterExp=expr, label=label)
    if minzoom is not None:
        r.setMinimumScale(scale_at(minzoom - 0.5))  # half a zoom of slack against rounding
    return r


def rule_renderer(rules):
    """A rule-based renderer from a list of rules (drawn in list order)."""
    root = QgsRuleBasedRenderer.Rule(None)
    for r in rules:
        root.appendChild(r)
    return QgsRuleBasedRenderer(root)


# --- The two tile sets -------------------------------------------------------------------------


def base_layers(p):
    """Land, parks, water, streams (bottom to top). The outside color is the tile background."""
    land = pg_layer('core.study_boundary', 'Land (study area)')
    land.setRenderer(rule_renderer([rule(fill(p['land']), 'land')]))

    parks = pg_layer('basemap.parks', 'Parks, golf, cemeteries')
    parks.setRenderer(rule_renderer([
        rule(fill(p['golf']), 'golf', "\"kind\" = 'golf'"),
        rule(fill(p['cemetery']), 'cemetery', "\"kind\" = 'cemetery'"),
        rule(fill(p['park']), 'park', "\"kind\" NOT IN ('golf', 'cemetery')"),
    ]))

    # Same ponds as WATER_FILTER in basemap.js: all NHD water; OSM ponds >= 5,000 m2,
    # >= 1,000 m2 from z12, all from z14. A shoreline from z12 where the palette has one.
    water = pg_layer('basemap.hydro_context', 'Water')
    area = 'to_real("area_m2")'
    water_rules = [
        ('NHD water', "\"source\" = 'USGS NHD'", None),
        ('OSM ponds >= 5,000 m2', f"\"source\" <> 'USGS NHD' AND {area} >= 5000", None),
        ('OSM ponds 1,000-5,000 m2', f"\"source\" <> 'USGS NHD' AND {area} >= 1000 AND {area} < 5000", 12),
        ('OSM ponds < 1,000 m2', f"\"source\" <> 'USGS NHD' AND ({area} < 1000 OR {area} IS NULL)", 14),
    ]
    rules = []
    for label, expr, minzoom in water_rules:
        symbol = fill(p['water'])
        if p['shoreline']:
            shore = QgsSimpleLineSymbolLayer(QColor(p['shoreline']), 0.6 * MM_PER_PX)
            shore.setDataDefinedProperty(QgsSymbolLayer.Property.LayerEnabled,
                                         QgsProperty.fromExpression(f'{ZOOM_EXPR} >= {SHORELINE_MINZOOM - 0.5}'))
            symbol.appendSymbolLayer(shore)
        rules.append(rule(symbol, label, expr, minzoom))
    water.setRenderer(rule_renderer(rules))

    streams = pg_layer('core.hydro_lines', 'Streams')
    streams.setRenderer(rule_renderer([
        rule(QgsLineSymbol([line(p['stream'], interp([(11, 0.4), (16, 2)]))]), 'streams',
             minzoom=STREAM_MINZOOM)]))
    return [land, parks, water, streams]


def road_layer(p):
    """Roads by class: service lines, then every casing, then every fill (symbol levels)."""
    roads = pg_layer('core.roads', 'Roads by class',
                     where="road_class IN ('service','local','secondary','tertiary','primary','trunk','motorway')")
    service = line(p['service'], road_width(SERVICE['base']))
    service.setRenderingPass(0)
    rules = [rule(QgsLineSymbol([service]), 'service', "\"road_class\" = 'service'", SERVICE['minzoom'])]
    for i, r in enumerate(ROADS):
        fill_color, case_color = p[r['id']]
        casing = line(case_color, case_width(r['base']))
        casing.setRenderingPass(1 + i)                 # all casings below all fills
        core = line(fill_color, road_width(r['base']))
        core.setRenderingPass(1 + len(ROADS) + i)
        classes = ', '.join(f"'{c}'" for c in r['classes'])
        rules.append(rule(QgsLineSymbol([casing, core]), r['id'], f'"road_class" IN ({classes})',
                          r['minzoom'] or None))
    renderer = rule_renderer(rules)
    renderer.setUsingSymbolLevels(True)
    roads.setRenderer(renderer)
    return roads


def ref_layers(p):
    """Roads, rail and the city/county line (bottom to top), on a transparent background."""
    rail = pg_layer('core.rail_lines', 'Rail', where="railway = 'rail'")
    rail.setRenderer(rule_renderer([
        rule(QgsLineSymbol([line(p['rail'], interp([(14, 1.0), (16, 1.4)]), dash_px=(3, 2))]), 'rail',
             minzoom=RAIL_MINZOOM)]))

    county = pg_layer('core.counties', 'City/county line', key='geoid')
    # A fill symbol holding only a line layer draws just the polygon outlines.
    outline = line(p['county'], interp([(12, 1.2), (16, 1.6)]), dash_px=(4.8, 2.4))  # dash 4-2 x width
    county.setRenderer(rule_renderer([rule(QgsFillSymbol([outline]), 'county line')]))
    return [road_layer(p), rail, county]


def clip_hillshade_to_study_area():
    """Cut the hillshade to the study boundary and return the path of the in-memory copy.

    The source covers a box (the study area plus 2 km), so unclipped its straight edges would show
    across the gray outside area. Cells outside the boundary become nodata (0; the hillshade's own
    values are 1-237), which the renderer leaves transparent, so the shading ends exactly where the
    land fill does. The copy is HILLSHADE_CLIPPED, rebuilt each run (a few seconds); the source
    file is only read.
    """
    from osgeo import gdal
    gdal.UseExceptions()
    if not HILLSHADE_FILE.exists():
        sys.exit(f'No hillshade at {HILLSHADE_FILE}. Build it with scripts/qgis/terrain.py (docs/qgis-terrain.md).')
    boundary = pg_layer('core.study_boundary', 'Study boundary')
    outline = QgsGeometry.unaryUnion([f.geometry() for f in boundary.getFeatures()])
    if outline.isEmpty():
        sys.exit('core.study_boundary is empty, so there is nothing to clip the hillshade to.')
    gdal.Warp(str(HILLSHADE_CLIPPED), str(HILLSHADE_FILE), cutlineWKT=outline.asWkt(),
              cutlineSRS='EPSG:26915', dstNodata=0, creationOptions=['COMPRESS=DEFLATE', 'TILED=YES'])
    return str(HILLSHADE_CLIPPED)


def hillshade_layer():
    """The 3DEP hillshade drawn as shade only: black whose alpha follows HILLSHADE_RAMP.

    A pseudocolor renderer with an interpolated ramp blends both color and alpha between stops,
    and values outside the ramp keep the end colors (alpha 0.55 below 90, transparent above 180).
    """
    from qgis.core import (QgsColorRampShader, QgsRasterDataProvider, QgsRasterLayer,
                           QgsRasterShader, QgsSingleBandPseudoColorRenderer)
    layer = QgsRasterLayer(clip_hillshade_to_study_area(), 'Hillshade (USGS 3DEP 10 m)')
    if not layer.isValid():
        sys.exit(f'Could not open {HILLSHADE_CLIPPED}')

    ramp = QgsColorRampShader(HILLSHADE_RAMP[0][0], HILLSHADE_RAMP[-1][0])
    ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
    ramp.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(value, QColor(0, 0, 0, round(alpha * 255)), f'alpha {alpha}')
        for value, alpha in HILLSHADE_RAMP])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader))

    # Smooth resampling: average 10 m cells when zoomed out (no shimmer at z8-12), bilinear when
    # zoomed in (z15 cells are about 2.4 m, so nearest-neighbour would show 10 m blocks).
    provider = layer.dataProvider()
    layer.setResamplingStage(Qgis.RasterResamplingStage.Provider)
    provider.setZoomedOutResamplingMethod(QgsRasterDataProvider.ResamplingMethod.Average)
    provider.setZoomedInResamplingMethod(QgsRasterDataProvider.ResamplingMethod.Bilinear)
    return layer


# --- Project -----------------------------------------------------------------------------------


def build_project():
    """Put every variant and set into one project, one group each, all in EPSG:3857."""
    project = QgsProject.instance()
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
    project.setTitle('Gateway Atlas QGIS basemap (Flood + Utilities pages)')
    root = project.layerTreeRoot()
    groups = {}
    for variant, palette in PALETTES.items():
        for set_name, builder in (('ref', ref_layers), ('base', base_layers)):  # ref on top
            group = root.addGroup(f'{variant}-{set_name}')
            for layer in reversed(builder(palette)):  # tree order is top first
                project.addMapLayer(layer, False)
                group.addLayer(layer)
            groups[(variant, set_name)] = group
    # One shared hillshade group (both pages use the same terrain tiles).
    group = root.addGroup('hillshade')
    layer = hillshade_layer()
    project.addMapLayer(layer, False)
    group.addLayer(layer)
    groups[HILLSHADE_KEY] = group
    return project, groups


def show_only(groups, key):
    """Tick one group in the layer tree; the tile algorithm renders the ticked layers."""
    for k, group in groups.items():
        group.setItemVisibilityCheckedRecursive(k == key)


def save_project(project, groups):
    """Save basemap.qgz with the hydro groups ticked, then check it holds no password."""
    show_only(groups, ('hydro', 'base'))
    groups[('hydro', 'ref')].setItemVisibilityCheckedRecursive(True)
    PROJECT_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not project.write(str(PROJECT_FILE)):
        sys.exit(f'Could not save {PROJECT_FILE}')
    strip_save_user(PROJECT_FILE)
    check_no_secrets(PROJECT_FILE)
    print(f'Saved {PROJECT_FILE.relative_to(REPO)}')


PROJECT_AUTHOR = 'Brody G.'  # public author name; QGIS otherwise fills in the full OS account name


def strip_save_user(qgz, author=PROJECT_AUTHOR):
    """Blank the saveUser / saveUserFull attributes QGIS writes into the .qgs (the Windows account and
    the person's full name) and set the metadata <author> to `author`, so the committed project
    carries no personal details."""
    import re
    import zipfile
    with zipfile.ZipFile(qgz) as z:
        members = {name: z.read(name) for name in z.namelist()}
    for name, data in members.items():
        if name.endswith('.qgs'):
            text = data.decode('utf-8')
            text = re.sub(r'saveUser(Full)?="[^"]*"', lambda m: f'saveUser{m.group(1) or ""}=""', text)
            text = re.sub(r'<author>[^<]*</author>', f'<author>{author}</author>', text)
            members[name] = text.encode('utf-8')
    tmp = qgz.with_name(qgz.name + '.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    tmp.replace(qgz)


def check_no_secrets(qgz):
    """Fail if the saved project holds the .env password or any user=/password= entry (never printed).

    (The user name itself isn't searched for: the default 'postgres' is also the provider's name.)
    """
    import zipfile
    with zipfile.ZipFile(qgz) as z:
        text = ''.join(z.read(n).decode('utf-8', 'replace') for n in z.namelist() if n.endswith('.qgs'))
    password = os.environ.get('PGPASSWORD')
    found = [k for k in ('user=', 'password=') if k in text]
    if password and password in text:
        found.append('the PGPASSWORD value')
    if found:
        qgz.unlink()
        sys.exit(f'Saved project contains {", ".join(found)}; file removed. Check pg_layer().')


# --- Rendering ---------------------------------------------------------------------------------


def render(project, extent, zmin, zmax, out_dir, background):
    """Run native:tilesxyzdirectory for one extent and zoom range into `out_dir`."""
    import processing
    from qgis.core import QgsProcessingContext, QgsProcessingFeedback
    context = QgsProcessingContext()
    context.setProject(project)
    xmin, ymin, xmax, ymax = extent
    processing.run('native:tilesxyzdirectory', {
        'EXTENT': f'{xmin},{xmax},{ymin},{ymax} [EPSG:4326]',
        'ZOOM_MIN': zmin, 'ZOOM_MAX': zmax,
        'DPI': DPI, 'BACKGROUND_COLOR': background, 'ANTIALIAS': True,
        'TILE_FORMAT': 0, 'METATILESIZE': METATILE,
        'TILE_WIDTH': TILE_PX, 'TILE_HEIGHT': TILE_PX, 'TMS_CONVENTION': False,
        'OUTPUT_DIRECTORY': str(out_dir),
    }, context=context, feedback=QgsProcessingFeedback())


def background_for(variant, set_name):
    """Base tiles are opaque (outside-the-study-area color); ref tiles are transparent."""
    return QColor(PALETTES[variant]['outside']) if set_name == 'base' else QColor(0, 0, 0, 0)


def add_debug_label(project, groups, key):
    """A point at the study-area center labeled with the computed zoom and scale (test only)."""
    layer = QgsVectorLayer('Point?crs=EPSG:4326', 'debug zoom', 'memory')
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-90.40, 38.63)))
    layer.dataProvider().addFeatures([feature])
    settings = QgsPalLayerSettings()
    settings.isExpression = True
    settings.fieldName = (f"'z=' || format_number({ZOOM_EXPR}, 3) || '  1:' || format_number(@map_scale, 0)"
                          f" || '  motorway px=' || format_number(with_variable('z', {ZOOM_EXPR}, {road_width(2.0)}), 2)")
    text = QgsTextFormat()
    text.setSize(14)
    text.setColor(QColor('#c00000'))
    settings.setFormat(text)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)
    project.addMapLayer(layer, False)
    groups[key].insertLayer(0, layer)


def quantize_tiles(folder, opaque):
    """Rewrite each full-color PNG as a 256-color palette PNG (2.5-5x smaller, looks the same).

    Opaque base tiles use MAXCOVERAGE, which keeps the pale palette within 1 level of the original
    (the faster octree method turned sage parks gray). Transparent ref tiles need an RGBA method, and
    octree is the only one in this Pillow; it moves the road colors by 1-3 levels at most.
    Tiles that are already palette PNGs are skipped, so a rerun doesn't quantize twice.
    Pillow comes with the QGIS Python install.
    """
    from PIL import Image
    for path in folder.rglob('*.png'):
        with Image.open(path) as im:
            if im.mode == 'P':
                continue
            if opaque:
                small = im.convert('RGB').quantize(colors=256, method=Image.Quantize.MAXCOVERAGE)
            else:
                small = im.convert('RGBA').quantize(colors=256, method=Image.Quantize.FASTOCTREE)
        small.save(path, optimize=True)


def alpha_palette_tiles(folder):
    """Rewrite shade-only tiles (black + alpha) as palette PNGs where index N = black at alpha N.

    Every pixel the hillshade ramp draws is pure black, so only the alpha channel carries
    information. Storing it as the palette index gives a one-byte-per-pixel PNG with no color
    error (unlike octree quantizing). Alpha is rounded to multiples of ALPHA_STEP first.
    A rerun reads the index back from palette tiles; rounding again changes nothing.
    """
    from PIL import Image
    black = [0, 0, 0] * 256
    alphas = bytes(range(256))      # the PNG tRNS chunk: index N has alpha N
    for path in folder.rglob('*.png'):
        with Image.open(path) as im:
            if im.mode == 'P':      # converted on an earlier run: the raw index is the alpha
                shade = Image.frombytes('L', im.size, im.tobytes())
            else:
                rgba = im.convert('RGBA')
                if max(hi for _, hi in rgba.getextrema()[:3]) > 8:  # allow antialiasing rounding only
                    sys.exit(f'{path} has non-black pixels; alpha_palette_tiles() expects a shade-only tile.')
                shade = rgba.getchannel('A')
        shade = shade.point(lambda a: min(255, round(a / ALPHA_STEP) * ALPHA_STEP))
        shade.putpalette(black)     # turns the 'L' image into a 'P' image
        shade.save(path, transparency=alphas, optimize=True)


def tile_stats(folder):
    """Number of PNG tiles and their total size in bytes under `folder`."""
    files = list(folder.rglob('*.png'))
    return len(files), sum(f.stat().st_size for f in files)


def tile_jobs(args):
    """The tile sets to render as (project group key, output folder name) pairs.

    base and ref are rendered per color variant; the hillshade is one set shared by both pages.
    """
    variants = [args.variant] if args.variant else list(PALETTES)
    sets = [args.set_name] if args.set_name else ['base', 'ref', 'hillshade']
    jobs = []
    for set_name in sets:
        if set_name == 'hillshade':
            jobs.append((HILLSHADE_KEY, 'hillshade'))
        else:
            jobs += [((variant, set_name), f'{variant}-{set_name}') for variant in variants]
    return jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--variant', choices=list(PALETTES), help='only this variant')
    parser.add_argument('--set', choices=['base', 'ref', 'hillshade'], dest='set_name', help='only this tile set')
    parser.add_argument('--test-zoom', type=int, help='render one zoom to a scratch folder, with a debug label')
    parser.add_argument('--project-only', action='store_true', help='save basemap.qgz and stop')
    args = parser.parse_args()

    app = start_qgis()
    project, groups = build_project()
    save_project(project, groups)
    if args.project_only:
        app.exitQgis()
        return

    started = time.perf_counter()
    for key, folder in tile_jobs(args):
        show_only(groups, key)
        t0 = time.perf_counter()
        if args.test_zoom is not None:
            add_debug_label(project, groups, key)
            out = TEST_DIR / folder
            shutil.rmtree(out, ignore_errors=True)  # scratch folder only
            plan = [(STUDY_BOUNDS, args.test_zoom, args.test_zoom)]
        else:
            out = OUT_DIR / folder
            plan = RENDER_PLAN
        for extent, zmin, zmax in plan:
            render(project, extent, zmin, zmax, out, background_for(*key))
        if key == HILLSHADE_KEY:
            if args.test_zoom is None:  # test tiles carry the red debug label, so stay RGBA
                alpha_palette_tiles(out)
        elif QUANTIZE:
            quantize_tiles(out, opaque=(key[1] == 'base'))
        n, size = tile_stats(out)
        print(f'{folder}: {n} tiles, {size / 1e6:.1f} MB, {time.perf_counter() - t0:.0f} s -> {out}')

    root = TEST_DIR if args.test_zoom is not None else OUT_DIR
    n, size = tile_stats(root)
    print(f'Total: {n} tiles, {size / 1e6:.1f} MB under {root}, {time.perf_counter() - started:.0f} s')
    app.exitQgis()


if __name__ == '__main__':
    main()
