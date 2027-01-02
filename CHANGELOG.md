# Change history

**Last updated:** December 31, 2026

## December 31, 2026

### Project Setup and District Lines

- Set up the Mississippi atlas for general elections from 2008 through 2026, with 82 counties and 1,834 Census voting districts.
- Organized crosswalks, contest JSONs, district geometry, and audit reports under `data/`. Added a Python build script and dependency list for rebuilding those files in a local `.venv`.
- Adopted the NCPrecinctMap district contest folder naming. The baseline uses 2022 congressional and legislative lines, with a 2026 option for State House and State Senate.
- Generated block-to-district CSVs from the 2022 and 2026 block equivalency files for the available plans.

### Historical Precinct Matching

- Transcribed and verified 211 precinct entries from ten archived county recaps for the 2008 presidential election. Mapped all 131,402 recovered votes and raised statewide precinct coverage from 65.27% to 75.46%.
- Added Census and MARIS historical precinct bridges, VEST and RDH election-year bridges, friendly names, and a searchable index of matched reporting labels.
- Matched 10 additional 2012 reporting labels in DeSoto, Forrest, Jackson, and Rankin counties. The update recovered 16,399 presidential votes and raised coverage from 83.12% to 84.39%.
- Verified that the 2020 presidential, U.S. House, and U.S. Senate precinct sources have zero unmatched votes. Retained county-versus-precinct total differences in the audit.
- Verified that the 2012 TIGER tabblock archive contains 2,956 Madison County features representing 2,943 original 2010 block IDs. Madison Methodist precinct 207 still needs a verified election boundary or block list. Its 2,519 presidential votes remain in the unmatched report.

### Contest JSON and Documentation

- Completed county result coverage across 82 counties. Added pre-2022 U.S. House projections on the modern district layers.
- Generated nested, pretty-printed contest JSON with alphabetical counties and numerically ordered districts.
- Added the NC-style hex fields, `color` on precinct and county results and `competitiveness.color` on district results. Verified color fields and sort order across 277 contest files.
- Added the project README with local setup, data sources, crosswalk coverage, and rebuild commands.

### Basemap

- Switched the browser map to MapLibre GL JS and OpenFreeMap Positron, using a light basemap behind the existing election layers. Removed the embedded Mapbox token and kept the basemap visibility control.
- Removed the retired U.S. Senate model presets, background preload, and modeled-results cards from the browser workflow. Verified that the statewide card displays reported election results.
- Updated Flip mode to use reported county winners and compare the same Senate seat. Refreshed the app and data cache version.
