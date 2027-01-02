"""Build the static Mississippi atlas from the local boundary and election files."""

import argparse
import csv
from io import TextIOWrapper
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

import shapefile
from openpyxl import load_workbook
from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Point, mapping, shape
from shapely.ops import transform
from shapely.strtree import STRtree

DATA = Path(__file__).resolve().parents[1] / "data"
OFFICES = {
    "president": "president", "ussenate": "us_senate", "ushouse": "us_house",
    "unitedstatessenate": "us_senate", "unitedstateshouse": "us_house",
    "governor": "governor", "lieutenantgovernor": "lieutenant_governor",
    "attorneygeneral": "attorney_general", "secretaryofstate": "secretary_of_state",
    "statetreasurer": "treasurer", "stateauditor": "auditor",
    "commissionerofinsurance": "insurance_commissioner",
    "commissionerofagriculturecommerce": "agriculture_commissioner",
}
PRESIDENTIAL_OFFICE_SUFFIX = re.compile(r"\s+for\s+president\b.*$", re.IGNORECASE)
# Clarke's signed county recap reports two more Republican votes than the
# statewide certification. Preserve each count at its original geography.
# https://www.sos.ms.gov/elections/electionresults/2014General/county%20Recaps/Clarke.pdf#page=4
PRECINCT_RECAP_PARTY_TOTALS = {
    (2014, "us_senate", "CLARKE"): {"DEM": 1275, "REP": 2762, "REFORM": 98},
}
PLANS = {
    ("congressional", 2022): "MS_USCongDists_2022",
    ("state_house", 2022): "MS_HouseDists_Mar292022",
    ("state_senate", 2022): "MS_SenateDists_Mar2022",
    ("state_house", 2026): "MS_House_2026",
    ("state_senate", 2026): "MS_Senate_2026",
}


BEFS = {
    ("congressional", 2022): "HB384-Congress_blockeq_01252022.xlsx",
    ("state_house", 2022): "JR1_BlockEq_032822.xlsx",
    ("state_senate", 2022): "JR202_blockeq_032822.xlsx",
    ("state_house", 2026): "HouseFINAL_BLOCKEQ_12.08.26.xlsx",
    ("state_senate", 2026): "SenateFINAL_blockEQ12082026.xlsx",
}
DISTRICT_NAMES = {"congressional": ("Congressional", "CD", 2),
                  "state_house": ("State House", "HD", 3),
                  "state_senate": ("State Senate", "SD", 3)}


def json_file(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def shapes(stem, counties=None):
    source_dir = DATA / "census" if stem.startswith("tl_") or stem in ("MS_CENSUSBlocks_2000", "maris_precincts_2012") else DATA
    path = source_dir / f"{stem}.zip"
    with ZipFile(path) as archive:
        projection = next(name for name in archive.namelist() if name.lower().endswith(".prj"))
        crs = CRS.from_wkt(archive.read(projection).decode())
    convert = Transformer.from_crs(crs, 5070, always_xy=True).transform
    with shapefile.Reader(str(path)) as reader:
        for record in reader.iterShapeRecords():
            properties = record.record.as_dict()
            if counties is not None and properties.get("COUNTYFP10") not in counties:
                continue
            geometry = make_valid(transform(convert, shape(record.shape.__geo_interface__)))
            yield properties, geometry


def geojson(name, records):
    convert = Transformer.from_crs(5070, 4326, always_xy=True).transform
    features = []
    for properties, geometry in records:
        simplified = geometry.simplify(25, preserve_topology=True)
        features.append({"type": "Feature", "properties": properties,
                         "geometry": mapping(transform(convert, simplified))})
    path = DATA / f"{name}.geojson"
    path.parent.mkdir(parents=True, exist_ok=True)
    feature_lines = ",\n".join("    " + json.dumps(feature, separators=(",", ":")) for feature in features)
    path.write_text(
        '{\n  "type": "FeatureCollection",\n  "features": [\n' + feature_lines + '\n  ]\n}\n',
        encoding="utf-8",
    )


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def precinct_name(value):
    value = re.sub(r"\s+(voting district|precinct)$", "", (value or "").strip(), flags=re.I)
    value = re.sub(r"^precinct\s+(?=[0-9]+$)", "", value, flags=re.I)
    value = re.sub(r"\bno\.\s*(?=[0-9]+$)", "", value, flags=re.I)
    return normalized(value)


# Strip reporting-unit prefixes only where the county uses that format.
REPORTING_PREFIX = {
    "adams": r"^dist(?:rict)?\.?\s*\d+\s*[,/-]\s*",
    "hinds": r"^jackson\s+prec(?:inct)?\.?\s+(?=\d+$)",
    "lauderdale": r"^\d{3}\s*-\s*",
    "marshall": r"^[1-5]\s+",
    "monroe": r"^[1-5]\s+",
    "pike": r"^\(\d+\)\s*",
    "rankin": r"^\d{3}\s+(?=[a-z])",
    "scott": r"^beat\s*\d+\s*/\s*",
    "sunflower": r"^\d{2}\s*-\s*",
}
LABEL_ALIASES = {
    "adams": {"northside": "Northside School"},
    "desoto": {"hackscrossroad": "Hack's Cross"},
    "grenada": {"box1southsidechurchofchrist": "Grenada Box 1 Southside Church of Christ"},
    "harrison": {"eastmisscity": "East Mississippi City", "eorangegrove": "East Orange Grove",
                 "worangegrove": "West Orange Grove"},
    "leflore": {"northgwd": "North Greenwood"},
    "panola": {"courtlandbaptistchurch": "Courtland Baptist", "mtolivetfiredept": "Mt. Olivet"},
    "jackson": {"fontainebleau": "Fountainbleau", "gracebaptistchurch": "Grace Baptist"},
    "madison": {"ridgelandrecreationcenter": "Ridgeland Recreational Center",
                "traceridgebaptistchurch": "Trace Ridge",
                "highlandcolonybaptist": "Highland Colony Bap. Ch.",
                "ridgeland1stmethodistchurch": "Ridgeland First Meth. Ch."},
    "pike": {"smccworkforcetrainingctr": "SMCC Work Force Training Center",
             "johnstonchapelmethchurch": "Johnston Chapel Methodist Church"},
    "rankin": {"eaststeencreek": "East Steens Creek", "weststeencreek": "West Steens Creek",
               "highlandspatrickfarms": "Highland/Patrick Farms",
               "ecrossgate": "East Crossgates", "wcrossgates": "West Crossgates",
               "castlewoodsw": "Castlewoods West"},
    "washington": {"busterbrowncommunitycenter": "Buster Brown Comm. Center",
                   "stjamesepiscopalchurch": "St. James Epis. Church",
                   "covenantpresbyterianchurch": "Covenant Presbyterian",
                   "washingtoncountyconventioncenter": "Washington Co. Convention Center"},
}


def match_precinct(county, label, names):
    exact = names.get((county, precinct_name(label)))
    if exact:
        return exact, "name"
    prefix = REPORTING_PREFIX.get(county)
    clean_label = re.sub(prefix, "", label, flags=re.I) if prefix else label
    name = precinct_name(clean_label)
    alias = LABEL_ALIASES.get(county, {}).get(name)
    if alias:
        name = precinct_name(alias)
    if county == "pontotoc":
        base, _, suffix = clean_label.rpartition(" ")
        words = base.split()
        if words and suffix.casefold() == "".join(word[0] for word in words).casefold():
            name = precinct_name(base)
        elif re.fullmatch(r"pontotoc\s+([1-5])\s+p\1", clean_label, re.I):
            name = precinct_name(base)
        elif base and 2 <= len(suffix) <= 3 and suffix.isalpha() and precinct_name(base).startswith(suffix.lower()):
            name = precinct_name(base)
    key = names.get((county, name))
    if key and county == "marshall" and clean_label != label:
        # Preserve the reporting district for names such as 2 Cayce and 3 Cayce.
        code = key.rsplit(" - ", 1)[-1]
        if not code.isdecimal() or len(code) != 6 or code[3] != label[0]:
            key = None
    return (key, "alias" if alias else "reporting_label") if key else (None, "unmatched")


def precinct_index(properties):
    names = defaultdict(set)
    for p in properties:
        names[(normalized(p["county_nam"]), precinct_name(p["precinct_full_name"]))].add(p["precinct_norm"])
    return {key: next(iter(values)) for key, values in names.items() if len(values) == 1}


def boundary_properties(path):
    return [feature["properties"] for feature in json.loads(path.read_text(encoding="utf-8"))["features"]]


def friendly_names(properties):
    counties = defaultdict(dict)
    for p in sorted(properties, key=lambda p: p["precinct_norm"]):
        label = " ".join(p["precinct_full_name"].split())
        if label:
            counties[p["county_nam"].upper()][p["prec_id"]] = f"Precinct {label}" if label.isdecimal() else label
    json_file(DATA / "precinct_friendly_names.json", {
        "version": 1,
        "generated_from": ["data/census/tl_2020_28_vtd20/tl_2020_28_vtd20.geojson"],
        "counties": dict(counties),
    })


LEGACY_CROSSWALK = DATA / "crosswalks/precinct_vtd_2012_to_vtd_2020.csv"
MARIS_2012_CROSSWALK = DATA / "crosswalks/precinct_maris_2012_to_vtd_2020.csv"
MARIS_2012_SOURCE = DATA / "census/maris_precincts_2012.zip"
MARIS_2012_COUNTIES = {"033", "047", "059", "089"}
MARIS_2012_SELECTED_LABEL_COUNTIES = {"desoto", "jackson"}
LEGACY_YEARS = {2010, 2011, 2012, 2014, 2015, 2016}
HISTORICAL_AREA_YEARS = {2010, 2011, 2012, 2014}
# The county canvass abbreviates these names. The full forms appear in
# contemporaneous Hinds precinct lists and the Census VTD file.
HINDS_2012_ABBREVIATIONS = {
    "sr": "Spring Ridge", "b1": "Byram 1", "b2": "Byram 2",
    "c1": "Clinton 1", "c2": "Clinton 2", "c3": "Clinton 3",
    "c4": "Clinton 4", "c5": "Clinton 5", "c6": "Clinton 6",
    "r1": "Raymond 1", "r2": "Raymond 2", "pn": "Pinehaven",
    "ed": "Edwards", "ob": "Old Byram", "bo": "Bolton", "dg": "Dry Grove",
    "ti": "Tinnin", "ch": "Chapel Hill", "u1": "Utica 1", "u2": "Utica 2",
    "po": "Pocahontas", "le": "Learned", "br": "Brownsville", "st": "St. Thomas",
}
HISTORICAL_AREA_ALIASES = {
    ("forrest", "thames"): "Thames School",
    ("grenada", "box4"): "Grenada Box 4",
    ("lafayette", "oxford3"): "West Spring Hill - Oxford 3",
    ("washington", "elkslodge"): "Elks Club",
}
# Confirmed names and abbreviations in the Census VTDs and the local RDH crosswalk.
VTD20_ELECTION_ALIASES = {
    ("forrest", "barmac"): "Barrontown-Macedonia",
    ("forrest", "thames"): "Thames School",
    ("lafayette", "oxford3"): "West Spring Hill - Oxford 3",
    ("madison", "firstpresbyterianmadison"): "1st Presbyterian",
    ("madison", "camdencommunitycenter"): "Camden",
    ("madison", "cantonandersonlodge"): "Anderson Lodge",
    ("madison", "cantonsouthlibertybaptistchurch"): "Canton South Liberty",
    ("madison", "cantonstpaulmethodistchurch"): "Canton St. Paul Methodist",
    ("madison", "cedargrovebaptistchurch"): "Cedar Grove",
    ("madison", "chinagroveamechurch"): "China Grove",
    ("madison", "colonialheightsbaptistchurch"): "Colonial Heights",
    ("madison", "couparieunitedmethodistchurch"): "Couparle",
    ("madison", "fearnschapelfreewillbaptist"): "Ferns Chapel Freewill",
    ("madison", "franklinbaptistchurch"): "Frankin Baptist Church",
    ("madison", "greatermtlevifullgospel"): "Greater Mt. Levi Church",
    ("madison", "mthopembchurch"): "Mount Hope",
    ("madison", "northbaybayviewclubhouse"): "NorthBay",
    ("madison", "pleasantgiftbaptistchurch"): "Pleasant Gift Church",
    ("madison", "pleasantgreenmbchurch"): "Pleasant Green",
    ("madison", "sunnybrookretirementvillage"): "SunnyBrook",
    ("madison", "twinlakesbaptistchurch"): "Twin Lakes Baptist",
    ("madison", "gluckstadtstjoecatholic"): "Gluckstadt",
    ("madison", "highlandcolonybaptistchurch"): "Highland Colony Bap. Ch.",
    ("madison", "parkwaypentecostalchurch"): "Parkway Church",
    ("madison", "ridgeld1stmethodistchurch"): "Ridgeland First Meth. Ch.",
    ("oktibbeha", "hickorygrove"): "Hickory Grove/Southeast Oktibbeha",
    ("sunflower", "13indianola1southeast"): "Indianola Southeast",
    ("tishomingo", "iuka"): "Luka",
    ("washington", "elkslodge"): "Elks Club",
}
RECIPROCAL_OVERLAP_MIN = 0.95


def build_legacy_crosswalk(precincts, stem="tl_2012_28_vtd10", output=LEGACY_CROSSWALK, counties=None):
    by_county = defaultdict(list)
    for p, geometry in precincts:
        by_county[p["COUNTYFP20"]].append((p, geometry))
    indexes = {}
    for county, records in by_county.items():
        indexes[county] = STRtree([geometry for _, geometry in records])
    rows = []
    for old, geometry in shapes(stem, counties):
        county = old["COUNTYFP10"]
        records = by_county[county]
        for index in indexes[county].query(geometry, predicate="intersects"):
            current, target = records[index]
            area = geometry.intersection(target).area
            if not area:
                continue
            source_share = area / geometry.area
            target_share = area / target.area
            rows.append((current["county_nam"].upper(), old["GEOID10"], old["NAME10"],
                         current["GEOID20"], current["precinct_norm"], area, source_share,
                         target_share, int(min(source_share, target_share) >= RECIPROCAL_OVERLAP_MIN)))
    csv_file(output,
             ("county", "source_geoid10", "source_precinct", "target_geoid20", "precinct_key",
              "intersect_area_m2", "source_area_share", "target_area_share", "usable_name_bridge"),
             sorted(rows))


def read_legacy_name_bridge(names):
    candidates = defaultdict(set)
    source_ids = defaultdict(set)
    if not LEGACY_CROSSWALK.exists():
        return {}
    with LEGACY_CROSSWALK.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = (normalized(row["county"]), precinct_name(row["source_precinct"]))
            source_ids[key].add(row["source_geoid10"])
            if row["usable_name_bridge"] == "1" and key not in names:
                candidates[key].add(row["precinct_key"])
    return {key: next(iter(targets)) for key, targets in candidates.items()
            if len(source_ids[key]) == 1 and len(targets) == 1}


LAUDERDALE_NUMBER_NAMES = {
    name: str(number) for number, name in enumerate((
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
        "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
        "seventeen", "eighteen", "nineteen", "twenty",
    ))
}
PEARL_RIVER_HISTORICAL_NAMES = {
    "picayunesouthside": "Picayune 1 South",
    "picayuneeastsideannex": "Picayune 1 East",
    "hideawaynorthhill": "Hide-A-Way North Hills",
    "ceasar": "Caesar",
}

# Polling-place labels in the 2008 county recaps and their 2010 Census VTD
# names. The Greene, Panola and Perry renames also appear in the VEST bridge.
RECAP_2008_VTD10_ALIASES = {
    "greene": {"washingtonneely": "Washington"},
    "grenada": {
        "box1votechbuilding": "Grenada Box 1", "box2grenadacooffice": "Grenada Box 2",
        "box3cityauditorium": "Grenada Box 3", "box4carriedotson": "Grenada Box 4",
        "box5eocbuilding": "Grenada Box 5", "tieplantschool": "Tie Plant",
        "holcombcommunitycenter": "Holcomb", "elliottvolfirestation": "Elliott",
        "sweethomehol2firestat": "Sweethome", "gorespringscommcenter": "Gore Springs",
        "futheyville1stpentecost": "Futheyville", "providencegoresprcomm": "Providence",
        "mtneboparkersgrocery": "Mt. Nebo", "pleasantgrovecommuncen": "Pleasant Grove",
        "geeslinfirestation": "Geeslin", "hardy2volgeeslinfirestation": "Hardy",
    },
    "monroe": {
        "amoryfirst": "Amory 1", "bigbee": "Bigbee 1", "amorysecond": "Amory 2",
        "aberdeenthird": "Aberdeen 3", "northaberdeen": "North Aberdeen 4",
        "southaberdeen": "South Aberdeen 4", "amoryfifth": "Amory 5",
    },
    "oktibbeha": {
        "northstarkvilledistrict2": "North Starkville 2",
        "northstarkvilledistrict3": "North Starkville 3", "gillespie": "Gillespie Street Center",
    },
    "panola": {"plesantmount": "Pleasant Mount", "eastbatesville": "East Batesville 5"},
    "perry": {
        "newaugustacommunitycenter": "New Augusta Elementary",
        "beaumontdistrict1": "Beaumont Library", "beaumontseniorcitizens": "Beaumont City Hall",
        "richtonhollystreet": "Holly Street", "courthouse": "N.A. Courthouse",
    },
}


def recap_2008_vtd10_label(county, label):
    if county == "pike":
        # The 2010 Census uses the precinct number as the VTD name.
        number = re.match(r"^\((\d+)\)", label)
        if number:
            return str(int(number[1]))
    elif county == "monroe":
        label = re.sub(r"\s+[1-5]f[1-6]$", "", label, flags=re.I)
    elif county == "perry":
        label = re.sub(r"\s+\d{4}$", "", label)
    return RECAP_2008_VTD10_ALIASES.get(county, {}).get(precinct_name(label), label)


def lauderdale_number_name(label):
    match = re.fullmatch(r"\d{3}\s*-\s*([a-z]+)", label, flags=re.I)
    return LAUDERDALE_NUMBER_NAMES.get(match[1].lower()) if match else None


# Reporting names from the 2012 county recaps. The November 13 Harrison board
# order identifies Long Beach 1–4 as codes 307–310. MARIS's georeferenced
# 2012 maps locate the other Harrison labels, plus Madison's Victory Christian.
# Remaining Madison aliases use 2016 VEST IDs corroborated by at least 95%
# reciprocal overlap with the older Census polygon. Allocation uses that older
# polygon. The source MARIS PDFs are in data/census.
ARCHIVE_2012_LABELS = {
    # DeSoto's official 2012 precinct report identifies Civic Center (0403)
    # and Eudora (0406). The March MARIS layer calls the latter Endora.
    ("desoto", "civiccenter"): "Civic Center",
    ("desoto", "eudora"): "Endora",
    ("desoto", "hornlakeintermediate"): "Horn Lake Intermediate School",
    # Jackson's 2012 recap abbreviates these polling names. JR 201 and
    # the March MARIS layer identify the corresponding full names.
    ("jackson", "osarmory"): "Ocean Springs Armory",
    ("jackson", "oscommunityctr"): "Ocean Springs Comm Center",
    ("jackson", "villamaria"): "Villia Maria",
    # The 2016 VEST IDs confirm these names against the historical VTDs.
    ("forrest", "barmac"): "Barrontown-Macedonia",
    ("forrest", "petalciviccenter"): "East Petal",
    ("forrest", "petalmasonic"): "Petal Masonic Lodge",
    ("rankin", "castlewoodseast"): "Castlewoods",
    ("harrison", "longbeach1"): "307",
    ("harrison", "longbeach2"): "308",
    ("harrison", "longbeach3"): "309",
    ("harrison", "longbeach4"): "310",
    ("harrison", "epasschristian"): "302",
    ("harrison", "wpasschristian"): "304",
    ("harrison", "gulfport3"): "401",
    ("harrison", "gulfport4"): "205",
    ("harrison", "gulfport7"): "207",
    ("harrison", "gulfport9"): "403",
    ("harrison", "gulfport15"): "408",
    ("harrison", "eastlizana"): "202",
    ("harrison", "eastlyman"): "203",
    ("harrison", "westlyman"): "210",
    ("harrison", "westmisscity"): "215",
    ("harrison", "biloxi1"): "101",
    ("harrison", "biloxi2"): "102",
    ("harrison", "biloxi4"): "104",
    ("harrison", "biloxi5"): "105",
    ("harrison", "biloxi6"): "106",
    ("harrison", "biloxi7"): "107",
    ("harrison", "gulfport11"): "208",
    ("harrison", "gulfport12"): "209",
    ("harrison", "vidalla"): "315",
    # The county board's November 19, 2007 order designates this polling
    # location for Madison 2; the November 2012 recap uses the location name.
    ("madison", "madisoncommunitycenter"): "Madison 2",
    ("madison", "fbcmadisoncampus"): "Madison 3",
    ("madison", "firstpresbyterianmadison"): "Madison 1",
    ("madison", "victorychristiancommchurch"): "Victory Baptist Church",
    ("madison", "fearnschapelfreewillbaptist"): "Flora",
    ("madison", "greatermtlevifullgospel"): "Liberty",
    ("madison", "cedargrovebaptist"): "Cedar Grove",
    ("madison", "madcobaptistfamilylifect"): "Mad. Co. Bap. Fam. Lf.Ct",
    # This spelling is shown in MARIS's 2012 City of Madison map.
    ("madison", "whisperlake"): "Whispering Lake",
    ("madison", "farmhaven"): "Luther Branson School",
    ("madison", "ridgelandprecinct4"): "Ridgeland 4",
}


def maris_2012_destinations(county, label, bridge):
    # The archive contains a named Victory Baptist polygon but the 2012 map
    # puts Victory Christian inside it. The returns list both separately.
    if (county, label) == ("madison", "victorybaptist"):
        return None
    if county in MARIS_2012_SELECTED_LABEL_COUNTIES and (county, label) not in ARCHIVE_2012_LABELS:
        return None
    name = ARCHIVE_2012_LABELS.get((county, label), label)
    entries = bridge.get((county, precinct_name(name)), ())
    return [(key, weight, "historical_2012_maris_area") for key, weight, _ in entries]


def historical_destinations(year, county, label, bridge):
    normalized_label = precinct_name(label)
    archive_name = ARCHIVE_2012_LABELS.get((county, normalized_label)) if year == 2012 else None
    if archive_name:
        archived = bridge.get((county, precinct_name(archive_name)), ())
        return [(key, weight, "historical_2012_archive_area") for key, weight, _ in archived]
    historic = (recap_2008_vtd10_label(county, label) if year == 2008
                else HISTORICAL_AREA_ALIASES.get((county, normalized_label), label))
    if year == 2012 and county == "hinds":
        historic = HINDS_2012_ABBREVIATIONS.get(normalized_label, historic)
    if county == "lauderdale":
        historic = lauderdale_number_name(label) or historic
    if county == "pearlriver":
        beat = re.search(r"\b(?:beat|bt\.?)\s*([1-5])\b", label, flags=re.I)
        if beat:
            name = " ".join((label[:beat.start()] + " " + label[beat.end():]).split())
            number = beat[1]
            canonical = PEARL_RIVER_HISTORICAL_NAMES.get(precinct_name(name))
            if canonical:
                return bridge.get((county, precinct_name(canonical), number))
            tail = label[beat.end():].strip()
            if tail:
                with_number = f"{label[:beat.start()].strip()} {number} {tail}"
            else:
                with_number = f"{name} {number}"
            return (bridge.get((county, precinct_name(with_number), number))
                    or bridge.get((county, precinct_name(name), number)))
    return bridge.get((county, precinct_name(historic)))


def read_historical_area_bridge(path=LEGACY_CROSSWALK):
    """Translate unique reporting names using their own vintage's geometry."""
    if not path.exists():
        return {}
    sources = defaultdict(lambda: defaultdict(list))
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            name = (normalized(row["county"]), precinct_name(row["source_precinct"]))
            source_id = row["source_geoid10"]
            piece = (row["precinct_key"], float(row["source_area_share"]))
            sources[name][source_id].append(piece)
            if name[0] == "pearlriver":
                sources[(*name, source_id[5])][source_id].append(piece)
    bridge = {}
    for name, groups in sources.items():
        if len(groups) != 1:
            continue
        pieces = [(key, share) for key, share in next(iter(groups.values())) if share >= 0.005]
        coverage = sum(share for _, share in pieces)
        if 0.98 <= coverage <= 1.0001:
            bridge[name] = [(key, share / coverage, "legacy_vtd10_area") for key, share in sorted(pieces)]
    return bridge


def boundary_assets():
    counties = sorted(shapes("tl_2020_28_county20"),
                      key=lambda record: record[0]["NAME20"].casefold())
    geojson("census/tl_2020_28_county20", counties)
    county_names = {p["COUNTYFP20"]: p["NAME20"] for p, _ in counties}
    precincts = []
    vtds = list(shapes("tl_2020_28_vtd20"))
    uppercase_ids = Counter(p["GEOID20"].upper() for p, _ in vtds)
    for p, geometry in vtds:
        county = county_names[p["COUNTYFP20"]]
        original_code = p["VTDST20"]
        code = original_code.upper()
        if uppercase_ids[p["GEOID20"].upper()] > 1 and original_code != code:
            # Census distinguishes these Jackson County VTDs by case alone.
            code += "-LC"
        key = f"{county.upper()} - {code}"
        precincts.append(({"county_nam": county, "prec_id": code, "precinct_norm": key,
                           "precinct_name": f"{county} - {code}", "precinct_full_name": p["NAME20"],
                           "COUNTYFP20": p["COUNTYFP20"], "GEOID20": p["GEOID20"]}, geometry))
    precincts.sort(key=lambda record: record[0]["precinct_norm"])
    geojson("census/tl_2020_28_vtd20/tl_2020_28_vtd20", precincts)
    geojson("precinct_centroids", [(p, geom.representative_point()) for p, geom in precincts])
    friendly_names(p for p, _ in precincts)
    return precincts, precinct_index(p for p, _ in precincts), {
        normalized(name): name.upper() for name in county_names.values()
    }


def build_crosswalk(precincts, scope, year, stem):
    districts = sorted(((int(p["DISTRICT"][2:]), g) for p, g in shapes(stem)), key=lambda pair: pair[0])
    title = {"congressional": "Congressional", "state_house": "State House",
             "state_senate": "State Senate"}[scope]
    plan = f"ms_{scope}_{year}"
    geojson(f"tileset/{plan}_tileset", [({"DISTRICT": num, "district_id": num, "NAME": f"{title} District {num}"}, g)
                   for num, g in districts])
    geometries = [g for _, g in districts]
    index = STRtree(geometries)
    fields = ("precinct_key,district,district_geoid,district_name,intersect_area_m2,"
              "precinct_area_m2,area_weight,district_num,district_code,district_label,"
              "district_type,target_year,plan_id,plan_label")
    path = crosswalk_path(scope, year)
    path.parent.mkdir(exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields.split(","))
        for p, geometry in precincts:
            key = p["precinct_norm"]
            overlaps = []
            for i in sorted(index.query(geometry, predicate="intersects")):
                area = geometry.intersection(geometries[i]).area
                if area > 0:
                    overlaps.append((districts[i][0], area))
            covered = sum(area for _, area in overlaps)
            if not covered:
                raise ValueError(f"No {plan} intersection for {key}")
            for num, area in overlaps:
                # Normalize across intersections to account for coastal boundary differences.
                weight = area / covered
                width = 2 if scope == "congressional" else 3
                code = f"{num:0{width}d}"
                writer.writerow((key, code, f"28{code}", f"{title} District {num}", area,
                                 geometry.area, weight, num, code, f"{title} {code}", scope,
                                 year, plan, f"Mississippi {title} {year} lines"))


def build_block_crosswalks():
    census_blocks = DATA / "census" / "tl_2020_28_tabblock20.zip"
    with shapefile.Reader(str(census_blocks)) as reader:
        blocks = {row["GEOID20"] for row in reader.iterRecords(fields=["GEOID20"])}
    output = DATA / "crosswalks"
    output.mkdir(exist_ok=True)
    fields = ("block_geoid20,countyfp20,district,district_geoid,district_name,district_code,"
              "district_label,district_type,target_year,plan_id,plan_label,area_weight")
    for (scope, year), source in BEFS.items():
        assignments = {}
        workbook = load_workbook(DATA / source, read_only=True, data_only=True)
        try:
            for raw_block, raw_district in workbook.active.iter_rows(max_col=2, values_only=True):
                block = str(raw_block).strip()
                if not re.fullmatch(r"28[0-9]{13}", block):
                    continue
                district = str(raw_district).strip()
                if block in assignments or not re.fullmatch(r"28[0-9]{2,3}", district):
                    raise ValueError(f"Invalid block assignment in {source}: {block}, {district}")
                assignments[block] = int(district[2:])
        finally:
            workbook.close()
        if assignments.keys() != blocks:
            raise ValueError(f"{source}: {len(blocks - assignments.keys())} missing blocks, "
                             f"{len(assignments.keys() - blocks)} unknown blocks")

        boundary_zip = DATA / (PLANS[scope, year] + ".zip")
        with shapefile.Reader(str(boundary_zip)) as reader:
            districts = {int(row["DISTRICT"][2:]) for row in reader.iterRecords(fields=["DISTRICT"])}
        if set(assignments.values()) != districts:
            raise ValueError(f"{source}: BEF and boundary district numbers differ")

        title, prefix, width = DISTRICT_NAMES[scope]
        plan = f"ms_{scope}_{year}"
        with (output / f"block20_to_{plan}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(fields.split(","))
            for block, district in sorted(assignments.items()):
                code = f"{district:0{width}d}"
                writer.writerow((block, block[2:5], code, f"28{code}", f"{title} District {district}",
                                 code, f"{prefix}-{code}", scope, year, plan,
                                 f"Mississippi {title} {year} Block Equivalency File", "1.0"))
        print(f"{plan}: {len(assignments):,} Census blocks assigned to {len(districts)} districts")


def crosswalk_path(scope, year):
    return DATA / "crosswalks" / f"precinct_to_ms_{scope}_{year}.csv"


def read_crosswalk(scope, year):
    weights = defaultdict(list)
    with crosswalk_path(scope, year).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            weights[row["precinct_key"]].append((int(row["district_num"]), float(row["area_weight"])))
    return weights


def rdh_crosswalk_path(year):
    return DATA / "crosswalks" / f"precinct_rdh_{year}_to_vtd_2020.csv"


def rdh_source_years():
    return sorted(int(path.name.split("_")[1]) for path in DATA.glob("ms_????_gen_2020_blocks_csv.zip"))
# RDH's Scooba record combines the alphabetic reporting halves.
RDH_LABEL_ALIASES = {("kemper", "scoobaal"): "scooba", ("kemper", "scoobamz"): "scooba"}


def build_rdh_crosswalks(precincts):
    block_shape = DATA / "census/tl_2020_28_tabblock20.zip"
    target_counties = defaultdict(list)
    county_names = {}
    for properties, geometry in precincts:
        county_names[properties["COUNTYFP20"]] = properties["county_nam"].upper()
        target_counties[properties["COUNTYFP20"]].append((properties["precinct_norm"], geometry))
    indexes = {county: STRtree([geometry for _, geometry in targets])
               for county, targets in target_counties.items()}
    project = Transformer.from_crs(4269, 5070, always_xy=True)
    block_targets = {}
    fields = ["GEOID20", "COUNTYFP20", "INTPTLON20", "INTPTLAT20"]
    with shapefile.Reader(str(block_shape)) as reader:
        for block in reader.iterRecords(fields=fields):
            county = block["COUNTYFP20"]
            point = Point(project.transform(float(block["INTPTLON20"]), float(block["INTPTLAT20"])))
            hits = indexes[county].query(point, predicate="within")
            if len(hits) == 1:
                block_targets[block["GEOID20"]] = target_counties[county][hits[0]][0]

    for year in rdh_source_years():
        build_rdh_year_crosswalk(year, county_names, block_targets, target_counties, indexes)


def build_rdh_year_crosswalk(year, county_names, block_targets, target_counties, indexes):
    precinct_archive = DATA / f"ms_{year}_gen_prec.zip"
    block_archive = DATA / f"ms_{year}_gen_2020_blocks_csv.zip"
    sources = {}
    county_codes = {normalized(name): code for code, name in county_names.items()}
    total_vap = Counter()
    by_vap = defaultdict(Counter)
    with ZipFile(block_archive) as archive, archive.open(f"ms_{year}_gen_2020_blocks.csv") as handle:
        for row in csv.DictReader(TextIOWrapper(handle, encoding="utf-8-sig")):
            rdh_id = row["PRECINCTID"]
            source_county, separator, label = rdh_id.partition("-:-")
            county = county_codes.get(normalized(source_county))
            if not separator or not label.strip() or not county:
                continue
            sources[rdh_id] = county, label.strip()
            vap = int(row["VAP_MOD"])
            if vap <= 0:
                continue
            total_vap[rdh_id] += vap
            key = block_targets.get(row["GEOID20"])
            if key and key.startswith(county_names[county] + " - "):
                by_vap[rdh_id][key] += vap

    projection = None
    shape_sources = {}
    if precinct_archive.exists():
        stem = f"ms_{year}_gen_all_prec/ms_{year}_gen_all_prec"
        with ZipFile(precinct_archive) as archive:
            crs = CRS.from_wkt(archive.read(stem + ".prj").decode())
        projection = Transformer.from_crs(crs, 5070, always_xy=True).transform
        with shapefile.Reader(str(precinct_archive) + "/" + stem + ".shp") as reader:
            # The 2024 DBF uses uppercase field names; 2026 uses title case for Precinct.
            fields = {field[0].upper(): field[0] for field in reader.fields[1:]}
            selected = [fields[name] for name in ("UNIQUE_ID", "COUNTYFP", "PRECINCT")]
            for record in reader.iterShapeRecords(fields=selected):
                values = record.record.as_dict()
                rdh_id, county, label = (values[field] for field in selected)
                if label and precinct_name(label):
                    sources[rdh_id] = county, label.strip()
                    shape_sources[rdh_id] = record.shape

    rows = []
    for rdh_id, (county, label) in sources.items():
        by_key = by_vap[rdh_id]
        covered = sum(by_key.values())
        total = total_vap[rdh_id]
        coverage = covered / total if total else 0
        method = f"rdh_{year}_block_vap"
        if coverage < 0.95:
            precinct_shape = shape_sources.get(rdh_id)
            if precinct_shape is None:
                continue
            source = make_valid(transform(projection, shape(precinct_shape.__geo_interface__)))
            by_key = {}
            for index in indexes[county].query(source, predicate="intersects"):
                key, target = target_counties[county][index]
                area = source.intersection(target).area
                if area > 0:
                    by_key[key] = area
            if not source.area or sum(by_key.values()) < 0.95 * source.area:
                continue
            method = f"rdh_{year}_area"
        denominator = sum(by_key.values())
        for key, weight in sorted(by_key.items()):
            rows.append((county_names[county], label, rdh_id, key, weight / denominator, method,
                         total, covered, coverage))
    csv_file(rdh_crosswalk_path(year), ("county", "source_precinct", "source_precinct_id", "precinct_key",
             "weight", "match_method", "source_vap", "matched_vap", "vap_coverage"), sorted(rows))


def read_election_crosswalk(path):
    if not path.exists():
        return {}
    sources = defaultdict(lambda: defaultdict(list))
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = (normalized(row["county"]), precinct_name(row["source_precinct"]))
            sources[key][row["source_precinct_id"]].append(
                (row["precinct_key"], float(row["weight"]), row["match_method"])
            )
    return {key: next(iter(groups.values())) for key, groups in sources.items() if len(groups) == 1}


VEST_CONTESTS = {
    2016: ("president", "G16PREDCLI", "G16PRERTRU"),
    2018: ("us_senate", "G18USSDBAR", "G18USSRWIC"),
    2019: ("governor", "G19GOVDHOO", "G19GOVRREE"),
    2020: ("president", "G20PREDBID", "G20PRERTRU"),
}


VEST_LABEL_ALIASES = {
    2016: {
        ("jeffersondavis", "bassfield31"): "bassfieldhwy42",
        ("jeffersondavis", "bassfield32"): "bassfieldhwy42",
    },
    2019: {
        ("humphreys", "fourmilenorth1fn1010"): "fourmile",
        ("sharkey", "rollingforkseconddistrict"): "rollingfork2",
    },
    2020: {
        ("coahoma", "sassestreetfirestation"): "sassestfirestation",
    },
}


def vest_reporting_label(year, county, source_label):
    if county == "kemper" and source_label in ("scoobaal", "scoobamz"):
        return "scooba"
    if year == 2018 and county == "pontotoc":
        # The P suffix changes by candidate/office within each numbered precinct.
        match = re.fullmatch(r"(pontotoc[1-5])p[0-9]+", source_label)
        if match:
            return match[1]
    return VEST_LABEL_ALIASES.get(year, {}).get((county, source_label), source_label)


def vest_crosswalk_path(year):
    return DATA / "crosswalks" / f"precinct_vest_{year}_to_vtd_2020.csv"


def vest_source_path(year):
    filename = f"ms_{year}.zip"
    return next((path for path in (DATA / filename, DATA / "census" / filename) if path.exists()), None)


def vest_vote_signatures(year):
    contest, _, _ = VEST_CONTESTS[year]
    election_dir = DATA / "openelections-data-ms" / str(year)
    path = next(election_dir.glob("????????__ms__general__precinct.csv"))
    precinct_votes = defaultdict(Counter)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if OFFICES.get(normalized(row.get("office"))) != contest or (contest == "us_senate" and row.get("district", "").strip()):
                continue
            party = normalized(row.get("party"))
            if party not in ("dem", "democrat", "democratic", "d", "rep", "republican", "r"):
                continue
            votes = (row.get("votes") or "").replace(",", "").strip()
            label = (row.get("precinct") or "").strip()
            if votes.isdecimal() and label:
                precinct_votes[normalized(row["county"]), label]["D" if party.startswith("d") else "R"] += int(votes)
    labels = defaultdict(set)
    for (county, label), votes in precinct_votes.items():
        if votes["D"] > 0 and votes["R"] > 0 and votes.total() >= 25:
            labels[county, votes["D"], votes["R"]].add(label)
    return labels


def build_vest_crosswalks(precincts):
    by_county = defaultdict(list)
    for properties, geometry in precincts:
        by_county[properties["COUNTYFP20"]].append((properties, geometry))
    indexes = {county: STRtree([geometry for _, geometry in targets])
               for county, targets in by_county.items()}
    for year, (_, dem_field, rep_field) in VEST_CONTESTS.items():
        path = vest_source_path(year)
        if path is None:
            continue
        suffix = str(year)[2:]
        with ZipFile(path) as archive:
            prj = next(name for name in archive.namelist() if name.endswith(".prj"))
            project = Transformer.from_crs(CRS.from_wkt(archive.read(prj).decode()), 5070, always_xy=True).transform
        labels_by_signature = vest_vote_signatures(year)
        vest_signatures = Counter()
        sources = []
        with shapefile.Reader(str(path)) as reader:
            for entry in reader.iterShapeRecords():
                properties = entry.record.as_dict()
                county = properties[f"COUNTYFP{suffix}"]
                county_name = by_county[county][0][0]["county_nam"].upper()
                signature = (normalized(county_name), properties[dem_field], properties[rep_field])
                vest_signatures[signature] += 1
                sources.append((properties, entry.shape, county, county_name, signature))
        rows = []
        named_sources = defaultdict(set)
        for properties, _, _, county_name, _ in sources:
            label = properties[f"NAME{suffix}"]
            named_sources[normalized(county_name), precinct_name(label)].add(properties[f"GEOID{suffix}"])
        for properties, outline, county, county_name, signature in sources:
            source = make_valid(transform(project, shape(outline.__geo_interface__)))
            if not source.area:
                continue
            weights = {}
            for index in indexes[county].query(source, predicate="intersects"):
                target, geometry = by_county[county][index]
                share = source.intersection(geometry).area / source.area
                if share >= 0.0025:
                    weights[target["precinct_norm"]] = share
            coverage = sum(weights.values())
            if not (0.95 <= coverage <= 1.001):
                continue
            source_id = properties[f"GEOID{suffix}"]
            vest_name = properties[f"NAME{suffix}"]
            labels = {vest_name: "vest_name_area"}
            reported = labels_by_signature.get(signature, set())
            if len(reported) == 1 and vest_signatures[signature] == 1:
                label = next(iter(reported))
                existing = named_sources.get((normalized(county_name), precinct_name(label)), set())
                if precinct_name(label) != precinct_name(vest_name) and not (existing - {source_id}):
                    labels[label] = "vest_vote_pair_area"
            for label, method in labels.items():
                for key, share in weights.items():
                    rows.append((county_name, label, source_id, vest_name, key, share / coverage, method, coverage))
        csv_file(vest_crosswalk_path(year), ("county", "source_precinct", "source_precinct_id", "vest_precinct",
                 "precinct_key", "weight", "match_method", "source_area_coverage"), sorted(rows))


def allocate_precinct_votes(votes, destinations):
    exact = [votes * weight for _, weight, _ in destinations]
    whole = [int(value) for value in exact]
    remainder = votes - sum(whole)
    order = sorted(range(len(exact)), key=lambda i: (whole[i] - exact[i], destinations[i][0]))
    for i in order[:remainder]:
        whole[i] += 1
    return zip(destinations, whole)


def district_contests_dir(year):
    return DATA / ("district_contests" if year == 2022 else f"district_contests_{year}_lines")


MARGIN_COLORS = (
    (40, "#67000d", "#08306b"),
    (30, "#a50f15", "#08519c"),
    (20, "#cb181d", "#2876b5"),
    (10, "#e93a2d", "#3f8fc9"),
    (5.5, "#f7634b", "#5b9fd0"),
    (1, "#fcae91", "#9ecae1"),
    (0.5, "#f4c9c5", "#c7ddf0"),
)


def margin_color(margin_pct, winner):
    if winner == "OTHER":
        return "#9ca3af"
    if winner in ("DEM", "REP"):
        magnitude = round(abs(margin_pct), 2)
        for threshold, republican, democratic in MARGIN_COLORS:
            if magnitude >= threshold:
                return republican if winner == "REP" else democratic
    return "#f7f7f7"


def party_totals(votes):
    parties = Counter()
    for (party, _), count in votes.items():
        parties[party] += count
    return parties


def vote_record(votes):
    parties = party_totals(votes)
    dem, rep, total = parties["DEM"], parties["REP"], sum(parties.values())
    names = {party: max((key for key in votes if key[0] == party),
                        key=votes.get, default=("", ""))[1] for party in ("DEM", "REP")}
    if votes:
        (party, _), top = votes.most_common(1)[0]
        tied = sum(value == top for value in votes.values()) > 1
        winner = "TIE" if tied else party if party in names else "OTHER"
    else:
        winner = "TIE"
    margin = rep - dem
    margin_pct = margin / total * 100 if total else 0
    return {"dem_votes": dem, "rep_votes": rep, "other_votes": total - dem - rep,
            "total_votes": total, "dem_candidate": names["DEM"], "rep_candidate": names["REP"],
            "margin": margin, "margin_pct": margin_pct,
            "winner": winner, "color": margin_color(margin_pct, winner)}


def election_rows(path, counties, names, audit=None, legacy=None, rdh=None, legacy_area=None, vest=None, maris_2012=None):
    year = int(path.parent.parent.name if path.parent.name == "counties" else path.parent.name)
    county_votes = defaultdict(Counter)
    precinct_votes = defaultdict(Counter)
    house_by_district = defaultdict(Counter)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            office = OFFICES.get(normalized(row.get("office")))
            district = (row.get("district") or "").strip()
            if office == "us_senate" and district:
                continue
            county_key = normalized(row.get("county"))
            if county_key == "jeffdavis":
                county_key = "jeffersondavis"
            county = counties.get(county_key)
            raw_votes = (row.get("votes") or "").replace(",", "").strip()
            if not office or not county or not raw_votes.isdecimal():
                continue
            count = int(raw_votes)
            party = (row.get("party") or "").strip().upper()
            candidate_name = (row.get("candidate") or "").strip()
            if office == "president":
                candidate_name = PRESIDENTIAL_OFFICE_SUFFIX.sub("", candidate_name)
            candidate = ("DEM" if party in ("D", "DEM", "DEMOCRATIC", "DEMOCRAT") else
                         "REP" if party in ("R", "REP", "REPUBLICAN") else party,
                         candidate_name)
            label = (row.get("precinct") or "").strip()
            source_label = precinct_name(label)
            # The local OpenElections reconciliation identifies these consolidated
            # 2015 rows as county subtotals embedded in the precinct file.
            if path.name == "20151103__ms__general__precinct.csv" and (
                (county_key == "desoto" and source_label == "600desotoms")
                or (county_key == "holmes" and source_label == "holmesms")
            ):
                continue
            county_votes[office, county][candidate] += count
            rdh_label = RDH_LABEL_ALIASES.get((county_key, source_label), source_label)
            destinations = rdh.get((county_key, rdh_label)) if rdh else None
            if not destinations and vest:
                vest_label = vest_reporting_label(year, county_key, source_label)
                destinations = vest.get((county_key, source_label)) or vest.get((county_key, vest_label))
            if not destinations and maris_2012:
                destinations = maris_2012_destinations(county_key, source_label, maris_2012)
            if not destinations and year == 2008 and legacy_area:
                destinations = historical_destinations(year, county_key, label, legacy_area)
            if not destinations:
                key, method = match_precinct(county_key, label, names)
                if not key and legacy:
                    key = legacy.get((county_key, source_label))
                    if key:
                        method = "legacy_geometry"
                if not key and legacy_area and year != 2008:
                    destinations = historical_destinations(year, county_key, label, legacy_area)
                if not key and year == 2008 and legacy_area and (county_key, source_label) == (
                    "oktibbeha", "hickorygrovesoutheast"
                ):
                    # VEST corroborates the combined reporting name and 2020 VTD.
                    key = names.get((county_key, "hickorygrovesoutheastoktibbeha"))
                    method = "vtd20_verified_alias"
                if not key and not destinations and year in (2019, 2020, 2022):
                    alias = VTD20_ELECTION_ALIASES.get((county_key, source_label))
                    if county_key == "lauderdale":
                        alias = lauderdale_number_name(label) or alias
                    if alias:
                        key = names.get((county_key, precinct_name(alias)))
                        if key:
                            method = "vtd20_verified_alias"
                if not destinations:
                    if audit is not None:
                        audit[office, county, label, key or "", method] += count
                    if key:
                        precinct_votes[office, key][candidate] += count
            if destinations:
                for (key, _, method), allocated in allocate_precinct_votes(count, destinations):
                    if audit is not None:
                        audit[office, county, label, key, method] += allocated
                    if allocated:
                        precinct_votes[office, key][candidate] += allocated
            if office == "us_house" and district.isdecimal():
                house_by_district[int(district)][candidate] += count
    return county_votes, precinct_votes, house_by_district


def election_assets(counties, names, plans):
    elections = DATA / "openelections-data-ms"
    manifest = []
    district_manifests = {year: [] for year in (2022, 2026)}
    county_coverage = []
    year_coverage = []
    precinct_coverage = []
    election_crosswalk = set()
    legacy = read_legacy_name_bridge(names)
    legacy_area = read_historical_area_bridge()
    maris_2012 = read_historical_area_bridge(MARIS_2012_CROSSWALK)

    def district_slice(scope, lines, office, year, results, meta):
        file = f"{scope}_{office}_{year}.json"
        for record in results.values():
            record["competitiveness"] = {"color": record.pop("color")}
        json_file(district_contests_dir(lines) / file, {
            "year": year, "scope": scope, "contest_type": office, "general": {"results": dict(sorted(results.items()))},
            "meta": {**meta, "district_lines_year": lines},
        })
        district_manifests[lines].append({"year": year, "scope": scope, "contest_type": office,
                                         "file": file, "districts": len(results), "district_lines_year": lines})

    for path in sorted(elections.glob("*/????????__ms__general__precinct.csv")):
        year = int(path.parent.name)
        rdh = read_election_crosswalk(rdh_crosswalk_path(year))
        vest = read_election_crosswalk(vest_crosswalk_path(year))
        audit = Counter()
        match_sources = {
            "legacy": legacy if year in LEGACY_YEARS else None,
            "rdh": rdh,
            "legacy_area": legacy_area if year in HISTORICAL_AREA_YEARS else None,
            "vest": vest,
            "maris_2012": maris_2012 if year == 2012 else None,
        }
        county_votes, precinct_votes, house = election_rows(
            path, counties, names, audit, **match_sources)
        consolidated_counties = set(county_votes)
        county_file = path.with_name(path.name.replace("__precinct", "__county"))
        if not county_file.exists():
            county_file = path.with_name(path.name.replace("__precinct", ""))
        county_source_offices = set()
        if county_file.exists():
            reported, _, reported_house = election_rows(county_file, counties, names)
            # The 2015 precinct reconciliation documents incomplete county
            # totals for some counties. Use that file only to fill absent rows.
            for key, votes in reported.items():
                if year != 2015 or key not in county_votes:
                    county_votes[key] = votes
                    county_source_offices.add(key[0])
            if year >= 2022 and reported_house:
                house = reported_house
        supplements_dir = DATA / "county_sources" / str(year)
        supplement = supplements_dir / path.name.replace("__precinct", "__county_supplement")
        if supplement.exists():
            reported, _, _ = election_rows(supplement, counties, names)
            county_votes.update(reported)
            county_source_offices.update(office for office, _ in reported)
        archived_recap_offices = set()
        if year in (2008, 2010, 2014, 2016):
            missing = county_votes.keys() - consolidated_counties
            pattern = f"{path.stem.removesuffix('__precinct')}__*__precinct.csv"
            archived_recaps = sorted(supplements_dir.glob(pattern))
            for local_file in [*archived_recaps, *sorted(path.parent.rglob(pattern))]:
                local_audit = Counter()
                local_match_sources = match_sources
                if year == 2008 and local_file in archived_recaps:
                    local_match_sources = {**match_sources, "legacy_area": legacy_area}
                local_totals, local_results, _ = election_rows(
                    local_file, counties, names, local_audit, **local_match_sources)
                if local_file in archived_recaps:
                    accepted = {key for key in missing & local_totals.keys()
                                if local_totals[key] == county_votes[key]}
                    archived_recap_offices.update(office for office, _ in accepted)
                else:
                    accepted = {
                        key for key in missing & local_totals.keys()
                        if party_totals(local_totals[key]) == PRECINCT_RECAP_PARTY_TOTALS.get(
                            (year, *key), party_totals(county_votes[key]))
                    }
                for (office, key), votes in local_results.items():
                    county = key.split(" - ", 1)[0]
                    if (office, county) in accepted:
                        precinct_votes[office, key].update(votes)
                for entry, votes in local_audit.items():
                    if entry[:2] in accepted:
                        audit[entry] += votes
                missing.difference_update(accepted)
        coverage_by_county = defaultdict(Counter)
        for (office, county, label, key, method), votes in audit.items():
            coverage_by_county[office, county]["source"] += votes
            coverage_by_county[office, county]["matched"] += votes if key else 0
            if key:
                election_crosswalk.add((year, county, label, key, method))
            elif votes:
                precinct_coverage.append((year, office, county, label, votes))
        for office in sorted({office for office, _ in county_votes}):
            county_totals = {
                county: vote_record(votes)
                for (kind, county), votes in sorted(county_votes.items()) if kind == office
            }
            matched = {key: v for (kind, key), v in precinct_votes.items() if kind == office}
            rows = [{"year": year, "county": key, **vote_record(v)} for key, v in sorted(matched.items())]
            file = f"{office}_{year}.json"
            statewide = Counter()
            for (kind, _), votes in county_votes.items():
                if kind == office:
                    statewide.update(votes)
            total = vote_record(statewide)
            for county, record in county_totals.items():
                coverage = coverage_by_county[office, county]
                county_coverage.append(coverage_record((year, office, county), record["total_votes"], coverage))
            aggregate = sum((coverage_by_county[office, county] for county in county_totals), Counter())
            year_coverage.append(coverage_record((year, office), total["total_votes"], aggregate))
            precinct_bridge = ("VEST election-year precinct boundaries, area-weighted to 2020 Census VTDs"
                               if vest else "RDH election-year precincts, weighted to 2020 Census VTDs"
                               if rdh else "OpenElections precinct names matched to 2020 Census VTDs")
            source = "OpenElections Mississippi"
            if office in archived_recap_offices:
                source += " and Mississippi Department of Archives and History county recaps"
                precinct_bridge = "Reporting precincts matched to 2020 Census VTDs using names and 2010 VTD overlap"
            json_file(DATA / "contests" / file, {"year": year, "contest_type": office, "rows": rows,
                      "county_totals": county_totals, "meta": {"source": source,
                      **({"county_source": "OpenElections Mississippi county returns with precinct totals where needed"}
                         if office in county_source_offices else {}),
                      "office": office, "precinct_bridge": precinct_bridge, "dem_total": total["dem_votes"], "rep_total": total["rep_votes"],
                      "other_total": total["other_votes"], "total_votes": total["total_votes"]}})
            manifest.append({"year": year, "contest_type": office, "file": file, "rows": len(rows)})
            if office == "us_house" and year >= 2022:
                if house:
                    district_slice("congressional", 2022, office, year,
                                   {num: vote_record(v) for num, v in house.items()},
                                   {"source": "OpenElections Mississippi reported district results"})
                continue
            if not rows or not total["total_votes"]:
                continue
            historical_house = office == "us_house"
            coverage_total = aggregate["source"] if (rdh or vest) and not historical_house else total["total_votes"]
            for (scope, lines), weights in plans.items():
                allocations = defaultdict(Counter)
                for key, votes in matched.items():
                    for num, weight in weights[key]:
                        for candidate, count in votes.items():
                            allocations[num][candidate] += count * weight
                results = {num: vote_record(Counter({key: round(value) for key, value in votes.items()}))
                           for num, votes in allocations.items()}
                district_slice(scope, lines, office, year, results, {
                    "source": f"{source}; area-weighted matched 2020 voting districts",
                    "precinct_bridge": precinct_bridge,
                    **({"historical_house_projection": True} if historical_house else {}),
                    "match_coverage_pct": 100 * sum(row["total_votes"] for row in rows)
                    / coverage_total,
                    "matched_precinct_keys": len(rows),
                })
    json_file(DATA / "contests/manifest.json", {"files": manifest})
    for year, entries in district_manifests.items():
        json_file(district_contests_dir(year) / "manifest.json", {"files": entries})


    coverage_fields = ("reported_votes", "precinct_source_votes", "matched_votes",
                       "unmatched_precinct_votes", "reported_minus_precinct_source", "matched_pct",
                       "precinct_source_matched_pct")
    csv_file(DATA / "reports/precinct_match_contest_summary.csv",
             ("year", "contest", *coverage_fields), sorted(year_coverage))
    csv_file(DATA / "reports/precinct_match_county_summary.csv",
             ("year", "contest", "county", *coverage_fields),
             sorted(county_coverage, key=lambda row: (row[0], row[1], -row[6], row[2])))
    csv_file(DATA / "reports/precinct_match_unmatched_labels.csv",
             ("year", "contest", "county", "source_precinct", "unmatched_votes"),
             sorted(precinct_coverage, key=lambda row: (row[0], row[1], -row[4], row[2], row[3])))
    csv_file(DATA / "crosswalks/election_precinct_to_vtd20.csv",
             ("year", "county", "source_precinct", "precinct_key", "match_method"),
             sorted(election_crosswalk))
    write_search_alias_index(election_crosswalk)


def write_search_alias_index(crosswalk):
    aliases = defaultdict(set)
    for _, county, label, key, _ in crosswalk:
        label = " ".join(label.upper().split())
        if label and not label.isdecimal():
            aliases[county, label].add(key.rsplit(" - ", 1)[-1])

    counties = defaultdict(dict)
    for (county, label), codes in sorted(aliases.items()):
        if len(codes) == 1:
            counties[county][label] = sorted(codes)
    json_file(DATA / "precinct_alias_index.json", {
        "version": 1,
        "generated_from": ["data/crosswalks/election_precinct_to_vtd20.csv"],
        "counties": dict(counties),
    })


def coverage_record(identity, reported, coverage):
    source, matched = coverage["source"], coverage["matched"]
    return (*identity, reported, source, matched, source - matched, reported - source,
            round(100 * matched / reported, 2) if reported else "",
            round(100 * matched / source, 2) if source else "")


def csv_file(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosswalks-only", action="store_true",
                        help="Build geometry and crosswalk CSVs without writing contest slices.")
    parser.add_argument("--blocks-only", action="store_true",
                        help="Build the block-to-district CSVs from the BEFs.")
    parser.add_argument("--contests-only", action="store_true",
                        help="Rebuild results and match reports using existing geometry and crosswalks.")
    parser.add_argument("--legacy-crosswalk", action="store_true",
                        help="Rebuild the 2012-to-2020 precinct bridge, friendly names, and contest slices.")
    parser.add_argument("--rdh-crosswalk", action="store_true",
                        help="Rebuild election-year precinct bridges from local RDH block CSVs and available shapefiles.")
    parser.add_argument("--vest-crosswalk", action="store_true",
                        help="Build election-vintage crosswalks from the local VEST shapefiles and rebuild contest slices.")
    parser.add_argument("--maris-2012-crosswalk", action="store_true",
                        help="Build the 2012 precinct bridge from the MARIS archive.")
    args = parser.parse_args()
    if args.maris_2012_crosswalk:
        precincts, names, counties = boundary_assets()
        build_legacy_crosswalk(precincts, MARIS_2012_SOURCE.stem, MARIS_2012_CROSSWALK, MARIS_2012_COUNTIES)
        election_assets(counties, names, {(scope, year): read_crosswalk(scope, year) for scope, year in PLANS})
        raise SystemExit(0)
    if args.vest_crosswalk:
        precincts, names, counties = boundary_assets()
        build_vest_crosswalks(precincts)
        election_assets(counties, names, {(scope, year): read_crosswalk(scope, year) for scope, year in PLANS})
        raise SystemExit(0)
    if args.rdh_crosswalk:
        precincts, names, counties = boundary_assets()
        build_rdh_crosswalks(precincts)
        election_assets(counties, names, {(scope, year): read_crosswalk(scope, year) for scope, year in PLANS})
        raise SystemExit(0)
    if args.legacy_crosswalk:
        precincts, names, counties = boundary_assets()
        build_legacy_crosswalk(precincts)
        election_assets(counties, names, {(scope, year): read_crosswalk(scope, year) for scope, year in PLANS})
        raise SystemExit(0)
    if args.contests_only:
        counties = {normalized(p["NAME20"]): p["NAME20"].upper()
                    for p in boundary_properties(DATA / "census/tl_2020_28_county20.geojson")}
        precincts = boundary_properties(DATA / "census/tl_2020_28_vtd20/tl_2020_28_vtd20.geojson")
        friendly_names(precincts)
        names = precinct_index(precincts)
        election_assets(counties, names, {(scope, year): read_crosswalk(scope, year) for scope, year in PLANS})
        raise SystemExit(0)
    build_block_crosswalks()
    if args.blocks_only:
        raise SystemExit(0)
    precincts, names, counties = boundary_assets()
    build_legacy_crosswalk(precincts)
    if MARIS_2012_SOURCE.exists():
        build_legacy_crosswalk(precincts, MARIS_2012_SOURCE.stem, MARIS_2012_CROSSWALK, MARIS_2012_COUNTIES)
    if rdh_source_years():
        build_rdh_crosswalks(precincts)
    build_vest_crosswalks(precincts)
    for (scope, year), stem in PLANS.items():
        build_crosswalk(precincts, scope, year, stem)
    if not args.crosswalks_only:
        plans = {(scope, year): read_crosswalk(scope, year) for scope, year in PLANS}
        election_assets(counties, names, plans)

