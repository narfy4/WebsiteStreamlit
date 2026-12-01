import os
from contextlib import contextmanager
from dotenv import load_dotenv
import psycopg2
from psycopg2 import sql
import pandas as pd

load_dotenv()

TABLE_LABELS = {
    "star":"Stars", "starsystem":"Star Systems", "constellation":"Constellations",
    "spectralclass":"Spectral Classes", "planet":"Planets", "catalog":"Catalogs",
    "starcatalog":"Star Catalog Entries", "observatory":"Observatories",
    "telescope":"Telescopes", "observation":"Observations",
    "observationstar":"Observation Star Entries", "image":"Images",
    "identificationresult":"Identification Results", "mlmodelversion":"ML Model Versions"
}
ALLOWED_TABLES = tuple(TABLE_LABELS)

@contextmanager
def get_connection():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST","localhost"),
        port=os.getenv("POSTGRES_PORT","5432"),
        dbname=os.getenv("POSTGRES_DB","astronomy_db"),
        user=os.getenv("POSTGRES_USER","postgres"),
        password=os.getenv("POSTGRES_PASSWORD",""),
        connect_timeout=8
    )
    try:
        yield conn
    finally:
        conn.close()

def query_df(conn, query, params=None):
    return pd.read_sql_query(query, conn, params=params)

def get_columns(conn, table):
    if table not in ALLOWED_TABLES: raise ValueError("Unknown table")
    with conn.cursor() as cur:
        cur.execute("""
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name=%s
            ORDER BY ordinal_position
        """,(table,))
        return cur.fetchall()

def get_keys(conn, table):
    if table not in ALLOWED_TABLES:
        raise ValueError("Unknown table")
    with conn.cursor() as cur:
        cur.execute("""
          SELECT kcu.column_name
          FROM information_schema.table_constraints tc
          JOIN information_schema.key_column_usage kcu
            ON tc.constraint_catalog=kcu.constraint_catalog
           AND tc.constraint_schema=kcu.constraint_schema
           AND tc.constraint_name=kcu.constraint_name
           AND tc.table_name=kcu.table_name
          WHERE tc.constraint_schema='public' AND tc.table_name=%s AND tc.constraint_type='PRIMARY KEY'
          ORDER BY kcu.ordinal_position
        """,(table,))
        return [r[0] for r in cur.fetchall()]

def get_foreign_keys(conn, table=None):
    query = """
      SELECT source.relname AS table_name,
             source_column.attname AS column_name,
             target.relname AS foreign_table_name,
             target_column.attname AS foreign_column_name
      FROM pg_constraint constraint_info
      JOIN pg_class source
        ON source.oid=constraint_info.conrelid
      JOIN pg_namespace source_schema
        ON source_schema.oid=source.relnamespace
      JOIN pg_class target
        ON target.oid=constraint_info.confrelid
      JOIN pg_namespace target_schema
        ON target_schema.oid=target.relnamespace
      JOIN LATERAL unnest(constraint_info.conkey)
        WITH ORDINALITY AS source_key(attnum, ordinality) ON TRUE
      JOIN LATERAL unnest(constraint_info.confkey)
        WITH ORDINALITY AS target_key(attnum, ordinality)
        ON target_key.ordinality=source_key.ordinality
      JOIN pg_attribute source_column
        ON source_column.attrelid=source.oid
       AND source_column.attnum=source_key.attnum
      JOIN pg_attribute target_column
        ON target_column.attrelid=target.oid
       AND target_column.attnum=target_key.attnum
      WHERE constraint_info.contype='f'
        AND source_schema.nspname='public'
        AND target_schema.nspname='public'
    """
    params=()
    if table:
        if table not in ALLOWED_TABLES:
            raise ValueError("Unknown table")
        query += " AND source.relname=%s"
        params=(table,)
    query += " ORDER BY source.relname, constraint_info.conname, source_key.ordinality"
    with conn.cursor() as cur:
        cur.execute(query,params)
        return cur.fetchall()

def table_counts(conn):
    counts={}
    with conn.cursor() as cur:
        for table in ALLOWED_TABLES:
            cur.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table)))
            counts[table]=cur.fetchone()[0]
    return counts

def fetch_table(conn, table, search_col=None, search="", sort_col=None, direction="ASC", limit=50, offset=0, sort_col2=None, direction2="ASC"):
    if table not in ALLOWED_TABLES: raise ValueError("Unknown table")
    cols=[r[0] for r in get_columns(conn,table)]
    if search_col not in cols: search_col=None
    if sort_col not in cols: sort_col=cols[0]
    if sort_col2 not in cols: sort_col2=sort_col
    direction="DESC" if direction.upper()=="DESC" else "ASC"
    direction2="DESC" if direction2.upper()=="DESC" else "ASC"
    query=sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
    params=[]
    if search and search_col:
        query += sql.SQL(" WHERE CAST({} AS TEXT) ILIKE %s").format(sql.Identifier(search_col))
        params.append(f"%{search}%")
    # Add primary-key columns as final tie-breakers so pagination remains
    # deterministic when many rows share the selected sort values.
    order_parts = []
    ordered_columns = set()
    for column, order in ((sort_col, direction), (sort_col2, direction2)):
        if column not in ordered_columns:
            order_parts.append(
                sql.SQL("{} {}").format(sql.Identifier(column), sql.SQL(order))
            )
            ordered_columns.add(column)
    for primary_key in get_keys(conn, table):
        if primary_key not in ordered_columns:
            order_parts.append(
                sql.SQL("{} ASC").format(sql.Identifier(primary_key))
            )
            ordered_columns.add(primary_key)
    query += sql.SQL(" ORDER BY {} LIMIT %s OFFSET %s").format(
        sql.SQL(", ").join(order_parts)
    )
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    params.extend([limit, offset])
    with conn.cursor() as cur:
        cur.execute(query,params)
        rows=cur.fetchall()
        names=[d.name for d in cur.description]
    count_q=sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table))
    count_params=[]
    if search and search_col:
        count_q += sql.SQL(" WHERE CAST({} AS TEXT) ILIKE %s").format(sql.Identifier(search_col))
        count_params=[f"%{search}%"]
    with conn.cursor() as cur:
        cur.execute(count_q,count_params)
        total=cur.fetchone()[0]
    return pd.DataFrame(rows,columns=names),total

def to_python_value(value):
    """Convert NumPy/Pandas scalar values to native Python DB parameters."""
    if hasattr(value, "item"):
        try:
            return value.item()
        except (ValueError, TypeError):
            pass
    return value

def fetch_record(conn, table, key_values):
    if table not in ALLOWED_TABLES:
        raise ValueError("Unknown table")
    key_values = tuple(to_python_value(value) for value in key_values)
    pks=get_keys(conn,table)
    if len(pks)!=len(key_values): return None
    where=sql.SQL(" AND ").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in pks)
    q=sql.SQL("SELECT * FROM {} WHERE {} LIMIT 1").format(sql.Identifier(table),where)
    with conn.cursor() as cur:
        cur.execute(q,tuple(key_values))
        row=cur.fetchone()
        if not row: return None
        return dict(zip([d.name for d in cur.description],row))

def related_records(conn, table, record):
    if table not in ALLOWED_TABLES:
        raise ValueError("Unknown table")
    fks=get_foreign_keys(conn)
    outgoing=[]
    incoming=[]
    for src,col,dst,dcol in fks:
        if src==table and record.get(col) is not None:
            outgoing.append((dst,dcol,record[col],col))
        if dst==table and record.get(dcol) is not None:
            incoming.append((src,col,record[dcol],col))
    return outgoing,incoming
