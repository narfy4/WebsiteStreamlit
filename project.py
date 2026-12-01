
from pathlib import Path
import os
import subprocess
import sys
import venv
from datetime import datetime
import shutil
import time


ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
REQUIREMENTS_FILE = ROOT / "requirements.txt"
ENV_EXAMPLE = ROOT / ".env.example"
ENV_FILE = ROOT / ".env"


def _venv_python() -> Path:
    """Return the platform-specific Python executable inside the project venv."""
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def _setup_project() -> int:
    """Create the local environment, install requirements, and prepare .env."""
    print("\nAstronomy Database — project setup")
    print("==================================")

    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is required.")
        print(f"Detected: {sys.version.split()[0]}")
        return 1

    if (
        sys.prefix != sys.base_prefix
        and Path(sys.prefix).resolve() == VENV_DIR.resolve()
    ):
        python_executable = Path(sys.executable)
        print(f"Using project virtual environment: {python_executable}")
    else:
        python_executable = _venv_python()
        if not python_executable.exists():
            print(f"Creating project virtual environment: {VENV_DIR}")
            venv.EnvBuilder(with_pip=True).create(VENV_DIR)
        else:
            print(f"Using existing project virtual environment: {VENV_DIR}")

    if not REQUIREMENTS_FILE.is_file():
        print(f"Missing dependency file: {REQUIREMENTS_FILE}")
        return 1

    print("\nInstalling Python dependencies...")
    subprocess.run(
        [str(python_executable), "-m", "pip", "install", "--upgrade", "pip"],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [str(python_executable), "-m", "pip", "install", "-r", str(REQUIREMENTS_FILE)],
        cwd=ROOT,
        check=True,
    )

    if not ENV_FILE.exists():
        if not ENV_EXAMPLE.is_file():
            print(f"Missing environment template: {ENV_EXAMPLE}")
            return 1
        ENV_FILE.write_text(ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
        print("\nCreated .env from .env.example.")
    else:
        print("\nExisting .env found; it was not changed.")

    print("\nSetup complete.")
    print("Next:")
    print("  1. Edit .env and enter your PostgreSQL password/settings.")
    print("  2. Start PostgreSQL and make sure the existing astronomy_db database is available.")
    print("  3. Run: python project.py run")
    print("\nNo database schema, records, or reference files were changed.")
    return 0



def _find_pg_dump() -> str | None:
    """Find pg_dump from PATH or common Windows PostgreSQL install locations."""
    executable = shutil.which("pg_dump")
    if executable:
        return executable

    if os.name == "nt":
        install_root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL"
        candidates = list(install_root.glob("*/bin/pg_dump.exe"))
        if candidates:
            def version_key(path: Path):
                version = path.parent.parent.name
                return tuple(int(part) if part.isdigit() else 0 for part in version.split("."))
            return str(sorted(candidates, key=version_key, reverse=True)[0])

    return None


def _export_database() -> int:
    """Export a full PostgreSQL backup plus separate schema and data SQL files."""
    from dotenv import dotenv_values

    if not ENV_FILE.is_file():
        print("Missing .env configuration. Run: python project.py setup")
        return 1

    pg_dump = _find_pg_dump()
    if not pg_dump:
        print("Could not find pg_dump.")
        print("Install the PostgreSQL command-line tools or add PostgreSQL's bin folder to PATH.")
        return 1

    settings = dotenv_values(ENV_FILE)
    database = settings.get("POSTGRES_DB") or "astronomy_db"
    host = settings.get("POSTGRES_HOST") or "localhost"
    port = str(settings.get("POSTGRES_PORT") or "5432")
    username = settings.get("POSTGRES_USER") or "postgres"
    password = settings.get("POSTGRES_PASSWORD") or ""

    export_dir = ROOT / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = export_dir / f"{database}_{timestamp}.dump"
    schema_file = export_dir / "schema.sql"
    data_file = export_dir / "insertion.sql"

    connection_args = [
        "--host", host,
        "--port", port,
        "--username", username,
        "--dbname", database,
        "--no-owner",
        "--no-privileges",
    ]
    command_env = os.environ.copy()
    if password:
        command_env["PGPASSWORD"] = password

    exports = [
        ("Complete database backup", ["--format=custom", "--file", str(backup_file)]),
        ("Schema SQL", ["--schema-only", "--file", str(schema_file)]),
        ("Data insertion SQL", ["--data-only", "--file", str(data_file)]),
    ]

    print("\nExporting PostgreSQL database")
    print("==============================")
    print(f"Database: {database}")
    print(f"Server:   {host}:{port}")
    print(f"Output:   {export_dir}")

    try:
        for label, export_args in exports:
            print(f"\nCreating {label}...")
            subprocess.run(
                [pg_dump, *connection_args, *export_args],
                cwd=ROOT,
                env=command_env,
                check=True,
            )
    except subprocess.CalledProcessError as exc:
        print(f"\nExport failed with pg_dump exit code {exc.returncode}.")
        print("Check the PostgreSQL connection settings and database permissions.")
        return exc.returncode or 1
    except OSError as exc:
        print(f"\nCould not run pg_dump: {exc}")
        return 1

    print("\nDatabase exports completed:")
    print(f"  Full backup: {backup_file}")
    print(f"  Schema:      {schema_file}")
    print(f"  Data SQL:    {data_file}")
    print("\nThe source database was not modified.")
    print("Keep these exports private: they may contain account details and password hashes.")
    print("The SQL data export uses PostgreSQL COPY statements and can be restored with psql.")
    print("Uploaded image files are stored separately from PostgreSQL and are not included.")
    return 0


def _run_project() -> int:
    """Start the bundled PostgreSQL database and launch Streamlit."""
    compose_file = ROOT / "compose.yaml"
    backup_file = ROOT / "database" / "astronomy_db.dump"

    if not compose_file.is_file():
        print("Missing compose.yaml. Pull the latest project files.")
        return 1
    if not backup_file.is_file():
        print("The bundled database backup is missing:")
        print(f"  {backup_file}")
        print("Copy your exported full backup to database/astronomy_db.dump, then commit it.")
        return 1
    if not shutil.which("docker"):
        print("Docker Desktop is required but the Docker command was not found.")
        print("Install Docker Desktop, start it, and run this command again.")
        return 1

    try:
        subprocess.run(
            ["docker", "compose", "version"],
            cwd=ROOT,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        print("\nStarting the bundled PostgreSQL database...")
        subprocess.run(
            ["docker", "compose", "up", "-d", "--wait", "db"],
            cwd=ROOT,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"\nDocker could not start the database (exit code {exc.returncode}).")
        print("Check that Docker Desktop is running and review: docker compose logs db")
        return exc.returncode or 1

    python_executable = _venv_python()
    if not python_executable.exists():
        print("\nPreparing the Python environment...")
        result = _setup_project()
        if result != 0:
            return result
        python_executable = _venv_python()

    app_env = os.environ.copy()
    app_env.update({
        "POSTGRES_HOST": "localhost",
        "POSTGRES_PORT": "55432",
        "POSTGRES_DB": "astronomy_db",
        "POSTGRES_USER": "astro_app",
        "POSTGRES_PASSWORD": "school_project_local",
    })

    print("\nDatabase is ready.")
    print("Starting Astronomy Database in Streamlit...")
    print("Press Ctrl+C to stop the Streamlit server.")
    return subprocess.call(
        [str(python_executable), "-m", "streamlit", "run", str(ROOT / "project.py")],
        cwd=ROOT,
        env=app_env,
    )

def _handle_project_command() -> bool:
    """Handle setup/install/run commands before Streamlit app initialization."""
    commands = {"setup", "install", "export", "run"}
    if len(sys.argv) < 2 or sys.argv[1].lower() not in commands:
        if len(sys.argv) > 1 and sys.argv[1] in {"--help", "-h", "help"}:
            print("Astronomy Database master setup/run script")
            print("  python project.py setup   Create .venv, install packages, create .env")
            print("  python project.py install Alias for setup")
            print("  python project.py export  Export full backup, schema.sql, and insertion.sql")
            print("  python project.py run     Start bundled PostgreSQL and launch Streamlit")
            return True
        return False

    command = sys.argv[1].lower()
    try:
        exit_code = (
            _setup_project() if command in {"setup", "install"}
            else _export_database() if command == "export"
            else _run_project()
        )
    except subprocess.CalledProcessError as exc:
        print(f"\nA setup command failed with exit code {exc.returncode}.")
        exit_code = exc.returncode or 1
    raise SystemExit(exit_code)


if _handle_project_command():
    raise SystemExit(0)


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
