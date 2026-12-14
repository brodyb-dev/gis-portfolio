"""11 - Power lines, substations and power plants from OpenStreetMap (for the Utilities page).

Reads the cached Missouri extract from 02_osm with GDAL's OSM driver, like 10_context.py (no
osm2pgsql run). GDAL's default osmconf.ini treats a closed power=substation way as a line, not
a polygon, so most substation yards would be lost; etl/osm_power.ini fixes that and keeps the
power tags as columns.

  raw.osm_power_lines   power=line / minor_line / cable ways
  raw.osm_power_polys   power=substation / plant areas (closed ways and multipolygons)
  raw.osm_power_points  power=substation / plant nodes

  core.power_lines      one row per LineString piece, clipped to the study boundary. Busbars
                        and bays (line=busbar / line=bay) are wiring inside a substation yard,
                        not lines across the city, so they are left out, as are lines tagged
                        disused=yes (about 0.4 mi of short 138 kV spans near substations).
  core.substations      yards (MultiPolygon) and the few substations mapped only as a node
                        (geom NULL, pt only). Kept whole, assigned by an interior point like
                        core.buildings.
  core.power_plants     context only (not used in an analysis); keeps disused / end_date so
                        retired plants such as the Meramec Energy Center are labeled retired.

Voltage: OSM `voltage` is in volts and can list several circuits ("138000;34500"). Some mappers
write kV ("138 kV") or use commas, so both are read too. kv_max is the highest value in kV
(zeros and text are ignored); the original string is kept.
Run 08_analyses (07_grid_flood.sql) and 09_web_roles afterwards.
"""
from common import REPO, RAW_DIR, SRID, connect, ensure_schemas, log, main_guard, ogr_to_pg, sql, study_bbox_4326

PBF = RAW_DIR / "missouri-latest.osm.pbf"
OSM_CONFIG = REPO / "etl" / "osm_power.ini"
COLUMNS = "osm_id,name,power,voltage,operator,ref,substation,line,location,cables,circuits,disused,end_date"

# Highest voltage in a list split on ';' or ',', in kV. NULL if nothing readable is tagged.
# Each value is volts ("138000") or kV with a unit ("138 kV", "13.8kV"). m[1] is the number,
# m[2] is "kv" when the unit is there. Values that don't match (text, typos) are skipped;
# etl/qc_report.py lists them in docs/data-qc.md.
KV_MAX = """(SELECT round(max(CASE WHEN m[2] IS NULL THEN m[1]::numeric / 1000
                                  ELSE m[1]::numeric END), 2)
            FROM unnest(regexp_split_to_array({col}, '[;,]')) v,
                 regexp_match(trim(v), '^([0-9]+(?:\\.[0-9]+)?)\\s*(kv)?$', 'i') m
            WHERE m IS NOT NULL AND m[1]::numeric > 0)"""


def load_raw(conn) -> None:
    """Load the power features in a box around the study area into raw.osm_power_*."""
    xmin, ymin, xmax, ymax = study_bbox_4326(conn, buffer_m=1000)
    opts = ["-spat", str(xmin), str(ymin), str(xmax), str(ymax), "-spat_srs", "EPSG:4326",
            "-t_srs", f"EPSG:{SRID}", "-oo", f"CONFIG_FILE={OSM_CONFIG}",
            "--config", "OSM_USE_CUSTOM_INDEXING", "NO"]
    ogr_to_pg(str(PBF), "osm_power_lines", *opts, "-select", COLUMNS,
              "-where", "power IN ('line', 'minor_line', 'cable')", layer="lines")
    # Areas carry osm_id for relations and osm_way_id for closed ways.
    ogr_to_pg(str(PBF), "osm_power_polys", *opts, "-select", "osm_way_id," + COLUMNS,
              "-where", "power IN ('substation', 'plant')", layer="multipolygons")
    ogr_to_pg(str(PBF), "osm_power_points", *opts, "-select", COLUMNS,
              "-where", "power IN ('substation', 'plant')", layer="points")


def build_lines(conn) -> None:
    sql(conn, f"""
        DROP TABLE IF EXISTS core.power_lines CASCADE;
        CREATE TABLE core.power_lines AS
        WITH src AS (
            SELECT osm_id::bigint AS osm_id, power, voltage, {KV_MAX.format(col='voltage')} AS kv_max,
                   circuits, operator, name, ref, location, geom
            FROM raw.osm_power_lines
            WHERE COALESCE(line, '') NOT IN ('busbar', 'bay') AND COALESCE(disused, '') <> 'yes'
        ),
        clipped AS (
            SELECT s.*, (ST_Dump(ST_CollectionExtract(ST_Intersection(s.geom, b.geom), 2))).geom AS piece
            FROM src s JOIN core.study_boundary b ON ST_Intersects(s.geom, b.geom)
        )
        SELECT osm_id, power, voltage, kv_max,
               CASE WHEN kv_max >= 100 THEN 'transmission'
                    WHEN kv_max >= 30 THEN 'subtransmission'
                    WHEN kv_max > 0 THEN 'distribution'
                    WHEN power = 'line' THEN 'line_unknown'
                    ELSE 'minor_unknown' END AS voltage_class,
               circuits, operator, name, ref, location,
               piece::geometry(LineString, {SRID}) AS geom
        FROM clipped WHERE ST_Length(piece) > 0;
        ALTER TABLE core.power_lines ADD COLUMN line_id bigserial PRIMARY KEY;
        CREATE INDEX ON core.power_lines USING gist (geom);
        ANALYZE core.power_lines;
    """)


def build_substations(conn) -> None:
    """Yards from the polygons, plus nodes that aren't already inside a mapped yard."""
    sql(conn, f"""
        DROP TABLE IF EXISTS core.substations CASCADE;
        CREATE TABLE core.substations AS
        WITH yards AS (
            SELECT COALESCE(p.osm_way_id, p.osm_id)::bigint AS osm_id,
                   CASE WHEN p.osm_way_id IS NOT NULL THEN 'way' ELSE 'relation' END AS osm_type,
                   p.name, p.operator, p.voltage, p.substation AS substation_type,
                   ST_Multi(ST_CollectionExtract(ST_MakeValid(p.geom), 3)) AS geom
            FROM raw.osm_power_polys p WHERE p.power = 'substation'
        ),
        nodes AS (
            SELECT n.osm_id::bigint, 'node' AS osm_type, n.name, n.operator, n.voltage,
                   n.substation AS substation_type, NULL::geometry AS geom,
                   ST_GeometryN(n.geom, 1) AS pt
            FROM raw.osm_power_points n
            WHERE n.power = 'substation'
              AND NOT EXISTS (SELECT 1 FROM yards y WHERE ST_Intersects(y.geom, n.geom))
        ),
        all_subs AS (
            SELECT y.*, ST_PointOnSurface(y.geom) AS pt FROM yards y
            UNION ALL SELECT * FROM nodes
        )
        SELECT s.osm_id, s.osm_type, s.name, s.operator, s.voltage,
               {KV_MAX.format(col='s.voltage')} AS kv_max, s.substation_type,
               round(ST_Area(s.geom)::numeric) AS area_m2,
               s.geom::geometry(MultiPolygon, {SRID}) AS geom,
               s.pt::geometry(Point, {SRID}) AS pt
        FROM all_subs s JOIN core.study_boundary b ON ST_Intersects(s.pt, b.geom);
        ALTER TABLE core.substations ADD COLUMN sub_id serial PRIMARY KEY;
        CREATE INDEX ON core.substations USING gist (geom);
        CREATE INDEX ON core.substations USING gist (pt);
        ANALYZE core.substations;
    """)


def build_plants(conn) -> None:
    """Power plants for context. status is 'retired' when OSM marks them disused or ended."""
    sql(conn, f"""
        DROP TABLE IF EXISTS core.power_plants CASCADE;
        CREATE TABLE core.power_plants AS
        WITH src AS (
            SELECT COALESCE(osm_way_id, osm_id)::bigint AS osm_id, name, operator, disused,
                   end_date, ST_PointOnSurface(ST_MakeValid(geom)) AS pt,
                   round(ST_Area(geom)::numeric) AS area_m2
            FROM raw.osm_power_polys WHERE power = 'plant'
            UNION ALL
            SELECT osm_id::bigint, name, operator, disused, end_date, ST_GeometryN(geom, 1), NULL
            FROM raw.osm_power_points WHERE power = 'plant'
        )
        SELECT s.osm_id, s.name, s.operator, s.disused, s.end_date, s.area_m2,
               CASE WHEN s.disused = 'yes' OR s.end_date IS NOT NULL THEN 'retired'
                    ELSE 'operating' END AS status,
               s.pt::geometry(Point, {SRID}) AS geom
        FROM src s JOIN core.study_boundary b ON ST_Intersects(s.pt, b.geom);
        ALTER TABLE core.power_plants ADD COLUMN id serial PRIMARY KEY;
        CREATE INDEX ON core.power_plants USING gist (geom);
    """)


def report(conn) -> None:
    """Log the counts the Methods page and QC report quote, and fail on an empty table."""
    for t in ("core.power_lines", "core.substations", "core.power_plants"):
        n = sql(conn, f"SELECT count(*) FROM {t}")[0][0]
        log(f"{t}: {n} rows")
        if n == 0:
            raise SystemExit(f"{t} is empty; check the PBF and etl/osm_power.ini")
    for cls, ways, mi in sql(conn, """
            SELECT voltage_class, count(DISTINCT osm_id), round((sum(ST_Length(geom)) / 1609.344)::numeric, 1)
            FROM core.power_lines GROUP BY 1 ORDER BY 1"""):
        log(f"  {cls}: {ways} ways, {mi} mi")
    log("substations by OSM type: " + ", ".join(f"{t} {n}" for t, n in sql(
        conn, "SELECT osm_type, count(*) FROM core.substations GROUP BY 1 ORDER BY 1")))
    log("plants: " + ", ".join(f"{n or '(unnamed)'} [{s}]" for n, s in sql(
        conn, "SELECT name, status FROM core.power_plants ORDER BY name")))


def main() -> None:
    conn = connect()
    ensure_schemas(conn)
    if not PBF.exists():
        raise SystemExit(f"{PBF} is missing; run 02_osm first")
    load_raw(conn)
    build_lines(conn)
    build_substations(conn)
    build_plants(conn)
    report(conn)


if __name__ == "__main__":
    main_guard(main)
