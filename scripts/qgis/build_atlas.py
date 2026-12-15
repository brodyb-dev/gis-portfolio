"""Build the QGIS Print Layout + Atlas map book "Substations and FEMA Flood Zones" and export it as one PDF.

The book (Tabloid 17 x 11 in, landscape; design notes in docs/qgis-atlas.md):
  page 1        cover: hero map and three headline numbers
  page 2        index: map of the 33 sheet footprints with numbered sites, and a table of sheets
  pages 3-35    one atlas page per flood-exposed substation (QGIS Atlas = ArcGIS Pro Map Series):
                main map, locator inset, elevation profile A-A', title block, facts, legend, credits
  page 36       notes and sources
Three layouts (cover + index, atlas, notes) are exported separately and merged with pypdf, because
one layout can't mix static pages and atlas pages with a running page number.

Run with the QGIS Python, from the repo root, with PostgreSQL running:
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\build_atlas.py
Options:
  --maps 1,9,25      export only these atlas maps, into the scratch folder (a quick test)
  --skip-data        don't rerun atlas_data.py (SQL, DEM sampling, facts report)
  --project-only     save scripts/qgis/atlas.qgz and the .qpt template, export nothing

Outputs:
  web/public/docs/substation-floodplain-atlas.pdf   the map book
  web/public/img/atlas/page-XX.png                  six gallery thumbnails, rendered from the PDF
  scripts/qgis/atlas.qgz, scripts/qgis/atlas_page.qpt   project and atlas-page template (no passwords)
  docs/atlas-facts.md                               every number the PDF prints (atlas_data.py)
"""
import argparse
import math
import os
import sys
import tempfile
import time
from pathlib import Path

import atlas_data
from pdf_shrink import shrink_images, shrink_writer_pages
from render_basemap import REPO, check_no_secrets, start_qgis, strip_save_user

from qgis.core import (  # noqa: E402
    Qgis, QgsBasicNumericFormat, QgsCoordinateReferenceSystem, QgsFillSymbol, QgsLayerTreeGroup,
    QgsLayoutExporter, QgsLayoutFrame, QgsLayoutItemAttributeTable, QgsLayoutItemElevationProfile,
    QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemPicture, QgsLayoutItemPolyline,
    QgsLayoutItemScaleBar, QgsLayoutItemShape, QgsLayoutMeasurement, QgsLayoutObject, QgsLayoutPoint,
    QgsLayoutSize, QgsLayoutTableColumn, QgsLegendStyle, QgsLineSymbol, QgsPrintLayout, QgsProject, QgsProperty,
    QgsRasterDemTerrainProvider, QgsReadWriteContext, QgsRectangle, QgsSymbolLayer, QgsLayoutItemPage,
    QgsLayoutTable, QgsLayoutItemMapOverview, QgsLegendRenderer, QgsLayerTree, QgsMargins, QgsPointXY,
    QgsCoordinateTransform, QgsLayoutRenderContext, QgsConditionalStyle, QgsLayoutItem,
)
from qgis.PyQt.QtCore import QPointF, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QPolygonF  # noqa: E402

import atlas_layers as L  # noqa: E402

# --- Config -----------------------------------------------------------------------------------
OUT_PDF = REPO / 'web' / 'public' / 'docs' / 'substation-floodplain-atlas.pdf'
THUMB_DIR = REPO / 'web' / 'public' / 'img' / 'atlas'
PROJECT_FILE = REPO / 'scripts' / 'qgis' / 'atlas.qgz'
TEMPLATE_FILE = REPO / 'scripts' / 'qgis' / 'atlas_page.qpt'
NORTH_ARROW = REPO / 'scripts' / 'qgis' / 'styles' / 'north_arrow_clean.svg'   # same arrow as the other print maps
SCRATCH = Path(os.environ.get('TEMP', REPO / 'logs')) / 'atlas-build'

PAGE_W, PAGE_H = 17.0, 11.0      # inches, Tabloid landscape
DPI = 150                        # atlas pages; only affects raster content (the hillshade: 10 m cells)
OVERVIEW_DPI = 100               # cover and index: at these small scales the hillshade is texture
MAX_PDF_MB = 20  # an 11x17 map book with vector maps; 19.4 MB measured 2026-12-14 (whole-county cover)
THUMB_WIDTH = 1600               # px; gallery images (the site scales them down)
SITE_URL = 'github.com/brodyb-dev/gis-portfolio'
CRS = QgsCoordinateReferenceSystem('EPSG:26996')   # NAD83 / Missouri East: < 0.2 deg grid convergence
IN = Qgis.LayoutUnit.Inches
# The cover shows all of St. Louis City and County (54 x 56 km) and all 33 numbered discs in the
# 11.2 x 11 in of map right of the title panel. The county is lifted a little so its south tip
# clears the credit strip in the lower right.
COVER_SCALE = 225000
COVER_LIFT_IN = 0.25
INDEX_SCALE = 250000
INSET_SCALE = 750000

TITLE_SERIES = 'SUBSTATIONS AND FEMA FLOOD ZONES · ST. LOUIS CITY AND COUNTY'
AUTHOR = 'Brody G.'
BYLINE = 'Prepared by Brody G. · QGIS 3.44.15 LTR · github.com/brodyb-dev'
# House style shared with the other print maps: a 1.6 mm navy rule over the title column,
# a navy bold caps kicker and a near-black title.
NAVY = '#1F324D'
TITLE_INK = '#14171A'
BAR_H = 1.6 / 25.4   # inches


def masthead(layout, x, y, w, kicker, page=0, kicker_w=None):
    """Navy rule at (x, y) across `w`, then the navy bold caps kicker under it. Returns the next free y."""
    add_box(layout, (x, y, w, BAR_H), NAVY, page=page)
    add_label(layout, kicker, (x, y + 0.12, kicker_w or w, 0.2), L.text_format(7.5, NAVY, 'bold'), page=page)
    return y + 0.34
DISCLAIMER = 'Screening from public data, not for engineering, regulatory or emergency use.'


# --- Layout helpers (positions and sizes in inches, origin top-left of the page) -----------------


def place(item, x, y, w, h, page=0):
    """Resize and move a layout item; `page` is 0-based."""
    item.attemptResize(QgsLayoutSize(w, h, IN))
    item.attemptMove(QgsLayoutPoint(x, y, IN), page=page)


def add_label(layout, text, box, fmt, halign=Qt.AlignmentFlag.AlignLeft, valign=Qt.AlignmentFlag.AlignTop,
              page=0, item_id=None):
    """A text item; [% expression %] parts are evaluated (atlas fields, aggregates)."""
    label = QgsLayoutItemLabel(layout)
    label.setText(text)
    label.setTextFormat(fmt)
    label.setHAlign(halign)
    label.setVAlign(valign)
    label.setMarginX(0)
    label.setMarginY(0)
    if item_id:
        label.setId(item_id)
    layout.addLayoutItem(label)
    place(label, *box, page=page)
    return label


def add_box(layout, box, fill_hex, alpha=1.0, stroke_hex=None, stroke_pt=0.0, radius_in=0.0, page=0):
    """A filled rectangle (optionally rounded, optionally outlined)."""
    shape = QgsLayoutItemShape(layout)
    shape.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
    shape.setSymbol(QgsFillSymbol([L.fill(fill_hex, alpha, outline=stroke_hex, outline_pt=stroke_pt)]))
    if radius_in:
        shape.setCornerRadius(QgsLayoutMeasurement(radius_in, IN))
    layout.addLayoutItem(shape)
    place(shape, *box, page=page)
    return shape


def add_rule(layout, x1, x2, y, hex_code='#e3e0d9', width_pt=0.5, page=0):
    """A thin horizontal line between table rows."""
    mm = 25.4
    page_y = layout.pageCollection().page(page).pos().y() if page else 0.0
    poly = QPolygonF([QPointF(x1 * mm, y * mm + page_y), QPointF(x2 * mm, y * mm + page_y)])
    item = QgsLayoutItemPolyline(poly, layout)
    item.setSymbol(QgsLineSymbol([L.line(hex_code, width_pt)]))
    layout.addLayoutItem(item)
    return item


def neatline(item):
    """The 0.5 pt #3b3a36 frame around every map and chart."""
    item.setFrameEnabled(True)
    item.setFrameStrokeColor(QColor(L.TEXT))
    item.setFrameStrokeWidth(QgsLayoutMeasurement(0.5, Qgis.LayoutUnit.Points))


def new_layout(project, name, pages):
    """A Tabloid landscape print layout with `pages` pages."""
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName(name)
    collection = layout.pageCollection()
    collection.page(0).setPageSize(QgsLayoutSize(PAGE_W, PAGE_H, IN))
    for _ in range(pages - 1):
        page = QgsLayoutItemPage(layout)
        page.setPageSize(QgsLayoutSize(PAGE_W, PAGE_H, IN))
        collection.addPage(page)
    layout.renderContext().setDpi(DPI)
    project.layoutManager().addLayout(layout)
    return layout


def add_map(layout, box, layers, item_id, page=0, background=L.OUTSIDE):
    """A map item in EPSG:26996 that always draws its own layer list (top layer first)."""
    m = QgsLayoutItemMap(layout)
    m.setId(item_id)
    m.setCrs(CRS)
    m.setLayers(list(reversed(layers)))   # the layer lists are bottom first
    m.setKeepLayerSet(True)
    m.setBackgroundColor(QColor(background))
    m.setLabelMargin(QgsLayoutMeasurement(0.06, IN))
    layout.addLayoutItem(m)
    place(m, *box, page=page)
    neatline(m)
    return m


def exact_count(layer):
    """Feature count by iterating. PostGIS layers use estimated metadata, so featureCount() can be a
    stale table-statistics estimate right after atlas_data.py rebuilds the coverage table."""
    return sum(1 for _ in layer.getFeatures())


def centre_map(m, centre, scale):
    """Center a map item on a point (in EPSG:26996) at a fixed scale."""
    w_m = m.rect().width() / 1000 * scale    # rect() is in layout mm
    h_m = m.rect().height() / 1000 * scale
    m.setExtent(QgsRectangle(centre.x() - w_m / 2, centre.y() - h_m / 2, centre.x() + w_m / 2, centre.y() + h_m / 2))
    m.setScale(scale)


def county_centre(layer):
    """Center of the study area in EPSG:26996."""
    tr = QgsCoordinateTransform(layer.crs(), CRS, QgsProject.instance())
    return tr.transformBoundingBox(layer.extent()).center()


def number_format(decimals=0):
    fmt = QgsBasicNumericFormat()
    fmt.setShowThousandsSeparator(True)
    fmt.setNumberDecimalPlaces(decimals)
    fmt.setShowTrailingZeros(False)
    return fmt


def scale_bar(layout, main, box, units, unit_label, segment_expr, segments, decimals=0, page=0):
    """A 'single box' scale bar in feet or miles; the segment size follows the page scale."""
    bar = QgsLayoutItemScaleBar(layout)
    bar.setStyle('Single Box')
    bar.setLinkedMap(main)
    bar.setUnits(units)
    bar.setUnitLabel(unit_label)
    bar.setNumberOfSegments(segments)
    bar.setNumberOfSegmentsLeft(0)
    bar.setSegmentSizeMode(Qgis.ScaleBarSegmentSizeMode.Fixed)
    bar.setUnitsPerSegment(1)
    bar.setHeight(1.6)
    bar.setLabelBarSpace(0.8)
    bar.setBoxContentSpace(0.4)
    bar.setTextFormat(L.text_format(7, L.TEXT))
    bar.setNumericFormat(number_format(decimals))
    bar.setLineSymbol(QgsLineSymbol([L.line(L.TEXT, 0.5)]))
    bar.setFillSymbol(QgsFillSymbol([L.fill(L.TEXT)]))
    bar.setAlternateFillSymbol(QgsFillSymbol([L.fill('#ffffff')]))
    bar.dataDefinedProperties().setProperty(QgsLayoutObject.DataDefinedProperty.ScalebarSegmentWidth,
                                            QgsProperty.fromExpression(segment_expr))
    layout.addLayoutItem(bar)
    place(bar, *box, page=page)
    bar.refreshDataDefinedProperty()
    return bar


def north_arrow(layout, main, box, page=0):
    arrow = QgsLayoutItemPicture(layout)
    arrow.setPicturePath(str(NORTH_ARROW))
    arrow.setLinkedMap(main)
    arrow.setNorthMode(QgsLayoutItemPicture.NorthMode.TrueNorth)
    arrow.setResizeMode(QgsLayoutItemPicture.ResizeMode.Zoom)
    layout.addLayoutItem(arrow)
    place(arrow, *box, page=page)
    return arrow


# --- Atlas page ---------------------------------------------------------------------------------


def legend_layer_names(legend):
    """Give the legend's layer nodes plain titles (layer names stay technical in the project)."""
    titles = {'Flood zones': 'Flood zones (FEMA NFHL)', 'Levees and floodwalls': 'Levees',
              'Power lines': 'Power lines (OSM voltage tag)', 'Substations': 'Substations',
              "Profile line A-A'": 'Profile'}
    for node in legend.model().rootGroup().findLayers():
        node.setCustomProperty('legend/title-label', titles.get(node.layer().name(), node.layer().name()))


PROFILE_PLOT_LEFT_IN = 0.69   # where distance 0 sits (item left 0.40 + margin + y labels)
LEGEND_BOTTOM_IN = 9.76   # the credits block starts below this on every atlas page


def atlas_legend(layout, main, layers, box):
    """Legend linked to the main map, listing only what each page draws.

    Two columns with a fixed break: flood zones, levees and the profile on the left; power lines and
    substations on the right, so a group never splits from its heading. It resizes to its contents;
    check_legends() fails the build if any page's legend runs into the credits.
    """
    from qgis.core import QgsMapLayerLegendUtils
    legend = QgsLayoutItemLegend(layout)
    legend.setId('legend')
    legend.setLinkedMap(main)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.clear()
    by_name = {lyr.name(): lyr for lyr in layers}
    nodes = {}
    for name in ('Flood zones', 'Levees and floodwalls', "Profile line A-A'", 'Power lines', 'Substations'):
        nodes[name] = root.addLayer(by_name[name])
    nodes['Power lines'].setCustomProperty('legend/column-break', '1')
    # Patches that match the map: the numbered disc and the focus square (yard rules 1 and 2), and the
    # profile line without its letters.
    QgsMapLayerLegendUtils.setLegendNodeCustomSymbol(nodes['Substations'], 1, L.disc_legend_symbol())
    QgsMapLayerLegendUtils.setLegendNodeCustomSymbol(nodes['Substations'], 2, L.focus_legend_symbol())
    QgsMapLayerLegendUtils.setLegendNodeCustomSymbol(nodes["Profile line A-A'"], 0, L.profile_legend_symbol())
    for node in nodes.values():
        legend.model().refreshLayerLegend(node)
    legend_layer_names(legend)
    legend.setLegendFilterByMapEnabled(True)
    legend.setTitle('')
    legend.setColumnCount(2)
    legend.setSplitLayer(False)
    legend.setEqualColumnWidth(False)
    legend.setSymbolWidth(0.30 * 25.4)
    legend.setSymbolHeight(0.13 * 25.4)
    legend.setResizeToContents(True)
    legend.setReferencePoint(QgsLayoutItem.ReferencePoint.UpperLeft)
    legend.setBoxSpace(0)
    legend.setColumnSpace(5)
    for kind in (QgsLegendStyle.Style.Group, QgsLegendStyle.Style.Subgroup):
        style = legend.style(kind)
        style.setTextFormat(L.text_format(8, L.INK, 'semibold'))
        style.setMargin(QgsLegendStyle.Side.Top, 1.4)
        legend.setStyle(kind, style)
    style = legend.style(QgsLegendStyle.Style.SymbolLabel)
    style.setTextFormat(L.text_format(7.5, L.TEXT))
    legend.setStyle(QgsLegendStyle.Style.SymbolLabel, style)
    style = legend.style(QgsLegendStyle.Style.Symbol)
    style.setMargin(QgsLegendStyle.Side.Top, 0.8)
    legend.setStyle(QgsLegendStyle.Style.Symbol, style)
    legend.setFrameEnabled(False)
    legend.setBackgroundEnabled(False)
    layout.addLayoutItem(legend)
    place(legend, *box)
    return legend


def check_legends(layout):
    """Step through every atlas page and measure the legend. Returns (problems, lowest bottom in inches):
    problems lists the pages whose legend ends below LEGEND_BOTTOM_IN or past the right margin."""
    atlas = layout.atlas()
    legend = layout.itemById('legend')
    too_big, lowest = [], 0.0
    atlas.beginRender()
    for i in range(atlas.count()):
        atlas.seekTo(i)
        legend.updateFilterByMap(False)
        legend.adjustBoxSize()
        rect = legend.sceneBoundingRect()          # layout units: mm
        bottom_in, right_in = rect.bottom() / 25.4, rect.right() / 25.4
        map_no = layout.reportContext().feature()['map_no']
        lowest = max(lowest, bottom_in)
        if bottom_in > LEGEND_BOTTOM_IN or right_in > PAGE_W - 0.40:
            too_big.append(f'map {map_no}: legend ends at {bottom_in:.2f} in (limit {LEGEND_BOTTOM_IN}), '
                           f'right edge {right_in:.2f} in')
    atlas.endRender()
    return too_big, lowest


def profile_item(layout, project, box):
    """The elevation profile chart, driven by the atlas line, distance and height in feet."""
    item = QgsLayoutItemElevationProfile(layout)
    item.setId('profile')
    item.setCrs(CRS)
    item.setAtlasDriven(True)
    item.setTolerance(30)          # meters: the substation point and levee lines register
    item.setDistanceUnit(Qgis.DistanceUnit.Feet)
    # The profile draws its first layer at the bottom: zone bands, then the terrain over them.
    layers = L.profile_zone_layers() + [L.profile_dem_layer(), L.profile_levee_layer(), L.profile_substation_layer()]
    for lyr in layers:
        project.addMapLayer(lyr, False)
    item.setLayers(layers)
    plot = item.plot()
    plot.setChartBackgroundSymbol(QgsFillSymbol([L.fill('#ffffff')]))
    plot.setChartBorderSymbol(QgsFillSymbol([L.fill('#ffffff', 0.0, outline='#b8b2a8', outline_pt=0.3)]))
    plot.setMargins(QgsMargins(2, 5, 3, 1))   # mm; a strip on top for the unit label and A / A'
    invisible = QgsLineSymbol([L.line('#ffffff', 0.1, 0.0)])
    for axis, major, label_every, decimals in ((plot.xAxis(), 1000, 1000, 0), (plot.yAxis(), 20, 20, 0)):
        axis.setGridIntervalMajor(major)
        axis.setGridIntervalMinor(major / 2)
        axis.setLabelInterval(label_every)
        axis.setGridMajorSymbol(QgsLineSymbol([L.line('#e3e0d9', 0.25)]))
        axis.setGridMinorSymbol(invisible.clone())
        axis.setTextFormat(L.text_format(7, L.TEXT))
        axis.setNumericFormat(number_format(decimals))
    plot.xAxis().setLabelSuffix(' ft')
    plot.xAxis().setLabelSuffixPlacement(Qgis.PlotAxisSuffixPlacement.LastLabel)
    props = item.dataDefinedProperties()
    P = QgsLayoutObject.DataDefinedProperty
    props.setProperty(P.ElevationProfileMinimumElevation, QgsProperty.fromExpression('"y_min_ft"'))
    props.setProperty(P.ElevationProfileMaximumElevation, QgsProperty.fromExpression('"y_max_ft"'))
    props.setProperty(P.ElevationProfileMinimumDistance, QgsProperty.fromValue(0))
    props.setProperty(P.ElevationProfileMaximumDistance, QgsProperty.fromExpression('"length_ft"'))
    layout.addLayoutItem(item)
    place(item, *box)
    # Neatline as a separate outline rectangle: in QGIS 3.44 the profile item's own frame comes out
    # in the PDF at the wrong scale (a small box at the item's corner); image exports are fine.
    add_box(layout, box, '#ffffff', 0.0, stroke_hex=L.TEXT, stroke_pt=0.5)
    return item


def fact_rows():
    """(label, value expression) pairs of the fact block; every value is a column of atlas_pages."""
    return [
        ('FEMA zone', '"fact_zone"'),
        ('Yard in zone', '"fact_share"'),
        ('Voltage (OSM tag)', '"fact_voltage"'),
        ('Operator (OSM tag)', '"fact_operator"'),
        ('Road access, 100-yr flood', '"fact_access"'),
        ('Nearest connected dry road', '"fact_dry_road"'),
        ('Nearest levee or floodwall', '"fact_levee"'),
        ('Ground at the substation', '"fact_ground"'),
    ]


def credits_text(facts):
    """Seven short credit lines; the byline last and short so the page number fits beside it."""
    return '\n'.join([
        f'Flood zones, floodway, levees: FEMA NFHL, retrieved {atlas_data.NFHL_ZONES_PULLED} '
        f'(levees {atlas_data.NFHL_LEVEES_PULLED}).',
        f'Power, roads, rail: © OpenStreetMap contributors, ODbL (Geofabrik extract, {osm_date_text(facts)}).',
        f'Buildings: Overture Maps Foundation, ODbL (release {atlas_data.OVERTURE_RELEASE}). '
        f'Water: USGS NHD ({atlas_data.NHD_PULLED}).',
        f'Elevation: USGS 3DEP 10 m DEM, resampled by the service from 1 m lidar ({atlas_data.DEM_PULLED}).',
        f'Boundaries: US Census TIGER/Line {atlas_data.TIGER_YEAR}. NAD83 / Missouri East (EPSG:26996), NAVD 88.',
        DISCLAIMER,
        BYLINE,
    ])


def osm_date_text(facts):
    osm = facts['osm_date']
    return f'{osm:%B} {osm.day}, {osm.year}' if osm else 'date unknown'


def build_atlas_layout(project, coverage, main_layers, inset_layers, facts):
    """The 33 atlas pages: one layout page, repeated by the atlas for each profile line."""
    layout = new_layout(project, 'Atlas pages', 1)
    atlas = layout.atlas()
    atlas.setCoverageLayer(coverage)
    atlas.setEnabled(True)
    atlas.setHideCoverage(False)
    atlas.setSortFeatures(True)
    atlas.setSortExpression('"map_no"')
    atlas.setPageNameExpression("'map-' || lpad(to_string(\"map_no\"), 2, '0')")

    # Main map: extent from the frame_* columns (fixed 1:12,000 or 1:24,000), north up.
    main = add_map(layout, (0.40, 0.40, 11.00, 7.30), main_layers, 'main')
    P = QgsLayoutObject.DataDefinedProperty
    for prop, field in ((P.MapXMin, 'frame_xmin'), (P.MapYMin, 'frame_ymin'),
                        (P.MapXMax, 'frame_xmax'), (P.MapYMax, 'frame_ymax')):
        main.dataDefinedProperties().setProperty(prop, QgsProperty.fromExpression(f'"{field}"'))
    first = next(coverage.getFeatures())
    main.setExtent(QgsRectangle(first['frame_xmin'], first['frame_ymin'], first['frame_xmax'], first['frame_ymax']))

    # Scale bar and north arrow panel, inside the map, lower left. (Wider than 3.0 in:
    # a 0.5 mi bar is 2.64 in long at 1:12,000.)
    panel = add_box(layout, (0.55, 6.86, 3.80, 0.72), '#ffffff', 0.9)
    main.addLabelBlockingItem(panel)
    north_arrow(layout, main, (0.62, 6.93, 0.35, 0.56))
    scale_bar(layout, main, (1.10, 6.91, 3.1, 0.24), Qgis.DistanceUnit.Feet, 'ft',
              'if("map_scale" = 12000, 500, 1000)', 4)
    scale_bar(layout, main, (1.10, 7.15, 3.1, 0.24), Qgis.DistanceUnit.Miles, 'mi',
              'if("map_scale" = 12000, 0.25, 0.5)', 2, decimals=2)
    add_label(layout, "[% '1:' || format_number(\"map_scale\", 0) || ' · 1 in = ' || "
                      "format_number(\"map_scale\" / 12, 0) || ' ft' %]",
              (1.10, 7.41, 3.1, 0.15), L.text_format(7, L.TEXT, 'semibold'))

    # Profile panel: header line, chart, axis title, A / A' ends, VE note.
    add_label(layout, 'ELEVATION PROFILE A–A′', (0.40, 7.90, 4.0, 0.22),
              L.text_format(8, L.TEXT_SOFT, 'semibold', tracking_pct=6))
    # Key for the chart (the map legend has no entries for it): units, zone columns, levee marker.
    add_label(layout, 'Heights in ft NAVD 88  ·  Shaded columns: flood zone the line crosses (map colors)  ·  '
                      '▲ levee or floodwall', (2.25, 7.91, 5.40, 0.22), L.text_format(7.5, L.TEXT_SOFT))
    add_label(layout, "[% 'Substation at ' || format_number(\"sub_dist_ft\", 0) || ' ft from A · line ' || "
                      "format_number(\"length_ft\", 0) || ' ft · ' || \"ve_text\" %]",
              (7.70, 7.90, 3.70, 0.22), L.text_format(7.5, L.TEXT), halign=Qt.AlignmentFlag.AlignRight)
    profile_item(layout, project, (0.40, 8.15, 11.00, 2.45))
    # A and A' over the two ends of the distance axis, in the strip above the plot.
    end_fmt = L.text_format(9, L.PROFILE_TEAL, 'bold', halo=1.0)
    add_label(layout, 'A', (PROFILE_PLOT_LEFT_IN - 0.15, 8.17, 0.30, 0.17), end_fmt,
              halign=Qt.AlignmentFlag.AlignHCenter)
    add_label(layout, 'A′', (11.02, 8.17, 0.3, 0.17), end_fmt, halign=Qt.AlignmentFlag.AlignRight)

    # Title block.
    masthead(layout, 11.60, 0.40, 5.00, TITLE_SERIES, kicker_w=4.2)
    add_label(layout, '[% "map_no" %] / [% @atlas_totalfeatures %]', (15.6, 0.49, 1.0, 0.26),
              L.text_format(15, L.INK, 'semibold'), halign=Qt.AlignmentFlag.AlignRight)
    add_label(layout, '[% "title" %]', (11.60, 0.76, 5.0, 0.40), L.text_format(20, TITLE_INK, 'bold'))
    add_label(layout, '[% "subtitle" %]', (11.60, 1.15, 5.0, 0.36), L.text_format(9.5, L.TEXT))
    add_label(layout, '[% "name_note" %]', (11.60, 1.36, 5.0, 0.18), L.text_format(8, L.TEXT_SOFT, italic=True))
    chip = add_box(layout, (11.60, 1.62, 3.0, 0.28), L.FLOOD_DARK['100-yr'], radius_in=0.06)
    chip.symbol().symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.Property.FillColor,
                                                        QgsProperty.fromExpression('"chip_color"'))
    chip.dataDefinedProperties().setProperty(P.ItemWidth, QgsProperty.fromExpression(
        'length("chip_text") * 0.068 + 0.30'))   # inches: about 0.068 in per 8.5 pt capital + padding
    add_label(layout, '[% "chip_text" %]', (11.75, 1.62, 4.8, 0.28), L.text_format(8.5, '#ffffff', 'semibold'),
              valign=Qt.AlignmentFlag.AlignVCenter)

    # Locator inset at 1:750,000 with the main-map extent drawn on it.
    inset = add_map(layout, (11.60, 2.15, 5.00, 3.00), inset_layers, 'inset')
    centre_map(inset, county_centre(inset_layers[0]), INSET_SCALE)
    overview = QgsLayoutItemMapOverview('main extent', inset)
    overview.setLinkedMap(main)
    overview.setFrameSymbol(QgsFillSymbol([L.fill('#ffffff', 0.0, outline=L.INK, outline_pt=1.0)]))
    inset.overviews().addOverview(overview)

    # Fact block: 8 rows of 0.30 in.
    top = 5.30
    for i, (label, expr) in enumerate(fact_rows()):
        y = top + i * 0.30
        add_label(layout, label, (11.60, y + 0.07, 1.85, 0.2), L.text_format(8, L.TEXT_SOFT))
        add_label(layout, f'[% {expr} %]', (13.45, y + 0.04, 3.15, 0.24), L.text_format(9.5, L.INK, 'semibold'))
        add_rule(layout, 11.60, 16.60, y + 0.30)

    # Legend, credits, page number.
    atlas_legend(layout, main, main_layers, (11.60, 7.92, 5.00, 1.70))
    add_label(layout, credits_text(facts), (11.60, 9.72, 5.00, 0.88), L.text_format(7, L.TEXT_SOFT),
              valign=Qt.AlignmentFlag.AlignBottom)
    add_label(layout, 'Page [% @atlas_featurenumber + 2 %] of [% @atlas_totalfeatures + 3 %]',
              (15.40, 10.44, 1.20, 0.16), L.text_format(8, L.TEXT), halign=Qt.AlignmentFlag.AlignRight,
              valign=Qt.AlignmentFlag.AlignBottom)
    return layout


# --- Cover and index ----------------------------------------------------------------------------


def aggregate(layer_id, filter_expr=None):
    """An expression counting atlas rows, optionally filtered (so cover numbers are never typed)."""
    f = f", filter:={filter_expr}" if filter_expr else ''
    return f"[% aggregate('{layer_id}', 'count', \"sub_id\"{f}) %]"


def cover_legend(layout, hero, cover_layers, box):
    """Small legend for the cover map: flood zones, levees, transmission lines and the sheet discs."""
    legend = QgsLayoutItemLegend(layout)
    legend.setId('cover legend')
    legend.setLinkedMap(hero)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.clear()
    by_name = {lyr.name(): lyr for lyr in cover_layers}
    titles = {'Flood zones (cover)': 'FEMA flood zones', 'Levees and floodwalls': 'Levees',
              'Power lines': 'Power lines (OSM)'}
    nodes = {}
    for name, title in titles.items():
        nodes[name] = root.addLayer(by_name[name])
        nodes[name].setCustomProperty('legend/title-label', title)
    nodes['Levees and floodwalls'].setCustomProperty('legend/column-break', '1')
    for node in nodes.values():
        legend.model().refreshLayerLegend(node)
    legend.setLegendFilterByMapEnabled(True)   # only the classes the cover draws (138 and 345 kV)
    legend.setTitle('')
    legend.setColumnCount(2)
    legend.setSplitLayer(False)
    legend.setEqualColumnWidth(False)
    legend.setSymbolWidth(0.30 * 25.4)
    legend.setSymbolHeight(0.13 * 25.4)
    legend.setResizeToContents(True)
    legend.setBoxSpace(0)
    legend.setColumnSpace(6)
    for kind in (QgsLegendStyle.Style.Group, QgsLegendStyle.Style.Subgroup):
        style = legend.style(kind)
        style.setTextFormat(L.text_format(8, L.INK, 'semibold'))
        style.setMargin(QgsLegendStyle.Side.Top, 1.2)
        legend.setStyle(kind, style)
    style = legend.style(QgsLegendStyle.Style.SymbolLabel)
    style.setTextFormat(L.text_format(7.5, L.TEXT))
    legend.setStyle(QgsLegendStyle.Style.SymbolLabel, style)
    style = legend.style(QgsLegendStyle.Style.Symbol)
    style.setMargin(QgsLegendStyle.Side.Top, 0.8)
    legend.setStyle(QgsLegendStyle.Style.Symbol, style)
    legend.setFrameEnabled(False)
    legend.setBackgroundEnabled(False)
    layout.addLayoutItem(legend)
    place(legend, *box)
    # The numbered discs: one hand-made row (the displacement renderer's own legend lists the classes).
    # One disc per class, in the dark tone of the flood zone it sits in (100-yr, 500-yr, behind a levee).
    x, y, w, h = box
    for i, zone in enumerate(('100-yr', '500-yr', 'levee')):
        disc = QgsLayoutItemShape(layout)
        disc.setShapeType(QgsLayoutItemShape.Shape.Ellipse)
        disc.setSymbol(QgsFillSymbol([L.fill(L.FLOOD_DARK[zone], outline='#ffffff', outline_pt=0.6)]))
        layout.addLayoutItem(disc)
        place(disc, x + 0.07 + i * 0.15, y + h - 0.155, 0.13, 0.13)
    # Two short lines, so the caption stays in the first column (the second can run this low).
    add_label(layout, 'Numbered substation,\ncolored by zone', (x + 0.52, y + h - 0.245, 1.2, 0.31),
              L.text_format(7.5, L.TEXT), valign=Qt.AlignmentFlag.AlignVCenter)
    return legend


def build_cover_index_layout(project, coverage, cover_layers, index_layers, facts):
    """Page 1 cover and page 2 index of sheets."""
    layout = new_layout(project, 'Cover and index', 2)
    layout.renderContext().setDpi(OVERVIEW_DPI)
    lid = coverage.id()

    # --- Page 1: full-bleed hero map, white title panel on the left third.
    hero = add_map(layout, (0, 0, PAGE_W, PAGE_H), cover_layers, 'cover map')
    hero.setFrameEnabled(False)
    county = county_centre(next(lyr for lyr in cover_layers if lyr.name() == 'City/county line'))
    panel_w = 5.8
    in_to_m = 0.0254 * COVER_SCALE   # ground metres per page inch
    shift_x = ((panel_w + PAGE_W) / 2 - PAGE_W / 2) * in_to_m   # county sits in the middle of the map area
    centre_map(hero, QgsPointXY(county.x() - shift_x, county.y() - COVER_LIFT_IN * in_to_m), COVER_SCALE)
    panel = add_box(layout, (0, 0, panel_w, PAGE_H), '#ffffff', 0.92)
    hero.addLabelBlockingItem(panel)        # river names land on the visible map, not under the panel
    x, w = 0.6, panel_w - 1.0
    add_box(layout, (x, 0.62, w, BAR_H), NAVY)
    add_label(layout, TITLE_SERIES.split(' · ')[1], (x, 0.8, w, 0.25), L.text_format(9, NAVY, 'bold'))
    add_label(layout, 'Substations and\nFEMA Flood Zones', (x, 1.15, w, 1.5), L.text_format(36, TITLE_INK, 'bold'))
    add_label(layout, 'St. Louis City and County, Missouri', (x, 2.75, w, 0.35), L.text_format(16, L.TEXT))
    add_label(layout, 'A map book of the electric substations that touch a FEMA flood zone: the '
                      '100-year floodplain, the 500-year floodplain, or ground behind a levee.',
              (x, 3.25, w, 0.7), L.text_format(10.5, L.TEXT))
    numbers = [
        (aggregate(lid), 'substations touch a FEMA flood zone'),
        (aggregate(lid, "\"flood_class\" = '100-yr'"), 'are in the 100-year floodplain'),
        (aggregate(lid, "\"flood_access\" = 'in_100yr_severed'") + ' of ' +
         aggregate(lid, "\"flood_class\" = '100-yr'"), 'of those lose road access in a 100-year flood\n(if every 100-yr zone flooded at once)'),
    ]
    for i, (value, caption) in enumerate(numbers):
        y = 4.35 + i * 1.05
        add_box(layout, (x, y, 0.05, 0.85), L.FLOOD_DARK['100-yr'])
        add_label(layout, value, (x + 0.2, y - 0.05, w - 0.2, 0.55), L.text_format(28, L.INK, 'semibold'))
        add_label(layout, caption, (x + 0.2, y + 0.5, w - 0.2, 0.45), L.text_format(8.5, L.TEXT))  # 2 lines
    add_label(layout, 'One sheet per substation: map at 1:12,000 or 1:24,000, elevation profile from the '
                      'flood zone toward dry ground, and the facts behind the finding. Prints on 11 × 17 in.',
              (x, 7.6, w, 0.7), L.text_format(9, L.TEXT))
    cover_legend(layout, hero, cover_layers, (x, 8.25, w, 1.08))
    add_label(layout, f'Edition 1 · December 2026 · {aggregate(lid)} map sheets\n'
                      f'Gateway Atlas · {AUTHOR} · {SITE_URL}\n{DISCLAIMER}',
              (x, 9.65, w, 0.75), L.text_format(7.5, L.TEXT_SOFT))
    # Map credit on its own white strip, lower right, so it never sits on the map's linework.
    credit_w = 7.6
    strip = add_box(layout, (PAGE_W - credit_w - 0.25, 10.45, credit_w, 0.30), '#ffffff', 0.9)
    hero.addLabelBlockingItem(strip)
    add_label(layout, f'Map: FEMA NFHL flood zones, USGS 3DEP hillshade, © OpenStreetMap contributors '
                      f'(138 and 345 kV lines). Numbers are map sheets. NAD83 / Missouri East, 1:{COVER_SCALE:,}.',
              (PAGE_W - credit_w - 0.15, 10.45, credit_w - 0.2, 0.30), L.text_format(7, L.TEXT),
              halign=Qt.AlignmentFlag.AlignRight, valign=Qt.AlignmentFlag.AlignVCenter)

    # --- Page 2: index map and table of sheets.
    index_map = add_map(layout, (0.40, 0.40, 10.60, 10.20), index_layers, 'index map', page=1)
    centre_map(index_map, county_centre(index_layers[0]), INDEX_SCALE)
    north_arrow(layout, index_map, (0.6, 0.6, 0.35, 0.56), page=1)
    add_box(layout, (0.55, 9.30, 4.2, 1.15), '#ffffff', 0.9, page=1)
    scale_bar(layout, index_map, (0.7, 9.37, 3.5, 0.24), Qgis.DistanceUnit.Miles, 'mi', '1', 5, page=1)
    add_label(layout, f'1:{INDEX_SCALE:,} · NAD83 / Missouri East (EPSG:26996)', (0.7, 9.65, 3.9, 0.16),
              L.text_format(7, L.TEXT, 'semibold'), page=1)
    add_label(layout, 'Rectangles: the main-map extent of each sheet. Discs: map number, colored by zone.\n'
                      'Fills: 100-year (blue), 500-year (amber), behind a levee (lavender).',
              (0.7, 9.85, 4.0, 0.4), L.text_format(7, L.TEXT_SOFT), page=1)
    add_label(layout, BYLINE, (0.7, 10.22, 4.0, 0.16), L.text_format(7, L.TEXT_SOFT), page=1)

    x0, w = 11.25, 5.35
    masthead(layout, x0, 0.40, w, 'INDEX OF MAP SHEETS', page=1)
    add_label(layout, 'Sheets in order of flood severity, then north to south', (x0, 0.76, w, 0.3),
              L.text_format(13, TITLE_INK, 'bold'), page=1)
    # Section key: one chip per section, with its map-number range read from the coverage layer.
    sections = [('100-yr', 'A · 100-YEAR'), ('500-yr', 'B · 500-YEAR ONLY'), ('levee', 'C · BEHIND A LEVEE')]
    x = x0
    for flood_class, heading in sections:
        numbers = [f['map_no'] for f in coverage.getFeatures(f"\"flood_class\" = '{flood_class}'")]
        text = f'{heading} · {min(numbers)}–{max(numbers)}'
        chip_w = len(text) * 0.060 + 0.24   # inches; three chips must fit in w
        add_box(layout, (x, 1.12, chip_w, 0.26), L.FLOOD_DARK[flood_class], radius_in=0.05, page=1)
        add_label(layout, text, (x + 0.12, 1.12, chip_w - 0.12, 0.26), L.text_format(7.5, '#ffffff', 'semibold'),
                  valign=Qt.AlignmentFlag.AlignVCenter, page=1)
        x += chip_w + 0.08
    add_label(layout, 'Chips: section and its map numbers. Floodway sites lead section A. Road access: 100-year flood.',
              (x0, 1.45, w, 0.2), L.text_format(7.5, L.TEXT_SOFT), page=1)
    if x - 0.08 > x0 + w:
        sys.exit(f'Index section chips are {x - 0.08 - x0:.2f} in wide; the column is {w} in')
    index_table(layout, coverage, (x0, 1.75, w, 8.85))
    return layout


def index_table(layout, coverage, box):
    """The table of sheets: Map, Substation, Zone, 100-yr road access, Page; Map cells in the zone color."""
    table = QgsLayoutItemAttributeTable.create(layout)
    layout.addMultiFrame(table)          # the layout owns the table (and frees it)
    table.setVectorLayer(coverage)
    table.setMaximumNumberOfFeatures(100)
    # Columns by field name, headings from field aliases. (Building QgsLayoutTableColumn objects and
    # passing them to setColumns() corrupts memory in the QGIS 3.44 Python bindings.)
    headings = {'map_no': 'Map', 'index_name': 'Substation', 'zone_short': 'Zone',
                'index_access': '100-yr road access', 'page_no': 'Page'}
    for field, heading in headings.items():
        coverage.setFieldAlias(coverage.fields().indexOf(field), heading)
    table.setDisplayedFields(list(headings))
    sort = table.columns()[0]            # a copy of the map_no column, made by QGIS
    sort.setSortOrder(Qt.SortOrder.AscendingOrder)
    table.setSortColumns([sort])
    table.setContentTextFormat(L.text_format(7.5, L.INK))
    table.setHeaderTextFormat(L.text_format(7.5, L.TEXT_SOFT, 'semibold'))
    table.setHeaderMode(QgsLayoutTable.HeaderMode.FirstFrame)
    table.setCellMargin(1.0)            # mm: with 7.5 pt text, rows come out about 0.21 in tall
    table.setShowGrid(True)
    table.setHorizontalGrid(True)
    table.setVerticalGrid(False)
    table.setGridStrokeWidth(0.18)
    table.setGridColor(QColor('#e3e0d9'))
    table.setWrapBehavior(QgsLayoutTable.WrapBehavior.TruncateText)
    # Map-number cells: white bold text on the section color (layer conditional styles).
    styles = []
    for flood_class, hex_code in L.FLOOD_DARK.items():
        style = QgsConditionalStyle(f"\"flood_class\" = '{flood_class}'")
        style.setBackgroundColor(QColor(hex_code))
        style.setTextColor(QColor('#ffffff'))
        style.setFont(L.font('bold'))
        styles.append(style)
    coverage.conditionalStyles().setFieldStyles('map_no', styles)
    table.setUseConditionalStyling(True)
    frame = QgsLayoutFrame(layout, table)
    layout.addLayoutItem(frame)
    table.addFrame(frame)
    place(frame, *box, page=1)
    table.refreshAttributes()
    width_in = table.totalWidth() / 25.4          # columns size to their content (mm)
    if width_in > box[2]:
        sys.exit(f'Index table is {width_in:.2f} in wide but its frame is {box[2]} in: shorten the text')
    return table


# --- Notes page ---------------------------------------------------------------------------------


def wet_end_note(f):
    """A sentence naming the sheets whose A' still ends inside a flood zone (empty if none)."""
    maps = f['wet_end_maps']
    if not maps:
        return ''
    names = ' and '.join(map(str, maps)) if len(maps) <= 2 else ', '.join(map(str, maps[:-1])) + f' and {maps[-1]}'
    return (f' On map{"s" if len(maps) > 1 else ""} {names} no dry ground lies within reach (wide leveed '
            'bottoms), so A′ still ends inside a flood zone.')


def build_notes_layout(project, facts, total_pages):
    """Page 36: method notes, sources with dates and licenses, limitations."""
    layout = new_layout(project, 'Notes and sources', 1)
    f = facts
    masthead(layout, 0.6, 0.40, 15.8, TITLE_SERIES)
    add_label(layout, 'Notes and sources', (0.6, 0.80, 10, 0.5), L.text_format(24, TITLE_INK, 'bold'))
    method = [
        ('Which zone counts.', 'FEMA National Flood Hazard Layer zones: 100-year = A, AE, AH, AO (1% annual '
         'chance); 500-year = shaded X (0.2%); "behind a levee" = Zone X, area with reduced flood risk due to '
         f'levee. A yard touching several takes the highest-risk class. Regulatory Floodway sites '
         f'({f["floodway"]}) come first.'),
        ('Yard touch rule.', f'A substation counts if any part of its OpenStreetMap yard polygon touches a '
         f'zone: {f["exposed"]} sites. Testing only the yard\'s interior point gives {f["exposed_by_point"]}; '
         f'{f["edge_only"]} sites touch by the yard edge only, so each sheet prints the share of the yard in the zone.'),
        ('Profile line A–A′.', 'Generated in PostGIS: from the substation, perpendicular to the nearest dry edge '
         'of its flood zone (all classes merged, holes filled), so every chart runs from the zone (A, left) toward '
         'dry ground (A′, right). 1 to 2 miles long. Lines that stay flat are listed for review in '
         f'docs/atlas-facts.md ({f["not_climbing"]} this edition); a manual override table with a written reason '
         f'can replace any line ({f["overrides"]} used), which is standard production QC.' + wet_end_note(f)),
        ('Road access.', 'A 100-year screening: every road segment with more than 10 m inside the 100-year zone '
         '(bridges excepted) is removed, and each substation is tested for a drivable connection to the main dry '
         f'network. {f["severed"]} of {f["n100"]} substations in the 100-year zone lose access; '
         f'{f["subs_dry_isolated"]} dry substations are cut off by flooded approach roads '
         f'({f["dry_isolated_in_atlas"]} of them is in this book, in the 500-year zone).'),
        ('Terrain.', 'USGS 3DEP 10 m DEM (resampled by the USGS service from 1 m bare-earth lidar), heights converted to feet (× 3.28084) in the profile '
         'chart. Hillshade (multidirectional) and 10 ft contours (index every 50 ft) are derived from it. A 10 m '
         'DEM can miss a thin floodwall crest, so the triangle marker on the profile, not the terrain line, shows '
         'where the line crosses a levee or floodwall.'),
        ('OpenStreetMap tag gaps.', f'{f["no_voltage"]} of {f["study_total"]} substations have no voltage tag '
         f'and {f["no_operator"]} have no operator tag; {f["unnamed"]} of the {f["exposed"]} sites in this book '
         'have no name, so their sheets use the nearest place and named road instead. Missing tags are shown '
         'as "Not tagged in OSM", never guessed.'),
    ]
    y = 1.55
    for head, body in method:
        add_label(layout, head, (0.6, y, 7.6, 0.2), L.text_format(9.5, L.INK, 'semibold'))
        lbl = add_label(layout, body, (0.6, y + 0.22, 7.6, 1.0), L.text_format(9, L.TEXT))
        # Next heading 0.28 in below the body: about 150 characters per 9 pt line of 7.6 in, 0.16 in each.
        y += 0.22 + math.ceil(len(body) / 150) * 0.16 + 0.28
    osm = osm_date_text(f)
    sources = [
        f'FEMA National Flood Hazard Layer (NFHL), flood hazard zones (layer 28) retrieved '
        f'{atlas_data.NFHL_ZONES_PULLED}; levees and floodwalls (layer 23, S_Levee) retrieved '
        f'{atlas_data.NFHL_LEVEES_PULLED}. hazards.fema.gov/arcgis/rest/services/public/NFHL. Public domain.',
        f'OpenStreetMap power, roads and rail, Geofabrik Missouri extract of {osm} (download.geofabrik.de). '
        '© OpenStreetMap contributors, Open Database License (ODbL) 1.0.',
        f'USGS 3D Elevation Program (3DEP) 10 m DEM, resampled by the 3DEPElevation service from 1 m lidar, '
        f'retrieved {atlas_data.DEM_PULLED}. Public domain.',
        f'USGS National Hydrography Dataset (NHD), downloaded {atlas_data.NHD_PULLED}. Public domain.',
        f'Overture Maps Foundation buildings, release {atlas_data.OVERTURE_RELEASE} (ODbL). '
        f'US Census Bureau TIGER/Line {atlas_data.TIGER_YEAR} county boundaries. Public domain.',
    ]
    add_label(layout, 'Sources', (9.0, 1.55, 7.4, 0.25), L.text_format(9.5, L.INK, 'semibold'))
    add_label(layout, '\n\n'.join(sources), (9.0, 1.82, 7.4, 3.2), L.text_format(9, L.TEXT))
    limits = [
        'This is a screening from public data. It is not an engineering, regulatory or emergency product, and '
        'it says nothing about how any utility protects or operates these sites.',
        'FEMA static base flood elevations exist for few polygons here, and the NFHL vertical datum was not '
        'checked against the DEM, so no flood elevation line is drawn on the profiles.',
        'OpenStreetMap yards, names and tags are volunteer data and can be incomplete or out of date.',
    ]
    add_label(layout, 'Limitations', (9.0, 4.25, 7.4, 0.25), L.text_format(9.5, L.INK, 'semibold'))
    add_label(layout, '\n\n'.join(limits), (9.0, 4.52, 7.4, 1.9), L.text_format(9, L.TEXT))
    add_label(layout, 'How it was made', (9.0, 6.55, 7.4, 0.25), L.text_format(9.5, L.INK, 'semibold'))
    add_label(layout, 'PostGIS analysis (db/analysis/09_atlas.sql) and a QGIS 3.44 Print Layout with an Atlas, '
                      'built by a Python script (scripts/qgis/build_atlas.py). Every number in this book is listed '
                      f'in docs/atlas-facts.md. Fonts: Segoe UI and Georgia. Project: {SITE_URL}',
              (9.0, 6.82, 7.4, 0.9), L.text_format(9, L.TEXT))
    add_label(layout, f'NAD83 / Missouri East (EPSG:26996), NAVD 88 · {DISCLAIMER}\n{BYLINE}', (0.6, 10.20, 12, 0.35),
              L.text_format(7, L.TEXT_SOFT))
    add_label(layout, f'Page {total_pages} of {total_pages}', (14.6, 10.35, 1.8, 0.2), L.text_format(8, L.TEXT),
              halign=Qt.AlignmentFlag.AlignRight)
    return layout


# --- Project ------------------------------------------------------------------------------------


def add_group(project, name, layers):
    """Add layers to the project under one layer-tree group (tree order is top first)."""
    group = project.layerTreeRoot().addGroup(name)
    for lyr in reversed(layers):
        project.addMapLayer(lyr, False)
        group.addLayer(lyr)
    group.setItemVisibilityChecked(False)
    return group


def build_project(facts):
    """All layers and the three layouts in one project."""
    project = QgsProject.instance()
    project.clear()
    project.setCrs(CRS)
    project.setTitle('Substations and FEMA Flood Zones: St. Louis City and County (atlas map book)')
    md = project.metadata()
    md.setTitle('Substations and FEMA Flood Zones: St. Louis City and County')
    md.setAuthor(AUTHOR)
    md.setAbstract('QGIS atlas map book of the electric substations that touch a FEMA flood zone. '
                   + DISCLAIMER)
    md.setKeywords({'gis': ['flood', 'FEMA NFHL', 'substations', 'St. Louis', 'QGIS atlas', 'map book']})
    project.setMetadata(md)

    dem = L.profile_dem_layer()
    project.addMapLayer(dem, False)
    terrain = QgsRasterDemTerrainProvider()
    terrain.setLayer(dem)
    terrain.setScale(3.28084)      # terrain heights in feet, like the profile's DEM
    project.elevationProperties().setTerrainProvider(terrain)

    main_layers = L.main_map_layers()
    coverage = main_layers[-1]     # the profile lines = the atlas coverage layer
    inset_layers = L.inset_layers()
    cover_layers = L.cover_layers()
    index_layers = L.index_layers()
    add_group(project, 'Atlas main map', main_layers)
    add_group(project, 'Locator inset', inset_layers)
    add_group(project, 'Cover map', cover_layers)
    add_group(project, 'Index map', index_layers)
    for lyr in main_layers + inset_layers + cover_layers + index_layers:
        if not lyr.isValid():
            sys.exit(f'Layer {lyr.name()} is not valid. Is PostgreSQL running?')

    atlas_layout = build_atlas_layout(project, coverage, main_layers, inset_layers, facts)
    cover_layout = build_cover_index_layout(project, coverage, cover_layers, index_layers, facts)
    total_pages = exact_count(coverage) + 3
    notes_layout = build_notes_layout(project, facts, total_pages)
    return project, coverage, cover_layout, atlas_layout, notes_layout


def qgs_text(qgz):
    """The project XML inside a .qgz."""
    import zipfile
    with zipfile.ZipFile(qgz) as z:
        return next(z.read(n).decode('utf-8') for n in z.namelist() if n.endswith('.qgs'))


def relative_sources(text):
    """Replace absolute paths into the repo with paths relative to scripts/qgis
    (A:\\repo\\data\\x.tif -> ../../data/x.tif), with forward slashes."""
    import re
    rel = os.path.relpath(REPO, PROJECT_FILE.parent).replace('\\', '/') + '/'
    for prefix in (str(REPO) + '\\', str(REPO).replace('\\', '/') + '/'):
        text = text.replace(prefix, rel)
    return re.sub(re.escape(rel) + r'[^"|&]*', lambda m: m.group(0).replace('\\', '/'), text)


def rewrite_qgs(qgz, change):
    """Apply change(text) to the project XML inside a .qgz and write the archive back."""
    import zipfile
    with zipfile.ZipFile(qgz) as z:
        members = {name: z.read(name) for name in z.namelist()}
    for name in members:
        if name.endswith('.qgs'):
            members[name] = change(members[name].decode('utf-8')).encode('utf-8')
    tmp = qgz.with_name(qgz.name + '.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    tmp.replace(qgz)


def save_project(project, atlas_layout):
    """Save atlas.qgz and the atlas page template with paths relative to scripts/qgis (so they open
    from any clone); fail if either holds a password or an absolute path into this repo."""
    from qgis.core import QgsPathResolver
    project.setFilePathStorage(Qgis.FilePathType.Relative)
    if not project.write(str(PROJECT_FILE)):
        sys.exit(f'Could not save {PROJECT_FILE}')
    strip_save_user(PROJECT_FILE, author=AUTHOR)  # keep the author set above
    check_no_secrets(PROJECT_FILE)
    context = QgsReadWriteContext()
    context.setPathResolver(QgsPathResolver(str(TEMPLATE_FILE)))
    atlas_layout.saveAsTemplate(str(TEMPLATE_FILE), context)
    # Layouts also keep each layer's source as a matching hint, always absolute: make those relative
    # to scripts/qgis too, in the template and in the project.
    text = relative_sources(TEMPLATE_FILE.read_text(encoding='utf-8'))
    TEMPLATE_FILE.write_text(text, encoding='utf-8')
    rewrite_qgs(PROJECT_FILE, relative_sources)
    repo_text = str(REPO).replace('\\', '/')
    for name, content in ((TEMPLATE_FILE.name, text), (PROJECT_FILE.name, qgs_text(PROJECT_FILE))):
        if repo_text.lower() in content.replace('\\', '/').lower():
            sys.exit(f'{name} still holds an absolute path into {repo_text}')
    password = os.environ.get('PGPASSWORD')
    if 'password=' in text or (password and password in text):
        TEMPLATE_FILE.unlink()
        sys.exit('The layout template contains a password; file removed.')
    print(f'Saved {PROJECT_FILE.relative_to(REPO)} and {TEMPLATE_FILE.relative_to(REPO)}')


# --- Export -------------------------------------------------------------------------------------


def pdf_settings(dpi=DPI):
    s = QgsLayoutExporter.PdfExportSettings()
    s.dpi = dpi
    s.rasterizeWholeImage = False
    s.forceVectorOutput = False
    s.textRenderFormat = Qgis.TextRenderFormat.AlwaysText    # text stays text (searchable, sharp)
    s.simplifyGeometries = True
    s.exportMetadata = True
    s.appendGeoreference = True
    return s


def export_layout(layout, path):
    dpi = layout.renderContext().dpi()
    result = QgsLayoutExporter(layout).exportToPdf(str(path), pdf_settings(dpi))
    if result != QgsLayoutExporter.ExportResult.Success:
        sys.exit(f'PDF export of {layout.name()} failed ({result})')


def export_atlas(layout, path):
    result, error = QgsLayoutExporter.exportToPdf(layout.atlas(), str(path), pdf_settings())
    if result != QgsLayoutExporter.ExportResult.Success:
        sys.exit(f'Atlas export failed: {error}')


def merge(parts, dest, metadata):
    """Join the PDF parts in order into `dest` (written next to it first, then moved into place).

    On the way, pdf_shrink rounds path coordinates to a 0.1 pt grid (QGIS writes about nine decimals
    per number; rounding about halves the file with no visible change) and re-encodes the hillshade
    image at 2/3 size.
    """
    from pypdf import PdfWriter
    writer = PdfWriter()
    for part in parts:
        writer.append(str(part))
    writer.add_metadata(metadata)
    shrink_writer_pages(writer)
    shrink_images(writer)
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + '.part.pdf')
    with open(tmp, 'wb') as f:
        writer.write(f)
    tmp.replace(dest)


def fonts_report(pdf):
    """(embedded font names, not-embedded font names) over all pages."""
    from pypdf import PdfReader
    embedded, missing = set(), set()
    for page in PdfReader(str(pdf)).pages:
        fonts = (page.get('/Resources') or {}).get('/Font') or {}
        for ref in fonts.values():
            font = ref.get_object()
            descs = [font.get('/FontDescriptor')]
            for d in font.get('/DescendantFonts') or []:
                descs.append(d.get_object().get('/FontDescriptor'))
            descs = [d.get_object() for d in descs if d is not None]
            name = str(font.get('/BaseFont'))
            if any(k in d for d in descs for k in ('/FontFile', '/FontFile2', '/FontFile3')):
                embedded.add(name)
            elif descs:
                missing.add(name)
    return embedded, missing


def verify_pdf(pdf, expected_pages, sample_title):
    """Page count, size, embedded fonts, and real text on an atlas page. Returns failure messages."""
    from pypdf import PdfReader
    reader = PdfReader(str(pdf))
    fails = []
    size_mb = pdf.stat().st_size / 1e6
    if len(reader.pages) != expected_pages:
        fails.append(f'{len(reader.pages)} pages, expected {expected_pages}')
    if size_mb > MAX_PDF_MB:
        fails.append(f'{size_mb:.1f} MB, budget {MAX_PDF_MB} MB')
    embedded, missing = fonts_report(pdf)
    if missing:
        fails.append(f'fonts not embedded: {sorted(missing)}')
    text = reader.pages[2].extract_text() if len(reader.pages) > 2 else ''
    if sample_title not in text:
        fails.append(f'page 3 text extraction did not find "{sample_title}"')
    print(f'PDF: {len(reader.pages)} pages, {size_mb:.1f} MB, fonts embedded: {sorted(embedded)}')
    print(f'Page 3 text sample: {" ".join(text.split())[:160]}')
    return fails


def render_pdf_page(pdf, page_no, png, width_px):
    """Rasterize one PDF page (1-based) with GDAL's PDF driver (Poppler) and save a PNG of width_px."""
    from osgeo import gdal
    from PIL import Image
    gdal.UseExceptions()
    gdal.SetConfigOption('GDAL_PAM_ENABLED', 'NO')   # no .aux.xml sidecars next to the PDF or PNGs
    dpi = max(60, round(width_px / PAGE_W * 1.5))   # render 1.5x, then downsample for smooth lines
    src = gdal.OpenEx(f'PDF:{page_no}:{pdf}', open_options=[f'DPI={dpi}'])
    png.parent.mkdir(parents=True, exist_ok=True)
    tmp = png.with_suffix('.tmp.png')
    gdal.Translate(str(tmp), src, format='PNG', bandList=[1, 2, 3])
    src = None
    with Image.open(tmp) as im:
        h = round(im.height * width_px / im.width)
        small = im.convert('RGB').resize((width_px, h), Image.Resampling.LANCZOS)
    tmp.unlink()
    for aux in (png.parent / (tmp.name + '.aux.xml'), Path(f'{pdf}.aux.xml')):
        aux.unlink(missing_ok=True)       # older runs (PAM on) left these sidecars
    small.save(png, optimize=True)


def thumbnail_pages(coverage):
    """The pages the site's gallery shows: cover, index, the first floodway page, Waldron, first levee."""
    pages = {1: 'cover', 2: 'index'}
    feats = sorted(coverage.getFeatures(), key=lambda f: f['map_no'])
    picks = [next(f for f in feats if f['is_floodway']),
             next((f for f in feats if f['name'] == 'Waldron Substation'), None),
             next(f for f in feats if f['flood_class'] == 'levee')]
    for f in picks:
        if f is not None:
            pages[f['page_no']] = f['title']
    return pages


def make_atlas_contours(src, dest, piece_m=300, tolerance_m=2.0):
    """Contours for the PDF: simplified 2 m and cut into `piece_m` pieces, so each page only
    carries the pieces it shows. Labels still merge the pieces back into whole lines."""
    from terrain import run_alg
    simple = run_alg('native:simplifygeometries', {
        'INPUT': f'{src}|layername=contours_10ft', 'METHOD': 0, 'TOLERANCE': tolerance_m,
        'OUTPUT': 'TEMPORARY_OUTPUT'})['OUTPUT']
    part = dest.with_name(dest.stem + '_part.gpkg')
    part.unlink(missing_ok=True)
    run_alg('native:splitlinesbylength', {
        'INPUT': simple, 'LENGTH': piece_m,
        'OUTPUT': f'ogr:dbname=\'{part}\' table="contours_10ft" (geom)'})
    part.replace(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--maps', help='comma-separated map numbers: a quick test export to the scratch folder')
    parser.add_argument('--skip-data', action='store_true', help="don't rerun atlas_data.py")
    parser.add_argument('--project-only', action='store_true', help='save atlas.qgz and the template only')
    args = parser.parse_args()

    started = time.perf_counter()
    app = start_qgis()
    if not L.HILLSHADE.exists():
        from terrain import make_hillshade
        make_hillshade(L.DEM, L.HILLSHADE, z_factor=1.5)
        print(f'Built {L.HILLSHADE.relative_to(REPO)}')
    if not L.ATLAS_CONTOURS.exists():
        make_atlas_contours(L.CONTOURS, L.ATLAS_CONTOURS)
        print(f'Built {L.ATLAS_CONTOURS.relative_to(REPO)}')
    facts = atlas_data.prepare() if not args.skip_data else _facts_only()
    project, coverage, cover_layout, atlas_layout, notes_layout = build_project(facts)
    save_project(project, atlas_layout)
    if args.project_only:
        app.exitQgis()
        return

    overflow, lowest = check_legends(atlas_layout)    # all 33 pages, before any filter
    if overflow:
        sys.exit('Legend does not fit:\n  ' + '\n  '.join(overflow))
    print(f'Legend fits on all {exact_count(coverage)} atlas pages '
          f'(lowest edge {lowest:.2f} in, limit {LEGEND_BOTTOM_IN} in)')

    total = exact_count(coverage) + 3
    if args.maps:
        atlas_layout.atlas().setFilterFeatures(True)
        atlas_layout.atlas().setFilterExpression(f'"map_no" IN ({args.maps})')
        out_pdf = SCRATCH / 'atlas-test.pdf'
    else:
        out_pdf = OUT_PDF
    SCRATCH.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        parts = [Path(tmp) / n for n in ('1-cover-index.pdf', '2-atlas.pdf', '3-notes.pdf')]
        t0 = time.perf_counter()
        export_layout(cover_layout, parts[0])
        print(f'cover + index: {time.perf_counter() - t0:.0f} s')
        t0 = time.perf_counter()
        export_atlas(atlas_layout, parts[1])
        print(f'atlas: {time.perf_counter() - t0:.0f} s')
        export_layout(notes_layout, parts[2])
        md = project.metadata()
        merge(parts, out_pdf, {'/Title': md.title(), '/Author': md.author(), '/Subject': md.abstract(),
                               '/Keywords': ', '.join(md.keywords().get('gis', [])),
                               '/Creator': 'QGIS 3.44 Print Layout + Atlas (scripts/qgis/build_atlas.py)'})

    first = next(coverage.getFeatures("\"map_no\" = 1"))
    expected = total if not args.maps else 3 + len(args.maps.split(','))
    fails = verify_pdf(out_pdf, expected, first['title'] if not args.maps else '')
    if not args.maps:
        for page_no, what in thumbnail_pages(coverage).items():
            png = THUMB_DIR / f'page-{page_no:02d}.png'
            render_pdf_page(out_pdf, page_no, png, THUMB_WIDTH)
            print(f'thumbnail {png.relative_to(REPO)} ({png.stat().st_size / 1e3:.0f} KB): {what}')
    else:
        from pypdf import PdfReader
        for i in range(1, len(PdfReader(str(out_pdf)).pages) + 1):
            render_pdf_page(out_pdf, i, SCRATCH / f'test-page-{i:02d}.png', 1700)
        print(f'Test pages rendered to {SCRATCH}')
    print(f'Wrote {out_pdf} in {time.perf_counter() - started:.0f} s')
    app.exitQgis()
    if fails:
        sys.exit('PDF checks failed: ' + '; '.join(fails))


def _facts_only():
    """Study-wide facts without rerunning the SQL (for --skip-data)."""
    with atlas_data.connect() as conn:
        return atlas_data.summary_facts(conn)


if __name__ == '__main__':
    main()
