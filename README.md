# Autonomous BI Agent(RowVault)

A local-first Business Intelligence (BI) agent for auditing messy CSV/Excel datasets, standardizing formats without dropping rows, calculating KPIs, detecting anomalies, and producing charts and executive reports.

## Problem & Who It Helps

Small-to-medium business owners, operations managers, and analysts often spend hours cleaning inconsistent spreadsheets before they can calculate KPIs or prepare reports.

The Autonomous BI Agent brings the core workflow into a web application:
- **Non-destructive data audit:** Flags formatting inconsistencies and anomalies while preserving source rows.
- **Automated analysis:** Profiles datasets, standardizes messy values, calculates KPIs, and detects statistical anomalies.
- **Actionable outputs:** Creates cleaned datasets, audit logs, charts, and executive reports under `outputs/`.
- **Local or cloud models:** Supports local Ollama as well as Gemini and compatible API providers. Data is sent to a cloud provider when one is selected.

## Architecture

```mermaid
flowchart TD
    U["User / Next.js UI (frontend/)"] -->|HTTP| API["FastAPI API (backend/main.py)"]
    API -->|Analysis and chat| A["Agent orchestrator (agent.py)"]
    A -->|LLM request| L{"Model provider"}
    L -->|Cloud| G["Gemini / OpenRouter or compatible provider"]
    L -->|Local / Offline| O["Ollama"]
    API -->|Data operations| T["tools.py: profiling, cleaning, KPIs, reports"]
    A -->|Optional integrations| B["Excel, Google Sheets, Obsidian, Telegram modules"]
    T -->|Generated files| F[("outputs/")]
    API --> U
```

## Stack and Structure

- **Web UI:** Next.js and React in `frontend/`.
- **API:** FastAPI in `backend/main.py`; `api_server.py` exposes the same app as a compatibility entry point.
- **Agent and analysis:** `agent.py` coordinates model calls and tools; `tools.py` implements profiling, cleaning, KPI/anomaly analysis, and report generation.
- **Models:** Ollama through an OpenAI-compatible local endpoint, Gemini, or compatible providers such as OpenRouter.
- **Additional integrations:** Excel, Google Sheets, Obsidian, and Telegram modules are included in the repository.

Generated reports and temporary analysis outputs are written under `outputs/`.

## Quick Start

Requirements: Python 3.10+, Node.js 20.9+, and npm.

- **Windows:** double-click `start.bat`.
- **macOS/Linux:** run `bash start.sh` from the project directory.

The launcher creates the Python virtual environment, installs missing dependencies, copies `.env.example` to `.env` if needed, and starts the FastAPI backend and Next.js frontend. It opens the app at `http://localhost:3000`; API documentation is at `http://127.0.0.1:8000/docs`. Keep the launcher windows open while using the app. On Linux/macOS, stop both services with Ctrl+C. Ports 3000 and 8000 must be free; if the app is already running, open its existing page instead of launching a second copy.

The launcher also starts Ollama when installed and starts the Telegram bot when `TELEGRAM_BOT_TOKEN` is configured. Install [Ollama](https://ollama.com) and run `ollama pull llama3.1:8b` once to download its default model.

The frontend defaults to `http://localhost:8000` for its API. Set `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.local` to use another backend URL.

## Model Setup

For Gemini, add an API key to the repository-root `.env`:

```dotenv
GEMINI_API_KEY=your_key
```

The Python agent/API supports local Ollama use. Install [Ollama](https://ollama.com) and download the default model:

```bash
ollama pull llama3.1:8b
```

The launcher starts Ollama when installed. The current web UI does not yet expose a provider selector. With a local model, data stays on the machine; cloud providers may receive dataset content.

## Optional Configuration

All entries in `.env.example` are empty placeholders. Leave unused settings blank.

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Configures the built-in Gemini provider; also used by the Telegram bot when configured. |
| `TELEGRAM_BOT_TOKEN` | Enables the optional Telegram bot when its launcher is used. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Path to a Google service-account JSON file for Google Sheets access. |
| `OBSIDIAN_VAULT_PATH` | Vault path for Obsidian report export; defaults to `./obsidian_vault`. |
| `BI_ENABLE_PNG_EXPORT` | Set to `1` to enable optional Kaleido PNG rendering. |

The Python agent/API supports OpenRouter and compatible providers. The current web UI does not yet expose provider-selection controls. Do not commit credentials to source control.

## Privacy and Deployment

The supplied API launcher command binds to `127.0.0.1`, so the backend listens only on the local machine. This is suitable for local development, not a public production deployment. Before exposing the service publicly, configure HTTPS, authentication, upload size limits, rate limiting, and production-grade secret management. Review the selected model provider's data handling before sending business data to a cloud service.

## Challenges & Design Notes

- **UI migration:** The launchers now start Next.js and FastAPI. `app.py` remains the legacy Streamlit entry point and is not used by them.
- **Cloud limits:** Cloud providers enforce their own request and token limits; local Ollama is an alternative through the Python agent/API.
- **Obsidian writes:** Obsidian integration remains in the repository and uses the configured vault path.
