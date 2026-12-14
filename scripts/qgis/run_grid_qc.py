"""Run the QGIS power grid QC model (grid_qc.model3) and compare it with the SQL grid QC.

Steps:
  1. Copy the inputs from PostGIS (core.power_lines, core.substations, core.power_plants,
     core.study_boundary; EPSG:26915) into data/qgis/grid_qc_inputs.gpkg, so the model can also be
     run from the command line or the Modeler without a database connection.
  2. Run scripts/qgis/grid_qc.model3 on that snapshot.
  3. Save every error layer into data/qgis/grid_qc_results.gpkg (both GeoPackages are git-ignored),
     and write data/qgis/grid_qc_cli.json for a stand-alone qgis_process run of the model.
  4. Match the QGIS findings with the SQL findings in qc.grid_findings (etl/grid_qc.py) and write
     docs/qgis-grid-qc.md with the counts and the reasons they differ.
  5. Draw the error map web/public/img/qgis-grid-qc-errors.png (render_grid_qc_map.py).

Run with the QGIS Python, from the repo root (build the model first with build_grid_qc_model.py):
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\run_grid_qc.py
Options:
  --no-map   skip the error map

Credentials: as in render_basemap.py, the PG* settings in .env go into this process's environment
for libpq; layer URIs only name the database, so no file written here holds a user or password.
"""
import argparse
import re
import sys
import time
from collections import Counter
from pathlib import Path

import render_basemap as rb  # loads .env into the environment (values are never printed)
from build_grid_qc_model import MODEL_FILE, PLANT_TOL_M, YARD_TOL_M, start_qgis

# --- Config -----------------------------------------------------------------------------------
REPO = rb.REPO
OUT_DIR = REPO / 'data' / 'qgis'
INPUTS_GPKG = OUT_DIR / 'grid_qc_inputs.gpkg'
RESULTS_GPKG = OUT_DIR / 'grid_qc_results.gpkg'
CLI_PARAMS = OUT_DIR / 'grid_qc_cli.json'      # parameters for a qgis_process run of the model
CLI_OUT_DIR = OUT_DIR / 'cli'
REPORT = REPO / 'docs' / 'qgis-grid-qc.md'
SQL_REPORT = REPO / 'docs' / 'grid-qc.md'
MAP_PNG = REPO / 'web' / 'public' / 'img' / 'qgis-grid-qc-errors.png'
MODEL_PNG = REPO / 'web' / 'public' / 'img' / 'qgis-grid-qc-model.png'

SQL_TOUCH_TOL_M = 2.0  # etl/grid_qc.py: an end within 2 m of another line counts as connected
SAME_POINT_M = 0.5     # a QGIS and an SQL finding closer than this are the same finding

# Substation yards: polygon yards as they are; point-only substations as 0.5 m circles, so one
# polygon layer carries both (the same COALESCE(geom, pt) shape the SQL QC measures from).
YARDS_SQL = ("SELECT sub_id, osm_type, osm_id, name, substation_type, "
             "COALESCE(geom, ST_Multi(ST_Buffer(pt, 0.5, 8)))::geometry(MultiPolygon, 26915) AS geom "
             "FROM core.substations")

# Model output name -> GeoPackage table name. The order is the order of the report table.
OUTPUTS = {
    'Invalid power lines': 'invalid_power_lines',
    'Invalid substation yards': 'invalid_substation_yards',
    'Duplicated lines': 'duplicated_lines',
    'Self-intersecting lines': 'self_intersecting_lines',
    'All dangle ends': 'all_dangle_ends',
    'Unexplained dangles': 'unexplained_dangles',
    'Line crossings': 'line_crossings',
    'Voltage mismatches': 'voltage_mismatches',
    'Substations without a line': 'substations_without_line',
}
TOOLS = {  # the QGIS tool behind each output, for the report
    'Invalid power lines': 'Check validity (GEOS)',
    'Invalid substation yards': 'Check validity (GEOS)',
    'Duplicated lines': 'Duplicated geometries',
    'Self-intersecting lines': 'Self-intersections',
    'All dangle ends': 'Dangle-end lines',
    'Unexplained dangles': 'Dangle-end lines > join > extract by expression > 2x extract by location',
    'Line crossings': 'Lines intersecting each other',
    'Voltage mismatches': 'Line intersections > extract within distance > expression > extract by location',
    'Substations without a line': 'Point on surface > snap geometries > Points outside lines',
}

from qgis.core import (  # noqa: E402  (after render_basemap has set up the environment)
    Qgis, QgsDataSourceUri, QgsGeometry, QgsProcessingContext, QgsProcessingFeedback,
    QgsProcessingModelAlgorithm, QgsSpatialIndex, QgsVectorLayer,
)


# --- Inputs -----------------------------------------------------------------------------------


def query_layer(sql_text, name, key):
    """A read-only PostGIS layer from a fixed SELECT (no user input). URI names only the database."""
    import os
    uri = QgsDataSourceUri()
    uri.setDatabase(os.environ.get('PGDATABASE', 'stl_gis'))
    uri.setDataSource('', f'({sql_text})', 'geom', '', key)
    uri.setSrid('26915')
    layer = QgsVectorLayer(uri.uri(False), name, 'postgres')
    if not layer.isValid():
        sys.exit(f'Could not open the {name} query. Is PostgreSQL running?')
    return layer


def package(layers, gpkg):
    """Write layers (table name = layer name) into a fresh GeoPackage; reruns replace the file."""
    import processing
    gpkg.parent.mkdir(parents=True, exist_ok=True)
    processing.run('native:package', {
        'LAYERS': layers, 'OUTPUT': str(gpkg), 'OVERWRITE': True,
        'SAVE_STYLES': False, 'SAVE_METADATA': False, 'SELECTED_FEATURES_ONLY': False,
        'EXPORT_RELATED_LAYERS': False,
    })


def gpkg_layer(gpkg, table):
    """Open one table of a GeoPackage."""
    layer = QgsVectorLayer(f'{gpkg}|layername={table}', table, 'ogr')
    if not layer.isValid():
        sys.exit(f'Could not open {table} in {gpkg}')
    return layer


def snapshot_inputs():
    """Copy the four model inputs from PostGIS into INPUTS_GPKG and return them opened from there."""
    sources = {
        'power_lines': rb.pg_layer('core.power_lines', 'power_lines', key='line_id'),
        'substation_yards': query_layer(YARDS_SQL, 'substation_yards', 'sub_id'),
        'power_plants': rb.pg_layer('core.power_plants', 'power_plants', key='id'),
        'study_boundary': rb.pg_layer('core.study_boundary', 'study_boundary', key='id'),
    }
    package(list(sources.values()), INPUTS_GPKG)
    return {name: gpkg_layer(INPUTS_GPKG, name) for name in sources}


# --- Run the model ----------------------------------------------------------------------------


def run_model(inputs):
    """Run grid_qc.model3 on the snapshot; return {output name: layer} with the error layers."""
    import processing
    model = QgsProcessingModelAlgorithm()
    if not MODEL_FILE.exists() or not model.fromFile(str(MODEL_FILE)):
        sys.exit(f'Could not load {MODEL_FILE}. Build it with build_grid_qc_model.py first.')
    params = dict(inputs)
    for p in model.parameterDefinitions():  # tolerances, precision, filter: the model's defaults
        if p.name() not in params and p.defaultValue() is not None:
            params[p.name()] = p.defaultValue()
    for dest in model.destinationParameterDefinitions():
        params[dest.name()] = 'TEMPORARY_OUTPUT'
    context = QgsProcessingContext()
    started = time.perf_counter()
    results = processing.run(model, params, context=context, feedback=QgsProcessingFeedback())
    print(f'Model ran in {time.perf_counter() - started:.1f} s')

    layers = {}
    for dest in model.destinationParameterDefinitions():
        out_name = dest.description()  # name is a safe id like 'unexplained_dangles'; the label is ours
        layer = results[dest.name()]   # processing.run returns temporary outputs as layers
        if isinstance(layer, str):
            layer = QgsVectorLayer(layer, out_name, 'ogr')
        layer.setName(OUTPUTS[out_name])  # = the table name in the results GeoPackage
        if not layer.isValid():
            sys.exit(f'Model output {out_name} could not be opened')
        layers[out_name] = layer
    package([layers[name] for name in OUTPUTS], RESULTS_GPKG)
    return {name: gpkg_layer(RESULTS_GPKG, table) for name, table in OUTPUTS.items()}


# --- Compare with the SQL QC ------------------------------------------------------------------


def sql_findings():
    """{finding_type: [(point, title, (osm_type, osm_id))]} from qc.grid_findings."""
    layer = rb.pg_layer('qc.grid_findings', 'grid_findings', key='id')
    found = {}
    for f in layer.getFeatures():
        found.setdefault(f['finding_type'], []).append(
            (f.geometry().asPoint(), f['title'], (f['osm_type'], int(f['osm_id']))))
    return found


def sql_report_info():
    """The date and counts that docs/grid-qc.md was generated with (to spot a stale table)."""
    if not SQL_REPORT.exists():
        return None, {}
    text = SQL_REPORT.read_text(encoding='utf-8')
    date = re.search(r'Generated (\S+ \S+)', text)
    counts = {}
    for label, key in (('Dangling 138/345 kV transmission end', 'tx_dangle'),
                       ('Dangling 34.5 kV subtransmission end', 'subtx_dangle'),
                       ('Voltage mismatch outside substation', 'voltage_mismatch'),
                       ('Substation with no mapped OSM lines', 'unmapped_feed')):
        m = re.search(rf'\| {re.escape(label)} \| [^|]+ \| (\d+) \|', text)
        if m:
            counts[key] = int(m.group(1))
    return (date.group(1) if date else None), counts


def match_points(a_points, b_points, tol=SAME_POINT_M):
    """Split a_points into (matched, unmatched): matched = a point of b_points lies within `tol`."""
    index = QgsSpatialIndex()
    for i, p in enumerate(b_points):
        index.addFeature(i, QgsGeometry.fromPointXY(p).boundingBox())
    matched, unmatched = [], []
    for p in a_points:
        (matched if index.nearestNeighbor(p, 1, tol) else unmatched).append(p)
    return matched, unmatched


def near_other_line(point, own_line_id, lines, index, tol):
    """True if `point` is within `tol` m of a power line other than its own."""
    geom = QgsGeometry.fromPointXY(point)
    for fid in index.intersects(geom.buffer(tol, 4).boundingBox()):
        line = lines.getFeature(fid)
        if line['line_id'] != own_line_id and line.geometry().distance(geom) <= tol:
            return True
    return False


def compare(results, inputs):
    """Match each QGIS check with its SQL twin; return rows and the numbers behind the notes."""
    sql = sql_findings()
    lines = inputs['power_lines']
    line_index = QgsSpatialIndex(lines.getFeatures())

    # Dangles: same point (the QGIS layer is exact topology; the SQL QC allows a 2 m gap).
    q_dangles = list(results['Unexplained dangles'].getFeatures())
    q_pts = [f.geometry().asPoint() for f in q_dangles]
    s_pts = [p for p, _, _ in sql.get('dangle', [])]
    _, only_sql_d = match_points(s_pts, q_pts)
    only_q_d = [f for f in q_dangles if not match_points([f.geometry().asPoint()], s_pts)[0]]
    gap_2m = sum(near_other_line(f.geometry().asPoint(), f['line_id'], lines, line_index, SQL_TOUCH_TOL_M)
                 for f in only_q_d)
    dangle_classes = Counter(f['voltage_class'] for f in q_dangles)
    sql_tx = sum('subtransmission' not in t for _, t, _ in sql.get('dangle', []))

    # Voltage mismatches: matched by line pair, because two lines can meet at more than one point
    # and each method may keep a different one. An SQL point matches a QGIS pair if it lies on both.
    # Both methods put the lower line_id first and the SQL row keeps that line's osm_id, so the
    # osm_id must agree too; each SQL point is used once (three lines can meet at one point).
    line_geom = {f['line_id']: f.geometry() for f in lines.getFeatures()}
    line_osm = {f['line_id']: int(f['osm_id']) for f in lines.getFeatures()}
    zones = [f.geometry().buffer(YARD_TOL_M, 8) for f in inputs['substation_yards'].getFeatures()]
    zones += [f.geometry().buffer(PLANT_TOL_M, 8) for f in inputs['power_plants'].getFeatures()]
    s_mm = [(QgsGeometry.fromPointXY(p), key[1]) for p, _, key in sql.get('voltage_mismatch', [])]
    def sql_reason(f):
        """Why the SQL rule would skip this QGIS pair ('' = it would report it too)."""
        ga, gb = line_geom[f['line_id']], line_geom[f['b_line_id']]
        if not ga.touches(gb):
            return 'also_cross'          # they meet end-on AND cross elsewhere: not ST_Touches
        if any(z.intersects(ga.intersection(gb)) for z in zones):
            return 'other_meet_at_yard'  # another meeting point of the pair is at a yard or plant
        return ''

    # Where three or more lines meet, one SQL point can fit several QGIS pairs, so first match the
    # pairs that pass the SQL rules, then the rest.
    q_mm = sorted(results['Voltage mismatches'].getFeatures(), key=lambda f: sql_reason(f) != '')
    used_sql = set()
    unmatched = Counter()
    for f in q_mm:
        ga, gb = line_geom[f['line_id']], line_geom[f['b_line_id']]
        hits = [i for i, (p, osm_id) in enumerate(s_mm)
                if i not in used_sql and osm_id == line_osm[f['line_id']]
                and ga.distance(p) <= SAME_POINT_M and gb.distance(p) <= SAME_POINT_M]
        if hits:
            used_sql.add(hits[0])
        else:
            unmatched[sql_reason(f) or 'other'] += 1
    same_mm = len(used_sql)
    also_cross, other_meet_at_yard, other_mm = (unmatched['also_cross'], unmatched['other_meet_at_yard'],
                                                unmatched['other'])

    # Substations without a line: same OSM object (sub_id -> osm_type/osm_id through the yards).
    yards = {f['sub_id']: f for f in inputs['substation_yards'].getFeatures()}
    q_subs = {(yards[f['sub_id']]['osm_type'], int(yards[f['sub_id']]['osm_id']))
              for f in results['Substations without a line'].getFeatures()}
    s_subs = {key for _, _, key in sql.get('unmapped_feed', [])}
    only_q_subs = q_subs - s_subs
    # Why: the QGIS step measures from the yard's point on surface; the SQL from the yard edge.
    by_key = {(f['osm_type'], int(f['osm_id'])): f for f in yards.values()}
    edge_within = sum(any(lines.getFeature(fid).geometry().distance(by_key[k].geometry()) <= YARD_TOL_M
                          for fid in line_index.intersects(by_key[k].geometry().buffer(YARD_TOL_M, 4).boundingBox()))
                      for k in only_q_subs)

    rows = [
        ('Dangling transmission/subtransmission end', len(s_pts), len(q_pts),
         len(q_pts) - len(only_q_d), len(only_q_d), len(only_sql_d)),
        ('Voltage mismatch outside a yard or plant', len(s_mm), len(q_mm),
         same_mm, len(q_mm) - same_mm, len(s_mm) - len(used_sql)),
        ('Substation with no line within 35 m', len(s_subs), len(q_subs),
         len(q_subs & s_subs), len(only_q_subs), len(s_subs - q_subs)),
    ]
    notes = {
        'dangle_classes': dangle_classes, 'sql_tx': sql_tx, 'gap_2m': gap_2m,
        'only_q_d': len(only_q_d), 'only_sql_d': len(only_sql_d),
        'only_q_mm': len(q_mm) - same_mm, 'only_sql_mm': len(s_mm) - len(used_sql),
        'also_cross': also_cross, 'other_meet_at_yard': other_meet_at_yard, 'other_mm': other_mm,
        'only_q_subs': len(only_q_subs), 'edge_within': edge_within,
        'only_sql_subs': len(s_subs - q_subs),
    }
    return rows, notes


# --- Report -----------------------------------------------------------------------------------


def table(header, rows, right):
    """A Markdown table; `right` marks the right-aligned (number) columns."""
    out = ['| ' + ' | '.join(header) + ' |',
           '|' + '|'.join('--:' if r else '---' for r in right) + '|']
    out += ['| ' + ' | '.join(str(c) for c in row) + ' |' for row in rows]
    return out


def all_or_some(part, whole, subject, predicate):
    """'All 5 dangles ... are ...' when every one matches, else 'Of the 5 dangles ..., 3 are ...'."""
    if part == whole:
        return f"All {whole} {subject} {predicate}"
    return f"Of the {whole} {subject}, {part} {predicate}"


def dangle_note(only_qgis, small_gaps, only_sql):
    """The 'why dangles differ' sentences, worded so zero and all-match counts read naturally."""
    tol = f"{SQL_TOUCH_TOL_M:g} m"
    if only_qgis == 0:
        text = "QGIS reports no extra dangles."
    else:
        text = all_or_some(small_gaps, only_qgis, 'dangles that only QGIS reports',
                           f"are gaps under {tol} (worth a look in OSM, but the SQL rule allows them)")
        if only_qgis - small_gaps:
            text += f"; the other {only_qgis - small_gaps} need a closer look"
        text += '.'
    if only_sql == 0:
        return text + ' Every SQL dangle is also in the QGIS layer.'
    return text + f" {only_sql} SQL dangles are not in the QGIS layer."


def substation_note(only_qgis, edge_within, only_sql):
    """The 'why substation counts differ' sentences, worded like dangle_note."""
    if only_qgis == 0:
        text = "QGIS flags no extra substations."
    else:
        text = all_or_some(edge_within, only_qgis, 'substations that only QGIS flags',
                           f"have a line within {YARD_TOL_M:g} m of the yard outline but not of "
                           "the yard's center point (large yards)") + '.'
    if only_sql == 0:
        return text + ' SQL flags none that QGIS misses.'
    return text + f" SQL flags {only_sql} that QGIS misses."


def write_report(inputs, results, rows, notes):
    """Write docs/qgis-grid-qc.md from the generated numbers."""
    counts = {name: layer.featureCount() for name, layer in results.items()}
    sql_date, sql_doc = sql_report_info()
    sql_live = {'dangle': rows[0][1], 'voltage_mismatch': rows[1][1], 'unmapped_feed': rows[2][1]}
    doc_total_dangles = sql_doc.get('tx_dangle', 0) + sql_doc.get('subtx_dangle', 0)
    stale = (sql_doc and (doc_total_dangles != sql_live['dangle']
                          or sql_doc.get('voltage_mismatch') != sql_live['voltage_mismatch']
                          or sql_doc.get('unmapped_feed') != sql_live['unmapped_feed']))
    classes = notes['dangle_classes']
    n_steps = len(_model_steps())
    inp = {name: layer.featureCount() for name, layer in inputs.items()}

    L = [
        '# Power grid QC in QGIS (Graphical Modeler)', '',
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `scripts/qgis/run_grid_qc.py` with QGIS "
        f"{Qgis.version().split('-')[0]}. The model `scripts/qgis/grid_qc.model3` ({n_steps} steps) is the "
        'QGIS equivalent of an ArcGIS ModelBuilder QC model. It re-checks the OpenStreetMap power network '
        'that `etl/grid_qc.py` checks in SQL, so the two methods can be compared.', '',
        f"Inputs (EPSG:26915): {inp['power_lines']} power line pieces, {inp['substation_yards']} substations, "
        f"{inp['power_plants']} power plants, the study boundary. "
        'Tolerances: substation yard 35 m, power plant 100 m, study edge 15 m (the same as the SQL QC); '
        'geometry checkers treat differences under 1 mm as zero.', '',
        f'![Model diagram](../web/public/img/{MODEL_PNG.name})', '',
        '## Results per check', '',
        *table(['Model output', 'QGIS tool(s)', 'Features'],
               [(name, TOOLS[name], counts[name]) for name in OUTPUTS], [False, False, True]),
        '',
        f"Unexplained dangles by line class: {classes.get('transmission', 0)} transmission (138/345 kV), "
        f"{classes.get('subtransmission', 0)} subtransmission (34.5 kV).",
        '',
        '## Comparison with the SQL grid QC', '',
        'SQL counts are read live from `qc.grid_findings`'
        + (f' (`docs/grid-qc.md` was generated {sql_date})' if sql_date else '') + '. '
        f'Dangles are "the same" when they lie within {SAME_POINT_M} m of each other; a voltage '
        f'mismatch when the SQL point lies on both lines of the QGIS line pair; substations by OSM id.', '',
        *table(['Finding', 'SQL', 'QGIS model', 'Same features', 'Only QGIS', 'Only SQL'],
               rows, [False, True, True, True, True, True]),
        '',
    ]
    if stale:
        L += ['> Note: `qc.grid_findings` no longer matches the counts in `docs/grid-qc.md`; '
              'rerun `etl/grid_qc.py` to refresh that report.', '']

    L += ['## Why the counts differ', '',
          f"- **Dangles.** The QGIS dangle checker is exact: an end must sit on another line. The SQL QC "
          f"treats an end within {SQL_TOUCH_TOL_M:g} m of another line as connected. "
          + dangle_note(notes['only_q_d'], notes['gap_2m'], notes['only_sql_d']) + ' '
          f"Both agree on transmission: QGIS {classes.get('transmission', 0)}, SQL {notes['sql_tx']}. "
          'OSM splits a line into several ways at every tag change, so a dangle check only works on '
          'the full network; the model therefore checks all lines and filters by voltage afterwards.',
          f"- **Voltage mismatches.** QGIS finds the meeting points with Line intersections and keeps "
          f"the ones at a line end, as `ST_Touches` does in SQL. Both compare the set of voltages on "
          f"each side, so multi-circuit taps such as 138;34.5 kV meeting 34.5 kV pass in both. "
          f"Of the {notes['only_q_mm']} line pairs only QGIS reports, {notes['also_cross']} meet end-on "
          f"but also cross somewhere else, which PostGIS does not count as `ST_Touches`; "
          f"{notes['other_meet_at_yard']} meet at more than one point and one of the others is inside a "
          f"yard or plant zone, so the SQL QC drops the whole pair while the model judges each point"
          + (f"; {notes['other_mm']} have another cause" if notes['other_mm'] else '')
          + ('. Every SQL finding has a QGIS pair.' if notes['only_sql_mm'] == 0
             else f". {notes['only_sql_mm']} SQL findings have no QGIS pair."),
          f"- **Substations without a line.** QGIS has no distance option in its point-covered-by-line "
          f"checker (its tolerance is numeric precision), so the model snaps each substation's point on "
          f"surface to the nearest line within {YARD_TOL_M:g} m and then checks it. The SQL QC measures "
          f"{YARD_TOL_M:g} m from the yard outline instead. "
          + substation_note(notes['only_q_subs'], notes['edge_within'], notes['only_sql_subs']),
          '- **Line crossings** (no SQL twin): power lines that cross without a shared vertex. In OSM '
          'that is usually right (one circuit passes over another), so this is a review list, not an '
          'error count.',
          f"- Power plants use a {PLANT_TOL_M:g} m zone in both methods.",
          '',
          '## Run it', '',
          'From the repo root in PowerShell (PostgreSQL running, QGIS 3.44 LTR):',
          '```powershell',
          '& "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\build_grid_qc_model.py --png',
          '& "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\run_grid_qc.py',
          '```',
          'The model also runs on its own with `qgis_process` on the input snapshot (no database '
          f'needed). `run_grid_qc.py` writes its parameters to `{CLI_PARAMS.relative_to(REPO).as_posix()}`; '
          'they go in as JSON because the `|layername=` part of a GeoPackage path does not survive '
          'the command line of the .bat wrapper. Every model output must be named, so the file '
          f'sends them to `{CLI_OUT_DIR.relative_to(REPO).as_posix()}/`:',
          '```powershell',
          f'Get-Content {CLI_PARAMS.relative_to(REPO)} | & "C:\\Program Files\\QGIS 3.44.15\\bin\\qgis_process-qgis-ltr.bat" '
          'run scripts\\qgis\\grid_qc.model3 -',
          '```',
          'To open the model in QGIS: Processing Toolbox > Models (gear menu) > Open Existing Model, '
          'pick `scripts/qgis/grid_qc.model3`, and point the four inputs at the layers of '
          f'`{INPUTS_GPKG.relative_to(REPO).as_posix()}`.',
          f'Outputs (git-ignored): `{INPUTS_GPKG.relative_to(REPO).as_posix()}` (inputs) and '
          f'`{RESULTS_GPKG.relative_to(REPO).as_posix()}` (one table per model output). '
          f'Error map: `web/public/img/{MAP_PNG.name}`.',
          '']
    REPORT.write_text('\n'.join(L), encoding='utf-8')
    print(f'Wrote {REPORT.relative_to(REPO)}')
    return counts


def write_cli_params():
    """Write the JSON parameters for `qgis_process run grid_qc.model3 -` (paths relative to the repo)."""
    import json
    inputs_path = INPUTS_GPKG.relative_to(REPO).as_posix()
    out_dir = CLI_OUT_DIR.relative_to(REPO).as_posix()
    params = {name: f'{inputs_path}|layername={name}'
              for name in ('power_lines', 'substation_yards', 'power_plants', 'study_boundary')}
    model = QgsProcessingModelAlgorithm()
    model.fromFile(str(MODEL_FILE))
    for p in model.parameterDefinitions():  # tolerances and filter written out: easy to edit, and
        if p.name() not in params and not p.isDestination():  # qgis_process skips the expression default
            params[p.name()] = p.defaultValue()
    for dest in model.destinationParameterDefinitions():
        params[dest.name()] = f'{out_dir}/{dest.name()}.gpkg'
    CLI_OUT_DIR.mkdir(parents=True, exist_ok=True)
    CLI_PARAMS.write_text(json.dumps({'inputs': params}, indent=2), encoding='utf-8')


def _model_steps():
    """The child algorithms of the saved model (for the step count in the report)."""
    model = QgsProcessingModelAlgorithm()
    model.fromFile(str(MODEL_FILE))
    return model.childAlgorithms()


def check_no_password(paths):
    """Fail if any written file contains the database password (the value is never printed)."""
    import os
    password = os.environ.get('PGPASSWORD', '')
    if not password:
        return
    for path in paths:
        if path.exists() and password.encode('utf-8') in path.read_bytes():
            sys.exit(f'{path} contains the database password; delete it and check the layer URIs.')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--no-map', action='store_true', help='skip the error map PNG')
    args = parser.parse_args()

    app = start_qgis(gui=not args.no_map)  # the map layout needs fonts, so a GUI application
    run(args)
    # Every layer was created inside run() and is gone now. Layers still alive when QGIS shuts
    # down make Python crash on exit (access violation), so keep this order.
    app.exitQgis()


def run(args):
    """Snapshot, model run, comparison, report and map."""
    inputs = snapshot_inputs()
    results = run_model(inputs)
    rows, notes = compare(results, inputs)
    counts = write_report(inputs, results, rows, notes)
    write_cli_params()
    for name in OUTPUTS:
        print(f'  {name}: {counts[name]}')
    for row in rows:
        print('  vs SQL: {} | SQL {} | QGIS {} | same {} | only QGIS {} | only SQL {}'.format(*row))
    if not args.no_map:
        from render_grid_qc_map import render_map
        render_map(inputs, results, MAP_PNG)
    check_no_password([MODEL_FILE, REPORT, INPUTS_GPKG, RESULTS_GPKG, MAP_PNG, MODEL_PNG])
    print('Password check: no written file contains the database password')


if __name__ == '__main__':
    main()
