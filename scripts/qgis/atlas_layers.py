"""Styled layers for the atlas map book (build_atlas.py).

Each function returns new layer objects, so every map in the book (main map, locator inset, cover,
index, elevation profile) can style the same table its own way. Widths and sizes are in points
(1 pt = 1/72 in). Map lists are bottom first; build_atlas.py reverses them for
QgsLayoutItemMap.setLayers, which wants the top layer first.

No symbol uses a blend mode or an effect (shadow, glow): those make QGIS rasterize the whole map
in the PDF. The hillshade is black with an alpha ramp instead of a Multiply blend for that reason.
"""
from qgis.core import (
    Qgis, QgsColorRampShader, QgsFillSymbol, QgsFontMarkerSymbolLayer, QgsGeometryGeneratorSymbolLayer,
    QgsHashedLineSymbolLayer, QgsLinePatternFillSymbolLayer, QgsLineSymbol, QgsMarkerLineSymbolLayer,
    QgsMarkerSymbol, QgsPalLayerSettings, QgsProperty, QgsRasterLayer, QgsRasterShader, QgsRuleBasedLabeling,
    QgsRuleBasedRenderer, QgsSimpleFillSymbolLayer, QgsSimpleLineSymbolLayer, QgsSimpleMarkerSymbolLayer,
    QgsSingleBandPseudoColorRenderer, QgsSingleSymbolRenderer, QgsSymbolLayer, QgsTextBackgroundSettings,
    QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling, QgsBilinearRasterResampler,
    QgsFeatureRequest, QgsLabelObstacleSettings,
)
from qgis.PyQt.QtCore import QSizeF, QPointF, Qt
from qgis.PyQt.QtGui import QColor, QFont

from render_basemap import REPO, pg_layer

# --- Config -----------------------------------------------------------------------------------
HILLSHADE = REPO / 'data' / 'derived' / 'terrain' / 'hillshade_multi_10m_z15.tif'
CONTOURS = REPO / 'data' / 'derived' / 'terrain' / 'contours_10ft.gpkg'
# The same contours cut into 300 m pieces (build_atlas.make_atlas_contours): a PDF page stores every
# vertex of every line it touches, and the county-long contour lines put ~0.8 million on each page.
ATLAS_CONTOURS = REPO / 'data' / 'derived' / 'terrain' / 'contours_10ft_atlas.gpkg'
DEM = REPO / 'data' / 'raw' / 'dem' / 'county_3dep_10m_695360_4250240_752290_4310130.tif'

# Noto Sans is not installed; Segoe UI is the closest clean sans on this PC and
# its license allows embedding in a PDF (OS/2 fsType 8, "editable embedding").
FONT = 'Segoe UI'
WATER_FONT = 'Georgia'   # water names in Georgia Italic, as on the other print maps
PT = Qgis.RenderUnit.Points
MAP_UNITS = Qgis.RenderUnit.MapUnits
INCH_MM = 25.4
FT_TO_M = 0.3048

# Colors (FLOOD, FLOOD_DARK and POWER match web/src/map/palette.js)
INK = '#2a2622'
TEXT = '#3b3a36'
TEXT_SOFT = '#6d6a63'
LAND = '#f7f6f2'
OUTSIDE = '#e4e0d7'
PARK = '#e1e8d3'
BUILDING = '#e3ded5'
WATER = '#dce6ed'
SHORE = '#8aa6ba'
STREAM = '#bccad4'
WATER_TEXT = '#3f5f80'
COUNTY_LINE = '#7a7268'
FLOOD = {'100-yr': '#2f6ea8', '500-yr': '#e5a64b', 'levee': '#b39bc8'}
FLOOD_DARK = {'100-yr': '#0e3257', '500-yr': '#8a4b08', 'levee': '#6a51a3'}
LEVEE_HATCH = '#6b4c8c'
PROFILE_TEAL = '#1b9e77'
PROFILE_GROUND = '#d6d2cb'
PROFILE_GROUND_LINE = '#5b4a3a'
POWER = {'345': '#7f0000', '138': '#b8261b', '34.5': '#dd5a35', 'untagged': '#8a6a5e'}
POWER_LABEL = '#a8321c'
# Contours: #a89580 / #cdbfac at 75% opacity, pre-blended onto the land color (#f7f6f2)
# so the lines are opaque. Semi-transparent strokes cost ~0.8 MB per PDF page (one transparency
# object per line piece); the blended colors look the same on land.
CONTOUR_INDEX = '#bcad9d'
CONTOUR_INTER = '#d8cdbe'
CONTOUR_TEXT = '#8a7a64'

# The two map scales; road widths shrink to 70% on the 1:24,000 pages.
WIDTH_FACTOR = 'if(@map_scale > 18000, 0.7, 1)'


# --- Small helpers ------------------------------------------------------------------------------


def color(hex_code, alpha=1.0):
    """A QColor from '#rrggbb' and an alpha between 0 and 1."""
    c = QColor(hex_code)
    c.setAlphaF(alpha)
    return c


def font(weight='regular', italic=False, family=FONT):
    """A QFont (Segoe UI unless `family` says otherwise); weight is 'regular', 'semibold' or 'bold'."""
    f = QFont(family)
    f.setWeight({'regular': QFont.Weight.Normal, 'semibold': QFont.Weight.DemiBold,
                 'bold': QFont.Weight.Bold}[weight])
    f.setItalic(italic)
    return f


def text_format(size, hex_code=TEXT, weight='regular', italic=False, halo=None, tracking_pct=0,
                caps=False, family=FONT):
    """A QgsTextFormat in points; `halo` is the white halo width in points (80% white)."""
    fmt = QgsTextFormat()
    f = font(weight, italic, family)
    if tracking_pct:   # QGIS stores tracking as absolute spacing (points); % of the size
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, size * tracking_pct / 100)
    fmt.setFont(f)
    fmt.setSize(size)
    fmt.setSizeUnit(PT)
    fmt.setColor(QColor(hex_code))
    if caps:
        fmt.setCapitalization(Qgis.Capitalization.AllUppercase)
    if halo:
        buffer = QgsTextBufferSettings()
        buffer.setEnabled(True)
        buffer.setSize(halo)
        buffer.setSizeUnit(PT)
        buffer.setColor(color('#ffffff', 0.8))
        fmt.setBuffer(buffer)
    return fmt


def line(hex_code, width_pt, alpha=1.0, dash=None, width_expr=None):
    """A simple line symbol layer; `dash` is (on, off) in multiples of the line width."""
    sl = QgsSimpleLineSymbolLayer(color(hex_code, alpha), width_pt)
    sl.setWidthUnit(PT)
    sl.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
    sl.setPenCapStyle(Qt.PenCapStyle.FlatCap if dash else Qt.PenCapStyle.RoundCap)
    if dash:
        sl.setUseCustomDashPattern(True)
        sl.setCustomDashPatternUnit(PT)
        sl.setCustomDashVector([d * width_pt for d in dash])
    if width_expr:
        sl.setDataDefinedProperty(QgsSymbolLayer.Property.StrokeWidth, QgsProperty.fromExpression(width_expr))
    return sl


def fill(hex_code, alpha=1.0, outline=None, outline_pt=0.0, outline_alpha=1.0):
    """A simple fill symbol layer with an optional outline (alpha in the color, not the layer)."""
    sl = QgsSimpleFillSymbolLayer(color(hex_code, alpha))
    if outline:
        sl.setStrokeColor(color(outline, outline_alpha))
        sl.setStrokeWidth(outline_pt)
        sl.setStrokeWidthUnit(PT)
    else:
        sl.setStrokeStyle(Qt.PenStyle.NoPen)
    return sl


def hatch(hex_code, width_pt, spacing_mm, angle):
    """Parallel lines across a polygon (a line pattern fill)."""
    sl = QgsLinePatternFillSymbolLayer()
    sl.setLineAngle(angle)
    sl.setDistance(spacing_mm)
    sl.setDistanceUnit(Qgis.RenderUnit.Millimeters)
    sl.setSubSymbol(QgsLineSymbol([line(hex_code, width_pt)]))
    sl.setClipMode(Qgis.LineClipMode.ClipToIntersection)   # lines cut to the polygon, no stray clip frame
    return sl


def rule(symbol_layers, label, expr='', kind='fill', max_scale=None):
    """A renderer rule; `max_scale` hides the rule when zoomed out beyond 1:max_scale."""
    symbol = {'fill': QgsFillSymbol, 'line': QgsLineSymbol, 'marker': QgsMarkerSymbol}[kind](symbol_layers)
    r = QgsRuleBasedRenderer.Rule(symbol, filterExp=expr, label=label)
    if max_scale:
        r.setMinimumScale(max_scale)   # QGIS calls the zoomed-out limit the "minimum" scale
    return r


def rules_renderer(rules):
    root = QgsRuleBasedRenderer.Rule(None)
    for r in rules:
        root.appendChild(r)
    return QgsRuleBasedRenderer(root)


def single(symbol):
    return QgsSingleSymbolRenderer(symbol)


def labels(expr, fmt, placement, priority=5, repeat_in=None, obstacle=True, max_scale=None,
           line_flags=None, dist_pt=0.0):
    """Label settings from an expression. `repeat_in` repeats line labels every N inches."""
    s = QgsPalLayerSettings()
    s.fieldName = expr
    s.isExpression = True
    s.setFormat(fmt)
    s.placement = placement
    s.priority = priority
    s.dist = dist_pt
    s.distUnits = PT
    if repeat_in:
        s.repeatDistance = repeat_in * INCH_MM
        s.repeatDistanceUnit = Qgis.RenderUnit.Millimeters
    if line_flags is not None:
        s.lineSettings().setPlacementFlags(line_flags)
        s.lineSettings().setMergeLines(True)   # one label per named road, not one per OSM segment
    if max_scale:
        s.scaleVisibility = True
        s.minimumScale = max_scale   # zoomed-out limit
        s.maximumScale = 1
    s.obstacleSettings().setIsObstacle(obstacle)
    return s


def merged(settings):
    """Merge touching line features with the same label before placing it."""
    settings.lineSettings().setMergeLines(True)
    return settings


def set_labels(layer, settings):
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


def set_rule_labels(layer, pairs):
    """Rule-based labels from [(filter expression, settings), ...]."""
    root = QgsRuleBasedLabeling.Rule(None)
    for expr, settings in pairs:
        root.appendChild(QgsRuleBasedLabeling.Rule(settings, filterExp=expr))
    layer.setLabeling(QgsRuleBasedLabeling(root))
    layer.setLabelsEnabled(True)


def disc_label(expr, size_in, text_pt, fill_hex, priority):
    """A white bold number centered in a disc of color `fill_hex` (map numbers on the main maps)."""
    fmt = text_format(text_pt, '#ffffff', 'bold')
    bg = QgsTextBackgroundSettings()
    bg.setEnabled(True)
    bg.setType(QgsTextBackgroundSettings.ShapeType.ShapeCircle)
    bg.setSizeType(QgsTextBackgroundSettings.SizeType.SizeFixed)
    bg.setSize(QSizeF(size_in * INCH_MM, size_in * INCH_MM))
    bg.setSizeUnit(Qgis.RenderUnit.Millimeters)
    bg.setFillColor(QColor(fill_hex))
    bg.setStrokeColor(QColor('#ffffff'))
    bg.setStrokeWidth(0.6)
    bg.setStrokeWidthUnit(PT)
    fmt.setBackground(bg)
    return labels(expr, fmt, Qgis.LabelPlacement.OverPoint, priority)


def order_by(layer, expr, ascending=True):
    """Draw features in this order (later = on top)."""
    renderer = layer.renderer()
    renderer.setOrderBy(QgsFeatureRequest.OrderBy([QgsFeatureRequest.OrderByClause(expr, ascending)]))
    renderer.setOrderByEnabled(True)


def simplify(layer, threshold_px=1.0):
    """Drop vertices closer than `threshold_px` output pixels when drawing (and in the PDF)."""
    from qgis.core import QgsVectorSimplifyMethod
    method = QgsVectorSimplifyMethod()
    method.setSimplifyHints(QgsVectorSimplifyMethod.SimplifyHint.GeometrySimplification)
    method.setSimplifyAlgorithm(QgsVectorSimplifyMethod.SimplifyAlgorithm.Distance)
    method.setThreshold(threshold_px)
    method.setForceLocalOptimization(True)
    layer.setSimplifyMethod(method)
    return layer


# --- Basemap ------------------------------------------------------------------------------------


def land_layer():
    layer = pg_layer('core.study_boundary', 'Land')
    layer.setRenderer(single(QgsFillSymbol([fill(LAND)])))
    return layer


def parks_layer():
    layer = pg_layer('basemap.parks', 'Parks')
    layer.setRenderer(single(QgsFillSymbol([fill(PARK)])))
    return layer


def buildings_layer():
    """Buildings on the 1:12,000 pages only (hidden beyond 1:13,000)."""
    layer = simplify(pg_layer('core.buildings', 'Buildings'))
    layer.setRenderer(rules_renderer([rule([fill(BUILDING)], 'buildings', max_scale=13000)]))
    return layer


def blend_with_black(hex_code, alpha):
    """The color of black at `alpha` drawn over `hex_code` (what a black alpha ramp would show)."""
    c = QColor(hex_code)
    k = 1.0 - alpha
    return QColor(round(c.red() * k), round(c.green() * k), round(c.blue() * k))


def hillshade_layer(max_alpha=0.45):
    """Hillshade as an opaque ramp from shadow to the land color: value <= 60 -> land darkened by
    `max_alpha`, >= 180 -> exactly the land color (#f7f6f2). Flat ground (about 180 for a 45 degree
    sun) stays land-colored; only shadowed slopes darken.

    This is 'black with an alpha ramp over the land' pre-composited: the result on land
    is the same, but an opaque image needs no PDF soft mask and compresses ~3x smaller. It is the
    bottom layer; outside_mask_layer() paints the area beyond the study boundary.
    """
    layer = QgsRasterLayer(str(HILLSHADE), 'Hillshade')
    shadow = blend_with_black(LAND, max_alpha)
    shader_fn = QgsColorRampShader(0, 255)
    shader_fn.setColorRampType(QgsColorRampShader.Type.Interpolated)
    shader_fn.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(0, shadow, '0'),
        QgsColorRampShader.ColorRampItem(60, shadow, '60'),
        QgsColorRampShader.ColorRampItem(180, QColor(LAND), '180'),
        QgsColorRampShader.ColorRampItem(255, QColor(LAND), '255'),
    ])
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(shader_fn)
    renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    renderer.setClassificationMin(0)
    renderer.setClassificationMax(255)
    layer.setRenderer(renderer)
    layer.resampleFilter().setZoomedInResampler(QgsBilinearRasterResampler())  # no 10 m blocks
    return layer


def outside_mask_layer():
    """Everything outside the study boundary in the 'outside' color (an inverted polygon fill)."""
    from qgis.core import QgsInvertedPolygonRenderer
    layer = pg_layer('core.study_boundary', 'Outside the study area')
    layer.setRenderer(QgsInvertedPolygonRenderer(single(QgsFillSymbol([fill(OUTSIDE)]))))
    return layer


def contours_layer():
    """10 ft contours (index every 50 ft); intermediate lines only at 1:24,000 or larger."""
    layer = QgsVectorLayer(f'{ATLAS_CONTOURS}|layername=contours_10ft', 'Contours', 'ogr')
    layer.setRenderer(rules_renderer([
        rule([line(CONTOUR_INTER, 0.2)], 'intermediate (10 ft)', 'NOT "is_index"', 'line', 24500),
        rule([line(CONTOUR_INDEX, 0.4)], 'index (50 ft)', '"is_index"', 'line'),
    ]))
    set_rule_labels(layer, [('"is_index"', labels(
        '"elev_ft"', text_format(6.5, CONTOUR_TEXT, halo=0.8), Qgis.LabelPlacement.Line, 2,
        repeat_in=7, obstacle=False, line_flags=Qgis.LabelLinePlacementFlag.OnLine))])
    return layer


def water_layer(labelled=True):
    """NHD water (and OSM ponds) with a thin shoreline; the big rivers get names from a view."""
    layer = pg_layer('basemap.hydro_context', 'Water')
    layer.setRenderer(single(QgsFillSymbol([fill(WATER, outline=SHORE, outline_pt=0.3)])))
    if labelled:
        s = labels('"name"', text_format(8, WATER_TEXT, italic=True, halo=0.8, family=WATER_FONT),
                   Qgis.LabelPlacement.Horizontal, 6)
        # Water interiors push low-priority labels (contour numbers) out onto land.
        s.obstacleSettings().setType(QgsLabelObstacleSettings.ObstacleType.PolygonInterior)
        s.obstacleSettings().setFactor(2.0)
        set_labels(layer, s)
    return layer


def river_names_layer(size=10, tracking_pct=15):
    """Only the labels of the Mississippi, Missouri and Meramec (analysis.atlas_river_names)."""
    layer = pg_layer('analysis.atlas_river_names', 'River names')
    layer.setRenderer(single(QgsFillSymbol([fill('#ffffff', 0.0)])))   # labels only
    fmt = text_format(size, WATER_TEXT, italic=True, halo=0.8, tracking_pct=tracking_pct, family=WATER_FONT)
    s = labels('"name"', fmt, Qgis.LabelPlacement.Horizontal, 7, obstacle=False)
    set_labels(layer, s)
    return layer


def streams_layer():
    layer = pg_layer('core.hydro_lines', 'Streams')
    layer.setRenderer(single(QgsLineSymbol([line(STREAM, 0.7)])))
    set_labels(layer, labels(
        '"name"', text_format(8, WATER_TEXT, italic=True, halo=0.8, family=WATER_FONT), Qgis.LabelPlacement.Curved, 7,
        repeat_in=4, line_flags=Qgis.LabelLinePlacementFlag.OnLine))
    return layer


COVER_CREEK_MIN_M = 4500   # cover labels only creeks with this much named channel (31 of 59; Mill Creek: 4.9 km)


def cover_streams_layer():
    """Streams for the small-scale cover: the same lines, with the larger creeks named once each.

    At 1:225,000 a creek is a short line that bends sharply. With the 1:12,000 label settings only
    one creek name fit, and none in north county. So the cover labels allow sharper bends between
    letters (60 degrees, default 25) and may run 3 mm past the end of a line, and each name is
    drawn once (a second copy must be 3 in away).
    """
    layer = simplify(pg_layer('core.hydro_lines', 'Streams (cover)'))
    layer.setRenderer(single(QgsLineSymbol([line(STREAM, 0.7)])))
    text = f'if(sum($length, group_by:="name") >= {COVER_CREEK_MIN_M}, "name", NULL)'
    s = labels(text, text_format(7.5, WATER_TEXT, italic=True, halo=0.8, family=WATER_FONT),
               Qgis.LabelPlacement.Curved, 7, line_flags=Qgis.LabelLinePlacementFlag.OnLine)
    s.maxCurvedCharAngleIn = 60
    s.maxCurvedCharAngleOut = -60
    s.lineSettings().setOverrunDistance(3)
    s.lineSettings().setOverrunDistanceUnit(Qgis.RenderUnit.Millimeters)
    s.thinningSettings().setAllowDuplicateRemoval(True)
    s.thinningSettings().setMinimumDistanceToDuplicate(3 * INCH_MM)
    s.thinningSettings().setMinimumDistanceToDuplicateUnit(Qgis.RenderUnit.Millimeters)
    set_labels(layer, s)
    return layer


# Roads at 1:12,000 (fill, casing) in points; x 0.7 at 1:24,000.
ROADS = [  # drawn bottom to top
    ('local', "'local'", '#ffffff', '#dcd6cc', 0.9, 1.5),
    ('minor', "'secondary','tertiary'", '#ffffff', '#cdc7bd', 1.3, 2.0),
    ('major', "'primary','trunk'", '#ffffff', '#b8b2a8', 1.8, 2.6),
    ('motorway', "'motorway'", '#fbf3dc', '#a39a8c', 2.4, 3.4),
]


def roads_layer(labelled=True):
    """Roads by class: service lines, every casing below every fill (symbol levels), names, shields."""
    layer = pg_layer('core.roads', 'Roads',
                     where="road_class IN ('service','local','secondary','tertiary','primary','trunk','motorway')")
    service = line('#e3ded5', 0.5, width_expr=f'0.5 * {WIDTH_FACTOR}')
    service.setRenderingPass(0)
    rules = [rule([service], 'service', "\"road_class\" = 'service'", 'line', 13000)]
    for i, (rid, classes, fill_hex, case_hex, w, cw) in enumerate(ROADS):
        casing = line(case_hex, cw, width_expr=f'{cw} * {WIDTH_FACTOR}')
        casing.setRenderingPass(1 + i)
        core = line(fill_hex, w, width_expr=f'{w} * {WIDTH_FACTOR}')
        core.setRenderingPass(1 + len(ROADS) + i)
        rules.append(rule([casing, core], rid, f'"road_class" IN ({classes})', 'line'))
    renderer = rules_renderer(rules)
    renderer.setUsingSymbolLevels(True)
    layer.setRenderer(renderer)
    if labelled:
        on_line = Qgis.LabelLinePlacementFlag.OnLine
        shield_fmt = text_format(7, INK, 'bold')
        bg = QgsTextBackgroundSettings()
        bg.setEnabled(True)
        bg.setType(QgsTextBackgroundSettings.ShapeType.ShapeRectangle)
        bg.setSizeType(QgsTextBackgroundSettings.SizeType.SizeBuffer)
        bg.setSize(QSizeF(1.2, 0.6))
        bg.setSizeUnit(PT)
        bg.setRadii(QSizeF(1.5, 1.5))
        bg.setRadiiUnit(PT)
        bg.setFillColor(QColor('#fbf3dc'))
        bg.setStrokeColor(QColor('#a39a8c'))
        bg.setStrokeWidth(0.3)
        bg.setStrokeWidthUnit(PT)
        shield_fmt.setBackground(bg)
        first_ref = "regexp_replace(array_first(string_to_array(\"ref\", ';')), '^(I|US|MO) ', '\\\\1-')"
        set_rule_labels(layer, [
            ("\"road_class\" IN ('motorway','trunk') AND \"ref\" IS NOT NULL",
             merged(labels(first_ref, shield_fmt, Qgis.LabelPlacement.Horizontal, 6, repeat_in=5))),
            ("\"road_class\" IN ('primary','secondary','tertiary') AND \"name\" IS NOT NULL",
             labels('"name"', text_format(7.5, TEXT, halo=1.0), Qgis.LabelPlacement.Curved, 5,
                    repeat_in=4, line_flags=on_line)),
            ("\"road_class\" = 'local' AND \"name\" IS NOT NULL",
             labels('"name"', text_format(7, TEXT_SOFT, halo=0.8), Qgis.LabelPlacement.Curved, 3,
                    repeat_in=4, line_flags=on_line, max_scale=13000)),
        ])
    return layer


def rail_layer():
    """Rail: a gray line with cross-ties."""
    layer = pg_layer('core.rail_lines', 'Rail', where="railway = 'rail'")
    ties = QgsHashedLineSymbolLayer(True, 2.5)
    ties.setIntervalUnit(Qgis.RenderUnit.Millimeters)
    ties.setHashLength(1.6)
    ties.setHashLengthUnit(Qgis.RenderUnit.Millimeters)
    ties.setSubSymbol(QgsLineSymbol([line('#8f897f', 0.5)]))
    layer.setRenderer(rules_renderer([rule([line('#8f897f', 0.6), ties], 'rail', '', 'line', 30000)]))
    return layer


def county_line_layer(width=0.6):
    """City/county line, dashed 4-2."""
    layer = pg_layer('core.counties', 'City/county line', key='geoid')
    layer.setRenderer(single(QgsFillSymbol([line(COUNTY_LINE, width, dash=(4, 2))])))
    return layer


def places_layer():
    layer = pg_layer('basemap.places', 'Places', where='rank <= 4')
    layer.setRenderer(single(QgsMarkerSymbol([QgsSimpleMarkerSymbolLayer(size=0.0)])))
    set_labels(layer, labels('"name"', text_format(8, TEXT_SOFT, halo=1.0, tracking_pct=10, caps=True),
                             Qgis.LabelPlacement.OverPoint, 4, obstacle=False))
    return layer


# --- Thematic layers ----------------------------------------------------------------------------


def zones_layer(name='Flood zones', fill_alpha=(0.45, 0.50, 0.50), hatches=True, edges=True):
    """FEMA zones: fills (alpha in the color) plus the floodway and levee hatches."""
    layer = pg_layer('core.flood_zones', name)
    a100, a500, alevee = fill_alpha

    def edge(hex_code, pt, alpha=1.0):
        return dict(outline=hex_code, outline_pt=pt, outline_alpha=alpha) if edges else {}

    floodway = "\"flood_class\" = '100-yr' AND coalesce(\"zone_subty\", '') ILIKE '%FLOODWAY%'"
    fringe = "\"flood_class\" = '100-yr' AND NOT coalesce(\"zone_subty\", '') ILIKE '%FLOODWAY%'"
    # Every symbol gets its own symbol-layer objects: a symbol owns its layers, and sharing one
    # between two symbols crashes QGIS when both are freed.
    r100 = [fill(FLOOD['100-yr'], a100, **edge(FLOOD['100-yr'], 0.4))]
    rfw = [fill(FLOOD['100-yr'], a100, **edge(FLOOD['100-yr'], 0.4))]
    if hatches:
        rfw.append(hatch(FLOOD_DARK['100-yr'], 0.25, 1.0, 0))
    rlevee = [fill(FLOOD['levee'], alevee, **edge(FLOOD_DARK['levee'], 0.25))]
    if hatches:
        rlevee.append(hatch(LEVEE_HATCH, 0.25, 1.5, 45))
    layer.setRenderer(rules_renderer([
        rule(r100, '100-year floodplain (1% annual chance)', fringe),
        rule(rfw, 'Regulatory Floodway', floodway),
        rule([fill(FLOOD['500-yr'], a500, **edge(FLOOD_DARK['500-yr'], 0.25, 0.5))],
             '500-year floodplain (0.2% annual chance)', "\"flood_class\" = '500-yr'"),
        rule(rlevee, 'Behind a levee (Zone X, reduced risk)', "\"flood_class\" = 'levee'"),
    ]))
    return layer


def simple_zones_layer(name, classes=('100-yr', '500-yr', 'levee'), levee_hatch=True):
    """Generalized zones (analysis.atlas_zones_simple) for the cover and index maps, same fills as
    the main map. The levee hatch stays wherever the levee class is drawn: without it levee and
    100-yr fills merge for protan readers."""
    where = 'flood_class IN (' + ', '.join(f"'{c}'" for c in classes) + ')'
    layer = pg_layer('analysis.atlas_zones_simple', name, where=where)
    alpha = {'100-yr': 0.45, '500-yr': 0.50, 'levee': 0.50}
    rules = []
    for c in classes:
        parts = [fill(FLOOD[c], alpha[c])]
        if c == 'levee' and levee_hatch:
            parts.append(hatch(LEVEE_HATCH, 0.25, 1.5, 45))
        label = {'100-yr': '100-year floodplain', '500-yr': '500-year floodplain',
                 'levee': 'Behind a levee (Zone X)'}[c]
        rules.append(rule(parts, label, f"\"flood_class\" = '{c}'"))
    layer.setRenderer(rules_renderer(rules))
    return layer


def levees_layer(labelled=True, scale=1.0):
    """Floodwall: solid line. Levee: line with short ticks on both sides (an embankment hachure)."""
    layer = pg_layer('core.flood_levees', 'Levees and floodwalls')
    ticks = QgsHashedLineSymbolLayer(True, 2.0 * scale)
    ticks.setIntervalUnit(Qgis.RenderUnit.Millimeters)
    ticks.setHashLength(2.4 * scale)
    ticks.setHashLengthUnit(Qgis.RenderUnit.Millimeters)
    ticks.setSubSymbol(QgsLineSymbol([line(INK, 0.3)]))
    layer.setRenderer(rules_renderer([
        rule([line(INK, 1.0 * scale), ticks], 'Levee', "\"kind\" <> 'floodwall'", 'line'),
        rule([line(INK, 1.4 * scale)], 'Floodwall', "\"kind\" = 'floodwall'", 'line'),
    ]))
    if labelled:
        s = labels('"name"', text_format(7.5, INK, italic=True, halo=1.0), Qgis.LabelPlacement.Line, 6,
                   repeat_in=6, line_flags=Qgis.LabelLinePlacementFlag.AboveLine, dist_pt=2.0)
        set_labels(layer, s)
    return layer


POWER_RULES = [  # (label, filter, color, width pt or expression, white casing?) in legend order
    ('345 kV', '"kv_max" >= 345', '345', 1.6, True),
    ('138 kV', '"kv_max" >= 138 AND "kv_max" < 345', '138', 1.2, True),
    ('34.5 kV', '"kv_max" >= 34.5 AND "kv_max" < 138', '34.5', 0.8, False),
    # One entry for every untagged line: minor lines are drawn thinner, in the same color.
    ('No voltage tag', '"kv_max" IS NULL', 'untagged', 0.6, False),
]
UNTAGGED_WIDTH = "if(\"power\" = 'minor_line', 0.4, 0.6)"


def power_layer(labelled=True, only_transmission=False, scale=1.0):
    """OSM power lines by voltage, highest on top; 138 and 345 kV get a thin white casing."""
    where = 'kv_max >= 138' if only_transmission else ''
    layer = pg_layer('core.power_lines', 'Power lines', key='line_id', where=where)
    rules = []
    for label, expr, key, width, cased in POWER_RULES:
        parts = [line('#ffffff', (width + 0.8) * scale, 0.7)] if cased else []
        width_expr = f'({UNTAGGED_WIDTH}) * {scale}' if key == 'untagged' else None
        parts.append(line(POWER[key], width * scale, width_expr=width_expr))
        rules.append(rule(parts, label, expr, 'line'))
    layer.setRenderer(rules_renderer(rules))
    order_by(layer, 'coalesce("kv_max", 0)')   # drawing order: highest voltage on top
    if labelled:
        set_labels(layer, labels(
            "if(\"kv_max\" IS NOT NULL, format_number(\"kv_max\", if(\"kv_max\" < 100, 1, 0)) || ' kV', '')",
            text_format(7, POWER_LABEL, halo=0.8), Qgis.LabelPlacement.Line, 4, repeat_in=4,
            line_flags=Qgis.LabelLinePlacementFlag.AboveLine, dist_pt=1.0))
    return layer


def focus_marker():
    """A 0.14 in dark square with a white halo at the yard's point on surface: it keeps this page's
    substation visible at 1:24,000, where a small yard is only a speck."""
    from qgis.core import QgsCentroidFillSymbolLayer
    square = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Square, 0.14 * INCH_MM)
    square.setColor(QColor(INK))
    square.setStrokeColor(QColor('#ffffff'))
    square.setStrokeWidth(1.0)
    square.setStrokeWidthUnit(PT)
    centre = QgsCentroidFillSymbolLayer()
    centre.setPointOnSurface(True)
    centre.setSubSymbol(QgsMarkerSymbol([square]))
    # Only where the yard is smaller than two markers on paper; a bigger yard is visible on its own.
    centre.setDataDefinedProperty(QgsSymbolLayer.Property.LayerEnabled, QgsProperty.fromExpression(
        'max(bounds_width($geometry), bounds_height($geometry)) < 0.28 * 0.0254 * @map_scale'))
    return centre


def focus_legend_symbol():
    """The legend patch for 'Substation on this map': one dark square with a white edge."""
    square = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Square, 0.12 * INCH_MM)
    square.setColor(QColor(INK))
    square.setStrokeColor(QColor('#ffffff'))
    square.setStrokeWidth(0.6)
    square.setStrokeWidthUnit(PT)
    return QgsMarkerSymbol([square])


def yards_layer():
    """Substation yards: this page's site (dark), other flood-exposed sites (numbered), the rest."""
    layer = pg_layer('analysis.atlas_yards', 'Substations', key='sub_id')
    focus = "\"sub_id\" = attribute(@atlas_feature, 'sub_id')"
    other = f'"map_no" IS NOT NULL AND NOT ({focus})'
    layer.setRenderer(rules_renderer([
        rule([fill('#ffffff', 0.6, outline=TEXT_SOFT, outline_pt=0.4)], 'Substation outside every flood zone',
             '"map_no" IS NULL'),
        rule([fill('#ffffff', 0.85, outline=INK, outline_pt=0.6)], 'Other flood-exposed site (map no.)',
             other),
        rule([fill(INK, 1.0, outline='#ffffff', outline_pt=1.0), focus_marker()], 'Substation on this map', focus),
    ]))
    focus_fmt = text_format(10, INK, 'bold', halo=1.2)
    # Outside the yard polygon, never over it; 7 pt clear of the edge so the 0.14 in marker (which
    # can be bigger than a small yard at 1:24,000) stays uncovered too.
    focus_label = labels('coalesce(attribute(@atlas_feature, \'name\'), \'Unnamed substation\')', focus_fmt,
                         Qgis.LabelPlacement.OutsidePolygons, 10, dist_pt=7)
    focus_label.placementSettings().setOverlapHandling(Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
    # Yards with no label still block other labels (A / A', road names) from covering them.
    blocker = QgsPalLayerSettings()
    blocker.drawLabels = False
    blocker.obstacleSettings().setIsObstacle(True)
    blocker.obstacleSettings().setFactor(2.0)
    set_rule_labels(layer, [
        (focus, focus_label),
        ('"map_no" IS NULL', blocker),
    ] + [  # one disc rule per class: a data-defined shape fill color was ignored in QGIS 3.44
        (f"{other} AND \"flood_class\" = '{cls}'", disc_label('"map_no"', 0.18, 7, hex_code, 8))
        for cls, hex_code in FLOOD_DARK.items()
    ])
    return layer


def profile_line_layer():
    """The atlas coverage layer (analysis.atlas_pages): only this page's line A-A' is drawn.

    Teal over a white casing, perpendicular end ticks, a small tick every 1,000 ft from A (the same
    spacing as the profile chart's distance axis) and the letters A and A' beyond the ends.
    """
    layer = pg_layer('analysis.atlas_pages', 'Profile line A-A\'', key='sub_id')
    teal = QColor(PROFILE_TEAL)

    def tick_line(size_mm, width_pt, placement, interval_m=None):
        tick = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Line, size_mm)
        tick.setStrokeColor(teal)
        tick.setStrokeWidth(width_pt)
        tick.setStrokeWidthUnit(PT)
        ml = QgsMarkerLineSymbolLayer(True)
        ml.setSubSymbol(QgsMarkerSymbol([tick]))
        ml.setPlacements(Qgis.MarkerLinePlacements(placement))
        if interval_m:
            ml.setInterval(interval_m)
            ml.setIntervalUnit(MAP_UNITS)
        return ml

    parts = [
        line('#ffffff', 2.8),
        line(PROFILE_TEAL, 1.6),
        tick_line(0.15 * INCH_MM, 1.2,
                  Qgis.MarkerLinePlacements(Qgis.MarkerLinePlacement.FirstVertex) | Qgis.MarkerLinePlacement.LastVertex),
        tick_line(1.8, 0.8, Qgis.MarkerLinePlacement.Interval, 1000 * FT_TO_M),
    ]
    this_page = '$id = @atlas_featureid'
    layer.setRenderer(rules_renderer([rule(parts, 'Profile line A–A′ (ticks every 1,000 ft)', this_page, 'line')]))
    # A and A' are labels (not symbols), so the label engine keeps them off other labels and yards.
    set_rule_labels(layer, [
        (this_page, end_letter_label('A', 'start_point($geometry)', 'point_n($geometry, 2)')),
        (this_page, end_letter_label('A′', 'end_point($geometry)', 'point_n($geometry, 2)')),
    ])
    return layer


def end_letter_label(text, end_expr, next_expr):
    """The letter A or A' just beyond one end of the profile line: a label placed around a point
    0.10 in out along the line's direction, top priority, overlapping only if nothing else fits."""
    s = labels(f"'{text}'", text_format(10, PROFILE_TEAL, 'bold', halo=1.2), Qgis.LabelPlacement.AroundPoint,
               10, dist_pt=1.5)
    s.geometryGeneratorEnabled = True
    s.geometryGeneratorType = Qgis.GeometryType.Point
    s.geometryGenerator = f'project({end_expr}, 0.10 * 0.0254 * @map_scale, azimuth({next_expr}, {end_expr}))'
    s.placementSettings().setOverlapHandling(Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
    return s


def profile_legend_symbol():
    """The legend patch for the profile line: casing, teal line and end ticks, no letters."""
    tick = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Line, 0.15 * INCH_MM)
    tick.setStrokeColor(QColor(PROFILE_TEAL))
    tick.setStrokeWidth(1.2)
    tick.setStrokeWidthUnit(PT)
    ends = QgsMarkerLineSymbolLayer(True)
    ends.setSubSymbol(QgsMarkerSymbol([tick]))
    ends.setPlacements(Qgis.MarkerLinePlacements(Qgis.MarkerLinePlacement.FirstVertex)
                       | Qgis.MarkerLinePlacement.LastVertex)
    return QgsLineSymbol([line('#ffffff', 2.8), line(PROFILE_TEAL, 1.6), ends])


def disc_legend_symbol():
    """The legend patch for 'other flood-exposed site': the navy numbered disc the map draws."""
    disc = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, 0.18 * INCH_MM)
    disc.setColor(QColor(FLOOD_DARK['100-yr']))
    disc.setStrokeColor(QColor('#ffffff'))
    disc.setStrokeWidth(0.6)
    disc.setStrokeWidthUnit(PT)
    number = QgsFontMarkerSymbolLayer(FONT, '7', 7, QColor('#ffffff'))
    number.setSizeUnit(PT)
    number.setFontStyle('Bold')
    return QgsMarkerSymbol([disc, number])


def main_map_layers():
    """Main-map layer stack, bottom to top."""
    return [
        hillshade_layer(), outside_mask_layer(), parks_layer(), buildings_layer(), zones_layer(),
        contours_layer(), water_layer(), streams_layer(), river_names_layer(),
        roads_layer(), rail_layer(), county_line_layer(), levees_layer(), power_layer(),
        yards_layer(), places_layer(), profile_line_layer(),
    ]


# --- Locator inset, cover and index -------------------------------------------------------------


def exposed_points_layer(name, size_pt, hex_code, focus=False):
    """Substation points of the atlas (all 33, or only this page's one when focus=True)."""
    layer = pg_layer('analysis.substation_pts', name, key='sub_id',
                     where='flood_class IS NOT NULL')
    halo = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, size_pt + 3.0)
    halo.setSizeUnit(PT)
    halo.setColor(QColor('#ffffff'))
    halo.setStrokeStyle(Qt.PenStyle.NoPen)
    dot = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, size_pt)
    dot.setSizeUnit(PT)
    dot.setColor(QColor(hex_code))
    dot.setStrokeStyle(Qt.PenStyle.NoPen)
    expr = "\"sub_id\" = attribute(@atlas_feature, 'sub_id')" if focus else ''
    layer.setRenderer(rules_renderer([rule([halo, dot] if focus else [dot], name, expr, 'marker')]))
    return layer


def inset_layers():
    """Locator inset at 1:750,000, bottom to top."""
    land = land_layer()
    rivers = pg_layer('analysis.atlas_rivers_simple', 'Rivers (inset)')
    rivers.setRenderer(single(QgsFillSymbol([fill(WATER, outline=SHORE, outline_pt=0.3)])))
    floodplain = pg_layer('analysis.atlas_floodplain_inset', 'Floodplain (inset)')
    floodplain.setRenderer(single(QgsFillSymbol([fill('#cad8e2')])))   # #9db9d1 at 50% on land, opaque
    counties = county_line_layer()
    set_labels(counties, labels("if(\"geoid\" = '29510', 'ST. LOUIS', 'ST. LOUIS COUNTY')",
                                text_format(7, TEXT_SOFT, halo=0.8, tracking_pct=10),
                                Qgis.LabelPlacement.OverPoint, 5))
    names = river_names_layer(size=7, tracking_pct=0)
    return [land, floodplain, rivers, counties, names,
            exposed_points_layer('Other flood-exposed substations', 3, '#8a8580'),
            exposed_points_layer('This map\'s substation', 8, INK, focus=True)]


def numbered_points_layer(size_in, text_pt, name):
    """All 33 substations as numbered discs in FLOOD_DARK by class (index and cover maps).

    A font marker draws the number inside the symbol, so a point displacement renderer can spread
    overlapping discs (the Castle Point pair) and keep each number on its disc.
    """
    from qgis.core import QgsCategorizedSymbolRenderer, QgsPointDisplacementRenderer, QgsRendererCategory
    layer = pg_layer('analysis.atlas_points', name, key='sub_id')

    def numbered_disc(hex_code):
        """A disc in `hex_code` with the map number on it (new symbol layers every call)."""
        disc = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, size_in * INCH_MM)
        disc.setColor(QColor(hex_code))
        disc.setStrokeColor(QColor('#ffffff'))
        disc.setStrokeWidth(0.6)
        disc.setStrokeWidthUnit(PT)
        number = QgsFontMarkerSymbolLayer(FONT, '0', text_pt, QColor('#ffffff'))
        number.setSizeUnit(PT)
        number.setFontStyle('Bold')
        number.setDataDefinedProperty(QgsSymbolLayer.Property.Character,
                                      QgsProperty.fromExpression('to_string("map_no")'))
        return QgsMarkerSymbol([disc, number])

    # One category per flood class. (A data-defined fill color on the disc was ignored inside the
    # point displacement renderer in QGIS 3.44: every disc came out in the default color.)
    categories = [QgsRendererCategory(cls, numbered_disc(hex_code), cls) for cls, hex_code in FLOOD_DARK.items()]
    classes = QgsCategorizedSymbolRenderer('flood_class', categories)
    displacement = QgsPointDisplacementRenderer()
    displacement.setEmbeddedRenderer(classes)
    # Discs closer than 1.6 disc widths are spread round one ring, so a displaced disc can't land on
    # a neighbour (19 / 20 / 33 on the riverfront, the Castle Point pair).
    displacement.setTolerance(1.6 * size_in * INCH_MM)
    displacement.setToleranceUnit(Qgis.RenderUnit.Millimeters)
    displacement.setCircleRadiusAddition(0.04 * INCH_MM)
    center = QgsMarkerSymbol([QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, 0.0)])
    displacement.setCenterSymbol(center)
    displacement.setCircleColor(QColor(0, 0, 0, 0))   # no ring outline, only the spread discs
    displacement.setCircleWidth(0)
    layer.setRenderer(displacement)
    # No labels, but the discs push other labels (river names) off themselves.
    blocker = QgsPalLayerSettings()
    blocker.drawLabels = False
    blocker.obstacleSettings().setIsObstacle(True)
    blocker.obstacleSettings().setFactor(2.0)
    set_labels(layer, blocker)
    return layer


def sheets_layer():
    """Main-map footprints of all 33 pages (the 'index of sheets')."""
    layer = pg_layer('analysis.atlas_sheets', 'Map sheet footprints', key='sub_id')
    layer.setRenderer(single(QgsFillSymbol([fill('#ffffff', 0.0, outline=TEXT_SOFT, outline_pt=0.5)])))
    return layer


def interstates_layer():
    layer = pg_layer('core.roads', 'Interstates', where="road_class = 'motorway'")
    layer.setRenderer(single(QgsLineSymbol([line('#a39a8c', 0.6)])))
    return layer


def index_layers():
    """Index map at 1:250,000, bottom to top."""
    rivers = pg_layer('analysis.atlas_rivers_simple', 'Rivers (index)')
    rivers.setRenderer(single(QgsFillSymbol([fill(WATER, outline=SHORE, outline_pt=0.3)])))
    return [hillshade_layer(max_alpha=0.30), outside_mask_layer(), simple_zones_layer('Flood zones (index)'),
            rivers, river_names_layer(size=8), interstates_layer(), county_line_layer(0.5),
            sheets_layer(), numbered_points_layer(0.20, 7, 'Map numbers (index)')]


def cover_layers():
    """Cover hero map (1:225,000, the whole city and county), bottom to top."""
    main_roads = pg_layer('core.roads', 'Main roads (cover)', where="road_class IN ('motorway','trunk','primary')")
    main_roads.setRenderer(single(QgsLineSymbol([line('#ffffff', 1.0)])))
    return [hillshade_layer(), outside_mask_layer(), parks_layer(), simple_zones_layer('Flood zones (cover)'),
            simplify(water_layer(labelled=False)), cover_streams_layer(), river_names_layer(size=11), main_roads,
            county_line_layer(), levees_layer(labelled=False, scale=0.8),
            power_layer(labelled=False, only_transmission=True),
            numbered_points_layer(0.20, 7, 'Map numbers (cover)')]


# --- Elevation profile --------------------------------------------------------------------------


def profile_dem_layer():
    """The DEM for the profile chart: Z scaled x 3.28084 so the chart's elevations are feet."""
    from qgis.core import QgsRasterLayerElevationProperties
    layer = QgsRasterLayer(str(DEM), 'DEM (profile, feet)')
    props = layer.elevationProperties()
    props.setEnabled(True)
    props.setMode(Qgis.RasterElevationMode.RepresentsElevationSurface)
    props.setZScale(3.28084)
    props.setProfileSymbology(Qgis.ProfileSurfaceSymbology.FillBelow)
    # FillBelow draws only the fill symbol (the line symbol is ignored), so the ground line is the
    # fill's outline. #d6d2cb is >= 10 dE00 from every zone band and from white (also under
    # deuteranopia / protanopia simulation); the old #e3d9c6 was 8.1 from the 500-year band.
    props.setProfileFillSymbol(QgsFillSymbol([fill(PROFILE_GROUND, outline=PROFILE_GROUND_LINE, outline_pt=0.8)]))
    props.setProfileLineSymbol(QgsLineSymbol([line(PROFILE_GROUND_LINE, 0.8)]))
    return layer


PROFILE_ZONES = [  # (name, filter, fill color, alpha, hatch (color, spacing mm, angle) or None)
    ('100-year (profile)', "flood_class = '100-yr' AND NOT coalesce(zone_subty, '') ILIKE '%FLOODWAY%'",
     FLOOD['100-yr'], 0.35, None),
    ('Floodway (profile)', "flood_class = '100-yr' AND coalesce(zone_subty, '') ILIKE '%FLOODWAY%'",
     FLOOD['100-yr'], 0.35, (FLOOD_DARK['100-yr'], 1.0, 0)),
    ('500-year (profile)', "flood_class = '500-yr'", FLOOD['500-yr'], 0.45, None),
    ('Behind levee (profile)', "flood_class = 'levee'", FLOOD['levee'], 0.50, (LEVEE_HATCH, 1.5, 45)),
]


def profile_zone_layers():
    """Flood-zone columns behind the terrain: absolute Z 300 ft, extruded 700 ft (covers 380-900 ft).

    One single-symbol layer per class: in QGIS 3.44 a rule-based renderer draws nothing in an
    elevation profile, so the class styling can't come from rules here.
    """
    layers = []
    for name, where, hex_code, alpha, hatch_spec in PROFILE_ZONES:
        layer = pg_layer('core.flood_zones', name, where=where)
        parts = [fill(hex_code, alpha)]
        if hatch_spec:
            parts.append(hatch(hatch_spec[0], 0.25, hatch_spec[1], hatch_spec[2]))
        layer.setRenderer(single(QgsFillSymbol(parts)))
        props = layer.elevationProperties()
        props.setClamping(Qgis.AltitudeClamping.Absolute)
        props.setZOffset(300)
        props.setExtrusionEnabled(True)
        props.setExtrusionHeight(700)
        props.setRespectLayerSymbology(True)
        props.setType(Qgis.VectorProfileType.IndividualFeatures)
        layers.append(layer)
    return layers


def profile_substation_layer():
    """Substation points clamped to the terrain: a dark square with 'Substation' above it."""
    layer = pg_layer('analysis.substation_pts', 'Substation (profile)', key='sub_id')
    square = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Square, 0.1 * INCH_MM)
    square.setColor(QColor(INK))
    square.setStrokeColor(QColor('#ffffff'))
    square.setStrokeWidth(0.5)
    square.setStrokeWidthUnit(PT)
    word = QgsFontMarkerSymbolLayer(FONT, 'Substation', 7.5, QColor(INK))
    word.setSizeUnit(PT)
    word.setFontStyle('Semibold')
    word.setStrokeWidth(0)        # no halo: a white stroke eats the thin glyphs at 7.5 pt
    word.setOffset(QPointF(0, -9))
    word.setOffsetUnit(PT)
    symbol = QgsMarkerSymbol([square, word])
    layer.setRenderer(single(symbol))
    props = layer.elevationProperties()
    props.setClamping(Qgis.AltitudeClamping.Terrain)
    props.setRespectLayerSymbology(True)
    props.setProfileMarkerSymbol(symbol.clone())
    return layer


def profile_levee_layer():
    """Levees and floodwalls crossing the profile line: a dark triangle on the ground."""
    layer = pg_layer('core.flood_levees', 'Levee crossing (profile)')
    layer.setRenderer(single(QgsLineSymbol([line(INK, 1.0)])))
    tri = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Triangle, 0.09 * INCH_MM)
    tri.setColor(QColor(INK))
    tri.setStrokeColor(QColor('#ffffff'))
    tri.setStrokeWidth(0.4)
    tri.setStrokeWidthUnit(PT)
    tri.setOffset(QPointF(0, -0.05 * INCH_MM))
    props = layer.elevationProperties()
    props.setClamping(Qgis.AltitudeClamping.Terrain)
    props.setRespectLayerSymbology(False)
    props.setProfileMarkerSymbol(QgsMarkerSymbol([tri]))
    return layer
