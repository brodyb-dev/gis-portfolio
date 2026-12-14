# Power Grid QC

Generated 2026-12-08 00:00 by `etl/grid_qc.py` for the OSM power network (`core.power_lines`, `core.substations`). Findings are saved in `qc.grid_findings` so they can be inspected on the Power Grid page under **Grid QC**.

## Summary

| Finding | Category | Count | What it means |
|---|---|--:|---|
| Dangling 138/345 kV transmission end | Topology | 0 | Transmission endpoint >2 m from another line, >35 m from any substation yard, >100 m from a plant, and >15 m inside the study boundary |
| Dangling 34.5 kV subtransmission end | Topology | 76 | Subtransmission endpoint meeting the same criteria (often where overhead 34.5 kV dips underground or OSM mapping stops) |
| Voltage mismatch outside substation | Topology | 63 | Two voltage-tagged lines meet outside a substation/plant with zero common parsed voltages (multi-circuit underbuild taps pass) |
| Substation with no mapped OSM lines | OSM completeness | 116 | Substation yard with no OSM power line within 35 m (0 of 7 tagged transmission substations; rest are mostly unmapped distribution/underground feeds) |
| Tagged line meets untagged line (report only) | OSM attribution | 82 | Touching line pairs where one carries a voltage tag and the other does not |

255 findings in total: 76 dangling 34.5 kV ends, 63 voltage mismatches, and 116 substations with no mapped line nearby. No 138/345 kV line dangles.

## Sample topology anomalies for editor review (up to 8 per type)

| Type | Finding | Detail | Lat | Lon |
|---|---|---|--:|--:|
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.6786 | -90.2989 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.4620 | -90.3336 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.6281 | -90.3201 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.6122 | -90.3232 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.6517 | -90.3147 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.6307 | -90.3195 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.8096 | -90.2979 |
| dangle | 34.5 kV subtransmission dangling end | Unnamed line · endpoint does not meet another line, substation yard, or boundary | 38.8002 | -90.3336 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.6876 | -90.4716 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 345 kV (missing substation, switch, or underbuild tag) | 38.6879 | -90.4759 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.6877 | -90.4734 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.6057 | -90.6501 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.8181 | -90.3426 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.6470 | -90.5240 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.4844 | -90.7107 |
| voltage_mismatch | Voltage mismatch outside substation | 138 kV meets 34.5 kV (missing substation, switch, or underbuild tag) | 38.6764 | -90.2981 |

## Method notes
- **Substation yard tolerance (35 m):** Measured from the full yard polygon (`COALESCE(geom, pt)`), not the centroid, because `etl/11_power.py` excludes internal yard `busbar` and `bay` wiring.
- **Shared-circuit taps:** Voltage strings like `138000;34500` are parsed into a set of distinct kV values. A `138/34.5 kV` tower branching into a `34.5 kV` line shares `34.5` and isn't flagged as a voltage mismatch.
- **What OSM misses:** OpenStreetMap captures nearly all high-voltage transmission (98.9% of HIFLD within 60 m) but leaves most underground and local distribution unmapped. Substations without mapped OSM lines are therefore labeled as OSM completeness gaps rather than physical grid defects.
