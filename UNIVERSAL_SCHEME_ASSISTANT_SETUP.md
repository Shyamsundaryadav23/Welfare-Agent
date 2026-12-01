# RC6 Universal Scheme Assistant — minimal post-extraction setup

This ZIP contains the Query Intelligence implementation already integrated into the RC6 source tree. There is no separate patch installer to run.

## Before starting

- Use Python 3.12 (Python 3.11 is also supported by `requires-python >=3.11`).
- Use Node.js 22.22.2 or newer in the Node 22 line, as declared by `frontend/package.json`.
- Have PostgreSQL 16 running.
- The archive includes `.env.example`, not your private `.env` or database credentials.

## Reuse the current local database

1. Extract the archive.
2. If reusing the existing RC6 setup, copy `.env` from your previous working folder into the extracted project root. If this is a new setup, copy `.env.example` to `.env`, set the PostgreSQL password, and generate a fresh `SECRET_KEY`. Do not share or commit `.env`.
3. Do **not** run `local_bootstrap.py` or re-import/reseed data if you are reusing the existing `welfare` database.
4. Apply only pending migrations.

PowerShell (adjust the extracted path if you choose a different folder):

```powershell
$Project = "$env:USERPROFILE\Downloads\RC6_Universal_Scheme_Assistant\Agentic_Temporal_Welfare_RC6_Final_Demo_Release"
$OldProject = "$env:USERPROFILE\Downloads\Agentic_Temporal_Welfare_RC6_Final_Demo_Release\Agentic_Temporal_Welfare_RC6_Final_Demo_Release"
if (Test-Path "$OldProject\.env") {
    Copy-Item "$OldProject\.env" "$Project\.env" -Force
} elseif (-not (Test-Path "$Project\.env")) {
    Copy-Item "$Project\.env.example" "$Project\.env"
    Write-Host "Edit $Project\.env and set DATABASE_URL plus a fresh SECRET_KEY before starting."
}

Set-Location "$Project\backend"
uv venv --python 3.12
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[test]"
alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

Open a second PowerShell terminal:

```powershell
Set-Location "$Project\frontend"
npm ci
npm run dev
```

Open `http://localhost:5173`. Backend API docs: `http://localhost:8000/docs`.

If `uv` is not installed, install it first or use the Python `venv` and `pip` commands in `LOCAL_SETUP_VSCODE.md`.

## Fresh database instead

If you are not reusing the existing database, follow `LOCAL_SETUP_VSCODE.md` end-to-end to create a fresh PostgreSQL database, configure a new `.env`, run the documented bootstrap/import steps, and then start the services. Never run bootstrap/reseed commands on a database containing citizen data unless you have confirmed their effects and made a backup.

## Final offline checks

From the repository root with backend dependencies installed:

```powershell
python scripts/run_sprint_checks.py
```

The sprint script is read-only by default: it validates the existing processed catalogue, runs offline tests and the 200-prompt routing benchmark, and does not access the application PostgreSQL database or reseed candidate data. Do not add `--prepare-selected-cohort` when reusing a working project; that optional flag rewrites local selected-cohort metadata and candidate pilot CSVs. The full database-backed test suite must use a separate disposable `TEST_DATABASE_URL`; it can truncate tables in that test database. Do not point it at `welfare`.

## Demonstration material

- `docs/QUERY_INTELLIGENCE_ARCHITECTURE.md` — routing, capabilities and safety boundaries.
- `data/demo/SCHEME_ASSISTANT_TEACHER_DEMO_GUIDE.md` — suggested walkthrough with additional schemes.
- `data/demo/scheme_assistant_demo_queries.json` — 200 query prompts (four per selected scheme), not an answer key.
- `evaluation/reports/scheme_cohort_coverage_audit.json` — selected-cohort coverage audit.

The selected 50-scheme cohort contains catalogue information and aliases, not 50 approved eligibility-rule sets. Candidate catalogue responses are disclosed as unreviewed research leads. Some catalogue records lack a documents field. The known PMSBY disability-table retrieval gap remains documented; the assistant abstains rather than inventing missing benefit rows.


## Verify all 50 selected schemes

From the backend directory, run `python scripts/scheme_assistant_coverage_smoke.py`. This resolves all 200 demonstration prompts against the selected 50 scheme catalogue, validates the intent route and confirms every requested facet is represented in the bounded query plan. It is read-only: it does not access PostgreSQL, invoke Ollama, change source review or modify eligibility rules. It validates routing/planning, not factual response accuracy.


## Live evaluation across the selected 50 schemes

The offline 200-prompt smoke validates scheme resolution and query planning. To test the actual database-backed scheme-information flow and optional local Ollama answer generation, run from `backend/`:

```powershell
python scripts/scheme_assistant_live_eval.py --one-per-scheme
```

This runs one live question per selected scheme and writes JSON/CSV under `backend/reports/scheme_assistant_live_eval/`. After inspecting the first report, the full 200-query bank can be run with `python scripts/scheme_assistant_live_eval.py`; this may call Ollama up to 200 times. The evaluator is read-only and does not persist chat messages or modify citizen profiles, rules, or review states. Use `--no-llm` to test retrieval/extractive behavior only.
