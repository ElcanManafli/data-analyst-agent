# Autonomous BI Agent

A local-first Business Intelligence (BI) agent that audits messy Excel/CSV datasets, standardizes formatting without dropping rows, calculates KPIs, detects anomalies, generates charts, and exports executive summaries directly to **Obsidian** as Markdown notes.

## Demo

[Watch the project showreel](assets/why_showreel.mp4) — stored in `assets/why_showreel.mp4`.

## Problem & Who It Helps

Small-to-medium business owners, operations managers, and analysts spend hours manually cleaning inconsistent spreadsheets (mixed category casing, missing values, outlier spikes) before they can even run basic KPI checks or write reports.

**Autonomous BI Agent** automates this workflow in a single interface:
- **Non-destructive data audit:** Flags formatting inconsistencies and anomalies (`audit_flag`) while preserving all original rows.
- **Automated analysis:** Computes core KPIs, trends, and statistical anomalies with interactive charts.
- **Actionable outputs:** Exports cleaned datasets (CSV/XLSX), audit logs, and structured Markdown reports straight to an Obsidian vault.
- **Privacy-first option:** Supports fully offline execution via local Ollama so sensitive business data never leaves the machine.

## Architecture

```mermaid
flowchart TD
    U["User / Streamlit UI (app.py)"] -->|Upload CSV/XLSX & Query| A["Agent Orchestrator (agent.py)"]
    A -->|LLM Request| L{"Model Provider"}
    L -->|Cloud| G["Gemini API / OpenRouter (BYOK)"]
    L -->|Local / Offline| O["Ollama (llama3.1:8b)"]

    A -->|Tool Calls| T["tools.py: Profiling, Cleanup, KPI & Anomaly Analysis"]
    A -->|Bridge Modules| B["Integrations: Excel, Google Sheets, Obsidian, Telegram"]

    T -->|Live Trace| S["st.status & Audit Log"]
    B -->|Auto .md Export| V[("Obsidian Vault")]
    T -->|Exports| F[("outputs/")]
    S --> U
```

## Stack and structure

- **UI:** Streamlit in `app.py`
- **Agent:** `agent.py` coordinates model calls and tools; `tools.py` implements data profiling, cleanup, analysis, and report generation.
- **Models:** Ollama through an OpenAI-compatible local endpoint, Gemini, or a provider/model/API key entered in the UI (BYOK, including OpenRouter).
- **Integrations:** Separate bridge modules handle Excel, Google Sheets, Obsidian, and Telegram.

Generated reports and temporary analysis outputs are written under `outputs/`.

## Quick start

Run the launcher from the project root (Requires Python 3.10+):
- **Windows:** double-click `start.bat`
- **macOS/Linux:** run `./start.sh` (if needed, first run `chmod +x start.sh`)

The launchers create a virtual environment and install `requirements.txt` when needed, then start the app at `http://127.0.0.1:8501`. If `.env` does not exist, the launcher copies `.env.example`; edit `.env` before launch to configure optional services.

## Model setup

For the fastest setup, add a Gemini API key to `.env` and choose the built-in Gemini provider in the app. A Gemini Flash model is a good starting point:

```dotenv
GEMINI_API_KEY=your_key
```

For free local, offline use, install [Ollama](https://ollama.com), download the default model with `ollama pull llama3.1:8b`, and choose Local Ollama in the app. The launchers start `ollama serve` when Ollama is installed; model downloads are a one-time separate step. Dataset contents stay on the machine in local mode. Choosing a cloud provider sends the data to that provider.

## Optional configuration

All entries in `.env.example` are empty placeholders. Leave unused settings blank.

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Built-in Gemini provider; also selects Gemini for the Telegram bot when configured. |
| `TELEGRAM_BOT_TOKEN` | Enables the optional Telegram bot in the launcher. |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Path to a Google service-account JSON file for Google Sheets access. |
| `OBSIDIAN_VAULT_PATH` | Vault path for Obsidian report export; defaults to `./obsidian_vault`. |
| `BI_ENABLE_PNG_EXPORT` | Set to `1` to enable optional Kaleido PNG rendering. |

OpenRouter and other BYOK credentials are entered in the app's provider controls; they are not read from `.env`.

## Challenges & Where I Got Stuck

- **Real-time agent observability:** Originally, `st.spinner` hid intermediate reasoning and tool calls behind a generic loading indicator. I added an `on_step` callback connected to Streamlit's `st.status` container so each tool invocation streams live to the UI.
- **Obsidian write safety & vault path mismatch:** Allowing the chat agent to write directly to disk from free-form prompts was unreliable, and default output folders did not always match the user's active Obsidian vault. I kept the chat agent read-only for analysis and moved Markdown export to a controlled sidebar configuration (`OBSIDIAN_VAULT_PATH`) with an auto-export toggle and a vault preview button.
- **Gemini Free Tier rate limits (TPM/RPM):** Sending full dataset context alongside growing chat histories pushed input usage past 4,000 tokens per request, creating `429 Rate Limit` risks during consecutive queries. I mitigated this by adding a one-click "New Chat" session reset, BYOK/backup API key support, and local Ollama fallback.
