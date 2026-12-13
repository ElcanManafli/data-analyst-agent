# RowVault — Local-First Autonomous BI Agent

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-Frontend-000000?style=flat-square&logo=next.js&logoColor=white)
![Local-First](https://img.shields.io/badge/Privacy-Local--First%20(Ollama)-10B981?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)

**RowVault** is a local-first Business Intelligence (BI) AI agent designed to audit messy CSV and Excel datasets, standardize inconsistent formats without dropping source rows, calculate KPIs, detect statistical anomalies, and generate interactive charts and executive reports.

<!-- Replace the placeholder below with your actual app screenshot or demo GIF -->
> **Preview:** *Add a screenshot or short GIF of the RowVault workspace here (`![RowVault Workspace](./docs/preview.png)`)*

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

---

## Stack & Project Structure

- **Frontend (`frontend/`):** Next.js, React, Tailwind CSS, TypeScript.
- **Backend API (`backend/main.py`):** FastAPI server (`api_server.py` is maintained as a compatibility entry point).
- **Agent & Analytics Engine:** `agent.py` orchestrates LLM calls and tool execution; `tools.py` handles profiling, non-destructive cleaning, KPI/anomaly detection, and report generation.
- **Model Providers:** Local **Ollama** (via OpenAI-compatible endpoint), **Google Gemini**, and **OpenRouter** (or compatible OpenAI-style providers).
- **Integrations:** Native repository modules for Excel, Google Sheets, Obsidian, and Telegram.

### Generated Artifacts (`outputs/`)
All analysis runs write structured, reusable files under the `outputs/` directory:
- `cleaned_data.xlsx` / `.csv` — Standardized dataset with all original rows preserved.
- `audit_log.json` — Detailed record of detected formatting issues, fixes, and anomalies.
- `charts/` — Generated visual charts (optional PNG export via Kaleido).
- `executive_report.md` — Structured summary report ready for executives or Obsidian Vault sync.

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

All entries in `.env.example` are empty placeholders. Leave unused integrations blank and **never commit `.env` or credential files to source control**.

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Configures the built-in Gemini provider (also used by the optional Telegram bot). |
| `TELEGRAM_BOT_TOKEN` | Enables the optional Telegram bot when launched. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Path to a Google service-account JSON file for Google Sheets access. |
| `OBSIDIAN_VAULT_PATH` | Target vault path for Obsidian Markdown report exports (defaults to `./obsidian_vault`). |
| `BI_ENABLE_PNG_EXPORT` | Set to `1` to enable optional Kaleido static PNG chart rendering. |

---

## Privacy & Deployment Notes

- By default, the API launcher binds to `127.0.0.1` so the backend is accessible only on your local machine.
- Before deploying RowVault to a public server, configure HTTPS, authentication, upload size limits, rate limiting, sandboxed execution, and production secret management.
- `app.py` remains in the repository as a legacy Streamlit entry point and is no longer used by the default Next.js + FastAPI launchers.

---

## Roadmap

- [ ] **UI Model Provider Switcher:** Expose Ollama / Gemini / OpenRouter selection directly in the web interface.
- [ ] **Desktop Installer (`.exe` / `.dmg`):** One-click standalone desktop packaging (Electron/Tauri + bundled FastAPI).
- [ ] **Saved BI Workflows:** Save approved cleaning and KPI pipelines for 1-click weekly/monthly reruns.
- [ ] **Executive PDF Export:** Branded, board-ready PDF report generation alongside Obsidian Markdown and Excel.

---

## License

This project is licensed under the **MIT License** — see the `LICENSE` file for details.