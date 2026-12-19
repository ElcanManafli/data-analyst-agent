# RowVault Deployment Guide

## Prerequisites

- Python 3.10+ and Node.js 20.9+ with npm.
- Optional: Ollama for local models; API keys only for cloud providers.
- Windows PowerShell, macOS, or Linux. Keep services on loopback unless moving to the shared-mode design with an external identity provider and TLS reverse proxy.

## Install

From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
cd frontend
npm install
```

Copy `.env.example` to `.env` at the repository root for backend settings, and create `frontend/.env.local` for `NEXT_PUBLIC_API_BASE_URL` if not using the default `http://localhost:8000`. Never commit either file.

## Environment Variables

### Core backend

| Variable | Purpose |
| --- | --- |
| `ROWVAULT_RETENTION_HOURS` | Off by default (`0`). Positive integer expires old run directories and uploads on the next upload. |
| `ROWVAULT_OFFLINE` | `1` or `true` blocks AI planning and Obsidian export at the backend. |
| `ROWVAULT_MODE` | `local` (default, loopback-only) or `shared` (JWT/RBAC encrypted vault mode). |
| `OBSIDIAN_VAULT_PATH` | Optional local folder for Obsidian Markdown exports. |
| `OLLAMA_BASE_URL` | Local OpenAI-compatible base URL; default `http://localhost:11434/v1`. |
| `GEMINI_API_KEY` | Optional Gemini key; keep server-side only. |
| `ROWVAULT_GEMINI_MODEL`, `ROWVAULT_OLLAMA_MODEL` | Optional model overrides. |
| `ROWVAULT_ENTERPRISE_URL` | Enterprise OpenAI-compatible base HTTPS URL including path, with no credentials/query/fragment. |
| `ROWVAULT_ENTERPRISE_MODEL` | Enterprise model name; required for enterprise mode. |
| `ROWVAULT_ENTERPRISE_KEY` | Optional enterprise key; server-side only. |

### Scheduling

| Variable | Purpose |
| --- | --- |
| `ROWVAULT_SCHEDULE_INPUT` | Absolute, existing local input folder. Enables schedule endpoints/UI and is the only folder managed schedules may read from. |
| `ROWVAULT_SCHEDULE_OUTPUT` | Managed output root for schedules, history, and report directories. Default `scheduled-reports`. The frontend writes schedule files to `<root>/schedules/`. |

### Shared mode (only if using `ROWVAULT_MODE=shared`)

| Variable | Purpose |
| --- | --- |
| `ROWVAULT_JWT_PUBLIC_KEY` | Path to RS256 public key for JWT verification. |
| `ROWVAULT_ISSUER`, `ROWVAULT_AUDIENCE` | Required JWT issuer and audience. |
| `ROWVAULT_STORAGE_KEY` | Base64-encoded 32-byte master key for per-principal HKDF/Fernet encryption. |
| `ROWVAULT_VAULT_ROOT` | Root directory for per-principal working trees and `vault.sqlite`. |

Do not put backend keys in `NEXT_PUBLIC_*` variables.

## Run Locally

Terminal 1, backend:

```powershell
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Terminal 2, frontend development:

```powershell
cd frontend
npm run dev -- --hostname 127.0.0.1 --port 3001
```

Open `http://127.0.0.1:3001/demo`.

Production-style local frontend:

```powershell
cd frontend
npm run build
npm start -- --hostname 127.0.0.1 --port 3001
```

The API docs are at `http://127.0.0.1:8000/docs`. Keep ports 8000 and 3001 on loopback unless intentionally deploying behind authenticated TLS infrastructure.

## Data Locations and Backups

- Default backend output root: `outputs/` (uploads, runs, heads, exports, audit artifacts).
- Scheduled jobs: `ROWVAULT_SCHEDULE_OUTPUT` (default `scheduled-reports/`), with `history.sqlite`, `schedules/*.json`, and generated report directories.
- Browser-only saved rules/workflows: browser local storage; export workflow JSON if you need backup.
- Back up uploads, runs, schedule configuration, and schedule output. Retention can delete old sources.

## Scheduling Operation

Administrator-managed schedules (the path used by `/api/schedules/save` and remove):

```powershell
$env:ROWVAULT_SCHEDULE_INPUT = "C:\RowVault\Input"
$env:ROWVAULT_SCHEDULE_OUTPUT = "C:\RowVault\ScheduledReports"
.venv\Scripts\python.exe -m backend.scheduler --managed
```

The worker reloads `schedules/*.json` each tick. Schedule names must be unique. The UI/API refuses duplicate names and rejects non-CSV/XLSX filenames or non-absolute/missing input folders. The worker requires inputs to be direct children of the configured input folder and outputs to be outside it.

Alternatively run a static schedule config file and an explicit output folder:

```powershell
.venv\Scripts\python.exe -m backend.scheduler C:\RowVault\Config\schedules.json --output C:\RowVault\Reports
```

Add `--once` for Task Scheduler-style periodic invocation. The worker checks every 30 seconds, claims jobs transactionally in `history.sqlite`, prevents duplicate runs for the same name/day, backfills eligible missed days since the last recorded day or creation date, retries failed jobs up to three attempts at least 15 minutes apart, and retries interrupted `running` claims on the next tick. Successful reports are written atomically (`report.xlsx`, `audit.json`, `summary.html`). Restart the worker after editing a static config file. The scheduler is a separate process; Next.js and FastAPI do not need to run for scheduled execution.

## Shared Mode Deployment Notes

Shared mode requires an external RS256 identity provider, TLS termination at a trusted reverse proxy, a protected vault root and storage key, backups of `vault.sqlite` and per-principal state, and operational monitoring. Sensitive local-only routes (artifacts, Obsidian, voice, schedules) are denied in shared mode. This mode has not been certified for enterprise production use; see `PRODUCTION_READINESS.md` and `PRIVACY_AND_SECURITY.md`.

## Verification After Deployment

```powershell
.venv\Scripts\python.exe -m pytest -q backend --tb=short
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

For browser tests, start Next on `127.0.0.1:3001`, leave port 8000 free (the tests start a temporary FastAPI server), and run:

```powershell
$env:ROWVAULT_BROWSER = "chrome"
.venv\Scripts\python.exe -m pytest -q backend/test_browser.py --tb=short
```

Expect the host-specific `test_browser_wide_offline` assertion to report Kaspersky-injected traffic on machines with that software; see `TEST_RESULTS.md`.
