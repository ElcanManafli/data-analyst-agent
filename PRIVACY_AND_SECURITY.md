# RowVault Privacy and Security

## Default Posture

RowVault is local-first. The backend binds to `127.0.0.1` when started as documented, accepts local-mode requests only from loopback and recognized local browser origins, and does not require any cloud key. The browser demo defaults to the local backend at `http://127.0.0.1:8000`.

Local loopback reduces network exposure but is not a guarantee about every process on the machine. Proxies, remote desktop tools, browser extensions, antivirus, and host software can change where traffic goes. Use an isolated machine for a machine-wide privacy requirement.

## Offline Mode

- **Browser:** Offline Mode is persisted in browser storage, disables AI and integrations in the UI, and restricts API helper calls to a loopback backend plus the local `/api/` allowlist. External upload destinations require explicit confirmation when online.
- **Backend:** Set `ROWVAULT_OFFLINE=1` or `true` before startup to reject provider planning and Obsidian export independently of the browser UI. Local deterministic tools remain available.
- **Scheduler:** Local scheduling is outside the AI path and is controlled by administrator filesystem configuration.
- **Verification:** `backend/test_hardening.py` covers backend offline blocking while keeping local tools. `backend/test_browser_e2e.py` covers the offline UI and allows only loopback plus known host-injected Kaspersky URLs (recorded separately, not considered app traffic). The older strict `test_browser_wide_offline` still fails because of that host injection and is reported honestly as environmental.

## AI Provider Data Boundary

- Requests are reviewed before sending. The review exposes the intended request body containing the question, headers, types, and row count; raw cell values, earlier turns, workbook sheet names, and local result tables are not included in later provider requests.
- A reviewed request is rebuilt before use; approval is tied to the message, provider mode, file path, and reviewed body. A changed body requires a new review.
- Provider output is treated as an intent plan and validated as typed commands. The backend evaluates the plan locally on a copy.
- Provider failures are normalized so API keys are not echoed in error responses; this is covered by tests for timeout, rate-limit, authentication, connection, and invalid-plan cases.
- Enterprise mode requires a plain HTTPS base URL with no embedded username/password, query, or fragment. Configuration is read on the server from environment variables.
- **Limit:** Automated pattern checks cannot identify every name, secret, or headerless sensitive file. The human reviewer remains responsible for what leaves the machine.

## Shared-Service Mode

Set `ROWVAULT_MODE=shared` only with an external identity provider and deployment controls. The ASGI access layer requires RS256 bearer JWTs validated against `ROWVAULT_JWT_PUBLIC_KEY`, with issuer, audience, expiry, subject, organization, and role claims.

- Roles: `viewer`, `analyst`, `owner`. Deletes require `owner`. Read/write checks are applied per route; sensitive routes such as artifacts, Obsidian exports, voice commands, and schedules are denied in shared mode.
- Isolation: each principal receives an HKDF-derived Fernet key from `ROWVAULT_STORAGE_KEY` and a per-principal working directory plus `vault.sqlite`. Files are decrypted into a private working tree per request and encrypted back into SQLite only before a successful write is acknowledged.
- Audit: per-principal `events.jsonl` records timestamp, role, operation, and status.
- **Limits:** This is not a certified multi-tenant platform. There is no IdP provisioning, token revocation flow, key-rotation automation, database HA/backup drill, multi-instance scheduler coordination, WAF/rate-limit layer, or independent penetration test. Run shared mode only behind TLS termination and with those controls supplied by the operator.

## Data at Rest, Retention, and Deletion

- Local uploads, run directories, version heads, reports, and scheduled outputs are plaintext files under the configured output roots. Protect them with OS permissions and backups.
- `ROWVAULT_RETENTION_HOURS` is off by default. A positive integer expires old run directories and uploads on the next upload; it can remove sources, so keep independent originals.
- `DELETE /api/datasets/upload` removes the uploaded source and its associated run directories. It does not remove already downloaded files, older legacy artifacts, scheduled output, or browser-local saved workflow definitions.
- Scheduled reports under a managed root have their own retention and output lifecycle.

## Browser and Network Hardening

- The Next.js demo sets CSP, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, HSTS, and frame-related headers. CSP is also report-only in the app to observe violations without breaking local development.
- Demo source scans found no external fonts, CDN scripts, or remote assets; the workspace uses system fonts for offline builds.
- The demo uses no external analytics or tracking code in scanned frontend paths.
- **Residual:** Browser-wide silence cannot be guaranteed on hosts injecting third-party traffic (observed: `gc.kis.v2.scr.kaspersky-labs.com`). Antivirus/browser extensions are outside RowVault's control.

## Secrets and Operations

- Never commit `.env`, `frontend/.env.local`, or keys. `.env.example` contains placeholders only.
- Keep `GEMINI_API_KEY`, enterprise keys, JWT public keys, storage keys, and signing material in the server environment or OS secret storage.
- Do not expose the local API to a LAN or the internet without an authenticated reverse proxy, TLS, rate limiting, and the shared-mode controls above.
- Treat schedule configuration files and configured input folders as trusted administrator input.

## Responsible Disclosure

No security certification is claimed. For production or shared deployments, schedule an independent review of authentication, authorization, cryptography, file handling, and deployment configuration.
