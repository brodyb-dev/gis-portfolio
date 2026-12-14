# Analysis Results

Generated 2026-12-07 23:30 by `etl/08_analyses.py` from the SQL in `db/analysis/`. Results are tables in the `analysis` schema.

## Sanity checks (each analysis returned results)

| Check | Value | Result |
|---|---|---|
| Every building is in a hexagon (analysis 1) | 0 of 500,066 unassigned | PASS |
| Network metrics found intersections (analysis 4) | 5,183 hexes with intersections | PASS |
| Every building has a network distance to transit (analysis 2) | 0 missing | PASS |
| 15-min walk isochrone under 3 s at every test point (analysis 3) | slowest 0.20 s | PASS |
| Flood exposure found buildings (analysis 5) | 15,947 buildings | PASS |
| Grid flood exposure found power lines and substations (analysis 6) | 1,586 line pieces, 33 substations | PASS |
| Flood-disrupted access model ran (analysis 7) | 7,243 blocked road edges, 14,249 isolated dry buildings, 4 100-yr severed + 2 dry isolated substations | PASS |

## 1. Building density and character (`analysis.hex_buildings`)

7,316 hexagons, 500 m across. Buildings are placed in hexes by an interior point.

| Area | Hexes | Buildings | Buildings / km² | Footprint coverage % | Median of hex median heights (m) |
|---|--:|--:|--:|--:|--:|
| St. Louis city | 829 | 120949 | 707 | 14.6 | 4.9 |
| St. Louis County | 6487 | 379117 | 279 | 7.3 | 4.6 |

Tallest hexes (90th-percentile building height, at least 10 buildings):

| 90th pct height (m) | Buildings | Lat | Lon |
|---|--:|--:|--:|
| 90 | 37 | 38.6271 | -90.1981 |
| 87 | 51 | 38.6314 | -90.1879 |
| 85 | 47 | 38.6269 | -90.1881 |

## 2. Transit walk access (`analysis.transit_access_summary`)

Buildings within walking distance of a stop with weekday service, measured two ways. Straight-line buffers count buildings the street network doesn't actually reach in that distance.

| Distance | Straight line | Network walk | All buildings | Straight line % | Network % | Straight line overstates by % |
|---|--:|--:|--:|--:|--:|--:|
| 1/4 mile | 212599 | 144302 | 500066 | 42.5 | 28.9 | 32.1 |
| 1/2 mile | 325775 | 260384 | 500066 | 65.1 | 52.1 | 20.1 |

The median building's walk to its nearest stop is **1.43×** the straight-line distance (buildings more than 50 m from a stop).

## 3. Isochrones (`analysis.isochrones()`)

Computed live. Each call returns the 5, 10 and 15-minute bands; times include all three.

| Start | Mode | Seconds | 5 min km² | 10 min km² | 15 min km² |
|---|---|--:|--:|--:|--:|
| Downtown St. Louis | walk | 0.20 | 0.29 | 1.29 | 3.00 |
| Downtown St. Louis | drive | 2.47 | 29.31 | 129.20 | 334.19 |
| Central West End | walk | 0.07 | 0.25 | 1.23 | 2.77 |
| Central West End | drive | 2.54 | 39.07 | 201.69 | 445.93 |
| Clayton | walk | 0.05 | 0.09 | 0.46 | 1.88 |
| Clayton | drive | 4.32 | 37.22 | 204.23 | 557.26 |
| Florissant | walk | 0.02 | 0.25 | 1.07 | 2.58 |
| Florissant | drive | 2.17 | 44.18 | 217.35 | 437.09 |
| Kirkwood | walk | 0.02 | 0.25 | 1.13 | 2.56 |
| Kirkwood | drive | 2.69 | 37.45 | 222.29 | 577.49 |

Slowest walk call 0.20 s; slowest drive call 4.32 s.

## 4. Street network metrics (`analysis.hex_network`)

Streets are drivable ways except `highway=service` (driveways, parking aisles, alleys).

| Area | Intersections | Dead ends | Intersections / km² | Dead-end share % | Street km / km² |
|---|--:|--:|--:|--:|--:|
| St. Louis city | 7998 | 876 | 46.8 | 9.9 | 11.3 |
| St. Louis County | 40419 | 5871 | 29.8 | 12.7 | 6.8 |

## 5. Flood exposure (`analysis.flood_summary`)

A building is exposed if its footprint touches the zone. Road miles are streets as in analysis 4 (drivable ways except `highway=service`: driveways, parking aisles, alleys), not counting bridges (elevated over the floodplain). Transit route miles do include river crossings such as the MetroLink bridges, because GTFS route shapes carry no bridge information. The 500-yr row includes the 100-yr zone.

| Zone | Buildings | Road miles | Transit stops | Transit routes | Route miles |
|---|--:|--:|--:|--:|--:|
| 100-yr | 6680 | 169.8 | 85 | 31 | 14.4 |
| 500-yr (includes 100-yr) | 13267 | 283.1 | 155 | 37 | 28.7 |
| Behind levee | 2680 | 140.5 | 59 | 15 | 21.2 |

## 6. Grid flood exposure (`analysis.grid_flood_summary`)

OpenStreetMap power lines and substations (`etl/11_power.py`). Line miles are over land: spans over rivers and lakes are left out, as are substation busbars and bays. Transmission is 138 and 345 kV, 34.5 kV is subtransmission, Other is distribution and lines with no voltage tag. A substation counts if any part of its yard touches a zone (highest-risk class wins). The 500-yr row includes the 100-yr zone.

| Zone | Substations | Transmission mi | 34.5 kV mi | Other / untagged mi |
|---|--:|--:|--:|--:|
| 100-yr | 15 | 47.5 | 3.7 | 17.2 |
| 500-yr (includes 100-yr) | 24 | 56.9 | 4.5 | 21.7 |
| Behind levee | 9 | 19.7 | 0.0 | 11.3 |
| Study area total | 201 | 247.7 | 43.3 | 140.0 |

33 substations touch a zone; 28 do if only the yard's interior point is tested (5 fewer). Within the 100-yr zone, FEMA's Regulatory Floodway (high-velocity channel) touches **3** substations, **18.5 mi** of transmission line, and **1,261** buildings.

Voltage tags: 151 of 201 substations and 429 of 948 line ways have none.

100-yr substations with the most buildings within 1/2 mile (nearby buildings, not customers served):

| Substation | Operator | Floodway | 100-yr road access | Buildings within 1/2 mi | Lat | Lon |
|---|---|---|---|--:|--:|--:|
| Waldron Substation | Ameren Missouri | no | in_100yr_severed | 1869 | 38.6714 | -90.3251 |
| Unnamed (Ferguson · near Spot Drive) | - | no | in_100yr_accessible | 1382 | 38.7426 | -90.3026 |
| Florissant Substation | Ameren Missouri | no | in_100yr_severed | 1304 | 38.8010 | -90.3318 |
| Unnamed (Castle Point · near Old Halls Ferry Road) | Ameren Missouri | no | in_100yr_accessible | 1288 | 38.7657 | -90.2598 |
| Unnamed (Castle Point · near Ebert Drive) | Ameren Missouri | yes | in_100yr_accessible | 1157 | 38.7716 | -90.2589 |

## 7. Flood-disrupted crew & road access (`analysis.flood_access_summary`)

A rough screen (`db/analysis/08_flood_access.sql`), assuming the whole 100-year floodplain floods at once. Every drivable road segment (except bridges) with more than 10 m inside the zone is removed. Then each building or substation is checked: can it still reach the main dry road network? Places already cut off before the flood aren't counted. The biggest cut-off pockets are Meramec/Eureka, Coldwater Creek and the Missouri bottoms. OSM bridge tags sometimes cover only the river span, not the raised approach roads, so read the building counts as an upper bound.

| Measure | Value |
|---|--:|
| Blocked drivable edges (>10 m in 100-yr zone) | 7,243 (439.6 mi) |
| Dry-land buildings isolated from main road network | 14,249 |
| 100-yr substations with severed road access | 4 of 15 |
| Dry-land substations isolated by flooded approach roads | 2 |

## Method notes
- **Network distance** to transit comes from one `pgr_dijkstraCost` run from a virtual source joined to every stop. Buildings snap to the nearest walkable edge and take the shorter way to either end, plus the snap offset.
- **Isochrones** use `pgr_dijkstraCost` rather than `pgr_drivingDistance`, which was about 15× slower for a 15-minute drive on pgRouting 4.0.1. Bands are concave hulls (`ST_ConcaveHull`, 0.2) of the reached vertices, smoothed by 25 m (walk) or 75 m (drive).
- **Drive times** are free-flow, with no traffic or turn penalties.
- **Hex areas** include water (the Mississippi and Missouri rivers), so river hexes show low densities.
