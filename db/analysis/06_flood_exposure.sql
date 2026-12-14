-- 06 - Flood exposure of buildings, roads and transit (analysis 5).
--
-- FEMA's 100-yr (1% annual chance) and 500-yr (0.2%) zones don't overlap, so "500-yr exposure"
-- means 100-yr + 500-yr together (see analysis.flood_summary). `levee` is Zone X behind a
-- levee, reported separately. Within 100-yr, FEMA Regulatory Floodway polygons (high-velocity
-- conveyance channel) are flagged via `is_floodway` and ranked ahead of 100-yr fringe so
-- features straddling the floodway boundary assign deterministically.
--   Buildings  a footprint touching a zone counts as exposed. A building touching more than
--              one class takes the highest-risk one.
--   Roads      street edges cut to the zones, in exclusive classes (higher-risk wins, slivers
--              under 0.5 m dropped so shared/subdivided zone boundaries never double-count).
--              "Streets" match analysis 4: drivable edges except highway=service (driveways,
--              parking aisles, alleys). Bridges are left out (elevated over the floodplain);
--              tunnels are kept because St. Louis flood-zone tunnels are depressed underpasses.
--   Transit    stops inside a zone, and route miles inside a zone (deduplicated across classes).

DROP TABLE IF EXISTS analysis.flood_pieces CASCADE;
CREATE TABLE analysis.flood_pieces AS
SELECT flood_class, fld_zone, zone_subty,
       COALESCE(zone_subty ILIKE '%FLOODWAY%', false) AS is_floodway,
       CASE WHEN flood_class = '100-yr' AND COALESCE(zone_subty ILIKE '%FLOODWAY%', false) THEN 1
            WHEN flood_class = '100-yr' THEN 2
            WHEN flood_class = '500-yr' THEN 3
            ELSE 4 END AS risk_rank,
       ST_Subdivide(geom, 255)::geometry(Polygon, 26915) AS geom
FROM core.flood_zones;
CREATE INDEX ON analysis.flood_pieces USING gist (geom);
CREATE INDEX ON analysis.flood_pieces (flood_class, is_floodway);
ANALYZE analysis.flood_pieces;

DROP TABLE IF EXISTS analysis.flood_buildings CASCADE;
CREATE TABLE analysis.flood_buildings AS
SELECT DISTINCT ON (b.id) b.id AS building_id, p.flood_class, p.is_floodway,
       COALESCE(b.bldg_class, b.subtype) AS bldg_class,
       b.height_m, b.area_m2, b.geom
FROM core.buildings b
JOIN analysis.flood_pieces p ON ST_Intersects(b.geom, p.geom)
ORDER BY b.id, p.risk_rank;
ALTER TABLE analysis.flood_buildings ADD PRIMARY KEY (building_id);
CREATE INDEX ON analysis.flood_buildings USING gist (geom);

-- Street segments inside each zone, deduplicated across subdivided/overlapping polygons with
-- higher-risk class winning (matching 07_grid_flood.sql) and < 0.5 m grazing slivers dropped.
DROP TABLE IF EXISTS analysis.flood_roads CASCADE;
CREATE TABLE analysis.flood_roads AS
WITH cut AS (
    SELECT e.id AS edge_id, p.flood_class,
           CASE p.flood_class WHEN '100-yr' THEN 1 WHEN '500-yr' THEN 2 ELSE 3 END AS class_rank,
           bool_or(p.is_floodway) AS is_floodway,
           ST_UnaryUnion(ST_Collect(ST_CollectionExtract(ST_Intersection(e.geom, p.geom), 2))) AS geom
    FROM net.edges e
    JOIN analysis.flood_pieces p ON ST_Intersects(e.geom, p.geom)
    WHERE e.drivable AND e.highway <> 'service' AND NOT e.bridge
    GROUP BY e.id, p.flood_class
),
excl AS (
    SELECT c.edge_id, c.flood_class, c.is_floodway,
           ST_Difference(c.geom, COALESCE(
               (SELECT ST_Union(h.geom) FROM cut h
                WHERE h.edge_id = c.edge_id AND h.class_rank < c.class_rank),
               'SRID=26915;LINESTRING EMPTY'::geometry)) AS geom
    FROM cut c
),
pieces AS (
    SELECT edge_id, flood_class, is_floodway,
           (ST_Dump(ST_LineMerge(ST_CollectionExtract(geom, 2)))).geom AS geom
    FROM excl
)
SELECT e.id AS edge_id, e.road_class, e.name, p.flood_class, p.is_floodway,
       ST_Length(p.geom) AS length_m, p.geom::geometry(LineString, 26915) AS geom
FROM pieces p JOIN net.edges e ON e.id = p.edge_id
WHERE ST_Length(p.geom) > 0.5;
CREATE INDEX ON analysis.flood_roads USING gist (geom);

DROP TABLE IF EXISTS analysis.flood_stops CASCADE;
CREATE TABLE analysis.flood_stops AS
SELECT DISTINCT ON (s.stop_id) s.stop_id, s.stop_name, s.is_rail, s.routes,
       s.weekday_departures, p.flood_class, p.is_floodway, s.geom
FROM core.transit_stops s
JOIN analysis.flood_pieces p ON ST_Intersects(s.geom, p.geom)
ORDER BY s.stop_id, p.risk_rank;
CREATE INDEX ON analysis.flood_stops USING gist (geom);

DROP TABLE IF EXISTS analysis.flood_routes CASCADE;
CREATE TABLE analysis.flood_routes AS
WITH cut AS (
    SELECT r.route_id, r.route_short_name, r.mode, p.flood_class,
           CASE p.flood_class WHEN '100-yr' THEN 1 WHEN '500-yr' THEN 2 ELSE 3 END AS class_rank,
           ST_UnaryUnion(ST_Collect(ST_CollectionExtract(ST_Intersection(r.geom, p.geom), 2))) AS geom
    FROM core.transit_routes r
    JOIN analysis.flood_pieces p ON ST_Intersects(r.geom, p.geom)
    GROUP BY r.route_id, r.route_short_name, r.mode, p.flood_class
),
excl AS (
    SELECT c.route_id, c.route_short_name, c.mode, c.flood_class,
           ST_Difference(c.geom, COALESCE(
               (SELECT ST_Union(h.geom) FROM cut h
                WHERE h.route_id = c.route_id AND h.class_rank < c.class_rank),
               'SRID=26915;LINESTRING EMPTY'::geometry)) AS geom
    FROM cut c
)
SELECT route_id, route_short_name, mode, flood_class,
       ST_Length(ST_CollectionExtract(geom, 2)) AS length_m
FROM excl
WHERE ST_Length(ST_CollectionExtract(geom, 2)) > 0.5;

-- Summary for the site and acceptance criterion 7. Classes are cumulative where that's the
-- usual reading: "500-yr" includes the 100-yr zone.
DROP VIEW IF EXISTS analysis.flood_summary;
CREATE VIEW analysis.flood_summary AS
WITH z(label, classes, sort) AS (VALUES
    ('100-yr', ARRAY['100-yr'], 1),
    ('500-yr (includes 100-yr)', ARRAY['100-yr', '500-yr'], 2),
    ('Behind levee', ARRAY['levee'], 3))
SELECT z.label,
       (SELECT count(*) FROM analysis.flood_buildings b WHERE b.flood_class = ANY (z.classes))
           AS buildings,
       (SELECT sum(length_m) / 1609.344 FROM analysis.flood_roads r
        WHERE r.flood_class = ANY (z.classes)) AS road_miles,
       (SELECT count(*) FROM analysis.flood_stops s WHERE s.flood_class = ANY (z.classes))
           AS transit_stops,
       (SELECT count(DISTINCT route_short_name) FROM analysis.flood_routes r
        WHERE r.flood_class = ANY (z.classes)) AS transit_routes,
       (SELECT sum(length_m) / 1609.344 FROM analysis.flood_routes r
        WHERE r.flood_class = ANY (z.classes)) AS route_miles,
       z.sort
FROM z ORDER BY z.sort;
