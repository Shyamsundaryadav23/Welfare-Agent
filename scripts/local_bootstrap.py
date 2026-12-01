#!/usr/bin/env python3
"""Prepare a native local PostgreSQL database for the project (no Docker).

Run from the repository root with the backend virtualenv activated:
    python scripts/local_bootstrap.py

The script applies migrations, rebuilds the catalogue/cohort, validates and imports
candidate data, then optionally creates a local admin and synthetic demo fixtures.
It never approves a scheme, source, or eligibility rule.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def load_cli_password_values() -> None:
    """Expose only the CLI password settings from root .env to child processes.

    Pydantic reads .env into Settings but does not place arbitrary values such as
    ADMIN_PASSWORD/DEMO_PASSWORD into os.environ. The CLI's password helper
    intentionally reads os.environ, so bridge just these two local-only values.
    """
    env_path = ROOT / ".env"
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key in {"ADMIN_PASSWORD", "DEMO_PASSWORD"} and value and key not in os.environ:
            os.environ[key] = value


def run(label: str, args: list[str], *, cwd: Path, interactive: bool = False) -> None:
    print(f"\n[{label}]", flush=True)
    print("$ " + " ".join(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True, stdin=None if interactive else subprocess.DEVNULL)


def main() -> int:
    required = [ROOT / "backend/pyproject.toml", ROOT / "data/raw/myscheme_catalogue_raw.csv",
                ROOT / "data/raw/selected_50_schemes.csv"]
    missing = [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
    if missing:
        print("Run this script from the extracted project root. Missing: " + ", ".join(missing), file=sys.stderr)
        return 2
    if not (ROOT / ".env").is_file():
        print("Missing root .env file. In PowerShell run: Copy-Item .env.example .env", file=sys.stderr)
        return 2
    if sys.version_info < (3, 11):
        print("Python 3.11 or newer is required.", file=sys.stderr)
        return 2

    # Load settings and test the native PostgreSQL connection before migrations.
    load_cli_password_values()
    sys.path.insert(0, str(BACKEND))
    try:
        from app.core.config import get_settings
        settings = get_settings()
    except Exception as exc:
        print("\nCould not load project settings from the root .env file.", file=sys.stderr)
        print("Check SECRET_KEY (at least 32 characters) and the other environment values.", file=sys.stderr)
        print(f"Technical detail: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(settings.database_url, pool_pre_ping=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        engine.dispose()
    except Exception as exc:
        print("\nCould not connect to the local PostgreSQL database.", file=sys.stderr)
        print("Check that the PostgreSQL Windows service is running, that database 'welfare' exists,", file=sys.stderr)
        print("and that DATABASE_URL in .env uses the correct username, password and port (normally 5432).", file=sys.stderr)
        print(f"Technical detail: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Docker is not required for this local setup.", file=sys.stderr)
        return 2

    py = sys.executable
    try:
        run("1/5 Apply database migrations", [py, "-m", "alembic", "upgrade", "head"], cwd=BACKEND)
        run("2/5 Prepare selected 50 cohort and candidate pilot rules",
            [py, str(ROOT / "scripts/prepare_selected_cohort.py")], cwd=ROOT)
        run("3/5 Validate candidate dataset", [py, "-m", "app.cli", "validate-data"], cwd=BACKEND)
        run("4/5 Import catalogue and cohort", [py, "-m", "app.cli", "import-data"], cwd=BACKEND)

        create_admin = input("\nCreate an administrator account now? [Y/n]: ").strip().lower() not in {"n", "no"}
        if create_admin:
            email = input("Administrator email [admin@example.com]: ").strip() or "admin@example.com"
            run("5/5 Create administrator", [py, "-m", "app.cli", "create-admin", "--email", email],
                cwd=BACKEND, interactive=True)
        else:
            print("Skipped admin creation. You can later run: python -m app.cli create-admin --email you@example.com")

        # Demo mode is opt-in in .env. The CLI prompts for a demo password if it is not exported.
        demo_enabled = settings.demo_mode
        if demo_enabled:
            seed_demo = input("Seed clearly labelled synthetic demo users/schemes? [Y/n]: ").strip().lower() not in {"n", "no"}
            if seed_demo:
                run("Seed synthetic demo fixtures", [py, "-m", "app.cli", "seed-demo"], cwd=BACKEND, interactive=True)
                print("\nSynthetic citizen login: demo.citizen2@example.com")
                print("Use the DEMO_PASSWORD value / prompted password configured for this local demo.")
        else:
            print("DEMO_MODE is false. Synthetic fixtures were not seeded.")

    except subprocess.CalledProcessError as exc:
        print(f"\nLocal setup stopped: command failed with exit code {exc.returncode}.", file=sys.stderr)
        print("Copy the complete error output when asking for help; do not delete the database.", file=sys.stderr)
        return exc.returncode or 1

    print("\nLOCAL DATA SETUP COMPLETE")
    print("Backend: cd backend; python -m uvicorn app.main:app --reload --port 8000")
    print("Frontend: cd frontend; npm ci (first time); npm run dev")
    print("Frontend URL: http://localhost:5173")
    print("API docs:     http://localhost:8000/docs")
    print("Health:       http://localhost:8000/api/health")
    print("No Docker commands were used.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
