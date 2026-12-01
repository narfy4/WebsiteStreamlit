from __future__ import annotations

import pandas as pd
import streamlit as st


def _show_query_table(frame, key, table_for_row, clickable_columns):
    """Show query output with highlighted clickable labels and record navigation."""
    if frame.empty:
        st.info("No matching records were found.")
        return
    clickable_columns = set(clickable_columns).intersection(frame.columns)
    shown = frame.copy()
    for column_name in clickable_columns:
        shown[column_name] = shown[column_name].map(
            lambda value: f"↗ {value}" if pd.notna(value) else "↗ Unknown"
        )
    def highlight(column):
        if column.name in clickable_columns:
            return ["background-color: #f1e8fb; color: #63339a; font-weight: 700; text-decoration: underline;"] * len(column)
        return [""] * len(column)
    st.caption("↗ Only highlighted values are links to database records.")
    event = st.dataframe(
        shown.style.apply(highlight, axis=0),
        use_container_width=True, hide_index=True,
        on_select="rerun", selection_mode="single-cell", key=f"{key}_table")
    if event.selection.cells:
        cell = event.selection.cells[0]
        selected_cell = (cell.get("row"), cell.get("column")) if isinstance(cell, dict) else tuple(cell)
        selection_state_key = f"_handled_table_selection_{key}"
        if st.session_state.get(selection_state_key) == selected_cell:
            return
        st.session_state[selection_state_key] = selected_cell
        row_index, column = selected_cell
        column_name = column if isinstance(column, str) else frame.columns[column]
        if column_name not in clickable_columns:
            return
        target = table_for_row(frame.iloc[row_index], column_name)
        if target:
            table, keys = target
            st.session_state["detail"] = (table, keys)
            if table == "star":
                st.session_state["selected_star_id"] = keys[0]
                st.query_params["page"] = "Star Details"
            else:
                st.query_params["page"] = "Record Details"
            st.rerun()


def _options(conn, query, params=(), all_label="All"):
    with conn.cursor() as cur:
        cur.execute(query, params)
        values = [row[0] for row in cur.fetchall() if row[0] is not None]
    return [all_label] + values


def _run_query(conn, query, params=()):
    with conn.cursor() as cur:
        cur.execute(query, params)
        rows = cur.fetchall()
        columns = [item.name for item in cur.description]
    return pd.DataFrame(rows, columns=columns)


def render_database_queries(conn):
    """Ten user-triggered SQL interactions using JOIN and/or GROUP BY."""
    st.title("Database Queries")
    st.write(
        "Explore related astronomy records using ten database queries. "
        "Each Run button executes a PostgreSQL query containing a JOIN or GROUP BY."
    )

    tabs = st.tabs([
        "Stars by Constellation",
        "Star Systems",
        "Planets",
        "Observations",
        "Catalog Coverage",
        "Spectral Classes",
        "Most Observed Stars",
        "Telescope Activity",
        "Planets by System",
        "Stars by Catalog",
    ])

    with tabs[0]:
        st.subheader("Stars by Constellation")
        constellations = _options(
            conn, "SELECT name FROM constellation ORDER BY name"
        )
        selected = st.selectbox("Constellation", constellations, key="query_constellation")
        if st.button("Run Constellation Query", key="run_constellation", type="primary"):
            query = """
                SELECT s.star_id, s.name AS star_name, c.name AS constellation,
                       c.abbreviation AS constellation_abbreviation,
                       s.apparent_magnitude, s.distance, s.temperature
                FROM star AS s
                JOIN constellation AS c
                  ON s.constellation_abbreviation = c.abbreviation
                WHERE (%s = 'All' OR c.name = %s)
                ORDER BY c.name, s.apparent_magnitude NULLS LAST, s.name
                LIMIT 5000
            """
            result_key = f"query_results_constellation_{selected}"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query, (selected, selected))
        result_key = f"query_results_constellation_{selected}"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} matching stars")
            _show_query_table(frame, result_key,
                lambda row, column: (
                    ("star", [row["star_id"]]) if column == "star_name"
                    else ("constellation", [row["constellation_abbreviation"]]) if column == "constellation"
                    else None
                ),
                clickable_columns=("star_name", "constellation"))

    with tabs[1]:
        st.subheader("Stars in Star Systems")
        systems = _options(
            conn,
            "SELECT name FROM starsystem WHERE name IS NOT NULL ORDER BY name"
        )
        selected = st.selectbox("Star system", systems, key="query_system")
        if st.button("Run Star System Query", key="run_system", type="primary"):
            query = """
                SELECT ss.system_id, ss.name AS star_system, s.star_id,
                       s.name AS star_name, s.apparent_magnitude,
                       s.right_ascension, s.declination
                FROM starsystem AS ss
                JOIN star AS s ON s.system_id = ss.system_id
                WHERE (%s = 'All' OR ss.name = %s)
                ORDER BY ss.name, s.name
                LIMIT 5000
            """
            result_key = f"query_results_systems_{selected}"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query, (selected, selected))
        result_key = f"query_results_systems_{selected}"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} associated stars")
            _show_query_table(frame, result_key,
                lambda row, column: (
                    ("star", [row["star_id"]]) if column in ("star_name", "star_id")
                    else ("starsystem", [row["system_id"]]) if column in ("star_system", "system_id")
                    else None
                ),
                clickable_columns=("star_system", "star_name"))

    with tabs[2]:
        st.subheader("Planets and Their Host Stars")
        hosts = _options(
            conn,
            """SELECT DISTINCT s.name
               FROM star AS s JOIN planet AS p ON p.star_id = s.star_id
               WHERE s.name IS NOT NULL ORDER BY s.name"""
        )
        selected = st.selectbox("Host star", hosts, key="query_host_star")
        if st.button("Run Planet Query", key="run_planets", type="primary"):
            query = """
                SELECT s.name AS host_star, s.star_id,
                       p.planet_letter, p.mass, p.orbital_period
                FROM planet AS p
                JOIN star AS s ON s.star_id = p.star_id
                WHERE (%s = 'All' OR s.name = %s)
                ORDER BY s.name, p.planet_letter
                LIMIT 5000
            """
            result_key = f"query_results_planets_{selected}"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query, (selected, selected))
        result_key = f"query_results_planets_{selected}"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} planets")
            _show_query_table(frame, result_key,
                lambda row, column: (
                    ("star", [row["star_id"]]) if column in ("host_star", "star_id")
                    else ("planet", [row["star_id"], row["planet_letter"]]) if column == "planet_letter"
                    else None
                ),
                clickable_columns=("host_star", "planet_letter"))

    with tabs[3]:
        st.subheader("Observations, Telescopes, and Observatories")
        observatories = _options(
            conn, "SELECT name FROM observatory ORDER BY name"
        )
        selected = st.selectbox("Observatory", observatories, key="query_observatory")
        if st.button("Run Observation Query", key="run_observations", type="primary"):
            query = """
                SELECT o.observation_id, o.observation_date, o.filter_band,
                       o.telescope_id, t.name AS telescope, t.observatory_id,
                       ob.name AS observatory, t.aperture, t.type AS telescope_type
                FROM observation AS o
                JOIN telescope AS t ON o.telescope_id = t.telescope_id
                JOIN observatory AS ob ON t.observatory_id = ob.observatory_id
                WHERE (%s = 'All' OR ob.name = %s)
                ORDER BY o.observation_date DESC
                LIMIT 5000
            """
            result_key = f"query_results_observations_{selected}"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query, (selected, selected))
        result_key = f"query_results_observations_{selected}"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} observations")
            _show_query_table(frame, result_key,
                lambda row, column: (
                    ("observation", [row["observation_id"]]) if column in ("observation_id", "observation_date")
                    else ("telescope", [row["telescope_id"]]) if column in ("telescope", "telescope_id")
                    else ("observatory", [row["observatory_id"]]) if column in ("observatory", "observatory_id")
                    else None
                ),
                clickable_columns=("observation_date", "telescope", "observatory"))

    with tabs[4]:
        st.subheader("Catalog Coverage")
        st.write("Compare the number of star designations recorded in each catalog.")
        if st.button("Run Catalog Coverage Query", key="run_catalog_coverage", type="primary"):
            query = """
                SELECT c.catalog_id, c.name AS catalog,
                       c.release_year, COUNT(sc.star_id) AS total_star_entries,
                       COUNT(DISTINCT sc.star_id) AS distinct_stars
                FROM catalog AS c
                LEFT JOIN starcatalog AS sc ON sc.catalog_id = c.catalog_id
                GROUP BY c.catalog_id, c.name, c.release_year
                ORDER BY total_star_entries DESC, c.name
            """
            result_key = "query_results_catalogs"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query)
        result_key = "query_results_catalogs"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} catalogs")
            _show_query_table(frame, result_key,
                lambda row, column: ("catalog", [row["catalog_id"]]) if column == "catalog" else None,
                clickable_columns=("catalog",))

    with tabs[5]:
        st.subheader("Stars by Spectral Class")
        st.write("Count cataloged stars in each spectral class.")
        if st.button("Run Spectral Class Query", key="run_spectral_classes", type="primary"):
            query = """
                SELECT sc.class_code, COUNT(s.star_id) AS total_stars
                FROM spectralclass AS sc
                LEFT JOIN star AS s ON s.class_code = sc.class_code
                GROUP BY sc.class_code
                ORDER BY total_stars DESC, sc.class_code
            """
            result_key = "query_results_spectral_classes"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query)
        result_key = "query_results_spectral_classes"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} spectral classes")
            _show_query_table(
                frame, result_key,
                lambda row, column: ("spectralclass", [row["class_code"]]) if column == "class_code" else None,
                clickable_columns=("class_code",)
            )

    with tabs[6]:
        st.subheader("Most Observed Stars")
        st.write("Rank stars by the number of observations associated with them.")
        if st.button("Run Most Observed Stars Query", key="run_most_observed_stars", type="primary"):
            query = """
                SELECT s.star_id, s.name AS star_name,
                       COUNT(DISTINCT os.observation_id) AS observation_count
                FROM observationstar AS os
                JOIN star AS s ON s.star_id = os.star_id
                GROUP BY s.star_id, s.name
                ORDER BY observation_count DESC, s.name
                LIMIT 500
            """
            result_key = "query_results_most_observed_stars"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query)
        result_key = "query_results_most_observed_stars"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} stars")
            _show_query_table(
                frame, result_key,
                lambda row, column: ("star", [row["star_id"]]) if column == "star_name" else None,
                clickable_columns=("star_name",)
            )

    with tabs[7]:
        st.subheader("Observation Activity by Telescope")
        st.write("Compare observation counts across telescopes and their observatories.")
        if st.button("Run Telescope Activity Query", key="run_telescope_activity", type="primary"):
            query = """
                SELECT t.telescope_id, t.name AS telescope,
                       ob.observatory_id, ob.name AS observatory,
                       COUNT(o.observation_id) AS observation_count
                FROM telescope AS t
                JOIN observatory AS ob ON ob.observatory_id = t.observatory_id
                LEFT JOIN observation AS o ON o.telescope_id = t.telescope_id
                GROUP BY t.telescope_id, t.name, ob.observatory_id, ob.name
                ORDER BY observation_count DESC, t.name
            """
            result_key = "query_results_telescope_activity"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query)
        result_key = "query_results_telescope_activity"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} telescopes")
            _show_query_table(
                frame, result_key,
                lambda row, column: (
                    ("telescope", [row["telescope_id"]]) if column == "telescope"
                    else ("observatory", [row["observatory_id"]]) if column == "observatory"
                    else None
                ),
                clickable_columns=("telescope", "observatory")
            )

    with tabs[8]:
        st.subheader("Planets by Star System")
        st.write("Count the known planets hosted by stars in each star system.")
        if st.button("Run Planets by System Query", key="run_planets_by_system", type="primary"):
            query = """
                SELECT ss.system_id, ss.name AS star_system,
                       COUNT(DISTINCT p.planet_letter) AS planet_count,
                       COUNT(DISTINCT s.star_id) AS host_star_count
                FROM starsystem AS ss
                LEFT JOIN star AS s ON s.system_id = ss.system_id
                LEFT JOIN planet AS p ON p.star_id = s.star_id
                GROUP BY ss.system_id, ss.name
                ORDER BY planet_count DESC, ss.name
            """
            result_key = "query_results_planets_by_system"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query)
        result_key = "query_results_planets_by_system"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} star systems")
            _show_query_table(
                frame, result_key,
                lambda row, column: ("starsystem", [row["system_id"]]) if column == "star_system" else None,
                clickable_columns=("star_system",)
            )

    with tabs[9]:
        st.subheader("Stars by Catalog")
        st.write("Browse the stars associated with each astronomical catalog.")
        catalogs = _options(
            conn, "SELECT name FROM catalog ORDER BY name"
        )
        selected = st.selectbox("Catalog", catalogs, key="query_stars_catalog")
        if st.button("Run Stars by Catalog Query", key="run_stars_by_catalog", type="primary"):
            query = """
                SELECT c.catalog_id, c.name AS catalog,
                       s.star_id, s.name AS star_name,
                       s.apparent_magnitude, s.distance
                FROM catalog AS c
                JOIN starcatalog AS sc ON sc.catalog_id = c.catalog_id
                JOIN star AS s ON s.star_id = sc.star_id
                WHERE (%s = 'All' OR c.name = %s)
                ORDER BY c.name, s.name
                LIMIT 5000
            """
            result_key = f"query_results_stars_catalog_{selected}"
            st.session_state.pop(f"_handled_table_selection_{result_key}", None)
            st.session_state[result_key] = _run_query(conn, query, (selected, selected))
        result_key = f"query_results_stars_catalog_{selected}"
        frame = st.session_state.get(result_key)
        if frame is not None:
            st.caption(f"{len(frame):,} cataloged stars")
            _show_query_table(
                frame, result_key,
                lambda row, column: (
                    ("catalog", [row["catalog_id"]]) if column == "catalog"
                    else ("star", [row["star_id"]]) if column == "star_name"
                    else None
                ),
                clickable_columns=("catalog", "star_name")
            )
