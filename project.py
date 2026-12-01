from pathlib import Path
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import venv
from datetime import datetime


ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
REQUIREMENTS_FILE = ROOT / "requirements.txt"
ENV_EXAMPLE = ROOT / ".env.example"
ENV_FILE = ROOT / ".env"
DATABASE_DIR = ROOT / "database"
BACKUP_FILE = DATABASE_DIR / "astronomy_db.dump"
LOCAL_DATABASE_STATE = ROOT / ".local-postgres.json"
POSTGRES_MAJOR = "18"
POSTGRES_SERVICE = "AstronomyPostgreSQL18"
POSTGRES_SUPERUSER = "postgres"


def _venv_python() -> Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def _setup_project() -> int:
    print("\nAstronomy Database — Python setup")
    print("=================================")
    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is required.")
        print(f"Detected: {sys.version.split()[0]}")
        return 1

    if sys.prefix != sys.base_prefix and Path(sys.prefix).resolve() == VENV_DIR.resolve():
        python_executable = Path(sys.executable)
        print(f"Using project virtual environment: {python_executable}")
    else:
        python_executable = _venv_python()
        if not python_executable.exists():
            print(f"Creating project virtual environment: {VENV_DIR}")
            venv.EnvBuilder(with_pip=True).create(VENV_DIR)

    if not REQUIREMENTS_FILE.is_file():
        print(f"Missing dependency file: {REQUIREMENTS_FILE}")
        return 1

    print("\nInstalling Python dependencies...")
    subprocess.run([str(python_executable), "-m", "pip", "install", "--upgrade", "pip"], cwd=ROOT, check=True)
    subprocess.run([str(python_executable), "-m", "pip", "install", "-r", str(REQUIREMENTS_FILE)], cwd=ROOT, check=True)

    if not ENV_FILE.exists():
        if not ENV_EXAMPLE.is_file():
            print(f"Missing environment template: {ENV_EXAMPLE}")
            return 1
        ENV_FILE.write_text(ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
        print("Created .env from .env.example.")
    else:
        print("Existing .env found; it was not changed.")

    print("\nPython setup complete.")
    return 0


def _find_pg_tool(name: str, install_dir: Path | None = None) -> str | None:
    executable_name = f"{name}.exe" if os.name == "nt" else name
    if install_dir:
        candidate = install_dir / "bin" / executable_name
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL"
        candidates = list(root.glob(f"*/bin/{executable_name}"))
        if candidates:
            return str(sorted(candidates, reverse=True)[0])
    return None


def _export_database() -> int:
    from dotenv import dotenv_values

    if not ENV_FILE.is_file():
        print("Missing .env configuration. Run: py project.py setup")
        return 1
    pg_dump = _find_pg_tool("pg_dump")
    if not pg_dump:
        print("Could not find pg_dump. Install PostgreSQL command-line tools first.")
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
    connection_args = ["--host", host, "--port", port, "--username", username, "--dbname", database, "--no-owner", "--no-privileges"]
    command_env = os.environ.copy()
    if password:
        command_env["PGPASSWORD"] = password

    exports = [
        ("Complete database backup", ["--format=custom", "--file", str(backup_file)]),
        ("Schema SQL", ["--schema-only", "--file", str(schema_file)]),
        ("Data insertion SQL", ["--data-only", "--file", str(data_file)]),
    ]
    print(f"\nExporting {database} from {host}:{port}...")
    try:
        for label, args in exports:
            print(f"Creating {label}...")
            subprocess.run([pg_dump, *connection_args, *args], cwd=ROOT, env=command_env, check=True)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"Database export failed: {exc}")
        return 1

    print("\nDatabase exports completed:")
    print(f"  Full backup: {backup_file}")
    print(f"  Schema:      {schema_file}")
    print(f"  Data SQL:    {data_file}")
    print("The source database was not modified.")
    print("Keep these exports private: they may contain account details and password hashes.")
    print("Uploaded image files are stored separately from PostgreSQL.")
    return 0


def _is_windows_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _free_local_port(start: int = 55432) -> int:
    for port in range(start, start + 100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("Could not find an available local PostgreSQL port.")


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _run_installer_elevated(installer: Path, arguments: list[str]) -> int:
    # Start-Process joins ArgumentList values into one command line, so quote
    # the complete Windows argument string before passing it to PowerShell.
    argument_line = subprocess.list2cmdline(arguments)
    command = (
        f"$p = Start-Process -FilePath {_powershell_quote(str(installer))} "
        f"-ArgumentList {_powershell_quote(argument_line)} -Verb RunAs -Wait -PassThru; "
        "exit $p.ExitCode"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        cwd=ROOT,
    )
    return result.returncode


def _install_native_postgres() -> dict | None:
    if os.name != "nt":
        print("The automatic native PostgreSQL installer is currently configured for Windows.")
        print("Install PostgreSQL 18 manually, then configure the connection in .env.")
        return None

    if LOCAL_DATABASE_STATE.is_file():
        try:
            state = json.loads(LOCAL_DATABASE_STATE.read_text(encoding="utf-8"))
            service_check = subprocess.run(
                ["sc.exe", "query", state["service_name"]],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if service_check.returncode == 0:
                return state
        except (OSError, ValueError, KeyError, TypeError):
            pass

    port = _free_local_port()
    password = secrets.token_urlsafe(24)
    install_root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "AstronomyPostgreSQL" / POSTGRES_MAJOR
    data_root = Path(os.environ.get("ProgramData", "C:/ProgramData")) / "AstronomyPostgreSQL" / "data"
    service_name = POSTGRES_SERVICE

    winget = shutil.which("winget")
    if not winget:
        print("Windows Package Manager (winget) is required to download the official PostgreSQL installer.")
        print("Install or update 'App Installer' from Microsoft, then run this command again.")
        return None

    download_dir = Path(tempfile.gettempdir()) / "astronomy-postgresql-installer"
    download_dir.mkdir(parents=True, exist_ok=True)
    print("\nDownloading the official PostgreSQL 18 Windows installer with winget...")
    try:
        subprocess.run(
            [
                winget, "download", "--id", f"PostgreSQL.PostgreSQL.{POSTGRES_MAJOR}",
                "--exact", "--download-directory", str(download_dir),
                "--accept-source-agreements", "--accept-package-agreements",
            ],
            cwd=ROOT,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"PostgreSQL installer download failed (exit code {exc.returncode}).")
        return None

    installers = [p for p in download_dir.rglob("*.exe") if p.is_file()]
    if not installers:
        print(f"winget did not leave a Windows installer in {download_dir}.")
        return None
    installer = max(installers, key=lambda p: p.stat().st_mtime)

    installer_args = [
        "--mode", "unattended",
        "--unattendedmodeui", "none",
        "--prefix", str(install_root),
        "--datadir", str(data_root),
        "--serverport", str(port),
        "--servicename", service_name,
        "--serviceaccount", "astro_pg_service",
        "--servicepassword", password,
        "--superaccount", POSTGRES_SUPERUSER,
        "--superpassword", password,
        "--enable-components", "server,commandlinetools",
        "--disable-components", "pgAdmin,stackbuilder",
    ]

    print("\nInstalling a separate native PostgreSQL service.")
    print("Windows may ask you to approve administrator access.")
    try:
        exit_code = _run_installer_elevated(installer, installer_args)
    except OSError as exc:
        print(f"Could not launch the PostgreSQL installer: {exc}")
        return None
    if exit_code != 0:
        print(f"PostgreSQL installation failed (exit code {exit_code}).")
        return None

    state = {
        "service_name": service_name,
        "port": port,
        "username": POSTGRES_SUPERUSER,
        "password": password,
        "install_dir": str(install_root),
        "data_dir": str(data_root),
        "database_restored": False,
    }
    LOCAL_DATABASE_STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"Installed separate PostgreSQL service '{service_name}' on localhost:{port}.")
    return state


def _wait_for_postgres(pg_isready: str, port: int, timeout: int = 90) -> bool:
    import time
    import subprocess

    for _ in range(timeout):
        result = subprocess.run(
            [pg_isready, "-h", "127.0.0.1", "-p", str(port), "-U", POSTGRES_SUPERUSER, "-d", "postgres"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode == 0:
            return True
        time.sleep(1)
    return False


def _prepare_bundled_database(state: dict) -> bool:
    install_dir = Path(state["install_dir"])
    port = int(state["port"])
    password = state["password"]
    pg_restore = _find_pg_tool("pg_restore", install_dir)
    psql = _find_pg_tool("psql", install_dir)
    createdb = _find_pg_tool("createdb", install_dir)
    dropdb = _find_pg_tool("dropdb", install_dir)
    pg_isready = _find_pg_tool("pg_isready", install_dir)

    if not all((pg_restore, psql, createdb, dropdb, pg_isready)):
        print("The PostgreSQL command-line tools are missing from the installation.")
        return False

    service_status = subprocess.run(
        ["sc.exe", "query", state["service_name"]],
        capture_output=True,
        text=True,
    )
    if service_status.returncode != 0:
        print(f"Could not find Windows service {state['service_name']}.")
        return False
    if "RUNNING" not in service_status.stdout:
        subprocess.run(["sc.exe", "start", state["service_name"]], check=False)

    print("\nWaiting for the native PostgreSQL service...")
    if not _wait_for_postgres(pg_isready, port):
        print("PostgreSQL did not become ready. Check Windows Services and the PostgreSQL installer logs.")
        return False

    command_env = os.environ.copy()
    command_env["PGPASSWORD"] = password
    exists = subprocess.run(
        [psql, "-h", "127.0.0.1", "-p", str(port), "-U", POSTGRES_SUPERUSER,
         "-d", "postgres", "-tAc", "SELECT 1 FROM pg_database WHERE datname = 'astronomy_db'"],
        env=command_env,
        capture_output=True,
        text=True,
    )
    if exists.returncode != 0:
        print("Could not inspect the bundled PostgreSQL instance:")
        print(exists.stderr.strip())
        return False

    if exists.stdout.strip() == "1" and state.get("database_restored") is True:
        print("The separate astronomy_db database already exists; preserving it without restoring over it.")
        return True

    if exists.stdout.strip() == "1":
        print("Removing an incomplete first-run database before retrying its restore...")
        try:
            subprocess.run(
                [dropdb, "-h", "127.0.0.1", "-p", str(port), "-U", POSTGRES_SUPERUSER, "astronomy_db"],
                env=command_env,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            print(f"Could not remove the incomplete project database (exit code {exc.returncode}).")
            return False

    if not BACKUP_FILE.is_file() or BACKUP_FILE.stat().st_size == 0:
        print(f"Missing or empty database backup: {BACKUP_FILE}")
        return False

    print("\nCreating the separate astronomy_db database...")
    try:
        subprocess.run(
            [createdb, "-h", "127.0.0.1", "-p", str(port), "-U", POSTGRES_SUPERUSER,
             "-O", POSTGRES_SUPERUSER, "astronomy_db"],
            env=command_env,
            check=True,
        )
        print("Restoring the repository's complete PostgreSQL backup...")
        subprocess.run(
            [pg_restore, "--no-owner", "--no-privileges", "--exit-on-error",
             "-h", "127.0.0.1", "-p", str(port), "-U", POSTGRES_SUPERUSER,
             "-d", "astronomy_db", str(BACKUP_FILE)],
            env=command_env,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"Database creation or restore failed (exit code {exc.returncode}).")
        print("The original PostgreSQL installation and database were not used.")
        subprocess.run(
            [dropdb, "-h", "127.0.0.1", "-p", str(port), "-U", POSTGRES_SUPERUSER, "astronomy_db"],
            env=command_env,
            check=False,
        )
        return False

    state["database_restored"] = True
    LOCAL_DATABASE_STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print("Database restore completed.")
    return True


def _run_project() -> int:
    if os.name != "nt":
        print("The one-command native installer currently supports Windows.")
        return 1
    if not BACKUP_FILE.is_file() or BACKUP_FILE.stat().st_size == 0:
        print(f"The bundled database backup is missing or empty: {BACKUP_FILE}")
        print("Pull the latest repository changes before running the project.")
        return 1

    setup_result = _setup_project()
    if setup_result != 0:
        return setup_result

    state = _install_native_postgres()
    if state is None:
        return 1
    if not _prepare_bundled_database(state):
        return 1

    app_env = os.environ.copy()
    app_env.update({
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": str(state["port"]),
        "POSTGRES_DB": "astronomy_db",
        "POSTGRES_USER": POSTGRES_SUPERUSER,
        "POSTGRES_PASSWORD": state["password"],
    })

    python_executable = _venv_python()
    print("\nNative PostgreSQL is ready.")
    print("Starting Astronomy Database in Streamlit...")
    print("Press Ctrl+C to stop Streamlit. PostgreSQL remains installed as a Windows service.")
    return subprocess.call(
        [str(python_executable), "-m", "streamlit", "run", str(ROOT / "project.py")],
        cwd=ROOT,
        env=app_env,
    )


def _handle_project_command() -> bool:
    commands = {"setup", "install", "export", "run"}
    if len(sys.argv) < 2 or sys.argv[1].lower() not in commands:
        if len(sys.argv) > 1 and sys.argv[1] in {"--help", "-h", "help"}:
            print("Astronomy Database master setup/run script")
            print("  py project.py setup   Create .venv, install Python dependencies, prepare .env")
            print("  py project.py install Alias for setup")
            print("  py project.py export  Export full backup, schema.sql, and insertion.sql")
            print("  py project.py run     Install/start native PostgreSQL, restore backup, launch Streamlit")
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
