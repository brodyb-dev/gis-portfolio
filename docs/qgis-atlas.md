# QGIS atlas map book: "Substations and FEMA Flood Zones"

A print map book of the 33 electric substations in St. Louis City and County that touch a FEMA
flood zone: 15 in the 100-year floodplain, 9 more in the 500-year floodplain only, and 9 behind a
levee. It is built with a QGIS **Print Layout + Atlas**: one page design, repeated by QGIS for every
feature of a coverage layer. ArcGIS Pro calls the same thing a **Map Series**.

- PDF: `web/public/docs/substation-floodplain-atlas.pdf` (Tabloid 17 x 11 in, landscape; prints on 11 x 17)
- Gallery images: `web/public/img/atlas/page-01.png`, `-02`, `-03`, `-11`, `-27` (cover, index, first floodway sheet, Waldron, first levee sheet), 1,600 px wide
- Every number the PDF prints: [atlas-facts.md](atlas-facts.md) (generated, with the build checks)

## What the book shows
| Pages | Content |
|---|---|
| 1 | Cover: a 1:225,000 map of all of St. Louis City and County (hillshade, flood zones, 138/345 kV lines, all 33 numbered sites, river and creek names) with a small legend, and three headline numbers, each an `aggregate()` expression on the coverage layer, never typed |
| 2 | Index: 1:250,000 map with every sheet's footprint and a numbered disc per site, plus a QGIS attribute-table item listing the sheets (map number cell in the section color) |
| 3-35 | One sheet per substation, ordered by severity (floodway, 100-yr, 500-yr, levee), then north to south |
| 36 | Notes and sources: method, sources with dates and licenses, limitations |

Each sheet has:
- **Main map** at a fixed 1:12,000 (1 in = 1,000 ft) or, when the profile line doesn't fit, 1:24,000.
  The extent comes from the `frame_*` columns (data-defined X/Y min/max), north up, in
  NAD83 / Missouri East (EPSG:26996; grid convergence under 0.2 degrees, so true north = grid north).
- **Elevation profile A-A'**, a QGIS elevation profile item driven by the atlas line: the 3DEP DEM in
  feet (raster elevation scale x 3.28084), distance axis in feet, the Y range set per page from the
  `y_min_ft` / `y_max_ft` columns, tinted columns where the line crosses each flood zone, a marker
  for the substation and a triangle where the line crosses a levee or floodwall.
- Locator inset (1:750,000) with the main-map extent, title block with a zone chip, a fact block
  (zone, share of the yard in the zone, OSM voltage and operator tags, 100-yr road access, nearest
  dry road and levee, ground elevation), a legend filtered to what the page shows, scale bars in
  feet and miles, a true-north arrow, credits ending with the "Prepared by Brody G." line, and "Page x of 36".

## How it is built
| File | Role |
|---|---|
| `db/analysis/09_atlas.sql` | Coverage table `analysis.atlas_substations` (profile line A-S-A', map order, scale, sheet frame, facts), the view `analysis.atlas_pages` (all printed text, formatted once), helper tables for the yards, sheet footprints, generalized zones and river names, and the override table `analysis.atlas_profile_override` |
| `scripts/qgis/atlas_overrides.csv` | Reviewed profile-line overrides, each with a written reason (copied into the override table on every run) |
| `scripts/qgis/atlas_data.py` | Runs the SQL, samples the DEM along every line (ground, min/max, Y range, vertical exaggeration), runs the build checks, writes `docs/atlas-facts.md` |
| `scripts/qgis/atlas_layers.py` | Every styled layer (main map, inset, cover, index, profile), in code |
| `scripts/qgis/build_atlas.py` | Builds the three layouts, saves `scripts/qgis/atlas.qgz` and the sheet template `scripts/qgis/atlas_page.qpt`, exports and merges the PDF, renders the thumbnails, checks the PDF |
| `scripts/qgis/pdf_shrink.py` | Shrinks the merged PDF: rounds path coordinates to a 0.1 pt grid and re-encodes the hillshade image at 2/3 size (tested by `test_pdf_shrink.py`) |
| `scripts/qgis/styles/north_arrow_clean.svg` | The north arrow (the same navy arrow as my other print maps) |

**Profile line rule** (PostGIS): from the substation's interior point S, perpendicular to the
nearest dry edge of its flood component (all zone classes merged, holes filled, the clipped river
center line removed), so the chart runs from the zone (A, left) to dry ground (A', right). Forward leg
= distance to the edge + 400 m, clamped to 600-2,600 m; back leg = max(1,609 m - forward, 600 m).
S is a vertex of the line, so it sits exactly on it. Lines that don't climb at least 5 ft are listed
for review in `atlas-facts.md` with a DEM radial-search suggestion; a reviewed fix goes in
`atlas_overrides.csv` with its reason. In this version: 7 lines changed (5 reversed or turned where a narrow creek valley or the Meramec plant terrace sent the automatic line the wrong way; 2 lengthened so A' ends on dry ground, maps 11 and 28) and 2 reviewed and kept (maps 25 and 26 in the Earth City levee district, where no dry ground lies within reach inside the study area; the notes page says so).

## Rebuild
Needs QGIS 3.44 LTR (its Python has PyQGIS, GDAL, psycopg and pypdf) and PostgreSQL running with the
analysis tables from `etl/08_analyses.py`. The DEM and terrain files come from `scripts/qgis/terrain.py`
([qgis-terrain.md](qgis-terrain.md)). From the repo root in PowerShell:
```powershell
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" scripts\qgis\build_atlas.py
```
- `--maps 1,9,25` exports only those sheets (plus cover, index, notes) to `%TEMP%\atlas-build\` and
  renders every page to PNG there: the quick way to check a change.
- `--skip-data` reuses the tables (no SQL, no DEM sampling); `--project-only` saves the project and template only.
- `atlas_data.py` can run on its own (tables and facts report only).
- First run only: it builds `data/derived/terrain/hillshade_multi_10m_z15.tif` (z-factor 1.5) and `data/derived/terrain/contours_10ft_atlas.gpkg` (the contours simplified 2 m and cut
  into 300 m pieces). Delete them to rebuild.

Credentials: the PG* settings in `.env` go into the process environment (the same `load_env` as
`render_basemap.py`), and layer URIs name only the database. The script fails if `atlas.qgz` or the
`.qpt` template contains a password or a `user=`/`password=` entry.

Opening the project in QGIS Desktop: start QGIS from a shell where PGHOST, PGUSER and PGPASSWORD are
set (or use a pg_service / saved authentication), open `scripts/qgis/atlas.qgz`, then Project >
Layouts > "Atlas pages" and the Atlas toolbar to page through the 33 sheets.

## Build checks
`atlas_data.py` stops the build if any fails; `build_atlas.py` then checks the PDF:
- 33 atlas features; per class 15 / 9 / 9, equal to `analysis.grid_flood_summary`; no empty `map_no`.
- Every profile line 1,609-3,219 m long, with S on it (< 0.01 m); every DEM sample inside the DEM.
- PDF: 36 pages, fonts embedded, real text on page 3 (text extraction finds the sheet title), size
  at most 20 MB (`MAX_PDF_MB`). The index table must fit its frame and the section chips their column.
- Legend: before export the script steps through all 33 atlas pages, sizes the legend to what each
  page shows, and fails if it runs into the credits (bottom limit 9.76 in) or past the right margin.
- Saved files: `atlas.qgz` and `atlas_page.qpt` must hold no password, no `saveUser` name and no
  absolute path into the repo (layer sources are relative to `scripts/qgis`).
- `python scripts/qgis/test_pdf_shrink.py` tests the coordinate rounding (plain Python, no QGIS).

## File size
36 pages, 19.4 MB (19,350,367 bytes, 2026-12-14), under the 20 MB limit (`MAX_PDF_MB` in
`build_atlas.py`), so the size check passes. The whole-county cover added 1.05 MB (it was 18.3 MB with
the north-county cover). Before that, about 16.6 MB was vector drawing, 1.6 MB images, 0.07 MB font
subsets. What got it down from 44.6 MB:
- `pdf_shrink` after the merge: QGIS writes about nine decimals per coordinate; rounding the path
  operators to a 0.1 pt grid (a 150 dpi pixel is 0.48 pt) halves the vector content. A pixel diff of
  rendered pages showed changes only in anti-aliasing.
- The hillshade image at 2/3 size, JPEG quality 75 (the 10 m DEM has about 30 dpi of detail at 1:12,000).
- Earlier: opaque hillshade and contours (no transparency groups), contours cut into 300 m pieces,
  generalized zones on the small-scale maps, 150 dpi (100 dpi for the cover and index).

Per atlas page the biggest remaining items are buildings (about 0.11 MB), flood zones with their
hatches (0.09), roads (0.08) and contours (0.06).

## QC review (2026-12-11)
A cartographic QC pass rendered pages 1, 2, 3, 6, 11, 13, 18, 20, 25, 27, 30, 34 and 36 at 150 dpi
and checked them at full size and in zoomed crops (sheet titles and legends, the focus substation at
1:24,000, label collisions on the main maps, the index riverfront discs, profile ends and the ground
line). Fixed in this round:
- **Focus substation**: a 0.14 in dark square with a white halo at the yard's point on surface, drawn
  when the yard is smaller than two markers on paper (so it shows at 1:24,000); the name is placed
  outside the yard polygon, 7 pt clear.
- **Legend**: sized to its contents on every page, two columns with a fixed break (flood zones,
  levees, profile | power lines, substations), one "No voltage tag" entry, voltages 345 > 138 >
  34.5 kV, patches that match the map (navy numbered disc, focus square, profile line without
  letters). The build fails if any of the 33 legends reaches the credits.
- **A / A'** on the map are labels (top priority, avoiding other labels and yards); on the chart, A
  sits over distance 0 and the unit moved into a key line above the chart.
- **Profile ends**: maps 11 and 28 lengthened so A' is on dry ground; maps 25 and 26 can't be (see
  above) and the notes page names them.
- **Index**: discs push labels off themselves (the "Mississippi River" label no longer covers disc
  28), nearby discs spread on one ring with no ring outline (19 / 20 / 33).
- **Cover**: the title panel and a white credit strip block map labels, so river names land on the
  visible map and the credit no longer sits on linework. The map shows the whole city and county
  (it was 1:60,000 on north county, which hid 28 of the 33 discs). Creek names at this scale use
  their own label settings: only creeks with at least 4.5 km of named channel, sharper letter bends
  allowed (60 degrees), up to 3 mm past a line's end, and each name once.
- **Profile ground**: `#d6d2cb` with a dark outline, at least 10 dE00 from every zone band.
- Credits name Overture buildings; source dates for NHD, Overture and TIGER are in `atlas-facts.md`.
- Water interiors push contour numbers out; contour labels repeat every 7 in instead of 5.
- The saved project and template use relative paths and carry no user name.

Not changed: labels with a halo are written twice in the PDF (halo outline, then text), so text
extraction can repeat some words; QGIS has no PDF setting that avoids this while keeping text as text.

## ArcGIS Pro equivalent (Map Series)
| QGIS | ArcGIS Pro |
|---|---|
| Print Layout + Atlas, coverage layer `atlas_pages` | Layout + Spatial Map Series, index layer |
| Atlas sort by `map_no`, page name expression | Map Series sort field and page name field |
| Data-defined map extent (`frame_*` columns) | Map Series extent "Best fit" or a custom extent from the index feature; fixed scale |
| `[% "field" %]` in label items | Dynamic text, `<dyn type="page" property="..."/>` |
| `@atlas_featurenumber`, `@atlas_totalfeatures` | Dynamic text page number / page count |
| Rule `$id = @atlas_featureid` (only this page's line) | Page query on the layer ("Show features that match") |
| Legend "Only show items inside linked map" | Legend "Only show features visible in the map extent" |
| Elevation profile item driven by the atlas line | No layout profile element: use an exploratory profile chart, or build the profile in ArcPy / matplotlib per page |
| Overview on the inset map | Extent indicator on the locator map frame |
| `QgsLayoutExporter` atlas to PDF, merged with pypdf | Export Map Series to PDF (all pages, single file) |

## Design choices
- **Font: Segoe UI** (Regular, Semibold, Bold, Italic) instead of Noto Sans, which isn't installed
  (no system-wide installs). Its license allows PDF embedding (OS/2 fsType 8); the PDF embeds subsets.
- **Hillshade drawn opaque**: the planned black alpha ramp (45% at value <= 60, clear at >= 180)
  pre-composited onto the land color. On land it looks the same (flat ground is exactly #f7f6f2),
  needs no blend mode, and the PDF image needs no transparency mask (about 3x smaller). It is the
  bottom layer; an inverted-polygon mask paints the area outside the study boundary. On the cover
  and index the flood fills then sit over the hillshade.
- **Contours** are opaque colors equal to the planned colors at 75% over the land color (semi-transparent
  strokes cost about 0.8 MB per page), and the PDF uses a copy cut into 300 m pieces (a PDF page
  stores every vertex of every line it touches). Contour labels are not forced uphill-reading.
- **Small-scale maps** (inset, index, cover) use generalized, dissolved zones; the levee hatch
  stays (it separates levee from 100-yr for protan readers).
- **Profile**: QGIS 3.44 draws nothing for a rule-based renderer in a profile, so each zone class is
  its own single-symbol layer. The chart's key (heights in ft NAVD 88, zone columns, the levee
  triangle) is a line of text above the chart rather than legend entries: the legend is filtered
  to the main map, which doesn't contain the profile layers. The ground is a `#d6d2cb` fill with a
  0.8 pt `#5b4a3a` outline (FillBelow ignores the profile line symbol). The profile neatline is a separate rectangle (the item's own frame comes out
  mis-scaled in PDF). No static-BFE line: NFHL `V_DATUM` wasn't fetched, so the datum can't be
  confirmed against the DEM.
- **Map-number discs** (index, cover, main maps) use one rule or category per flood class: a
  data-defined color was ignored by QGIS 3.44 here (point displacement renderer, label background).
- **Index table**: one attribute table for all 33 sheets, with the map-number cell in the section
  color and a key of section chips above it, instead of sub-header rows (QGIS can't insert rows in
  a table; three tables wouldn't align their columns). Columns are set by field name and alias:
  building `QgsLayoutTableColumn` objects in Python corrupts memory in the 3.44 bindings.
- **Scale-bar panel** is 3.8 x 0.72 in (planned 3.0 x 0.55): a 0.5 mi bar alone is 2.64 in long at 1:12,000.
- **Gallery images** are 1,600 px wide PNGs (optimized); the site scales them down.
- **DEM extent**: the 10 m DEM reaches 2.0 km past the study boundary, not the planned 2.5 km; the
  build check confirms every profile sample falls inside it.
