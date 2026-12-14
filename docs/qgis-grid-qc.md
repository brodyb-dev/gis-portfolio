# Power grid QC in QGIS (Graphical Modeler)

Generated 2026-12-11 19:06 by `scripts/qgis/run_grid_qc.py` with QGIS 3.44.15. The model `scripts/qgis/grid_qc.model3` (24 steps) is the QGIS equivalent of an ArcGIS ModelBuilder QC model. It re-checks the OpenStreetMap power network that `etl/grid_qc.py` checks in SQL, so the two methods can be compared.

Inputs (EPSG:26915): 949 power line pieces, 201 substations, 8 power plants, the study boundary. Tolerances: substation yard 35 m, power plant 100 m, study edge 15 m (the same as the SQL QC); geometry checkers treat differences under 1 mm as zero.

![Model diagram](../web/public/img/qgis-grid-qc-model.png)

## Results per check

| Model output | QGIS tool(s) | Features |
|---|---|--:|
| Invalid power lines | Check validity (GEOS) | 0 |
| Invalid substation yards | Check validity (GEOS) | 0 |
| Duplicated lines | Duplicated geometries | 0 |
| Self-intersecting lines | Self-intersections | 0 |
| All dangle ends | Dangle-end lines | 783 |
| Unexplained dangles | Dangle-end lines > join > extract by expression > 2x extract by location | 81 |
| Line crossings | Lines intersecting each other | 220 |
| Voltage mismatches | Line intersections > extract within distance > expression > extract by location | 77 |
| Substations without a line | Point on surface > snap geometries > Points outside lines | 131 |

Unexplained dangles by line class: 0 transmission (138/345 kV), 81 subtransmission (34.5 kV).

## Comparison with the SQL grid QC

SQL counts are read live from `qc.grid_findings` (`docs/grid-qc.md` was generated 2026-12-08 00:00). Dangles are "the same" when they lie within 0.5 m of each other; a voltage mismatch when the SQL point lies on both lines of the QGIS line pair; substations by OSM id.

| Finding | SQL | QGIS model | Same features | Only QGIS | Only SQL |
|---|--:|--:|--:|--:|--:|
| Dangling transmission/subtransmission end | 76 | 81 | 76 | 5 | 0 |
| Voltage mismatch outside a yard or plant | 63 | 77 | 63 | 14 | 0 |
| Substation with no line within 35 m | 116 | 131 | 116 | 15 | 0 |

## Why the counts differ

- **Dangles.** The QGIS dangle checker is exact: an end must sit on another line. The SQL QC treats an end within 2 m of another line as connected. All 5 dangles that only QGIS reports are gaps under 2 m (worth a look in OSM, but the SQL rule allows them). Every SQL dangle is also in the QGIS layer. Both agree on transmission: QGIS 0, SQL 0. OSM splits a line into several ways at every tag change, so a dangle check only works on the full network; the model therefore checks all lines and filters by voltage afterwards.
- **Voltage mismatches.** QGIS finds the meeting points with Line intersections and keeps the ones at a line end, as `ST_Touches` does in SQL. Both compare the set of voltages on each side, so multi-circuit taps such as 138;34.5 kV meeting 34.5 kV pass in both. Of the 14 line pairs only QGIS reports, 11 meet end-on but also cross somewhere else, which PostGIS does not count as `ST_Touches`; 3 meet at more than one point and one of the others is inside a yard or plant zone, so the SQL QC drops the whole pair while the model judges each point. Every SQL finding has a QGIS pair.
- **Substations without a line.** QGIS has no distance option in its point-covered-by-line checker (its tolerance is numeric precision), so the model snaps each substation's point on surface to the nearest line within 35 m and then checks it. The SQL QC measures 35 m from the yard outline instead. All 15 substations that only QGIS flags have a line within 35 m of the yard outline but not of the yard's center point (large yards). SQL flags none that QGIS misses.
- **Line crossings** (no SQL twin): power lines that cross without a shared vertex. In OSM that is usually right (one circuit passes over another), so this is a review list, not an error count.
- Power plants use a 100 m zone in both methods.

## Run it

From the repo root in PowerShell (PostgreSQL running, QGIS 3.44 LTR):
```powershell
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\qgis\build_grid_qc_model.py --png
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\qgis\run_grid_qc.py
```
The model also runs on its own with `qgis_process` on the input snapshot (no database needed). `run_grid_qc.py` writes its parameters to `data/qgis/grid_qc_cli.json`; they go in as JSON because the `|layername=` part of a GeoPackage path does not survive the command line of the .bat wrapper. Every model output must be named, so the file sends them to `data/qgis/cli/`:
```powershell
Get-Content data\qgis\grid_qc_cli.json | & "C:\Program Files\QGIS 3.44.15\bin\qgis_process-qgis-ltr.bat" run scripts\qgis\grid_qc.model3 -
```
To open the model in QGIS: Processing Toolbox > Models (gear menu) > Open Existing Model, pick `scripts/qgis/grid_qc.model3`, and point the four inputs at the layers of `data/qgis/grid_qc_inputs.gpkg`.
Outputs (git-ignored): `data/qgis/grid_qc_inputs.gpkg` (inputs) and `data/qgis/grid_qc_results.gpkg` (one table per model output). Error map: `web/public/img/qgis-grid-qc-errors.png`.
