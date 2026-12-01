# Local Setup in VS Code (Windows) — No Docker

This is the recommended first-run path for the project. It runs the React frontend and FastAPI backend directly from VS Code and uses a native local PostgreSQL installation. **Docker is not needed for this workflow**; keep Docker Compose for a later deployment step.

> The app needs PostgreSQL because its schema and migrations use PostgreSQL JSONB, partial indexes and PostgreSQL-specific constraints. SQLite is not a supported drop-in database for this repository. The optional `pgvector` extension is not required: retrieval has an in-Python fallback.

## 1. Install the prerequisites once

Install these on Windows:

1. **Python 3.11** (recommended for the backend; make sure the Python Launcher `py` is installed).
2. **Node.js 22.22.2 or newer in the Node 22 line**, with npm. Open a new terminal after installation.
3. **PostgreSQL 16** using the Windows installer. Install the Database Server and Command Line Tools. pgAdmin is optional but helpful.
4. **Visual Studio Code** with the recommended Python and Pylance extensions (VS Code may offer to install them when the project opens).

You do not need Docker Desktop, Ollama, an API key or a cloud account for the first run. LLM features are optional and will stay disabled initially.

Verify versions in a fresh VS Code PowerShell terminal:

```powershell
py -3.11 --version
node --version
npm --version
psql --version
```

If `psql` is not recognised, use SQL Shell (psql) from the PostgreSQL Start Menu folder, or add `C:\Program Files\PostgreSQL\16\bin` to PATH and reopen VS Code.

## 2. Create a local PostgreSQL database

Make sure the Windows service **postgresql-x64-16** is running. You can check it in Windows Services (`services.msc`) or through pgAdmin. In PowerShell, `Get-Service *postgres*` lists the service; if it is stopped, open PowerShell as Administrator and run `Start-Service postgresql-x64-16`.

Open SQL Shell (psql) and connect to the default `postgres` database as the `postgres` administrator. Then execute these statements (choose your own URL-safe password, using letters, numbers and underscores only for the simplest connection-string setup):

```sql
CREATE ROLE welfare WITH LOGIN PASSWORD 'CHANGE_THIS_LOCAL_PASSWORD';
CREATE DATABASE welfare OWNER welfare;
```

If the role or database already exists, do not run the corresponding `CREATE` statement again. In that case, use `ALTER ROLE welfare WITH PASSWORD 'YOUR_LOCAL_PASSWORD';` if you need to reset its password, and confirm that the `welfare` database is owned by that role.

Exit SQL Shell with `\\q`.

**Do not use the `postgres` superuser as the application's database account.** The app should connect as the dedicated `welfare` role.

## 3. Open the project in VS Code

1. Extract the project ZIP to a normal writable folder, for example `C:\Projects\Agentic_Temporal_Welfare`.
2. In VS Code choose **File → Open Folder** and select the extracted `Agentic_Temporal_Welfare_Friend_Test_RC1` folder.
3. Open **Terminal → New Terminal**. Confirm that the terminal is at the project root (the folder containing `backend`, `frontend`, `data`, and `scripts`).

## 4. Create `.env`

In the root of the project, run:

```powershell
Copy-Item .env.example .env
```

Open `.env` and edit these values:

```dotenv
DATABASE_URL=postgresql+psycopg://welfare:YOUR_LOCAL_PASSWORD@localhost:5432/welfare
SECRET_KEY=PASTE_A_RANDOM_SECRET_HERE
ENVIRONMENT=development
CORS_ORIGINS=http://localhost:5173
DEMO_MODE=true
DEMO_PASSWORD=LocalDemoPassword_2026
LLM_PROVIDER=disabled
EMBEDDING_BACKEND=hashing
```

Generate `SECRET_KEY` with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Replace `YOUR_LOCAL_PASSWORD` with the password used when creating the PostgreSQL `welfare` role. If your password contains characters such as `@`, `:`, `/`, `?` or `#`, URL-encode them in the connection URL; easiest for a local prototype is to use a URL-safe password.

`DEMO_MODE=true` enables a clearly marked synthetic demo. It does not make real schemes verified. You can use a different demo password, but keep it at least 12 characters long. Keep `LLM_PROVIDER=disabled` for the first launch so the app runs without Ollama or an API key.

The real `.env` is ignored by Git. Never send it to anyone or include it in a bug report.

## 5. Create the Python environment and install backend packages

In the first VS Code terminal, at the project root:

```powershell
cd backend
uv venv --python 3.11
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[test]"
```

If `uv` is not installed, use the standard-library/pip alternative instead:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
```

If PowerShell blocks virtual-environment activation, run this once in that terminal and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

The prompt should now show `(.venv)`. Keep this terminal open. The `.venv` is local to `backend`.

Use only one environment manager for this `.venv`; do not create it once with `uv` and then recreate it with `pip`.

## 6. Initialise the local database and import the scheme catalogue

With the backend virtual environment activated, return to the project root:

```powershell
cd ..
python scripts/local_bootstrap.py
```

The bootstrap script will:

1. Check the local PostgreSQL connection.
2. Apply Alembic migrations.
3. Rebuild and validate the selected-50 cohort and candidate pilot records.
4. Import the 3,397 catalogue candidates into PostgreSQL.
5. Ask whether to create an administrator account.
6. Ask whether to seed clearly labelled synthetic demo users/schemes (when `DEMO_MODE=true`).

Choose **Y** for administrator creation. Choose **Y** for synthetic demo fixtures so you can test a complete transition without pretending that an unapproved real scheme is verified.

If the script stops, copy the entire terminal output. Do not delete your database or run destructive reset commands.

## 7. Start the backend API (Terminal 1)

In the same terminal, with `(.venv)` active:

```powershell
cd backend
python -m uvicorn app.main:app --reload --port 8000
```

Wait for the message indicating application startup is complete.

Open these URLs in your browser:

- API health: http://localhost:8000/health
- Database readiness: http://localhost:8000/api/health
- Interactive API docs: http://localhost:8000/docs

`/api/health` should return JSON with `status: ok` and `database: ok`.

Keep Terminal 1 running.

## 8. Start the frontend (Terminal 2)

In VS Code choose **Terminal → New Terminal**. This second terminal should start at the project root. Run:

```powershell
cd frontend
npm ci
npm run dev
```

`npm ci` is required only on the first run or after the lockfile changes. Subsequent launches need only `npm run dev`.

Open:

**http://localhost:5173**

The frontend dev server proxies `/api` and `/health` requests to the backend at port 8000. Do not open the `frontend` folder as a separate VS Code workspace; open the project root so the included tasks and files are visible.

## 9. First end-to-end check

If you seeded the synthetic demo fixtures, sign in using:

- Citizen: `demo.citizen2@example.com`
- Password: the `DEMO_PASSWORD` you configured in `.env`

Then:

1. Open the citizen workspace and note the original state (T1).
2. Open **Report a change** or the Citizen Assistant's change flow.
3. Submit an income change from `320000` to `240000` for `annual_household_income`.
4. Review the proposed interpretation.
5. Confirm the change explicitly.
6. Open the timeline and verify that T1 remains unchanged and T2 is created.
7. Inspect changed attributes, affected schemes, eligibility before/after, transition classification and the explanation trace.

The expected eligible transition in this guided scenario belongs to fictional `[SYNTHETIC]` demo schemes. It validates the temporal workflow, not the eligibility of a real government scheme.

The selected 50 real schemes should appear as catalogue candidates. PMJJBY, PMSBY and APY have candidate rules only, with no official approval; the other 47 do not yet have executable rules. They must not be shown as verified eligibility outcomes.

## 10. Run the offline project checks

Open a third terminal at the project root. Activate the same virtual environment if necessary:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
cd ..
python scripts/run_sprint_checks.py
```

This runs the fast deterministic suite and checks the cohort/rule-preparation pipeline. It is not a substitute for running the app in the browser or for the PostgreSQL integration tests.

Frontend checks (in another terminal, from the project root):

```powershell
cd frontend
npm test
npm run typecheck
npm run build
```

Do not run the full database-backed test suite against the same `welfare` database used by your app. The test fixture truncates tables. We will configure a separate disposable `welfare_test` database before running destructive integration tests.

## 11. Stop and restart

- Stop each server with `Ctrl+C` in its own terminal.
- PostgreSQL remains running as a Windows service.
- Next time, open the root folder in VS Code and start only the backend and frontend commands; do not rerun migrations or re-import data unless we intentionally change the schema/data.

## 12. Common problems

| Symptom | Likely cause | What to check |
|---|---|---|
| `connection refused` on 5432 | PostgreSQL service stopped | Start `postgresql-x64-16` in Services |
| `password authentication failed` | `.env` password differs from role password | Compare `DATABASE_URL` with the `welfare` role password |
| `database "welfare" does not exist` | Database not created | Create it in SQL Shell/pgAdmin and set owner to `welfare` |
| `SECRET_KEY must be ... 32 characters` | Placeholder not replaced | Generate and paste a random secret |
| `ModuleNotFoundError` | Wrong interpreter or venv not active | Activate `backend\.venv` and check `python -c "import sys; print(sys.executable)"` |
| `uvicorn is not recognized` | venv not active or package missing | Use `python -m uvicorn` after package install |
| Frontend says failed to fetch | Backend is stopped or API proxy target is wrong | Check `http://localhost:8000/api/health` first |
| `npm ci` fails | Node/npm version or network problem | Check `node --version`, `npm --version`, then copy full npm error |
| RAG migration says pgvector unavailable | Native pgvector extension not installed | This is optional; hashing/in-Python retrieval still works |
| Ollama/LLM unavailable | Model service not installed/running | Expected while `LLM_PROVIDER=disabled`; not a blocker for structured event workflow |

## 13. What to send back for debugging

When something fails, send:

- Which numbered setup section you were following.
- The exact command you ran.
- Full terminal error text (not only the last line).
- Which terminal: backend, frontend, or PostgreSQL.
- Browser screenshot and browser console error, if relevant.

Do not send `.env`, passwords, API keys, access tokens, database dumps containing personal information or real citizen profiles.

---

## Later: Docker deployment

Docker Compose remains in the repository for a later deployment/hand-off stage. **Do not use it for the first local VS Code run.** Once the native local application is stable, we can revisit Docker as a separate packaging task.
