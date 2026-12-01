
import argparse
import csv
import getpass
import io
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import psycopg


DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "astronomy_db",
    "user": "postgres",
}


# ---------------------------------------------------------
# CONSTELLATION AREAS
# Values are square degrees.
# Source: Te Awamutu Space Centre's list of all 88
# constellations, based on the IAU constellation boundaries.
# ---------------------------------------------------------

CONSTELLATION_AREAS = {
    "And": 722.278,
    "Ant": 238.901,
    "Aps": 206.327,
    "Aqr": 979.854,
    "Aql": 652.473,
    "Ara": 237.057,
    "Ari": 441.395,
    "Aur": 657.438,
    "Boo": 906.831,
    "Cae": 124.865,
    "Cam": 756.828,
    "Cnc": 505.872,
    "CVn": 465.194,
    "CMa": 380.118,
    "CMi": 183.367,
    "Cap": 413.947,
    "Car": 494.184,
    "Cas": 598.407,
    "Cen": 1060.422,
    "Cep": 587.787,
    "Cet": 1231.411,
    "Cha": 131.592,
    "Cir": 93.353,
    "Col": 270.184,
    "Com": 386.475,
    "CrA": 127.696,
    "CrB": 178.710,
    "Crv": 183.801,
    "Crt": 282.398,
    "Cru": 68.447,
    "Cyg": 803.983,
    "Del": 188.549,
    "Dor": 179.173,
    "Dra": 1082.952,
    "Equ": 71.641,
    "Eri": 1137.919,
    "For": 397.502,
    "Gem": 513.761,
    "Gru": 365.513,
    "Her": 1225.148,
    "Hor": 248.885,
    "Hya": 1302.844,
    "Hyi": 243.035,
    "Ind": 294.006,
    "Lac": 200.688,
    "Leo": 946.964,
    "LMi": 231.956,
    "Lep": 290.291,
    "Lib": 538.052,
    "Lup": 333.683,
    "Lyn": 545.386,
    "Lyr": 286.476,
    "Men": 153.484,
    "Mic": 209.513,
    "Mon": 481.569,
    "Mus": 138.355,
    "Nor": 165.290,
    "Oct": 291.045,
    "Oph": 948.340,
    "Ori": 594.120,
    "Pav": 377.666,
    "Peg": 1120.794,
    "Per": 614.997,
    "Phe": 469.319,
    "Pic": 246.739,
    "Psc": 889.417,
    "PsA": 245.375,
    "Pup": 673.434,
    "Pyx": 220.833,
    "Ret": 113.936,
    "Sge": 79.932,
    "Sgr": 867.432,
    "Sco": 496.783,
    "Scl": 474.764,
    "Sct": 109.114,
    "Ser": 636.928,
    "Sex": 313.515,
    "Tau": 797.249,
    "Tel": 251.512,
    "TrA": 109.978,
    "Tri": 131.847,
    "Tuc": 294.557,
    "UMa": 1279.660,
    "UMi": 255.864,
    "Vel": 499.649,
    "Vir": 1294.428,
    "Vol": 141.354,
    "Vul": 268.165,
}


# ---------------------------------------------------------
# SPECTRAL CLASS DESCRIPTIONS
#
# These are broad family descriptions, not measured
# temperatures for individual stars.
# ---------------------------------------------------------

SPECTRAL_FAMILIES = {
    "O": (
        "Above 30,000 K",
        "Blue",
    ),
    "B": (
        "10,000–30,000 K",
        "Blue-white",
    ),
    "A": (
        "7,500–10,000 K",
        "White",
    ),
    "F": (
        "6,000–7,500 K",
        "Yellow-white",
    ),
    "G": (
        "5,200–6,000 K",
        "Yellow",
    ),
    "K": (
        "3,700–5,200 K",
        "Orange",
    ),
    "M": (
        "2,400–3,700 K",
        "Red",
    ),

    # White dwarfs. Temperature and color depend heavily
    # on the specific white-dwarf subtype.
    "D": (
        "Varies by white-dwarf subtype",
        "White to blue-white",
    ),

    # Carbon-rich stellar classifications.
    "C": (
        "Approximately 2,400–4,000 K",
        "Orange-red",
    ),
    "N": (
        "Approximately 2,400–3,500 K",
        "Red",
    ),
    "R": (
        "Approximately 4,000–5,000 K",
        "Orange-red",
    ),

    # S-type stars.
    "S": (
        "Approximately 2,400–3,500 K",
        "Orange-red",
    ),

    # Wolf-Rayet classifications.
    "W": (
        "Approximately 30,000–200,000 K",
        "Blue",
    ),
}


def get_spectral_family(class_code):
    """
    Identify the first spectral family in a classification.

    Examples:
        A0V             -> A
        G2V             -> G
        (G3w)F7         -> G
        A0V + K1III     -> A
        N0v             -> N
        R6pv            -> R
        DA              -> D
        WC              -> W
        pec(NOVA)       -> None
    """

    if not class_code:
        return None

    code = class_code.strip().upper()

    # Remove leading spaces and opening parentheses.
    code = re.sub(r"^[\s(]+", "", code)

    if not code:
        return None

    family = code[0]

    return family if family in SPECTRAL_FAMILIES else None


# ---------------------------------------------------------
# CATALOG PUBLICATION YEARS
#
# Henry Draper was published across 1918-1924.
# We use the first publication year because the database
# only has one release_year column.
#
# Flamsteed uses the definitive 1725 edition, not the
# unauthorized 1712 edition.
#
# HYG is a compilation. Its release year is intentionally
# left NULL rather than assigning an unsupported date.
# ---------------------------------------------------------

CATALOG_RELEASE_YEARS = {
    "Bayer": 1603,
    "Flamsteed": 1725,
    "Gliese": 1991,
    "Harvard Revised": 1908,
    "Henry Draper": 1918,
    "Hipparcos": 1997,
}


# ---------------------------------------------------------
# NASA EXOPLANET ARCHIVE
#
# Mass is stored in Jupiter masses.
# Orbital period is stored in days.
# ---------------------------------------------------------

NASA_TAP_URL = (
    "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
)

NASA_PLANET_QUERY = """
SELECT
    hostname,
    pl_letter,
    pl_bmassj,
    pl_orbper
FROM pscomppars
WHERE pl_letter IS NOT NULL
"""


def normalize_alias(value):
    """Normalize a star name or catalog designation."""

    if not value:
        return ""

    return re.sub(
        r"[^A-Z0-9]",
        "",
        str(value).upper()
    )


def parse_number(value):
    """Convert a NASA numeric field to float."""

    if value is None:
        return None

    value = str(value).strip()

    if not value or value.lower() in ("null", "nan", "--"):
        return None

    try:
        return float(value)
    except ValueError:
        return None


def fetch_nasa_planets():
    """Download confirmed planetary-system data from NASA."""

    parameters = {
        "query": NASA_PLANET_QUERY,
        "format": "csv",
    }

    url = f"{NASA_TAP_URL}?{urlencode(parameters)}"

    request = Request(
        url,
        headers={
            "User-Agent": "AstronomyDatabaseImporter/1.0",
        },
    )

    print("\nDownloading planet data from NASA...")

    with urlopen(request, timeout=120) as response:
        content = response.read().decode("utf-8-sig")

    reader = csv.DictReader(io.StringIO(content))

    planets = []

    for row in reader:
        planets.append({
            "hostname": row.get("hostname"),
            "planet_letter": row.get("pl_letter"),
            "mass": parse_number(row.get("pl_bmassj")),
            "orbital_period": parse_number(row.get("pl_orbper")),
        })

    print(f"NASA planet records retrieved: {len(planets):,}")

    return planets


def build_star_aliases(cursor):
    """
    Build aliases from existing star names and catalog
    designations.

    Only aliases that identify exactly one database star
    will be used.
    """

    aliases = {}

    def add_alias(alias, star_id):
        normalized = normalize_alias(alias)

        if normalized:
            aliases.setdefault(normalized, set()).add(star_id)

    cursor.execute("""
        SELECT star_id, name
        FROM star
        WHERE name IS NOT NULL
    """)

    for star_id, name in cursor.fetchall():
        add_alias(name, star_id)

    cursor.execute("""
        SELECT
            sc.star_id,
            sc.designation,
            c.name
        FROM starcatalog sc
        JOIN catalog c
            ON c.catalog_id = sc.catalog_id
    """)

    prefixes = {
        "Henry Draper": ["HD"],
        "Hipparcos": ["HIP"],
        "Harvard Revised": ["HR"],
        "Gliese": ["GL", "GJ"],
    }

    for star_id, designation, catalog_name in cursor.fetchall():

        add_alias(designation, star_id)

        for prefix in prefixes.get(catalog_name, []):
            add_alias(
                f"{prefix} {designation}",
                star_id
            )

    return aliases


def match_planets_to_stars(nasa_planets, aliases):
    """
    Match NASA host names to database star aliases.

    Ambiguous and unmatched host names are skipped.
    """

    matched = {}
    unmatched = []
    ambiguous = []

    for planet in nasa_planets:

        hostname = planet["hostname"]
        letter = planet["planet_letter"]

        if not hostname or not letter:
            continue

        alias = normalize_alias(hostname)
        candidates = aliases.get(alias, set())

        if len(candidates) == 0:
            unmatched.append(hostname)
            continue

        if len(candidates) > 1:
            ambiguous.append(hostname)
            continue

        star_id = next(iter(candidates))

        key = (star_id, letter.lower())

        if key not in matched:
            matched[key] = {
                "star_id": star_id,
                "planet_letter": letter.lower(),
                "mass": planet["mass"],
                "orbital_period": planet["orbital_period"],
            }
        else:
            # Preserve any values already obtained for this
            # same planet, filling only missing values.
            existing = matched[key]

            if existing["mass"] is None:
                existing["mass"] = planet["mass"]

            if existing["orbital_period"] is None:
                existing["orbital_period"] = (
                    planet["orbital_period"]
                )

    return matched, unmatched, ambiguous


# ---------------------------------------------------------
# DATABASE POPULATION
# ---------------------------------------------------------

def populate_constellations(cursor, apply):
    cursor.execute("""
        SELECT abbreviation, area
        FROM constellation
        ORDER BY abbreviation
    """)

    records = cursor.fetchall()

    updates = []
    missing_mapping = []

    for abbreviation, current_area in records:

        area = CONSTELLATION_AREAS.get(abbreviation)

        if area is None:
            missing_mapping.append(abbreviation)
            continue

        if current_area is None:
            updates.append((area, abbreviation))

    print("\nCONSTELLATIONS")
    print(f"Records found: {len(records):,}")
    print(f"Missing areas to populate: {len(updates):,}")
    print(f"Unmapped abbreviations: {len(missing_mapping):,}")

    if apply and updates:
        cursor.executemany("""
            UPDATE constellation
            SET area = %s
            WHERE abbreviation = %s
              AND area IS NULL
        """, updates)

    if missing_mapping:
        print("Unmapped constellation abbreviations:")
        for abbreviation in missing_mapping:
            print(f"  {abbreviation}")


def populate_spectral_classes(cursor, apply):
    cursor.execute("""
        SELECT
            class_code,
            temperature_range,
            typical_color
        FROM spectralclass
        ORDER BY class_code
    """)

    records = cursor.fetchall()

    updates = []
    unsupported = []
    family_counts = {}

    for class_code, current_temperature, current_color in records:

        family = get_spectral_family(class_code)

        if family is None:
            unsupported.append(class_code)
            continue

        temperature, color = SPECTRAL_FAMILIES[family]

        new_temperature = (
            current_temperature
            if current_temperature is not None
            else temperature
        )

        new_color = (
            current_color
            if current_color is not None
            else color
        )

        if (
            new_temperature == current_temperature
            and new_color == current_color
        ):
            continue

        updates.append((
            new_temperature,
            new_color,
            class_code,
        ))

        family_counts[family] = (
            family_counts.get(family, 0) + 1
        )

    print("\nSPECTRAL CLASSES")
    print(f"Records found: {len(records):,}")
    print(f"Records to populate: {len(updates):,}")
    print(f"Unsupported classifications: {len(unsupported):,}")

    print("\nUpdates by family:")

    for family in sorted(family_counts):
        print(f"  {family}: {family_counts[family]:,}")

    if unsupported:
        print("\nUnsupported class codes:")
        for class_code in unsupported:
            print(f"  {class_code}")

    if apply and updates:
        cursor.executemany("""
            UPDATE spectralclass
            SET
                temperature_range = %s,
                typical_color = %s
            WHERE class_code = %s
              AND (
                  temperature_range IS NULL
                  OR typical_color IS NULL
              )
        """, updates)


def populate_catalogs(cursor, apply):
    cursor.execute("""
        SELECT catalog_id, name, release_year
        FROM catalog
        ORDER BY name
    """)

    records = cursor.fetchall()

    updates = []
    unsupported = []

    for catalog_id, name, current_year in records:

        year = CATALOG_RELEASE_YEARS.get(name)

        if year is None:
            unsupported.append(name)
            continue

        if current_year is None:
            updates.append((year, catalog_id))

    print("\nCATALOGS")
    print(f"Records found: {len(records):,}")
    print(f"Release years to populate: {len(updates):,}")
    print(f"Catalogs intentionally left unchanged: {len(unsupported):,}")

    if unsupported:
        print("No verified single release year assigned to:")
        for name in unsupported:
            print(f"  {name}")

    if apply and updates:
        cursor.executemany("""
            UPDATE catalog
            SET release_year = %s
            WHERE catalog_id = %s
              AND release_year IS NULL
        """, updates)


def populate_planets(cursor, matched_planets, apply):
    """
    Insert matched planets or fill missing mass and period
    values on existing planet records.
    """

    cursor.execute("""
        SELECT star_id, planet_letter, mass, orbital_period
        FROM planet
    """)

    existing = {
        (star_id, letter): {
            "mass": mass,
            "orbital_period": period,
        }
        for star_id, letter, mass, period in cursor.fetchall()
    }

    inserts = []
    updates = []

    for key, planet in matched_planets.items():

        if key not in existing:
            inserts.append((
                planet["star_id"],
                planet["planet_letter"],
                planet["mass"],
                planet["orbital_period"],
            ))
            continue

        current = existing[key]

        new_mass = (
            current["mass"]
            if current["mass"] is not None
            else planet["mass"]
        )

        new_period = (
            current["orbital_period"]
            if current["orbital_period"] is not None
            else planet["orbital_period"]
        )

        if (
            new_mass != current["mass"]
            or new_period != current["orbital_period"]
        ):
            updates.append((
                new_mass,
                new_period,
                planet["star_id"],
                planet["planet_letter"],
            ))

    print("\nPLANETS")
    print(f"NASA planets matched to existing stars: {len(matched_planets):,}")
    print(f"New planet records: {len(inserts):,}")
    print(f"Existing planet records to update: {len(updates):,}")

    if apply and inserts:
        cursor.executemany("""
            INSERT INTO planet (
                star_id,
                planet_letter,
                mass,
                orbital_period
            )
            VALUES (%s, %s, %s, %s)
        """, inserts)

    if apply and updates:
        cursor.executemany("""
            UPDATE planet
            SET
                mass = %s,
                orbital_period = %s
            WHERE star_id = %s
              AND planet_letter = %s
        """, updates)


def print_final_counts(cursor):
    print("\nFINAL DATABASE COUNTS")
    print("---------------------")

    tables = [
        "star",
        "starsystem",
        "starcatalog",
        "constellation",
        "spectralclass",
        "catalog",
        "observatory",
        "telescope",
        "planet",
        "observation",
        "observationstar",
        "image",
        "identificationresult",
    ]

    for table in tables:
        cursor.execute(f'SELECT COUNT(*) FROM "{table}"')
        count = cursor.fetchone()[0]
        print(f"{table:24} {count:>10,}")


def main():
    parser = argparse.ArgumentParser(
        description="Populate missing astronomy database metadata."
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply changes to PostgreSQL. Default is dry run.",
    )

    parser.add_argument(
        "--skip-planets",
        action="store_true",
        help="Skip downloading and importing NASA planet records.",
    )

    args = parser.parse_args()

    print("Astronomy database population")
    print("==============================")

    if args.apply:
        print("MODE: APPLY CHANGES")
    else:
        print("MODE: DRY RUN - NO DATABASE CHANGES")

    password = getpass.getpass("\nPostgreSQL password: ")

    nasa_planets = []

    if not args.skip_planets:
        nasa_planets = fetch_nasa_planets()

    with psycopg.connect(
        **DB_CONFIG,
        password=password,
    ) as connection:

        with connection.cursor() as cursor:

            aliases = build_star_aliases(cursor)

            matched_planets = {}
            unmatched = []
            ambiguous = []

            if not args.skip_planets:
                (
                    matched_planets,
                    unmatched,
                    ambiguous,
                ) = match_planets_to_stars(
                    nasa_planets,
                    aliases,
                )

            print(f"\nUnique star aliases: {len(aliases):,}")

            if not args.skip_planets:
                print(f"Unmatched planet hosts: {len(unmatched):,}")
                print(f"Ambiguous planet hosts: {len(ambiguous):,}")

                if unmatched:
                    print("\nExamples of unmatched hosts:")
                    for hostname in sorted(set(unmatched))[:30]:
                        print(f"  {hostname}")

                if ambiguous:
                    print("\nExamples of ambiguous hosts:")
                    for hostname in sorted(set(ambiguous))[:30]:
                        print(f"  {hostname}")

            populate_constellations(cursor, args.apply)
            populate_spectral_classes(cursor, args.apply)
            populate_catalogs(cursor, args.apply)

            if not args.skip_planets:
                populate_planets(
                    cursor,
                    matched_planets,
                    args.apply,
                )

            if args.apply:
                print_final_counts(cursor)

            else:
                print("\nDRY RUN COMPLETE")
                print("No database changes were made.")
                print("Run again with --apply to write the changes.")

    print("\nFinished.")


if __name__ == "__main__":
    main()
