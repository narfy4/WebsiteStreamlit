from pathlib import Path
import io, uuid
import streamlit as st
import pandas as pd
from psycopg2 import sql
from astronomy.db import (TABLE_LABELS, ALLOWED_TABLES, get_columns, get_keys,
    get_foreign_keys, fetch_table, fetch_record, related_records, to_python_value)
from astronomy.identification import identify_upload

DISPLAY_COLUMNS = {
 "star":["name","right_ascension","declination","apparent_magnitude","absolute_magnitude","distance","temperature","constellation_abbreviation","class_code","system_id"],
 "starsystem":["name"], "catalog":["name","release_year"], "planet":["star_id","planet_letter","mass","orbital_period"],
 "constellation":["name","area"], "spectralclass":["class_code","temperature_range","typical_color"],
 "observation":["observation_date","filter_band","telescope_id"], "observatory":["name","country","altitude"],
 "telescope":["name","aperture","type","observatory_id"], "image":["file_path","center_right_ascension","center_declination","field_of_view","upload_time"],
 "identificationresult":["image_id","star_id","confidence_score","detected_right_ascension","detected_declination"],
 "starcatalog":["star_id","catalog_id","designation"], "observationstar":["observation_id","star_id","measured_magnitude"],
 "mlmodelversion":["model_name","version"]
}

def _label(c):
    return c.replace("_"," ").title()

def _image_path(root, file_path):
    if not file_path: return None
    name=Path(str(file_path)).name
    base=Path(root).resolve()
    if str(file_path).startswith("uploaded_star_images/"):
        return base/"datasets"/"uploaded_star_images"/name
    return base/"datasets"/"star_images"/name

def _show_image(path, caption=None):
    if not path or not path.exists():
        st.caption("Image file is not present in the local datasets directory.")
        return
    if path.suffix.lower() in (".fits",".fit",".fts"):
        try:
            import numpy as np
            from astropy.io import fits
            with fits.open(path,memmap=False) as hdul:
                arr=next((h.data for h in hdul if h.data is not None and h.data.ndim==2),None)
            if arr is None: raise ValueError("No 2D image plane")
            arr=np.asarray(arr,dtype="float32")
            good=arr[np.isfinite(arr)]
            if not good.size: raise ValueError("No finite pixels")
            low,high=np.percentile(good,[0.5,99.5])
            if not np.isfinite(low) or not np.isfinite(high) or high<=low:
                raise ValueError("Image has no usable pixel intensity range")
            scaled=np.clip((arr-low)/(high-low),0,1)
            stretched=np.arcsinh(scaled/0.1)/np.arcsinh(10.0)
            pix=(np.clip(np.nan_to_num(stretched),0,1)*255).astype("uint8")
            from PIL import Image
            st.image(Image.fromarray(pix),caption=caption,use_container_width=True)
        except Exception as e: st.warning(f"Could not render FITS preview: {e}")
    else:
        st.image(str(path),caption=caption,use_container_width=True)

def _format_browser_rows(conn, table, frame):
    """Render the same readable foreign-key labels and units as Flask."""
    shown = frame.copy()
    with conn.cursor() as cur:
        if table == "star":
            cur.execute("SELECT abbreviation,name FROM constellation")
            constellations = dict(cur.fetchall())
            cur.execute("SELECT class_code,temperature_range,typical_color FROM spectralclass")
            spectral = {
                code: f"{code} — {temperature or 'Unknown'}, {color or 'Unknown'}"
                for code, temperature, color in cur.fetchall()
            }
            cur.execute("SELECT system_id,name FROM starsystem")
            systems = dict(cur.fetchall())
            if "constellation_abbreviation" in shown:
                shown["constellation_abbreviation"] = shown["constellation_abbreviation"].map(
                    lambda value: constellations.get(value, value) if pd.notna(value) else "Unknown"
                )
            if "class_code" in shown:
                shown["class_code"] = shown["class_code"].map(
                    lambda value: spectral.get(value, value) if pd.notna(value) else "Unknown"
                )
            if "system_id" in shown:
                shown["system_id"] = shown["system_id"].map(
                    lambda value: systems.get(value, "Not assigned") if pd.notna(value) else "Not assigned"
                )
            for column, decimals, suffix in (
                ("right_ascension", 6, "°"), ("declination", 6, "°"),
                ("apparent_magnitude", 2, ""), ("absolute_magnitude", 2, ""),
                ("distance", 2, " pc"), ("temperature", 0, " K"),
            ):
                if column in shown:
                    shown[column] = shown[column].map(
                        lambda value: f"{value:,.{decimals}f}{suffix}" if pd.notna(value) else "Unknown"
                    )
        elif table == "planet":
            cur.execute("SELECT star_id,name FROM star")
            names = dict(cur.fetchall())
            if "star_id" in shown:
                shown["star_id"] = shown["star_id"].map(
                    lambda value: names.get(value, f"Star #{value}") if pd.notna(value) else "Unknown"
                )
            for column, decimals, suffix in (
                ("mass", 4, " Jupiter masses"), ("orbital_period", 3, " days")
            ):
                if column in shown:
                    shown[column] = shown[column].map(
                        lambda value: f"{value:,.{decimals}f}{suffix}" if pd.notna(value) else "Unknown"
                    )
        elif table == "observation":
            cur.execute("SELECT telescope_id,name FROM telescope")
            names = dict(cur.fetchall())
            if "telescope_id" in shown:
                shown["telescope_id"] = shown["telescope_id"].map(
                    lambda value: names.get(value, f"Telescope #{value}") if pd.notna(value) else "Unknown"
                )
            if "measured_magnitude" in shown:
                shown["measured_magnitude"] = shown["measured_magnitude"].map(
                    lambda value: f"{value:.2f}" if pd.notna(value) else "Unknown"
                )
        elif table == "telescope":
            cur.execute("SELECT observatory_id,name FROM observatory")
            names = dict(cur.fetchall())
            if "observatory_id" in shown:
                shown["observatory_id"] = shown["observatory_id"].map(
                    lambda value: names.get(value, f"Observatory #{value}") if pd.notna(value) else "Unknown"
                )
            if "aperture" in shown:
                shown["aperture"] = shown["aperture"].map(
                    lambda value: f"{value:.2f}" if pd.notna(value) else "Unknown"
                )
    return shown



def _selected_cell(event, widget_key=None):
    """Return a dataframe selection once, ignoring stale selections on reruns."""
    cells = event.selection.cells
    if not cells:
        return None
    cell = cells[0]
    if isinstance(cell, dict):
        selected = (cell.get("row"), cell.get("column"))
    else:
        selected = tuple(cell)
    if widget_key is not None:
        state_key = f"_handled_table_selection_{widget_key}"
        if st.session_state.get(state_key) == selected:
            return None
        st.session_state[state_key] = selected
    return selected


def _clickable_style(frame, columns=None):
    """Visually distinguish cells that navigate to related database records."""
    columns = set(columns or frame.columns[:1])
    def style_column(column):
        if column.name in columns:
            return [
                "background-color: #f1e8fb; color: #63339a; font-weight: 700; text-decoration: underline;"
            ] * len(column)
        return [""] * len(column)
    return frame.style.apply(style_column, axis=0)


def _click_hint():
    st.caption("↗ Select a highlighted name or value in a table to open its database record.")


def _open_record(table, key_values):
    """Navigate directly to the selected database record."""
    key_values = [to_python_value(value) for value in key_values]
    # Keep selection fingerprints so old dataframe selections cannot fire again
    # when the user returns to the source page.
    if table == "star":
        st.session_state["selected_star_id"] = key_values[0]
        st.query_params["page"] = "Star Details"
    else:
        st.session_state["detail"] = (table, key_values)
        st.query_params["page"] = "Record Details"
    st.rerun()

def render_browser(conn):
    st.title("Astronomy Database")
    table_options=list(ALLOWED_TABLES)
    default=st.session_state.pop("table_override","star")
    if default not in table_options: default="star"
    table=st.selectbox("Select Table",table_options,index=table_options.index(default),format_func=lambda x:TABLE_LABELS[x])
    cols=[r[0] for r in get_columns(conn,table)]
    display_cols=[c for c in DISPLAY_COLUMNS.get(table,cols) if c in cols]
    nerd=st.toggle("iM: NurD — Show all database fields",value=False)
    if nerd: display_cols=cols
    searchable_cols=display_cols or cols
    with st.expander("Filters",expanded=True):
        c1,c2,c3=st.columns([2,1,1])
        search=c1.text_input("Search")
        search_default=searchable_cols.index("name") if "name" in searchable_cols else 0
        search_col=c2.selectbox("Search by Field",searchable_cols,index=search_default)
        sort_col=c3.selectbox("Primary Sort",display_cols or cols,index=0)
        c4,c5,c6=st.columns([1,1,1])
        sort_col2=c4.selectbox("Secondary Sort",display_cols or cols,index=0)
        direction=c5.selectbox("Primary Direction",["Ascending","Descending"])
        direction2=c6.selectbox("Secondary Direction",["Ascending","Descending"])
        per_page=st.selectbox("Records per page",[25,50,100],index=1)
    direction_sql="DESC" if direction=="Descending" else "ASC"
    direction2_sql="DESC" if direction2=="Descending" else "ASC"
    df,total=fetch_table(conn,table,search_col,search,sort_col,direction_sql,per_page,0,sort_col2,direction2_sql)
    pages=max(1,(total+per_page-1)//per_page)
    page=st.number_input(
        "Page",min_value=1,max_value=pages,value=1,step=1,
        key=f"browser_page_{table}_{search}_{search_col}_{sort_col}_{direction}_{sort_col2}_{direction2}_{per_page}",
    )
    df,total=fetch_table(conn,table,search_col,search,sort_col,direction_sql,per_page,(page-1)*per_page,sort_col2,direction2_sql)
    st.caption(f"Showing {(page-1)*per_page+1 if total else 0:,}–{min(page*per_page,total):,} of {total:,} records")
    if not df.empty:
        show=[c for c in display_cols if c in df.columns]
        display_frame=_format_browser_rows(conn,table,df[show])
        label_candidates = ("name", "designation", "file_path", "model_name", "observation_date", "planet_letter", "class_code", "abbreviation")
        label_column = next((column for column in label_candidates if column in display_frame.columns), display_frame.columns[0])
        display_frame[label_column] = display_frame[label_column].map(
            lambda value: f"↗ {value}" if pd.notna(value) else "↗ Unknown"
        )
        _click_hint()
        browser_widget_key = f"browse_table_{table}_{search}_{search_col}_{sort_col}_{direction}_{sort_col2}_{direction2}_{per_page}_{page}"
        table_event = st.dataframe(
            _clickable_style(display_frame, [label_column]),
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-cell",
            key=browser_widget_key,
        )
        selected_cell = _selected_cell(table_event, browser_widget_key)
        if selected_cell is not None:
            selected_row = selected_cell[0]
            primary_keys = get_keys(conn, table)
            _open_record(table, [df.iloc[selected_row][key] for key in primary_keys])
    else: st.info("No records match the current search.")
    if st.session_state.pop("generic_detail",False):
        detail=st.session_state.pop("detail",None)
        if detail: render_generic_detail(conn,*detail)

def render_generic_detail(conn,table,key_values):
    record=fetch_record(conn,table,key_values)
    if not record:
        st.error("Record not found.")
        return

    st.divider()
    st.subheader(f"{TABLE_LABELS.get(table,table)} — Record Details")

    # Match the Flask detail page: show readable labels for foreign-key
    # fields while retaining the original raw values in the database.
    detail_values = dict(record)
    for source_table, source_column, target_table, target_column in get_foreign_keys(conn, table):
        raw_value = record.get(source_column)
        if raw_value is None:
            detail_values[source_column] = "Unknown"
            continue
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT * FROM {} WHERE {}=%s LIMIT 1").format(
                    sql.Identifier(target_table), sql.Identifier(target_column)
                ),
                (raw_value,),
            )
            target_row = cur.fetchone()
            target_columns = [d.name for d in cur.description] if target_row else []
        if target_row:
            target_record = dict(zip(target_columns, target_row))
            label_field = next(
                (field for field in (
                    "name", "designation", "planet_letter", "abbreviation",
                    "class_code", "model_name", "file_path", "observation_date"
                ) if target_record.get(field) is not None),
                None,
            )
            if label_field:
                label = str(target_record[label_field])
                if label_field == "planet_letter":
                    label = f"Planet {label}"
                elif label_field == "file_path":
                    label = Path(label).name
                detail_values[source_column] = label
            else:
                detail_values[source_column] = " / ".join(
                    str(target_record.get(key)) for key in get_keys(conn, target_table)
                ) or str(raw_value)
        else:
            detail_values[source_column] = str(raw_value)

    detail_rows = []
    detail_targets = []
    foreign_key_columns = {source_column: (target_table, target_column)
        for _, source_column, target_table, target_column in get_foreign_keys(conn, table)}
    for field, value in detail_values.items():
        shown_value = "Unknown" if value is None else str(value)
        if field in foreign_key_columns and record.get(field) is not None:
            target_table, target_column = foreign_key_columns[field]
            target_record = None
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT * FROM {} WHERE {}=%s LIMIT 1").format(
                        sql.Identifier(target_table), sql.Identifier(target_column)),
                    (record[field],))
                row = cur.fetchone()
                names = [d.name for d in cur.description] if row else []
            if row:
                target_record = dict(zip(names, row))
                target_keys = get_keys(conn, target_table)
                detail_targets.append((target_table, [target_record[key] for key in target_keys]))
                shown_value = f"↗ {shown_value}"
            else:
                detail_targets.append(None)
        else:
            detail_targets.append(None)
        detail_rows.append({"Field": _label(field), "Value": shown_value})
    detail_frame = pd.DataFrame(detail_rows)
    _click_hint()
    detail_event = st.dataframe(
        _clickable_style(detail_frame, ["Value"]),
        use_container_width=True, hide_index=True,
        on_select="rerun", selection_mode="single-cell",
        key=f"record_fields_{table}_{'_'.join(map(str, key_values))}")
    selected_detail = _selected_cell(detail_event, f"record_fields_{table}_{'_'.join(map(str, key_values))}")
    if selected_detail is not None:
        target = detail_targets[selected_detail[0]]
        if target:
            _open_record(*target)
    if table=="image":
        st.markdown("#### Image Preview")
        image_path=_image_path(Path(__file__).resolve().parents[1],record.get("file_path"))
        _show_image(image_path,f"Image ID: {record.get('image_id')}")
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ir.*,s.name AS star_name
                FROM identificationresult ir
                LEFT JOIN star s ON s.star_id=ir.star_id
                WHERE ir.image_id=%s
                ORDER BY ir.confidence_score DESC
            """,(record.get("image_id"),))
            image_matches=cur.fetchall()
            match_columns=[d.name for d in cur.description]
        st.markdown(f"#### Identification Results ({len(image_matches)})")
        if image_matches:
            identification_frame = pd.DataFrame(image_matches, columns=match_columns)
            identification_event = st.dataframe(
                _clickable_style(identification_frame.assign(
                    **{"star_name": identification_frame["star_name"].map(lambda value: f"↗ {value}" if pd.notna(value) else "↗ Unknown")}),
                    ["star_name"]),
                use_container_width=True,
                hide_index=True,
                on_select="rerun",
                selection_mode="single-cell",
                key=f"image_identifications_{record.get('image_id')}",
            )
            selected_match = _selected_cell(identification_event, f"image_identifications_{record.get('image_id')}")
            if selected_match is not None:
                selected_star_id = identification_frame.iloc[selected_match[0]].get("star_id")
                if selected_star_id is not None:
                    _open_record("star", [selected_star_id])
        else:
            st.info("No identification results have been saved for this image.")

    outgoing,incoming=related_records(conn,table,record)
    if outgoing:
        st.markdown("#### References")
        reference_rows = []
        reference_targets = []
        for target, col, value, source_col in outgoing:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("SELECT * FROM {} WHERE {}=%s LIMIT 1").format(
                        sql.Identifier(target), sql.Identifier(col)
                    ),
                    (value,),
                )
                row = cur.fetchone()
                names = [d.name for d in cur.description] if row else []
            if row:
                item = dict(zip(names, row))
                title = next(
                    (str(item[field]) for field in ("name", "designation", "class_code", "abbreviation", "model_name")
                     if item.get(field) is not None),
                    str(value),
                )
                reference_rows.append({
                    "Relationship": TABLE_LABELS.get(target, target),
                    "Linked Record": title,
                })
                reference_targets.append((target, [item[key] for key in get_keys(conn, target)]))
        if reference_rows:
            reference_event = st.dataframe(
                _clickable_style(pd.DataFrame(reference_rows).assign(
                    **{"Linked Record": lambda frame: frame["Linked Record"].map(lambda value: f"↗ {value}")}),
                    ["Linked Record"]),
                hide_index=True,
                use_container_width=True,
                on_select="rerun",
                selection_mode="single-cell",
                key=f"outgoing_references_{table}_{'_'.join(map(str, key_values))}",
            )
            selected_reference = _selected_cell(reference_event, f"outgoing_references_{table}_{'_'.join(map(str, key_values))}")
            if selected_reference is not None:
                _open_record(*reference_targets[selected_reference[0]])

    for source,col,value,_ in incoming:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("SELECT * FROM {} WHERE {}=%s LIMIT 100").format(
                    sql.Identifier(source),sql.Identifier(col)
                ),
                (value,)
            )
            rows=cur.fetchall()
            names=[d.name for d in cur.description]
        if rows:
            st.markdown(f"#### Related {TABLE_LABELS.get(source,source)}")
            frame=pd.DataFrame(rows,columns=names)
            original_frame = frame.copy()
            _click_hint()
            clickable_column = next((name for name in ("name", "designation", "file_path", "model_name") if name in frame.columns), frame.columns[0])
            frame[clickable_column] = frame[clickable_column].map(lambda value: f"↗ {value}" if pd.notna(value) else "↗ Unknown")
            incoming_event = st.dataframe(
                _clickable_style(frame, [clickable_column]),
                use_container_width=True,
                hide_index=True,
                on_select="rerun",
                selection_mode="single-cell",
                key=f"incoming_records_{table}_{'_'.join(map(str, key_values))}_{source}_{col}",
            )
            selected_related = _selected_cell(incoming_event, f"incoming_records_{table}_{'_'.join(map(str, key_values))}_{source}_{col}")
            if selected_related is not None:
                source_keys = get_keys(conn, source)
                related_row = original_frame.iloc[selected_related[0]]
                _open_record(source, [related_row[key] for key in source_keys])

            # Render every foreign-key reference on each related row as its own
            # clickable linked-record entry, rather than combining labels into text.
            reference_rows = []
            reference_targets = []
            source_foreign_keys = [
                fk for fk in get_foreign_keys(conn) if fk[0] == source
            ]
            for _, related_row in original_frame.iterrows():
                for _, fk_column, target_table, target_column in source_foreign_keys:
                    raw_value = to_python_value(related_row.get(fk_column))
                    if raw_value is None or pd.isna(raw_value):
                        continue
                    with conn.cursor() as cur:
                        cur.execute(
                            sql.SQL("SELECT * FROM {} WHERE {}=%s LIMIT 1").format(
                                sql.Identifier(target_table), sql.Identifier(target_column)
                            ),
                            (raw_value,),
                        )
                        target_row = cur.fetchone()
                        target_names = [d.name for d in cur.description] if target_row else []
                    if not target_row:
                        continue
                    target_record = dict(zip(target_names, target_row))
                    target_label = next(
                        (str(target_record[field]) for field in (
                            "name", "designation", "class_code", "abbreviation",
                            "model_name", "file_path", "observation_date"
                        ) if target_record.get(field) is not None),
                        str(raw_value),
                    )
                    reference_rows.append({
                        "Relationship": TABLE_LABELS.get(target_table, target_table),
                        "Linked Record": f"↗ {target_label}",
                    })
                    reference_targets.append((
                        target_table,
                        [target_record[key] for key in get_keys(conn, target_table)],
                    ))
            if reference_rows:
                st.caption("References from these related records")
                reference_event = st.dataframe(
                    _clickable_style(pd.DataFrame(reference_rows), ["Linked Record"]),
                    use_container_width=True,
                    hide_index=True,
                    on_select="rerun",
                    selection_mode="single-cell",
                    key=f"incoming_references_{table}_{'_'.join(map(str, key_values))}_{source}_{col}",
                )
                selected_reference = _selected_cell(reference_event, f"incoming_references_{table}_{'_'.join(map(str, key_values))}_{source}_{col}")
                if selected_reference is not None:
                    _open_record(*reference_targets[selected_reference[0]])

def render_star_detail(conn):
    st.title("Star Details")
    search=st.text_input("Find a star by name or HYG ID")
    with conn.cursor() as cur:
        if search:
            cur.execute("""SELECT star_id,name,hyg_id FROM star
                WHERE name ILIKE %s OR CAST(hyg_id AS TEXT) ILIKE %s
                ORDER BY star_id LIMIT 100""",(f"%{search}%",f"%{search}%"))
        else:
            cur.execute("""SELECT star_id,name,hyg_id FROM star
                WHERE name IS NOT NULL ORDER BY apparent_magnitude NULLS LAST LIMIT 100""")
        stars=cur.fetchall()

    requested_star_id=st.session_state.get("selected_star_id")
    if requested_star_id is not None and not any(row[0] == requested_star_id for row in stars):
        with conn.cursor() as cur:
            cur.execute(
                "SELECT star_id,name,hyg_id FROM star WHERE star_id=%s",
                (requested_star_id,)
            )
            requested_star = cur.fetchone()
        if requested_star:
            stars = [requested_star] + stars

    if not stars:
        st.info("No matching stars found."); return
    default_index=next((i for i,row in enumerate(stars) if row[0]==requested_star_id),0)
    chosen=st.selectbox("Select Star",stars,index=default_index,format_func=lambda r:f"{r[1] or 'Unnamed Star'} (HYG {r[2]}) — ID {r[0]}",key=f"star_selector_{requested_star_id if requested_star_id is not None else 'default'}")
    star=fetch_record(conn,"star",[chosen[0]])
    if not star: return
    st.header(star.get("name") or "Unnamed Star")
    constellation=None
    if star.get("constellation_abbreviation"):
        with conn.cursor() as cur:
            cur.execute("SELECT name,abbreviation,area FROM constellation WHERE abbreviation=%s",(star["constellation_abbreviation"],))
            constellation=cur.fetchone()
    constellation_name = constellation[0] if constellation else star.get("constellation_abbreviation") or "Unknown constellation"
    spectral = None
    if star.get("class_code"):
        with conn.cursor() as cur:
            cur.execute(
                "SELECT temperature_range,typical_color FROM spectralclass WHERE class_code=%s",
                (star["class_code"],),
            )
            spectral = cur.fetchone()
    system = None
    if star.get("system_id") is not None:
        with conn.cursor() as cur:
            cur.execute("SELECT system_id,name FROM starsystem WHERE system_id=%s", (star["system_id"],))
            system = cur.fetchone()
    st.caption(constellation_name + (f" · {star.get('class_code')}" if star.get('class_code') else ""))

    # Related database values are selectable directly in this table.
    relationship_rows = {}
    relationship_targets = {}
    if constellation:
        relationship_rows["Constellation"] = constellation[0]
        relationship_targets["Constellation"] = ("constellation", [star["constellation_abbreviation"]])
    if spectral and star.get("class_code"):
        relationship_rows["Spectral Class"] = star["class_code"]
        relationship_targets["Spectral Class"] = ("spectralclass", [star["class_code"]])
    if system:
        relationship_rows["Star System"] = system[1] or f"System #{system[0]}"
        relationship_targets["Star System"] = ("starsystem", [system[0]])
    if relationship_rows:
        relationship_event = st.dataframe(
            _clickable_style(pd.DataFrame([{key: f"↗ {value}" for key, value in relationship_rows.items()}]), list(relationship_rows.keys())),
            hide_index=True,
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-cell",
            key=f"star_relationships_{star['star_id']}",
        )
        selected_relationship = _selected_cell(relationship_event, f"star_relationships_{star['star_id']}")
        if selected_relationship is not None:
            selected_column = selected_relationship[1]
            if isinstance(selected_column, int):
                selected_column = list(relationship_rows.keys())[selected_column]
            _open_record(*relationship_targets[selected_column])

    st.markdown('<div class="astro-card">',unsafe_allow_html=True)
    st.subheader("Physical Properties")
    physical = [
        ("HYG Catalog ID", star.get("hyg_id")),
        ("Apparent Magnitude", f"{star['apparent_magnitude']:.2f}" if star.get("apparent_magnitude") is not None else "Unknown"),
        ("Absolute Magnitude", f"{star['absolute_magnitude']:.2f}" if star.get("absolute_magnitude") is not None else "Unknown"),
        ("Distance", f"{star['distance']:.2f} parsecs" if star.get("distance") is not None else "Unknown"),
        ("Surface Temperature", f"{star['temperature']:,.0f} K" if star.get("temperature") is not None else "Unknown"),
        ("Spectral Classification", star.get("class_code") or "Unknown"),
        ("Temperature Range", spectral[0] if spectral and spectral[0] else "Unknown"),
        ("Typical Color", spectral[1] if spectral and spectral[1] else "Unknown"),
    ]
    physical_frame = pd.DataFrame([{"Property":k,"Value":v} for k,v in physical])
    physical_event = st.dataframe(
        physical_frame.style.apply(
            lambda row: ["", "background-color: #f1e8fb; color: #63339a; font-weight: 700; text-decoration: underline;"] if row.name == 5 else ["", ""],
            axis=1),
        hide_index=True, use_container_width=True,
        on_select="rerun", selection_mode="single-cell",
        key=f"star_physical_properties_{star['star_id']}")
    selected_physical = _selected_cell(physical_event, f"star_physical_properties_{star['star_id']}")
    if selected_physical is not None and selected_physical[0] == 5 and star.get("class_code"):
        _open_record("spectralclass", [star["class_code"]])
    st.subheader("Position in the Sky")
    position = [
        ("Right Ascension", f"{star['right_ascension']:.6f}°" if star.get("right_ascension") is not None else "Unknown"),
        ("Declination", f"{star['declination']:.6f}°" if star.get("declination") is not None else "Unknown"),
        ("Constellation", f"{constellation_name} ({star.get('constellation_abbreviation')})" if constellation else constellation_name),
        ("Constellation Area", f"{constellation[2]:.3f} square degrees" if constellation and constellation[2] is not None else "Unknown"),
    ]
    position_frame = pd.DataFrame([{"Property":k,"Value":v} for k,v in position])
    position_event = st.dataframe(
        position_frame.style.apply(
            lambda row: ["", "background-color: #f1e8fb; color: #63339a; font-weight: 700; text-decoration: underline;"] if row.name == 2 else ["", ""],
            axis=1),
        hide_index=True, use_container_width=True,
        on_select="rerun", selection_mode="single-cell",
        key=f"star_position_{star['star_id']}")
    selected_position = _selected_cell(position_event, f"star_position_{star['star_id']}")
    if selected_position is not None and selected_position[0] == 2 and constellation:
        _open_record("constellation", [star["constellation_abbreviation"]])
    st.subheader("Star System")
    if system:
        system_event = st.dataframe(
            _clickable_style(pd.DataFrame([{
                "Star System": f"↗ {system[1] or f'System #{system[0]}'}",
                "System ID": system[0],
            }]), ["Star System"]),
            hide_index=True,
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-cell",
            key=f"star_system_table_{star['star_id']}",
        )
        if _selected_cell(system_event, f"star_system_table_{star['star_id']}") is not None:
            _open_record("starsystem", [system[0]])
    else:
        st.info("No star system is currently associated with this star.")
    st.markdown("</div>",unsafe_allow_html=True)
    with conn.cursor() as cur:
        cur.execute("""SELECT sc.catalog_id,sc.designation,c.name FROM starcatalog sc
                       JOIN catalog c USING(catalog_id)
                       WHERE sc.star_id=%s ORDER BY c.name,sc.designation""",(star["star_id"],))
        cats=cur.fetchall()
        cur.execute("SELECT * FROM planet WHERE star_id=%s ORDER BY planet_letter",(star["star_id"],))
        planets=cur.fetchall(); pcols=[d.name for d in cur.description]
        cur.execute("""SELECT DISTINCT i.* FROM image i LEFT JOIN identificationresult ir ON ir.image_id=i.image_id
                       WHERE i.star_id=%s OR ir.star_id=%s ORDER BY i.upload_time DESC,i.image_id DESC""",(star["star_id"],star["star_id"]))
        images=cur.fetchall(); icols=[d.name for d in cur.description]
    st.subheader("Catalog Designations")
    if cats:
        catalog_frame = pd.DataFrame(
            [{"Catalog": f"↗ {row[2]}", "Designation": row[1]} for row in cats]
        )
        catalog_event = st.dataframe(
            _clickable_style(catalog_frame, ["Catalog"]),
            hide_index=True,
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-cell",
            key=f"star_catalogs_{star['star_id']}",
        )
        selected_catalog = _selected_cell(catalog_event, f"star_catalogs_{star['star_id']}")
        if selected_catalog is not None:
            _open_record("catalog", [cats[selected_catalog[0]][0]])
    else:
        st.info("No additional catalog designations are available.")

    st.subheader("Known Planets")
    if planets:
        planet_rows = []
        for planet in planets:
            item = dict(zip(pcols, planet))
            planet_rows.append({
                "Planet": f"↗ Planet {item.get('planet_letter')}",
                "Mass": (
                    f"{item['mass']:.4f} Jupiter masses"
                    if item.get("mass") is not None else "Unknown"
                ),
                "Orbital Period": (
                    f"{item['orbital_period']:.3f} days"
                    if item.get("orbital_period") is not None else "Unknown"
                ),
            })
        planet_frame = pd.DataFrame(planet_rows)
        planet_event = st.dataframe(
            _clickable_style(planet_frame, ["Planet"]),
            hide_index=True,
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-cell",
            key=f"star_planets_{star['star_id']}",
        )
        selected_planet_cell = _selected_cell(planet_event, f"star_planets_{star['star_id']}")
        if selected_planet_cell is not None:
            selected_planet = planets[selected_planet_cell[0]]
            planet_record = dict(zip(pcols, selected_planet))
            _open_record("planet", [planet_record["star_id"], planet_record["planet_letter"]])
    else:
        st.info("No known planets are currently recorded for this star.")

    st.subheader(f"Images ({len(images)})")
    if images:
        image_frame = pd.DataFrame([
            {
                "Image ID": item.get("image_id"),
                "File": f"↗ {Path(str(item.get('file_path') or '')).name}",
                "Type": "User Upload" if str(item.get("file_path","")).startswith("uploaded_star_images/") else "Reference Image",
                "Uploaded": item.get("upload_time"),
            }
            for item in (dict(zip(icols, row)) for row in images)
        ])
        image_event = st.dataframe(
            _clickable_style(image_frame, ["File"]),
            hide_index=True,
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-cell",
            key=f"star_images_{star['star_id']}",
        )
        selected_image = _selected_cell(image_event, f"star_images_{star['star_id']}")
        if selected_image is not None:
            selected_image_record = dict(zip(icols, images[selected_image[0]]))
            _open_record("image", [selected_image_record["image_id"]])

        preview_columns = st.columns(3)
        for index, row in enumerate(images):
            item = dict(zip(icols, row))
            path = _image_path(Path(__file__).resolve().parents[1], item.get("file_path"))
            with preview_columns[index % 3]:
                _show_image(path, f"Image ID: {item.get('image_id')}")
    else:
        st.info("No images are currently associated with this star.")

def render_upload(conn, root):
    st.title("Upload Star Image")
    st.write("Upload an astronomical image, associate it with a catalog star, and run the original star-identification pipeline.")

    star_search=st.text_input("Search the Star Catalog by star name or HYG ID")
    with conn.cursor() as cur:
        if len(star_search.strip()) >= 2:
            pattern=f"%{star_search.strip()}%"
            cur.execute("""
                SELECT star_id,name,hyg_id FROM star
                WHERE name ILIKE %s OR CAST(hyg_id AS TEXT) ILIKE %s
                ORDER BY star_id LIMIT 20
            """,(pattern,pattern))
        else:
            cur.execute("""
                SELECT star_id,name,hyg_id FROM star
                WHERE name IS NOT NULL
                ORDER BY apparent_magnitude NULLS LAST LIMIT 20
            """)
        stars=cur.fetchall()
    if not stars:
        st.warning("No matching named stars were found. Enter at least two characters to search.")
        return

    selected=st.selectbox(
        "Select the reference star", stars,
        format_func=lambda r:f"{r[1]} (HYG {r[2]})"
    )
    uploaded=st.file_uploader(
        "Choose an astronomical image",
        type=["png","jpg","jpeg","gif","webp","fits","fit","fts"]
    )

    provide_hints=st.checkbox(
        "I know the approximate sky position and field of view (required for JPG/PNG)",
        value=False
    )
    ra=dec=fov=None
    if provide_hints:
        a,b,c=st.columns(3)
        ra=a.number_input("Center Right Ascension (degrees)",min_value=0.0,max_value=359.999999,value=0.0,format="%.6f")
        dec=b.number_input("Center Declination (degrees)",min_value=-90.0,max_value=90.0,value=0.0,format="%.6f")
        fov=c.number_input("Field of View (degrees)",min_value=0.0001,value=0.1,format="%.4f")

    st.caption(
        "FITS images use their embedded celestial WCS. JPG/PNG/GIF/WEBP images use "
        "the original geometric star-pair matcher and require approximate center RA, "
        "center Dec, and field of view. The selected catalog star is used as an anchor."
    )

    if uploaded and st.button("Upload and Identify Image",type="primary"):
        target=None
        committed=False
        try:
            payload=uploaded.getvalue()
            if not payload or len(payload)>10*1024*1024:
                raise ValueError("Image must be non-empty and no larger than 10 MB.")

            ext=Path(uploaded.name).suffix.lower()
            allowed={".png",".jpg",".jpeg",".gif",".webp",".fits",".fit",".fts"}
            if ext not in allowed:
                raise ValueError("Unsupported image format.")

            is_fits=ext in {".fits",".fit",".fts"}
            if not is_fits and any(value is None for value in (ra,dec,fov)):
                raise ValueError("Raster images require center RA, center declination, and field of view. Enable the approximate-position option and enter all three values.")

            if ra is not None and not 0 <= ra < 360:
                raise ValueError("Right ascension must be at least 0 and less than 360.")
            if dec is not None and not -90 <= dec <= 90:
                raise ValueError("Declination must be between -90 and 90.")
            if fov is not None and fov <= 0:
                raise ValueError("Field of view must be greater than 0.")

            import uuid
            safe_name=Path(uploaded.name).name.replace(" ","_")
            filename=f"{uuid.uuid4().hex}_{safe_name}"
            upload_dir=Path(root).resolve()/"datasets"/"uploaded_star_images"
            upload_dir.mkdir(parents=True,exist_ok=True)
            target=upload_dir/filename
            target.write_bytes(payload)
            rel=f"uploaded_star_images/{filename}"

            # Validate the complete upload before creating its database record.
            if is_fits:
                from astropy.io import fits
                with fits.open(target,memmap=False) as hdul:
                    if not any(h.data is not None and getattr(h.data,"ndim",0)==2 for h in hdul):
                        raise ValueError("No two-dimensional image found in the FITS file.")
            else:
                from PIL import Image
                with Image.open(io.BytesIO(payload)) as image:
                    image.verify()

            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM star WHERE star_id=%s",(selected[0],))
                if cur.fetchone() is None:
                    raise ValueError("Selected star does not exist in the catalog.")
                cur.execute("""
                    INSERT INTO image
                        (file_path,center_right_ascension,center_declination,field_of_view,star_id)
                    VALUES (%s,%s,%s,%s,%s)
                    RETURNING image_id
                """,(rel,ra,dec,fov,selected[0]))
                image_id=cur.fetchone()[0]

            with st.spinner("Running the original star detector and identification pipeline..."):
                result=identify_upload(
                    conn,
                    image_id=image_id,
                    selected_star_id=selected[0],
                    image_path=target,
                    center_ra=ra,
                    center_dec=dec,
                    field_of_view=fov,
                )

            if result.get("status")!="solved":
                conn.rollback()
                target.unlink(missing_ok=True)
                st.warning(result.get("message","The image could not be identified."))
                st.caption("The original upload workflow retains an image only after a successful identification.")
                return

            conn.commit()
            committed=True
            st.success(
                f"Image #{image_id} identified successfully using {result['model']}: "
                f"{result['detections']:,} sources detected and {result['identified']:,} stars identified."
            )
            st.caption(
                f"Image confidence: {result['image_confidence']:.3f} · "
                f"Fit error: {result['fit_error_px']:.2f} px · "
                f"Center: RA {result['solution']['center_ra']:.5f}°, "
                f"Dec {result['solution']['center_dec']:.5f}° · "
                f"FOV: {result['solution']['fov_deg']:.4f}°"
            )

            matches=result.get("matches",[])
            if matches:
                match_rows=[{
                    "Star":m["name"] or f"Star ID {m['star_id']}",
                    "Star ID":m["star_id"],
                    "Magnitude":m["magnitude"],
                    "Confidence":m["confidence"],
                    "Pixel X":round(m["x"],2),
                    "Pixel Y":round(m["y"],2),
                    "Detected RA":round(m["ra"],6),
                    "Detected Dec":round(m["dec"],6),
                } for m in matches if m.get("star_id") is not None]
                st.dataframe(pd.DataFrame(match_rows),use_container_width=True,hide_index=True)

            comparison=result.get("reference_comparison",{})
            if comparison.get("status")=="compared":
                st.markdown("#### Comparison with Previous Uploads")
                st.write(
                    f"Compared against {comparison['compared_images']} prior successful "
                    f"image(s) of this star. Best radial-profile similarity: "
                    f"{comparison['best_similarity_percent']:.1f}%."
                )
                if comparison.get("references"):
                    st.dataframe(pd.DataFrame(comparison["references"]),use_container_width=True,hide_index=True)
            elif comparison.get("status")=="no_reference_images":
                st.caption("No previous successful uploads of this star were available for comparison.")
            elif comparison.get("message"):
                st.caption(comparison["message"])

        except Exception as e:
            if not committed:
                conn.rollback()
                if target is not None:
                    target.unlink(missing_ok=True)
            st.error(f"Image upload or identification failed: {e}")
