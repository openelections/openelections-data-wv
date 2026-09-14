#!/usr/bin/env python3
"""Download and convert results from the WV SOS Election Results Center
(https://apps.sos.wv.gov/elections/results/download.aspx) into OpenElections
CSV format.

Produces a county-level file (<year>/<date>__wv__<type>__county.csv) from the
StateCountyTotals export and one precinct file per county
(<year>/counties/<date>__wv__<type>__<county>__precinct.csv) from the
County By Precinct exports.
"""

import csv
import io
import re
from pathlib import Path

import click
import requests

BASE_URL = "https://apps.sos.wv.gov/elections/results"

# Normalize office names the same way as clarity_parser.py
OFFICE_MAP = {
    "U.S. House of Representatives": "U.S. House",
    "House of Delegates": "State House",
}

PARTY_MAP = {
    "D": "DEM",
    "R": "REP",
    "M": "MTN",
    "I": "IND",
    "L": "LIB",
    "C": "CST",  # Constitution
    "AF": "AFP",  # American Freedom
    "NP": "",  # nonpartisan
    "U": "",  # no affiliation (nonpartisan county offices)
}

COUNTY_HEADERS = ["county", "office", "district", "party", "candidate", "votes"]
PRECINCT_HEADERS = ["county", "precinct", "office", "district", "candidate", "party", "votes"]


def get_csv(eid, **params):
    r = requests.get(f"{BASE_URL}/readfile.aspx", params={"eid": eid, "format": "csv", **params})
    r.raise_for_status()
    return list(csv.DictReader(io.StringIO(r.text)))


def county_ids(eid):
    """Parse the download page for its county name -> countyId mapping."""
    r = requests.get(f"{BASE_URL}/download.aspx", params={"eid": eid})
    r.raise_for_status()
    pairs = re.findall(
        r'<strong>([^<]+)</strong></p><p><a href="readfile\.aspx\?eid=\d+&amp;countyId=(\d+)&amp;format=csv',
        r.text,
    )
    if not pairs:
        pairs = re.findall(
            r'<strong>([^<]+)</strong></p><p><a href="readfile\.aspx\?eid=\d+&countyId=(\d+)&format=csv',
            r.text,
        )
    return {int(cid): name.strip() for name, cid in pairs}


def normalize_office(office):
    office = office.strip()
    return OFFICE_MAP.get(office, office)


def normalize_district(district):
    district = district.strip()
    return "" if district == "0" else district


def normalize_precinct(precinct):
    return f"Precinct {precinct.strip()}"


def make_county_normalizer(counties):
    """Map raw county names from the exports to the spellings from the
    download page (the exports are inconsistent, e.g. 'Mcdowell')."""
    lookup = {name.lower(): name for name in counties}

    def normalize_county(name):
        return lookup.get(name.strip().lower(), name.strip())

    return normalize_county


def valid_row(row):
    """Skip repeated header rows and unofficial (pre-certification) results."""
    return row["ElectionId"] != "ElectionId" and row["OfficialResults"].strip() == "Yes"


def county_rows(rows, normalize_county):
    for row in rows:
        if row["Type"] != "County" or not valid_row(row):
            continue
        yield [
            normalize_county(row["CountyName"]),
            normalize_office(row["OfficeDescription"]),
            normalize_district(row["District"]),
            PARTY_MAP.get(row["PartyCode"].strip(), row["PartyCode"].strip()),
            " ".join(row["Name"].split()),
            row["Votes"].strip(),
        ]


def precinct_rows(rows, normalize_county):
    for row in rows:
        if not valid_row(row):
            continue
        yield [
            normalize_county(row["CountyName"]),
            normalize_precinct(row["Precinct"]),
            normalize_office(row["OfficeDescription"]),
            normalize_district(row["District"]),
            " ".join(row["Name"].split()),
            PARTY_MAP.get(row["PartyCode"].strip(), row["PartyCode"].strip()),
            row["Votes"].strip(),
        ]


def write_csv(path, headers, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


@click.command()
@click.argument("eid")
@click.argument("date")  # election date, YYYYMMDD
@click.argument("election_type", default="general")
def convert(eid, date, election_type):
    """Convert SOS results for election EID (e.g. 14) held on DATE into
    OpenElections county and precinct CSVs."""
    year = date[:4]
    prefix = f"{date}__wv__{election_type}"
    names = county_ids(eid)
    normalize_county = make_county_normalizer(names.values())

    # County-level: StateCountyTotals export contains County and Statewide rows.
    county_csv = prefix + "__county.csv"
    write_csv(f"{year}/{county_csv}", COUNTY_HEADERS, county_rows(get_csv(eid, type="StateCountyTotals"), normalize_county))
    click.echo(f"Written to {year}/{county_csv}")

    # Precinct-level: one export per county.
    for cid, name in sorted(names.items()):
        slug = name.replace(" ", "_").lower()
        precinct_csv = prefix + f"__{slug}__precinct.csv"
        rows = precinct_rows(get_csv(eid, countyId=cid), normalize_county)
        write_csv(f"{year}/counties/{precinct_csv}", PRECINCT_HEADERS, rows)
        click.echo(f"Written to {year}/counties/{precinct_csv}")


if __name__ == "__main__":
    convert()