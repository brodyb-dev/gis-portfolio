# HIFLD Check

Generated 2026-11-23 23:39 by `scripts/hifld_check.py`.

How complete are the OpenStreetMap power lines? This compares them with the federal HIFLD Electric Power Transmission Lines layer. HIFLD is used only for this check: it isn't loaded into `core` or drawn on a map.

| Item | Value |
|---|---|
| HIFLD layer | https://services1.arcgis.com/Hp6G80Pky0om7QvQ/arcgis/rest/services/Electric_Power_Transmission_Lines/FeatureServer/0 |
| HIFLD data last edited | 2023-09-05 |
| License | None stated on the layer. HIFLD Open is published by the U.S. Department of Homeland Security for public use. |
| HIFLD features in the bounding box | 222 |
| HIFLD line length in the study area | 373.9 mi |
| Share within 60 m of any OSM power line | **98.9%** |
| Share within 60 m of an OSM transmission line (100 kV and up) | 98.4% |

## Against all OSM power lines

| HIFLD voltage class | HIFLD mi | Within 60 m of OSM mi | Share % |
|---|--:|--:|--:|
| 100-161 | 325.6 | 321.3 | 98.7 |
| 345 | 48.3 | 48.3 | 100.0 |
| All HIFLD lines | 373.9 | 369.7 | 98.9 |

## Against OSM transmission lines only (100 kV and up)

OSM lines with no voltage tag are left out here, so this share is lower.

| HIFLD voltage class | HIFLD mi | Within 60 m of OSM mi | Share % |
|---|--:|--:|--:|
| 100-161 | 325.6 | 319.5 | 98.1 |
| 345 | 48.3 | 48.3 | 100.0 |
| All HIFLD lines | 373.9 | 367.8 | 98.4 |

## Method

- HIFLD lines are downloaded for the study area's bounding box plus 1 km, without server-side generalization, and cut to the study boundary in EPSG:26915.
- A stretch of HIFLD line counts as matched where it lies within 60 m of an OSM line. The tolerance allows for the two sources digitizing the same line some meters apart.
- OSM lines are `core.power_lines` from `etl/11_power.py` (busbars, bays and disused lines already left out).
