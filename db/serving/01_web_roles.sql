-- Read-only roles for the web services (M5). etl/09_web_roles.py runs this after creating the
-- roles with passwords from .env.
--
--   tiles_reader  pg_tileserv connects as this role. pg_tileserv publishes every table it can
--                 read, so the grants below ARE the list of published map layers.
--   api_reader    The FastAPI app. It reads the network and the summary views and runs
--                 analysis.isochrones(); it publishes nothing on its own.
--
-- Both roles start from nothing: no access to raw, no write access anywhere.

REVOKE ALL ON SCHEMA public FROM tiles_reader, api_reader;
-- Start each run from no table access, so a layer dropped from the list below is unpublished.
-- (basemap is built by etl/10_context.py, so run that before this file.)
REVOKE ALL ON ALL TABLES IN SCHEMA core, basemap, analysis, net FROM tiles_reader, api_reader;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'qc') THEN
        REVOKE ALL ON ALL TABLES IN SCHEMA qc FROM tiles_reader, api_reader;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO tiles_reader, api_reader;  -- PostGIS and pgRouting live here

-- Map layers ---------------------------------------------------------------------------------
GRANT USAGE ON SCHEMA core, basemap, analysis, qc TO tiles_reader;
GRANT SELECT ON
    core.study_boundary, core.counties, core.buildings, core.roads, core.rail_lines,
    core.transit_stops, core.transit_routes, core.flood_zones, core.hydro_areas,
    core.hydro_lines, core.flood_levees, core.cso_area, core.urban_drainage,
    -- Basemap reference layers (display only, may extend past the study boundary).
    basemap.hydro_context, basemap.parks, basemap.places, basemap.landmarks,
    basemap.road_labels, basemap.river_labels,
    analysis.hex_buildings, analysis.hex_network, analysis.hex_transit,
    analysis.building_transit, analysis.flood_buildings, analysis.flood_roads,
    analysis.flood_stops,
    -- Utilities page: OSM power lines, the pieces in flood zones, substations (07_grid_flood.sql),
    -- and consolidated power grid QC findings (etl/grid_qc.py).
    core.power_lines, analysis.grid_flood_lines, analysis.substation_pts,
    analysis.grid_flood_substations,
    qc.net_dead_ends, qc.net_unnoded_crossings, qc.net_overlaps, qc.net_islands,
    qc.net_oneway_traps, qc.grid_findings
TO tiles_reader;
-- Function layers (02_tile_functions.sql).
REVOKE ALL ON FUNCTION core.roads_z(integer, integer, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.roads_z(integer, integer, integer) TO tiles_reader;
REVOKE ALL ON FUNCTION core.flood_z(integer, integer, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.flood_z(integer, integer, integer) TO tiles_reader;

-- API ----------------------------------------------------------------------------------------
GRANT USAGE ON SCHEMA core, analysis, net, qc TO api_reader;
GRANT SELECT ON net.edges, net.vertices, core.study_boundary, core.transit_stops,
    core.transit_routes, core.counties,
    analysis.transit_access_summary, analysis.flood_summary, analysis.flood_buildings,
    analysis.building_transit, analysis.building_pts,
    analysis.hex_network, analysis.hex_buildings,
    analysis.grid_flood_summary, analysis.grid_flood_substations, analysis.substation_pts,
    analysis.grid_flood_lines, analysis.flood_access_summary, analysis.substation_flood_access,
    qc.net_dead_ends, qc.net_unnoded_crossings, qc.net_overlaps, qc.net_islands,
    qc.net_oneway_traps, qc.grid_findings
TO api_reader;
GRANT EXECUTE ON FUNCTION analysis.isochrones(float8, float8, text, int[]) TO api_reader;

-- Keep a runaway request from tying up the database.
ALTER ROLE tiles_reader SET statement_timeout = '15s';
ALTER ROLE api_reader SET statement_timeout = '15s';
