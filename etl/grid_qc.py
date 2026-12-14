"""Power grid topology and completeness QC (qc.grid_findings). Writes docs/grid-qc.md.

Mirrors etl/network_qc.py for the OpenStreetMap power network (core.power_lines and
core.substations), separating true topology anomalies from OSM attribution/completeness gaps:

  Topology anomalies (finding_type, category = 'topology'):
    * dangle            Transmission/subtransmission endpoint not touching another power line
                        (within 2 m), not at a substation yard (35 m) or power plant (100 m),
                        and not clipped at the study boundary (15 m).
    * voltage_mismatch  Two voltage-tagged power lines meet outside a substation yard or plant
                        and share zero common parsed voltages (valid multi-circuit underbuild
                        taps like 138;34.5 kV -> 34.5 kV are NOT flagged).

  OSM completeness gaps (category = 'completeness'):
    * unmapped_feed     Substation yard with no mapped OSM power line within 35 m (usually
                        unmapped distribution or underground 34.5 kV feeders in OSM, not a
                        physical grid defect).

All findings are consolidated into one typed point table `qc.grid_findings` in EPSG:26915 so
pg_tileserv serves one clean layer for the Utilities Grid QC view.
"""
import sys
import time

from common import REPO, SRID, connect, log, sql

SUB_TOL_M = 35.0
PLANT_TOL_M = 100.0
BOUNDARY_TOL_M = 15.0
TOUCH_TOL_M = 2.0

BUILD_SQL = f"""
CREATE SCHEMA IF NOT EXISTS qc;

DROP TABLE IF EXISTS qc.grid_boundary_lines;
CREATE TABLE qc.grid_boundary_lines AS
SELECT ST_Subdivide(ST_Boundary(geom), 64)::geometry(LineString, {SRID}) AS geom
FROM core.study_boundary;
CREATE INDEX ON qc.grid_boundary_lines USING gist (geom);

DROP TABLE IF EXISTS qc.grid_findings CASCADE;
CREATE TABLE qc.grid_findings AS
WITH line_volts AS (
    SELECT l.line_id, l.osm_id, l.power, l.voltage_class, l.voltage, l.kv_max, l.name, l.geom,
           ARRAY(
               SELECT DISTINCT round(
                   CASE WHEN m[2] IS NULL THEN m[1]::numeric / 1000 ELSE m[1]::numeric END, 2)
               FROM unnest(regexp_split_to_array(COALESCE(l.voltage, ''), '[;,]')) v,
                    regexp_match(trim(v), '^([0-9]+(?:\\.[0-9]+)?)\\s*(kv)?$', 'i') m
               WHERE m IS NOT NULL AND m[1]::numeric > 0
           ) AS volts
    FROM core.power_lines l
),
sub_shapes AS (
    SELECT sub_id, osm_id, osm_type, name, operator, substation_type, voltage,
           COALESCE(geom, pt) AS shape, pt
    FROM core.substations
),
-- 1. Dangling transmission / subtransmission ends.
endpoints AS (
    SELECT line_id, osm_id, voltage_class, voltage, kv_max, name, ST_StartPoint(geom) AS pt
    FROM line_volts WHERE voltage_class IN ('transmission', 'subtransmission')
    UNION ALL
    SELECT line_id, osm_id, voltage_class, voltage, kv_max, name, ST_EndPoint(geom) AS pt
    FROM line_volts WHERE voltage_class IN ('transmission', 'subtransmission')
),
dangles AS (
    SELECT 'dangle'::text AS finding_type,
           'topology'::text AS category,
           COALESCE(trim(trailing '.' from trim(trailing '0' from e.kv_max::text)) || ' kV ', '')
               || e.voltage_class || ' dangling end' AS title,
           COALESCE(e.name, 'Unnamed line') || ' · endpoint does not meet another line, substation yard, or boundary' AS detail,
           'way'::text AS osm_type,
           e.osm_id,
           e.pt::geometry(Point, {SRID}) AS geom
    FROM endpoints e
    WHERE NOT EXISTS (
              SELECT 1 FROM line_volts o
              WHERE o.line_id <> e.line_id AND ST_DWithin(e.pt, o.geom, {TOUCH_TOL_M}))
      AND NOT EXISTS (
              SELECT 1 FROM sub_shapes s WHERE ST_DWithin(e.pt, s.shape, {SUB_TOL_M}))
      AND NOT EXISTS (
              SELECT 1 FROM core.power_plants p WHERE ST_DWithin(e.pt, p.geom, {PLANT_TOL_M}))
      AND NOT EXISTS (
              SELECT 1 FROM qc.grid_boundary_lines b WHERE ST_DWithin(e.pt, b.geom, {BOUNDARY_TOL_M}))
),
-- 2. Voltage-step mismatches: two voltage-tagged lines meet outside a substation/plant with
--    zero shared voltages (underbuild taps like 138;34.5 -> 34.5 share 34.5 and pass).
v_mismatches AS (
    SELECT DISTINCT ON (LEAST(a.line_id, b.line_id), GREATEST(a.line_id, b.line_id))
           'voltage_mismatch'::text AS finding_type,
           'topology'::text AS category,
           'Voltage mismatch outside substation' AS title,
           (SELECT string_agg(trim(trailing '.' from trim(trailing '0' from v::text)), '/') FROM unnest(a.volts) v)
               || ' kV meets ' ||
           (SELECT string_agg(trim(trailing '.' from trim(trailing '0' from v::text)), '/') FROM unnest(b.volts) v)
               || ' kV (missing substation, switch, or underbuild tag)' AS detail,
           'way'::text AS osm_type,
           a.osm_id,
           ST_GeometryN(ST_CollectionExtract(ST_Intersection(a.geom, b.geom), 1), 1)
               ::geometry(Point, {SRID}) AS geom
    FROM line_volts a
    JOIN line_volts b ON a.line_id < b.line_id AND a.geom && b.geom
                     AND ST_Touches(a.geom, b.geom)
    WHERE cardinality(a.volts) > 0 AND cardinality(b.volts) > 0
      AND NOT (a.volts && b.volts)
      AND NOT EXISTS (
              SELECT 1 FROM sub_shapes s
              WHERE ST_DWithin(ST_Intersection(a.geom, b.geom), s.shape, {SUB_TOL_M}))
      AND NOT EXISTS (
              SELECT 1 FROM core.power_plants p
              WHERE ST_DWithin(ST_Intersection(a.geom, b.geom), p.geom, {PLANT_TOL_M}))
),
-- 3. Substations with no mapped OSM power lines within 35 m of the yard (OSM completeness gap).
unmapped_subs AS (
    SELECT 'unmapped_feed'::text AS finding_type,
           'completeness'::text AS category,
           COALESCE(s.name, 'Unnamed substation') || ' (no mapped OSM lines)' AS title,
           COALESCE(s.operator || ' · ', '') || COALESCE(s.substation_type, 'substation')
               || ' · no OSM power line within 35 m (likely unmapped distribution or underground feed)' AS detail,
           s.osm_type,
           s.osm_id,
           s.pt::geometry(Point, {SRID}) AS geom
    FROM sub_shapes s
    WHERE NOT EXISTS (
        SELECT 1 FROM line_volts l WHERE ST_DWithin(s.shape, l.geom, {SUB_TOL_M}))
)
SELECT row_number() OVER (ORDER BY finding_type, osm_id)::int AS id,
       finding_type, category, title, detail, osm_type, osm_id, geom
FROM (
    SELECT * FROM dangles
    UNION ALL
    SELECT * FROM v_mismatches WHERE geom IS NOT NULL
    UNION ALL
    SELECT * FROM unmapped_subs
) all_f;
ALTER TABLE qc.grid_findings ADD PRIMARY KEY (id);
CREATE INDEX ON qc.grid_findings USING gist (geom);
CREATE INDEX ON qc.grid_findings (finding_type);
ANALYZE qc.grid_findings;
"""


def one(conn, q, params=None):
    return sql(conn, q, params)[0]


def table(header, rows, right=None):
    rows = [tuple(r) for r in rows]
    right = right or [False] * len(header)
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join("--:" if r else "---" for r in right) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def main() -> int:
    conn = connect()
    t = time.time()
    log("building power grid QC findings")
    sql(conn, BUILD_SQL)
    log(f"qc.grid_findings built in {time.time() - t:.1f}s")

    counts = dict(sql(conn, "SELECT finding_type, count(*) FROM qc.grid_findings GROUP BY 1"))
    dangles = counts.get("dangle", 0)
    mismatches = counts.get("voltage_mismatch", 0)
    unmapped = counts.get("unmapped_feed", 0)
    total = dangles + mismatches + unmapped
    tx_dangles, subtx_dangles = one(conn, """
        SELECT count(*) FILTER (WHERE finding_type = 'dangle' AND title LIKE '%transmission%'
                                AND title NOT LIKE '%subtransmission%'),
               count(*) FILTER (WHERE finding_type = 'dangle' AND title LIKE '%subtransmission%')
        FROM qc.grid_findings""")

    n_subs, n_tx_subs, tx_unmapped = one(conn, """
        SELECT count(*),
               count(*) FILTER (WHERE substation_type = 'transmission'),
               count(*) FILTER (WHERE substation_type = 'transmission'
                                AND osm_id IN (SELECT osm_id FROM qc.grid_findings
                                               WHERE finding_type = 'unmapped_feed'))
        FROM core.substations""")
    tagged_meets_untagged, = one(conn, """
        SELECT count(*) FROM core.power_lines a
        JOIN core.power_lines b ON a.line_id < b.line_id AND a.geom && b.geom
                               AND ST_Touches(a.geom, b.geom)
        WHERE (a.kv_max IS NULL) <> (b.kv_max IS NULL)""")

    samples = sql(conn, """
        (SELECT finding_type, title, detail, lat, lon FROM (
            SELECT DISTINCT ON (lat, lon, detail) finding_type, title, detail,
                   round(ST_Y(ST_Transform(geom, 4326))::numeric, 4) AS lat,
                   round(ST_X(ST_Transform(geom, 4326))::numeric, 4) AS lon, id
            FROM qc.grid_findings WHERE finding_type = 'dangle'
            ORDER BY lat, lon, detail, id
        ) d ORDER BY id LIMIT 8)
        UNION ALL
        (SELECT finding_type, title, detail, lat, lon FROM (
            SELECT DISTINCT ON (lat, lon, detail) finding_type, title, detail,
                   round(ST_Y(ST_Transform(geom, 4326))::numeric, 4) AS lat,
                   round(ST_X(ST_Transform(geom, 4326))::numeric, 4) AS lon, id
            FROM qc.grid_findings WHERE finding_type = 'voltage_mismatch'
            ORDER BY lat, lon, detail, id
        ) m ORDER BY id LIMIT 8)""")

    L = [
        "# Power Grid QC", "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `etl/grid_qc.py` for the OSM power network "
        "(`core.power_lines`, `core.substations`). Findings are saved in `qc.grid_findings` so they "
        "can be inspected on the Power Grid page under **Grid QC**.", "",
        "## Summary", "",
        *table(["Finding", "Category", "Count", "What it means"], [
            ("Dangling 138/345 kV transmission end", "Topology", tx_dangles,
             "Transmission endpoint >2 m from another line, >35 m from any substation yard, >100 m from a plant, and >15 m inside the study boundary"),
            ("Dangling 34.5 kV subtransmission end", "Topology", subtx_dangles,
             "Subtransmission endpoint meeting the same criteria (often where overhead 34.5 kV dips underground or OSM mapping stops)"),
            ("Voltage mismatch outside substation", "Topology", mismatches,
             "Two voltage-tagged lines meet outside a substation/plant with zero common parsed voltages (multi-circuit underbuild taps pass)"),
            ("Substation with no mapped OSM lines", "OSM completeness", unmapped,
             f"Substation yard with no OSM power line within 35 m ({tx_unmapped} of {n_tx_subs} tagged transmission substations; rest are mostly unmapped distribution/underground feeds)"),
            ("Tagged line meets untagged line (report only)", "OSM attribution", tagged_meets_untagged,
             "Touching line pairs where one carries a voltage tag and the other does not"),
        ], [False, False, True, False]),
        "",
        f"{total} findings in total: {subtx_dangles} dangling 34.5 kV ends, {mismatches} voltage "
        f"mismatches, and {unmapped} substations with no mapped line nearby. "
        + ("No 138/345 kV line dangles." if tx_dangles == 0 else f"{tx_dangles} 138/345 kV line ends dangle."),
        "",
    ]
    if samples:
        L += ["## Sample topology anomalies for editor review (up to 8 per type)", "",
              *table(["Type", "Finding", "Detail", "Lat", "Lon"], samples, [False, False, False, True, True]), ""]

    L += [
        "## Method notes",
        "- **Substation yard tolerance (35 m):** Measured from the full yard polygon (`COALESCE(geom, pt)`), "
        "not the centroid, because `etl/11_power.py` excludes internal yard `busbar` and `bay` wiring.",
        "- **Shared-circuit taps:** Voltage strings like `138000;34500` are parsed into a "
        "set of distinct kV values. A `138/34.5 kV` tower branching into a `34.5 kV` line shares `34.5` "
        "and isn't flagged as a voltage mismatch.",
        "- **What OSM misses:** OpenStreetMap captures nearly all high-voltage transmission (98.9% "
        "of HIFLD within 60 m) but leaves most underground and local distribution unmapped. Substations "
        "without mapped OSM lines are therefore labeled as OSM completeness gaps rather than physical grid defects.",
        "",
    ]

    out = REPO / "docs" / "grid-qc.md"
    out.write_text("\n".join(L), encoding="utf-8")
    log(f"wrote {out.relative_to(REPO)}; {dangles} dangles, {mismatches} voltage mismatches, {unmapped} unmapped feeds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
