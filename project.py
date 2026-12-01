
from pathlib import Path

import psycopg2
import pandas as pd
import streamlit as st

from astronomy.db import get_connection, table_counts, TABLE_LABELS
from astronomy.auth import current_user, render_auth_page
from astronomy.queries import render_database_queries
from astronomy.views import (
    render_browser,
    render_star_detail,
    render_generic_detail,
    render_upload,
)
from astronomy.theme import (
    inject_original_styles,
    render_navigation,
    render_footer,
)

ROOT = Path(__file__).resolve().parent

st.set_page_config(
    page_title="Astronomy Database",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_original_styles(ROOT)
page = render_navigation()

try:
    with get_connection() as conn:

        user = current_user(conn)

        if page in {"Login", "Register", "Logout"}:
            render_auth_page(conn, page)

        elif page == "Home":
            st.markdown(
                """
                <div class="site-page-title">
                    <h1>Astronomy Database</h1>
                    <p>
                        Explore stars, planetary systems, astronomical catalogs,
                        observatories, and image-identification results.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            counts = table_counts(conn)
            total = sum(counts.values())

            c1, c2, c3, c4 = st.columns(4)

            c1.metric("Total Records", f"{total:,}")
            c2.metric("Stars", f"{counts.get('star', 0):,}")
            c3.metric("Catalog Entries", f"{counts.get('starcatalog', 0):,}")
            c4.metric("Images", f"{counts.get('image', 0):,}")

            st.markdown(
                '<h2 class="site-section-title">Database Overview</h2>',
                unsafe_allow_html=True,
            )

            overview = pd.DataFrame(
                [
                    {
                        "Table": TABLE_LABELS.get(name, name),
                        "Records": count,
                    }
                    for name, count in counts.items()
                ]
            )

            overview["Table"] = overview["Table"].map(lambda value: f"↗ {value}")
            st.caption("↗ Select a highlighted table name to open it in Browse Database.")
            overview_event = st.dataframe(
                overview.style.apply(
                    lambda column: [
                        "background-color: #f1e8fb; color: #63339a; font-weight: 700; text-decoration: underline;"
                    ] * len(column) if column.name == "Table" else [""] * len(column),
                    axis=0,
                ),
                hide_index=True,
                use_container_width=True,
                on_select="rerun",
                selection_mode="single-cell",
                key="database_overview_tables",
            )
            if overview_event.selection.cells:
                cell = overview_event.selection.cells[0]
                selected_cell = (cell.get("row"), cell.get("column")) if isinstance(cell, dict) else tuple(cell)
                selection_state_key = "_handled_table_selection_database_overview_tables"
                if st.session_state.get(selection_state_key) != selected_cell:
                    st.session_state[selection_state_key] = selected_cell
                    selected_table_index = selected_cell[0]
                    selected_table = list(counts.keys())[selected_table_index]
                    st.session_state["table_override"] = selected_table
                    st.query_params["page"] = "Stars DB"
                    st.rerun()


        elif page == "Database Queries":
            render_database_queries(conn)

        elif page == "Stars DB":
            render_browser(conn)

        elif page == "Star Details":
            render_star_detail(conn)

        elif page == "Record Details":
            detail = st.session_state.get("detail")
            if detail:
                render_generic_detail(conn, *detail)
            else:
                st.warning("No database record was selected.")
                if st.button("Browse Database"):
                    st.query_params["page"] = "Stars DB"
                    st.rerun()

        elif page == "Upload Image":
            if user is None:
                st.warning("You must sign in to upload astronomical images.")
                left, right = st.columns(2)
                if left.button("Sign In", use_container_width=True):
                    st.query_params["page"] = "Login"
                    st.rerun()
                if right.button("Create Account", use_container_width=True):
                    st.query_params["page"] = "Register"
                    st.rerun()
            else:
                render_upload(conn, ROOT)

except psycopg2.OperationalError as exc:
    st.error("Could not connect to the astronomy database.")
    st.exception(exc)
    st.info(
        "Check the PostgreSQL settings in your .env file "
        "and confirm that PostgreSQL is running."
    )

except psycopg2.Error as exc:
    st.error("A PostgreSQL query or database operation failed.")
    st.exception(exc)

except Exception as exc:
    st.error("An unexpected application error occurred while rendering this page.")
    st.exception(exc)

render_footer()
