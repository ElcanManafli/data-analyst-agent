# RowVault operations

## Running the workspace

Use a single-user backend bound to loopback. From the repository root run
`.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`.
From `frontend` run `npm run dev -- --hostname 127.0.0.1 --port 3001` and visit
`http://127.0.0.1:3001/demo`. For production-style local serving, run `npm run build`
then `npm start -- --hostname 127.0.0.1 --port 3001` instead.

The demo sends files to NEXT_PUBLIC_API_BASE_URL, defaulting to http://127.0.0.1:8000.
Loopback describes the network endpoint. Proxies, tunnels and remote desktops can
change where data is actually processed. Do not expose this single-user service
to a shared network without authentication, authorization and tenant isolation.

Offline Mode disables AI and integrations for the active workspace. Set
ROWVAULT_OFFLINE=1 on the backend before startup to disallow AI commands and
Obsidian exports independently of the UI. Serve both services on loopback.
Browser extensions, antivirus, Next development tooling and unrelated processes
are outside the app's network controls. Use an isolated host when policy requires
a machine-wide guarantee. Do not run Telegram or other independent integrations
in that environment.

## AI requests

Choose Ollama, Gemini or Enterprise AI. Ollama uses the local OpenAI-compatible
endpoint at 127.0.0.1:11434/v1. For Gemini set GEMINI_API_KEY in the server
environment. Enterprise mode requires ROWVAULT_ENTERPRISE_URL (an HTTPS
OpenAI-compatible base URL including /v1), ROWVAULT_ENTERPRISE_MODEL and,
if needed, ROWVAULT_ENTERPRISE_KEY. Restart the backend after configuration.
No keys belong in frontend environment variables.

Review the system instruction and JSON containing the question, headers, types
and row count. Cancel if any text contains private information. Automated pattern
checks cannot identify every name, secret or headerless file. A reviewed request
is rebuilt before use. A different body requires a new review. The provider only
translates intent into a typed command plan. The backend evaluates it on a copy.
Export the plan and results from Overview. No cell values, earlier turns, workbook
sheet names or local result tables are added to a subsequent provider request.
API clients should use POST /api/chat/review followed by POST /api/chat with
the same message, provider_mode and file_path plus the returned approval value.
This body check is not authentication. Unconfigured or failed endpoints may show
the intended request body even when the provider never received it.

## Matching rules

In Reconcile select one source to validate or two or more sources to compare.
Manual mappings override suggestions. Use the same order when reusing a workflow.
The first source is the baseline. Each other source is an independent comparison.
Never add differences from separate pairs together. A group is a trimmed,
case-sensitive key and uppercased currency. Map currency or specify a single
currency per source. Currency differences appear as separate missing groups.
Without an amount mapping only presence and optionally dates are checked.

The signed difference is comparison minus baseline. A missing side counts as
zero. Net sums signed differences and absolute sums magnitudes. Matched amounts
within tolerance contribute zero. Tolerance uses a decimal point. Source
separators can differ. Parentheses and minus signs represent refunds. A repeated
key on either side, missing key/currency, invalid amount or invalid mapped date
requires human review and is excluded from both financial totals. No Cartesian
join or automatic allocation is attempted. Counts refer to groups and a group
can have multiple reasons. Amounts beyond 32 significant digits or 12 fractional
places require review. Excel cells can only be reconciled to their stored
precision. Keep account IDs and high-precision amounts as text. Use original
files for reconciliation. General analytical summaries and cleanup use Pandas
numeric inference and are not reconciliation amounts.

## Versions and retention

Cleaning creates a separate run and removes exact duplicates after confirmation.
Matching business fields with different IDs are flagged for review. The original
is kept. Restore previous version is available during the current dataset session.
Dataset identity is derived from the source SHA-256 and row IDs use original
record positions. CSV record numbers include the header. Inspect the audit
and download the original before deleting data. Versions, query results and
workflow reports are stored under outputs/runs. Uploads are under outputs/uploads.
Delete upload removes that source and associated run directories. It does not
remove downloaded files, older legacy artifacts, scheduled outputs or browser
workflow definitions. Delete saved rules separately in Reconcile.

Retention is off by default. Set ROWVAULT_RETENTION_HOURS to a positive integer
to expire old run directories and uploads on the next upload. This may remove
sources, so retain independent originals. Reports are local files and are not
encrypted by the application. Scheduled reports have independent retention.

## Scheduling

Choose Save schedule for browser-driven administrator configuration. This requires
ROWVAULT_SCHEDULE_INPUT set to an existing absolute local folder; the backend
rejects duplicates and invalid filenames. The frontend writes the job JSON to
ROWVAULT_SCHEDULE_OUTPUT/schedules (default output root: scheduled-reports), and
Remove schedule deletes that managed file. Also choose Download workflow JSON
and place it in a controlled local configuration directory for static config use.

Run the managed worker from the project root:

```powershell
$env:ROWVAULT_SCHEDULE_INPUT = "C:/RowVault/Input"
$env:ROWVAULT_SCHEDULE_OUTPUT = "C:/RowVault/Reports"
.venv/Scripts/python.exe -m backend.scheduler --managed
```

Alternatively run a static config JSON array and explicit output folder:

```powershell
.venv/Scripts/python.exe -m backend.scheduler C:/RowVault/Config/schedules.json --output C:/RowVault/Reports
```

The separate worker must remain running. Use Windows Task Scheduler with --once
for periodic invocation. Frequencies are daily, weekly (weekday 0 Monday through
6 Sunday) and monthly (day 1 through 31, clamped to the last calendar day). The
worker checks local wall time every 30 seconds and claims each name/day once
using a SQLite transaction in history.sqlite. Missed eligible days are backfilled
from the last recorded day (or creation date), but never before a job was created
and never more than once per day. A failed job is retried on later ticks, up to
three attempts total with at least 15 minutes between attempts. An interrupted
running job is reclaimed on the next tick. Input paths must resolve to direct
CSV/XLSX children of the configured folder and output must be outside it. Each
successful run receives a deterministic unique directory with report.xlsx,
audit.json and summary.html. Managed schedules are reloaded each tick; restart a
static-config worker after editing its config file. Treat schedule configuration
and local folders as trusted administrator input.

## Regression commands

Install development requirements with `.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`.
Run `.venv/Scripts/python.exe -m pytest -q backend` and
`.venv/Scripts/python.exe -m backend.benchmark`. The benchmark compares two
CSV inputs of each size, including reads and excluding report generation.

To run browser tests, leave port 8000 free and serve Next on 127.0.0.1:3001.
The tests launch a temporary FastAPI backend and mock the provider transport.

```powershell
$env:ROWVAULT_BROWSER = "chrome"
.venv/Scripts/python.exe -m pytest -q backend/test_browser.py --tb=short
```

The workflow test checks original download, request cancellation, reviewed
chat, the inspector, audit, XLSX contents, rollback, saved comparison and deletion.
The independent browser-wide assertion reports external destinations observed
during offline operations, including traffic injected by third-party software.
On the current host it fails because Kaspersky injects requests to
gc.kis.v2.scr.kaspersky-labs.com; this is environmental and is not masked.
See PRODUCTION_READINESS.md, PRIVACY_AND_SECURITY.md, TEST_RESULTS.md,
PERFORMANCE_REPORT.md and DEPLOYMENT_GUIDE.md for current verification and limits.
