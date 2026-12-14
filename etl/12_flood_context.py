"""12 - Context layers explaining why central St. Louis looks dry on the FEMA map.

Three public datasets, all clipped to the study area in EPSG:26915:
  core.flood_levees    FEMA NFHL layer 23 (S_Levee): the 11-mile downtown riverfront floodwall
                       plus County levees (Chesterfield, Valley Park, Earth City, Howard Bend).
  core.cso_area        Missouri DNR WASTE_CSO_AREAS: the Metropolitan St. Louis Sewer District
                       combined-sewer basin, where historic creeks were buried underground.
  core.urban_drainage  Non-regulatory topographic drainage screening inside the combined-sewer
                       basin, derived from USGS 3DEP bare-earth LiDAR (15 m grid) via
                       Priority-Flood depression filling (Barnes et al. 2014) and D8 routing.
                       Shows where surface runoff collects from ground elevation alone; does
                       not model underground pipes or inlets.
"""
from __future__ import annotations

import heapq
import math
import struct
import time
from collections import deque
from pathlib import Path

import numpy as np
import requests
from shapely import contains_xy, from_wkb, prepare

from common import (RAW_DIR, SRID, USER_AGENT, arcgis_fetch, connect, ensure_schemas, log,
                    main_guard, ogr_to_pg, sql, study_bbox_4326)

LEVEE_LAYER = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/23"
LEVEE_FIELDS = "OBJECTID,DFIRM_ID,LEVEE_NM,LEVEE_TYP,WTR_NM,USACE_LEV"
CSO_LAYER = "https://gis.dnr.mo.gov/host/rest/services/waste/CSO_Areas/MapServer/0"
CSO_FIELDS = "OBJECTID,CA_NAME"
DEM_EXPORT = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"

CELL_M = 15                 # 15 m grid resampled from USGS 3DEP 1 m bare-earth LiDAR
DEM_BUFFER_M = 1500         # buffer past CSO so upland County basins enter cleanly
SQMI_TO_KM2 = 2.589988
MIN_DRAINAGE_KM2 = 0.2 * SQMI_TO_KM2   # 0.20 sq mi (~0.52 km2): valley-scale paths, not street gutters
PRIMARY_KM2 = 0.8 * SQMI_TO_KM2        # 0.80 sq mi (~2.07 km2): primary drainage valleys
FLAT_EPS = 1e-4             # minimal monotonic slope (m) across Priority-Flood filled flats

# 8 neighbors (dr, dc) and inverse step distance for steepest-descent D8.
DIRS = ((-1, 0, 1.0), (-1, 1, 1 / math.sqrt(2)), (0, 1, 1.0), (1, 1, 1 / math.sqrt(2)),
        (1, 0, 1.0), (1, -1, 1 / math.sqrt(2)), (0, -1, 1.0), (-1, -1, 1 / math.sqrt(2)))


def _read_f32_tiff(path: Path, expected_bbox: tuple[int, int, int, int] | None = None) -> np.ndarray:
    """Read an uncompressed 32-bit float GeoTIFF (stripped or tiled) into a 2D float32 array."""
    buf = path.read_bytes()
    if buf[:2] not in (b"II", b"MM"):
        raise RuntimeError(f"Not a TIFF file (starts with {buf[:16]!r}): {path}")
    endian = "<" if buf[:2] == b"II" else ">"
    magic, ifd_off = struct.unpack(endian + "HI", buf[2:8])
    if magic != 42:
        raise RuntimeError(f"Unsupported TIFF magic {magic} in {path}")
    n_entries = struct.unpack(endian + "H", buf[ifd_off:ifd_off + 2])[0]
    type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 12: 8}
    type_fmts = {1: "B", 3: "H", 4: "I", 12: "d"}
    tags: dict[int, object] = {}
    for i in range(n_entries):
        off = ifd_off + 2 + i * 12
        tag, typ, cnt, val_off = struct.unpack(endian + "HHII", buf[off:off + 12])
        sz = type_sizes.get(typ, 1) * cnt
        raw = buf[off + 8:off + 12] if sz <= 4 else buf[val_off:val_off + sz]
        if typ in type_fmts:
            vals = struct.unpack(endian + f"{cnt}{type_fmts[typ]}", raw[:sz])
            tags[tag] = vals[0] if cnt == 1 else vals
    w, h = int(tags[256]), int(tags[257])
    if tags.get(259, 1) != 1 or tags.get(258) != 32 or tags.get(339, 1) != 3:
        raise RuntimeError(f"Expected uncompressed float32 TIFF in {path}")
    if expected_bbox is not None and 33550 in tags and 33922 in tags:
        scale = tags[33550]
        tie = tags[33922]
        xmin, _ymin, _xmax, ymax = expected_bbox
        if (abs(scale[0] - CELL_M) > 0.01 or abs(scale[1] - CELL_M) > 0.01
                or abs(tie[3] - xmin) > 0.01 or abs(tie[4] - ymax) > 0.01):
            raise RuntimeError(f"Unexpected GeoTIFF georeference in {path}: scale={scale[:2]} tie={tie[3:5]}")
    if 273 in tags:
        offs = tags[273] if isinstance(tags[273], tuple) else (tags[273],)
        cnts = tags[279] if isinstance(tags[279], tuple) else (tags[279],)
        raw = b"".join(buf[o:o + c] for o, c in zip(offs, cnts))
        return np.frombuffer(raw, dtype=endian + "f4").reshape((h, w)).copy()
    tw, th = int(tags[322]), int(tags[323])
    offs = tags[324] if isinstance(tags[324], tuple) else (tags[324],)
    cnts = tags[325] if isinstance(tags[325], tuple) else (tags[325],)
    nx = (w + tw - 1) // tw
    ny = (h + th - 1) // th
    out = np.empty((ny * th, nx * tw), dtype=np.float32)
    for idx, (o, c) in enumerate(zip(offs, cnts)):
        ty, tx = divmod(idx, nx)
        out[ty * th:(ty + 1) * th, tx * tw:(tx + 1) * tw] = np.frombuffer(
            buf[o:o + c], dtype=endian + "f4").reshape((th, tw))
    return out[:h, :w].copy()


def fetch_dem(bbox_26915: tuple[int, int, int, int]) -> tuple[np.ndarray, int, int]:
    """Download and cache a USGS 3DEP float32 GeoTIFF covering bbox_26915 at CELL_M resolution."""
    xmin, ymin, xmax, ymax = bbox_26915
    w = (xmax - xmin) // CELL_M
    h = (ymax - ymin) // CELL_M
    dest = RAW_DIR / "dem" / f"cso_3dep_{CELL_M}m_{xmin}_{ymin}_{xmax}_{ymax}.tif"
    if dest.exists() and dest.stat().st_size > 0:
        log(f"cached: {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        log(f"downloading USGS 3DEP DEM ({w}x{h} @ {CELL_M} m)")
        r = requests.get(
            DEM_EXPORT,
            params={
                "bbox": f"{xmin},{ymin},{xmax},{ymax}",
                "bboxSR": SRID, "imageSR": SRID,
                "size": f"{w},{h}",
                "format": "tiff", "pixelType": "F32",
                "interpolation": "RSP_BilinearInterpolation",
                "f": "image",
            },
            timeout=180,
            headers={"User-Agent": USER_AGENT},
        )
        r.raise_for_status()
        if r.content[:2] not in (b"II", b"MM"):
            raise RuntimeError(f"3DEP export did not return a TIFF: {r.text[:200]}")
        tmp = dest.with_suffix(".tif.part")
        tmp.write_bytes(r.content)
        tmp.replace(dest)
        log(f"saved {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    return _read_f32_tiff(dest, bbox_26915), xmin, ymax


def priority_flood_fill(dem: np.ndarray, outlets: np.ndarray | None = None) -> np.ndarray:
    """Barnes et al. (2014) Priority-Flood with minimal epsilon gradient for pit-free D8.

    `outlets` marks open-water / levee-protected sink cells (Mississippi River, open River des
    Peres channel, riverfront levee zones) as free drainage boundaries so gravity routing does
    not pool artificially sideways behind the raised 11-mile floodwall.
    """
    t0 = time.time()
    h, w = dem.shape
    filled = dem.astype(np.float64, copy=True)
    # St. Louis elevations sit ~115-220 m NAVD88; reject <= 1 m (0.0 m voids / bilinear smears).
    valid = np.isfinite(filled) & (filled > 1.0) & (filled < 10000.0)
    visited = ~valid
    heap: list[tuple[float, int, int]] = []
    pit: deque[tuple[float, int, int]] = deque()

    # Seed the priority queue with valid grid-edge cells and outlet-mask cells.
    seed = np.zeros((h, w), dtype=bool)
    seed[0, :] = seed[-1, :] = seed[:, 0] = seed[:, -1] = True
    if outlets is not None:
        seed |= outlets
    seed &= valid
    sr, sc = np.nonzero(seed)
    visited[sr, sc] = True
    for r, c in zip(sr.tolist(), sc.tolist()):
        heapq.heappush(heap, (float(filled[r, c]), r, c))

    nbrs = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))
    heappop = heapq.heappop
    heappush = heapq.heappush
    pit_pop = pit.popleft
    pit_push = pit.append

    while heap or pit:
        z, r, c = pit_pop() if pit else heappop(heap)
        for dr, dc in nbrs:
            nr, nc = r + dr, c + dc
            if 0 <= nr < h and 0 <= nc < w and not visited[nr, nc]:
                visited[nr, nc] = True
                nz = float(filled[nr, nc])
                if nz <= z:
                    nz = z + FLAT_EPS
                    filled[nr, nc] = nz
                    pit_push((nz, nr, nc))
                else:
                    heappush(heap, (nz, nr, nc))

    log(f"Priority-Flood filled {h}x{w} DEM in {time.time() - t0:.1f}s")
    return filled


def d8_flow_and_accum(filled: np.ndarray, outlets: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Compute D8 receiver index (-1 = outlet) and upstream contributing cell count."""
    t0 = time.time()
    h, w = filled.shape
    n = h * w
    best_slope = np.zeros((h, w), dtype=np.float64)
    recv = np.full((h, w), -1, dtype=np.int32)
    valid = np.isfinite(filled) & (filled > 1.0) & (filled < 10000.0)

    # Interior non-outlet cells check all 8 neighbors via vectorized numpy slices.
    center = filled[1:-1, 1:-1]
    c_valid = valid[1:-1, 1:-1] if outlets is None else (valid[1:-1, 1:-1] & ~outlets[1:-1, 1:-1])
    rows = np.arange(1, h - 1, dtype=np.int32)[:, None]
    cols = np.arange(1, w - 1, dtype=np.int32)[None, :]
    for dr, dc, inv_dist in DIRS:
        nbr = filled[1 + dr:h - 1 + dr, 1 + dc:w - 1 + dc]
        n_valid = valid[1 + dr:h - 1 + dr, 1 + dc:w - 1 + dc]
        slope = (center - nbr) * inv_dist
        better = c_valid & n_valid & (slope > best_slope[1:-1, 1:-1])
        best_slope[1:-1, 1:-1] = np.where(better, slope, best_slope[1:-1, 1:-1])
        n_idx = (rows + dr) * w + (cols + dc)
        recv[1:-1, 1:-1] = np.where(better, n_idx, recv[1:-1, 1:-1])

    recv_flat = recv.ravel()
    indeg = np.zeros(n, dtype=np.int32)
    mask = recv_flat >= 0
    np.add.at(indeg, recv_flat[mask], 1)

    acc = np.ones(n, dtype=np.int32)
    queue = deque(np.flatnonzero(indeg == 0).tolist())
    qpop = queue.popleft
    qpush = queue.append
    while queue:
        u = qpop()
        v = int(recv_flat[u])
        if v >= 0:
            acc[v] += acc[u]
            indeg[v] -= 1
            if indeg[v] == 0:
                qpush(v)

    log(f"D8 routing + accumulation finished in {time.time() - t0:.1f}s (max acc: "
        f"{acc.max() * CELL_M * CELL_M / 1e6:.1f} km2)")
    return recv_flat, acc


def trace_channels(recv: np.ndarray, acc: np.ndarray, h: int, w: int,
                   xmin: int, ymax: int) -> list[tuple[str, float, str]]:
    """Trace channel pixels (>= MIN_DRAINAGE_KM2) into WKT LineStrings split at junctions/tiers."""
    cell_km2 = (CELL_M * CELL_M) / 1e6
    min_cells = int(round(MIN_DRAINAGE_KM2 / cell_km2))
    primary_cells = int(round(PRIMARY_KM2 / cell_km2))
    is_ch = acc >= min_cells
    ch_cells = np.flatnonzero(is_ch)

    # Channel in-degree: how many upstream channel cells drain into each channel cell.
    ch_in = np.zeros(h * w, dtype=np.int32)
    targets = recv[ch_cells]
    valid_t = targets >= 0
    np.add.at(ch_in, targets[valid_t], 1)

    def tier_of(idx: int) -> str:
        return "primary" if acc[idx] >= primary_cells else "secondary"

    def xy(idx: int) -> tuple[float, float]:
        r, c = divmod(idx, w)
        return xmin + (c + 0.5) * CELL_M, ymax - (r + 0.5) * CELL_M

    # Start a new segment at every headwater (ch_in == 0), confluence (ch_in >= 2), or tier change.
    starts = [int(i) for i in ch_cells if ch_in[i] == 0 or ch_in[i] >= 2]
    for i in ch_cells:
        v = int(recv[i])
        if v >= 0 and is_ch[v] and ch_in[v] == 1 and tier_of(int(i)) != tier_of(v):
            starts.append(v)

    seen_start = set()
    segments: list[tuple[str, float, str]] = []
    for s in starts:
        if s in seen_start:
            continue
        seen_start.add(s)
        t = tier_of(s)
        pts = [xy(s)]
        cur = s
        max_acc = int(acc[s])
        while True:
            nxt = int(recv[cur])
            if nxt < 0 or not is_ch[nxt]:
                break
            pts.append(xy(nxt))
            cur = nxt
            if ch_in[cur] >= 2 or tier_of(cur) != t:
                break
            if int(acc[cur]) > max_acc:
                max_acc = int(acc[cur])
        if len(pts) >= 2:
            coords = ", ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
            segments.append((t, round(max_acc * cell_km2, 2), f"LINESTRING({coords})"))
    log(f"traced {len(segments)} raw drainage segments")
    return segments


def load_levees(conn, bbox_4326: tuple) -> None:
    merged = arcgis_fetch(LEVEE_LAYER, LEVEE_FIELDS, RAW_DIR / "fema_levees",
                          bbox_4326, max_offset=None)
    ogr_to_pg(str(merged), "fema_levees", "-t_srs", f"EPSG:{SRID}", "-nlt", "MULTILINESTRING")
    sql(conn, f"""
        DROP TABLE IF EXISTS core.flood_levees CASCADE;
        CREATE TABLE core.flood_levees AS
        WITH cleaned AS (
            SELECT dfirm_id,
                   NULLIF(NULLIF(trim(wtr_nm), ''), 'NP') AS raw_wtr,
                   NULLIF(NULLIF(NULLIF(trim(levee_nm), ''), 'NP'), 'L') AS raw_nm,
                   f.geom
            FROM raw.fema_levees f
            JOIN core.study_boundary b ON ST_Intersects(f.geom, b.geom)
        ),
        named AS (
            SELECT dfirm_id,
                   CASE
                       WHEN dfirm_id = '290385' AND raw_nm IS NULL AND raw_wtr ILIKE '%Mississippi%'
                           THEN 'St. Louis Floodwall'
                       WHEN dfirm_id = '290385' AND raw_nm IS NULL AND raw_wtr ILIKE '%Maline%'
                           THEN 'St. Louis Floodwall (Maline Creek)'
                       WHEN raw_nm IS NULL
                           THEN initcap(COALESCE(raw_wtr, 'Unnamed')) || ' Levee'
                       WHEN raw_nm = upper(raw_nm) AND raw_nm ILIKE '%WWTP%'
                           THEN replace(initcap(raw_nm), 'Wwtp', 'WWTP') || ' Levee'
                       WHEN raw_nm = upper(raw_nm)
                           THEN initcap(raw_nm)
                       ELSE raw_nm
                   END AS name,
                   CASE WHEN raw_wtr = upper(raw_wtr) THEN initcap(raw_wtr) ELSE raw_wtr END AS water_name,
                   CASE
                       WHEN dfirm_id = '290385' AND raw_wtr ILIKE '%Mississippi%' THEN 'floodwall'
                       ELSE 'levee'
                   END AS kind,
                   (ST_Dump(ST_CollectionExtract(ST_Intersection(ST_MakeValid(c.geom), b.geom), 2))
                   ).geom::geometry(LineString, {SRID}) AS geom
            FROM cleaned c, core.study_boundary b
        ),
        merged AS (
            SELECT dfirm_id, name, water_name, kind,
                   (ST_Dump(ST_CollectionExtract(ST_LineMerge(ST_Union(geom)), 2))
                   ).geom::geometry(LineString, {SRID}) AS geom
            FROM named
            WHERE ST_Length(geom) >= 10
            GROUP BY 1, 2, 3, 4
        )
        SELECT dfirm_id, name, water_name, kind,
               round(ST_Length(geom)::numeric) AS length_m,
               round((sum(ST_Length(geom)) OVER (PARTITION BY dfirm_id, name))::numeric) AS system_length_m,
               geom
        FROM merged
        WHERE ST_Length(geom) >= 10;
        ALTER TABLE core.flood_levees ADD COLUMN id bigserial PRIMARY KEY;
        CREATE INDEX ON core.flood_levees USING gist (geom);
    """)
    rows = sql(conn, "SELECT count(*), round((sum(length_m) / 1609.344)::numeric, 1) FROM core.flood_levees")[0]
    log(f"core.flood_levees: {rows[0]} segments / {rows[1]} mi")


def load_cso(conn, bbox_4326: tuple) -> None:
    merged = arcgis_fetch(CSO_LAYER, CSO_FIELDS, RAW_DIR / "modnr_cso",
                          bbox_4326, max_offset=None)
    ogr_to_pg(str(merged), "modnr_cso", "-t_srs", f"EPSG:{SRID}", "-nlt", "MULTIPOLYGON")
    sql(conn, f"""
        DROP TABLE IF EXISTS core.cso_area CASCADE;
        CREATE TABLE core.cso_area AS
        WITH clipped AS (
            SELECT ca_name AS name,
                   (ST_Dump(ST_CollectionExtract(ST_Intersection(ST_MakeValid(c.geom), b.geom), 3))
                   ).geom::geometry(Polygon, {SRID}) AS geom
            FROM raw.modnr_cso c
            JOIN core.study_boundary b ON ST_Intersects(c.geom, b.geom)
        )
        SELECT name, round((ST_Area(geom) / 1e6)::numeric, 1) AS area_km2, geom
        FROM clipped
        WHERE ST_Area(geom) >= 100;
        ALTER TABLE core.cso_area ADD COLUMN id bigserial PRIMARY KEY;
        CREATE INDEX ON core.cso_area USING gist (geom);
    """)
    row = sql(conn, "SELECT count(*), round((sum(ST_Area(geom)) / 1e6)::numeric, 1) FROM core.cso_area")[0]
    log(f"core.cso_area: {row[0]} poly(s) / {row[1]} km2")


def load_urban_drainage(conn) -> None:
    row = sql(conn, f"""
        SELECT ST_XMin(g), ST_YMin(g), ST_XMax(g), ST_YMax(g)
        FROM (SELECT ST_Envelope(ST_Buffer(ST_Union(geom), {DEM_BUFFER_M})) AS g
              FROM core.cso_area) s
    """)[0]
    xmin = (int(math.floor(row[0])) // CELL_M) * CELL_M
    ymin = (int(math.floor(row[1])) // CELL_M) * CELL_M
    xmax = ((int(math.ceil(row[2])) + CELL_M - 1) // CELL_M) * CELL_M
    ymax = ((int(math.ceil(row[3])) + CELL_M - 1) // CELL_M) * CELL_M

    dem, xmin, ymax = fetch_dem((xmin, ymin, xmax, ymax))
    h, w = dem.shape

    # Mark open river/canal channels and levee-protected riverfront zones as free drainage outlets
    # so gravity routing exits cleanly at the Mississippi, open River des Peres, and floodwall.
    outlet_wkb = sql(conn, f"""
        SELECT ST_AsBinary(ST_SimplifyPreserveTopology(ST_Union(g), 10)) FROM (
            SELECT geom AS g FROM core.hydro_areas WHERE kind IN ('river', 'canal/ditch')
            UNION ALL
            SELECT geom AS g FROM core.flood_zones WHERE flood_class = 'levee'
        ) u
        WHERE ST_Intersects(g, ST_MakeEnvelope(%s, %s, %s, %s, {SRID}))
    """, (xmin, ymin, xmax, ymax))[0][0]
    outlets = None
    if outlet_wkb:
        outlet_geom = from_wkb(bytes(outlet_wkb))
        prepare(outlet_geom)
        xs = xmin + (np.arange(w, dtype=np.float64) + 0.5) * CELL_M
        ys = ymax - (np.arange(h, dtype=np.float64) + 0.5) * CELL_M
        gx, gy = np.meshgrid(xs, ys)
        outlets = contains_xy(outlet_geom, gx, gy)
        log(f"masked {int(outlets.sum()):,} open-water / levee outlet cells")

    filled = priority_flood_fill(dem, outlets)
    recv, acc = d8_flow_and_accum(filled, outlets)
    segments = trace_channels(recv, acc, h, w, xmin, ymax)

    sql(conn, f"""
        DROP TABLE IF EXISTS raw.dem_drainage CASCADE;
        CREATE TABLE raw.dem_drainage (
            tier text NOT NULL,
            drainage_km2 numeric(6,2) NOT NULL,
            geom geometry(LineString, {SRID}) NOT NULL
        );
    """)
    with conn.cursor() as cur:
        cur.executemany(
            f"INSERT INTO raw.dem_drainage (tier, drainage_km2, geom) "
            f"VALUES (%s, %s, ST_GeomFromText(%s, {SRID}))",
            segments,
        )

    # Smooth pixel stairsteps, clip to the combined-sewer area, and cut away open water channels,
    # already-mapped FEMA 100-yr/levee zones, and NHD creeks (30 m buffer).
    sql(conn, f"""
        DROP TABLE IF EXISTS core.urban_drainage CASCADE;
        CREATE TABLE core.urban_drainage AS
        WITH cso AS (SELECT ST_Union(geom) AS geom FROM core.cso_area),
        mask AS (
            SELECT ST_Union(g) AS geom FROM (
                SELECT geom AS g FROM core.hydro_areas
                UNION ALL
                SELECT geom AS g FROM core.flood_zones WHERE flood_class IN ('100-yr', 'levee')
                UNION ALL
                SELECT ST_Buffer(geom, 30) AS g FROM core.hydro_lines
            ) u
        ),
        clipped AS (
            SELECT d.tier, d.drainage_km2,
                   ST_Difference(
                       ST_Intersection(ST_SimplifyPreserveTopology(d.geom, {CELL_M * 0.75}), cso.geom),
                       COALESCE(mask.geom, 'SRID={SRID};POLYGON EMPTY'::geometry)
                   ) AS geom
            FROM raw.dem_drainage d, cso, mask
            WHERE ST_Intersects(d.geom, cso.geom)
        ),
        dumped AS (
            SELECT tier, drainage_km2,
                   (ST_Dump(ST_CollectionExtract(geom, 2))).geom::geometry(LineString, {SRID}) AS geom
            FROM clipped
        )
        SELECT tier, drainage_km2, round(ST_Length(geom)::numeric) AS length_m, geom
        FROM dumped
        WHERE ST_Length(geom) >= 75;
        ALTER TABLE core.urban_drainage ADD COLUMN id bigserial PRIMARY KEY;
        CREATE INDEX ON core.urban_drainage USING gist (geom);
        CREATE INDEX ON core.urban_drainage (tier);
    """)
    rows = sql(conn, "SELECT tier, count(*), round((sum(length_m) / 1609.344)::numeric, 1) "
                     "FROM core.urban_drainage GROUP BY 1 ORDER BY 1")
    log("core.urban_drainage: " + ", ".join(f"{t} {n} segs / {mi} mi" for t, n, mi in rows))


def main() -> None:
    conn = connect()
    ensure_schemas(conn)
    bbox = study_bbox_4326(conn)
    load_levees(conn, bbox)
    load_cso(conn, bbox)
    load_urban_drainage(conn)


if __name__ == "__main__":
    main_guard(main)
