"""PostgreSQL catalog access for the original ML development utilities."""
import os

import psycopg2
from dotenv import load_dotenv


def fetch_match_catalog_rows(mag_limit=7.5):
    load_dotenv()
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "astronomy_db"),
        user=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", ""),
        connect_timeout=8,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT star_id, name, right_ascension, declination, apparent_magnitude
                FROM star
                WHERE apparent_magnitude IS NOT NULL
                  AND apparent_magnitude <= %s
                  AND right_ascension IS NOT NULL
                  AND declination IS NOT NULL
                """,
                (mag_limit,),
            )
            return cur.fetchall()
    finally:
        conn.close()


def fetch_render_catalog_rows(mag_limit=7.0):
    load_dotenv()
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "astronomy_db"),
        user=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", ""),
        connect_timeout=8,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT star_id, COALESCE(hyg_id, 0), name,
                       right_ascension, declination, apparent_magnitude
                FROM star
                WHERE apparent_magnitude IS NOT NULL
                  AND apparent_magnitude <= %s
                  AND right_ascension IS NOT NULL
                  AND declination IS NOT NULL
                """,
                (mag_limit,),
            )
            return cur.fetchall()
    finally:
        conn.close()
