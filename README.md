

## Stack and structure

- **UI:** Streamlit in `app.py`
- **Agent:** `agent.py` coordinates model calls and tools; `tools.py` implements data profiling, cleanup, analysis, and report generation.
- **Models:** Ollama through an OpenAI-compatible local endpoint, Gemini, or a provider/model/API key entered in the UI (BYOK, including OpenRouter).
- **Integrations:** Separate bridge modules handle Excel, Google Sheets, Obsidian, and Telegram.

Generated reports and temporary analysis outputs are written under `outputs/`.

## Quick start

Run the launcher from the project root:(Requires Python 3.10+)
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
