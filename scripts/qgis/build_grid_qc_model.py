"""Build the QGIS Graphical Modeler model scripts/qgis/grid_qc.model3 (power grid QA/QC).

The model is the QGIS version of an ArcGIS ModelBuilder QC model. It chains the QGIS geometry
checkers (validity, duplicates, self-intersections, dangles, line crossings, points covered by a
line) with ordinary Processing tools (buffer, join, extract) so the results can be compared with
the SQL rules in etl/grid_qc.py (35 m substation yard, 100 m power plant, 15 m study boundary).

This script writes the model, so it is rebuilt the same way every time. The .model3 also opens in
the QGIS Modeler (Processing Toolbox > Models > Open Existing Model) for viewing or editing; if you
edit it there, copy the change back into STEPS below or a rebuild will undo it.

Run with the QGIS Python, from the repo root:
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\build_grid_qc_model.py --png
Options:
  --png [PATH]   also draw the model diagram, as the Modeler shows it, to a PNG
                 (default web/public/img/qgis-grid-qc-model.png)
"""
import argparse
import os
import sys
from pathlib import Path

# Qt writes XML attributes in hash order, which is random per run unless the seed is fixed.
# A fixed seed (set before Qt loads) makes a rebuild byte-identical, so git shows real changes only.
os.environ.setdefault('QT_HASH_SEED', '0')

# --- Config -----------------------------------------------------------------------------------
REPO = Path(__file__).resolve().parents[2]
MODEL_FILE = REPO / 'scripts' / 'qgis' / 'grid_qc.model3'
DEFAULT_PNG = REPO / 'web' / 'public' / 'img' / 'qgis-grid-qc-model.png'

# Same numbers as etl/grid_qc.py, so both QCs ask the same question.
YARD_TOL_M = 35.0
PLANT_TOL_M = 100.0
BOUNDARY_TOL_M = 15.0
PRECISION = 3          # geometry checkers: differences below 10^-3 m (1 mm) count as zero

# Lines whose dangling ends we report (the SQL QC checks the same two classes).
DANGLE_FILTER = "\"voltage_class\" IN ('transmission', 'subtransmission')"

# Two touching lines are a voltage mismatch when both are tagged and they share no voltage.
# "138000;34500" -> ['138000', '34500']; zeros and blanks are dropped (as in the SQL QC).
VOLTS_A = "array_filter(string_to_array(coalesce(\"voltage\", ''), ';'), @element NOT IN ('', '0'))"
VOLTS_B = "array_filter(string_to_array(coalesce(\"b_voltage\", ''), ';'), @element NOT IN ('', '0'))"
MISMATCH_EXPR = (f"with_variable('a', {VOLTS_A}, with_variable('b', {VOLTS_B}, "
                 "\"line_id\" < \"b_line_id\" AND array_length(@a) > 0 AND array_length(@b) > 0 "
                 "AND NOT array_intersect(@a, @b)))")

# Diagram layout: the x of each column on the Modeler canvas (pixels). Rows are given per item.
COL = {'in': 120, 'a': 420, 'b': 700, 'c': 980, 'd': 1260, 'e': 1540, 'out': 1840}


def start_qgis(gui=False):
    """Start QGIS and Processing. `gui=True` is needed to draw the Modeler scene.

    Drawing uses Qt's normal Windows platform (no window is shown). Qt's 'offscreen' platform
    was tried first, but it has no fonts on Windows, so the boxes came out without text.
    """
    from qgis.core import QgsApplication
    app = QgsApplication([], gui)
    app.initQgis()
    sys.path.append(str(Path(QgsApplication.prefixPath()) / 'python' / 'plugins'))
    from processing.core.Processing import Processing
    Processing.initialize()
    return app


# --- Model description ------------------------------------------------------------------------
# Each input is (name, label, kind, default, (column, y)).
INPUTS = [
    ('precision', 'Precision (decimals)', 'int', PRECISION, ('in', 130)),
    ('dangle_filter', 'Dangle line filter', 'expression', DANGLE_FILTER, ('in', 290)),
    ('power_lines', 'Power lines', 'line', None, ('in', 470)),
    ('plant_tolerance', 'Plant tolerance (m)', 'distance', PLANT_TOL_M, ('in', 690)),
    ('power_plants', 'Power plants', 'point', None, ('in', 770)),
    ('yard_tolerance', 'Yard tolerance (m)', 'distance', YARD_TOL_M, ('in', 850)),
    ('study_boundary', 'Study boundary', 'polygon', None, ('in', 930)),
    ('boundary_tolerance', 'Edge tolerance (m)', 'distance', BOUNDARY_TOL_M, ('in', 1010)),
    ('substation_yards', 'Substation yards', 'polygon', None, ('in', 1110)),
]


def P(name):
    """Source: a model input."""
    return ('param', name)


def C(child_id, output='OUTPUT'):
    """Source: an output of another step."""
    return ('child', child_id, output)


# Each step: (id, algorithm, label, {parameter: source or static value}, (column, y),
#             {model output name: (child output name, y of the output box)}).
CHECK = {'TOLERANCE': P('precision')}          # every geometry checker shares the precision input
BUFFER = {'SEGMENTS': 8, 'END_CAP_STYLE': 0, 'JOIN_STYLE': 0, 'MITER_LIMIT': 2}
STEPS = [
    # 1. Data hygiene: validity, duplicated and self-intersecting lines.
    ('validity_lines', 'native:checkvalidity', 'Check validity: lines',
     {'INPUT_LAYER': P('power_lines'), 'METHOD': 2}, ('a', 40),
     {'Invalid power lines': ('INVALID_OUTPUT', 40)}),
    ('duplicates', 'native:checkgeometryduplicate', 'Duplicated lines',
     {'INPUT': P('power_lines'), 'UNIQUE_ID': 'line_id', **CHECK}, ('a', 130),
     {'Duplicated lines': ('ERRORS', 130)}),
    ('self_intersections', 'native:checkgeometryselfintersection', 'Self-intersections',
     {'INPUT': P('power_lines'), 'UNIQUE_ID': 'line_id', **CHECK}, ('a', 220),
     {'Self-intersecting lines': ('ERRORS', 220)}),

    # 2. Dangling ends: exact topology check, then keep the ones the SQL QC would call errors.
    ('dangles', 'native:checkgeometrydangle', 'Dangle-end lines',
     {'INPUT': P('power_lines'), 'UNIQUE_ID': 'line_id', **CHECK}, ('a', 330),
     {'All dangle ends': ('ERRORS', 400)}),
    ('dangle_attrs', 'native:joinattributestable', 'Add line voltage',
     {'INPUT': C('dangles', 'ERRORS'), 'FIELD': 'line_id', 'INPUT_2': P('power_lines'),
      'FIELD_2': 'line_id', 'FIELDS_TO_COPY': ['voltage_class', 'voltage', 'kv_max', 'osm_id'],
      'METHOD': 1, 'DISCARD_NONMATCHING': False, 'PREFIX': ''}, ('b', 330), {}),
    ('dangles_hv', 'native:extractbyexpression', 'Keep HV line ends',
     {'INPUT': C('dangle_attrs'), 'EXPRESSION': P('dangle_filter')}, ('c', 330), {}),
    ('dangles_off_yard', 'native:extractbylocation', 'Drop at yards/plants',
     {'INPUT': C('dangles_hv'), 'PREDICATE': [2], 'INTERSECT': C('excluded_zones')}, ('d', 330), {}),
    ('dangles_final', 'native:extractbylocation', 'Drop at study edge',
     {'INPUT': C('dangles_off_yard'), 'PREDICATE': [2], 'INTERSECT': C('boundary_zone')}, ('e', 330),
     {'Unexplained dangles': ('OUTPUT', 330)}),

    # 3. Lines that cross without a shared vertex (normal in OSM where circuits pass over).
    ('crossings', 'native:checkgeometrylineintersection', 'Lines crossing',
     {'INPUT': P('power_lines'), 'UNIQUE_ID': 'line_id', **CHECK}, ('a', 470),
     {'Line crossings': ('ERRORS', 470)}),

    # 4. Voltage mismatches: two lines meet end-on (not a crossing) and share no voltage.
    ('meet_points', 'native:lineintersections', 'Line meeting points',
     {'INPUT': P('power_lines'), 'INTERSECT': P('power_lines'),
      'INPUT_FIELDS': ['line_id', 'voltage'], 'INTERSECT_FIELDS': ['line_id', 'voltage'],
      'INTERSECT_FIELDS_PREFIX': 'b_'}, ('a', 580), {}),
    ('line_ends', 'native:extractspecificvertices', 'Line end points',
     {'INPUT': P('power_lines'), 'VERTICES': '0,-1'}, ('a', 670), {}),
    ('touch_points', 'native:extractwithindistance', 'Keep end-on meetings',
     {'INPUT': C('meet_points'), 'REFERENCE': C('line_ends'), 'DISTANCE': 0.01}, ('b', 600), {}),
    ('mismatch_pairs', 'native:extractbyexpression', 'No shared voltage',
     {'INPUT': C('touch_points'), 'EXPRESSION': MISMATCH_EXPR}, ('c', 600), {}),
    ('mismatch_once', 'native:removeduplicatesbyattribute', 'One per line pair',
     {'INPUT': C('mismatch_pairs'), 'FIELDS': ['line_id', 'b_line_id']}, ('d', 600), {}),
    ('mismatches', 'native:extractbylocation', 'Drop at yards/plants',
     {'INPUT': C('mismatch_once'), 'PREDICATE': [2], 'INTERSECT': C('excluded_zones')}, ('e', 600),
     {'Voltage mismatches': ('OUTPUT', 600)}),

    # Zones where a line end or junction is expected: yards, plants, the clipped study edge.
    ('plant_zones', 'native:buffer', 'Buffer plants',
     {'INPUT': P('power_plants'), 'DISTANCE': P('plant_tolerance'), 'DISSOLVE': False, **BUFFER},
     ('b', 770), {}),
    ('yard_zones', 'native:buffer', 'Buffer yards',
     {'INPUT': P('substation_yards'), 'DISTANCE': P('yard_tolerance'), 'DISSOLVE': False, **BUFFER},
     ('b', 850), {}),
    ('excluded_zones', 'native:mergevectorlayers', 'Merge yard + plant zones',
     {'LAYERS': [C('yard_zones'), C('plant_zones')], 'ADD_SOURCE_FIELDS': True}, ('c', 810), {}),
    ('boundary_lines', 'native:polygonstolines', 'Boundary to line',
     {'INPUT': P('study_boundary')}, ('b', 950), {}),
    ('boundary_zone', 'native:buffer', 'Buffer study edge',
     {'INPUT': C('boundary_lines'), 'DISTANCE': P('boundary_tolerance'), 'DISSOLVE': True, **BUFFER},
     ('c', 950), {}),

    # 5. Substations with no line within the yard tolerance: snap, then "points outside lines".
    ('sub_points', 'native:pointonsurface', 'Yard point on surface',
     {'INPUT': P('substation_yards'), 'ALL_PARTS': False}, ('a', 1110), {}),
    ('sub_snapped', 'native:snapgeometries', 'Snap to line (yard tol.)',
     {'INPUT': C('sub_points'), 'REFERENCE_LAYER': P('power_lines'),
      'TOLERANCE': P('yard_tolerance'), 'BEHAVIOR': 1}, ('b', 1110), {}),
    ('sub_uncovered', 'native:checkgeometrypointcoveredbyline', 'Points outside lines',
     {'INPUT': C('sub_snapped'), 'UNIQUE_ID': 'sub_id', 'LINES': [P('power_lines')], **CHECK},
     ('c', 1110), {'Substations without a line': ('ERRORS', 1110)}),
    ('validity_yards', 'native:checkvalidity', 'Check validity: yards',
     {'INPUT_LAYER': P('substation_yards'), 'METHOD': 2}, ('a', 1200),
     {'Invalid substation yards': ('INVALID_OUTPUT', 1200)}),
]

HELP = (
    'Power grid QA/QC for an OSM-style power network (Gateway Atlas, St. Louis region). '
    'Power lines need the fields line_id, voltage (e.g. "138000;34500"), voltage_class and osm_id; '
    'substation yards need sub_id (point-only substations can be given as small circles). '
    'Use a projected CRS in metres. Outputs: invalid geometries, duplicated and self-intersecting '
    'lines, all dangle ends, unexplained transmission dangles (not at a yard, plant or the study '
    'edge), lines crossing without a vertex, voltage mismatches outside yards, and substations '
    'with no line within the yard tolerance. Built by scripts/qgis/build_grid_qc_model.py.'
)


# --- Build ------------------------------------------------------------------------------------


def make_parameter(name, label, kind, default):
    """A model input parameter definition."""
    from qgis.core import (Qgis, QgsProcessingParameterDistance, QgsProcessingParameterExpression,
                           QgsProcessingParameterNumber, QgsProcessingParameterVectorLayer)
    geometry = {'line': Qgis.ProcessingSourceType.VectorLine,
                'polygon': Qgis.ProcessingSourceType.VectorPolygon,
                'point': Qgis.ProcessingSourceType.VectorPoint}
    if kind in geometry:
        return QgsProcessingParameterVectorLayer(name, label, [geometry[kind]])
    if kind == 'distance':
        p = QgsProcessingParameterDistance(name, label, default, 'power_lines', minValue=0)
        p.setDefaultUnit(Qgis.DistanceUnit.Meters)
        return p
    if kind == 'int':
        return QgsProcessingParameterNumber(name, label, Qgis.ProcessingNumberParameterType.Integer,
                                            default, minValue=0, maxValue=12)
    if kind == 'expression':
        return QgsProcessingParameterExpression(name, label, default, 'power_lines')
    raise ValueError(f'unknown input kind {kind}')


def make_sources(value):
    """Turn P(...)/C(...) tuples or a plain value into a list of model parameter sources."""
    from qgis.core import QgsProcessingModelChildParameterSource as Src

    def one(v):
        if v[0] == 'param':
            return Src.fromModelParameter(v[1])
        return Src.fromChildOutput(v[1], v[2])

    if isinstance(value, tuple):
        return [one(value)]
    if isinstance(value, list) and value and all(isinstance(v, tuple) for v in value):
        return [one(v) for v in value]              # several layers into one multi-layer input
    return [Src.fromStaticValue(value)]             # a number, text or a list of field names


def build_model():
    """Create the QgsProcessingModelAlgorithm from INPUTS and STEPS."""
    from qgis.core import (QgsProcessingModelAlgorithm, QgsProcessingModelChildAlgorithm,
                           QgsProcessingModelOutput, QgsProcessingModelParameter)
    from qgis.PyQt.QtCore import QPointF
    model = QgsProcessingModelAlgorithm('Power grid QC', 'Gateway Atlas')
    model.setHelpContent({'ALG_DESC': HELP, 'ALG_CREATOR': 'Gateway Atlas portfolio'})

    for name, label, kind, default, (col, y) in INPUTS:
        component = QgsProcessingModelParameter(name)
        component.setPosition(QPointF(COL[col], y))
        model.addModelParameter(make_parameter(name, label, kind, default), component)

    for child_id, alg_id, label, params, (col, y), outputs in STEPS:
        child = QgsProcessingModelChildAlgorithm(alg_id)
        if child.algorithm() is None:
            sys.exit(f'Algorithm {alg_id} not found; is this QGIS 3.44?')
        child.setChildId(child_id)
        child.setDescription(label)
        child.setPosition(QPointF(COL[col], y))
        for key, value in params.items():
            child.addParameterSources(key, make_sources(value))
        model_outputs = {}
        for out_name, (child_output, out_y) in outputs.items():
            out = QgsProcessingModelOutput(out_name, out_name)
            out.setChildId(child_id)
            out.setChildOutputName(child_output)
            out.setPosition(QPointF(COL['out'], out_y))
            model_outputs[out_name] = out
        child.setModelOutputs(model_outputs)
        model.addChildAlgorithm(child)
    model.updateDestinationParameters()  # turns the child outputs into model output parameters
    return model


def check_model(model):
    """Stop if the model has a broken link or a missing required value."""
    ok, issues = model.validate()
    if not ok:
        sys.exit('Model is not valid:\n  ' + '\n  '.join(issues))


def draw_png(model, png_path, scale=2):
    """Draw the model with the Modeler's own scene classes into a PNG (`scale` x canvas pixels)."""
    from qgis.core import QgsProcessingContext
    from qgis.gui import QgsModelGraphicsScene
    from qgis.PyQt.QtCore import QRectF, Qt
    from qgis.PyQt.QtGui import QColor, QImage, QPainter

    scene = QgsModelGraphicsScene()
    scene.setModel(model)
    scene.createItems(model, QgsProcessingContext())
    margin = 20
    bounds = scene.itemsBoundingRect().adjusted(-margin, -margin, margin, margin)
    image = QImage(int(bounds.width() * scale), int(bounds.height() * scale), QImage.Format.Format_RGB32)
    image.fill(QColor('#ffffff'))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), bounds,
                 Qt.AspectRatioMode.KeepAspectRatio)
    painter.end()
    png_path.parent.mkdir(parents=True, exist_ok=True)
    if not image.save(str(png_path)):
        sys.exit(f'Could not save {png_path}')
    print(f'Saved {png_path} ({image.width()} x {image.height()} px)')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--png', nargs='?', const=str(DEFAULT_PNG),
                        help=f'also draw the diagram (default {DEFAULT_PNG.relative_to(REPO)})')
    args = parser.parse_args()

    app = start_qgis(gui=bool(args.png))
    model = build_model()
    check_model(model)
    if not model.toFile(str(MODEL_FILE)):
        sys.exit(f'Could not save {MODEL_FILE}')
    print(f'Saved {MODEL_FILE.relative_to(REPO)}: {len(model.childAlgorithms())} steps, '
          f'{len(model.parameterComponents())} inputs, {len(model.outputDefinitions())} outputs')
    if args.png:
        draw_png(model, Path(args.png))
    app.exitQgis()


if __name__ == '__main__':
    main()
