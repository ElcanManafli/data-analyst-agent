# RowVault Test Results

Run date: 2026-12-19. Host: Windows, repository at `C:\Users\elcan\OneDrive\Masaüstü\RowVault`, Python virtual environment `.venv`.

## Summary

| Check | Command | Observed result |
| --- | --- | --- |
| Backend tests without browser env | `.venv\Scripts\python.exe -m pytest -q backend --tb=short` | **37 passed, 5 skipped** in 13.35 s |
| Backend tests with system Chrome | `$env:ROWVAULT_BROWSER='chrome'; .venv\Scripts\python.exe -m pytest -q backend --tb=short` | **41 passed, 1 failed** in 26.04 s; the single failure is the environmental browser-wide offline assertion |
| Hardening regression suite | `.venv\Scripts\python.exe -m pytest -q backend/test_hardening.py` | **12 passed** in 4.20 s |
| Browser E2E suite | `$env:ROWVAULT_BROWSER='1'; .venv\Scripts\python.exe -m pytest -q backend/test_browser_e2e.py --tb=short` | **3 passed** in 13.45 s |
| TypeScript | `npx tsc --noEmit` (from `frontend/`) | Exit 0 |
| ESLint | `npm run lint` (from `frontend/`) | Exit 0 |
| Production build | `npm run build` (from `frontend/`) | Succeeded; 7 static pages generated, TypeScript complete |
| Python compile/import | `.venv\Scripts\python.exe -m compileall -q backend` plus module imports | Succeeded; imports ok |
| Scale benchmark | `.venv\Scripts\python.exe -m backend.benchmark 1000000` | 1,000,000 rows in 22.55 s, 873.1 MiB peak; export 77.6 s |

## Baseline Before This Round

- Backend tests: 25 passed, 2 skipped (browser suite skipped without `ROWVAULT_BROWSER`).
- `npx tsc --noEmit`: passed.
- `npm run lint`: failed at `frontend/src/app/demo/workflows.tsx:203` due to reading a ref during render. The condition was fixed and lint now passes.
- Existing `backend/test_browser.py -k "not browser_wide_offline"` with `ROWVAULT_BROWSER=chrome`: 1 passed, 1 deselected in 11.10 s.

## New Coverage Added

`backend/test_hardening.py` (12 passing) covers:

- Local versions surviving restart, restore, and crash recovery.
- Provider failures: timeout, rate limit, authentication, connection errors, invalid plans, and key non-disclosure.
- Enterprise URL validation: plain HTTPS required; credentials/query/fragment rejected.
- Offline mode blocks AI and Obsidian while local tools still work.
- Demo source has no external fonts/CDN/remote assets.
- Partial payments and large amounts are flagged, exported to XLSX, and reflected in audit output.
- Scheduler deduplication, missed-day backfill, interrupted-run recovery, three-attempt retry limit, and managed schedule API validation with duplicate-name blocking and configured folder checks.

`backend/test_browser_e2e.py` (3 passing) covers:

1. Upload, Data Grid search, mocked Gemini plan review, AI filter result, confirmation-gated cleaning, and restart persistence.
2. Reconcile validation rule, managed schedule save, confirmation-gated remove, and dialog handling.
3. Offline UI with local cleaning and no non-loopback app requests beyond known host-injected Kaspersky traffic.

## Known Failure (Environmental)

`backend/test_browser.py::test_browser_wide_offline` fails with:

```text
AssertionError: Browser-wide offline check observed these hosts: ['gc.kis.v2.scr.kaspersky-labs.com']
```

The same host traffic was observed on a separate minimal static HTML control page before this round, so it is injected by host security software rather than RowVault source. RowVault's own offline behavior and the offline E2E case pass; the strict machine-wide silence claim remains blocked and is not marked green.

## Not Tested

- Live Ollama, Gemini, and enterprise provider calls (mocked transports only).
- Multi-tenant shared-mode end-to-end with an external IdP and production TLS terminator.
- Installed desktop packaging and code signing.
- Legacy `.xls`, arbitrary malformed/hostile files, or browser matrix beyond installed Chrome.
- Long-duration soak/load testing or multi-instance scheduler contention.
- Full-scale Excel timing (benchmark uses CSV inputs).
