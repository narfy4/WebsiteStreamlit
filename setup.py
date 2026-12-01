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
        print("Missing .env configuration. Run: py setup.py")
        return 1
    local_state = None
    if LOCAL_DATABASE_STATE.is_file():
        try:
            local_state = json.loads(LOCAL_DATABASE_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print("Could not read .local-postgres.json. Run py setup.py to repair the local database setup.")
            return 1

    if local_state:
        install_dir = Path(local_state["install_dir"])
        pg_dump = _find_pg_tool("pg_dump", install_dir)
        database = "astronomy_db"
        host = "127.0.0.1"
        port = str(local_state["port"])
        username = local_state.get("username") or "postgres"
        password = local_state["password"]
    else:
        pg_dump = _find_pg_tool("pg_dump")
        settings = dotenv_values(ENV_FILE)
        database = settings.get("POSTGRES_DB") or "astronomy_db"
        host = settings.get("POSTGRES_HOST") or "localhost"
        port = str(settings.get("POSTGRES_PORT") or "5432")
        username = settings.get("POSTGRES_USER") or "postgres"
        password = settings.get("POSTGRES_PASSWORD") or ""

    if not pg_dump:
        print("Could not find pg_dump. Install PostgreSQL command-line tools first.")
        return 1

    export_dir = ROOT / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = export_dir / f"{database}_{timestamp}.dump"
    schema_file = ROOT / "schema.sql"
    data_file = ROOT / "insertion.sql"
    connection_args = ["--host", host, "--port", port, "--username", username, "--dbname", database, "--no-owner", "--no-privileges"]
    command_env = os.environ.copy()
    if password:
        command_env["PGPASSWORD"] = password

    exports = [
        ("Complete database backup", ["--format=custom", "--file", str(backup_file)]),
        ("Schema SQL", ["--schema-only", "--file", str(schema_file)]),
        ("Data insertion SQL", ["--data-only", '--exclude-table-data=public."Users"', "--file", str(data_file)]),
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
    print("  Both SQL files are saved beside project.py.")
    print("The source database was not modified.")
    print('The Users table structure is included, but its account rows are excluded from insertion.sql.')
    print("Keep the full database backup private: it may contain account details and password hashes.")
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


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1].lower() in {"--export", "export"}:
        return _export_database()
    if len(sys.argv) > 1 and sys.argv[1].lower() in {"--help", "-h", "help"}:
        print("Astronomy Database setup")
        print("  py setup.py          Install dependencies and native PostgreSQL; restore bundled database")
        print("  py setup.py --export Export a configured PostgreSQL database")
        return 0
    if os.name != "nt":
        print("The automated native PostgreSQL setup currently supports Windows.")
        return 1
    if not BACKUP_FILE.is_file() or BACKUP_FILE.stat().st_size == 0:
        print(f"The bundled database backup is missing or empty: {BACKUP_FILE}")
        return 1

    setup_result = _setup_project()
    if setup_result != 0:
        return setup_result

    state = _install_native_postgres()
    if state is None:
        return 1
    if not _prepare_bundled_database(state):
        return 1

    print("\nSetup completed successfully.")
    print("Use 'py project.py' whenever you want to launch the application.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"\nA setup command failed with exit code {exc.returncode}.")
        raise SystemExit(exc.returncode or 1)
