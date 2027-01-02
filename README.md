# Magnolia State Atlas

**Magnolia State Atlas** is an interactive map of Mississippi general election results from **2008 through 2026**. It covers all 82 counties and uses 1,834 Census voting districts as the common precinct geography for comparing elections.

**Repository** [Tenjin25/MagnoliaStateAtlas](https://github.com/Tenjin25/MagnoliaStateAtlas)

**Change history** [CHANGELOG.md](CHANGELOG.md)

## Project Overview

Mississippi precinct names, codes, and boundaries change across elections. The atlas links OpenElections reporting precincts to 2020 Census voting districts (VTDs) and records how each match was made. Prebuilt JSON slices let the browser load the selected contest and geography from a static site.

The map supports county, precinct, congressional, State House, and State Senate views. District views use **2022 lines** by default. The **2026 lines** option switches State House and State Senate to the 2026 plans. Congressional views use the 2022 plan under either selection.

## Features

- **Contest selection:** Browse the available elections by year, office, and geography. The contest manifests list the available combinations.
- **Precinct search:** Find VTDs by Census name, precinct code, or a matched name from election returns.
- **Historical district comparisons:** View earlier elections on a selected modern district plan.
- **Coverage reports:** See matched votes, unmatched reporting labels, and differences between county and precinct source totals by contest.

## Data Sources

| Data | Source |
| --- | --- |
| Election returns | [OpenElections Mississippi](https://github.com/openelections/openelections-data-ms), stored under `data/openelections-data-ms/` |
| Supplemental 2008 presidential precinct returns | [Mississippi Department of Archives and History county recaps](https://da.mdah.ms.gov/series/sos/s0107/2008), with [transcribed votes and PDF page links](data/county_sources/2008/20081104__ms__general__mdah__precinct.csv) |
| County, precinct, and block geometry | Census TIGER/Line archives in [`data/census/`](data/census/), including 2020 counties, VTDs, and tabulation blocks |
| Historical precinct boundaries | The [2012 TIGER VTD archive](data/census/tl_2012_28_vtd10.zip) and [March 2012 MARIS precinct archive](data/census/maris_precincts_2012.zip) |
| Election-year precinct geography | VEST shapefiles for 2016, 2018, 2019, and 2020, plus Redistricting Data Hub (RDH) files for 2023, 2024, and 2026 |
| District plans and block assignments | Mississippi district shapefiles and block equivalency files (BEFs) in [`data/`](data/) |

### Crosswalk Coverage Audit

Coverage is measured by votes in the precinct source. The last column shows how those source totals compare with the available county totals.

| Contest | Matched precinct votes | Unmatched precinct votes | County total minus precinct source |
| --- | ---: | ---: | ---: |
| 2008 President | 973,286 (75.46%) | 316,579 | 0 |
| 2012 President | 1,084,906 (84.39%) | 200,678 | 0 |
| 2020 President | 1,312,061 (100%) | 0 | +1,700 |
| 2024 President | 1,228,007 (100%) | 0 | −2,769 |
| 2026 U.S. Senate | 972,744 (100%) | 0 | 0 |

See the [contest summary](data/reports/precinct_match_contest_summary.csv), [county summary](data/reports/precinct_match_county_summary.csv), and [unmatched reporting labels](data/reports/precinct_match_unmatched_labels.csv) for all years.

The 2008 presidential supplement covers Carroll, Covington, Greene, Grenada, Monroe, Oktibbeha, Panola, Pearl River, Perry, and Pike counties. All 131,402 votes agree by candidate with both the printed county totals and the OpenElections county file. Where the reporting labels identify a 2010 Census VTD, the atlas uses its area overlap to allocate votes to 2020 VTDs. The allocation is an estimate of how the historical returns fit modern boundaries.

## Getting Started

Run these commands from the project root in PowerShell with Python 3 installed.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m http.server 8000
```

Open [the local atlas](http://localhost:8000/). The browser loads MapLibre GL JS and the light OpenFreeMap Positron basemap over the internet. The checked-in contest and geometry files are served locally.

### Directory Structure

```text
index.html                      Atlas entry point
css/                            Browser styles
js/                             Browser modules
scripts/build_ms_atlas.py       Data and geometry builder
data/
  census/                       Census and historical geometry
  contests/                     County and precinct contest slices
  crosswalks/                   Precinct, VTD, block, and district CSVs
  district_contests/            Contest slices on 2022 lines
  district_contests_2026_lines/  Contest slices on 2026 legislative lines
  openelections-data-ms/        Local OpenElections checkout
  reports/                      Precinct match audits
  tileset/                      District display GeoJSON
```

## Data Layout

1. **County and precinct results.** [`data/contests/manifest.json`](data/contests/manifest.json) lists the contest slices. Each slice stores precinct `rows`, alphabetical `county_totals`, and statewide vote totals in `meta`. County and precinct results include a hex `color` field.
2. **Precinct geometry and labels.** The [2020 VTD GeoJSON](data/census/tl_2020_28_vtd20/tl_2020_28_vtd20.geojson) supplies stable county-and-code keys. [Friendly names](data/precinct_friendly_names.json) come from Census names. The [alias index](data/precinct_alias_index.json) adds names from matched election returns.
3. **District results.** The [2022 manifest](data/district_contests/manifest.json) and [2026 legislative manifest](data/district_contests_2026_lines/manifest.json) list the available slices. Each slice stores numerically ordered districts under `general.results`, with hex colors under `competitiveness.color`.
4. **Crosswalks.** The [election precinct crosswalk](data/crosswalks/election_precinct_to_vtd20.csv) records the source year, county, reporting label, target VTD key, and match method. The same directory holds the detailed area and voting-age population (VAP) weights, plus the BEF-derived block assignments.

## Precinct Matching and Non-Geographic Votes

The builder uses election-year RDH or VEST bridges where available, then applies historical geometry and verified name matches as appropriate for the source year. Historical boundaries and VEST splits use area weights. RDH block-based bridges use voting-age population where available. Unmatched labels are recorded in the audit and excluded from precinct allocations. County results use county-level returns when available.

Historical district slices generally reallocate matched precinct votes by VTD-to-district area overlap. The separate block-to-district CSVs record official BEF assignments. Direct U.S. House district results are used where available.

Pre-2022 U.S. House returns are available as projections on the modern district layers. These contests are omitted from the county picker. The projections use matched precinct votes. County returns fill gaps in county coverage and serve as a check on supplemental precinct files.

## Rebuilding Data

Keep downloaded GIS archives at the paths described in [Data Sources](#data-sources). The ZIP archives and OpenElections checkout are local build inputs. The generated browser assets are tracked in this repository.

On a fresh checkout, clone OpenElections at the revision used for the initial atlas build.

```powershell
git clone https://github.com/openelections/openelections-data-ms.git data/openelections-data-ms
git -C data/openelections-data-ms checkout --detach 7a79e75f176516b0f8f26bcca210afad27eb3d23
```

```powershell
# Rebuild geometry and crosswalks, then generate district and contest slices
.\.venv\Scripts\python.exe scripts\build_ms_atlas.py

# Rebuild crosswalks and geometry first, then regenerate only contest outputs
.\.venv\Scripts\python.exe scripts\build_ms_atlas.py --crosswalks-only
.\.venv\Scripts\python.exe scripts\build_ms_atlas.py --contests-only
```

| Option | Rebuilds |
| --- | --- |
| `--blocks-only` | Block-to-district CSVs from the local BEFs |
| `--legacy-crosswalk` | The 2012 TIGER VTD bridge and contest outputs |
| `--maris-2012-crosswalk` | The March 2012 historical precinct bridge and contest outputs |
| `--rdh-crosswalk` | Election-year RDH precinct bridges and contest outputs |
| `--vest-crosswalk` | Election-year VEST precinct bridges and contest outputs |

## Known Limitations

- Historic precinct splits and district reallocations are estimates. Use the reports to check how much of each contest was matched before comparing small margins.
- Madison Methodist, precinct 207, still lacks a verified November 2012 boundary or block assignment. Its 2,519 presidential votes remain unmatched. The [2012 TIGER tabblocks](data/tl_2012_28_tabblock.zip) are available for use once a county record identifies the assigned blocks.
- County and precinct source totals can differ even when every precinct-source vote has a match. The audit reports both figures.

## Contributing

For a historical precinct correction, include the county, election date, original reporting label, and a supporting map, precinct code, or block list. Rebuild the contest outputs and check the change against the county and statewide match reports.
