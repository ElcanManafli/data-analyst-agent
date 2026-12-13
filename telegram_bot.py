import asyncio
import json
import logging
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from telegram import InputFile, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from agent import (
    DEFAULT_TASK,
    PROJECT_ROOT,
    PROVIDER_ENV_GEMINI,
    PROVIDER_LOCAL,
    is_configured_secret,
    run_bi_agent,
)
from tools import DEFAULT_CLEANED, OUTPUT_DIR, analyze_kpis_and_anomalies

DATA_DIR = PROJECT_ROOT / "data"
MAX_UPLOAD_BYTES = 2 * 1024**3
PROCESS_LOCK = asyncio.Lock()
OUTPUT_ARTIFACTS = (
    DEFAULT_CLEANED,
    OUTPUT_DIR / "final_report.md",
    OUTPUT_DIR / "executive_report.xlsx",
    OUTPUT_DIR / "dashboard.html",
)

load_dotenv(PROJECT_ROOT / ".env")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOGGER = logging.getLogger(__name__)


def _selected_provider() -> str:
    return (
        PROVIDER_ENV_GEMINI
        if is_configured_secret(os.getenv("GEMINI_API_KEY", ""))
        else PROVIDER_LOCAL
    )


def _successful_report_step(trace: list[dict]) -> bool:
    for step in trace:
        if step.get("name") != "generate_bi_outputs":
            continue
        preview = step.get("result_preview", "")
        if re.match(r'\s*\{\s*"status"\s*:\s*"success"', preview):
            return True
    return False


def _summary_text(trace: list[dict], analysis: dict, provider_mode: str) -> str:
    skills = [
        step.get("arguments", {}).get("skill_name", step.get("name", "unknown"))
        for step in trace
        if step.get("type") == "skill_loaded"
    ]
    tools = [step.get("name", "unknown") for step in trace if step.get("type") == "tool_call"]
    kpis = analysis.get("kpis") or {}
    anomaly_rows = analysis.get("anomalies") or []
    anomaly_text = (
        "\n".join(
            f"- {item.get('date')}: {item.get('value', item.get('revenue', 0)):,.2f} "
            f"({item.get('direction', 'anomaly')})"
            for item in anomaly_rows[:3]
        )
        if anomaly_rows
        else "No anomalous days detected."
    )
    mode_text = "Built-in Gemini API (.env)" if provider_mode == PROVIDER_ENV_GEMINI else "Local Ollama"
    metric_name = kpis.get("primary_metric_column") or "Primary metric"
    return (
        f"Analysis complete via {mode_text}.\n"
        f"Skills loaded ({len(skills)}): {', '.join(skills) or 'none'}\n"
        f"Python tools called ({len(tools)}): {', '.join(tools) or 'none'}\n\n"
        f"{metric_name} total: {kpis.get('primary_metric_total', 0) or 0:,.2f} | "
        f"Mean: {kpis.get('primary_metric_mean', 0) or 0:,.2f}\n"
        f"Rows: {kpis.get('order_count', 0)} | "
        f"Top group ({analysis.get('primary_breakdown_column') or 'N/A'}): "
        f"{(kpis.get('top_category') or {}).get('name', 'N/A')}\n"
        f"Anomalies:\n{anomaly_text}"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "Welcome to the Autonomous Data & BI Analyst Bot. Send a .csv or .xlsx file to "
            "profile, clean, calculate KPIs, detect anomalies, and generate a report. "
            "The bot uses local Ollama unless GEMINI_API_KEY is configured in the project .env; "
            "when Gemini is selected, dataset contents are sent to Google."
        )


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.document:
        return

    document = update.message.document
    suffix = Path(document.file_name or "").suffix.lower()
    if suffix not in (".csv", ".xlsx"):
        await update.message.reply_text("Please send a .csv or .xlsx file.")
        return
    if document.file_size and document.file_size > MAX_UPLOAD_BYTES:
        await update.message.reply_text("This file exceeds the 2 GB upload limit.")
        return

    upload_path = DATA_DIR / ("telegram_upload.csv" if suffix == ".csv" else "telegram_upload.xlsx")
    provider_mode = _selected_provider()
    trace: list[dict] = []

    async with PROCESS_LOCK:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            telegram_file = await context.bot.get_file(document.file_id)
            await telegram_file.download_to_drive(custom_path=upload_path)
            await update.message.reply_text("File received. Running the local BI workflow...")
            _answer, trace = await asyncio.to_thread(
                run_bi_agent,
                DEFAULT_TASK,
                str(upload_path),
                model_name=None if provider_mode == PROVIDER_ENV_GEMINI else "llama3.1:8b",
                provider_mode=provider_mode,
                trace_callback=trace.append,
            )
            if not _successful_report_step(trace):
                await update.message.reply_text(
                    "The analysis did not generate all outputs. Please check the configured provider and try again."
                )
                LOGGER.warning("BI run did not generate a report; trace entries: %d", len(trace))
                return

            analysis = json.loads(analyze_kpis_and_anomalies(str(DEFAULT_CLEANED)))
            if analysis.get("status") != "success":
                await update.message.reply_text("Analysis completed, but KPI results could not be read.")
                return

            await update.message.reply_text(_summary_text(trace, analysis, provider_mode))
            for artifact in OUTPUT_ARTIFACTS:
                if not artifact.is_file():
                    await update.message.reply_text(f"Expected output is missing: {artifact.name}")
                    continue
                try:
                    with artifact.open("rb") as file_handle:
                        await update.message.reply_document(
                            document=InputFile(file_handle, filename=artifact.name),
                            caption=artifact.name,
                        )
                except Exception as exc:
                    LOGGER.error("Could not send %s (%s)", artifact.name, type(exc).__name__)
                    await update.message.reply_text(f"Could not send {artifact.name}; see the bot log.")
        except Exception as exc:
            LOGGER.error("Telegram document processing failed (%s)", type(exc).__name__)
            await update.message.reply_text(
                f"Could not process this document ({type(exc).__name__}). Check the local bot configuration and try again."
            )


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not is_configured_secret(token):
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Add it to the project .env file.")

    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    application.run_polling()


if __name__ == "__main__":
    main()
