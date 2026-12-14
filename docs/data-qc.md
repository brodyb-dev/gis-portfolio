# Data QC

Generated 2026-12-08 20:10 by `etl/qc_report.py` (checks in `db/qc/qc_functions.sql`).

## Core tables

Every `core` table must have rows, valid non-empty geometry in EPSG:26915, and no features outside the study boundary (by interior point, 1 m tolerance).

| Table | Rows | Geometry | SRID | Null | Empty | Invalid | Outside | Result |
|---|--:|---|---|--:|--:|--:|--:|---|
| `core.buildings` | 500,066 | MULTIPOLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.counties` | 2 | MULTIPOLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.cso_area` | 1 | POLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.flood_display` | 6,833 | POLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.flood_levees` | 13 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.flood_zones` | 6,386 | POLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.hydro_areas` | 959 | POLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.hydro_lines` | 2,102 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.osm_transit` | 3,044 | POINT | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.power_lines` | 949 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.power_plants` | 8 | POINT | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.rail_lines` | 1,719 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.roads` | 198,208 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.study_boundary` | 1 | MULTIPOLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.substations` | 201 | MULTIPOLYGON | 26915 | 1 | 0 | 0 | 0 | PASS |
| `core.substations.pt` | 201 | POINT | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.transit_routes` | 45 | MULTILINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.transit_stops` | 3,716 | POINT | 26915 | 0 | 0 | 0 | 0 | PASS |
| `core.urban_drainage` | 180 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |

**19 of 19 core tables pass.**

NULL geometry allowed in `core.substations.geom`: substations mapped only as an OSM node have no yard polygon (they use the `pt` column).

## Basemap tables (display only)

The `basemap` schema holds reference layers built by `etl/10_context.py` for the maps only:
river and lake polygons, parks, place names, landmarks, and road and river labels. They are
cartographic context and are never used in an analysis. `basemap.hydro_context` extends about
15 km past the study boundary on purpose, so both banks of the Mississippi and Missouri are
drawn. These tables get the same row, geometry and SRID checks, but the boundary test isn't
applied. The Outside column is shown for information only.

| Table | Rows | Geometry | SRID | Null | Empty | Invalid | Outside | Result |
|---|--:|---|---|--:|--:|--:|--:|---|
| `basemap.hydro_context` | 3,394 | POLYGON | 26915 | 0 | 0 | 0 | 1340 | PASS |
| `basemap.landmarks` | 19 | POINT | 26915 | 0 | 0 | 0 | 0 | PASS |
| `basemap.parks` | 471 | POLYGON | 26915 | 0 | 0 | 0 | 0 | PASS |
| `basemap.places` | 183 | POINT | 26915 | 0 | 0 | 0 | 0 | PASS |
| `basemap.river_labels` | 6 | POINT | 26915 | 0 | 0 | 0 | 3 | PASS |
| `basemap.road_labels` | 1,310 | LINESTRING | 26915 | 0 | 0 | 0 | 0 | PASS |

**6 of 6 basemap tables pass.**

## Key facts

| Check | Value |
|---|---|
| Study area | 1528 km2 |
| Buildings with a height value | 94.3% |
| Buildings by source | Microsoft ML Buildings 395383, OpenStreetMap 104683 |
| Road network length (km, all classes) | 25867 |
| Walkable / drivable ways | 193429 / 113992 |
| GTFS feed service dates | 20261102 to 20261129 |
| GTFS sample weekday (stop departures, route weekday_trips) | 2026-11-11 (Wed) |
| Weekday trips per route (min / median / max) | 24 / 60 / 168 |
| Transit stops with weekday service | 3716 of 3716 |
| Flood zone area by class (km2) | 100-yr 232.7, 500-yr 27.9, levee 53.0 |
| Flood zones as % of land, river channels excluded | 100-yr 13.0, 500-yr 1.9, all zones 18.4, levee 3.6 |
| Mapped levees and floodwalls (segments / mi) | 13 / 36.6 |
| Combined-sewer basin (MoDNR, km2 / % of City) | 226.2 km2 / 99.3% |
| 3DEP topographic drainage screening in CSO (primary / secondary mi) | 40.1 / 49.7 |
| Power line ways by class (ways / mi) | line_unknown 161 / 87.4, minor_unknown 268 / 53.5, subtransmission 185 / 43.3, transmission 334 / 252.3 |
| Substations: yards / node only | 200 / 1 |
| Voltage tagged: substations, line ways | 50 of 201, 519 of 948 |
| Operator tagged: substations, line ways | 93 of 201, 100 of 948 |
| Power plants (retired) | 8 (1) |
| Power voltage values that don't parse (value x rows) | none |
| Basemap water polygons by source (rows / ha) | OpenStreetMap 1121 / 767, USGS NHD 2273 / 21286 |
| OpenStreetMap water rows: ponds and lakes / all kinds | 1051 / 1121 |
| Basemap water present: Post-Dispatch Lake (Forest Park, OSM) | yes |
| Basemap water present: Jefferson Lake (Forest Park, OSM) | yes |
| Basemap water present: Emerson Grand Basin (Forest Park, OSM) | yes |
| Basemap water present: Boathouse Lake (Carondelet Park, OSM) | yes |
| Basemap water present: River des Peres open channel (NHD canal area 79319330) | yes |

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
