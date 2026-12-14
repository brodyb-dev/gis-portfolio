-- 09 - Atlas coverage for the QGIS map book "Substations and FEMA Flood Zones" (scripts/qgis/build_atlas.py).
--
-- Reads (never writes) analysis.substation_pts, analysis.flood_pieces, analysis.flood_drive_edges,
-- core.substations, core.flood_zones, core.flood_levees and core.study_boundary, so it runs after
-- 07_grid_flood.sql and 08_flood_access.sql.
--
-- Writes:
--   analysis.atlas_profile_override  manual profile-line overrides (kept between runs; filled by
--                                    scripts/qgis/atlas_data.py from scripts/qgis/atlas_overrides.csv)
--   analysis.atlas_substations       one row per flood-exposed substation (33); geometry = the
--                                    profile line A-S-A' that drives the atlas; map order, scale and
--                                    sheet extent; fact-block values. The DEM columns (ground_ft,
--                                    z_*_ft, y_*_ft, ve, climbs) are filled by atlas_data.py.
--   analysis.atlas_yards             every substation yard (201) with its map number, for the maps
--   analysis.atlas_sheets            each page's main-map footprint, for the index map
--   analysis.atlas_pages             view: atlas_substations plus the formatted fact-block text
--
-- Profile line rule ("perpendicular to the nearest dry floodplain edge"):
--   1. the flood component the yard overlaps most (all classes dissolved, holes filled);
--   2. its outer edge, minus the part within 5 m of the study boundary (clipping artefact);
--   3. u = unit vector from the substation point S to the nearest edge point (reversed when S is
--      outside the zone), so the line always runs zone -> dry ground;
--   4. forward leg = distance to edge + 400 m, clamped to 600-2,600 m; back leg = max(1,609 - fwd, 600) m;
--   5. line = S - u*back, S, S + u*fwd. An override row wins for bearing, back or fwd.

CREATE TABLE IF NOT EXISTS analysis.atlas_profile_override (
    sub_id      integer PRIMARY KEY,
    bearing_deg double precision,      -- compass bearing from S toward A' (0 = north, 90 = east)
    back_m      double precision,
    fwd_m       double precision,
    reason      text NOT NULL
);

-- Flood components: every zone class dissolved, then holes filled so raised pads inside a zone
-- don't count as "high ground".
DROP TABLE IF EXISTS pg_temp.atlas_comp;
CREATE TEMP TABLE atlas_comp AS
SELECT row_number() OVER () AS comp_id,
       ST_MakePolygon(ST_ExteriorRing(d.geom)) AS geom
FROM (SELECT (ST_Dump(ST_Union(geom))).geom FROM analysis.flood_pieces) d;
CREATE INDEX ON atlas_comp USING gist (geom);
ANALYZE atlas_comp;

DROP TABLE IF EXISTS analysis.atlas_substations CASCADE;
CREATE TABLE analysis.atlas_substations AS
WITH s AS (
    SELECT p.sub_id, p.osm_id, p.osm_type, p.name, p.location_label, p.operator, p.voltage,
           p.flood_class, p.is_floodway, p.share_in_zone, p.bldg_half_mi, p.flood_access,
           COALESCE(c.geom, c.pt) AS shape, p.geom AS pt
    FROM analysis.substation_pts p JOIN core.substations c USING (sub_id)
    WHERE p.flood_class IS NOT NULL
),
comp AS (  -- the component the yard overlaps most (a point-only yard: the one it touches)
    SELECT DISTINCT ON (s.sub_id) s.sub_id, c.geom
    FROM s JOIN atlas_comp c ON ST_Intersects(c.geom, s.shape)
    ORDER BY s.sub_id, ST_Area(ST_Intersection(c.geom, s.shape)) DESC
),
edge AS (
    SELECT c.sub_id, c.geom AS comp,
           ST_Difference(ST_ExteriorRing(c.geom), ST_Buffer(ST_Boundary(b.geom), 5)) AS e
    FROM comp c CROSS JOIN core.study_boundary b
),
d AS (
    SELECT s.*, e.comp,
           ST_Distance(e.e, s.pt) AS d_edge,
           ST_ClosestPoint(e.e, s.pt) AS dry_pt,
           CASE WHEN ST_Within(s.pt, e.comp) THEN 1 ELSE -1 END AS sgn
    FROM s JOIN edge e USING (sub_id)
),
dir AS (  -- unit vector u (S toward dry ground); override bearing wins
    SELECT d.*, COALESCE(o.bearing_deg, o.back_m, o.fwd_m) IS NOT NULL AS has_override,
           o.reason AS override_reason,   -- a row with only a reason records a review decision
           o.back_m AS o_back, o.fwd_m AS o_fwd,
           CASE WHEN o.bearing_deg IS NOT NULL THEN sin(radians(o.bearing_deg))
                WHEN d.d_edge >= 0.5 THEN d.sgn * (ST_X(d.dry_pt) - ST_X(d.pt)) / d.d_edge
                ELSE (ST_X(d.pt) - ST_X(ST_Centroid(d.comp)))   -- S on the edge: away from the center
                     / GREATEST(ST_Distance(d.pt, ST_Centroid(d.comp)), 0.001) END AS ux,
           CASE WHEN o.bearing_deg IS NOT NULL THEN cos(radians(o.bearing_deg))
                WHEN d.d_edge >= 0.5 THEN d.sgn * (ST_Y(d.dry_pt) - ST_Y(d.pt)) / d.d_edge
                ELSE (ST_Y(d.pt) - ST_Y(ST_Centroid(d.comp)))
                     / GREATEST(ST_Distance(d.pt, ST_Centroid(d.comp)), 0.001) END AS uy
    FROM d LEFT JOIN analysis.atlas_profile_override o USING (sub_id)
),
legs AS (
    SELECT dir.*,
           COALESCE(o_fwd, LEAST(GREATEST(d_edge + 400, 600), 2600)) AS fwd
    FROM dir
),
line AS (
    SELECT legs.*,
           COALESCE(o_back, GREATEST(1609 - fwd, 600)) AS back,
           (d_edge + 400 <= fwd) AS reaches_high_ground
    FROM legs
),
geo AS (
    SELECT line.*,
           ST_MakeLine(ARRAY[ST_Translate(pt, -ux * back, -uy * back), pt,
                             ST_Translate(pt, ux * fwd, uy * fwd)]) AS geom
    FROM line
),
zone AS (  -- FEMA zone label of the highest-risk piece the yard touches
    SELECT DISTINCT ON (s.sub_id) s.sub_id, p.fld_zone, p.zone_subty
    FROM s JOIN analysis.flood_pieces p ON ST_Intersects(p.geom, s.shape)
    ORDER BY s.sub_id, p.risk_rank
)
SELECT g.sub_id, g.osm_id, g.osm_type, g.name, g.location_label, g.operator, g.voltage,
       g.flood_class, g.is_floodway, g.share_in_zone, g.bldg_half_mi, g.flood_access,
       z.fld_zone, z.zone_subty,
       CASE WHEN g.is_floodway THEN 0 WHEN g.flood_class = '100-yr' THEN 1
            WHEN g.flood_class = '500-yr' THEN 2 ELSE 3 END AS class_rank,
       CASE g.flood_class WHEN '100-yr' THEN 'A' WHEN '500-yr' THEN 'B' ELSE 'C' END AS section,
       ST_Y(g.pt) AS northing,
       (SELECT max(f.static_bfe) FROM core.flood_zones f
        WHERE f.static_bfe > -9999 AND ST_Intersects(f.geom, g.shape)) AS static_bfe_ft,
       (SELECT ST_Distance(e.geom, g.shape) * 3.28084 FROM analysis.flood_drive_edges e
        WHERE e.dry_accessible ORDER BY e.geom <-> g.shape LIMIT 1) AS dry_road_ft,
       lv.name AS levee_name, lv.kind AS levee_kind, lv.dist_m / 1609.344 AS levee_mi,
       g.d_edge AS edge_dist_m, g.back AS back_m, g.fwd AS fwd_m, g.reaches_high_ground,
       g.has_override, g.override_reason,
       ST_Length(g.geom) AS length_m,
       ST_Length(g.geom) * 3.28084 AS length_ft,
       g.back * 3.28084 AS sub_dist_ft,
       ST_Distance(g.geom, g.pt) AS s_offset_m,
       -- DEM values, filled in by scripts/qgis/atlas_data.py
       NULL::double precision AS ground_ft, NULL::double precision AS z_min_ft,
       NULL::double precision AS z_max_ft, NULL::double precision AS z_end_ft,
       NULL::boolean AS climbs, NULL::double precision AS y_min_ft,
       NULL::double precision AS y_max_ft, NULL::double precision AS ve,
       g.pt::geometry(Point, 26915) AS sub_pt,
       g.geom::geometry(LineString, 26915) AS geom
FROM geo g
JOIN zone z USING (sub_id)
LEFT JOIN LATERAL (
    SELECT l.name, l.kind, ST_Distance(l.geom, g.shape) AS dist_m
    FROM core.flood_levees l
    WHERE ST_DWithin(l.geom, g.shape, 3218.688)   -- 2 miles
    ORDER BY l.geom <-> g.shape LIMIT 1
) lv ON true;

-- Map order: severity (floodway, 100-yr, 500-yr, levee), then north to south, then OSM id.
ALTER TABLE analysis.atlas_substations ADD COLUMN map_no integer, ADD COLUMN page_no integer;
UPDATE analysis.atlas_substations a
SET map_no = o.n, page_no = o.n + 2    -- page 1 cover, page 2 index
FROM (SELECT sub_id, row_number() OVER (ORDER BY class_rank, northing DESC, osm_id) AS n
      FROM analysis.atlas_substations) o
WHERE o.sub_id = a.sub_id;

-- Map scale and main-map frame in EPSG:26996 (NAD83 / Missouri East, the layout CRS).
-- 1:12,000 if the line's envelope plus a 0.75 in (228.6 m) margin on each side fits the 11.0 x 7.3 in
-- frame (3,352.8 x 2,225.04 m), otherwise 1:24,000.
ALTER TABLE analysis.atlas_substations
    ADD COLUMN map_scale integer, ADD COLUMN frame_xmin double precision,
    ADD COLUMN frame_ymin double precision, ADD COLUMN frame_xmax double precision,
    ADD COLUMN frame_ymax double precision;
WITH env AS (
    SELECT sub_id, ST_Transform(geom, 26996) AS g FROM analysis.atlas_substations
),
fit AS (
    SELECT sub_id, (ST_XMin(g) + ST_XMax(g)) / 2 AS cx, (ST_YMin(g) + ST_YMax(g)) / 2 AS cy,
           CASE WHEN ST_XMax(g) - ST_XMin(g) + 2 * 228.6 <= 3352.8
                 AND ST_YMax(g) - ST_YMin(g) + 2 * 228.6 <= 2225.04 THEN 12000 ELSE 24000 END AS sc
    FROM env
)
UPDATE analysis.atlas_substations a
SET map_scale = f.sc,
    frame_xmin = f.cx - 1676.4 * f.sc / 12000, frame_xmax = f.cx + 1676.4 * f.sc / 12000,
    frame_ymin = f.cy - 1112.52 * f.sc / 12000, frame_ymax = f.cy + 1112.52 * f.sc / 12000
FROM fit f WHERE f.sub_id = a.sub_id;

ALTER TABLE analysis.atlas_substations ADD PRIMARY KEY (sub_id);
CREATE INDEX ON analysis.atlas_substations USING gist (geom);
ANALYZE analysis.atlas_substations;

-- Every yard (point-only substations get a 42.7 m square = 0.14 in at 1:12,000), with the map
-- number of the exposed ones. Used for the focus / other exposed / not exposed symbols.
DROP TABLE IF EXISTS analysis.atlas_yards CASCADE;
CREATE TABLE analysis.atlas_yards AS
SELECT c.sub_id, a.map_no, p.flood_class, p.is_floodway,
       ST_Multi(COALESCE(c.geom, ST_Expand(c.pt, 21.34)))::geometry(MultiPolygon, 26915) AS geom
FROM core.substations c
JOIN analysis.substation_pts p USING (sub_id)
LEFT JOIN analysis.atlas_substations a USING (sub_id);
ALTER TABLE analysis.atlas_yards ADD PRIMARY KEY (sub_id);
CREATE INDEX ON analysis.atlas_yards USING gist (geom);

-- Sheet footprints for the index map, densified before reprojection so they stay straight-edged
-- rectangles when the layout draws them back in EPSG:26996.
DROP TABLE IF EXISTS analysis.atlas_sheets CASCADE;
CREATE TABLE analysis.atlas_sheets AS
SELECT sub_id, map_no, flood_class, is_floodway, map_scale,
       ST_Transform(ST_Segmentize(ST_MakeEnvelope(frame_xmin, frame_ymin, frame_xmax, frame_ymax, 26996), 50),
                    26915)::geometry(Polygon, 26915) AS geom
FROM analysis.atlas_substations;
ALTER TABLE analysis.atlas_sheets ADD PRIMARY KEY (sub_id);

-- Generalized zones and rivers for the small-scale maps (locator inset 1:750,000, index 1:250,000).
-- Full-detail FEMA polygons put about 3 MB of vertices on every PDF page at those scales, where one
-- printed dot at 150 dpi is already 42-127 m. Dissolved by class, simplified 30 m, slivers dropped.
DROP TABLE IF EXISTS analysis.atlas_zones_simple CASCADE;
CREATE TABLE analysis.atlas_zones_simple AS
WITH u AS (
    SELECT flood_class, (ST_Dump(ST_Union(geom))).geom AS g
    FROM analysis.flood_pieces GROUP BY flood_class
)
SELECT row_number() OVER ()::integer AS id, flood_class,
       ST_Multi(ST_SimplifyPreserveTopology(g, 30))::geometry(MultiPolygon, 26915) AS geom
FROM u WHERE ST_Area(g) >= 20000;
ALTER TABLE analysis.atlas_zones_simple ADD PRIMARY KEY (id);

-- The inset's single "floodplain" (100-yr + 500-yr), simplified 80 m: at 1:750,000 that is 0.1 mm.
DROP TABLE IF EXISTS analysis.atlas_floodplain_inset CASCADE;
CREATE TABLE analysis.atlas_floodplain_inset AS
SELECT row_number() OVER ()::integer AS id,
       ST_Multi(ST_SimplifyPreserveTopology(d.geom, 80))::geometry(MultiPolygon, 26915) AS geom
FROM (SELECT (ST_Dump(ST_Union(geom))).geom FROM analysis.atlas_zones_simple
      WHERE flood_class IN ('100-yr', '500-yr')) d
WHERE ST_Area(d.geom) >= 100000;
ALTER TABLE analysis.atlas_floodplain_inset ADD PRIMARY KEY (id);

DROP TABLE IF EXISTS analysis.atlas_rivers_simple CASCADE;
CREATE TABLE analysis.atlas_rivers_simple AS
SELECT id, ST_Multi(ST_SimplifyPreserveTopology(geom, 15))::geometry(MultiPolygon, 26915) AS geom
FROM basemap.hydro_context WHERE kind = 'river' AND area_m2 > 1000000;
ALTER TABLE analysis.atlas_rivers_simple ADD PRIMARY KEY (id);

-- The 33 substation points with their map number, for the numbered discs on the index and cover.
CREATE OR REPLACE VIEW analysis.atlas_points AS
SELECT sub_id, map_no, flood_class, is_floodway, sub_pt AS geom
FROM analysis.atlas_substations;

-- Names for the big NHD river polygons, which carry no name in basemap.hydro_context. Each seed
-- point (lon/lat) lies inside one river polygon; the map labels the polygon it falls in.
CREATE OR REPLACE VIEW analysis.atlas_river_names AS
SELECT h.id, s.name, h.geom
FROM basemap.hydro_context h
JOIN (VALUES ('Mississippi River', -90.114, 38.851),   -- above the Missouri confluence
             ('Mississippi River', -90.255, 38.536),   -- along the city and south county
             ('Missouri River', -90.532, 38.713),
             ('Meramec River', -90.723, 38.482)) AS s(name, lon, lat)
  ON h.kind = 'river'
 AND ST_DWithin(h.geom, ST_Transform(ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326), 26915), 150);

-- The atlas coverage layer: the table plus every text the title and fact blocks print, formatted
-- once here so the PDF and docs/atlas-facts.md show the same strings.
CREATE OR REPLACE VIEW analysis.atlas_pages AS
SELECT a.*,
       COALESCE(a.name, 'Unnamed substation') AS title,
       concat_ws(' · ', a.location_label, 'OSM ' || a.osm_type || ' ' || a.osm_id) AS subtitle,
       CASE WHEN a.name IS NULL THEN 'Name not tagged in OpenStreetMap' ELSE '' END AS name_note,
       COALESCE(a.name, 'Unnamed · ' || a.location_label) AS index_name,
       CASE WHEN a.is_floodway THEN '100-YEAR FLOODPLAIN · REGULATORY FLOODWAY'
            WHEN a.flood_class = '100-yr' THEN '100-YEAR FLOODPLAIN'
            WHEN a.flood_class = '500-yr' THEN '500-YEAR FLOODPLAIN'
            ELSE 'BEHIND A LEVEE (ZONE X)' END AS chip_text,
       CASE a.flood_class WHEN '100-yr' THEN '#0e3257' WHEN '500-yr' THEN '#8a4b08'
            ELSE '#6a51a3' END AS chip_color,
       CASE WHEN a.is_floodway THEN 'Floodway' WHEN a.flood_class = '100-yr' THEN '100-year'   -- index table
            WHEN a.flood_class = '500-yr' THEN '500-year' ELSE 'Behind levee' END AS zone_short,
       -- fact block
       CASE WHEN a.is_floodway THEN a.fld_zone || ' · floodway'
            WHEN a.flood_class = '100-yr' THEN a.fld_zone || ' · 1% annual chance'
            WHEN a.flood_class = '500-yr' THEN 'Shaded X · 0.2% annual chance'
            ELSE 'X · reduced risk due to levee' END AS fact_zone,
       CASE WHEN a.share_in_zone > 0 AND round(a.share_in_zone * 100) = 0 THEN '< 1% of yard'
            ELSE round(a.share_in_zone * 100)::int || '% of yard' END AS fact_share,
       CASE WHEN a.voltage IS NULL THEN 'Not tagged in OSM'
            WHEN a.voltage !~ '^[0-9.;]+$' OR a.voltage ~ '(^|;)0(;|$)' THEN 'OSM tag "' || a.voltage || '" (unusable)'
            ELSE (SELECT string_agg(trim_scale(v::numeric / 1000)::text, ' / ' ORDER BY v::numeric DESC)
                  FROM unnest(string_to_array(a.voltage, ';')) v) || ' kV' END AS fact_voltage,
       COALESCE(a.operator, 'Not tagged in OSM') AS fact_operator,
       CASE a.flood_access WHEN 'in_100yr_severed' THEN 'Severed'
            WHEN 'dry_isolated' THEN 'Dry yard, approach roads flooded'
            ELSE 'Connected' END AS fact_access,
       CASE a.flood_access WHEN 'in_100yr_severed' THEN 'Severed'          -- short form for the index table
            WHEN 'dry_isolated' THEN 'Dry yard, roads flooded'
            ELSE 'Connected' END AS index_access,
       CASE WHEN a.dry_road_ft IS NULL THEN 'None found'
            WHEN a.dry_road_ft < 5 THEN 'At the yard fence'
            ELSE to_char(round(a.dry_road_ft::numeric, -1), 'FM999,990') || ' ft (straight line)' END
           AS fact_dry_road,
       CASE WHEN a.levee_name IS NULL THEN 'None within 2 mi'
            ELSE a.levee_name || ', ' || to_char(a.levee_mi, 'FM990.0') || ' mi' END AS fact_levee,
       CASE WHEN a.ground_ft IS NULL THEN 'DEM not sampled'
            ELSE to_char(round(a.ground_ft::numeric), 'FM9,990') || ' ft NAVD 88' END AS fact_ground,
       CASE WHEN a.ve IS NULL THEN '' ELSE 'Vertical exaggeration ≈ ' || round(a.ve::numeric)::int || '×' END
           AS ve_text
FROM analysis.atlas_substations a;
