from pathlib import Path
import json
import os
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
STATE_FILE = ROOT / ".local-postgres.json"
SERVICE_NAME = "AstronomyPostgreSQL18"


def main() -> int:
    if os.name != "nt":
        print("The project launcher currently supports Windows.")
        return 1

    if not STATE_FILE.is_file():
        print("Project setup has not been completed.")
        print("Run this first: py setup.py")
        return 1

    if not (VENV_DIR / "Scripts" / "python.exe").is_file():
        print("The project Python environment is missing.")
        print("Run this first: py setup.py")
        return 1

    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        service_name = state["service_name"]
        port = int(state["port"])
        password = state["password"]
        database_restored = state.get("database_restored") is True
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Could not read the local PostgreSQL setup information: {exc}")
        print("Run py setup.py again to repair the setup.")
        return 1

    if not database_restored:
        print("The astronomy database has not been restored yet.")
        print("Run this first: py setup.py")
        return 1

    service_status = subprocess.run(
        ["sc.exe", "query", service_name],
        capture_output=True,
        text=True,
    )
    if service_status.returncode != 0:
        print(f"Could not find the PostgreSQL Windows service: {service_name}")
        print("Run py setup.py again to repair the setup.")
        return 1

    if "RUNNING" not in service_status.stdout:
        print(f"Starting PostgreSQL service '{service_name}'...")
        start = subprocess.run(["sc.exe", "start", service_name], capture_output=True, text=True)
        if start.returncode != 0 and "RUNNING" not in start.stdout:
            print("Could not start PostgreSQL. Open Windows Services and start the AstronomyPostgreSQL18 service.")
            if start.stderr.strip():
                print(start.stderr.strip())
            if start.stdout.strip():
                print(start.stdout.strip())
            return 1

    pg_isready = Path(state["install_dir"]) / "bin" / "pg_isready.exe"
    if not pg_isready.is_file():
        print(f"PostgreSQL readiness tool was not found: {pg_isready}")
        return 1

    print("Waiting for PostgreSQL...")
    ready = False
    for _ in range(60):
        check = subprocess.run(
            [str(pg_isready), "-h", "127.0.0.1", "-p", str(port), "-U", "postgres", "-d", "astronomy_db"],
            capture_output=True,
            text=True,
        )
        if check.returncode == 0:
            ready = True
            break
        time.sleep(1)

    if not ready:
        print("PostgreSQL did not become ready. Check the Windows service and try again.")
        return 1

    app_env = os.environ.copy()
    app_env.update({
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": str(port),
        "POSTGRES_DB": "astronomy_db",
        "POSTGRES_USER": "postgres",
        "POSTGRES_PASSWORD": password,
    })

    python_executable = VENV_DIR / "Scripts" / "python.exe"
    print("\nStarting Astronomy Database in Streamlit...")
    print("Press Ctrl+C to stop Streamlit. PostgreSQL remains installed as a Windows service.")
    return subprocess.call(
        [str(python_executable), "-m", "streamlit", "run", str(ROOT / "streamlit_app.py")],
        cwd=ROOT,
        env=app_env,
    )


if __name__ == "__main__":
    raise SystemExit(main())
