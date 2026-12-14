"""Compare OSM power lines with the federal HIFLD transmission lines and write docs/hifld-check.md.

HIFLD (Homeland Infrastructure Foundation-Level Data) maps U.S. transmission lines. This script
downloads the HIFLD lines in the study area's bounding box, clips them to the study boundary and
measures how much of their length lies within 60 m of an OpenStreetMap line in core.power_lines
(etl/11_power.py). It's a completeness check for the OSM data. HIFLD is not loaded into `core`
and isn't drawn on any map.

    .venv\\Scripts\\python scripts\\hifld_check.py

The download is cached in data/raw/hifld/ (delete that folder to fetch it again). The database
is only read. Exit status 1 if no HIFLD line falls in the study area.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "etl"))  # reuse the ETL helpers (settings, download, DB)
from common import RAW_DIR, USER_AGENT, arcgis_fetch, connect, log, sql, study_bbox_4326  # noqa: E402

LAYER_URL = ("https://services1.arcgis.com/Hp6G80Pky0om7QvQ/arcgis/rest/services/"
             "Electric_Power_Transmission_Lines/FeatureServer/0")
FIELDS = "OBJECTID,VOLTAGE,VOLT_CLASS,OWNER,STATUS"
CACHE = RAW_DIR / "hifld"
NEAR_M = 60  # an HIFLD line counts as matched where it is within this distance of an OSM line
REPORT = REPO / "docs" / "hifld-check.md"

# Load the GeoJSON features (lon/lat), cut them to the study boundary, then measure the length
# within NEAR_M of the OSM lines. Run once for all OSM lines and once for OSM transmission only.
MATCH_SQL = """
WITH f AS (
    SELECT (e->'properties'->>'VOLT_CLASS') AS volt_class,
           ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(e->'geometry'), 4326), 26915) AS g
    FROM jsonb_array_elements(%(fc)s::jsonb -> 'features') e
    WHERE e->'geometry' IS NOT NULL
),
hifld AS (  -- HIFLD lines inside the study boundary
    SELECT f.volt_class, ST_CollectionExtract(ST_Intersection(f.g, b.geom), 2) AS g
    FROM f JOIN core.study_boundary b ON ST_Intersects(f.g, b.geom)
),
osm AS (
    SELECT ST_Union(ST_Buffer(geom, %(near)s)) AS g FROM core.power_lines
    WHERE %(all_osm)s OR voltage_class = 'transmission'
)
SELECT COALESCE(h.volt_class, 'not given') AS volt_class,
       sum(ST_Length(h.g)) AS hifld_m,
       sum(ST_Length(ST_Intersection(h.g, osm.g))) AS matched_m
FROM hifld h CROSS JOIN osm
GROUP BY ROLLUP (COALESCE(h.volt_class, 'not given'))  -- one row per class, then a total row
ORDER BY 1 NULLS LAST
"""


def layer_date() -> str:
    """The layer's last data edit date (YYYY-MM-DD), from the service metadata."""
    r = requests.get(LAYER_URL, params={"f": "json"}, timeout=60, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    ms = (r.json().get("editingInfo") or {}).get("dataLastEditDate")
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d") if ms else "unknown"


def match_rows(conn, fc_text: str, all_osm: bool) -> list[tuple[str, float, float]]:
    """(HIFLD voltage class, HIFLD meters, meters within NEAR_M of OSM); the last row is the total."""
    rows = sql(conn, MATCH_SQL, {"fc": fc_text, "near": NEAR_M, "all_osm": all_osm})
    return [("All HIFLD lines" if i == len(rows) - 1 else cls, m, matched)
            for i, (cls, m, matched) in enumerate(rows)]


def share(matched_m: float, total_m: float) -> float:
    """Matched share in percent, one decimal."""
    return round(100 * matched_m / total_m, 1) if total_m else 0.0


def table(rows: list[tuple[str, float, float]]) -> list[str]:
    """Markdown table: HIFLD class, HIFLD miles, matched miles, matched %."""
    out = ["| HIFLD voltage class | HIFLD mi | Within 60 m of OSM mi | Share % |", "|---|--:|--:|--:|"]
    for cls, m, matched in rows:
        out.append(f"| {cls} | {m / 1609.344:.1f} | {matched / 1609.344:.1f} | {share(matched, m)} |")
    return out


def main() -> int:
    conn = connect()
    # Make the session read-only. (connect() uses autocommit, so conn.read_only alone wouldn't apply.)
    conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    data_date = layer_date()
    merged = arcgis_fetch(LAYER_URL, FIELDS, CACHE, study_bbox_4326(conn, buffer_m=1000),
                          max_offset=None)  # no generalization: the 60 m test needs the real lines
    fc_text = merged.read_text(encoding="utf-8")
    n_features = len(json.loads(fc_text)["features"])

    all_rows = match_rows(conn, fc_text, all_osm=True)
    tx_rows = match_rows(conn, fc_text, all_osm=False)
    # With no line in the study area, ROLLUP still returns its total row, with NULL (None) sums.
    if not all_rows or not all_rows[-1][1]:
        log("no HIFLD line length inside the study boundary; check the download")
        return 1
    _, total_m, matched_m = all_rows[-1]
    headline = share(matched_m, total_m)
    log(f"HIFLD {total_m / 1609.344:.1f} mi in the study area; {headline}% within {NEAR_M} m of OSM")

    lines = [
        "# HIFLD Check", "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} by `scripts/hifld_check.py`.", "",
        "How complete are the OpenStreetMap power lines? This compares them with the federal HIFLD "
        "Electric Power Transmission Lines layer. HIFLD is used only for this check: it isn't "
        "loaded into `core` or drawn on a map.", "",
        "| Item | Value |", "|---|---|",
        f"| HIFLD layer | {LAYER_URL} |",
        f"| HIFLD data last edited | {data_date} |",
        "| License | None stated on the layer. HIFLD Open is published by the U.S. Department of "
        "Homeland Security for public use. |",
        f"| HIFLD features in the bounding box | {n_features} |",
        f"| HIFLD line length in the study area | {total_m / 1609.344:.1f} mi |",
        f"| Share within {NEAR_M} m of any OSM power line | **{headline}%** |",
        f"| Share within {NEAR_M} m of an OSM transmission line (100 kV and up) "
        f"| {share(tx_rows[-1][2], tx_rows[-1][1])}% |", "",
        "## Against all OSM power lines", "", *table(all_rows), "",
        "## Against OSM transmission lines only (100 kV and up)", "",
        "OSM lines with no voltage tag are left out here, so this share is lower.", "",
        *table(tx_rows), "",
        "## Method", "",
        f"- HIFLD lines are downloaded for the study area's bounding box plus 1 km, without "
        f"server-side generalization, and cut to the study boundary in EPSG:26915.",
        f"- A stretch of HIFLD line counts as matched where it lies within {NEAR_M} m of an OSM "
        "line. The tolerance allows for the two sources digitizing the same line some meters apart.",
        "- OSM lines are `core.power_lines` from `etl/11_power.py` (busbars, bays and disused lines "
        "already left out).", "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    log(f"wrote {REPORT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
