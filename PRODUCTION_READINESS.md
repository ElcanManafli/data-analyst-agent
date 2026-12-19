# RowVault Production Readiness

Assessment date: 2026-12-19. Scope: single-user local workflow engine, local browser demo, local scheduler, opt-in shared-service mode, and the 1,000,000-row benchmark. No live Gemini, Ollama or enterprise provider, installer, external IdP or production load test was executed.

## Verdicts

| Deployment target | Verdict | Reason |
| --- | --- | --- |
| Local personal use (loopback, single user) | **READY WITH LIMITS** | Local tools, encrypted/authenticated path, persistence, retention, scheduling, offline controls, and browser flows pass on this machine. Requires manual launch, backups, and acceptance of the untested provider integrations. |
| Commercial desktop product | **NOT READY** | No signed desktop installer, auto-update, crash reporting, licensing, support SLA, installer-level isolation, or certified live-provider matrix. |
| Shared enterprise service | **NOT READY** | JWT/RBAC, per-user encrypted vault and audit events are implemented and unit-tested, but there is no IdP provisioning, key rotation, HA database, backup/restore drill, multi-instance scheduler coordination, TLS termination deployment, or independent security review. |

## Audit Summary by Area

1. **Local engine and API:** FastAPI endpoints validate typed requests, enforce loopback in local mode, and run deterministic workflows and report exports.
2. **Persistence and versions:** Uploads, run versions, and current-version heads are stored on disk under `outputs/`; restart, restore, and crash-recovery behavior passed.
3. **Privacy and provider boundary:** Review/approval flow requests only metadata, reviewed payloads are matched, provider errors do not expose keys, and offline/local modes block AI and integrations as designed.
4. **Enterprise provider safety:** Enterprise endpoint URLs require plain HTTPS without credentials in the URL; configuration is server-side.
5. **Scheduling:** Managed schedules are created/removed via the local API, duplicate names are blocked, the worker deduplicates by name/day, retries failures up to three times, and recovers interrupted claims.
6. **Offline mode:** The UI disables AI/integrations and limits requests to loopback; backend tools remain available. No external assets or fonts were found in demo source.
7. **Finance and exports:** Partial payments, large amounts and precision limits are flagged, exported to XLSX, and covered by audit output tests.
8. **Frontend quality:** ESLint and TypeScript pass; production build succeeds; browser E2E flows for upload/search/AI filter/clean/restart, validation/schedule create+remove, and offline UI pass.
9. **Performance:** Two 1,000,000-row CSVs processed in 22.55 s at 873.1 MiB peak; XLSX/HTML/audit export took an additional 77.6 s.

## Residual Limits and Blockers

- The existing browser-wide network-silence assertion still fails only because the host injects Kaspersky traffic to `gc.kis.v2.scr.kaspersky-labs.com`; this was already observed before the current changes and is environmental, not an app-originated request. RowVault cannot guarantee machine-wide network silence while such host software is present.
- Live Ollama, Gemini, and enterprise endpoints were not called. Provider behavior is covered with mocked transports and failure tests, not production SLAs.
- Shared mode has no browser-tested tenant provisioning flow, external secret manager, key rotation, or multi-worker scheduler coordination.
- The local scheduler is a separate opt-in process; it is not installed as a supervised service and has no alerting beyond `history.sqlite` and console output.
- Local mode stores reports and uploads as plaintext files. Shared mode encrypts synced workspace files in its SQLite vault. Backups are the operator's responsibility.
- No installer, signed binaries, update channel, legacy `.xls` support, or arbitrary malformed-input certification exists.
- Scheduled jobs require an administrator-managed input directory on the same host; HTTP clients cannot choose arbitrary filesystem paths.

## Go/No-Go Checklist for Local Use

- Use a dedicated machine account and loopback-only services.
- Keep `.env` out of version control; never place API keys in frontend variables.
- Set `ROWVAULT_RETENTION_HOURS` only when you have independent backups of uploads and run directories.
- Back up `outputs/`, managed scheduled output, and schedule configuration.
- Do not expose port 8000 or 3001 beyond loopback without an authenticated reverse proxy and a deliberate move to shared mode plus the missing enterprise controls above.
- Validate live provider connectivity and billing separately before relying on cloud AI.
