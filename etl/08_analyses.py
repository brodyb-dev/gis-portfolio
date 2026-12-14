"""08 - Run the analyses in db/analysis/ and write docs/analysis-results.md.

The SQL files run in name order and each replaces its own tables in the `analysis` schema:
  01_hex_grid           500 m hexagons and one point per building
  02_building_density   analysis.hex_buildings     (analysis 1)
  03_network_metrics    analysis.hex_network       (analysis 4)
  04_transit_access     analysis.building_transit, hex_transit, transit_access_summary (2)
  05_isochrones         analysis.isochrones(lon, lat, mode, minutes[]) for the API (3)
  06_flood_exposure     analysis.flood_* and flood_summary (5)
  07_grid_flood         analysis.grid_flood_lines, substation_pts, grid_flood_substations and
                        grid_flood_summary: power lines and substations in flood zones (6).
                        Needs core.power_lines / core.substations from etl/11_power.py.
  09_atlas              analysis.atlas_substations, atlas_pages and helpers: coverage of the QGIS
                        map book. Its DEM columns stay empty until scripts/qgis/atlas_data.py (or
                        build_atlas.py) samples the DEM; see docs/qgis-atlas.md.

Exits with status 1 if a check fails, such as an empty result or a 15-minute walk isochrone
slower than 3 seconds.
"""
import sys
import time

from common import REPO, connect, log, sql

ANALYSIS_DIR = REPO / "db" / "analysis"
ISO_TOP_MPH = 75  # must match the drive search radius in 05_isochrones.sql
ISO_LIMIT_S = 3.0

# Isochrone test points spread across the study area.
ISO_POINTS = [
    ("Downtown St. Louis", -90.1925, 38.6310),
    ("Central West End", -90.2610, 38.6440),
    ("Clayton", -90.3240, 38.6490),
    ("Florissant", -90.3224, 38.7892),
    ("Kirkwood", -90.4068, 38.5834),
]


def one(conn, q, params=None):
    return sql(conn, q, params)[0]


def table(header, rows, right=None) -> list[str]:
    right = right or [i > 0 for i in range(len(header))]
    return (["| " + " | ".join(header) + " |",
             "|" + "|".join("--:" if r else "---" for r in right) + "|"]
            + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def run_sql_files(conn) -> None:
    for f in sorted(ANALYSIS_DIR.glob("*.sql")):
        t = time.time()
        sql(conn, f.read_text(encoding="utf-8"))
        log(f"{f.name}: {time.time() - t:.0f}s")


def benchmark(conn) -> list[tuple]:
    rows = []
    for name, lon, lat in ISO_POINTS:
        for mode in ("walk", "drive"):
            t = time.time()
            bands = sql(conn, "SELECT band_minutes, area_km2 FROM analysis.isochrones(%s, %s, %s)",
                        (lon, lat, mode))
            secs = time.time() - t
            areas = {m: a for m, a in bands}
            rows.append((name, mode, secs, areas.get(5), areas.get(10), areas.get(15)))
            log(f"isochrone {name} {mode}: {secs:.2f}s, 15 min = {areas.get(15):.1f} km2")
    return rows


def main() -> int:
    conn = connect()
    top_mph, = one(conn, "SELECT max(speed_mph) FROM net.edges")
    if top_mph > ISO_TOP_MPH:
        log(f"FAILED: net.edges has {top_mph} mph, above the isochrone search cap {ISO_TOP_MPH}")
        return 1
    run_sql_files(conn)
    bench = benchmark(conn)

    # --- checks ---------------------------------------------------------------------------
    n_hex, = one(conn, "SELECT count(*) FROM analysis.hex")
    unassigned, = one(conn, "SELECT count(*) FROM analysis.building_pts WHERE hex_id IS NULL")
    n_bldg, = one(conn, "SELECT count(*) FROM core.buildings")
    no_net, = one(conn, "SELECT count(*) FROM analysis.building_transit WHERE net_m IS NULL")
    n_flood, = one(conn, "SELECT count(*) FROM analysis.flood_buildings")
    n_grid_lines, = one(conn, "SELECT count(*) FROM analysis.grid_flood_lines")
    n_grid_subs, = one(conn, "SELECT count(*) FROM analysis.grid_flood_substations")
    blocked_edges, blocked_mi, iso_bldgs, subs_sev, subs_dry_iso = one(
        conn, "SELECT blocked_edges, blocked_road_mi, isolated_dry_buildings, "
              "subs_100yr_severed, subs_dry_isolated FROM analysis.flood_access_summary")
    walk_max = max(s for _, m, s, *_ in bench if m == "walk")
    drive_max = max(s for _, m, s, *_ in bench if m == "drive")
    hex_net, = one(conn, "SELECT count(*) FROM analysis.hex_network WHERE intersections > 0")
    checks = [
        ("Every building is in a hexagon (analysis 1)", f"{unassigned} of {n_bldg:,} unassigned",
         unassigned == 0 and n_hex > 0),
        ("Network metrics found intersections (analysis 4)", f"{hex_net:,} hexes with intersections",
         hex_net > 0),
        ("Every building has a network distance to transit (analysis 2)",
         f"{no_net} missing", no_net == 0),
        (f"15-min walk isochrone under {ISO_LIMIT_S:.0f} s at every test point (analysis 3)",
         f"slowest {walk_max:.2f} s", walk_max < ISO_LIMIT_S),
        ("Flood exposure found buildings (analysis 5)", f"{n_flood:,} buildings", n_flood > 0),
        ("Grid flood exposure found power lines and substations (analysis 6)",
         f"{n_grid_lines:,} line pieces, {n_grid_subs} substations",
         n_grid_lines > 0 and n_grid_subs > 0),
        ("Flood-disrupted access model ran (analysis 7)",
         f"{blocked_edges:,} blocked road edges, {iso_bldgs:,} isolated dry buildings, "
         f"{subs_sev} 100-yr severed + {subs_dry_iso} dry isolated substations",
         blocked_edges > 0),
    ]
    failures = sum(not ok for *_, ok in checks)

    # --- results --------------------------------------------------------------------------
    county_join = """
        JOIN LATERAL (SELECT c.namelsad FROM core.counties c
                      WHERE ST_Intersects(c.geom, ST_PointOnSurface(x.geom))
                      ORDER BY c.namelsad LIMIT 1) c ON true"""
    density = sql(conn, f"""
        SELECT c.namelsad, count(*), sum(bldg_count),
               round((sum(bldg_count) / sum(area_km2))::numeric),
               round((100 * sum(footprint_m2) / (sum(area_km2) * 1e6))::numeric, 1),
               round(percentile_cont(0.5) WITHIN GROUP (ORDER BY median_height_m)::numeric, 1)
        FROM analysis.hex_buildings x {county_join}
        GROUP BY 1 ORDER BY 1""")
    tallest = sql(conn, """
        SELECT round(p90_height_m::numeric), bldg_count,
               round(ST_Y(ST_Transform(ST_PointOnSurface(geom), 4326))::numeric, 4),
               round(ST_X(ST_Transform(ST_PointOnSurface(geom), 4326))::numeric, 4)
        FROM analysis.hex_buildings WHERE bldg_count >= 10 AND p90_height_m IS NOT NULL
        ORDER BY p90_height_m DESC LIMIT 3""")
    network = sql(conn, f"""
        SELECT c.namelsad, sum(intersections), sum(dead_ends),
               round((sum(intersections) / sum(area_km2))::numeric, 1),
               round((100.0 * sum(dead_ends) / NULLIF(sum(dead_ends) + sum(intersections), 0))
                     ::numeric, 1),
               round((sum(street_km) / sum(area_km2))::numeric, 1)
        FROM analysis.hex_network x {county_join}
        GROUP BY 1 ORDER BY 1""")
    transit = sql(conn, """
        SELECT label, buildings_straight_line, buildings_network, buildings_total,
               round(pct_straight_line, 1), round(pct_network, 1), round(pct_overstated, 1)
        FROM analysis.transit_access_summary ORDER BY meters""")
    detour, = one(conn, """
        SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY net_m / eucl_m)::numeric, 2)
        FROM analysis.building_transit WHERE eucl_m > 50""")
    flood = sql(conn, """
        SELECT label, buildings, round(road_miles::numeric, 1), transit_stops, transit_routes,
               round(route_miles::numeric, 1) FROM analysis.flood_summary""")

    grid = sql(conn, """
        SELECT label, substations, round(transmission_mi::numeric, 1),
               round(subtransmission_mi::numeric, 1), round(other_mi::numeric, 1)
        FROM analysis.grid_flood_summary""")
    exposed, by_point = one(conn, "SELECT count(*), count(pos_class) "
                                  "FROM analysis.grid_flood_substations")
    top_subs = sql(conn, """
        SELECT COALESCE(name, 'Unnamed (' || COALESCE(location_label, 'location untagged') || ')'),
               COALESCE(operator, '-'),
               CASE WHEN is_floodway THEN 'yes' ELSE 'no' END,
               flood_access, bldg_half_mi,
               round(ST_Y(ST_Transform(geom, 4326))::numeric, 4),
               round(ST_X(ST_Transform(geom, 4326))::numeric, 4)
        FROM analysis.substation_pts WHERE flood_class = '100-yr'
        ORDER BY bldg_half_mi DESC, sub_id LIMIT 5""")
    fw_bldgs, fw_subs, fw_tx_mi = one(conn, """
        SELECT (SELECT count(*) FROM analysis.flood_buildings WHERE is_floodway),
               (SELECT count(*) FROM analysis.substation_pts WHERE is_floodway),
               (SELECT round((COALESCE(sum(floodway_m), 0) / 1609.344)::numeric, 1)
                FROM analysis.grid_flood_lines WHERE voltage_class = 'transmission')""")
    tags = one(conn, """
        SELECT (SELECT count(*) FILTER (WHERE voltage IS NULL) FROM core.substations),
               (SELECT count(*) FROM core.substations),
               (SELECT count(DISTINCT osm_id) FILTER (WHERE voltage IS NULL) FROM core.power_lines),
               (SELECT count(DISTINCT osm_id) FROM core.power_lines)""")

    L = ["# Analysis Results", "",
         f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `etl/08_analyses.py` from the SQL in "
         "`db/analysis/`. Results are tables in the `analysis` schema.", "",
         "## Sanity checks (each analysis returned results)", ""]
    L += table(["Check", "Value", "Result"],
               [(c, v, "PASS" if ok else "**FAIL**") for c, v, ok in checks], [False] * 3)
    if failures:
        L += ["", f"**{failures} of {len(checks)} checks failed.**"]
    L += ["",
          "## 1. Building density and character (`analysis.hex_buildings`)", "",
          f"{n_hex:,} hexagons, 500 m across. Buildings are placed in hexes by an interior point.", ""]
    L += table(["Area", "Hexes", "Buildings", "Buildings / km²", "Footprint coverage %",
                "Median of hex median heights (m)"], density, [False] + [True] * 5)
    L += ["", "Tallest hexes (90th-percentile building height, at least 10 buildings):", ""]
    L += table(["90th pct height (m)", "Buildings", "Lat", "Lon"], tallest)
    L += ["", "## 2. Transit walk access (`analysis.transit_access_summary`)", "",
          "Buildings within walking distance of a stop with weekday service, measured two ways. "
          "Straight-line buffers count buildings the street network doesn't actually reach in that "
          "distance.", ""]
    L += table(["Distance", "Straight line", "Network walk", "All buildings", "Straight line %",
                "Network %", "Straight line overstates by %"], transit, [False] + [True] * 6)
    L += ["", f"The median building's walk to its nearest stop is **{detour}×** the straight-line "
          "distance (buildings more than 50 m from a stop).", "",
          "## 3. Isochrones (`analysis.isochrones()`)", "",
          "Computed live. Each call returns the 5, 10 and 15-minute bands; times include all "
          "three.", ""]
    L += table(["Start", "Mode", "Seconds", "5 min km²", "10 min km²", "15 min km²"],
               [(n, m, f"{s:.2f}", f"{a5:.2f}", f"{a10:.2f}", f"{a15:.2f}")
                for n, m, s, a5, a10, a15 in bench], [False, False] + [True] * 4)
    L += ["", f"Slowest walk call {walk_max:.2f} s; slowest drive call {drive_max:.2f} s.", "",
          "## 4. Street network metrics (`analysis.hex_network`)", "",
          "Streets are drivable ways except `highway=service` (driveways, parking aisles, alleys).",
          ""]
    L += table(["Area", "Intersections", "Dead ends", "Intersections / km²", "Dead-end share %",
                "Street km / km²"], network, [False] + [True] * 5)
    L += ["", "## 5. Flood exposure (`analysis.flood_summary`)", "",
          "A building is exposed if its footprint touches the zone. Road miles are streets as in "
          "analysis 4 (drivable ways except `highway=service`: driveways, parking aisles, "
          "alleys), not counting bridges (elevated over the floodplain). Transit route miles do "
          "include river crossings such as the MetroLink bridges, because GTFS route shapes "
          "carry no bridge information. The 500-yr row includes the 100-yr zone.", ""]
    L += table(["Zone", "Buildings", "Road miles", "Transit stops", "Transit routes",
                "Route miles"], flood, [False] + [True] * 5)
    L += ["", "## 6. Grid flood exposure (`analysis.grid_flood_summary`)", "",
          "OpenStreetMap power lines and substations (`etl/11_power.py`). Line miles are over "
          "land: spans over rivers and lakes are left out, as are substation busbars and bays. "
          "Transmission is 138 and 345 kV, 34.5 kV is subtransmission, Other is distribution and "
          "lines with no voltage tag. A substation counts if any part of its yard touches a zone "
          "(highest-risk class wins). The 500-yr row includes the 100-yr zone.", ""]
    L += table(["Zone", "Substations", "Transmission mi", "34.5 kV mi", "Other / untagged mi"],
               grid, [False] + [True] * 4)
    L += ["", f"{exposed} substations touch a zone; {by_point} do if only the yard's interior "
          f"point is tested ({exposed - by_point} fewer). Within the 100-yr zone, FEMA's "
          f"Regulatory Floodway (high-velocity channel) touches **{fw_subs}** substations, "
          f"**{fw_tx_mi} mi** of transmission line, and **{fw_bldgs:,}** buildings.", "",
          f"Voltage tags: {tags[0]} of {tags[1]} substations and {tags[2]} of {tags[3]} line ways "
          "have none.", "",
          "100-yr substations with the most buildings within 1/2 mile (nearby buildings, not "
          "customers served):", ""]
    L += table(["Substation", "Operator", "Floodway", "100-yr road access",
                "Buildings within 1/2 mi", "Lat", "Lon"], top_subs,
               [False, False, False, False, True, True, True])
    L += ["", "## 7. Flood-disrupted crew & road access (`analysis.flood_access_summary`)", "",
          "A rough screen (`db/analysis/08_flood_access.sql`), assuming the whole 100-year "
          "floodplain floods at once. Every drivable road segment (except bridges) with more than "
          "10 m inside the zone is removed. Then each building or substation is checked: can it "
          "still reach the main dry road network? Places already cut off before the flood aren't "
          "counted. The biggest cut-off pockets are Meramec/Eureka, Coldwater Creek and the Missouri "
          "bottoms. OSM bridge tags sometimes cover only the river span, not the raised approach "
          "roads, so read the building counts as an upper bound.", ""]
    n_100yr_subs = next((r[1] for r in grid if r[0] == "100-yr"), 0)
    L += table(["Measure", "Value"], [
        ("Blocked drivable edges (>10 m in 100-yr zone)", f"{blocked_edges:,} ({blocked_mi} mi)"),
        ("Dry-land buildings isolated from main road network", f"{iso_bldgs:,}"),
        ("100-yr substations with severed road access", f"{subs_sev} of {n_100yr_subs}"),
        ("Dry-land substations isolated by flooded approach roads", f"{subs_dry_iso}"),
    ], [False, True])
    L += ["", "## Method notes",
          "- **Network distance** to transit comes from one `pgr_dijkstraCost` run from a virtual "
          "source joined to every stop. Buildings snap to the nearest walkable edge and take the "
          "shorter way to either end, plus the snap offset.",
          "- **Isochrones** use `pgr_dijkstraCost` rather than `pgr_drivingDistance`, which was "
          "about 15× slower for a 15-minute drive on pgRouting 4.0.1. Bands are concave hulls "
          "(`ST_ConcaveHull`, 0.2) of the reached vertices, smoothed by 25 m (walk) or 75 m (drive).",
          "- **Drive times** are free-flow, with no traffic or turn penalties.",
          "- **Hex areas** include water (the Mississippi and Missouri rivers), so river hexes show "
          "low densities.", ""]

    out = REPO / "docs" / "analysis-results.md"
    out.write_text("\n".join(L), encoding="utf-8")
    log(f"wrote {out.relative_to(REPO)}; {failures} failing check(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    t0 = time.time()
    rc = main()
    log(f"done in {time.time() - t0:.0f}s")
    sys.exit(rc)
