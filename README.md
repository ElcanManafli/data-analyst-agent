# RowVault — Local-First Autonomous BI Agent

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-Frontend-000000?style=flat-square&logo=next.js&logoColor=white)
![Local-First](https://img.shields.io/badge/Privacy-Local--First%20(Ollama)-10B981?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)

**RowVault** is a local-first Business Intelligence (BI) AI agent designed to audit messy CSV and Excel datasets, standardize inconsistent formats without dropping source rows, calculate KPIs, detect statistical anomalies, and generate interactive charts and executive reports.

<!-- Replace the placeholder below with your actual app screenshot or demo GIF -->

---

## Problem & Who It Helps

Small-to-medium business owners, operations managers, financial teams, and data analysts spend hours every week manually cleaning broken spreadsheets before they can calculate KPIs or build reports.

**RowVault** automates this workflow in a transparent, local-first web application:

- **Non-Destructive Data Audit:** Flags formatting inconsistencies, missing values, and anomalies while preserving 100% of original source rows (`0 rows dropped`).
- **Automated BI Analysis:** Profiles schemas, standardizes messy dates/currencies/strings, computes business KPIs, and highlights statistical anomalies.
- **Transparent Execution:** Generates auditable analysis steps and clean artifacts instead of black-box guesses.
- **Hybrid AI Privacy (Local or Cloud):** Run 100% offline with local **Ollama** so sensitive financial and client files never leave your machine, or switch to **Gemini** / **OpenRouter** when cloud models are preferred.
- **Ecosystem Integrations:** Built-in modules for **Excel**, **Google Sheets**, **Obsidian Vault** reporting, and **Telegram Bot** alerts/interactions.

---

## Architecture

RowVault is a two-part application:

- **Frontend — `frontend/`:** Next.js (App Router) + React + Tailwind CSS + TypeScript. The marketing page lives at `/`; the interactive workspace lives at `/demo`.
- **Backend — `backend/main.py`:** a FastAPI server exposing the REST API. It delegates analytics to `tools.py` (pandas profiling, non-destructive cleaning, KPIs, anomaly detection, charts, reports) and LLM orchestration to `agent.py` (local Ollama, built-in Gemini, or BYOK Gemini/OpenRouter).

```mermaid
flowchart TD
    U["User / Next.js UI (frontend/)"] -->|HTTP| API["FastAPI API (backend/main.py)"]
    API -->|Analysis & Chat| A["Agent Orchestrator (agent.py)"]
    A -->|LLM Request| L{"Model Provider"}
    L -->|Local / Offline| O["Ollama (llama3.1:8b)"]
    L -->|Cloud / BYOK| G["Gemini / OpenRouter or Compatible API"]
    API -->|Data Operations| T["tools.py: Profiling, Cleaning, KPIs, Anomalies, Reports"]
    A -->|Optional Integrations| B["Excel, Google Sheets, Obsidian, Telegram"]
    T -->|Generated Artifacts| F[("outputs/")]
    API --> U
```

### Interactive Demo Mode (`/demo`)

The demo workspace is built to run **standalone, with no backend required**, while still using real logic in the browser:

- **Real in-browser upload** — `.csv` and `.json` files are parsed client-side into the workspace.
- **Prompt Helper** — turns a rough request into a structured BI prompt via `/api/prompt-helper`, with a client-side fallback if the route is unavailable.
- **Browser-generated exports** — cleaned CSV/JSON, an audit log, an Executive Report (Markdown), and a reproducible pandas script.
- **Approval flow, KPI cards, charts, anomaly review (`Card View` / `Raw JSON`), and a searchable, sortable data grid** run on the in-browser sample data.

When the local FastAPI engine (`backend/main.py`) is running, the demo also connects to it for **live LLM chat** through `/api/chat`, using the backend's configured provider (local Ollama by default, or Gemini when `GEMINI_API_KEY` is set). If the engine is unreachable, chat falls back to deterministic summaries. Excel (`.xlsx`) upload is handled by the local engine; in the standalone browser demo it shows a hint and keeps the sample data.

---

## Stack & Project Structure

- **Frontend (`frontend/`):** Next.js, React, Tailwind CSS, TypeScript.
- **Backend API (`backend/main.py`):** FastAPI server (`api_server.py` is maintained as a compatibility entry point).
- **Agent & Analytics Engine:** `agent.py` orchestrates LLM calls and tool execution; `tools.py` handles profiling, non-destructive cleaning, KPI/anomaly detection, and report generation.
- **Model Providers:** Local **Ollama** (via OpenAI-compatible endpoint), **Google Gemini**, and **OpenRouter** (or compatible OpenAI-style providers).
- **Integrations:** Native repository modules for Excel, Google Sheets, Obsidian, and Telegram.

### Generated Artifacts (`outputs/`)
Analysis runs write these files under `outputs/` (names match `tools.py`):
- `cleaned_data.csv` — Standardized dataset with all original rows preserved.
- `audit_log.csv` — Row-level record of detected issues, actions, and preserved rows.
- `audit_verification.json` — Row-count and checksum verification for the audit trail.
- `charts.json` — Chart definitions consumed by the UI.
- `final_report.md` — Markdown summary report (ready for Obsidian or executives).
- `executive_report.xlsx` — Excel workbook with KPIs and summaries.

Optional extras may also appear: `analysis_state.csv` (multi-step calculations) and PNG charts (`daily_revenue_trend.png`, `revenue_breakdown.png`, `metric_distribution.png`) when `BI_ENABLE_PNG_EXPORT=1`.

---

## Quick Start

### Requirements
- **Python 3.10+**
- **Node.js 20.9+** and **npm**
- *(Optional, recommended for local privacy)* **[Ollama](https://ollama.com)**

### 1. One-Click Launch
- **Windows:** Double-click `start.bat`
- **macOS / Linux:** Run `bash start.sh` from the project root directory

The launcher automatically:
1. Creates a Python virtual environment and installs missing dependencies.
2. Copies `.env.example` to `.env` if not already present.
3. Starts the FastAPI backend (`http://127.0.0.1:8000`) and Next.js frontend (`http://localhost:3000`).
4. Starts **Ollama** (if installed) and the **Telegram bot** (if `TELEGRAM_BOT_TOKEN` is configured).

> **Note:** Keep the launcher terminal windows open while using RowVault. On macOS/Linux, press `Ctrl+C` to stop both services. Ensure ports `3000` and `8000` are free.
>
> - **Web App:** `http://localhost:3000`
> - **API Docs (Swagger):** `http://127.0.0.1:8000/docs`

To point the frontend to a custom backend URL, set `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.local` (defaults to `http://localhost:8000`).

---

## Model Setup

### Option A: Local & Offline (Ollama)
Install [Ollama](https://ollama.com) and pull the default model once:

```bash
ollama pull llama3.1:8b
```

With a local model active, dataset contents remain strictly on your local machine.

### Option B: Cloud Providers (Gemini / OpenRouter)
Add your API key to the repository-root `.env` file:

```dotenv
GEMINI_API_KEY=your_api_key_here
```

> **Privacy Note:** When a cloud provider (Gemini, OpenRouter, etc.) is selected, dataset excerpts and prompts are sent to that provider's API.

---

## Optional Configuration

Everything is optional — RowVault runs local-first with no keys. Copy `.env.example` to `.env` at the repo root for backend settings; Next.js reads `frontend/.env.local` for frontend settings. **Never commit `.env`, `.env.local`, or credential files.**

| Variable | Read by | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Backend (`backend/main.py`, `agent.py`) | Enables the built-in Gemini provider and voice transcription. |
| `OPENAI_API_KEY` | Not read at startup | Documented knob for OpenAI-compatible setups; keys are normally supplied in-app via the BYOK field. |
| `OPENROUTER_API_KEY` | Not read at startup | Documented knob for OpenRouter; keys are supplied in-app via the BYOK field. |
| `OLLAMA_BASE_URL` | Code default in `agent.py` | Local Ollama endpoint; the app defaults to `http://localhost:11434/v1`. |
| `NEXT_PUBLIC_API_BASE_URL` | Frontend (`frontend/.env.local`) | Base URL of the FastAPI engine (defaults to `http://localhost:8000`). |
| `DATABASE_URL` | Frontend server (`/api/waitlist`) | Postgres connection string for waitlist signups; if unset, the waitlist runs in demo mode. |
| `TELEGRAM_BOT_TOKEN` | Launcher / `telegram_bot.py` | Starts the optional Telegram bot when set. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | `app.py`, `sheets_live_bridge.py` | Path to a service-account JSON for Google Sheets access. |
| `OBSIDIAN_VAULT_PATH` | `backend/main.py` | Vault folder for Obsidian Markdown exports (defaults to `./obsidian_vault`). |
| `BI_ENABLE_PNG_EXPORT` | `tools.py` | Set to `1` to enable optional Kaleido PNG chart rendering. |

---

## Privacy & Deployment Notes

- By default, the API launcher binds to `127.0.0.1` so the backend is accessible only on your local machine.
- Before deploying RowVault to a public server, configure HTTPS, authentication, upload size limits, rate limiting, sandboxed execution, and production secret management.

## Roadmap

- [ ] **Desktop Installer (`.exe` / `.dmg`):** One-click standalone desktop packaging (Electron/Tauri + bundled FastAPI).
- [ ] **Saved BI Workflows:** Save approved cleaning and KPI pipelines for 1-click weekly/monthly reruns.
- [ ] **Executive PDF Export:** Branded, board-ready PDF report generation alongside Obsidian Markdown and Excel.

---

## License

This project is licensed under the **MIT License** — see the `LICENSE` file for details.
