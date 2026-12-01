from pathlib import Path
import json
import os
import runpy
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
STATE_FILE = ROOT / ".local-postgres.json"
ENV_FILE = ROOT / ".env"
APP_FILE = ROOT / "streamlit_app.py"


def _running_inside_streamlit() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx(suppress_warning=True) is not None
    except Exception:
        return False


def _load_env_file() -> None:
    if not ENV_FILE.is_file():
        return

    try:
        from dotenv import dotenv_values
        values = dotenv_values(ENV_FILE)
    except Exception:
        return

    for key in (
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "ASTROMETRY_API_KEY",
    ):
        value = values.get(key)
        if value is not None and key not in os.environ:
            os.environ[key] = str(value)


def _configure_database() -> None:
    # A normal .env connection is sufficient. The separately installed
    # PostgreSQL service is an optional convenience created by setup.py.
    _load_env_file()

    if not STATE_FILE.is_file():
        return

    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if state.get("database_restored") is not True:
            return

        service_name = state["service_name"]
        port = int(state["port"])
        install_dir = Path(state["install_dir"])
        password = state["password"]

        service_status = subprocess.run(
            ["sc.exe", "query", service_name],
            capture_output=True,
            text=True,
        )
        if service_status.returncode != 0:
            return

        if "RUNNING" not in service_status.stdout:
            start = subprocess.run(
                ["sc.exe", "start", service_name],
                capture_output=True,
                text=True,
            )
            if start.returncode != 0 and "RUNNING" not in start.stdout:
                return

        pg_isready = install_dir / "bin" / "pg_isready.exe"
        if pg_isready.is_file():
            for _ in range(30):
                check = subprocess.run(
                    [
                        str(pg_isready),
                        "-h", "127.0.0.1",
                        "-p", str(port),
                        "-U", "postgres",
                        "-d", "astronomy_db",
                    ],
                    capture_output=True,
                    text=True,
                )
                if check.returncode == 0:
                    break
                time.sleep(1)
            else:
                return

        os.environ.update({
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": str(port),
            "POSTGRES_DB": "astronomy_db",
            "POSTGRES_USER": state.get("username") or "postgres",
            "POSTGRES_PASSWORD": password,
        })
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # If the optional local setup is incomplete, leave the .env settings
        # in place and allow the app to show its normal database connection UI.
        return


def _launch_streamlit() -> int:
    if not APP_FILE.is_file():
        print(f"Application file was not found: {APP_FILE}")
        return 1

    python_executable = VENV_DIR / "Scripts" / "python.exe"
    if not python_executable.is_file():
        python_executable = Path(sys.executable)

    print("Starting Astronomy Database in Streamlit...")
    print("Database setup is optional; configure an existing PostgreSQL database in .env.")
    print("Press Ctrl+C to stop Streamlit.")
    return subprocess.call(
        [
            str(python_executable),
            "-m",
            "streamlit",
            "run",
            str(ROOT / "project.py"),
        ],
        cwd=ROOT,
        env=os.environ.copy(),
    )


def main() -> int:
    _configure_database()

    if _running_inside_streamlit():
        # Support: streamlit run project.py
        runpy.run_path(str(APP_FILE), run_name="__main__")
        return 0

    # Support: py project.py
    return _launch_streamlit()


if __name__ == "__main__":
    raise SystemExit(main())
