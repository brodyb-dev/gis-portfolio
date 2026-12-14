"""Check the running web services (M5) and write docs/serving-check.md.

Start the services first (scripts/start.ps1), then in another shell:

    .venv\\Scripts\\python scripts\\m5_verify.py

To check the deployed site instead (docs/deploy.md), give its address. Tiles and the API are
then reached through Caddy at /tiles and /api, and the report goes to docs/serving-check-live.md:

    .venv\\Scripts\\python scripts\\m5_verify.py --base-url https://atlas.example.com

In that mode the CORS and database-role checks are replaced by checks that only make sense on
the server: same-origin paths, tile cache headers for Cloudflare, deep links and the API docs.
(The database isn't reachable from outside, by design, so the role probes can't run.)

Exit status 1 if any check fails. Isochrone timings are only meaningful on a fresh API start,
because the API caches responses; calls answered from the cache are marked and don't count.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from pathlib import Path

import psycopg
import requests
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
load_dotenv(REPO / ".env")
TILES = os.getenv("TILES_URL", "http://127.0.0.1:7800")
API = os.getenv("API_URL", "http://127.0.0.1:8000")
ORIGIN = "http://localhost:5173"
TILE_LIMIT_S = 2.0
WALK_LIMIT_S = 3.0  # a 15-minute walk isochrone must come back in under 3 s

EXPECTED_LAYERS = {
    "core.study_boundary", "core.counties", "core.buildings", "core.roads", "core.rail_lines",
    "core.transit_stops", "core.transit_routes", "core.flood_zones", "core.hydro_areas",
    "core.hydro_lines", "core.flood_levees", "core.cso_area", "core.urban_drainage",
    "core.flood_z", "core.roads_z",
    "basemap.hydro_context", "basemap.parks", "basemap.places", "basemap.landmarks",
    "basemap.road_labels", "basemap.river_labels",
    "analysis.hex_buildings", "analysis.hex_network",
    "analysis.hex_transit", "analysis.building_transit", "analysis.flood_buildings",
    "analysis.flood_roads", "analysis.flood_stops", "qc.net_dead_ends",
    "core.power_lines", "analysis.grid_flood_lines", "analysis.substation_pts",
    "analysis.grid_flood_substations", "qc.grid_findings",
    "qc.net_unnoded_crossings", "qc.net_overlaps", "qc.net_islands", "qc.net_oneway_traps",
}
# Layers drawn only when zoomed in; test them at zoom 14 instead of 10.
DENSE = {"core.buildings", "core.roads", "analysis.building_transit", "analysis.flood_buildings"}
DOWNTOWN = (-90.1925, 38.6310)
FLOODPLAIN = (-90.3092, 38.6643)  # River des Peres, University City: a cluster of flood-exposed buildings
ISO_POINTS = [  # same points as etl/08_analyses.py
    ("Downtown St. Louis", -90.1925, 38.6310),
    ("Central West End", -90.2610, 38.6440),
    ("Clayton", -90.3240, 38.6490),
    ("Florissant", -90.3224, 38.7892),
    ("Kirkwood", -90.4068, 38.5834),
]


def tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def timed_get(url: str, **kw):
    t = time.perf_counter()
    r = requests.get(url, timeout=60, **kw)
    return r, time.perf_counter() - t


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return out + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def transit_gap_text(d: dict) -> str:
    """One distance from /stats/transit-access as plain text, e.g.
    '1/4 mile: 42.5% vs. 28.9% (13.6 pts; 32.1% of buffer buildings can't walk there)'."""
    straight, network = d["straight_line"]["pct"], d["network"]["pct"]
    return (f"{d['label']}: {straight}% vs. {network}% ({straight - network:.1f} pts; "
            f"{d['pct_overstated']}% of buffer buildings can't walk there)")


def role_is_read_only(role: str, var: str) -> tuple[bool, str]:
    """The role can't read raw data or create anything."""
    conn = psycopg.connect(host=os.getenv("PGHOST", "localhost"), port=os.getenv("PGPORT", "5432"),
                           dbname=os.getenv("PGDATABASE", "stl_gis"), user=role,
                           password=os.getenv(var), autocommit=True)
    denied = []
    for stmt in ("SELECT 1 FROM raw.roads LIMIT 1", "CREATE TABLE public.m5_probe (x int)",
                 "DELETE FROM core.study_boundary WHERE false"):
        try:
            conn.execute(stmt)
        except psycopg.errors.InsufficientPrivilege:
            denied.append(True)
        except psycopg.errors.UndefinedTable:
            denied.append(True)  # can't even see it
        else:
            denied.append(False)
    conn.close()
    return all(denied), f"{sum(denied)} of {len(denied)} write/raw probes denied"


def live_site_checks(base_url: str, tile_headers) -> list[tuple[str, str, bool]]:
    """Checks for the deployed site (Caddy in front of everything); see docs/deploy.md."""
    checks = []
    cache = tile_headers.get("Cache-Control", "none")
    cdn = tile_headers.get("cf-cache-status")  # only present behind Cloudflare
    checks.append(("Tiles carry a long Cache-Control for Cloudflare (s-maxage)",
                   cache + (f"; Cloudflare: {cdn}" if cdn else ""), "s-maxage" in cache))
    page = requests.get(f"{base_url}/flood", timeout=30)
    checks.append(("A deep link (/flood) serves the site, not a 404",
                   f"{page.status_code} {page.headers.get('Content-Type', '')}",
                   page.ok and 'id="root"' in page.text))
    spec = requests.get(f"{base_url}/api/openapi.json", timeout=30)
    checks.append(("The API docs load under /api (/api/openapi.json)", str(spec.status_code),
                   spec.ok and "/isochrone" in spec.json().get("paths", {})))
    return checks


def main(base_url: str | None = None) -> int:
    """Run every check. base_url is the deployed site's address; None checks the local services."""
    live = base_url is not None
    if live:
        base_url = base_url.rstrip("/")
        tiles, api = f"{base_url}/tiles", f"{base_url}/api"
    else:
        tiles, api = TILES, API
    checks: list[tuple[str, str, bool]] = []
    L: list[str] = []

    # --- pg_tileserv ----------------------------------------------------------------------
    index, _ = timed_get(f"{tiles}/index.json")
    published = set(index.json())
    missing, extra = EXPECTED_LAYERS - published, published - EXPECTED_LAYERS
    checks.append(("pg_tileserv publishes exactly the planned layers",
                   f"{len(published & EXPECTED_LAYERS)} of {len(EXPECTED_LAYERS)}; "
                   f"missing {sorted(missing) or 'none'}, extra {sorted(extra) or 'none'}",
                   not missing and not extra))

    rows, slow, empty = [], [], []
    tile_headers = {}
    for layer in sorted(published & EXPECTED_LAYERS):
        z = 14 if layer in DENSE else 10
        lon, lat = FLOODPLAIN if layer.startswith("analysis.flood") and z == 14 else DOWNTOWN
        x, y = tile_xy(lon, lat, z)
        r, s = timed_get(f"{tiles}/{layer}/{z}/{x}/{y}.pbf")
        if r.status_code != 200 or not r.content:
            empty.append(layer)
        else:
            tile_headers = r.headers  # a successful tile, for the cache-header check
        if s > TILE_LIMIT_S:
            slow.append(layer)
        rows.append((f"`{layer}`", f"{z}/{x}/{y}", r.status_code, f"{len(r.content) / 1024:,.0f}",
                     f"{s:.2f}"))
    checks.append(("Every layer returns a non-empty tile", f"{len(rows) - len(empty)} of {len(rows)}"
                   + (f" (empty: {', '.join(empty)})" if empty else ""), not empty))
    checks.append((f"Every sample tile renders in under {TILE_LIMIT_S:.0f} s",
                   f"slowest {max(float(r[4]) for r in rows):.2f} s", not slow))
    if not live:  # on the server the site and tiles share one origin, so CORS doesn't apply
        cors = requests.get(f"{tiles}/index.json", headers={"Origin": ORIGIN}, timeout=10).headers
        checks.append(("pg_tileserv allows the website origin (CORS)",
                       cors.get("Access-Control-Allow-Origin", "none"),
                       cors.get("Access-Control-Allow-Origin") in (ORIGIN, "*")))
    tile_rows = rows

    # --- API ------------------------------------------------------------------------------
    health, _ = timed_get(f"{api}/health")
    checks.append(("API health", f"{health.status_code} {health.json().get('status')}",
                   health.ok and health.json().get("status") == "ok"))

    flood = requests.get(f"{api}/stats/flood", timeout=30).json()["zones"]
    zones = {z["zone"]: z for z in flood}
    has_both = any(k.startswith("100") for k in zones) and any(k.startswith("500") for k in zones)
    checks.append(("/stats/flood has buildings and road miles for the 100-yr and 500-yr zones",
                   ", ".join(f"{z['zone']}: {z['buildings']:,} bldgs, "
                                              f"{z['road_miles']} mi" for z in flood),
                   has_both and all(z["buildings"] > 0 and z["road_miles"] > 0 for z in flood)))

    grid = requests.get(f"{api}/stats/grid-flood", timeout=30)
    grid_zones = grid.json().get("zones", []) if grid.ok else []
    checks.append(("/stats/grid-flood has substations and line miles per zone and the top 5",
                   f"{grid.status_code}; " + ", ".join(
                       f"{z['zone']}: {z['substations']} subs, {z['transmission_mi']} mi"
                       for z in grid_zones),
                   grid.ok and len(grid_zones) == 4 and len(grid.json().get("top_substations", [])) == 5
                   and all(z["substations"] > 0 for z in grid_zones)))

    transit = requests.get(f"{api}/stats/transit-access", timeout=60).json()
    ok = all(d["straight_line"]["pct"] > d["network"]["pct"] > 0 for d in transit["distances"])
    checks.append(("/stats/transit-access has both measures and the difference",
                   "; ".join(transit_gap_text(d) for d in transit["distances"]), ok))

    bldg = requests.get(f"{api}/stats/buildings", timeout=60).json()["areas"]
    net = requests.get(f"{api}/stats/network", timeout=60).json()
    checks.append(("/stats/buildings and /stats/network return the City and County metrics "
                   "and QC counts",
                   f"{sum(a['buildings'] for a in bldg):,} buildings in {len(bldg)} areas; "
                   f"{net['metrics']['intersections']:,} intersections; "
                   f"{net['qc']['near_misses']:,} near misses",
                   len(bldg) == 2 and net["metrics"]["intersections"] > 0))

    iso_rows, walk_times, slow_walk = [], [], []
    for name, lon, lat in ISO_POINTS:
        for mode in ("walk", "drive"):
            r, s = timed_get(f"{api}/isochrone", params={"lon": lon, "lat": lat, "mode": mode,
                                                        "minutes": "5,10,15"})
            d = r.json()
            areas = {f["properties"]["minutes"]: f["properties"]["area_km2"] for f in d["features"]}
            valid = (r.ok and len(d["features"]) == 3 and
                     all(f["geometry"]["type"] in ("Polygon", "MultiPolygon") for f in d["features"])
                     and areas[5] < areas[10] < areas[15])
            if mode == "walk" and not d["cached"]:
                walk_times.append(s)
                if s > WALK_LIMIT_S or not valid:
                    slow_walk.append(name)
            iso_rows.append((name, mode, f"{s:.2f}", "yes" if d["cached"] else "no",
                             d["snap_distance_m"], areas[5], areas[10], areas[15],
                             "ok" if valid else "BAD"))
    checks.append(("Isochrones return 3 nested polygons at every test point",
                   f"{sum(r[-1] == 'ok' for r in iso_rows)} of {len(iso_rows)}",
                   all(r[-1] == "ok" for r in iso_rows)))
    checks.append((f"15-min walk isochrone over HTTP in under {WALK_LIMIT_S:.0f} s",
                   f"slowest {max(walk_times):.2f} s over {len(walk_times)} uncached calls"
                   if walk_times else "every call was cached; restart the API and rerun",
                   bool(walk_times) and not slow_walk))
    again, s = timed_get(f"{api}/isochrone", params={"lon": ISO_POINTS[2][1],
                                                    "lat": ISO_POINTS[2][2], "mode": "drive"})
    checks.append(("A repeated drive request is served from the cache",
                   f"cached={again.json()['cached']}, {s * 1000:.0f} ms",
                   again.json()["cached"] and s < 0.5))

    bad = [("outside the study area", {"lon": -91.5, "lat": 38.6}, 400),
           # Inside the bounding box but across the river in Illinois: only the boundary test catches it.
           ("East St. Louis, IL (inside bbox, outside counties)", {"lon": -90.15, "lat": 38.62}, 400),
           # Missouri River bottoms north of Spanish Lake: inside the County, ~2.1 km from the nearest
           # main-network street (checked with the API's SNAP_SQL; 420 m inside the county line).
           ("more than 400 m from a street", {"lon": -90.30, "lat": 38.884}, 400),
           ("unknown mode", {"lon": -90.3, "lat": 38.6, "mode": "bike"}, 422),
           ("drive longer than 30 min", {"lon": -90.3, "lat": 38.6, "mode": "drive",
                                         "minutes": "45"}, 422),
           ("non-numeric minutes", {"lon": -90.3, "lat": 38.6, "minutes": "five"}, 422)]
    codes = [(label, requests.get(f"{api}/isochrone", params=p, timeout=30).status_code, want)
             for label, p, want in bad]
    checks.append(("Bad isochrone requests get a clear 4xx error",
                   ", ".join(f"{l}: {c}" for l, c, _ in codes), all(c == w for _, c, w in codes)))
    if live:
        checks += live_site_checks(base_url, tile_headers)
    else:
        cors = requests.get(f"{api}/health", headers={"Origin": ORIGIN}, timeout=10).headers
        checks.append(("API allows the website origin (CORS)",
                       cors.get("access-control-allow-origin", "none"),
                       cors.get("access-control-allow-origin") == ORIGIN))
        for role, var in (("tiles_reader", "TILES_DB_PASSWORD"), ("api_reader", "API_DB_PASSWORD")):
            ok, detail = role_is_read_only(role, var)
            checks.append((f"`{role}` is read-only and can't see raw data", detail, ok))

    # --- report ---------------------------------------------------------------------------
    passed = sum(c[2] for c in checks)
    where = (f"the deployed site at {base_url} (pg_tileserv at {tiles}, API at {api})" if live else
             f"services started by `scripts/start.ps1` (pg_tileserv at {tiles}, API at {api})")
    L += ["# Serving Check" + (" (live site)" if live else ""), "",
          f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `scripts/m5_verify.py` against the "
          f"{where}.", "",
          "## Checks", ""]
    L += table(["Check", "Value", "Result"], [(n, v, "PASS" if ok else "FAIL") for n, v, ok in checks])
    L += ["", f"**{passed} of {len(checks)} checks pass.**", "",
          "## Vector tile layers (pg_tileserv)", "",
          "One sample tile per layer over downtown St. Louis (flood buildings over the River des Peres "
          "in University City). Dense layers are tested at zoom 14, where the web maps start drawing them.",
          ""]
    L += table(["Layer", "Tile z/x/y", "HTTP", "KB", "Seconds"], tile_rows)
    tile_base = tiles if live else "http://localhost:7800"
    L += ["", f"Tile URL pattern: `{tile_base}/{{layer}}/{{z}}/{{x}}/{{y}}.pbf`. "
          "Layer metadata (properties, bounds) is at `/{layer}.json`.", "",
          "## Isochrones (API)", "",
          "`GET /isochrone?lon=..&lat=..&mode=walk|drive&minutes=5,10,15`. Seconds are measured "
          "by this script over HTTP and include JSON encoding. The API caches the last "
          "256 responses by snapped start vertex.", ""]
    L += table(["Start", "Mode", "Seconds", "Cached", "Snap m", "5 min km²", "10 min km²",
                "15 min km²", "Shape"], iso_rows)
    L += ["", "## Endpoints", "",
          "| Endpoint | Returns |", "|---|---|",
          "| `GET /isochrone` | GeoJSON FeatureCollection, one polygon per band (largest first), "
          "plus the snapped `start` point |",
          "| `GET /stats/flood` | Buildings, road miles and transit exposed per FEMA zone |",
          "| `GET /stats/grid-flood` | Substations and power line miles per FEMA zone, and the "
          "100-yr substations with the most buildings nearby |",
          "| `GET /stats/transit-access` | Straight-line vs. network access at 1/4 and 1/2 mile, "
          "and the median detour ratio |",
          "| `GET /stats/buildings` | Buildings, density, coverage and median height for City and "
          "County |",
          "| `GET /stats/network` | Street network metrics and network QC finding counts |",
          "| `GET /health` | `{\"status\": \"ok\"}` when the database answers |",
          "| `GET /docs` | Interactive API docs (FastAPI) |", ""]
    out = REPO / "docs" / ("serving-check-live.md" if live else "serving-check.md")
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {out.relative_to(REPO)}; {passed} of {len(checks)} checks pass")
    for n, v, ok in checks:
        if not ok:
            print(f"  FAIL: {n}: {v}")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check the map services and write a report.")
    parser.add_argument("--base-url", help="check a deployed site instead of the local services, "
                                           "e.g. https://atlas.example.com")
    sys.exit(main(parser.parse_args().base_url))
