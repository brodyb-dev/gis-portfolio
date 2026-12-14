-- 08 - Flood-disrupted crew & emergency access (100-year SFHA envelope screening).
--
-- Combines the pgRouting street network (net.edges) with FEMA's 100-year floodplain
-- (analysis.flood_pieces) to identify which substations and dry-land buildings lose drivable
-- road access to the main dry network if all 100-year floodplains inundate simultaneously.
--
-- Guardrails (per GIS architecture review):
--   1. Undirected connectivity (pgr_connectedComponents) on all drivable edges (including
--      highway=service driveways) so one-way streets don't falsely isolate a reachable block
--      when emergency or utility crews can back out / contraflow.
--   2. Requires > 10 m of intersection with 100-yr polygons (and NOT bridge) to block an edge,
--      preventing 1 m FEMA generalization grazes from falsely severing dry arterials.
--   3. Baselines against the pre-flood main drivable component so pre-existing islands aren't
--      misattributed to flooding.
--   4. Substations snap from their yard polygon (COALESCE(geom, pt)) to nearby drivable roads.
--
-- Writes:
--   analysis.flood_blocked_edges      drivable edges cut by > 10 m of 100-yr floodplain
--   analysis.flood_isolated_buildings dry-land buildings cut off from the main dry road network
--   analysis.substation_flood_access  per-substation road-access status during a 100-yr flood
--   analysis.flood_access_summary     single-row summary for API and docs/analysis-results.md
-- Also attaches `flood_access` onto analysis.substation_pts for Utilities map popups/tiles.

DROP TABLE IF EXISTS analysis.flood_blocked_edges CASCADE;
CREATE TABLE analysis.flood_blocked_edges AS
WITH hit AS (
    SELECT e.id AS edge_id,
           ST_Length(ST_UnaryUnion(ST_Collect(
               ST_CollectionExtract(ST_Intersection(e.geom, p.geom), 2)))) AS wet_m
    FROM net.edges e
    JOIN analysis.flood_pieces p ON p.flood_class = '100-yr' AND ST_Intersects(e.geom, p.geom)
    WHERE e.drivable AND NOT e.bridge
    GROUP BY e.id
)
SELECT e.id AS edge_id, e.road_class, e.highway, e.name, h.wet_m, e.geom
FROM hit h JOIN net.edges e ON e.id = h.edge_id
WHERE h.wet_m > 10.0;
ALTER TABLE analysis.flood_blocked_edges ADD PRIMARY KEY (edge_id);
CREATE INDEX ON analysis.flood_blocked_edges USING gist (geom);
ANALYZE analysis.flood_blocked_edges;

-- Pre-flood and post-flood undirected main drivable components.
DROP TABLE IF EXISTS analysis.flood_drive_components CASCADE;
CREATE TABLE analysis.flood_drive_components AS
WITH base_cc AS (
    SELECT node AS vertex_id, component FROM pgr_connectedComponents(
        'SELECT id, source, target, 1.0 AS cost FROM net.edges WHERE drivable')
),
base_main AS (
    SELECT component FROM base_cc GROUP BY component ORDER BY count(*) DESC LIMIT 1
),
dry_cc AS (
    SELECT node AS vertex_id, component FROM pgr_connectedComponents(
        'SELECT e.id, e.source, e.target, 1.0 AS cost FROM net.edges e
         WHERE e.drivable
           AND NOT EXISTS (SELECT 1 FROM analysis.flood_blocked_edges b WHERE b.edge_id = e.id)')
),
dry_main AS (
    SELECT component FROM dry_cc GROUP BY component ORDER BY count(*) DESC LIMIT 1
)
SELECT v.id AS vertex_id,
       (bc.component = bm.component) AS in_base_main,
       COALESCE(dc.component = dm.component, false) AS in_dry_main,
       v.geom
FROM net.vertices v
JOIN base_cc bc ON bc.vertex_id = v.id
CROSS JOIN base_main bm
LEFT JOIN dry_cc dc ON dc.vertex_id = v.id
CROSS JOIN dry_main dm;
ALTER TABLE analysis.flood_drive_components ADD PRIMARY KEY (vertex_id);
CREATE INDEX ON analysis.flood_drive_components (in_base_main, in_dry_main);
ANALYZE analysis.flood_drive_components;

-- Edges belonging to the pre-flood main network, tagged with whether they remain dry & reachable.
DROP TABLE IF EXISTS analysis.flood_drive_edges CASCADE;
CREATE TABLE analysis.flood_drive_edges AS
SELECT e.id AS edge_id,
       (NOT EXISTS (SELECT 1 FROM analysis.flood_blocked_edges b WHERE b.edge_id = e.id)
        AND cs.in_dry_main AND ct.in_dry_main) AS dry_accessible,
       e.geom
FROM net.edges e
JOIN analysis.flood_drive_components cs ON cs.vertex_id = e.source
JOIN analysis.flood_drive_components ct ON ct.vertex_id = e.target
WHERE e.drivable AND cs.in_base_main AND ct.in_base_main;
ALTER TABLE analysis.flood_drive_edges ADD PRIMARY KEY (edge_id);
CREATE INDEX ON analysis.flood_drive_edges USING gist (geom);
ANALYZE analysis.flood_drive_edges;

-- Dry-land buildings (not themselves in the 100-yr floodplain) whose nearest pre-flood drivable
-- road is cut off from the main dry network during a 100-yr flood.
DROP TABLE IF EXISTS analysis.flood_isolated_buildings CASCADE;
CREATE TABLE analysis.flood_isolated_buildings AS
SELECT b.building_id, b.hex_id, b.geom
FROM analysis.building_pts b
WHERE NOT EXISTS (
    SELECT 1 FROM analysis.flood_buildings fb
    WHERE fb.building_id = b.building_id AND fb.flood_class = '100-yr'
)
AND EXISTS (
    SELECT 1 FROM (
        SELECT e.dry_accessible, ST_Distance(e.geom, b.geom) AS dist_m
        FROM analysis.flood_drive_edges e
        ORDER BY e.geom <-> b.geom LIMIT 1
    ) nearest
    WHERE nearest.dist_m <= 150 AND NOT nearest.dry_accessible
);
ALTER TABLE analysis.flood_isolated_buildings ADD PRIMARY KEY (building_id);
CREATE INDEX ON analysis.flood_isolated_buildings USING gist (geom);
ANALYZE analysis.flood_isolated_buildings;

-- Per-substation crew access during a 100-yr flood, snapped from the yard polygon.
-- A substation keeps dry access if its nearest pre-flood drivable road (or any drivable road
-- within 60 m of its yard fence) stays connected to the main dry network.
DROP TABLE IF EXISTS analysis.substation_flood_access CASCADE;
CREATE TABLE analysis.substation_flood_access AS
WITH s AS (
    SELECT p.sub_id, p.name, p.location_label, p.operator, p.flood_class, p.is_floodway,
           COALESCE(c.geom, p.geom) AS shape, p.geom AS pt
    FROM analysis.substation_pts p
    JOIN core.substations c USING (sub_id)
),
snap AS (
    SELECT s.*,
           (SELECT e.dry_accessible FROM analysis.flood_drive_edges e
            ORDER BY e.geom <-> s.shape LIMIT 1) AS nearest_dry,
           (SELECT ST_Distance(e.geom, s.shape) FROM analysis.flood_drive_edges e
            ORDER BY e.geom <-> s.shape LIMIT 1) AS road_dist_m,
           EXISTS (
               SELECT 1 FROM analysis.flood_drive_edges e
               WHERE e.dry_accessible AND ST_DWithin(e.geom, s.shape, 60)
           ) AS any_dry_road_60m
    FROM s
)
SELECT sub_id, name, location_label, operator, flood_class, is_floodway,
       round(road_dist_m::numeric, 1) AS road_dist_m,
       CASE
           WHEN flood_class = '100-yr' AND NOT (COALESCE(nearest_dry, false) OR any_dry_road_60m)
               THEN 'in_100yr_severed'
           WHEN flood_class = '100-yr'
               THEN 'in_100yr_accessible'
           WHEN road_dist_m <= 250 AND NOT (COALESCE(nearest_dry, false) OR any_dry_road_60m)
               THEN 'dry_isolated'
           ELSE 'accessible'
       END AS flood_access,
       pt::geometry(Point, 26915) AS geom
FROM snap;
ALTER TABLE analysis.substation_flood_access ADD PRIMARY KEY (sub_id);
CREATE INDEX ON analysis.substation_flood_access USING gist (geom);

-- Attach flood_access onto analysis.substation_pts so Utilities tiles & API read one table.
ALTER TABLE analysis.substation_pts ADD COLUMN IF NOT EXISTS flood_access text;
UPDATE analysis.substation_pts p
SET flood_access = a.flood_access
FROM analysis.substation_flood_access a
WHERE a.sub_id = p.sub_id;

DROP VIEW IF EXISTS analysis.flood_access_summary;
CREATE VIEW analysis.flood_access_summary AS
SELECT (SELECT count(*) FROM analysis.flood_blocked_edges) AS blocked_edges,
       (SELECT round((COALESCE(sum(ST_Length(geom)), 0) / 1609.344)::numeric, 1)
        FROM analysis.flood_blocked_edges) AS blocked_road_mi,
       (SELECT count(*) FROM analysis.flood_isolated_buildings) AS isolated_dry_buildings,
       (SELECT count(*) FROM analysis.substation_flood_access
        WHERE flood_access = 'in_100yr_severed') AS subs_100yr_severed,
       (SELECT count(*) FROM analysis.substation_flood_access
        WHERE flood_access = 'dry_isolated') AS subs_dry_isolated;
