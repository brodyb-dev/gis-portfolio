-- 07 - Grid flood exposure: power lines and substations in FEMA flood zones (Utilities page).
--
-- Reads core.power_lines and core.substations (etl/11_power.py) and analysis.flood_pieces
-- (06_flood_exposure.sql), so it must run after 06.
--   Lines        cut to the zones, in exclusive classes: 100-yr; 500-yr minus 100-yr; levee
--                minus both. Spans over open water (rivers, lakes) are left out first, the way
--                analysis 5 leaves out road bridges: a line crossing the Missouri on towers is
--                not sitting in the floodplain. Marshes count as land.
--   Substations  a yard counts if any part of it touches a zone; a yard touching more than one
--                class takes the highest-risk one (the same rule as buildings). share_in_zone and
--                pos_class (the zone at the yard's interior point) support the sensitivity
--                footnote. The few substations mapped only as a node use their point.
--   Nearby       buildings within 1/2 mile (804.672 m) of each yard. This describes the
--                neighborhood, not the customers a substation serves.

-- Each line's length over land (open-water spans removed for overhead lines only; underground
-- or underwater cables keep their full alignment). Used for the zone cuts and totals.
DROP TABLE IF EXISTS analysis.grid_lines_land CASCADE;
CREATE TABLE analysis.grid_lines_land AS
WITH water AS (
    SELECT geom FROM core.hydro_areas WHERE kind <> 'swamp/marsh'
)
SELECT l.line_id, l.power, l.location, l.circuits, l.voltage_class, l.kv_max,
       CASE WHEN l.power = 'cable' OR COALESCE(l.location, '') IN ('underground', 'underwater')
            THEN l.geom
            ELSE ST_CollectionExtract(ST_Difference(l.geom, COALESCE(
                (SELECT ST_Union(w.geom) FROM water w WHERE ST_Intersects(w.geom, l.geom)),
                'SRID=26915;POLYGON EMPTY'::geometry)), 2)
       END AS geom
FROM core.power_lines l;
DELETE FROM analysis.grid_lines_land WHERE ST_IsEmpty(geom);
ALTER TABLE analysis.grid_lines_land ADD PRIMARY KEY (line_id);
CREATE INDEX ON analysis.grid_lines_land USING gist (geom);
ANALYZE analysis.grid_lines_land;

-- Line pieces inside each zone, one class per stretch of line, plus exact Regulatory Floodway length.
DROP TABLE IF EXISTS analysis.grid_flood_lines CASCADE;
CREATE TABLE analysis.grid_flood_lines AS
WITH cut AS (  -- each line's part in each class, merged
    SELECT g.line_id, p.flood_class,
           CASE p.flood_class WHEN '100-yr' THEN 1 WHEN '500-yr' THEN 2 ELSE 3 END AS class_rank,
           ST_UnaryUnion(ST_Collect(ST_CollectionExtract(ST_Intersection(g.geom, p.geom), 2))) AS geom
    FROM analysis.grid_lines_land g
    JOIN analysis.flood_pieces p ON ST_Intersects(g.geom, p.geom)
    GROUP BY g.line_id, p.flood_class
),
excl AS (  -- remove what a higher-risk class already claimed
    SELECT c.line_id, c.flood_class,
           ST_Difference(c.geom, COALESCE(
               (SELECT ST_Union(h.geom) FROM cut h
                WHERE h.line_id = c.line_id AND h.class_rank < c.class_rank),
               'SRID=26915;LINESTRING EMPTY'::geometry)) AS geom
    FROM cut c
),
pieces AS (
    SELECT line_id, flood_class,
           (ST_Dump(ST_LineMerge(ST_CollectionExtract(geom, 2)))).geom AS geom
    FROM excl
),
measured AS (
    SELECT l.line_id, l.osm_id, l.power, l.location, l.circuits,
           l.voltage_class, l.kv_max, l.voltage, l.name, l.ref, l.operator,
           p.flood_class,
           ST_Length(p.geom) AS length_m,
           CASE WHEN p.flood_class = '100-yr' THEN COALESCE((
               SELECT ST_Length(ST_UnaryUnion(ST_Collect(
                   ST_CollectionExtract(ST_Intersection(p.geom, fp.geom), 2))))
               FROM analysis.flood_pieces fp
               WHERE fp.is_floodway AND ST_Intersects(p.geom, fp.geom)
           ), 0.0) ELSE 0.0 END AS floodway_m,
           p.geom::geometry(LineString, 26915) AS geom
    FROM pieces p JOIN core.power_lines l USING (line_id)
    WHERE ST_Length(p.geom) > 0.5  -- drop slivers under half a meter left where a line grazes a zone edge
)
SELECT line_id, osm_id, power, location, circuits, voltage_class, kv_max, voltage, name, ref,
       operator, flood_class, (floodway_m > 0.5) AS is_floodway, floodway_m, length_m, geom
FROM measured;
ALTER TABLE analysis.grid_flood_lines ADD COLUMN id bigserial PRIMARY KEY;
CREATE INDEX ON analysis.grid_flood_lines USING gist (geom);
ANALYZE analysis.grid_flood_lines;

-- Every substation as a point: zone (NULL outside every zone), Regulatory Floodway flag,
-- interior-point zone, share of the yard in its zone, buildings within 1/2 mile, and an in-DB
-- geographic context label (nearest place + nearest named road) so unnamed substations stay
-- legible without external scrapes.
DROP TABLE IF EXISTS analysis.substation_pts CASCADE;
CREATE TABLE analysis.substation_pts AS
WITH s AS (
    SELECT sub_id, osm_id, osm_type, name, operator, voltage, kv_max, substation_type, area_m2,
           COALESCE(geom, pt) AS shape, pt
    FROM core.substations
),
zone AS (  -- highest-risk class the yard touches (Floodway beats 100-yr fringe)
    SELECT DISTINCT ON (s.sub_id) s.sub_id, p.flood_class, p.is_floodway
    FROM s JOIN analysis.flood_pieces p ON ST_Intersects(s.shape, p.geom)
    ORDER BY s.sub_id, p.risk_rank
),
pos AS (  -- the same test with only the interior point
    SELECT DISTINCT ON (s.sub_id) s.sub_id, p.flood_class AS pos_class
    FROM s JOIN analysis.flood_pieces p ON ST_Intersects(s.pt, p.geom)
    ORDER BY s.sub_id, p.risk_rank
)
SELECT s.sub_id, s.osm_id, s.osm_type, s.name, s.operator, s.voltage, s.kv_max,
       s.substation_type, s.area_m2, z.flood_class,
       COALESCE(z.is_floodway, false) AS is_floodway,
       pos.pos_class,
       CASE WHEN z.flood_class IS NULL THEN NULL
            WHEN s.area_m2 IS NULL OR s.area_m2 = 0 THEN 1.0  -- a node: its point is in the zone
            ELSE (SELECT ST_Area(ST_Intersection(s.shape, ST_Union(p.geom))) / ST_Area(s.shape)
                  FROM analysis.flood_pieces p
                  WHERE p.flood_class = z.flood_class AND ST_Intersects(p.geom, s.shape))
       END AS share_in_zone,
       (SELECT count(*) FROM core.buildings b WHERE ST_DWithin(b.geom, s.shape, 804.672))
           AS bldg_half_mi,
       NULLIF(concat_ws(' · ',
           (SELECT pl.name FROM basemap.places pl
            WHERE pl.rank <= 4 AND ST_DWithin(pl.geom, s.pt, 5000)
            ORDER BY pl.geom <-> s.pt LIMIT 1),
           (SELECT 'near ' || r.name FROM core.roads r
            WHERE r.name IS NOT NULL AND r.drivable AND r.highway <> 'service'
              AND ST_DWithin(r.geom, s.shape, 1000)
            ORDER BY r.geom <-> s.shape LIMIT 1)
       ), '') AS location_label,
       s.pt::geometry(Point, 26915) AS geom
FROM s
LEFT JOIN zone z USING (sub_id)
LEFT JOIN pos USING (sub_id);
ALTER TABLE analysis.substation_pts ADD PRIMARY KEY (sub_id);
CREATE INDEX ON analysis.substation_pts USING gist (geom);
ANALYZE analysis.substation_pts;

-- Substations in a zone, with the yard polygon (NULL for a node-only substation).
DROP TABLE IF EXISTS analysis.grid_flood_substations CASCADE;
CREATE TABLE analysis.grid_flood_substations AS
SELECT p.sub_id, p.osm_id, p.osm_type, p.name, p.location_label, p.operator, p.voltage, p.kv_max,
       p.substation_type, p.area_m2, p.flood_class, p.is_floodway, p.pos_class, p.share_in_zone,
       p.bldg_half_mi, s.geom
FROM analysis.substation_pts p JOIN core.substations s USING (sub_id)
WHERE p.flood_class IS NOT NULL;
ALTER TABLE analysis.grid_flood_substations ADD PRIMARY KEY (sub_id);
CREATE INDEX ON analysis.grid_flood_substations USING gist (geom);

-- Summary for the site, in the same cumulative pattern as analysis.flood_summary ("500-yr"
-- includes the 100-yr zone), plus a study-area total row. Miles are over land.
--   transmission_mi     138 and 345 kV (including lines that also carry 34.5 kV underbuild)
--   subtransmission_mi  34.5 kV
--   other_mi            distribution and lines with no voltage tag
--   substations_pos     substations counted by the interior-point test instead
DROP VIEW IF EXISTS analysis.grid_flood_summary;
CREATE VIEW analysis.grid_flood_summary AS
WITH z(label, classes, sort) AS (VALUES
    ('100-yr', ARRAY['100-yr'], 1),
    ('500-yr (includes 100-yr)', ARRAY['100-yr', '500-yr'], 2),
    ('Behind levee', ARRAY['levee'], 3)),
zones AS (
    SELECT z.label, z.sort,
           (SELECT count(*) FROM analysis.substation_pts s WHERE s.flood_class = ANY (z.classes))
               AS substations,
           (SELECT count(*) FROM analysis.substation_pts s WHERE s.pos_class = ANY (z.classes))
               AS substations_pos,
           (SELECT COALESCE(sum(length_m), 0) / 1609.344 FROM analysis.grid_flood_lines l
            WHERE l.flood_class = ANY (z.classes) AND l.voltage_class = 'transmission')
               AS transmission_mi,
           (SELECT COALESCE(sum(length_m), 0) / 1609.344 FROM analysis.grid_flood_lines l
            WHERE l.flood_class = ANY (z.classes) AND l.voltage_class = 'subtransmission')
               AS subtransmission_mi,
           (SELECT COALESCE(sum(length_m), 0) / 1609.344 FROM analysis.grid_flood_lines l
            WHERE l.flood_class = ANY (z.classes)
              AND l.voltage_class NOT IN ('transmission', 'subtransmission')) AS other_mi
    FROM z
),
total AS (
    SELECT 'Study area total'::text AS label, 4 AS sort,
           (SELECT count(*) FROM analysis.substation_pts) AS substations,
           (SELECT count(*) FROM analysis.substation_pts) AS substations_pos,
           sum(ST_Length(geom)) FILTER (WHERE voltage_class = 'transmission') / 1609.344,
           sum(ST_Length(geom)) FILTER (WHERE voltage_class = 'subtransmission') / 1609.344,
           sum(ST_Length(geom)) FILTER (WHERE voltage_class NOT IN ('transmission', 'subtransmission'))
               / 1609.344
    FROM analysis.grid_lines_land
)
SELECT * FROM zones UNION ALL SELECT * FROM total ORDER BY sort;
