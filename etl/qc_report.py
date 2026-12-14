"""Run the data QC checks in db/qc/ and write docs/data-qc.md.

Exits with status 1 if any core table fails (no rows, invalid/empty/null geometry, wrong
SRID, or features outside the study boundary), or if a required basemap water feature is missing.
"""
import sys
import time

from common import REPO, SRID, connect, log, sql

# Short notes for the report: (label, query returning one value).
FACTS = [
    ("Study area", "SELECT round((ST_Area(geom)/1e6)::numeric) || ' km2' FROM core.study_boundary"),
    ("Buildings with a height value",
     "SELECT round(100.0 * count(height_m) / count(*), 1) || '%' FROM core.buildings"),
    ("Buildings by source", "SELECT string_agg(source || ' ' || n, ', ' ORDER BY n DESC) "
                            "FROM (SELECT source, count(*) n FROM core.buildings GROUP BY 1) s"),
    ("Road network length (km, all classes)",
     "SELECT round((sum(ST_Length(geom))/1000)::numeric) FROM core.roads"),
    ("Walkable / drivable ways",
     "SELECT count(*) FILTER (WHERE walkable) || ' / ' || count(*) FILTER (WHERE drivable) "
     "FROM core.roads"),
    ("GTFS feed service dates",
     "SELECT min(start_date) || ' to ' || max(end_date) FROM raw.gtfs_calendar"),
    ("GTFS sample weekday (stop departures, route weekday_trips)",
     "SELECT to_char(min(day), 'YYYY-MM-DD (Dy)') FROM raw.gtfs_weekday_service"),
    ("Weekday trips per route (min / median / max)",
     "SELECT min(weekday_trips) || ' / ' || percentile_disc(0.5) WITHIN GROUP "
     "(ORDER BY weekday_trips) || ' / ' || max(weekday_trips) FROM core.transit_routes"),
    ("Transit stops with weekday service",
     "SELECT count(*) FILTER (WHERE weekday_departures > 0) || ' of ' || count(*) "
     "FROM core.transit_stops"),
    ("Flood zone area by class (km2)",
     "SELECT string_agg(flood_class || ' ' || a, ', ' ORDER BY flood_class) FROM "
     "(SELECT flood_class, round((sum(ST_Area(geom))/1e6)::numeric, 1) a "
     "FROM core.flood_zones GROUP BY 1) s"),
    # Share of *land*: the study area minus river channels (unioned first). The Flood page quotes these numbers.
    ("Flood zones as % of land, river channels excluded",
     "WITH land AS (SELECT ST_Difference(b.geom, coalesce((SELECT ST_Union(geom) "
     "FROM core.hydro_areas WHERE kind = 'river'), 'POLYGON EMPTY'::geometry)) g "
     "FROM core.study_boundary b), "
     "z AS (SELECT flood_class, ST_Union(geom) g FROM core.flood_zones GROUP BY 1 "
     "UNION ALL SELECT 'all zones', ST_Union(geom) FROM core.flood_zones) "
     "SELECT string_agg(z.flood_class || ' ' || round((100 * ST_Area(ST_Intersection(z.g, land.g)) "
     "/ ST_Area(land.g))::numeric, 1), ', ' ORDER BY z.flood_class) FROM z, land"),
    ("Mapped levees and floodwalls (segments / mi)",
     "SELECT count(*) || ' / ' || round((sum(length_m) / 1609.344)::numeric, 1) "
     "FROM core.flood_levees"),
    ("Combined-sewer basin (MoDNR, km2 / % of City)",
     "SELECT round((sum(ST_Area(c.geom)) / 1e6)::numeric, 1) || ' km2 / ' || "
     "round((100 * ST_Area(ST_Intersection(ST_Union(c.geom), "
     "(SELECT geom FROM core.counties WHERE geoid = '29510'))) / "
     "ST_Area((SELECT geom FROM core.counties WHERE geoid = '29510')))::numeric, 1) || '%' "
     "FROM core.cso_area c"),
    ("3DEP topographic drainage screening in CSO (primary / secondary mi)",
     "SELECT round((sum(length_m) FILTER (WHERE tier = 'primary') / 1609.344)::numeric, 1) "
     "|| ' / ' || round((sum(length_m) FILTER (WHERE tier = 'secondary') / 1609.344)::numeric, 1) "
     "FROM core.urban_drainage"),
    # OSM power features (etl/11_power.py). Busbars, bays and disused lines are already left out.
    ("Power line ways by class (ways / mi)",
     "SELECT string_agg(voltage_class || ' ' || n || ' / ' || mi, ', ' ORDER BY voltage_class) "
     "FROM (SELECT voltage_class, count(DISTINCT osm_id) n, "
     "round((sum(ST_Length(geom)) / 1609.344)::numeric, 1) mi FROM core.power_lines GROUP BY 1) s"),
    ("Substations: yards / node only",
     "SELECT count(geom) || ' / ' || count(*) FILTER (WHERE geom IS NULL) FROM core.substations"),
    ("Voltage tagged: substations, line ways",
     "SELECT (SELECT count(voltage) || ' of ' || count(*) FROM core.substations) || ', ' || "
     "(SELECT count(DISTINCT osm_id) FILTER (WHERE voltage IS NOT NULL) || ' of ' || "
     "count(DISTINCT osm_id) FROM core.power_lines)"),
    ("Operator tagged: substations, line ways",
     "SELECT (SELECT count(operator) || ' of ' || count(*) FROM core.substations) || ', ' || "
     "(SELECT count(DISTINCT osm_id) FILTER (WHERE operator IS NOT NULL) || ' of ' || "
     "count(DISTINCT osm_id) FROM core.power_lines)"),
    ("Power plants (retired)",
     "SELECT count(*) || ' (' || count(*) FILTER (WHERE status = 'retired') || ')' "
     "FROM core.power_plants"),
    # Voltage strings etl/11_power.py could not read (anything but volts, "kV" values and 0).
    ("Power voltage values that don't parse (value x rows)",
     "SELECT coalesce(string_agg(v || ' x' || n, ', ' ORDER BY v), 'none') FROM ("
     "SELECT trim(v) v, count(*) n FROM (SELECT voltage FROM raw.osm_power_lines "
     "UNION ALL SELECT voltage FROM raw.osm_power_polys "
     "UNION ALL SELECT voltage FROM raw.osm_power_points) r, "
     "unnest(regexp_split_to_array(r.voltage, '[;,]')) v "
     "WHERE trim(v) <> '' AND trim(v) !~* '^[0-9]+(\\.[0-9]+)?\\s*(kv)?$' GROUP BY 1) s"),
    ("Basemap water polygons by source (rows / ha)",
     "SELECT string_agg(source || ' ' || n || ' / ' || ha, ', ' ORDER BY source) FROM "
     "(SELECT source, count(*) n, round(sum(area_m2) / 1e4) ha FROM basemap.hydro_context "
     "GROUP BY 1) s"),
    ("OpenStreetMap water rows: ponds and lakes / all kinds",
     "SELECT count(*) FILTER (WHERE kind = 'lake/pond') || ' / ' || count(*) "
     "FROM basemap.hydro_context WHERE source = 'OpenStreetMap'"),
]

# Park lakes NHD doesn't map, so they must come from OSM: (lake name, park it sits in).
# A missing one means the OSM water load or its filters broke.
REQUIRED_OSM_LAKES = [
    ("Post-Dispatch Lake", "Forest Park"),
    ("Jefferson Lake", "Forest Park"),
    ("Emerson Grand Basin", "Forest Park"),
    ("Boathouse Lake", "Carondelet Park"),
]
OSM_LAKE_QUERY = """
    SELECT count(*) FROM basemap.hydro_context h JOIN basemap.parks p
      ON ST_Intersects(p.geom, ST_PointOnSurface(h.geom))
    WHERE h.source = 'OpenStreetMap' AND h.name = %s AND p.name = %s"""

# Other basemap water that must be drawn: (label, query returning a row count).
REQUIRED_WATER = [
    ("River des Peres open channel (NHD canal area 79319330)",
     "SELECT count(*) FROM basemap.hydro_context WHERE source_id = '79319330' AND kind = 'canal'"),
]


def required_water_checks(conn) -> list[tuple[str, int]]:
    """(label, rows found) for every lake and channel the basemap must show."""
    checks = [(f"{lake} ({park}, OSM)", sql(conn, OSM_LAKE_QUERY, (lake, park))[0][0])
              for lake, park in REQUIRED_OSM_LAKES]
    checks += [(label, sql(conn, q)[0][0]) for label, q in REQUIRED_WATER]
    return checks

# Geometry columns allowed to hold NULLs, and why. Every other column must have none.
ALLOW_NULL = {
    "core.substations.geom": "substations mapped only as an OSM node have no yard polygon "
                             "(they use the `pt` column)",
}

NOTES = """\
## Notes
- **Clipping.** Lines and polygons in `core` are cut at the study boundary. Buildings are the
  exception: they're kept whole and assigned by an interior point (`ST_PointOnSurface`), so a
  footprint on the county line is counted once and never split. The `basemap` reference layers
  are not part of this rule (see above).
- **Datum shift.** osm2pgsql (PROJ 9) had no NAD83 grid file, so OSM data was transformed with
  PROJ's fallback WGS84 to NAD83 operation, accurate to about 1 m. Other sources were
  transformed by GDAL/PostGIS. Differences are about 1 m, which is below the analyses' resolution.
- **FEMA geometry.** NFHL polygons were requested with ~1 m server-side generalization
  (`maxAllowableOffset` 0.00001 degrees) so the service would not time out on river polygons.
- **Flood classes.** FEMA's 100-yr and 500-yr zones don't overlap. "500-yr exposure" in the
  analyses means 100-yr + 500-yr. `levee` is Zone X behind a levee (accredited or not).
- **GTFS departures** (per stop) and `weekday_trips` (per route, both directions) count trips
  on one sample Wednesday (the first Wednesday at least 7 days into the feed), so overlapping
  service periods are not double-counted. Metro codes MetroLink as route_type 2; it's labeled
  `rail`.
- **NHD** came from the USGS staged HUC8 GeoPackages (the NHD map service was returning 504s).
  The load checks that the HUC8 outlines cover the whole study area and deduplicates border
  features (such as the Mississippi River) by `permanent_identifier`.
- **Urban flood context (`etl/12_flood_context.py`).** `core.flood_levees` comes from FEMA NFHL
  layer 23 (`S_Levee`), with contiguous segments merged by levee name. `core.cso_area` comes from
  Missouri DNR's `WASTE_CSO_AREAS` layer. `core.urban_drainage` is a non-regulatory topographic
  screening layer derived from USGS 3DEP bare-earth LiDAR (15 m grid) via Priority-Flood filling
  and D8 routing, clipped to the combined-sewer basin outside open water, mapped NHD creeks, and
  FEMA 100-year/levee zones. It reflects ground elevation only and doesn't model underground pipes
  or inlets.
- **Power** lines and substations are OSM features read with GDAL and `etl/osm_power.ini`,
  which makes closed `power=substation` / `power=plant` ways polygons (GDAL's default treats them
  as lines). Substation busbars and bays (`line=busbar|bay`) and `disused=yes` lines are left
  out. Substations are kept whole and assigned by an interior point, like buildings.
- **Basemap water** is NHD plus OSM `natural=water`. NHD doesn't map the St. Louis park lakes,
  so those come from OSM. OSM polygons more than 50% covered by NHD are skipped and the rest
  are trimmed where they overlap NHD. The report fails if any of the four park lakes listed
  above (Post-Dispatch, Jefferson and Emerson Grand Basin in Forest Park, Boathouse Lake in
  Carondelet Park) or the open River des Peres channel is missing.
- **Voltage** tags are read as volts ("138000") or kV ("138 kV", "13.8kV"), split on `;` or
  `,`. Zeros are ignored. Values that still don't parse are listed under Key facts.
"""


BASEMAP_NOTE = """\
The `basemap` schema holds reference layers built by `etl/10_context.py` for the maps only:
river and lake polygons, parks, place names, landmarks, and road and river labels. They are
cartographic context and are never used in an analysis. `basemap.hydro_context` extends about
15 km past the study boundary on purpose, so both banks of the Mississippi and Missouri are
drawn. These tables get the same row, geometry and SRID checks, but the boundary test isn't
applied. The Outside column is shown for information only."""


def check_tables(conn, view: str, enforce_boundary: bool) -> tuple[list[str], int, int]:
    """Run qc.check_table on every table in a qc.*_tables view.

    Returns the markdown table lines, the number of tables and the number that fail."""
    tables = sql(conn, f"SELECT tbl::text, geom_col, declared_srid, declared_type FROM {view}")
    lines = ["| Table | Rows | Geometry | SRID | Null | Empty | Invalid | Outside | Result |",
             "|---|--:|---|---|--:|--:|--:|--:|---|"]
    failures = 0
    for tbl, col, srid, gtype in tables:
        _, rows, null, empty, invalid, srids, _types, outside = sql(
            conn, "SELECT * FROM qc.check_table(%s::regclass, %s)", (tbl, col))[0]
        null_ok = null == 0 or f"{tbl}.{col}" in ALLOW_NULL
        ok = rows > 0 and null_ok and empty == invalid == 0 and srid == SRID and srids == str(SRID)
        if enforce_boundary:
            ok = ok and outside == 0
        failures += not ok
        label = tbl if col == "geom" else f"{tbl}.{col}"  # name the column when a table has two
        lines.append(f"| `{label}` | {rows:,} | {gtype} | {srids} | {null} | {empty} | {invalid} "
                     f"| {outside} | {'PASS' if ok else '**FAIL**'} |")
        log(f"{tbl}: {rows} rows, invalid {invalid}, outside {outside} -> {'PASS' if ok else 'FAIL'}")
    return lines, len(tables), failures


def main() -> int:
    conn = connect()
    sql(conn, (REPO / "db" / "qc" / "qc_functions.sql").read_text(encoding="utf-8"))

    core_lines, n_core, core_fail = check_tables(conn, "qc.core_tables", enforce_boundary=True)
    base_lines, n_base, base_fail = check_tables(conn, "qc.basemap_tables", enforce_boundary=False)
    failures = core_fail + base_fail

    lines = ["# Data QC", "",
             f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `etl/qc_report.py` "
             "(checks in `db/qc/qc_functions.sql`).", "",
             "## Core tables", "",
             f"Every `core` table must have rows, valid non-empty geometry in EPSG:{SRID}, and no "
             "features outside the study boundary (by interior point, 1 m tolerance).", ""]
    lines += core_lines
    lines += ["", f"**{n_core - core_fail} of {n_core} core tables pass.**", ""]
    lines += [f"NULL geometry allowed in `{c}`: {why}." for c, why in ALLOW_NULL.items()]
    lines += ["",
              "## Basemap tables (display only)", "", BASEMAP_NOTE, ""]
    lines += base_lines
    lines += ["", f"**{n_base - base_fail} of {n_base} basemap tables pass.**", "",
              "## Key facts", "", "| Check | Value |", "|---|---|"]
    for label, q in FACTS:
        lines.append(f"| {label} | {sql(conn, q)[0][0]} |")
    for label, n in required_water_checks(conn):
        failures += n == 0
        log(f"required water: {label} -> {n} row(s) {'PASS' if n else 'FAIL'}")
        lines.append(f"| Basemap water present: {label} | {'yes' if n else '**MISSING (FAIL)**'} |")
    lines += ["", NOTES]

    out = REPO / "docs" / "data-qc.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    log(f"wrote {out.relative_to(REPO)}; {failures} failing check(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
