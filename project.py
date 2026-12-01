from pathlib import Path
import streamlit as st
from astronomy.db import get_connection, query_df, table_counts, TABLE_LABELS
from astronomy.views import render_browser, render_star_detail, render_generic_detail, render_upload

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="Astronomy Database", page_icon="✦", layout="wide", initial_sidebar_state="expanded")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"] {font-family: Inter, sans-serif;}
.stApp {background:#f4f1f8;color:#292333;}
[data-testid="stHeader"] {background:rgba(244,241,248,.92);}
[data-testid="stSidebar"] {background:#21172e;border-right:1px solid #39264e;}
[data-testid="stSidebar"] * {color:#f6efff !important;}
[data-testid="stSidebar"] .stRadio label {padding:7px 4px;}
h1,h2,h3 {color:#483d8b;}
h1 {font-weight:800; letter-spacing:-.7px;}
div[data-testid="stMetric"] {background:white;border:1px solid #d8c9e8;border-radius:10px;padding:16px 18px;}
div[data-testid="stMetric"] label {color:#625574;}
div[data-testid="stDataFrame"] {border:1px solid #d8c9e8;border-radius:9px;overflow:hidden;}
.stButton button, .stDownloadButton button {border-radius:6px;border:1px solid #9966cc;background:#9966cc;color:white;font-weight:600;}
.stButton button:hover, .stDownloadButton button:hover {background:#4b0082;border-color:#4b0082;color:white;}
div[data-testid="stTextInput"] input, div[data-testid="stSelectbox"] div[role="combobox"], div[data-testid="stNumberInput"] input {border-radius:5px;}
.astro-card {background:#fff;border:1px solid #d8c9e8;border-radius:10px;padding:22px;margin:12px 0 22px 0;}
.astro-muted {color:#756b80;}
hr {border-color:#e3d9ed;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

with st.sidebar:
    logo = ROOT / "stars_logo.jpg"
    if logo.exists():
        st.image(str(logo), use_container_width=True)
    st.markdown("## Astronomy Database")
    st.caption("Star catalog • Images • Identification")
    pages = ["Dashboard", "Browse Database", "Star Details", "Upload Star Image"]
    page = st.radio("Navigation", pages, label_visibility="collapsed")
    st.divider()
    st.caption("PostgreSQL · Psycopg2")

try:
    with get_connection() as conn:
        if page == "Dashboard":
            st.title("Astronomy Database")
            st.markdown("Explore stars, planetary systems, astronomical catalogs, observatories, and image-identification results.")
            counts = table_counts(conn)
            total = sum(counts.values())
            c1,c2,c3,c4 = st.columns(4)
            c1.metric("Total Records", f"{total:,}")
            c2.metric("Stars", f"{counts.get('star',0):,}")
            c3.metric("Catalog Entries", f"{counts.get('starcatalog',0):,}")
            c4.metric("Images", f"{counts.get('image',0):,}")
            st.markdown('<div class="astro-card">', unsafe_allow_html=True)
            st.subheader("Database Overview")
            import pandas as pd
            overview = pd.DataFrame([{"Table": TABLE_LABELS.get(k,k), "Records": v} for k,v in counts.items()])
            st.dataframe(overview, hide_index=True, use_container_width=True)
            st.markdown("</div>", unsafe_allow_html=True)
            st.subheader("Explore")
            a,b,c = st.columns(3)
            if a.button("Browse Stars", use_container_width=True): st.session_state["page_override"]="Browse Database"; st.session_state["table_override"]="star"; st.rerun()
            if b.button("Browse Planets", use_container_width=True): st.session_state["page_override"]="Browse Database"; st.session_state["table_override"]="planet"; st.rerun()
            if c.button("View Images", use_container_width=True): st.session_state["page_override"]="Browse Database"; st.session_state["table_override"]="image"; st.rerun()
        elif page == "Browse Database":
            render_browser(conn)
        elif page == "Star Details":
            render_star_detail(conn)
        elif page == "Upload Star Image":
            render_upload(conn, ROOT)
except Exception as exc:
    st.error("Could not connect to the astronomy database.")
    st.exception(exc)
    st.info("Check the PostgreSQL settings in your .env file and confirm that PostgreSQL is running.")
