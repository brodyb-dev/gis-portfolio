"""Data step of the QGIS atlas map book: coverage table, DEM values, build checks, facts report.

Steps (each rerun gives the same result):
  1. copy scripts/qgis/atlas_overrides.csv into analysis.atlas_profile_override
  2. run db/analysis/09_atlas.sql (profile lines, map order, scale, sheet frames, fact text)
  3. sample the 10 m DEM along every profile line and write ground_ft, z_min_ft, z_max_ft,
     z_end_ft, climbs, the profile Y range and the vertical exaggeration back to the table
  4. run the build checks and write docs/atlas-facts.md

build_atlas.py imports this module and calls prepare(); it can also run on its own:
  "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\qgis\\atlas_data.py

Database access: psycopg reads the PG* settings that render_basemap.load_env() put in the
environment, so no password is ever written to a file or printed.
"""
import csv
import datetime
import math
import struct
import sys
import zlib

import numpy as np
import psycopg
from psycopg.rows import dict_row
from osgeo import gdal

from render_basemap import REPO  # importing it also loads .env into the environment

# --- Config -----------------------------------------------------------------------------------
SQL_FILE = REPO / 'db' / 'analysis' / '09_atlas.sql'
OVERRIDES_CSV = REPO / 'scripts' / 'qgis' / 'atlas_overrides.csv'
DEM = REPO / 'data' / 'raw' / 'dem' / 'county_3dep_10m_695360_4250240_752290_4310130.tif'
OSM_PBF = REPO / 'data' / 'raw' / 'missouri-latest.osm.pbf'
FACTS_MD = REPO / 'docs' / 'atlas-facts.md'

M_TO_FT = 3.28084
SAMPLE_STEP_M = 5.0          # spacing of DEM samples along each profile line
CLIMB_FT = 5.0               # "climbs" = A' at least this much higher than the substation
# Approximate plot area inside the profile item (item 11.0 x 2.30 in minus the axis labels);
# used only for the "Vertical exaggeration ~ N x" note.
PROFILE_PLOT_W_IN = 10.35
PROFILE_PLOT_H_IN = 1.90

# Source dates that the credits and notes print. Retrieval dates are from the README data table;
# the OSM date is read from the PBF header at run time (osm_extract_date).
NFHL_ZONES_PULLED = 'November 2, 2026'
NFHL_LEVEES_PULLED = 'December 8, 2026'
DEM_PULLED = 'December 11, 2026'
NHD_PULLED = 'November 2, 2026'
OVERTURE_RELEASE = '2026-10-21.0'
TIGER_YEAR = '2024'

gdal.UseExceptions()
SUGGESTIONS = {}   # sub_id -> (bearing_deg, distance_m) from suggest_bearing, for the review list


def log(msg):
    print(f'[atlas_data] {msg}', flush=True)


def connect():
    """A psycopg connection from the PG* environment (set by render_basemap.load_env)."""
    return psycopg.connect(autocommit=True)


def rows(conn, query, params=None):
    """Run a query and return a list of dicts."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return cur.fetchall()


# --- 1. Overrides -------------------------------------------------------------------------------


def number_or_none(text):
    return float(text) if text and text.strip() else None


def sync_overrides(conn):
    """Make analysis.atlas_profile_override match atlas_overrides.csv (the version-controlled copy)."""
    with OVERRIDES_CSV.open(encoding='utf-8', newline='') as f:
        overrides = [r for r in csv.DictReader(f) if r['sub_id'].strip()]
    for r in overrides:
        if not r['reason'].strip():
            sys.exit(f'Override for sub_id {r["sub_id"]} has no reason (atlas_overrides.csv).')
    with conn.cursor() as cur:
        cur.execute('CREATE TABLE IF NOT EXISTS analysis.atlas_profile_override ('
                    'sub_id integer PRIMARY KEY, bearing_deg double precision, back_m double precision, '
                    'fwd_m double precision, reason text NOT NULL)')
        cur.execute('DELETE FROM analysis.atlas_profile_override')
        for r in overrides:
            cur.execute('INSERT INTO analysis.atlas_profile_override VALUES (%s, %s, %s, %s, %s)',
                        (int(r['sub_id']), number_or_none(r['bearing_deg']), number_or_none(r['back_m']),
                         number_or_none(r['fwd_m']), r['reason'].strip()))
    log(f'{len(overrides)} profile override(s) from {OVERRIDES_CSV.name}')


# --- 3. DEM sampling ----------------------------------------------------------------------------


class Dem:
    """The 10 m DEM in memory, with nearest-cell lookups in its own CRS (EPSG:26915, meters)."""

    def __init__(self, path):
        ds = gdal.Open(str(path))
        band = ds.GetRasterBand(1)
        self.values = band.ReadAsArray().astype('float64')
        self.nodata = band.GetNoDataValue()
        self.x0, self.dx, _, self.y0, _, self.dy = ds.GetGeoTransform()
        self.extent = (self.x0, self.y0 + self.dy * ds.RasterYSize,
                       self.x0 + self.dx * ds.RasterXSize, self.y0)

    def height_m(self, x, y):
        """Height in meters at (x, y), or None outside the DEM or on a nodata cell."""
        col = int((x - self.x0) / self.dx)
        row = int((y - self.y0) / self.dy)
        if not (0 <= row < self.values.shape[0] and 0 <= col < self.values.shape[1]):
            return None
        z = self.values[row, col]
        return None if (self.nodata is not None and z == self.nodata) or np.isnan(z) else float(z)


def points_along(coords, step):
    """Points every `step` meters along a polyline given as [(x, y), ...], ends included."""
    out = []
    for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n)]
    return out + [coords[-1]]


def profile_values(dem, coords):
    """DEM values (feet) for one A-S-A' line: ground at S, min, max, A' end and missing samples."""
    samples = [dem.height_m(x, y) for x, y in points_along(coords, SAMPLE_STEP_M)]
    good = [z * M_TO_FT for z in samples if z is not None]
    ground = dem.height_m(*coords[1])
    end = dem.height_m(*coords[-1])
    return {
        'ground_ft': ground * M_TO_FT if ground is not None else None,
        'z_end_ft': end * M_TO_FT if end is not None else None,
        'z_min_ft': min(good) if good else None,
        'z_max_ft': max(good) if good else None,
        'missing': len(samples) - len(good),
        'samples': len(samples),
    }


def y_range(z_min_ft, z_max_ft):
    """Profile Y range: 10 ft below the lowest and above the highest point, on 10 ft steps."""
    return math.floor((z_min_ft - 10) / 10) * 10, math.ceil((z_max_ft + 10) / 10) * 10


def vertical_exaggeration(length_ft, y_min, y_max):
    """Horizontal feet per plot inch divided by vertical feet per plot inch."""
    return (length_ft / PROFILE_PLOT_W_IN) / ((y_max - y_min) / PROFILE_PLOT_H_IN)


def suggest_bearing(dem, x, y, rise_ft=15.0, step_deg=10, max_m=2600.0):
    """DEM radial search: the bearing from (x, y) that climbs `rise_ft` soonest.

    Tests 36 bearings, walking out 10 m at a time. Returns (bearing_deg, distance_m) or None. Used
    only to suggest overrides for lines flagged for review; a person accepts them in the CSV.
    """
    z0 = dem.height_m(x, y)
    if z0 is None:
        return None
    target = z0 + rise_ft / M_TO_FT
    best = None
    for bearing in range(0, 360, step_deg):
        dx, dy = math.sin(math.radians(bearing)), math.cos(math.radians(bearing))
        d = 10.0
        while d <= max_m:
            z = dem.height_m(x + dx * d, y + dy * d)
            if z is not None and z >= target:
                if best is None or d < best[1]:
                    best = (bearing, d)
                break
            d += 10.0
    return best


def sample_dem(conn):
    """Fill the DEM columns of analysis.atlas_substations; return {sub_id: missing samples}."""
    dem = Dem(DEM)
    lines = rows(conn, 'SELECT sub_id, length_ft, ST_AsText(geom) AS wkt FROM analysis.atlas_substations')
    missing = {}
    with conn.cursor() as cur:
        for line in lines:
            coords = [tuple(map(float, p.split())) for p in line['wkt'][len('LINESTRING('):-1].split(',')]
            v = profile_values(dem, coords)
            SUGGESTIONS[line['sub_id']] = suggest_bearing(dem, *coords[1])
            if v['z_min_ft'] is None or v['ground_ft'] is None:
                sys.exit(f'sub_id {line["sub_id"]}: profile line has no DEM values.')
            y_min, y_max = y_range(v['z_min_ft'], v['z_max_ft'])
            climbs = v['z_end_ft'] is not None and v['z_end_ft'] - v['ground_ft'] >= CLIMB_FT
            cur.execute(
                'UPDATE analysis.atlas_substations SET ground_ft = %s, z_min_ft = %s, z_max_ft = %s, '
                'z_end_ft = %s, climbs = %s, y_min_ft = %s, y_max_ft = %s, ve = %s WHERE sub_id = %s',
                (v['ground_ft'], v['z_min_ft'], v['z_max_ft'], v['z_end_ft'], climbs, y_min, y_max,
                 vertical_exaggeration(line['length_ft'], y_min, y_max), line['sub_id']))
            missing[line['sub_id']] = v['missing']
    log(f'DEM sampled along {len(lines)} profile lines every {SAMPLE_STEP_M:g} m')
    return missing, dem.extent


# --- Source dates -------------------------------------------------------------------------------


def _varint(buf, i):
    """Decode one protobuf varint at buf[i]; return (value, next index)."""
    shift = value = 0
    while True:
        byte = buf[i]
        i += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, i


def _fields(buf):
    """Yield (field number, value) pairs of a protobuf message (varint and length-delimited only)."""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 2:
            size, i = _varint(buf, i)
            value, i = buf[i:i + size], i + size
        else:
            raise ValueError(f'unexpected protobuf wire type {wire}')
        yield number, value


def osm_extract_date(pbf):
    """The replication timestamp in an OSM PBF header block (field 32), as an aware datetime.

    The PBF file starts with a 4-byte length, a BlobHeader, then a zlib Blob holding the header
    block. Reading it here avoids a dependency on osmium for one date.
    """
    with open(pbf, 'rb') as f:
        header = dict(_fields(f.read(struct.unpack('>I', f.read(4))[0])))
        blob = dict(_fields(f.read(header[3])))
    block = zlib.decompress(blob[3]) if 3 in blob else blob[1]
    stamp = dict(_fields(block)).get(32)
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc) if stamp else None


# --- 4. Checks and facts ------------------------------------------------------------------------


def summary_facts(conn):
    """Study-wide numbers that the cover, notes page and facts report print."""
    f = rows(conn, """
        SELECT count(*) AS exposed,
               count(*) FILTER (WHERE flood_class = '100-yr') AS n100,
               count(*) FILTER (WHERE flood_class = '500-yr') AS n500,
               count(*) FILTER (WHERE flood_class = 'levee') AS nlevee,
               count(*) FILTER (WHERE is_floodway) AS floodway,
               count(*) FILTER (WHERE flood_access = 'in_100yr_severed') AS severed,
               count(*) FILTER (WHERE flood_access = 'dry_isolated') AS dry_isolated_in_atlas,
               count(*) FILTER (WHERE map_scale = 12000) AS pages_12k,
               count(*) FILTER (WHERE map_scale = 24000) AS pages_24k,
               count(*) FILTER (WHERE NOT reaches_high_ground) AS not_high_ground,
               count(*) FILTER (WHERE NOT climbs) AS not_climbing,
               count(*) FILTER (WHERE has_override) AS overrides,
               count(*) FILTER (WHERE name IS NULL) AS unnamed,
               count(*) FILTER (WHERE static_bfe_ft IS NOT NULL) AS with_static_bfe,
               min(length_m) AS min_len_m, max(length_m) AS max_len_m, max(s_offset_m) AS max_s_offset_m
        FROM analysis.atlas_substations""")[0]
    g = rows(conn, """
        SELECT max(substations) FILTER (WHERE sort = 1) AS g100,
               max(substations) FILTER (WHERE sort = 2) - max(substations) FILTER (WHERE sort = 1) AS g500,
               max(substations) FILTER (WHERE sort = 3) AS glevee,
               max(substations_pos) FILTER (WHERE sort = 2) + max(substations_pos) FILTER (WHERE sort = 3)
                   AS exposed_by_point,
               max(substations) FILTER (WHERE sort = 4) AS study_total
        FROM analysis.grid_flood_summary""")[0]
    a = rows(conn, 'SELECT * FROM analysis.flood_access_summary')[0]
    s = rows(conn, """
        SELECT count(*) FILTER (WHERE voltage IS NULL) AS no_voltage,
               count(*) FILTER (WHERE operator IS NULL) AS no_operator
        FROM analysis.substation_pts""")[0]
    # Lines whose A' end still lies in a flood zone (any class): the notes page names them.
    wet = rows(conn, """
        SELECT a.map_no FROM analysis.atlas_substations a
        WHERE EXISTS (SELECT 1 FROM core.flood_zones z WHERE ST_Intersects(z.geom, ST_EndPoint(a.geom)))
        ORDER BY a.map_no""")
    f['wet_end_maps'] = [r['map_no'] for r in wet]
    f.update(g)
    f.update(a)
    f.update(s)
    f['edge_only'] = f['exposed'] - f['exposed_by_point']
    f['osm_date'] = osm_extract_date(OSM_PBF)
    return f


def check(facts, missing, dem_extent, conn):
    """The build checks. Returns a list of failure messages (empty = pass)."""
    fails = []
    if facts['exposed'] != 33:
        fails.append(f'atlas has {facts["exposed"]} features, expected 33')
    for mine, theirs, label in (('n100', 'g100', '100-yr'), ('n500', 'g500', '500-yr only'),
                                ('nlevee', 'glevee', 'levee')):
        if facts[mine] != facts[theirs]:
            fails.append(f'{label}: atlas {facts[mine]} vs grid_flood_summary {facts[theirs]}')
    nulls = rows(conn, 'SELECT count(*) AS n FROM analysis.atlas_substations WHERE map_no IS NULL')[0]['n']
    if nulls:
        fails.append(f'{nulls} rows without map_no')
    if facts['min_len_m'] < 1609 - 0.5 or facts['max_len_m'] > 3219 + 0.5:
        fails.append(f'profile length outside 1,609-3,219 m ({facts["min_len_m"]:.0f}-{facts["max_len_m"]:.0f})')
    if facts['max_s_offset_m'] >= 0.01:
        fails.append(f'substation point is {facts["max_s_offset_m"]:.3f} m off its line')
    for sub_id, n in missing.items():
        if n:
            fails.append(f'sub_id {sub_id}: {n} profile samples outside the DEM')
    return fails


def fmt(value, digits=0):
    """A number with thousands separators, or '-' for None."""
    if value is None:
        return '-'
    return f'{value:,.{digits}f}'


def height_text(diff_ft):
    """'12.3 ft above' or '4.5 ft below'."""
    return f'{abs(diff_ft):,.1f} ft {"above" if diff_ft >= 0 else "below"}'


def suggestion_text(sub_id):
    """'; DEM search: +15 ft at ... m on bearing ...' for the review list (empty when none found)."""
    best = SUGGESTIONS.get(sub_id)
    if not best:
        return '; DEM search: no bearing climbs 15 ft within 2,600 m'
    return f'; DEM search: +15 ft at {best[1]:,.0f} m on bearing {best[0]} deg'


def write_facts(conn, facts, fails, dem_extent):
    """docs/atlas-facts.md: every number and text the PDF prints, plus the checks and review flags."""
    pages = rows(conn, 'SELECT * FROM analysis.atlas_pages ORDER BY map_no')
    total_pages = len(pages) + 3
    osm = facts['osm_date']
    lines = [
        '# Atlas facts: "Substations and FEMA Flood Zones"',
        '',
        f'Generated by `scripts/qgis/atlas_data.py` on {datetime.date.today():%Y-%m-%d} from '
        '`analysis.atlas_pages` (`db/analysis/09_atlas.sql`). Every number in '
        '`web/public/docs/substation-floodplain-atlas.pdf` comes from this report. Do not edit by hand.',
        '',
        '## Build checks',
        '',
        '- Result: ' + ('**pass**' if not fails else '**FAIL**: ' + '; '.join(fails)),
        f'- Atlas features: {facts["exposed"]} (expected 33). By class: 100-yr {facts["n100"]}, '
        f'500-yr only {facts["n500"]}, behind levee {facts["nlevee"]}; `analysis.grid_flood_summary`: '
        f'{facts["g100"]} / {facts["g500"]} / {facts["glevee"]}.',
        f'- Profile lines: {fmt(facts["min_len_m"])}-{fmt(facts["max_len_m"])} m long (allowed 1,609-3,219); '
        f'largest substation offset from its line {facts["max_s_offset_m"]:.4f} m (allowed < 0.01).',
        f'- DEM: `{DEM.name}`, extent {", ".join(fmt(v) for v in dem_extent)} (EPSG:26915); every '
        'profile sample falls inside it' + ('.' if not any('outside the DEM' in f for f in fails) else ' (NO, see above).'),
        f'- Pages: {total_pages} = cover + index + {len(pages)} maps + notes. Scales: '
        f'{facts["pages_12k"]} at 1:12,000, {facts["pages_24k"]} at 1:24,000.',
        '',
        '## Study-wide numbers (cover, index, notes page)',
        '',
        '| Fact | Value | Source |',
        '|---|--:|---|',
        f'| Substations touching a FEMA flood zone | {facts["exposed"]} | atlas_substations |',
        f'| ... in the 100-yr floodplain | {facts["n100"]} | flood_class |',
        f'| ... of those in the Regulatory Floodway | {facts["floodway"]} | is_floodway |',
        f'| ... 100-yr substations whose road access is severed | {facts["severed"]} of {facts["n100"]} | flood_access |',
        f'| ... in the 500-yr floodplain only | {facts["n500"]} | flood_class |',
        f'| ... behind a levee (Zone X) | {facts["nlevee"]} | flood_class |',
        f'| Exposed if only the interior point is tested | {facts["exposed_by_point"]} ({facts["edge_only"]} touch by the yard edge only) | grid_flood_summary.substations_pos |',
        f'| Dry substations isolated by flooded approach roads (study-wide) | {facts["subs_dry_isolated"]} | flood_access_summary |',
        f'| ... of those in the atlas (500-yr) | {facts["dry_isolated_in_atlas"]} | flood_access |',
        f'| Substations in the study area | {facts["study_total"]} | grid_flood_summary |',
        f'| ... without an OSM voltage tag | {facts["no_voltage"]} | substation_pts |',
        f'| ... without an OSM operator tag | {facts["no_operator"]} | substation_pts |',
        f'| Atlas sites with no name in OSM | {facts["unnamed"]} | name |',
        f'| Atlas sites touching a polygon with a FEMA static BFE | {facts["with_static_bfe"]} | static_bfe_ft (not printed: NFHL V_DATUM not fetched) |',
        f'| Profile lines that do not reach the dry edge + 400 m | {facts["not_high_ground"]} | reaches_high_ground |',
        f'| Profile lines whose dry end is < {CLIMB_FT:g} ft above the yard | {facts["not_climbing"]} | climbs |',
        f'| Manual profile overrides (line changed after review) | {facts["overrides"]} | atlas_profile_override |',
        f'| Profile lines whose A\' end is still in a flood zone | {len(facts["wet_end_maps"])} '
        f'(maps {", ".join(map(str, facts["wet_end_maps"])) or "none"}) | ST_EndPoint in core.flood_zones |',
        '',
        '## Source dates (credits and notes page)',
        '',
        f'- FEMA NFHL flood zones retrieved {NFHL_ZONES_PULLED}; levees and floodwalls {NFHL_LEVEES_PULLED} (README data table).',
        f'- OpenStreetMap Geofabrik Missouri extract: {osm:%Y-%m-%d %H:%M} UTC (PBF header replication timestamp).'
        if osm else '- OpenStreetMap extract date: not found in the PBF header.',
        f'- USGS 3DEP 10 m DEM (resampled by the service from 1 m lidar) retrieved {DEM_PULLED}.',
        f'- USGS National Hydrography Dataset (NHD) downloaded {NHD_PULLED}.',
        f'- Overture Maps Foundation buildings, release {OVERTURE_RELEASE} (ODbL).',
        f'- US Census Bureau TIGER/Line {TIGER_YEAR} county boundaries.',
        '',
        '## Per page',
        '',
        '| Map | Page | Sub | Title | Location | Section | Scale | Zone | Yard in zone | Voltage | Operator | '
        'Road access | Nearest dry road | Nearest levee | Ground | Profile ft (A-A\') | Y range ft | VE | '
        'High ground | Climbs |',
        '|--:|--:|--:|---|---|---|--:|---|---|---|---|---|---|---|---|---|---|--:|---|---|',
    ]
    for p in pages:
        lines.append(
            f'| {p["map_no"]} | {p["page_no"]} | {p["sub_id"]} | {p["title"]} | {p["subtitle"]} | '
            f'{p["section"]} | 1:{p["map_scale"]:,} | {p["fact_zone"]} | {p["fact_share"]} | '
            f'{p["fact_voltage"]} | {p["fact_operator"]} | {p["fact_access"]} | {p["fact_dry_road"]} | '
            f'{p["fact_levee"]} | {p["fact_ground"]} | {fmt(p["length_ft"])} (S at {fmt(p["sub_dist_ft"])}) | '
            f'{fmt(p["y_min_ft"])}-{fmt(p["y_max_ft"])} | {fmt(p["ve"])} | '
            f'{"yes" if p["reaches_high_ground"] else "no"} | {"yes" if p["climbs"] else "no"} |')
    flagged = [p for p in pages if not p['reaches_high_ground'] or not p['climbs']]
    lines += ['', '## Review flags (profile does not reach or climb onto dry ground)', '']
    if flagged:
        lines += [f'- Map {p["map_no"]} ({p["title"]}, {p["location_label"]}): distance to the dry edge '
                  f'{fmt(p["edge_dist_m"])} m; A\' is {height_text(p["z_end_ft"] - p["ground_ft"])} the yard'
                  f'{suggestion_text(p["sub_id"])}.'
                  + (f' Review: {p["override_reason"]}' if p['override_reason'] else '')
                  for p in flagged]
        lines += ['', 'Wide, flat valleys (Missouri bottoms, Chesterfield, Earth City) are expected to show '
                  'up here. An override in `scripts/qgis/atlas_overrides.csv` changes a line.']
    else:
        lines.append('- None.')
    reviewed = [p for p in pages if p['override_reason']]
    lines += ['', '## Profile overrides and review notes (`scripts/qgis/atlas_overrides.csv`)', '']
    lines += ([f'- Map {p["map_no"]} (sub_id {p["sub_id"]}, '
               f'{"line changed" if p["has_override"] else "line kept"}): {p["override_reason"]}'
               for p in reviewed] or ['- None.'])
    FACTS_MD.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    log(f'wrote {FACTS_MD.relative_to(REPO)}')


def prepare():
    """Run steps 1-4; exit with an error if a build check fails. Returns the study-wide facts."""
    with connect() as conn:
        sync_overrides(conn)
        conn.execute(SQL_FILE.read_text(encoding='utf-8'))
        log(f'ran {SQL_FILE.name}')
        missing, extent = sample_dem(conn)
        facts = summary_facts(conn)
        fails = check(facts, missing, extent, conn)
        write_facts(conn, facts, fails, extent)
    if fails:
        sys.exit('Atlas build checks failed: ' + '; '.join(fails))
    log('build checks pass')
    return facts


if __name__ == '__main__':
    prepare()
