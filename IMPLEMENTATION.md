# RowVault implementation checklist

- [x] 1. Inventory React, API, Pandas, and provider entry points. Strict compiler and Python import baseline.
- [x] 2. Separate chat from dataset versions. Add safe audit defaults, widget and route recovery, and run-specific exports. Chrome workflow regression passed.
- [x] 3. Typed plans, provider adapter, payload review.
- [x] 4. Reconciliation, validation, saved rules, reports.
- [x] 5. Dashboard copy and integration.
- [x] 6. Build, API and browser scenarios.
- [x] 7. Decimal reconciliation, validation, lineage, retention, benchmarks, schedules, application offline controls.
- [ ] Browser-wide network silence. Chrome observed an external host on the demo and on a separate static HTML control.

Initial findings: the demo called FastAPI directly. Chat manufactured partial analysis objects.
Sample startup raced uploads. Grid/export paths and global artifact names could diverge.
Cloud history and opt-in metrics exceeded the headers-only contract. The audit captured
messages without the model. The original dynamic worker compiled model-generated Python.

## Verification on 2026-12-19

| Command | Observed result |
| --- | --- |
| `cd frontend` then `npx tsc --noEmit` | Passed before and after changes. The repository root has no frontend TypeScript installation. |
| `npm run lint` from frontend | Passed. |
| `npm run build` from frontend | Passed outside the Windows sandbox after a child process was denied. Seven pages generated. Next ignored a lockfile above the repository. |
| `.venv/Scripts/python.exe -m compileall -q backend agent.py` | Passed. Imports of backend.main, agent and api_server succeeded. |
| `.venv/Scripts/python.exe -m pytest -q backend --tb=short` | 37 passed, 5 skipped. Browser checks are skipped without `ROWVAULT_BROWSER`. |
| `$env:ROWVAULT_BROWSER='chrome'; .venv/Scripts/python.exe -m pytest -q backend --tb=short` | 41 passed, 1 environmental failure (`browser_wide_offline`, Kaspersky-injected host). New E2E suite: 3 passed. |
| `.venv/Scripts/python.exe -m backend.benchmark 1000000` | Two 1,000,000-row files in 22.55 s at 873.1 MiB peak; export added 77.6 s. The expected USD 0.03 difference was found. |

### Coverage

- A. Chrome uploaded CSV, cancelled the first review, approved the next and rendered a pre-cleaning answer. Mocked HTTP request JSON matched both review and inspector. No live provider was called.
- B. API and Chrome covered local cleaning and audit. Tests reopened the XLSX, checked row identity and original preservation, flagged outliers and exercised rollback.
- C. Original download before cleaning was byte-identical. Raw conversion to Excel was reopened and checked.
- D. Different column names, missing and repeated keys, refunds, invalid dates, separate currencies, tolerance and three-file baselines were tested. Ambiguous groups remain unresolved by design.
- E. Saved workflow ran in Chrome. API tests reused mappings for a different upload. The scheduler was exercised with synthetic times and temporary directories, including failure history.
- F. Invalid JSON, unknown operations, unexpected fields and absent columns were rejected. Tests verified the failure audit.

The browser-wide offline assertion observed gc.kis.v2.scr.kaspersky-labs.com.
A six-second minimal document control observed only loopback. A separate complete static
HTML page without scripts or external resources observed the same external host over
12 seconds. No source reference was found. This does not establish the contents of that
traffic or prove that every browser is offline. No machine security settings were changed.

### Changed areas

- Frontend demo, workflow panel, API client and types, route/global error recovery, landing copy, font defaults and Next policy.
- Python API, agent and canonical backend tools, command plans, workflow engine, reports, scheduler, retention and benchmark.
- Tests in backend/test_browser.py, backend/test_demo_workflows.py, backend/test_finance.py and backend/test_gemini_privacy.py. Dependencies in requirements-dev.txt.
- See ROWVAULT_OPERATIONS.md for settings, matching semantics, retention and the optional separate scheduler.

### Remaining limits

Single-user deployment only. Version history is persisted on disk under `outputs/runs` with per-source head files. Saved rules are browser-local JSON.
The Reconcile panel runs deterministic mappings directly. A standalone AI reconcile_files plan
requires explicit mappings in the API request. No live Gemini, Ollama or enterprise provider,
long-running background deployment, multi-tenant isolation, arbitrary malformed inputs,
legacy XLS, or full-scale Excel timing was certified. The demo uses system fonts for offline builds.
The Python compatibility shim and untracked canonical backend/tools.py existed in the working
tree before the changes. Include the canonical module when packaging the project.
