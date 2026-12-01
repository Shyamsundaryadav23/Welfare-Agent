#!/usr/bin/env python3
"""Build and initialise a local Docker test deployment.

Run from the repository root after editing .env:
    python scripts/docker_bootstrap.py

Uses only the Python standard library. It starts PostgreSQL + API + web,
rebuilds the catalogue/cohort in the API container, validates/imports it, and
optionally creates a human admin and seeds labelled synthetic demo fixtures.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
HEALTH_URL = os.environ.get("WELFARE_HEALTH_URL", "http://localhost:8080/api/health")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def run(args: list[str], *, interactive: bool = False) -> None:
    print("\n$ " + " ".join(args), flush=True)
    kwargs = {"cwd": ROOT, "check": True}
    if not interactive:
        kwargs["stdin"] = subprocess.DEVNULL
    subprocess.run(args, **kwargs)


def wait_for_api(timeout_seconds: int = 240) -> None:
    print(f"\nWaiting for API/database readiness at {HEALTH_URL}", flush=True)
    deadline = time.monotonic() + timeout_seconds
    last_error = "not reachable yet"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=4) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if response.status == 200 and payload.get("status") == "ok" and payload.get("database") == "ok":
                    print("API and PostgreSQL are healthy.", flush=True)
                    return
                last_error = f"unexpected health payload: {payload}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_error = str(exc)
        time.sleep(3)
    raise TimeoutError(
        f"API/database did not become healthy within {timeout_seconds}s. Last check: {last_error}. "
        "Inspect `docker compose ps` and `docker compose logs api db web`."
    )


def main() -> int:
    if not (ROOT / "docker-compose.yml").is_file():
        print("Run this script from inside the extracted project folder.", file=sys.stderr)
        return 2
    if not ENV_FILE.exists():
        print("Missing .env. Copy .env.example to .env, edit it, and rerun:")
        print("  PowerShell: Copy-Item .env.example .env")
        print("  macOS/Linux: cp .env.example .env")
        return 2

    check = subprocess.run(["docker", "compose", "version"], cwd=ROOT, capture_output=True, text=True)
    if check.returncode != 0:
        print("Docker Compose v2 is not available. Install/start Docker Desktop, then retry.", file=sys.stderr)
        return 2

    env = read_env(ENV_FILE)
    if env.get("POSTGRES_PASSWORD", "") in {"", "CHANGE_ME"}:
        print("Edit .env first: POSTGRES_PASSWORD must not be blank or CHANGE_ME.", file=sys.stderr)
        return 2
    if len(env.get("SECRET_KEY", "")) < 32 or env.get("SECRET_KEY") == "CHANGE_ME":
        print("Edit .env first: SECRET_KEY must be a random value of at least 32 characters.", file=sys.stderr)
        print('Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"')
        return 2
    if env.get("LLM_PROVIDER", "disabled").lower() not in {"disabled", "ollama", "openai_compatible"}:
        print("LLM_PROVIDER must be disabled, ollama, or openai_compatible.", file=sys.stderr)
        return 2

    run(["docker", "compose", "up", "--build", "-d"])
    wait_for_api()

    # These commands now work inside the image because backend/Dockerfile copies
    # both data/ and scripts/ and the CLI detects /app as the project root.
    run(["docker", "compose", "exec", "-T", "api", "python", "-m", "app.cli", "build-data"])
    run(["docker", "compose", "exec", "-T", "api", "python", "/app/scripts/prepare_selected_cohort.py"])
    run(["docker", "compose", "exec", "-T", "api", "python", "-m", "app.cli", "validate-data"])
    run(["docker", "compose", "exec", "-T", "api", "python", "-m", "app.cli", "import-data"])

    print("\nCatalogue and selected-50 cohort imported successfully.")
    if input("Create a separate administrator account now? [Y/n]: ").strip().lower() not in {"n", "no"}:
        email = input("Administrator email [admin@example.com]: ").strip() or "admin@example.com"
        run(["docker", "compose", "exec", "api", "python", "-m", "app.cli", "create-admin", "--email", email], interactive=True)

    demo_mode = env.get("DEMO_MODE", "false").lower() in {"1", "true", "yes", "on"}
    if demo_mode:
        if input("Seed the clearly labelled synthetic demo schemes/users? [Y/n]: ").strip().lower() not in {"n", "no"}:
            run(["docker", "compose", "exec", "api", "python", "-m", "app.cli", "seed-demo"], interactive=True)
            print("\nSynthetic demo login: demo.citizen2@example.com")
            print("Password: the DEMO_PASSWORD value configured in .env")
    else:
        print("\nDEMO_MODE is false. Synthetic demo fixtures were not seeded.")
        print("For the guided synthetic transition test, set DEMO_MODE=true and DEMO_PASSWORD in .env, then rerun.")

    print("\nSetup complete.")
    print("Frontend:  http://localhost:8080")
    print("API docs:  http://localhost:8080/docs (development mode only)")
    print("Health:    http://localhost:8080/api/health")
    print("Stop:      docker compose down")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"\nSetup stopped: command failed with exit code {exc.returncode}.", file=sys.stderr)
        print("Inspect the exact error above, then run `docker compose logs --tail=150 api db web`.", file=sys.stderr)
        raise SystemExit(exc.returncode or 1)
    except TimeoutError as exc:
        print(f"\n{exc}", file=sys.stderr)
        raise SystemExit(1)
