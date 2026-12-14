"""Draw the QGIS grid QC error map (web/public/img/qgis-grid-qc-errors.png, 1600 x 1000 px).

Called by run_grid_qc.py after the model has run; not meant to be run on its own.
Look: the mono basemap of the Utilities page (render_basemap.py), power lines in the site's red
voltage ramp (POWER in web/src/map/palette.js), and one marker per QC check that differs in shape
AND color (Okabe-Ito colors, which stay apart for the common kinds of color blindness).
"""
from qgis.core import (
    Qgis, QgsFillSymbol, QgsLayerTreeLayer, QgsLayout, QgsLayoutExporter, QgsLayoutItemLabel,
    QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemPicture, QgsLayoutItemScaleBar,
    QgsLayoutMeasurement, QgsLayoutPoint, QgsLayoutSize, QgsLegendRenderer, QgsLegendStyle,
    QgsLineSymbol, QgsMarkerSymbol, QgsPathResolver, QgsProject, QgsRuleBasedRenderer,
    QgsSimpleLineSymbolLayer, QgsSimpleMarkerSymbolLayer, QgsSimpleMarkerSymbolLayerBase,
    QgsSingleSymbolRenderer, QgsSymbolLayerUtils, QgsTextFormat,
)
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont

import render_basemap as rb

# --- Config -----------------------------------------------------------------------------------
PAGE_MM = (320, 200)
DPI = 127                    # 320 mm x 200 mm at 127 DPI = 1600 x 1000 px
PX = 25.4 / 96               # one 96-DPI screen pixel in mm (the site's line widths are in px)
FONT = 'Segoe UI'
TEXT = '#2a2622'             # = POWER.substation, the site's dark text color
MUTED = '#5c626b'

# POWER in web/src/map/palette.js. Widths: the site's zoom-11 widths (TIERS in Utilities.jsx).
POWER_TIERS = [  # drawn bottom to top
    ('Minor / distribution', "\"voltage_class\" IN ('minor_unknown', 'distribution')", '#7a5d53', 0.6, False),
    ('Voltage not tagged', "\"voltage_class\" = 'line_unknown'", '#8a6a5e', 1.4, True),
    ('34.5 kV', "\"voltage_class\" = 'subtransmission'", '#dd5a35', 1.6, False),
    ('138 kV', "\"voltage_class\" = 'transmission' AND \"kv_max\" < 300", '#b8261b', 2.4, False),
    ('345 kV', "\"voltage_class\" = 'transmission' AND \"kv_max\" >= 300", '#7f0000', 3.25, False),
]

# One marker per check, drawn bottom to top: (model output, legend label, shape, fill, stroke, size mm).
Shape = QgsSimpleMarkerSymbolLayerBase.Shape
QC_STYLES = [
    ('Line crossings', 'Line crossing, no shared vertex', Shape.Cross2, '#009E73', '#009E73', 2.6),
    ('Substations without a line', 'Substation, no line within 35 m', Shape.Square, '#ffffff', '#1a1a1a', 2.0),
    ('Voltage mismatches', 'Voltage mismatch outside a yard', Shape.Diamond, '#F0E442', '#1a1a1a', 3.0),
    ('Unexplained dangles', 'Dangling 34.5-345 kV end', Shape.Circle, '#0072B2', '#ffffff', 2.4),
]


# --- Layer styles -----------------------------------------------------------------------------


def power_renderer():
    """Rule-based renderer: every white casing below every colored line (symbol levels)."""
    root = QgsRuleBasedRenderer.Rule(None)
    for i, (label, expr, color, width_px, dotted) in enumerate(POWER_TIERS):
        layers = []
        if width_px >= 1:  # thin minor lines get no casing, as on the site
            casing = QgsSimpleLineSymbolLayer(QColor(255, 255, 255, 230), (width_px + 1.5) * PX)
            casing.setPenCapStyle(Qt.PenCapStyle.RoundCap)
            casing.setRenderingPass(i)
            layers.append(casing)
        core = QgsSimpleLineSymbolLayer(QColor(color), width_px * PX)
        core.setPenCapStyle(Qt.PenCapStyle.FlatCap if dotted else Qt.PenCapStyle.RoundCap)
        core.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if dotted:
            core.setUseCustomDashPattern(True)
            core.setCustomDashVector([1 * width_px * PX, 1.5 * width_px * PX])
        core.setRenderingPass(len(POWER_TIERS) + i)
        layers.append(core)
        root.appendChild(QgsRuleBasedRenderer.Rule(QgsLineSymbol(layers), filterExp=expr, label=label))
    renderer = QgsRuleBasedRenderer(root)
    renderer.setUsingSymbolLevels(True)
    return renderer


def marker_renderer(shape, fill, stroke, size_mm):
    """A single-symbol renderer with one simple marker.

    The x (Cross2) is only a stroke, so it gets a thick stroke and a wider white x underneath as a
    halo, which keeps it readable where it sits on a red power line.
    """
    layers = []
    if shape == Shape.Cross2:
        halo = QgsSimpleMarkerSymbolLayer(shape, size_mm + 0.4)
        halo.setStrokeColor(QColor('#ffffff'))
        halo.setStrokeWidth(1.1)
        layers.append(halo)
    marker = QgsSimpleMarkerSymbolLayer(shape, size_mm)
    marker.setColor(QColor(fill))
    marker.setStrokeColor(QColor(stroke))
    marker.setStrokeWidth(0.6 if shape == Shape.Cross2 else 0.25)
    layers.append(marker)
    return QgsSingleSymbolRenderer(QgsMarkerSymbol(layers))


# --- Layout items -----------------------------------------------------------------------------


def text_format(size, color=TEXT, bold=False):
    font = QFont(FONT)
    font.setBold(bold)
    fmt = QgsTextFormat()
    fmt.setFont(font)
    fmt.setSize(size)
    fmt.setColor(QColor(color))
    return fmt


def add_label(layout, text, x, y, w, h, size, color=TEXT, bold=False, align=Qt.AlignmentFlag.AlignLeft):
    label = QgsLayoutItemLabel(layout)
    label.setText(text)
    label.setTextFormat(text_format(size, color, bold))
    label.setHAlign(align)
    label.attemptMove(QgsLayoutPoint(x, y))
    label.attemptResize(QgsLayoutSize(w, h))
    layout.addLayoutItem(label)
    return label


def add_map(layout, layers, extent):
    """The map frame (left part of the page)."""
    item = QgsLayoutItemMap(layout)
    item.attemptMove(QgsLayoutPoint(6, 20))
    item.attemptResize(QgsLayoutSize(206, 174))
    item.setCrs(layers[0].crs())
    item.setLayers(layers)
    item.setBackgroundColor(QColor(rb.PALETTES['mono']['outside']))
    item.setFrameEnabled(True)
    item.setFrameStrokeColor(QColor('#9aa0a6'))
    item.setFrameStrokeWidth(QgsLayoutMeasurement(0.3))
    layout.addLayoutItem(item)
    item.zoomToExtent(extent)
    return item


def add_legend(layout, map_item, qc_layers, power_layer):
    """Legend: the QC markers first (the subject), then the power line tiers."""
    legend = QgsLayoutItemLegend(layout)
    legend.setLinkedMap(map_item)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.removeAllChildren()
    qc_group = root.addGroup('QC findings (QGIS model)')
    for layer in reversed(qc_layers):  # top-drawn first
        qc_group.addChildNode(QgsLayerTreeLayer(layer))
    lines_group = root.addGroup('Power lines (OSM)')
    node = QgsLayerTreeLayer(power_layer)
    lines_group.addChildNode(node)
    QgsLegendRenderer.setNodeLegendStyle(node, QgsLegendStyle.Style.Hidden)  # tiers only, no title
    legend.setTitle('')
    for style, size, bold in ((QgsLegendStyle.Style.Group, 10.5, True),
                              (QgsLegendStyle.Style.Subgroup, 9.5, False),
                              (QgsLegendStyle.Style.SymbolLabel, 9.5, False)):
        st = legend.rstyle(style)
        st.setTextFormat(text_format(size, TEXT, bold))
        if style == QgsLegendStyle.Style.Group:
            st.setMargin(QgsLegendStyle.Side.Top, 4)
    legend.setSymbolWidth(7)
    legend.setSymbolHeight(4)
    legend.setBackgroundEnabled(False)
    legend.setFrameEnabled(False)
    legend.attemptMove(QgsLayoutPoint(218, 20))
    layout.addLayoutItem(legend)
    legend.adjustBoxSize()
    return legend


def add_scalebar(layout, map_item):
    bar = QgsLayoutItemScaleBar(layout)
    bar.setStyle('Single Box')
    bar.setLinkedMap(map_item)
    bar.setUnits(Qgis.DistanceUnit.Miles)  # US units for the owner's audience: 0-2-4-6 mi
    bar.setUnitLabel('mi')
    bar.setUnitsPerSegment(2)
    bar.setNumberOfSegments(3)
    bar.setNumberOfSegmentsLeft(0)
    bar.setHeight(1.6)
    bar.setTextFormat(text_format(8.5))
    bar.setBackgroundEnabled(True)
    bar.setBackgroundColor(QColor(255, 255, 255, 220))
    bar.attemptMove(QgsLayoutPoint(9, 179))
    layout.addLayoutItem(bar)
    bar.update()


def add_north_arrow(layout, map_item):
    """A north arrow that points to true north (UTM grid north is ~1.6 degrees off here)."""
    arrow = QgsLayoutItemPicture(layout)
    arrow.setPicturePath(QgsSymbolLayerUtils.svgSymbolNameToPath('arrows/NorthArrow_02.svg', QgsPathResolver()))
    arrow.setLinkedMap(map_item)
    arrow.setNorthMode(QgsLayoutItemPicture.NorthMode.TrueNorth)
    arrow.setSvgFillColor(QColor(TEXT))
    arrow.setSvgStrokeColor(QColor(TEXT))
    arrow.attemptMove(QgsLayoutPoint(199, 24))
    arrow.attemptResize(QgsLayoutSize(9, 11))
    layout.addLayoutItem(arrow)


# --- Main -------------------------------------------------------------------------------------


def render_map(inputs, results, png_path):
    """Draw the error map from the model inputs and results (layers opened by run_grid_qc.py)."""
    project = QgsProject.instance()
    project.clear()
    mono = rb.PALETTES['mono']

    power = inputs['power_lines']
    power.setName('Power lines')
    power.setRenderer(power_renderer())
    qc_layers = []
    for name, label, shape, fill, stroke, size in QC_STYLES:
        layer = results[name]
        layer.setName(f'{label} ({layer.featureCount()})')
        layer.setRenderer(marker_renderer(shape, fill, stroke, size))
        qc_layers.append(layer)
    edge = inputs['study_boundary']
    edge.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
        {'style': 'no', 'outline_color': mono['county'], 'outline_width': '0.25', 'outline_style': 'dash'})))

    base = rb.base_layers(mono)                     # land, parks, water, streams
    ref = rb.ref_layers(mono)[:2]                   # roads and rail (county lines left out)
    bottom_to_top = base + ref + [edge, power] + qc_layers
    project.addMapLayers(bottom_to_top, False)

    layout = QgsLayout(project)
    layout.initializeDefaults()
    page = layout.pageCollection().page(0)
    page.setPageSize(QgsLayoutSize(*PAGE_MM))
    extent = edge.extent()
    extent.scale(1.03)
    map_item = add_map(layout, list(reversed(bottom_to_top)), extent)

    add_label(layout, 'Power grid QC with a QGIS Graphical Modeler model', 6, 5, 300, 9, 17, bold=True)
    add_label(layout, f'St. Louis region · OpenStreetMap power network · EPSG:26915 · QGIS '
                      f'{Qgis.version().split("-")[0]}', 6, 13.2, 300, 6, 9.5, MUTED)
    add_legend(layout, map_item, qc_layers, power)
    add_scalebar(layout, map_item)
    add_north_arrow(layout, map_item)
    add_label(layout, 'Data © OpenStreetMap contributors (ODbL)', 218, 188, 96, 6, 8, MUTED)

    # Render the page to an image and save it with Qt. (exportToImage() also tries to write
    # georeferencing into the PNG through GDAL, which only prints an error for PNGs.)
    image = QgsLayoutExporter(layout).renderPageToImage(0, QSize(), DPI)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    if image.isNull() or not image.save(str(png_path)):
        raise RuntimeError(f'Could not save {png_path}')
    print(f'Saved {png_path.relative_to(rb.REPO)} ({image.width()} x {image.height()} px)')
    project.clear()

