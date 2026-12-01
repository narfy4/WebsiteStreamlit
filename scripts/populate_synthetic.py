"""Top up the astronomy database with clearly labeled synthetic records.

This script only INSERTs missing records. It never deletes or overwrites existing
rows. Run without --apply for a dry run; pass --apply to commit the inserts.
"""
from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv
import os
import psycopg2


ROOT = Path(__file__).resolve().parents[1]
TARGET = 100
TABLES = (
    "star", "starsystem", "constellation", "spectralclass", "planet",
    "catalog", "starcatalog", "observatory", "telescope", "observation",
    "observationstar", "image", "identificationresult", "mlmodelversion",
)


def connect():
    load_dotenv(ROOT / ".env")
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "astronomy_db"),
        user=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", ""),
        connect_timeout=8,
    )


def counts(cur):
    result = {}
    for table in TABLES:
        cur.execute(f'SELECT COUNT(*) FROM "{table}"')
        result[table] = cur.fetchone()[0]
    return result


def remaining(cur, table):
    cur.execute(f'SELECT COUNT(*) FROM "{table}"')
    return max(0, TARGET - cur.fetchone()[0])


def seed_constellations(cur):
    n = remaining(cur, "constellation")
    rows = []
    for i in range(1, n + 1):
        abbreviation = f"X{i:02d}"
        cur.execute(
            "SELECT 1 FROM constellation WHERE abbreviation=%s",
            (abbreviation,),
        )
        if cur.fetchone():
            continue
        rows.append((abbreviation, f"Synthetic Constellation {i:02d}", 50.0 + i))
    if rows:
        cur.executemany(
            "INSERT INTO constellation (abbreviation, name, area) VALUES (%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_spectral_classes(cur):
    n = remaining(cur, "spectralclass")
    rows = []
    for i in range(1, n + 1):
        code = f"SYN{i:03d}"
        cur.execute("SELECT 1 FROM spectralclass WHERE class_code=%s", (code,))
        if not cur.fetchone():
            rows.append((code, "Synthetic temperature range", "Synthetic"))
    if rows:
        cur.executemany(
            "INSERT INTO spectralclass (class_code, temperature_range, typical_color) "
            "VALUES (%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_catalogs(cur):
    n = remaining(cur, "catalog")
    rows = []
    for i in range(1, n + 1):
        name = f"Synthetic Star Catalog {i:03d}"
        cur.execute("SELECT 1 FROM catalog WHERE name=%s", (name,))
        if not cur.fetchone():
            rows.append((name, 2000 + (i % 25)))
    if rows:
        cur.executemany(
            "INSERT INTO catalog (name, release_year) VALUES (%s,%s)",
            rows,
        )
    return len(rows)


def seed_observatories(cur):
    n = remaining(cur, "observatory")
    rows = []
    for i in range(1, n + 1):
        name = f"Synthetic Observatory {i:03d}"
        cur.execute("SELECT 1 FROM observatory WHERE name=%s", (name,))
        if not cur.fetchone():
            rows.append((name, "Synthetic", 100 + i * 7))
    if rows:
        cur.executemany(
            "INSERT INTO observatory (name, country, altitude) VALUES (%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_telescopes(cur):
    n = remaining(cur, "telescope")
    cur.execute("SELECT observatory_id FROM observatory ORDER BY observatory_id")
    observatory_ids = [row[0] for row in cur.fetchall()]
    if not observatory_ids and n:
        raise RuntimeError("Cannot seed telescopes: no observatories exist.")
    rows = []
    for i in range(1, n + 1):
        rows.append((
            f"Synthetic Telescope {i:03d}",
            0.2 + (i % 20) * 0.15,
            "Optical",
            observatory_ids[(i - 1) % len(observatory_ids)],
        ))
    if rows:
        cur.executemany(
            "INSERT INTO telescope (name, aperture, type, observatory_id) "
            "VALUES (%s,%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_planets(cur):
    n = remaining(cur, "planet")
    cur.execute("SELECT star_id FROM star ORDER BY star_id LIMIT 1000")
    star_ids = [row[0] for row in cur.fetchall()]
    if not star_ids and n:
        raise RuntimeError("Cannot seed planets: no stars exist.")
    letters = "abcdefghijklmnopqrstuvwxyz"
    rows = []
    for star_id in star_ids:
        for letter in letters:
            cur.execute(
                "SELECT 1 FROM planet WHERE star_id=%s AND planet_letter=%s",
                (star_id, letter),
            )
            if not cur.fetchone():
                rows.append((
                    star_id, letter,
                    round(0.05 + random.Random(star_id * 31 + ord(letter)).random() * 5, 4),
                    round(2 + random.Random(star_id * 17 + ord(letter)).random() * 900, 3),
                ))
                if len(rows) >= n:
                    break
        if len(rows) >= n:
            break
    if len(rows) < n:
        raise RuntimeError(
            f"Could only create {len(rows)} unique synthetic planets; {n} needed."
        )
    cur.executemany(
        "INSERT INTO planet (star_id, planet_letter, mass, orbital_period) "
        "VALUES (%s,%s,%s,%s)",
        rows[:n],
    )
    return min(n, len(rows))


def seed_observations(cur):
    n = remaining(cur, "observation")
    cur.execute("SELECT telescope_id FROM telescope ORDER BY telescope_id")
    telescope_ids = [row[0] for row in cur.fetchall()]
    if not telescope_ids and n:
        raise RuntimeError("Cannot seed observations: no telescopes exist.")
    today = date.today()
    rows = [
        (
            today - timedelta(days=i * 3),
            ("U", "B", "V", "R", "I")[i % 5],
            telescope_ids[i % len(telescope_ids)],
        )
        for i in range(n)
    ]
    if rows:
        cur.executemany(
            "INSERT INTO observation (observation_date, filter_band, telescope_id) "
            "VALUES (%s,%s,%s)",
            rows,
        )
    return len(rows)


def seed_observation_stars(cur):
    n = remaining(cur, "observationstar")
    cur.execute("SELECT observation_id FROM observation ORDER BY observation_id")
    observation_ids = [row[0] for row in cur.fetchall()]
    cur.execute("SELECT star_id, apparent_magnitude FROM star ORDER BY star_id LIMIT 1000")
    stars = cur.fetchall()
    if (not observation_ids or not stars) and n:
        raise RuntimeError("Cannot seed observationstar without observations and stars.")
    rows = []
    for i in range(n):
        observation_id = observation_ids[i % len(observation_ids)]
        star_id, magnitude = stars[i % len(stars)]
        cur.execute(
            "SELECT 1 FROM observationstar WHERE observation_id=%s AND star_id=%s",
            (observation_id, star_id),
        )
        if cur.fetchone():
            continue
        rows.append((observation_id, star_id, magnitude if magnitude is not None else 10.0))
    if len(rows) < n:
        # Find further valid unique observation/star pairs.
        for observation_id in observation_ids:
            for star_id, magnitude in stars:
                cur.execute(
                    "SELECT 1 FROM observationstar WHERE observation_id=%s AND star_id=%s",
                    (observation_id, star_id),
                )
                if not cur.fetchone() and all(r[:2] != (observation_id, star_id) for r in rows):
                    rows.append((observation_id, star_id, magnitude if magnitude is not None else 10.0))
                    if len(rows) == n:
                        break
            if len(rows) == n:
                break
    if len(rows) < n:
        raise RuntimeError("Not enough unique observation/star pairs to reach 100 rows.")
    cur.executemany(
        "INSERT INTO observationstar (observation_id, star_id, measured_magnitude) "
        "VALUES (%s,%s,%s)",
        rows[:n],
    )
    return n


def seed_images(cur):
    n = remaining(cur, "image")
    if not n:
        return 0
    image_dir = ROOT / "datasets" / "star_images"
    files = sorted(
        p for p in image_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".fits", ".fit", ".fts", ".png"}
    ) if image_dir.exists() else []
    if not files:
        raise RuntimeError(f"No reference image files found in {image_dir}.")
    cur.execute(
        "SELECT star_id, right_ascension, declination FROM star "
        "WHERE right_ascension IS NOT NULL AND declination IS NOT NULL "
        "ORDER BY star_id LIMIT 1000"
    )
    stars = cur.fetchall()
    if not stars:
        raise RuntimeError("Cannot seed images: no stars with coordinates exist.")
    rows = []
    for i in range(n):
        star_id, ra, dec = stars[i % len(stars)]
        file_name = files[i % len(files)].name
        rows.append((
            file_name, float(ra), float(dec), 0.5, star_id,
        ))
    cur.executemany(
        "INSERT INTO image "
        "(file_path, center_right_ascension, center_declination, field_of_view, star_id) "
        "VALUES (%s,%s,%s,%s,%s)",
        rows,
    )
    return len(rows)


def seed_model_versions(cur):
    n = remaining(cur, "mlmodelversion")
    rows = [
        ("Synthetic Astronomy Demonstration Model", f"1.0.{i}")
        for i in range(1, n + 1)
    ]
    if rows:
        cur.executemany(
            "INSERT INTO mlmodelversion (model_name, version) VALUES (%s,%s)",
            rows,
        )
    return len(rows)


def seed_identification_results(cur):
    n = remaining(cur, "identificationresult")
    if not n:
        return 0
    cur.execute("SELECT image_id, star_id FROM image ORDER BY image_id")
    images = cur.fetchall()
    cur.execute(
        "SELECT model_version_id FROM mlmodelversion ORDER BY model_version_id LIMIT 1"
    )
    model_row = cur.fetchone()
    cur.execute(
        "SELECT star_id, right_ascension, declination FROM star "
        "WHERE right_ascension IS NOT NULL AND declination IS NOT NULL "
        "ORDER BY star_id LIMIT 1000"
    )
    stars = cur.fetchall()
    if not images or not model_row or not stars:
        raise RuntimeError("Cannot seed identification results: images, model versions, and stars are required.")
    model_version_id = model_row[0]
    rows = []
    existing_pairs = set()
    cur.execute("SELECT image_id, star_id FROM identificationresult")
    existing_pairs.update(cur.fetchall())
    for image_id, image_star_id in images:
        candidate_ids = [image_star_id] + [s[0] for s in stars if s[0] != image_star_id]
        for star_id in candidate_ids:
            if (image_id, star_id) in existing_pairs:
                continue
            star = next((item for item in stars if item[0] == star_id), None)
            if star is None:
                continue
            _, ra, dec = star
            k = len(rows) + 1
            rows.append((
                image_id, model_version_id, star_id,
                float(20 + (k * 13) % 250), float(20 + (k * 29) % 250),
                round(0.55 + (k % 44) / 100, 3),
                float(ra), float(dec),
            ))
            existing_pairs.add((image_id, star_id))
            if len(rows) >= n:
                break
        if len(rows) >= n:
            break
    if len(rows) < n:
        raise RuntimeError(
            f"Could only create {len(rows)} unique image/star matches; {n} needed."
        )
    cur.executemany(
        "INSERT INTO identificationresult "
        "(image_id, model_version_id, star_id, x_position, y_position, "
        "confidence_score, detected_right_ascension, detected_declination) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        rows[:n],
    )
    return n


def main():
    parser = argparse.ArgumentParser(
        description="Add synthetic records until each of the 14 astronomy tables has at least 100 rows."
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Commit inserts. Without this flag, roll back after displaying the proposed changes.",
    )
    args = parser.parse_args()

    random.seed(42)
    with connect() as conn:
        with conn.cursor() as cur:
            before = counts(cur)
            print("CURRENT ROW COUNTS")
            for table, count in before.items():
                print(f"{table:24} {count:>10,}")
            below = [name for name, count in before.items() if count < TARGET]
            print(f"\nTables below {TARGET}: {len(below)}")

            # Parent/reference tables are populated before dependent tables.
            inserted = {}
            actions = (
                ("constellation", seed_constellations),
                ("spectralclass", seed_spectral_classes),
                ("catalog", seed_catalogs),
                ("observatory", seed_observatories),
                ("telescope", seed_telescopes),
                ("planet", seed_planets),
                ("observation", seed_observations),
                ("observationstar", seed_observation_stars),
                ("image", seed_images),
                ("mlmodelversion", seed_model_versions),
                ("identificationresult", seed_identification_results),
            )
            for name, action in actions:
                if before[name] < TARGET:
                    inserted[name] = action(cur)
                else:
                    inserted[name] = 0

            after = counts(cur)
            print("\nPROPOSED ROW COUNTS" if not args.apply else "\nFINAL ROW COUNTS")
            for table, count in after.items():
                added = inserted.get(table, 0)
                print(f"{table:24} {count:>10,}  (+{added:,})")

            failures = [name for name, count in after.items() if count < TARGET]
            if failures:
                raise RuntimeError(
                    "These tables are still below 100 rows: " + ", ".join(failures)
                )

            if args.apply:
                conn.commit()
                print("\nSynthetic records committed. Existing rows were preserved.")
            else:
                conn.rollback()
                print("\nDRY RUN ONLY: no database changes were committed.")
                print("Review the proposed counts, then rerun with --apply.")


if __name__ == "__main__":
    main()
