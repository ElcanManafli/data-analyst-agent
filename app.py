import base64
import io
import json
import html
import inspect
import mimetypes
import os
import re
import tempfile
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv
from streamlit.components.v1 import html as components_html

from agent import (
    DEFAULT_TASK,
    OLLAMA_HEALTH_URL,
    PROVIDER_BYOK,
    PROVIDER_ENV_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_MODES,
    check_ollama_status,
    extract_task_instructions_from_image,
    generate_prompt_completion,
    gemini_model_options,
    is_configured_secret,
    run_bi_agent,
    run_chat_request,
)
from tools import (
    ANALYSIS_STATE_PATH,
    AUDIT_LOG_PATH,
    AUDIT_VERIFICATION_PATH,
    CHARTS_PATH,
    CUSTOM_CHART_PATH,
    DASHBOARD_PATH,
    DEFAULT_CLEANED,
    EXCEL_REPORT_PATH,
    PROJECT_ROOT,
    REPORT_PATH,
    SKILLS_DIR,
    _numeric_value,
    _read_dataframe,
    _resolve_columns,
)
from obsidian_agent import build_obsidian_markdown, list_vault_notes_via_mcp, save_report_via_mcp
from trace_logger import append_trace, trace_step
from file_action_agent import (
    execute_approved_plan,
    inspect_local_file,
    looks_like_file_action_request,
    propose_file_action_plan,
)
from prompt_creator_agent import generate_optimized_prompt
from excel_live_bridge import (
    check_live_excel,
    read_active_excel_sheet,
    read_all_active_excel_sheets,
    update_active_excel_sheet_inplace,
    write_df_to_new_live_sheet,
)
from sheets_live_bridge import read_google_sheet, write_df_to_google_sheet

LIVE_MODE_EXCEL = "Windows / macOS (Masaüstü Excel)"
LIVE_MODE_GOOGLE = "Linux / Bulud (Google Sheets)"

BUILTIN_DATA = PROJECT_ROOT / "data" / "dirty_sales.csv"
HISTORY_DIR = PROJECT_ROOT / "history"
SKILL_NAMES = ["data-profiling", "power-query-clean", "kpi-anomaly", "bi-dashboard", "adhoc-qa", "dynamic-analysis"]
load_dotenv(PROJECT_ROOT / ".env")

st.set_page_config(
    page_title="Avtonom BI Agent",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    :root {
        --canvas: #FFFFFF;
        --sidebar: #F8FAFC;
        --border: #E2E8F0;
        --text: #0F172A;
        --muted: #64748B;
        --primary: #0F172A;
        --primary-hover: #1E293B;
        --accent: #2563EB;
        --accent-soft: #EFF6FF;
        --success: #10B981;
        --danger: #EF4444;
    }
    html, body, [class*="css"] { font-family: Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    .stApp { background: var(--canvas); color: var(--text); }
    #MainMenu, footer, [data-testid="stDecoration"], [data-testid="stHeader"] { display: none !important; }
    .block-container { max-width: 960px; margin: 0 auto; padding: 26px 18px 48px; }
    [data-testid="stSidebar"] {
        min-width: 300px;
        max-width: 300px;
        background: var(--sidebar);
        border-right: 1px solid var(--border);
    }
    [data-testid="stSidebar"] .block-container { max-width: none; margin: 0; padding: 24px 18px 32px; }
    [data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 0.55rem; }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { margin-bottom: 0; }
    h1, h2, h3, h4, p, label, span, div { color: var(--text); }
    .app-topbar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
        min-height: 34px;
        margin-bottom: 14px;
    }
    .app-title { font-size: 18px; line-height: 1.2; font-weight: 700; letter-spacing: -0.02em; margin: 0; }
    .top-status {
        display: inline-flex;
        align-items: center;
        max-width: 360px;
        padding: 5px 10px;
        border: 1px solid var(--border);
        border-radius: 999px;
        background: var(--sidebar);
        color: var(--muted);
        font-size: 12px;
        font-weight: 600;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .top-status.active { background: var(--accent-soft); border-color: #BFDBFE; color: #1D4ED8; }
    .section-label {
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.08em;
        margin: 16px 0 7px;
        text-transform: uppercase;
        color: var(--muted) !important;
    }
    [data-testid="stMetric"], [data-testid="stChatMessage"], [data-testid="stVerticalBlockBorderWrapper"],
    [data-testid="stExpander"], [data-testid="stDataFrame"], [data-testid="stAlert"] {
        background: var(--canvas);
        border: 1px solid var(--border);
        border-radius: 10px;
    }
    [data-testid="stMetric"] { padding: 16px 18px; min-height: 108px; box-shadow: none; }
    [data-testid="stMetricLabel"], .stCaption, [data-testid="stCaptionContainer"] { color: var(--muted) !important; font-size: 12px; }
    [data-testid="stMetricValue"] { font-size: 24px; font-weight: 700; letter-spacing: -0.03em; }
    [data-baseweb="tab-list"] { gap: 20px; border-bottom: 1px solid var(--border); margin-bottom: 18px; }
    [data-baseweb="tab"] { color: var(--muted); font-weight: 600; font-size: 13px; padding: 9px 0 12px 0; }
    [aria-selected="true"][data-baseweb="tab"] { color: var(--text); border-bottom: 2px solid var(--accent); }
    .stButton > button, .stDownloadButton > button {
        border-radius: 10px;
        border: 1px solid var(--border);
        color: var(--text);
        background: var(--canvas);
        font-family: Inter, system-ui, sans-serif;
        font-weight: 500;
        min-height: 36px;
        transition: border-color 120ms ease, background 120ms ease, color 120ms ease;
    }
    .stButton > button:hover, .stDownloadButton > button:hover { border-color: #CBD5E1; background: var(--sidebar); }
    .stButton > button[kind="primary"] {
        background: var(--primary);
        border: 1px solid var(--primary);
        color: #FFFFFF !important;
        font-weight: 600;
    }
    .stButton > button[kind="primary"]:hover { background: var(--primary-hover); border-color: var(--primary-hover); color: #FFFFFF !important; }
    .stButton > button[kind="primary"] p,
    .stButton > button[kind="primary"] span,
    .stButton > button[kind="primary"] div { color: #FFFFFF !important; }
    .history-active { display: none; }
    [data-testid="stSidebar"] .history-active + [data-testid="stButton"] > button {
        background: var(--accent-soft) !important;
        border-color: #BFDBFE !important;
        color: var(--accent) !important;
    }
    [data-testid="stSidebar"] .history-active + [data-testid="stButton"] > button p,
    [data-testid="stSidebar"] .history-active + [data-testid="stButton"] > button span,
    [data-testid="stSidebar"] .history-active + [data-testid="stButton"] > button div { color: var(--accent) !important; }
    .history-delete > button {
        min-height: 34px;
        padding: 0 8px;
        color: var(--muted) !important;
        background: transparent !important;
        border-color: transparent !important;
        font-size: 15px;
    }
    .history-delete > button:hover { color: var(--danger) !important; border-color: #FECACA !important; background: #FEF2F2 !important; }
    .settings-footer { margin-top: 8px; color: var(--muted); font-size: 11px; }
    .settings-footer .dot { color: var(--success); margin-right: 5px; }
    .settings-footer .dot.offline { color: var(--danger); }
    [data-testid="stChatInput"] { border: 0; background: transparent; }
    [data-testid="stChatInput"] textarea {
        background: var(--canvas);
        border: 1px solid var(--border);
        border-radius: 10px;
        min-height: 56px;
        color: var(--text);
    }
    [data-testid="stSelectbox"], [data-testid="stMultiSelect"], [data-testid="stFileUploader"] { color: var(--text) !important; }
    [data-testid="stSelectbox"] > div, [data-testid="stMultiSelect"] > div, [data-baseweb="select"] > div {
        background: var(--canvas) !important;
        border: 1px solid var(--border) !important;
        border-radius: 10px !important;
        color: var(--text) !important;
    }
    [data-baseweb="select"] input, [data-baseweb="select"] input::placeholder,
    [data-baseweb="select"] span, [data-testid="stSelectbox"] label, [data-testid="stMultiSelect"] label {
        color: var(--text) !important;
        -webkit-text-fill-color: var(--text) !important;
    }
    [data-baseweb="select"] svg { color: var(--muted) !important; fill: var(--muted) !important; }
    [data-baseweb="popover"], [data-baseweb="menu"], [data-baseweb="option"] {
        background: var(--canvas) !important;
        color: var(--text) !important;
        border-color: var(--border) !important;
    }
    [data-baseweb="option"][aria-selected="true"] { background: var(--accent-soft) !important; color: var(--accent) !important; }
    [data-testid="stFileUploaderDropzone"] {
        background: var(--sidebar) !important;
        border: 1px solid var(--border) !important;
        border-radius: 10px !important;
        color: var(--text) !important;
    }
    [data-testid="stFileUploaderDropzone"] div,
    [data-testid="stFileUploaderDropzone"] small { color: var(--muted) !important; }
    [data-testid="stFileUploaderDropzone"] button {
        background: var(--canvas) !important;
        color: var(--text) !important;
        border: 1px solid var(--border) !important;
        border-radius: 10px !important;
        font-family: Inter, system-ui, sans-serif !important;
        font-weight: 500 !important;
    }
    [data-testid="stDataFrame"] { overflow: hidden; }
    [data-testid="stVerticalBlockBorderWrapper"] { border: 0; background: transparent; box-shadow: none; padding: 0; }
    .welcome-block { text-align: center; padding: 30px 16px 18px; }
    .welcome-title { font-size: 25px; font-weight: 700; letter-spacing: -0.03em; margin: 0 0 6px; }
    .welcome-subtitle { color: var(--muted); font-size: 13px; margin: 0 auto 24px; max-width: 620px; }
    .starter-card {
        height: 100%;
        min-height: 92px;
        padding: 13px;
        border: 1px solid var(--border);
        border-radius: 10px;
        background: var(--canvas);
    }
    .starter-card-title { font-size: 13px; font-weight: 600; line-height: 1.4; }
    .starter-card-sub { margin-top: 6px; color: var(--muted); font-size: 11px; }
    .status-pill {
        display: inline-flex;
        align-items: center;
        height: 24px;
        border-radius: 999px;
        padding: 0 9px;
        font-size: 12px;
        font-weight: 700;
        margin: 6px 0;
    }
    .status-pill.online { background: #ECFDF5; color: var(--success); }
    .status-pill.offline { background: #FEF2F2; color: var(--danger); }
    .dataset-pill {
        display: inline-block;
        max-width: 100%;
        padding: 6px 10px;
        margin: 2px 0 10px;
        background: var(--accent-soft);
        border: 1px solid #BFDBFE;
        border-radius: 999px;
        color: #1D4ED8;
        font-size: 12px;
        line-height: 1.35;
    }
    .executive-card, .prompt-card, .export-card, .inplace-card {
        background: var(--canvas);
        border: 1px solid var(--border);
        border-radius: 10px;
        padding: 16px 18px;
        margin: 14px 0;
    }
    .prompt-card h3 { margin: 0 0 4px; font-size: 15px; font-weight: 700; }
    .prompt-subtitle { color: var(--muted); font-size: 12px; margin: 0 0 10px; }
    .chat-heading { font-size: 15px; font-weight: 700; margin: 4px 0 10px; }
    .stop-button > button {
        background: #FFFBEB !important;
        border: 1px solid #F59E0B !important;
        color: #B45309 !important;
        font-size: 12px;
        min-height: 32px;
        height: 32px;
    }
    .stop-button > button:hover { background: #FEF3C7 !important; border-color: #D97706 !important; }
    .hitl-card-marker {
        border: 1px solid var(--border);
        border-radius: 10px;
        background: var(--canvas);
        overflow: hidden;
        margin: 14px 0 8px;
    }
    .hitl-card-header {
        background: var(--accent-soft);
        border-bottom: 1px solid var(--border);
        padding: 13px 16px;
        color: var(--text);
        font-size: 14px;
        font-weight: 700;
    }
    .hitl-card-body { padding: 14px 16px; color: var(--text); }
    .hitl-risk {
        display: inline-block;
        background: var(--sidebar);
        color: #334155;
        border: 1px solid var(--border);
        border-radius: 999px;
        padding: 3px 9px;
        font-size: 11px;
        font-weight: 600;
        margin-left: 8px;
    }
    .hitl-card-body ol { margin: 10px 0 0 20px; padding: 0; }
    .hitl-card-body li { color: #334155; margin: 5px 0; }
    [data-testid="stSidebar"] [data-testid="stTextInput"] input {
        background: var(--canvas);
        border: 1px solid var(--border);
        color: var(--text);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.session_state.setdefault("messages", [])
st.session_state.setdefault("provider_mode", PROVIDER_LOCAL)
st.session_state.setdefault("custom_provider", None)
st.session_state.setdefault("excel_report_bytes", None)
st.session_state.setdefault("uploaded_dataset_name", None)
st.session_state.setdefault("agent_traces", [])
st.session_state.setdefault("obsidian_markdown", None)
st.session_state.setdefault("obsidian_result", None)
st.session_state.setdefault("obsidian_auto_export", True)
st.session_state.setdefault("obsidian_notes", None)
st.session_state.setdefault("local_file_profile", None)
st.session_state.setdefault("pending_action_plan", None)
st.session_state.setdefault("file_action_result", None)
st.session_state.setdefault("file_action_notice", None)
st.session_state.setdefault("show_prompt_creator", True)
st.session_state.setdefault("prompt_creator_draft", "")
st.session_state.setdefault("generated_prompt", "")
st.session_state.setdefault("stop_requested", False)
st.session_state.setdefault("workflow_running", False)
st.session_state.setdefault("workflow_halted", False)
st.session_state.setdefault("live_excel_path", None)
st.session_state.setdefault("live_excel_info", None)
st.session_state.setdefault("live_excel_error", None)
st.session_state.setdefault("live_spreadsheet_mode", LIVE_MODE_EXCEL)
st.session_state.setdefault("google_sheet_url", "")
st.session_state.setdefault("google_credentials_path", os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", ""))
st.session_state.setdefault("live_google_path", None)
st.session_state.setdefault("live_google_info", None)
st.session_state.setdefault("live_google_error", None)
st.session_state.setdefault("active_dataframe", None)
st.session_state.setdefault("active_dataset_name", None)
st.session_state.setdefault("active_dataset_source", None)
st.session_state.setdefault("active_dataset_rows", 0)
st.session_state.setdefault("active_dataset_cols", 0)
st.session_state.setdefault("active_dataset_schema", [])
st.session_state.setdefault("active_dataset_path", None)
st.session_state.setdefault("active_dataset_source_path", None)
st.session_state.setdefault("all_sheets", {})
st.session_state.setdefault("df", None)
st.session_state.setdefault("active_dataset_sheet", None)
st.session_state.setdefault("active_dataset_sheet_count", 0)
st.session_state.setdefault("active_dataset_sheet_names", [])


def _request_stop():
    st.session_state.stop_requested = True


def _check_stop(stage):
    if not st.session_state.get("stop_requested"):
        return False
    st.session_state.stop_requested = False
    append_trace(
        st.session_state.agent_traces,
        "Orchestrator",
        "agent_stopped_by_user",
        "Streamlit_UI",
        "SKIPPED",
        0.0,
        f"{stage} mərhələsində əməliyyat dayandırıldı",
    )
    st.info("Agent əməliyyatı istifadəçi tərəfindən dayandırıldı.")
    return True


def _clear_active_dataset():
    st.session_state.active_dataframe = None
    st.session_state.active_dataset_name = None
    st.session_state.active_dataset_source = None
    st.session_state.active_dataset_rows = 0
    st.session_state.active_dataset_cols = 0
    st.session_state.active_dataset_schema = []
    st.session_state.active_dataset_path = None
    st.session_state.active_dataset_source_path = None
    st.session_state.all_sheets = {}
    st.session_state.df = None
    st.session_state.active_dataset_sheet = None
    st.session_state.active_dataset_sheet_count = 0
    st.session_state.active_dataset_sheet_names = []
    st.session_state.session_dataset = ""


def _set_active_dataset(frame, name, source, source_path=None, all_sheets=None):
    sheets = {}
    if isinstance(all_sheets, dict) and all_sheets:
        for sheet_name, sheet_frame in all_sheets.items():
            if not isinstance(sheet_frame, pd.DataFrame):
                continue
            cleaned = sheet_frame.dropna(how="all").dropna(axis=1, how="all")
            if cleaned.empty:
                continue
            sheets[str(sheet_name)] = cleaned.copy()
    if not sheets:
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("Aktiv cədvəl DataFrame olmalıdır.")
        sheets = {"Cədvəl": frame.copy()}
    sheet_names = list(sheets.keys())
    primary_name = sheet_names[0]
    normalized = sheets[primary_name].copy()
    active_dir = Path(tempfile.gettempdir()) / "autonomous_bi_agent_active"
    active_dir.mkdir(parents=True, exist_ok=True)
    active_path = active_dir / "active_dataset.csv"
    normalized.to_csv(active_path, index=False, encoding="utf-8-sig")
    dataset_name = str(name or "Dataset")
    source_label = str(source or "Məlumat")
    st.session_state.active_dataframe = normalized
    st.session_state.all_sheets = {sheet_name: sheets[sheet_name].copy() for sheet_name in sheet_names}
    st.session_state.df = normalized.copy()
    st.session_state.active_dataset_sheet = primary_name
    st.session_state.active_dataset_sheet_count = len(sheet_names)
    st.session_state.active_dataset_sheet_names = sheet_names
    st.session_state.active_dataset_name = dataset_name
    st.session_state.active_dataset_source = source_label
    st.session_state.active_dataset_rows = int(len(normalized.index))
    st.session_state.active_dataset_cols = int(len(normalized.columns))
    st.session_state.active_dataset_schema = [
        {"column": str(column), "dtype": str(normalized[column].dtype)}
        for column in normalized.columns
    ]
    st.session_state.active_dataset_path = str(active_path)
    st.session_state.active_dataset_source_path = str(source_path) if source_path else None
    st.session_state.session_dataset = dataset_name
    st.session_state.excel_report_bytes = None
    st.session_state.live_excel_info = None
    st.session_state.live_google_info = None
    st.session_state.live_excel_path = None
    st.session_state.live_google_path = None
    append_trace(
        st.session_state.agent_traces,
        "Orchestrator",
        "active_dataset_ready",
        "Streamlit_UI",
        "SUCCESS",
        0.0,
        f"{dataset_name} · {source_label} · {st.session_state.active_dataset_rows} sətir · {len(sheet_names)} vərəq",
    )
    return active_path


def _active_chat_data_path():
    active_path = st.session_state.get("active_dataset_path")
    if active_path and Path(active_path).exists():
        return str(active_path)
    return str(DEFAULT_CLEANED)


def _render_active_dataset_pill():
    name = st.session_state.get("active_dataset_name")
    if not name:
        st.caption("Başlamaq üçün soldan Excel faylı yükləyin və ya açıq Excel-ə qoşulun.")
        return
    source = st.session_state.get("active_dataset_source") or "Məlumat"
    rows = int(st.session_state.get("active_dataset_rows") or 0)
    cols = int(st.session_state.get("active_dataset_cols") or 0)
    sheet_names = [str(item) for item in (st.session_state.get("active_dataset_sheet_names") or [])]
    sheet_count = int(st.session_state.get("active_dataset_sheet_count") or len(sheet_names))
    if sheet_count > 1:
        visible_names = ", ".join(sheet_names[:6])
        if len(sheet_names) > 6:
            visible_names += f" və +{len(sheet_names) - 6}"
        text = (
            f"Aktiv fayl: {name} ({sheet_count} vərəq oxundu: {visible_names}) — "
            "İstənilən vərəq haqqında sualınızı yazın"
        )
    else:
        text = f"Aktiv cədvəl: {name} ({source} • {rows} sətir, {cols} sütun) — Bu fayl haqqında sualınızı yazın"
    st.markdown(f'<div class="dataset-pill">{html.escape(text)}</div>', unsafe_allow_html=True)


def _normalize_sheet_bundle(raw_sheets):
    sheets = {}
    for sheet_name, sheet_frame in (raw_sheets or {}).items():
        if not isinstance(sheet_frame, pd.DataFrame):
            continue
        cleaned = sheet_frame.dropna(how="all").dropna(axis=1, how="all")
        if cleaned.empty:
            continue
        sheets[str(sheet_name)] = cleaned
    if not sheets:
        raise ValueError("Faylda oxuna bilən vərəq yoxdur.")
    return sheets


def _read_sheet_bundle(source_path):
    path = Path(source_path)
    excel_suffixes = {".xls", ".xlsx", ".xlsm", ".xltx", ".xltm"}
    if path.suffix.lower() in excel_suffixes:
        try:
            return _normalize_sheet_bundle(pd.read_excel(path, sheet_name=None))
        except ImportError:
            pass
    frame, _ = _read_dataframe(str(path))
    return {"CSV": frame}


def _context_cell(value, limit=70):
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = re.sub(r"\s+", " ", str(value)).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 3)] + "..."


def _format_stat(value):
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return _context_cell(value, 24)


def build_multisheet_context(all_sheets):
    if not isinstance(all_sheets, dict) or not all_sheets:
        return ""
    lines = ["ÇOX VƏRƏQLİ İŞ KİTABI KONTEKSTİ (AI bütün vərəqləri görür):"]
    total_limit = 12000
    sheet_limit = 1800
    used = 0
    for sheet_name, sheet_frame in all_sheets.items():
        if not isinstance(sheet_frame, pd.DataFrame):
            continue
        rows = int(len(sheet_frame.index))
        cols = int(len(sheet_frame.columns))
        block = [f"Vərəq: {_context_cell(sheet_name, 80)} | {rows} sətir, {cols} sütun"]
        columns = ", ".join(_context_cell(column, 60) for column in sheet_frame.columns[:60])
        if cols > 60:
            columns += f" və +{cols - 60}"
        block.append(f"Sütunlar: {columns}")
        numeric_columns = [
            column
            for column in sheet_frame.columns
            if pd.api.types.is_numeric_dtype(sheet_frame[column])
        ][:8]
        stats = []
        for column in numeric_columns:
            try:
                series = pd.to_numeric(sheet_frame[column], errors="coerce").dropna()
            except Exception:
                continue
            if series.empty:
                continue
            stats.append(
                f"{_context_cell(column, 40)}: min={_format_stat(series.min())}, "
                f"max={_format_stat(series.max())}, orta={_format_stat(series.mean())}, "
                f"cəmi={_format_stat(series.sum())}"
            )
        if stats:
            block.append("Rəqəmsal statistikalar: " + "; ".join(stats))
        samples = []
        for values in sheet_frame.head(3).itertuples(index=False, name=None):
            samples.append({
                _context_cell(column, 60): _context_cell(value)
                for column, value in zip(sheet_frame.columns, values)
            })
        if samples:
            block.append("Nümunə sətirlər: " + json.dumps(samples, ensure_ascii=False))
        text = "\n".join(block)
        if len(text) > sheet_limit:
            text = text[: sheet_limit - 3] + "..."
        if used + len(text) > total_limit:
            break
        lines.append(text)
        used += len(text)
    if len(lines) == 1:
        return ""
    lines.append("Qeyd: Bütün vərəqlər eyni iş kitabına aiddir; sualları vərəq adı ilə də əlaqələndir.")
    return "\n\n".join(lines)


def _agent_progress_label(event):
    name = str(event.get("name") or "agent")
    tool_labels = {
        "profile_and_clean_data": "məlumatın profillənməsi",
        "analyze_kpis_and_anomalies": "KPI və anomaliyaların hesablanması",
        "generate_bi_outputs": "qrafik və hesabatların yaradılması",
        "query_dataframe": "məlumat sorğusu",
        "run_python_analysis": "xüsusi təhlil",
    }
    if name == "load_skill":
        return f"təlimat: {event.get('skill_name') or 'iş addımı'}"
    if name == "profile_and_clean_data":
        return "məlumatın profillənməsi" if event.get("mode") == "profile" else "məlumatın təmizlənməsi"
    return tool_labels.get(name, name)


def _write_agent_progress(status_container, step_lines, event):
    event_type = event.get("event")
    if event_type == "planning":
        line = f"🧭 Addım planlaşdırılır ({event.get('step_number')}/{event.get('total_steps')})"
    elif event_type == "planned":
        line = f"📋 Planlaşdırıldı: {_agent_progress_label(event)}"
    elif event_type == "tool_start":
        line = f"🔧 Alət çağırılır: {_agent_progress_label(event)}"
    elif event_type == "tool_finish":
        icon = "✅" if event.get("success") else "⚠️"
        line = f"{icon} Tamamlandı: {_agent_progress_label(event)}" if event.get("success") else f"{icon} Alət uğursuz oldu: {_agent_progress_label(event)}"
    elif event_type == "failed":
        line = "⚠️ Agent sorğunu tamamlaya bilmədi"
    elif event_type == "complete":
        line = "✅ Agent cavabı hazırdır"
    else:
        return
    if step_lines and step_lines[-1] == line:
        return
    step_lines.append(line)
    status_container.write(line)


def _load_uploaded_dataset(uploaded):
    if uploaded is None:
        return False
    try:
        upload_dir = Path(tempfile.gettempdir()) / "autonomous_bi_agent_uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        source_path = upload_dir / Path(uploaded.name).name
        source_path.write_bytes(uploaded.getvalue())
        sheets = _read_sheet_bundle(source_path)
        _set_active_dataset(next(iter(sheets.values())), uploaded.name, "Fayl", source_path, all_sheets=sheets)
    except Exception as exc:
        st.caption(f"Fayl oxunmadı: {exc}")
        return False
    return True


def _connect_live_excel():
    connect_step_lines = []
    with st.status("Agent işləyir...", expanded=True) as connect_status:
        def _on_step(event):
            _write_agent_progress(connect_status, connect_step_lines, event)

        _on_step({"event": "planning", "step_number": 1, "total_steps": 2})
        _on_step({"event": "tool_start", "name": "check_live_excel"})
        status = check_live_excel(st.session_state.agent_traces)
        connected = bool(status.get("connected"))
        _on_step({"event": "tool_finish", "name": "check_live_excel", "success": connected})
        if not connected:
            st.session_state.live_excel_info = None
            st.session_state.live_excel_error = status.get(
                "error",
                "Açıq Excel faylı tapılmadı. Zəhmət olmasa Microsoft Excel-də faylı açıb yenidən yoxlayın.",
            )
            connect_status.update(label="Agent uğursuz oldu", state="error", expanded=False)
            return False
        _on_step({"event": "tool_start", "name": "read_all_active_excel_sheets"})
        frame, all_sheets, info = read_all_active_excel_sheets(st.session_state.agent_traces)
        sheets_loaded = frame is not None and bool(all_sheets)
        _on_step({"event": "tool_finish", "name": "read_all_active_excel_sheets", "success": sheets_loaded})
        connect_status.update(
            label="Agent tamamlandı" if sheets_loaded else "Agent uğursuz oldu",
            state="complete" if sheets_loaded else "error",
            expanded=False,
        )
    st.session_state.live_excel_steps = connect_step_lines
    if frame is None or not all_sheets:
        st.session_state.live_excel_info = None
        st.session_state.live_excel_error = info.get("error", "Canlı Excel oxunmadı.")
        return False
    active_path = _set_active_dataset(
        frame,
        info.get("workbook_name") or "Canlı Excel",
        "Canlı Excel",
        all_sheets=all_sheets,
    )
    st.session_state.live_excel_path = str(active_path)
    st.session_state.live_excel_info = info
    st.session_state.live_excel_error = None
    return True


def _connect_google_sheet():
    connect_step_lines = []
    with st.status("Agent işləyir...", expanded=True) as connect_status:
        def _on_step(event):
            _write_agent_progress(connect_status, connect_step_lines, event)

        _on_step({"event": "planning", "step_number": 1, "total_steps": 1})
        _on_step({"event": "tool_start", "name": "read_google_sheet"})
        frame, info = read_google_sheet(
            st.session_state.get("google_sheet_url", ""),
            st.session_state.get("google_credentials_path", ""),
            None,
            st.session_state.agent_traces,
        )
        sheet_loaded = frame is not None
        _on_step({"event": "tool_finish", "name": "read_google_sheet", "success": sheet_loaded})
        connect_status.update(
            label="Agent tamamlandı" if sheet_loaded else "Agent uğursuz oldu",
            state="complete" if sheet_loaded else "error",
            expanded=False,
        )
    st.session_state.google_sheet_steps = connect_step_lines
    if frame is None:
        st.session_state.live_google_info = None
        st.session_state.live_google_error = info.get("error", "Google Sheet oxunmadı.")
        return False
    active_path = _set_active_dataset(frame, info.get("title") or "Google Sheet", "Google Sheets")
    st.session_state.live_google_path = str(active_path)
    st.session_state.live_google_info = info
    st.session_state.live_google_error = None
    return True


@st.cache_data(ttl=10)
def _status_cached(url):
    return check_ollama_status(url)


@st.cache_data(ttl=600)
def _model_options_cached(api_key=None):
    options, error = gemini_model_options(api_key)
    return options, error


def _read_json(path, default=None):
    if not path.exists():
        return default if default is not None else {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default if default is not None else {}


def _relative_path(path):
    try:
        return str(Path(path).resolve().relative_to(PROJECT_ROOT)).replace("\\", "/")
    except (OSError, ValueError):
        return str(path)


def _new_session_id():
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


def _serialize_messages_for_history(messages):
    serialized = []
    for message in messages:
        item = dict(message)
        if isinstance(item.get("images"), list):
            item["images"] = [
                {
                    **image,
                    "bytes": base64.b64encode(image["bytes"]).decode("ascii"),
                    "bytes_encoding": "base64",
                }
                for image in item["images"]
            ]
        serialized.append(item)
    return serialized


def _restore_message_images(messages):
    restored = []
    for message in messages:
        item = dict(message)
        if isinstance(item.get("images"), list):
            images = []
            for image in item["images"]:
                attachment = dict(image)
                if attachment.pop("bytes_encoding", None) == "base64":
                    attachment["bytes"] = base64.b64decode(attachment["bytes"], validate=True)
                images.append(attachment)
            item["images"] = images
        restored.append(item)
    return restored


def _chat_image_mime(raw, declared=None, name=""):
    declared = str(declared or "").strip().lower()
    if declared.startswith("image/"):
        return declared
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    guessed = mimetypes.guess_type(name or "")[0]
    return guessed if guessed and guessed.startswith("image/") else "image/jpeg"


def _uploaded_chat_images(uploaded_files):
    images = []
    for uploaded_file in uploaded_files or []:
        raw = uploaded_file.getvalue()
        if not raw:
            continue
        name = getattr(uploaded_file, "name", "image")
        images.append({
            "bytes": raw,
            "mime": _chat_image_mime(raw, getattr(uploaded_file, "type", None), name),
            "name": name,
        })
    return images


def _reset_session():
    st.session_state.messages = []
    st.session_state.excel_report_bytes = None
    st.session_state.uploaded_dataset_name = None
    st.session_state.agent_traces = []
    st.session_state.obsidian_markdown = None
    st.session_state.obsidian_result = None
    st.session_state.pending_action_plan = None
    st.session_state.file_action_result = None
    st.session_state.stop_requested = False
    st.session_state.workflow_running = False
    st.session_state.workflow_halted = False
    st.session_state.live_excel_path = None
    st.session_state.live_excel_info = None
    st.session_state.live_excel_error = None
    st.session_state.live_google_path = None
    st.session_state.live_google_info = None
    st.session_state.live_google_error = None
    _clear_active_dataset()
    st.session_state.session_id = _new_session_id()
    st.session_state.session_title = "Yeni analiz"
    st.session_state.session_dataset = ""
    st.session_state.session_started_at = datetime.now(timezone.utc).isoformat()


def _session_title(messages):
    first_user = next((item.get("content", "") for item in messages if item.get("role") == "user"), "")
    text = " ".join(str(first_user).split())
    return (text[:67] + "..." if len(text) > 67 else text) or "Yeni analiz"


def _history_files():
    if not HISTORY_DIR.exists():
        return []
    sessions = []
    for path in HISTORY_DIR.glob("*.json"):
        data = _read_json(path, None)
        if isinstance(data, dict) and isinstance(data.get("messages"), list):
            sessions.append((path, data))
    return sorted(sessions, key=lambda item: str(item[1].get("timestamp", "")), reverse=True)


def _generated_paths(outputs):
    paths = {}
    custom_chart = outputs.get("custom_chart") if isinstance(outputs, dict) else None
    if custom_chart and Path(custom_chart).exists():
        paths["custom_chart"] = _relative_path(custom_chart)
    for key, path in (
        ("charts_json", CHARTS_PATH),
        ("dashboard_html", DASHBOARD_PATH),
        ("final_report_md", REPORT_PATH),
        ("executive_report_xlsx", EXCEL_REPORT_PATH),
        ("analysis_state_csv", ANALYSIS_STATE_PATH),
    ):
        if path.exists():
            paths[key] = _relative_path(path)
    return paths


def _save_session():
    messages = st.session_state.messages
    if not messages:
        return
    generated_paths = {}
    for message in messages:
        if message.get("role") == "assistant" and message.get("outputs"):
            generated_paths.update(_generated_paths(message["outputs"]))
    payload = {
        "id": st.session_state.session_id,
        "title": _session_title(messages),
        "timestamp": st.session_state.session_started_at,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": st.session_state.session_dataset,
        "messages": _serialize_messages_for_history(messages),
        "generated_paths": generated_paths,
    }
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    path = HISTORY_DIR / f"{st.session_state.session_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_session(path):
    data = _read_json(path, None)
    if not isinstance(data, dict):
        st.error("Sessiya faylı oxunmadı.")
        return
    try:
        st.session_state.messages = _restore_message_images(data.get("messages") or [])
    except (KeyError, TypeError, ValueError) as exc:
        st.error(f"Sessiya şəkilləri oxunmadı: {exc}")
        return
    st.session_state.excel_report_bytes = None
    st.session_state.uploaded_dataset_name = None
    st.session_state.agent_traces = []
    st.session_state.obsidian_markdown = None
    st.session_state.obsidian_result = None
    st.session_state.pending_action_plan = None
    st.session_state.file_action_result = None
    st.session_state.stop_requested = False
    st.session_state.workflow_running = False
    st.session_state.workflow_halted = False
    st.session_state.live_excel_path = None
    st.session_state.live_excel_info = None
    st.session_state.live_excel_error = None
    st.session_state.live_google_path = None
    st.session_state.live_google_info = None
    st.session_state.live_google_error = None
    _clear_active_dataset()
    st.session_state.session_id = data.get("id") or path.stem
    st.session_state.session_title = data.get("title") or path.stem
    st.session_state.session_dataset = data.get("dataset") or ""
    st.session_state.session_started_at = data.get("timestamp") or datetime.now(timezone.utc).isoformat()
    st.rerun()


def _delete_session(history_path):
    try:
        Path(history_path).unlink(missing_ok=True)
    except OSError:
        pass
    if st.session_state.get("session_id") == Path(history_path).stem:
        _reset_session()


def _collect_outputs(payload=None, trace=None):
    verification = _read_json(AUDIT_VERIFICATION_PATH, {})
    charts = _read_json(CHARTS_PATH, {})
    chart_path = None
    payload_chart = payload.get("custom_chart") if isinstance(payload, dict) else None
    candidate = Path(payload_chart) if payload_chart else CUSTOM_CHART_PATH
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    if candidate.exists():
        chart_path = str(candidate)
    return {
        "payload": payload,
        "trace": trace or [],
        "verification": verification,
        "charts": charts,
        "custom_chart": chart_path,
        "audit_entries": max(0, _record_count(AUDIT_LOG_PATH) - 1) if AUDIT_LOG_PATH.exists() else 0,
    }


def _record_count(path):
    with path.open("r", encoding="utf-8", newline="") as handle:
        return sum(1 for _ in handle)


def _scalar(value):
    return value is None or isinstance(value, (str, int, float, bool))


def _slicer_frame(outputs):
    payload = outputs.get("payload") or {}
    result_frame_data = payload.get("result_df")
    if isinstance(result_frame_data, dict) and result_frame_data.get("rows"):
        return pd.DataFrame(result_frame_data["rows"]).copy()
    try:
        return _read_dataframe(DEFAULT_CLEANED)[0].copy()
    except (OSError, ValueError, KeyError):
        return pd.DataFrame()


def _kpi_items(outputs):
    items = []
    verification = outputs.get("verification") or {}
    frame = _slicer_frame(outputs)
    if verification.get("row_count_preserved") is True:
        items.append((
            "Qorunmuş sətirlər",
            f"{verification.get('rows_after', '?')} / {verification.get('rows_before', '?')}",
        ))
    elif not frame.empty:
        items.append(("Sətirlərin sayı", f"{len(frame):,}"))

    if not frame.empty:
        columns = _resolve_columns(frame)
        metric_column = columns.get("revenue")
        if metric_column is not None:
            values = frame[metric_column].map(_numeric_value).dropna()
            if not values.empty:
                items.append(("Əsas KPI", f"{values.sum():,.2f}"))

    charts = outputs.get("charts") or {}
    if "anomaly_count" in charts:
        items.append(("Anomaliyalar", charts.get("anomaly_count", 0)))
    if not frame.empty:
        completeness = 100 * (1 - int(frame.isna().sum().sum()) / max(frame.size, 1))
        items.append(("Məlumat doluluğu", f"{completeness:.1f}%"))
    return items[:4]


def _render_kpis(outputs):
    if not _has_real_outputs(outputs):
        st.markdown(
            '<div class="empty-state">Təhlilə başlamaq üçün dataset yükləyin və çatda tapşırıq yazın.</div>',
            unsafe_allow_html=True,
        )
        return
    items = _kpi_items(outputs)
    if not items:
        st.markdown(
            '<div class="empty-state">Təhlilə başlamaq üçün dataset yükləyin və çatda tapşırıq yazın.</div>',
            unsafe_allow_html=True,
        )
        return
    columns = st.columns(min(4, len(items)))
    for column, (label, value) in zip(columns, items):
        with column:
            st.metric(str(label), str(value))


def _style_figure(figure):
    figure.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, sans-serif", "color": "#0F172A", "size": 12},
        colorway=["#2563EB", "#0F172A"],
        margin={"l": 18, "r": 18, "t": 54, "b": 18},
        hoverlabel={"bgcolor": "#FFFFFF", "bordercolor": "#E2E8F0", "font": {"family": "Inter, sans-serif", "color": "#0F172A"}},
    )
    figure.update_xaxes(gridcolor="#E2E8F0", zerolinecolor="#E2E8F0", showgrid=True)
    figure.update_yaxes(gridcolor="#E2E8F0", zerolinecolor="#E2E8F0", showgrid=True)
    for index, trace in enumerate(figure.data):
        color = ("#2563EB", "#0F172A")[index % 2]
        if getattr(trace, "marker", None) is not None:
            trace.marker.color = color
        if getattr(trace, "line", None) is not None:
            trace.line.color = color
    return figure


def _render_charts(outputs, render_id):
    if not _has_report_outputs(outputs):
        return
    custom_chart = outputs.get("custom_chart")
    if custom_chart and Path(custom_chart).exists():
        figure = _read_json(Path(custom_chart), None)
        if figure is not None:
            st.plotly_chart(
                _style_figure(go.Figure(figure)),
                use_container_width=True,
                key=f"custom_chart_{render_id}",
            )
            return
    figures = (outputs.get("charts") or {}).get("figures") or {}
    chart_items = list(figures.items())
    trend = next(
        ((name, figure) for name, figure in chart_items if "trend" in name or "time" in name),
        None,
    )
    if trend:
        st.plotly_chart(
            _style_figure(go.Figure(trend[1])),
            use_container_width=True,
            key=f"standard_{render_id}_{trend[0]}",
        )
        chart_items.remove(trend)
    if chart_items:
        columns = st.columns(min(2, len(chart_items)))
        for index, (name, figure) in enumerate(chart_items):
            with columns[index % len(columns)]:
                st.plotly_chart(
                    _style_figure(go.Figure(figure)),
                    use_container_width=True,
                    key=f"standard_{render_id}_{name}",
                )


def _render_slicer(outputs, render_id):
    if not _has_real_outputs(outputs):
        return
    frame = _slicer_frame(outputs)
    if frame.empty:
        return
    categorical = [
        column
        for column in frame.columns
        if frame[column].dtype == object or str(frame[column].dtype).startswith("category")
    ]
    priority = [column for column in ("currency", "city", "category", "product") if column in categorical]
    options = priority + [column for column in categorical if column not in priority]
    options = [column for column in options if 1 < frame[column].nunique(dropna=True) <= 60]
    if not options:
        return
    st.markdown("#### Filtr (Slicer)")
    selected_column = st.selectbox("Sütun", options, key=f"slicer_column_{render_id}")
    selected_values = st.multiselect(
        f"{selected_column} dəyərləri",
        options=sorted(frame[selected_column].dropna().astype(str).unique().tolist()),
        key=f"slicer_values_{render_id}",
    )
    filtered = frame.copy()
    if selected_values:
        filtered = filtered[filtered[selected_column].astype(str).isin(selected_values)]
    st.caption(f"Görünən sətirlər: **{len(filtered)} / {len(frame)}**")
    numeric_columns = _resolve_columns(filtered).get("numeric_columns", [])
    if numeric_columns and not filtered.empty:
        metric = _resolve_columns(filtered).get("revenue") or numeric_columns[0]
        chart_frame = filtered[[selected_column]].copy()
        chart_frame["__kpi_value"] = filtered[metric].map(_numeric_value)
        chart_frame = chart_frame.dropna(subset=["__kpi_value"])
        grouped = (
            chart_frame.groupby(selected_column, dropna=False)["__kpi_value"]
            .sum()
            .nlargest(20)
            .reset_index()
        )
        chart = px.bar(
            grouped,
            x=selected_column,
            y="__kpi_value",
            title=f"{selected_column} üzrə əsas KPI",
            labels={"__kpi_value": "KPI", selected_column: selected_column},
        )
        st.plotly_chart(
            _style_figure(chart),
            use_container_width=True,
            key=f"slicer_chart_{render_id}",
        )
    else:
        st.caption("Bu dataset üçün filtrlənən rəqəm göstəricisi tapılmadı.")


def _render_trace(outputs, render_id):
    trace = outputs.get("trace") or []
    if not trace:
        return
    with st.expander("Agent icra izi", expanded=False):
        for index, step in enumerate(trace, start=1):
            st.caption(f"{index:02d} · {step.get('type', 'addım')} · {step.get('name', 'unknown')}")
            if step.get("arguments"):
                st.json(step["arguments"])
            st.code(str(step.get("result") or step.get("result_preview", "")), language="markdown")


def _render_chat_downloads(message, render_id, message_index):
    if not isinstance(message.get("outputs"), dict):
        return
    has_cleaned_data = DEFAULT_CLEANED.is_file()
    has_audit_log = AUDIT_LOG_PATH.is_file()
    if not has_cleaned_data and not has_audit_log:
        return

    column_count = (2 if has_cleaned_data else 0) + (1 if has_audit_log else 0)
    columns = st.columns(column_count)
    column_index = 0
    if has_cleaned_data:
        try:
            cleaned_csv = DEFAULT_CLEANED.read_bytes()
        except OSError as exc:
            columns[column_index].error(f"Təmiz CSV oxunmadı: {exc}")
        else:
            columns[column_index].download_button(
                "Təmiz Datanı Endir (CSV)",
                data=cleaned_csv,
                file_name="cleaned_data.csv",
                mime="text/csv",
                key=f"chat_cleaned_csv_{render_id}_{message_index}",
                use_container_width=True,
            )
        column_index += 1
        try:
            cleaned, _ = _read_dataframe(DEFAULT_CLEANED)
            workbook = io.BytesIO()
            with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
                cleaned.to_excel(writer, sheet_name="Cleaned_Data", index=False)
            columns[column_index].download_button(
                "Təmiz Datanı Endir (XLSX)",
                data=workbook.getvalue(),
                file_name="cleaned_data.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"chat_cleaned_xlsx_{render_id}_{message_index}",
                use_container_width=True,
            )
        except (ImportError, OSError, ValueError, KeyError, pd.errors.ParserError) as exc:
            columns[column_index].error(f"Təmiz data XLSX formatında hazırlana bilmədi: {exc}")
        column_index += 1
    if has_audit_log:
        try:
            audit_csv = AUDIT_LOG_PATH.read_bytes()
        except OSError as exc:
            columns[column_index].error(f"Audit Log oxunmadı: {exc}")
        else:
            columns[column_index].download_button(
                "Audit Log-u Endir (CSV)",
                data=audit_csv,
                file_name="audit_log.csv",
                mime="text/csv",
                key=f"chat_audit_csv_{render_id}_{message_index}",
                use_container_width=True,
            )


def _persisted_dataframe_path(outputs):
    trace = outputs.get("trace") if isinstance(outputs, dict) else None
    for step in reversed(trace or []):
        if not isinstance(step, dict) or step.get("name") != "run_python_analysis":
            continue
        result = step.get("result")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except (TypeError, ValueError):
                continue
        if not isinstance(result, dict) or result.get("status") != "success":
            continue
        raw_path = str(result.get("persisted_dataframe") or "").strip()
        if not raw_path:
            continue
        path = Path(raw_path)
        if not path.is_absolute():
            path = (PROJECT_ROOT / path).resolve()
        if path.is_file():
            return path
    return None


def _dataframe_excel_bytes(frame, sheet_name="Data"):
    workbook = io.BytesIO()
    with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name=sheet_name, index=False)
    return workbook.getvalue()


def _render_persisted_dataframe(outputs, render_id, key_prefix="summary"):
    path = _persisted_dataframe_path(outputs)
    if path is None:
        return
    try:
        frame, _ = _read_dataframe(path)
    except (OSError, ValueError, KeyError, pd.errors.ParserError) as exc:
        st.error(f"Hesablanmış DataFrame oxunmadı: {exc}")
        return
    if frame.empty:
        return

    cleaned_columns = set()
    try:
        cleaned_columns = set(_read_dataframe(DEFAULT_CLEANED)[0].columns)
    except (OSError, ValueError, KeyError):
        pass
    new_columns = [str(column) for column in frame.columns if column not in cleaned_columns]

    st.markdown('<div class="section-label">Hesablanmış DataFrame</div>', unsafe_allow_html=True)
    with st.expander("Yeni hesablanmış sütunlara bax", expanded=True):
        caption = (
            f"{_relative_path(path)} • {len(frame.index):,} sətir, "
            f"{len(frame.columns):,} sütun"
        )
        if new_columns:
            caption += " • Yeni sütunlar: " + ", ".join(new_columns)
        st.caption(caption)
        st.dataframe(
            frame.head(100),
            use_container_width=True,
            height=320,
            hide_index=True,
        )
        if len(frame.index) > 100:
            st.caption("İlk 100 sətir göstərilir; tam data endirmədə mövcuddur.")

        csv_column, excel_column = st.columns(2, gap="small")
        try:
            csv_bytes = path.read_bytes()
        except OSError as exc:
            csv_column.error(f"Hesablanmış CSV oxunmadı: {exc}")
        else:
            csv_column.download_button(
                "Hesablanmış Datanı Endir (CSV)",
                data=csv_bytes,
                file_name=path.name,
                mime="text/csv",
                key=f"persisted_csv_{key_prefix}_{render_id}",
                use_container_width=True,
            )
        try:
            excel_bytes = _dataframe_excel_bytes(frame, "Analysis_State")
        except (ImportError, OSError, ValueError) as exc:
            excel_column.error(f"Hesablanmış data XLSX formatında hazırlana bilmədi: {exc}")
        else:
            excel_column.download_button(
                "Hesablanmış Datanı Endir (XLSX)",
                data=excel_bytes,
                file_name=f"{path.stem}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"persisted_xlsx_{key_prefix}_{render_id}",
                use_container_width=True,
            )


def _pending_obsidian_request(payload, trace=None):
    candidates = []
    if isinstance(payload, dict) and payload.get("approval_required"):
        candidates.append(payload)
    for step in reversed(trace or []):
        if step.get("name") == "save_to_obsidian":
            candidates.append(step.get("arguments") or {})
            break
    for candidate in candidates:
        title = str(candidate.get("title") or "").strip()
        content = str(candidate.get("content") or "").strip()
        if title and content:
            return {"title": title, "content": content}
    return None


def _render_pending_obsidian_approval(message, render_id, message_index):
    pending = message.get("pending_obsidian_note")
    if not isinstance(pending, dict):
        return
    st.warning(f"Obsidian-da qeyd yaratmaq üçün təsdiq gözlənilir: {pending['title']}")
    with st.expander("Qeyd məzmununa bax", expanded=False):
        st.code(pending["content"], language="markdown")
    if st.button(
        "Approve & Save to Obsidian",
        type="primary",
        key=f"approve_obsidian_{render_id}_{message_index}",
    ):
        result = _save_approved_obsidian_note(message, pending)
        if result.get("status") == "success":
            st.rerun()
        else:
            st.error(f"Obsidian qeydi saxlanmadı: {result.get('error', 'Naməlum xəta')}")


def _render_technical_audit(outputs, render_id):
    traces = st.session_state.agent_traces
    st.markdown("### Agent Trace & Observability")
    total_duration = sum(float(item.get("duration_ms", 0.0)) for item in traces)
    mcp_transport = "MCP_STDIO"
    for item in reversed(traces):
        if item.get("transport") in ("MCP_STDIO", "LOCAL_FALLBACK"):
            mcp_transport = item["transport"]
            break
    trace_columns = st.columns(3)
    with trace_columns[0]:
        st.metric("Ümumi Addım", len(traces))
    with trace_columns[1]:
        st.metric("Ümumi Müddət (ms)", f"{total_duration:.1f}")
    with trace_columns[2]:
        st.metric("MCP Statusu", mcp_transport)

    if traces:
        trace_frame = pd.DataFrame([
            {
                "Addım": item.get("step_id"),
                "Vaxt": item.get("timestamp"),
                "Agent": item.get("agent"),
                "Əməliyyat": item.get("action"),
                "Kanal": item.get("transport"),
                "Status": item.get("status"),
                "Müddət (ms)": item.get("duration_ms"),
                "Detal": item.get("details"),
            }
            for item in traces
        ])
        st.dataframe(trace_frame, use_container_width=True, hide_index=True, height=250)
    else:
        st.caption("Hələ agent izləri yoxdur.")

    obsidian_markdown = st.session_state.obsidian_markdown
    if obsidian_markdown:
        with st.expander("Son Obsidian Qeydi (Markdown Önizləmə)", expanded=False):
            st.code(obsidian_markdown, language="markdown")

    if not _has_real_outputs(outputs):
        st.info("Texniki audit məlumatları təhlildən sonra görünəcək.")
        return

    st.subheader("Audit Flag bölgüsü")
    frame = _slicer_frame(outputs)
    verification = outputs.get("verification") or {}
    flag_column = verification.get("audit_flag_column")
    if flag_column not in frame.columns:
        flag_column = next(
            (column for column in frame.columns if str(column).lower().startswith("audit_flag")),
            None,
        )
    if flag_column is not None:
        counts = (
            frame[flag_column]
            .fillna("CLEAN")
            .astype(str)
            .map(lambda value: [flag for flag in value.split("|") if flag] or ["CLEAN"])
            .explode()
            .value_counts()
        )
        if counts.empty:
            st.caption("Audit Flag qeydi yoxdur.")
        else:
            st.dataframe(
                counts.rename_axis("Audit Flag").reset_index(name="Sətir sayı"),
                use_container_width=True,
                hide_index=True,
            )
    else:
        st.caption("Audit Flag sütunu tapılmadı.")

    st.subheader("Audit_Jurnali")
    if AUDIT_LOG_PATH.exists():
        try:
            audit_log = pd.read_csv(AUDIT_LOG_PATH, keep_default_na=False)
            st.dataframe(audit_log.head(500), use_container_width=True, height=300, hide_index=True)
            st.download_button(
                "Audit_Jurnali CSV-ni endir",
                data=AUDIT_LOG_PATH.read_bytes(),
                file_name="audit_log.csv",
                mime="text/csv",
                key=f"audit_download_{render_id}",
            )
        except (OSError, ValueError, pd.errors.ParserError) as exc:
            st.error(f"Audit_Jurnali oxunmadı: {exc}")
    else:
        st.caption("Audit_Jurnali hələ yaradılmayıb.")

    st.subheader("Temizlenmis_Data")
    if DEFAULT_CLEANED.exists():
        try:
            cleaned = _read_dataframe(DEFAULT_CLEANED)[0]
            st.dataframe(cleaned.head(100), use_container_width=True, height=320, hide_index=True)
            st.download_button(
                "Standartlaşdırılmış CSV-ni endir",
                data=DEFAULT_CLEANED.read_bytes(),
                file_name="cleaned_data.csv",
                mime="text/csv",
                key=f"cleaned_download_{render_id}",
            )
        except (OSError, ValueError, KeyError) as exc:
            st.error(f"Temizlenmis_Data oxunmadı: {exc}")
    else:
        st.caption("Temizlenmis_Data hələ yaradılmayıb.")

    _render_trace(outputs, render_id)


def _latest_outputs():
    for message in reversed(st.session_state.messages):
        if message.get("role") == "assistant" and isinstance(message.get("outputs"), dict):
            return message["outputs"]
    return {}


def _has_real_outputs(outputs):
    if not isinstance(outputs, dict):
        return False
    verification = outputs.get("verification") or {}
    payload = outputs.get("payload") or {}
    charts = outputs.get("charts") or {}
    return bool(
        verification
        or payload
        or charts.get("figures")
        or outputs.get("custom_chart")
    )


def _has_report_outputs(outputs):
    if not isinstance(outputs, dict):
        return False
    charts = outputs.get("charts") or {}
    return bool(
        outputs.get("verification")
        or charts.get("figures")
        or outputs.get("custom_chart")
    )


_SUMMARY_SLOP_PHRASES = (
    "əlbəttə",
    "analiz etdim",
    "aşağıda",
    "nəticə olaraq",
    "diqqət yetirmək",
    "qeyd etmək lazımdır",
    "ümumiyyətlə",
)
_SUMMARY_TECHNICAL_TERMS = (
    "audit flag",
    "audit_flag",
    "outputs/",
    "checksum",
    "sütun",
    "jurnal",
    "kod",
    "fayl",
    "raw",
)


def _summary_bullet_lines(lines, limit=3):
    cleaned = []
    for raw_line in lines:
        text = str(raw_line).strip()
        if not text.startswith(("- ", "* ")):
            continue
        body = text[2:].strip()
        lowered = body.lower()
        if any(phrase in lowered for phrase in _SUMMARY_SLOP_PHRASES):
            continue
        if any(term in lowered for term in _SUMMARY_TECHNICAL_TERMS):
            continue
        cleaned.append("- " + body)
        if len(cleaned) >= limit:
            break
    return cleaned


def _executive_summary(outputs=None):
    if not _has_real_outputs(outputs):
        return "Dataset təhlil edildikdə qısa xülasə burada görünəcək."
    report_text = ""
    if _has_report_outputs(outputs) and REPORT_PATH.exists():
        try:
            report_text = REPORT_PATH.read_text(encoding="utf-8")
        except OSError as exc:
            st.error(f"İcra xülasəsi oxunmadı: {exc}")
    for heading in ("## Qısa İcra Xülasəsi", "## Executive Summary & Recommendations"):
        if heading in report_text:
            section = report_text.split(heading, 1)[1].split("\n## ", 1)[0]
            bullets = _summary_bullet_lines(section.splitlines())
            if bullets:
                return "\n".join(bullets)
    for message in reversed(st.session_state.messages):
        if message.get("role") == "assistant":
            content = str(message.get("content") or "").strip()
            bullets = _summary_bullet_lines(content.splitlines())
            if bullets:
                return "\n".join(bullets)
    return "Təhlilə başlamaq üçün çatda qısa tapşırıq yazın."


def _summary_bullets_for_obsidian(outputs):
    summary = _executive_summary(outputs)
    if not summary:
        return []
    bullets = []
    for line in str(summary).splitlines():
        text = line.strip()
        if text.startswith("- "):
            text = text[2:].strip()
        if text:
            bullets.append(text)
    return bullets[:3]


def _dax_snippets_for_outputs(outputs):
    frame = _slicer_frame(outputs)
    if frame.empty:
        return "// Təhlil məlumatı mövcud deyil"
    columns = _resolve_columns(frame)
    numeric_columns = columns.get("numeric_columns") or []
    snippets = []
    for column in numeric_columns[:3]:
        safe_column = str(column).replace("]", "]]")
        snippets.append(f'Toplam {safe_column} = SUM(Temizlenmis_Data[{safe_column}])')
        snippets.append(f'Orta {safe_column} = AVERAGE(Temizlenmis_Data[{safe_column}])')
    return "\n\n".join(snippets) if snippets else "// Rəqəm KPI sütunu tapılmadı"


def _build_current_obsidian_markdown(outputs):
    kpi_dict = {label: value for label, value in _kpi_items(outputs)}
    verification = outputs.get("verification") or {}
    audit_summary = (
        f"Sətirlər: {verification.get('rows_before', '?')} -> {verification.get('rows_after', '?')}. "
        f"Sətir bütövlüyü: {'təsdiqləndi' if verification.get('row_count_preserved') is True else 'yoxlanmalıdır'}."
    )
    dataset_name = st.session_state.get("session_dataset") or "dirty_sales.csv"
    return build_obsidian_markdown(
        report_title="Avtonom BI Agent Hesabatı",
        dataset_name=dataset_name,
        kpi_dict=kpi_dict,
        summary_bullets=_summary_bullets_for_obsidian(outputs),
        dax_snippets=_dax_snippets_for_outputs(outputs),
        audit_summary=audit_summary,
    )


def _export_current_obsidian_report(vault_path):
    st.session_state.obsidian_result = None
    outputs = _latest_outputs()
    if not _has_real_outputs(outputs) or st.session_state.excel_report_bytes is None:
        return None
    markdown_content = _build_current_obsidian_markdown(outputs)
    filename = f"{st.session_state.get('session_dataset', 'BI_Report').rsplit('.', 1)[0]}_{datetime.now().strftime('%Y%m%d')}"
    filename = re.sub(r"[^A-Za-z0-9_-]+", "_", filename).strip("_") or "BI_Report"
    return _save_obsidian_markdown(vault_path, filename, markdown_content)


def _save_obsidian_markdown(vault_path, filename, markdown_content):
    result = save_report_via_mcp(vault_path, filename, markdown_content, st.session_state.agent_traces)
    if result.get("status") == "success":
        reported_path = result.get("path")
        try:
            saved_path = Path(str(reported_path or "")).expanduser()
            if not saved_path.is_absolute():
                saved_path = Path(vault_path).expanduser() / saved_path
            saved_path = saved_path.resolve(strict=True)
            if saved_path.suffix.lower() != ".md" or not saved_path.is_file():
                raise OSError("Saved Markdown report was not found.")
            result["path"] = str(saved_path)
        except (OSError, RuntimeError) as exc:
            result = {
                **result,
                "status": "error",
                "path": None,
                "error": f"Obsidian write could not be verified: {exc}",
            }
    st.session_state.obsidian_markdown = markdown_content
    st.session_state.obsidian_result = result
    return result


def _save_approved_obsidian_note(message, pending):
    title = str(pending.get("title") or "").strip()
    filename = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_") or "Obsidian_Note"
    st.session_state.obsidian_result = None
    result = _save_obsidian_markdown(
        st.session_state.get("obsidian_vault_path", "./obsidian_vault"),
        filename,
        str(pending.get("content") or ""),
    )
    if result.get("status") == "success":
        message.pop("pending_obsidian_note", None)
        message["obsidian_saved_path"] = result["path"]
        _save_session()
    return result


def _open_obsidian_report(path):
    saved_path = Path(path).expanduser().resolve(strict=True)
    if saved_path.suffix.lower() != ".md" or not saved_path.is_file():
        raise OSError("The saved Obsidian report is not a Markdown file.")
    if not callable(getattr(os, "startfile", None)):
        raise OSError("Opening a desktop app from the browser is only supported on Windows.")
    abs_path = os.path.abspath(saved_path)
    obsidian_uri = f"obsidian://open?path={urllib.parse.quote(abs_path)}"
    try:
        os.startfile(obsidian_uri)
    except Exception as uri_error:
        try:
            os.startfile(abs_path)
        except Exception as file_error:
            raise OSError(
                f"Could not open the Obsidian link ({uri_error}) or saved file ({file_error})."
            ) from file_error


def _prepare_file_action_plan(file_path, instruction):
    profile = st.session_state.get("local_file_profile")
    try:
        resolved_source = str(Path(file_path).expanduser().resolve(strict=True))
    except (OSError, RuntimeError):
        resolved_source = ""
    if not isinstance(profile, dict) or profile.get("source_path") != resolved_source:
        profile = inspect_local_file(file_path, st.session_state.agent_traces)
        st.session_state.local_file_profile = profile
    if profile.get("status") != "success":
        st.session_state.file_action_notice = profile.get("error", "Faylı oxumaq mümkün olmadı.")
        return
    plan = propose_file_action_plan(
        file_path,
        instruction,
        profile,
        trace_list=st.session_state.agent_traces,
    )
    if plan.get("status") == "success":
        st.session_state.pending_action_plan = plan
        st.session_state.file_action_result = None
        st.session_state.file_action_notice = None
    else:
        st.session_state.pending_action_plan = None
        st.session_state.file_action_notice = plan.get("error", "Əməliyyat planı hazırlana bilmədi.")


def _render_hitl_approval():
    if st.session_state.get("workflow_halted"):
        return
    plan = st.session_state.get("pending_action_plan")
    if plan:
        target = html.escape(str(plan.get("source_path", "")))
        risk = html.escape(str(plan.get("risk_level", "MEDIUM")))
        summaries = "".join(
            f"<li>{html.escape(str(item))}</li>"
            for item in plan.get("human_summary", [])
        )
        st.markdown(
            '<div class="hitl-card-marker">'
            '<div class="hitl-card-header">İcazə Tələb Olunur — Planlaşdırılan Fayl Əməliyyatı</div>'
            '<div class="hitl-card-body">'
            f'<div><strong>Hədəf:</strong> {target} '
            f'<span class="hitl-risk">Risk: {risk} · Backup: Aktiv</span></div>'
            f"<ol>{summaries}</ol>"
            "</div></div>",
            unsafe_allow_html=True,
        )
        approve_column, reject_column, _ = st.columns([1.5, 1, 4])
        with approve_column:
            approve_clicked = st.button(
                "Təsdiqlə və İcra Et",
                type="primary",
                key=f"approve_file_plan_{plan.get('plan_id')}",
            )
        with reject_column:
            reject_clicked = st.button("Ləğv Et", key=f"reject_file_plan_{plan.get('plan_id')}")

        if approve_clicked:
            if _check_stop("fayl əməliyyatı"):
                st.rerun()
            append_trace(
                st.session_state.agent_traces,
                "Human_in_the_Loop",
                "user_approved",
                "Streamlit_UI",
                "SUCCESS",
                0.0,
                f"Plan {plan.get('plan_id')} istifadəçi tərəfindən təsdiqləndi",
            )
            st.session_state.file_action_result = execute_approved_plan(
                plan,
                st.session_state.agent_traces,
            )
            st.session_state.pending_action_plan = None
            st.rerun()
        if reject_clicked:
            append_trace(
                st.session_state.agent_traces,
                "Human_in_the_Loop",
                "user_rejected",
                "Streamlit_UI",
                "SKIPPED",
                0.0,
                f"Plan {plan.get('plan_id')} ləğv edildi; fayla toxunulmadı",
            )
            st.session_state.pending_action_plan = None
            st.session_state.file_action_result = None
            st.session_state.file_action_notice = "Plan ləğv edildi; heç bir fayl dəyişdirilmədi."
            st.rerun()

    notice = st.session_state.get("file_action_notice")
    if notice:
        st.info(notice)

    result = st.session_state.get("file_action_result")
    if isinstance(result, dict):
        if result.get("status") == "success":
            backup = result.get("backup_path") or "Mənbə fayl dəyişdirilmədi; ayrıca nəticə yaradıldı."
            affected = ", ".join(
                f"{item['operation']}: {item['affected_rows']} sətir"
                for item in result.get("affected_rows", [])
            ) or "Çevirmə əməliyyatı tamamlandı."
            st.success(
                f"Fayl əməliyyatı tamamlandı. Nəticə: {result.get('output_path')}. "
                f"Ehtiyat nüsxə: {backup}. Təsirlənən sətirlər: {affected}."
            )
            preview = result.get("preview_df")
            if isinstance(preview, pd.DataFrame):
                with st.expander("Dəyişdirilmiş faylın ilkin görünüşü", expanded=True):
                    st.dataframe(preview, use_container_width=True, hide_index=True)
        else:
            st.error(result.get("error", "Fayl əməliyyatı uğursuz oldu."))


def _provider_transport(provider_mode=None, custom_provider=None):
    mode = provider_mode or st.session_state.get("provider_mode")
    provider = custom_provider or st.session_state.get("custom_provider")
    if mode == PROVIDER_LOCAL:
        return "Ollama"
    if mode == PROVIDER_BYOK and provider == "OpenRouter":
        return "OpenRouter"
    return "Gemini"


if "session_id" not in st.session_state:
    _reset_session()

with st.sidebar:
    if st.button(
        "+ Yeni Söhbət",
        type="primary",
        use_container_width=True,
        key="new_chat_top",
    ):
        _reset_session()
        st.rerun()

    st.markdown('<div class="section-label">Məlumat Mənbəyi</div>', unsafe_allow_html=True)
    uploaded_dataset = st.file_uploader("Fayl Yüklə", type=["xlsx", "xls", "csv"], key="dataset_uploader")
    uploaded_image = None
    uploaded_dataset_name = uploaded_dataset.name if uploaded_dataset is not None else None
    if st.session_state.uploaded_dataset_name != uploaded_dataset_name:
        st.session_state.uploaded_dataset_name = uploaded_dataset_name
        st.session_state.excel_report_bytes = None
        st.session_state.agent_traces = []
        st.session_state.obsidian_markdown = None
        st.session_state.obsidian_result = None
        st.session_state.live_excel_path = None
        st.session_state.live_excel_info = None
        st.session_state.live_excel_error = None
        st.session_state.live_google_path = None
        st.session_state.live_google_info = None
        st.session_state.live_google_error = None
        _clear_active_dataset()
        if uploaded_dataset_name:
            _load_uploaded_dataset(uploaded_dataset)

    if st.button(
        "Açıq Excel-ə Qoşul",
        use_container_width=True,
        key="connect_live_excel_top",
    ):
        if _connect_live_excel():
            st.rerun()

    sidebar_active_source = st.session_state.get("active_dataset_source") or ""
    if not st.session_state.get("active_dataset_name") and st.session_state.get("live_excel_error"):
        st.caption(str(st.session_state.get("live_excel_error")))

    is_google_mode = "Google" in sidebar_active_source
    if is_google_mode:
        live_info = st.session_state.get("live_google_info")
    elif "Excel" in sidebar_active_source:
        live_info = st.session_state.get("live_excel_info")
    else:
        live_info = None

    st.markdown('<div class="section-label">Tarixçə</div>', unsafe_allow_html=True)
    history_items = _history_files()[:12]
    if not history_items:
        st.caption("Hələ saxlanmış analiz yoxdur.")
    else:
        for history_path, history_data in history_items:
            title = str(history_data.get("title") or history_path.stem)
            timestamp = str(history_data.get("timestamp") or "")[:16].replace("T", " ")
            label = f"{title[:34]} · {timestamp}" if timestamp else title[:44]
            is_active = st.session_state.get("session_id") == history_path.stem
            history_left, history_delete = st.columns([0.84, 0.16], gap="small")
            with history_left:
                if is_active:
                    st.markdown('<div class="history-active"></div>', unsafe_allow_html=True)
                if st.button(
                    label,
                    key=f"history_{history_path.stem}",
                    use_container_width=True,
                ):
                    _load_session(history_path)
            with history_delete:
                if st.button("×", key=f"delete_history_{history_path.stem}", use_container_width=True):
                    _delete_session(history_path)
                    st.rerun()

    with st.expander("Ayarlar (Texniki)", expanded=False):
        provider_mode = st.selectbox(
            "Provayder",
            PROVIDER_MODES,
            index=PROVIDER_MODES.index(st.session_state.provider_mode),
        )
        provider_ready = False
        provider_issue = None
        provider_api_key = None
        custom_provider = None
        model_name = None

        if provider_mode == PROVIDER_LOCAL:
            connected, detail, installed_models = _status_cached(OLLAMA_HEALTH_URL)
            local_models = list(dict.fromkeys(
                ["llama3.1:8b", "qwen2.5-coder:7b"] + installed_models
            ))
            model_name = st.selectbox("Model", local_models, index=0)
            provider_ready = connected
            provider_issue = "Ollama əlçatan deyil; `ollama serve` işə salın." if not connected else None
            status_class = "online" if connected else "offline"
            status_text = "ONLAYN" if connected else "OFLAYN"
            st.markdown(
                f'<span class="status-pill {status_class}">{status_text} — {detail}</span>',
                unsafe_allow_html=True,
            )
        elif provider_mode == PROVIDER_ENV_GEMINI:
            key = os.getenv("GEMINI_API_KEY", "").strip()
            provider_ready = is_configured_secret(key)
            provider_issue = ".env faylında GEMINI_API_KEY yoxdur." if not provider_ready else None
            options, _ = _model_options_cached(key)
            model_name = st.selectbox("Model", options, index=0) if options else ""
            status_class = "online" if provider_ready else "offline"
            status_text = "ONLAYN" if provider_ready else "OFLAYN"
            st.markdown(
                f'<span class="status-pill {status_class}">{status_text} — Gemini API</span>',
                unsafe_allow_html=True,
            )
        else:
            custom_provider = st.selectbox("BYOK provayderi", ["Google Gemini", "OpenRouter"], index=0)
            provider_api_key = st.text_input("API açarı", type="password").strip()
            options, _ = _model_options_cached(provider_api_key) if custom_provider == "Google Gemini" else ([], None)
            model_name = st.selectbox("Model", options, index=0) if options else st.text_input("Model ID", value="")
            provider_ready = bool(provider_api_key and model_name)
            provider_issue = "API açarı və model ID-si daxil edin." if not provider_ready else None
            status_class = "online" if provider_ready else "offline"
            status_text = "ONLAYN" if provider_ready else "OFLAYN"
            st.markdown(
                f'<span class="status-pill {status_class}">{status_text} — API konfiqurasiyası</span>',
                unsafe_allow_html=True,
            )

        st.session_state.provider_mode = provider_mode
        st.session_state.custom_provider = custom_provider
        st.session_state.model_name = model_name

        st.markdown('<div class="section-label">Lokal Fayl və HITL</div>', unsafe_allow_html=True)
        local_file_path = st.text_input(
            "Fayl Yolu",
            placeholder=r"C:\Users\...\Raw data.xlsx",
            key="local_file_path_input",
        )
        try:
            current_resolved_path = str(Path(local_file_path).expanduser().resolve(strict=True))
        except (OSError, RuntimeError):
            current_resolved_path = ""
        if st.button("Faylı Yoxla", use_container_width=True, key="inspect_local_file"):
            profile = inspect_local_file(local_file_path, st.session_state.agent_traces)
            st.session_state.local_file_profile = profile
            st.session_state.file_action_notice = None if profile.get("status") == "success" else profile.get("error")
            if profile.get("status") == "success" and current_resolved_path:
                try:
                    local_sheets = _read_sheet_bundle(current_resolved_path)
                    _set_active_dataset(
                        next(iter(local_sheets.values())),
                        Path(current_resolved_path).name,
                        "Lokal fayl",
                        current_resolved_path,
                        all_sheets=local_sheets,
                    )
                except Exception as exc:
                    st.caption(f"Fayl oxunmadı: {exc}")
        current_profile = st.session_state.get("local_file_profile")
        if (
            isinstance(current_profile, dict)
            and current_profile.get("status") == "success"
            and current_profile.get("source_path") == current_resolved_path
        ):
            st.caption(
                f"{current_profile['row_count']:,} sətir · {current_profile['column_count']} sütun · "
                f"{current_profile['extension'].upper()}"
            )
        if st.button(
            "Avtomatik Təmizləmə Planı Hazırla",
            use_container_width=True,
            disabled=not bool(local_file_path.strip()),
            key="prepare_file_cleanup_plan",
        ):
            st.session_state.messages.append({
                "role": "user",
                "content": "Avtomatik Təmizləmə Planı Hazırla",
            })
            st.session_state.session_dataset = Path(local_file_path).name if local_file_path.strip() else ""
            _prepare_file_action_plan(local_file_path, "Avtomatik təmizləmə planı hazırla")

        st.markdown('<div class="section-label">Google Sheets (Linux / Bulud)</div>', unsafe_allow_html=True)
        st.text_input(
            "Google Sheets Linki",
            placeholder="https://docs.google.com/spreadsheets/d/...",
            key="google_sheet_url",
        )
        st.text_input("Service Account JSON Yolu", key="google_credentials_path")
        if st.button("Google Sheet-i Oxu", use_container_width=True, key="read_google_live_sheet"):
            if _connect_google_sheet():
                st.rerun()
        if st.session_state.get("live_google_error") and not st.session_state.get("active_dataset_name"):
            st.caption(str(st.session_state.get("live_google_error")))

        st.markdown('<div class="section-label">Obsidian Vault Path</div>', unsafe_allow_html=True)
        vault_default = os.getenv("OBSIDIAN_VAULT_PATH", "./obsidian_vault")
        obsidian_vault = st.text_input("Vault Yolu", value=vault_default, key="obsidian_vault_path")
        obsidian_auto_export = st.checkbox(
            "Analizdən sonra Obsidian-a avtomatik yaz",
            value=st.session_state.obsidian_auto_export,
            key="obsidian_auto_export",
        )
        if st.button("Vault qeydlərini göstər", use_container_width=True, key="obsidian_list_notes"):
            st.session_state.obsidian_result = None
            st.session_state.obsidian_notes = list_vault_notes_via_mcp(
                obsidian_vault,
                st.session_state.agent_traces,
            )
        if st.session_state.obsidian_notes is not None:
            if st.session_state.obsidian_notes:
                st.caption(f"Vault qeydləri ({len(st.session_state.obsidian_notes)}):")
                for note_path in st.session_state.obsidian_notes:
                    st.caption(note_path)
            else:
                st.caption("Vault-da qeyd yoxdur.")

    footer_status = f"{_provider_transport(provider_mode, custom_provider)} • {model_name or 'default'}"
    footer_dot_class = "" if provider_ready else " offline"
    st.markdown(
        f'<div class="settings-footer"><span class="dot{footer_dot_class}">●</span> '
        f"{html.escape(footer_status)}</div>",
        unsafe_allow_html=True,
    )

source_path_value = st.session_state.get("active_dataset_source_path")
active_path_value = st.session_state.get("active_dataset_path")
if source_path_value and Path(source_path_value).exists():
    data_path = Path(source_path_value)
elif active_path_value and Path(active_path_value).exists():
    data_path = Path(active_path_value)
elif uploaded_dataset is not None:
    upload_dir = Path(tempfile.gettempdir()) / "autonomous_bi_agent_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    data_path = upload_dir / Path(uploaded_dataset.name).name
    data_path.write_bytes(uploaded_dataset.getvalue())
else:
    data_path = BUILTIN_DATA

all_sheets_state = st.session_state.get("all_sheets") or {}
multisheet_context = build_multisheet_context(all_sheets_state)


def _with_multisheet_context(question):
    if not multisheet_context:
        return question
    return f"{multisheet_context}\n\n{question}"


def _active_dataset_columns(data_path, local_file_path):
    candidate = Path(local_file_path).expanduser() if str(local_file_path or "").strip() else Path(data_path)
    try:
        frame, _ = _read_dataframe(str(candidate))
        return [str(column) for column in frame.columns]
    except Exception:
        return []


def _render_copy_prompt_button(prompt_text):
    text = str(prompt_text or "")
    prompt_json = json.dumps(text, ensure_ascii=False).replace("</", "<\\/")
    prompt_html = html.escape(text)
    disabled = "disabled" if not text.strip() else ""
    component = """
    <div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:8px;padding:8px 10px;margin:2px 0 10px;">
      <textarea id="prompt-copy-source" style="position:absolute;left:-9999px;opacity:0;height:0;">@@PROMPT_TEXT@@</textarea>
      <button id="prompt-copy-button" type="button" @@DISABLED@@ style="width:100%;min-height:32px;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:8px;color:#2563EB;font-family:Inter,sans-serif;font-size:12px;font-weight:600;cursor:pointer;">Kopyala</button>
    </div>
    <script>
      (function() {
        var button = document.getElementById("prompt-copy-button");
        var source = document.getElementById("prompt-copy-source");
        var value = @@PROMPT_JSON@@;
        button.addEventListener("click", function() {
          navigator.clipboard.writeText(value).then(function() {
            button.textContent = "Kopyalandı";
          }).catch(function() {
            source.value = value;
            source.select();
            document.execCommand("copy");
            button.textContent = "Kopyalandı";
          });
          window.setTimeout(function() { button.textContent = "Kopyala"; }, 1400);
        });
      })();
    </script>
    """
    component = (
        component.replace("@@PROMPT_JSON@@", prompt_json)
        .replace("@@DISABLED@@", disabled)
        .replace("@@PROMPT_TEXT@@", prompt_html)
    )
    components_html(component, height=54, scrolling=False)


def _render_prompt_creator_panel(data_path, local_file_path, llm_callable):
    st.markdown('<div class="prompt-card">', unsafe_allow_html=True)
    st.markdown("### Prompt Creator")
    st.markdown(
        '<div class="prompt-subtitle">İstəyinizi sadə dillə yazın, agent üçün dəqiq tapşırıq hazırlayaq.</div>',
        unsafe_allow_html=True,
    )
    draft = st.text_area(
        "Qaba İstək",
        value=st.session_state.get("prompt_creator_draft", ""),
        placeholder="Məs: bu excel-dəki səhvləri tap, AZN-ə çevir və Power BI üçün hazırla...",
        height=90,
    )
    st.session_state.prompt_creator_draft = draft

    if st.button(
        "Prompt Hazırla",
        type="primary",
        key="prepare_generated_prompt",
        use_container_width=True,
    ):
        prompt_step_lines = []
        with st.status("Agent işləyir...", expanded=True) as prompt_status:
            _write_agent_progress(
                prompt_status,
                prompt_step_lines,
                {"event": "planning", "step_number": 1, "total_steps": 1},
            )
            _write_agent_progress(
                prompt_status,
                prompt_step_lines,
                {"event": "tool_start", "name": "prompt_optimization"},
            )
            columns = _active_dataset_columns(data_path, local_file_path)
            generated = generate_optimized_prompt(
                draft,
                columns,
                local_file_path,
                llm_callable=llm_callable,
                trace_list=st.session_state.agent_traces,
            )
            _write_agent_progress(
                prompt_status,
                prompt_step_lines,
                {"event": "tool_finish", "name": "prompt_optimization", "success": True},
            )
            prompt_status.update(label="Agent tamamlandı", state="complete", expanded=False)
        st.session_state.prompt_creator_steps = prompt_step_lines
        st.session_state.generated_prompt = generated
        st.rerun()

    generated = st.text_area(
        "Hazır Prompt",
        value=st.session_state.get("generated_prompt", ""),
        height=140,
    )
    st.session_state.generated_prompt = generated
    _render_copy_prompt_button(generated)

    prompt_step_lines = st.session_state.get("prompt_creator_steps") or []
    if prompt_step_lines:
        with st.status("Agent addımları", state="complete", expanded=False) as prompt_step_status:
            for line in prompt_step_lines:
                prompt_step_status.write(line)

    send_column, clear_column = st.columns([1.35, 1])
    with send_column:
        send_clicked = st.button(
            "Əsas Agentə Göndər",
            type="primary",
            key="send_generated_prompt",
            use_container_width=True,
            disabled=not bool(generated.strip()),
        )
    with clear_column:
        clear_clicked = st.button(
            "Təmizlə",
            key="clear_generated_prompt",
            use_container_width=True,
        )
    st.markdown("</div>", unsafe_allow_html=True)

    if send_clicked:
        st.session_state.pending_agent_prompt = generated.strip()
        st.rerun()
    if clear_clicked:
        st.session_state.prompt_creator_draft = ""
        st.session_state.generated_prompt = ""
        st.session_state.prompt_creator_steps = []
        st.rerun()


def _clear_audit_journal():
    st.session_state.agent_traces = []
    for path in (AUDIT_LOG_PATH, AUDIT_VERIFICATION_PATH):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _render_welcome_state():
    starters = [
        "Xətaları tap və təmizləmə planı hazırla",
        "Əsas göstəriciləri və trendləri analiz et",
        "Power BI üçün hazır DAX ölçüləri yaz",
    ]
    st.markdown(
        '<div class="welcome-block">'
        '<div class="welcome-title">Məlumatlarınızla birbaşa işləyin</div>'
        '<div class="welcome-subtitle">Excel faylı yükləyin və ya açıq Excel-ə qoşulun, sualınızı sadə dildə yazın.</div>'
        "</div>",
        unsafe_allow_html=True,
    )
    starter_columns = st.columns(3)
    for index, (column, label) in enumerate(zip(starter_columns, starters)):
        with column:
            st.markdown(
                f'<div class="starter-card"><div class="starter-card-title">{html.escape(label)}</div>'
                '<div class="starter-card-sub">Bir kliklə başlayın</div></div>',
                unsafe_allow_html=True,
            )
            if st.button(label, key=f"starter_prompt_{index}", use_container_width=True):
                st.session_state.pending_agent_prompt = label
                st.rerun()


def _render_dataset_preview():
    sheet_bundle = st.session_state.get("all_sheets") or {}
    if not sheet_bundle:
        return
    if not st.toggle("Cədvələ bax", key="show_dataset_preview", value=False):
        return
    sheet_names = list(sheet_bundle.keys())
    preferred_sheet = st.session_state.get("active_dataset_sheet")
    selected_index = sheet_names.index(preferred_sheet) if preferred_sheet in sheet_names else 0
    if len(sheet_names) > 1:
        selected_sheet = st.selectbox(
            "Baxış üçün vərəq seçin",
            sheet_names,
            index=selected_index,
            key="preview_sheet_select",
        )
    else:
        selected_sheet = sheet_names[0]
    st.session_state.active_dataset_sheet = selected_sheet
    selected_frame = sheet_bundle[selected_sheet]
    st.session_state.df = selected_frame.copy()
    st.caption(
        f"{selected_sheet} • {len(selected_frame.index)} sətir, {len(selected_frame.columns)} sütun"
    )
    st.dataframe(selected_frame.head(100), use_container_width=True, hide_index=True, height=320)


def _render_inplace_excel_approval(is_google_mode, live_info):
    if is_google_mode or not isinstance(live_info, dict) or not live_info.get("connected"):
        return
    if not DEFAULT_CLEANED.exists():
        return
    try:
        cleaned_df, _ = _read_dataframe(DEFAULT_CLEANED)
    except Exception as exc:
        st.caption(f"Təmiz data oxunmadı: {exc}")
        return
    st.markdown(
        '<div class="inplace-card">'
        "<div style='font-weight:700;font-size:14px;margin-bottom:6px;'>"
        "Dəyişiklikləri Birbaşa Açıq Excel-ə Tətbiq Et</div>"
        f"<div class='starter-card-sub'>Hədəf: {html.escape(str(live_info.get('workbook_name') or 'Canlı Excel'))} / "
        f"{html.escape(str(live_info.get('sheet_name') or 'Aktiv vərəq'))} · "
        f"{len(cleaned_df.index)} sətir, {len(cleaned_df.columns)} sütun</div>"
        "</div>",
        unsafe_allow_html=True,
    )
    st.caption("Addım 1 — Təmiz data və hədəf vərəq yoxlanıldı.")
    confirmed = st.checkbox(
        "Addım 2 — Mövcud vərəqin üzərinə yazmağı təsdiq edirəm",
        key="inplace_excel_confirmed",
    )
    if st.button(
        "Birbaşa tətbiq et",
        type="primary",
        disabled=not confirmed,
        use_container_width=True,
        key="apply_live_excel_inplace",
    ):
        if _check_stop("Excel-ə birbaşa yazma"):
            st.rerun()
        status = check_live_excel(st.session_state.agent_traces)
        if not status.get("connected"):
            st.caption(
                status.get(
                    "error",
                    "Açıq Excel faylı tapılmadı. Zəhmət olmasa Microsoft Excel-də faylı açıb yenidən yoxlayın.",
                )
            )
        else:
            result = update_active_excel_sheet_inplace(
                cleaned_df,
                None,
                st.session_state.agent_traces,
            )
            if result.get("status") == "success":
                st.success("Dəyişikliklər birbaşa açıq Excel vərəqinə tətbiq edildi.")
            else:
                st.caption(result.get("error", "Birbaşa yazma əməliyyatı uğursuz oldu."))


def _render_export_controls(is_google_mode, live_info, obsidian_vault):
    st.markdown('<div class="section-label">İxrac və Paylaşım</div>', unsafe_allow_html=True)
    st.markdown('<div class="export-card">', unsafe_allow_html=True)
    excel_report_bytes = st.session_state.excel_report_bytes
    export_left, export_right = st.columns([1.2, 1], gap="small")
    with export_left:
        if excel_report_bytes is not None:
            st.download_button(
                "Excel hesabatını endir (.xlsx)",
                data=excel_report_bytes,
                file_name="executive_report.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        else:
            st.caption("Hesabat analiz bitdikdən sonra aktiv olacaq")
    with export_right:
        if st.button(
            "Obsidian-a İxrac Et (.md)",
            use_container_width=True,
            disabled=excel_report_bytes is None,
            key="obsidian_manual_export",
        ):
            _export_current_obsidian_report(obsidian_vault)
            st.rerun()

    if isinstance(live_info, dict) and live_info.get("connected") and DEFAULT_CLEANED.exists():
        write_button_label = (
            "Təmiz Datanı Google Sheet-ə Yaz (Yeni Vərəq)"
            if is_google_mode
            else "Təmiz Datanı Açıq Excel-ə Yaz (Yeni Vərəq)"
        )
        st.caption("Yeni vərəqə yazma yalnız təsdiqləndikdən sonra icra olunur.")
        write_confirmed = st.checkbox(
            "Yazma əməliyyatını təsdiq edirəm",
            key="live_write_confirmed_google" if is_google_mode else "live_write_confirmed_excel",
        )
        if st.button(
            write_button_label,
            use_container_width=True,
            disabled=not write_confirmed,
            key="write_live_spreadsheet_confirm",
        ):
            write_result = None
            write_step_lines = []
            with st.status("Agent işləyir...", expanded=True) as write_status:
                def _on_step(event):
                    _write_agent_progress(write_status, write_step_lines, event)

                _on_step({"event": "planning", "step_number": 1, "total_steps": 2})
                _on_step({"event": "tool_start", "name": "read_cleaned_data"})
                try:
                    cleaned_df, _ = _read_dataframe(DEFAULT_CLEANED)
                    _on_step({"event": "tool_finish", "name": "read_cleaned_data", "success": True})
                except Exception as exc:
                    _on_step({"event": "tool_finish", "name": "read_cleaned_data", "success": False})
                    write_status.update(label="Agent uğursuz oldu", state="error", expanded=False)
                    st.caption(f"Təmiz data oxunmadı: {exc}")
                    cleaned_df = None

                if cleaned_df is not None:
                    if is_google_mode:
                        _on_step({"event": "tool_start", "name": "write_df_to_google_sheet"})
                        write_result = write_df_to_google_sheet(
                            cleaned_df,
                            st.session_state.get("google_sheet_url", ""),
                            st.session_state.get("google_credentials_path", ""),
                            "AI_Cleaned_Data",
                            st.session_state.agent_traces,
                        )
                        write_success = bool(write_result and write_result.get("status") == "success")
                        _on_step(
                            {
                                "event": "tool_finish",
                                "name": "write_df_to_google_sheet",
                                "success": write_success,
                            }
                        )
                    else:
                        _on_step({"event": "tool_start", "name": "check_live_excel"})
                        confirm_status = check_live_excel(st.session_state.agent_traces)
                        confirmed = bool(confirm_status.get("connected"))
                        _on_step(
                            {"event": "tool_finish", "name": "check_live_excel", "success": confirmed}
                        )
                        if not confirmed:
                            st.caption(
                                confirm_status.get(
                                    "error",
                                    "Açıq Excel faylı tapılmadı. Zəhmət olmasa Microsoft Excel-də faylı açıb yenidən yoxlayın.",
                                )
                            )
                        else:
                            _on_step({"event": "tool_start", "name": "write_df_to_new_live_sheet"})
                            write_result = write_df_to_new_live_sheet(
                                cleaned_df,
                                "AI_Cleaned_Data",
                                st.session_state.agent_traces,
                            )
                            write_success = bool(write_result and write_result.get("status") == "success")
                            _on_step(
                                {
                                    "event": "tool_finish",
                                    "name": "write_df_to_new_live_sheet",
                                    "success": write_success,
                                }
                            )
                    write_success = bool(write_result and write_result.get("status") == "success")
                    write_status.update(
                        label="Agent tamamlandı" if write_success else "Agent uğursuz oldu",
                        state="complete" if write_success else "error",
                        expanded=False,
                    )
            st.session_state.live_write_steps = write_step_lines
            if write_result and write_result.get("status") == "success":
                success_message = (
                    "Google Sheets-də 'AI_Cleaned_Data' vərəqi yaradıldı və yeniləndi."
                    if is_google_mode
                    else "Canlı Excel-də 'AI_Cleaned_Data' vərəqi yaradıldı və yeniləndi."
                )
                st.success(success_message)
            elif write_result:
                st.caption(write_result.get("error", "Canlı cədvələ yazılmadı."))
    st.markdown("</div>", unsafe_allow_html=True)


def _prompt_llm_callable(system_prompt, user_prompt):
    return generate_prompt_completion(
        system_prompt,
        user_prompt,
        provider_mode=provider_mode,
        model_name=model_name,
        api_key=provider_api_key,
        custom_provider=custom_provider,
    )


active_dataset_name = st.session_state.get("active_dataset_name")
active_sheet_count = int(st.session_state.get("active_dataset_sheet_count") or 0)
if active_dataset_name:
    header_status = (
        f"{active_dataset_name} • {active_sheet_count} vərəq"
        if active_sheet_count > 1
        else f"{active_dataset_name} • 1 vərəq"
    )
    header_status_class = "top-status active"
else:
    header_status = "Fayl seçilməyib"
    header_status_class = "top-status"

header_left, header_right = st.columns([1.15, 1], gap="small")
with header_left:
    st.markdown('<div class="app-topbar"><div class="app-title">Avtonom BI Agent</div></div>', unsafe_allow_html=True)
with header_right:
    st.markdown(
        f'<div class="app-topbar" style="justify-content:flex-end;">'
        f'<div class="{header_status_class}">{html.escape(header_status)}</div></div>',
        unsafe_allow_html=True,
    )

chat_tab, summary_tab, prompt_tab, audit_tab = st.tabs(
    ["Söhbət", "İcmal və Qrafiklər", "Prompt Köməkçisi", "Audit"]
)
latest_outputs = _latest_outputs()
render_id = st.session_state.session_id
obsidian_result = st.session_state.obsidian_result
if isinstance(obsidian_result, dict) and obsidian_result.get("status") == "success":
    saved_path = Path(obsidian_result["path"])
    try:
        display_path = saved_path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except (ValueError, OSError):
        display_path = saved_path.as_posix()
    success_column, open_column = st.columns([4, 1])
    with success_column:
        st.success(f"✅ Obsidian-a yazıldı: {display_path}")
    with open_column:
        if st.button("Obsidian-da Aç", key="open_saved_obsidian_report", use_container_width=False):
            try:
                _open_obsidian_report(saved_path)
            except OSError as exc:
                st.error(f"Obsidian qeydi açıla bilmədi: {exc}")

    if saved_path.suffix.lower() == ".md" and saved_path.is_file():
        auto_open_key = f"obsidian_auto_opened:{saved_path}"
        if not st.session_state.get(auto_open_key):
            st.session_state[auto_open_key] = True
            try:
                _open_obsidian_report(saved_path)
            except OSError as exc:
                st.caption(f"Obsidian avtomatik açıla bilmədi: {exc}")
elif isinstance(obsidian_result, dict) and obsidian_result.get("status") == "error":
    st.error(f"Obsidian-a yazmaq mümkün olmadı: {obsidian_result.get('error', 'Naməlum xəta')}")

with chat_tab:
    _render_dataset_preview()

    if st.session_state.messages:
        st.markdown('<div class="chat-heading">Söhbət</div>', unsafe_allow_html=True)
        latest_assistant_index = max(
            (
                index for index, item in enumerate(st.session_state.messages)
                if item.get("role") == "assistant"
            ),
            default=-1,
        )
        with st.container():
            for message_index, message in enumerate(st.session_state.messages):
                with st.chat_message(message["role"]):
                    st.markdown(message.get("content", ""))
                    for image in message.get("images", []):
                        st.image(image["bytes"], caption=image.get("name"), width=340)
                    if message_index == latest_assistant_index:
                        _render_chat_downloads(message, render_id, message_index)
                    if message["role"] == "assistant":
                        _render_pending_obsidian_approval(message, render_id, message_index)
                    if message["role"] == "assistant" and message.get("agent_steps"):
                        with st.status("Agent addımları", state="complete", expanded=False) as step_status:
                            for line in message["agent_steps"]:
                                step_status.write(line)
    else:
        _render_welcome_state()

    action_left, action_right = st.columns([1, 1.6], gap="small")
    with action_left:
        if st.button("Söhbəti Təmizlə", use_container_width=True, key="clear_chat"):
            st.session_state.messages = []
            st.session_state.session_title = "Yeni analiz"
            st.rerun()
        if st.session_state.messages:
            chat_export = json.dumps(
                [
                    {
                        "role": item.get("role"),
                        "content": item.get("content"),
                    }
                    for item in st.session_state.messages
                ],
                ensure_ascii=False,
                indent=2,
            )
            st.download_button(
                "Söhbəti Endir",
                data=chat_export,
                file_name="sohbet.json",
                mime="application/json",
                use_container_width=True,
            )
    with action_right:
        execute_clicked = st.button(
            "Tam BI təhlilini başladın",
            type="primary",
            key="start_bi_analysis",
            use_container_width=True,
        )

    try:
        chat_input_parameters = inspect.signature(st.chat_input).parameters
    except (TypeError, ValueError):
        chat_input_parameters = {}
    supports_chat_input_files = {"accept_file", "file_type"}.issubset(chat_input_parameters)
    chat_image_submit = False
    if supports_chat_input_files:
        chat_input_value = st.chat_input(
            "Biznes sualınızı yazın və ya şəkil əlavə edin...",
            accept_file="multiple",
            file_type=["png", "jpg", "jpeg", "webp"],
        )
        chat_submitted = chat_input_value is not None
        if isinstance(chat_input_value, tuple) and len(chat_input_value) == 2:
            prompt, chat_uploads = chat_input_value
        else:
            prompt = getattr(chat_input_value, "text", "") if chat_input_value is not None else ""
            chat_uploads = getattr(chat_input_value, "files", []) if chat_input_value is not None else []
    else:
        with st.popover("Şəkil əlavə et"):
            chat_uploads = st.file_uploader(
                "Şəkillər",
                type=["png", "jpg", "jpeg", "webp"],
                accept_multiple_files=True,
                key="chat_image_uploads",
                label_visibility="collapsed",
            )
            chat_image_submit = st.button(
                "Şəkilləri göndər",
                disabled=not bool(chat_uploads),
                key="send_chat_images",
                use_container_width=True,
            )
        prompt = st.chat_input("Biznes sualınızı yazın...")
        chat_submitted = prompt is not None or chat_image_submit
    chat_images = _uploaded_chat_images(chat_uploads)

    pending_prompt = st.session_state.get("pending_agent_prompt")
    if pending_prompt is not None:
        del st.session_state["pending_agent_prompt"]
        prompt = str(pending_prompt)
        chat_submitted = True
        chat_images = []
        append_trace(
            st.session_state.agent_traces,
            "Orchestrator",
            "prompt_creator_handoff",
            "Streamlit_UI",
            "SUCCESS",
            0.0,
            "Prompt Creator tapşırığı əsas agentə ötürüldü.",
        )

    _render_inplace_excel_approval(is_google_mode, live_info)
    _render_hitl_approval()

    workflow_pending = bool(
        execute_clicked
        or chat_submitted
        or st.session_state.get("pending_action_plan")
        or st.session_state.get("stop_requested")
    )
    st.session_state.workflow_running = workflow_pending
    if workflow_pending:
        st.markdown('<div class="stop-button">', unsafe_allow_html=True)
        st.button(
            "Dayandır",
            on_click=_request_stop,
            key="agent_stop_control",
            use_container_width=True,
        )
        st.markdown("</div>", unsafe_allow_html=True)
    halt_workflow = False
    if st.session_state.get("stop_requested"):
        halt_workflow = _check_stop("iş axını")
    st.session_state.workflow_halted = halt_workflow

with summary_tab:
    if _has_real_outputs(latest_outputs):
        st.markdown('<div class="section-label">Əsas göstəricilər</div>', unsafe_allow_html=True)
    _render_kpis(latest_outputs)

    if _has_report_outputs(latest_outputs):
        with st.container():
            _render_charts(latest_outputs, render_id)

    if _has_real_outputs(latest_outputs):
        with st.container():
            _render_slicer(latest_outputs, render_id)

    _render_persisted_dataframe(latest_outputs, render_id)

    if _has_real_outputs(latest_outputs):
        st.markdown('<div class="executive-card">', unsafe_allow_html=True)
        with st.container():
            st.markdown("#### İcraçı xülasəsi")
            st.markdown(_executive_summary(latest_outputs))
        st.markdown("</div>", unsafe_allow_html=True)

    if not _has_real_outputs(latest_outputs):
        st.caption("Analiz bitdikdən sonra göstəricilər və qrafiklər burada görünəcək.")

    _render_export_controls(is_google_mode, live_info, obsidian_vault)

with prompt_tab:
    _render_prompt_creator_panel(data_path, local_file_path, _prompt_llm_callable)

with audit_tab:
    st.markdown('<div class="section-label">Audit və icra məlumatları</div>', unsafe_allow_html=True)
    if st.button("Jurnalı Təmizlə", use_container_width=True, key="clear_audit_journal"):
        _clear_audit_journal()
        st.rerun()
    with st.container():
        _render_technical_audit(latest_outputs, render_id)


def _append_assistant(answer, payload=None, trace=None, agent_steps=None):
    outputs = _collect_outputs(payload, trace)
    message = {"role": "assistant", "content": answer, "outputs": outputs}
    pending_note = _pending_obsidian_request(payload, trace)
    if pending_note:
        message["pending_obsidian_note"] = pending_note
    if agent_steps:
        message["agent_steps"] = agent_steps
    st.session_state.messages.append(message)
    st.session_state.session_title = _session_title(st.session_state.messages)
    _save_session()
    return message


def _is_duplicate_pending_user_message(content, images=None):
    messages = st.session_state.messages
    if not messages:
        return False
    previous = messages[-1]
    if previous.get("role") != "user" or previous.get("content") != content:
        return False
    previous_images = previous.get("images", [])
    if images is None:
        return not previous_images
    return len(previous_images) == len(images) and all(
        old.get("name") == new.get("name") and old.get("bytes") == new.get("bytes")
        for old, new in zip(previous_images, images)
    )


def _append_user_message_once(content, images=None):
    if _is_duplicate_pending_user_message(content, images):
        return False
    message = {"role": "user", "content": content}
    if images:
        message["images"] = images
    st.session_state.messages.append(message)
    st.session_state.session_title = _session_title(st.session_state.messages)
    return True


def _append_backend_trace(entry, provider_mode):
    action_name = str(entry.get("name") or entry.get("type") or "agent_step")
    if entry.get("type") == "tool_call":
        action_name = f"bi_tool:{action_name}"
    transport = _provider_transport(provider_mode)
    if entry.get("type") in ("provider_error", "final_answer"):
        transport = "Python_Sandbox"
    details = entry.get("result") or entry.get("result_preview") or "Tamamlandı"
    status = "ERROR" if "error" in str(details).lower() else "SUCCESS"
    append_trace(
        st.session_state.agent_traces,
        "BI_Data_Agent",
        action_name,
        transport,
        status,
        0.0,
        details,
    )


if not halt_workflow and chat_submitted and chat_images:
    if _check_stop("şəkil çat agenti"):
        st.rerun()
    user_message = str(prompt or "").strip() or "Bu şəkli təhlil et və nəticəni izah et."
    conversation_history = list(st.session_state.messages)
    if _is_duplicate_pending_user_message(user_message, chat_images):
        conversation_history = conversation_history[:-1]
    else:
        _append_user_message_once(user_message, chat_images)
    st.session_state.session_title = _session_title(st.session_state.messages)
    image_started = time.perf_counter()
    transport = _provider_transport(provider_mode, custom_provider)
    payload = None
    trace = None
    chat_step_lines = []

    if local_file_path.strip():
        image_step_status = None
        try:
            with st.status("Agent işləyir...", expanded=True) as image_step_status:
                _write_agent_progress(
                    image_step_status,
                    chat_step_lines,
                    {"event": "planning", "step_number": 1, "total_steps": 1},
                )
                _write_agent_progress(
                    image_step_status,
                    chat_step_lines,
                    {"event": "tool_start", "name": "extract_task_instructions_from_image"},
                )
                extracted_instructions = "\n\n".join(
                    extract_task_instructions_from_image(
                        image["bytes"],
                        provider_mode=provider_mode,
                        model_name=model_name,
                        api_key=provider_api_key,
                        custom_provider=custom_provider,
                    )
                    for image in chat_images
                )
                _write_agent_progress(
                    image_step_status,
                    chat_step_lines,
                    {"event": "tool_finish", "name": "extract_task_instructions_from_image", "success": True},
                )
                instruction = extracted_instructions
                if user_message != "Bu şəkli təhlil et və nəticəni izah et.":
                    instruction = f"{instruction}\n\nƏlavə təlimat: {user_message}"
                st.session_state.session_dataset = Path(local_file_path).name
                if _check_stop("HITL şəkil planı"):
                    image_step_status.update(label="Agent dayandırıldı", state="complete", expanded=False)
                    st.rerun()
                _write_agent_progress(
                    image_step_status,
                    chat_step_lines,
                    {"event": "tool_start", "name": "prepare_file_action_plan"},
                )
                _prepare_file_action_plan(local_file_path, instruction)
                plan_success = bool(st.session_state.get("pending_action_plan"))
                _write_agent_progress(
                    image_step_status,
                    chat_step_lines,
                    {"event": "tool_finish", "name": "prepare_file_action_plan", "success": plan_success},
                )
                image_step_status.update(label="Agent tamamlandı", state="complete", expanded=False)
            if plan_success:
                answer = (
                    "Şəkildəki tələblər çıxarıldı və lokal fayl üçün təsdiq planına ötürüldü. "
                    "Davam etmək üçün planı nəzərdən keçirib təsdiqləyin."
                )
                image_status = "SUCCESS"
                image_details = f"{len(chat_images)} şəkildən tapşırıq çıxarıldı və HITL planına verildi."
            else:
                answer = st.session_state.get("file_action_notice") or (
                    "Şəkil tələbləri çıxarıldı, lakin fayl əməliyyat planı hazırlana bilmədi."
                )
                image_status = "ERROR"
                image_details = answer
        except Exception as exc:
            if image_step_status is not None:
                _write_agent_progress(
                    image_step_status,
                    chat_step_lines,
                    {"event": "tool_finish", "name": "extract_task_instructions_from_image", "success": False},
                )
                image_step_status.update(label="Agent uğursuz oldu", state="error", expanded=False)
            answer = f"Şəkildəki tapşırığı emal etmək mümkün olmadı: {exc}"
            image_status = "ERROR"
            image_details = f"{type(exc).__name__}: {exc}"
    elif provider_ready:
        if _check_stop("şəkil LLM çağırışı"):
            st.rerun()
        with st.status("Agent işləyir...", expanded=True) as chat_status:
            answer, payload, trace = run_chat_request(
                _with_multisheet_context(user_message),
                _active_chat_data_path(),
                model_name=model_name,
                provider_mode=provider_mode,
                api_key=provider_api_key,
                custom_provider=custom_provider,
                conversation_history=conversation_history,
                images=chat_images,
                trace_callback=lambda entry: _append_backend_trace(entry, provider_mode),
                on_step=lambda event: _write_agent_progress(
                    chat_status,
                    chat_step_lines,
                    event,
                ),
            )
            chat_status.update(label="Agent tamamlandı", state="complete", expanded=False)
        if answer.startswith("Bu Ollama modeli şəkil təhlilini dəstəkləmir"):
            image_status = "SKIPPED"
        elif answer.startswith(("## Chat xətası", "Bu OpenRouter modelində şəkil emalı alınmadı")):
            image_status = "ERROR"
        else:
            image_status = "SUCCESS"
        if image_status == "SUCCESS":
            image_details = f"{len(chat_images)} şəkil emalı tamamlandı."
        else:
            image_details = answer[:300]
    else:
        answer = provider_issue or "Şəkil təhlili üçün provayder hazır deyil."
        image_status = "SKIPPED"
        image_details = answer

    append_trace(
        st.session_state.agent_traces,
        "Multimodal_Chat_Agent",
        "process_chat_image",
        transport,
        image_status,
        (time.perf_counter() - image_started) * 1000,
        image_details,
    )
    _append_assistant(answer, payload, trace, agent_steps=chat_step_lines)
    st.rerun()

if not halt_workflow and prompt and local_file_path.strip() and looks_like_file_action_request(prompt):
    if _check_stop("HITL plan hazırlanması"):
        st.rerun()
    _append_user_message_once(prompt)
    st.session_state.session_title = _session_title(st.session_state.messages)
    st.session_state.session_dataset = Path(local_file_path).name
    _save_session()
    if _check_stop("HITL fayl planı"):
        st.rerun()
    _prepare_file_action_plan(local_file_path, prompt)
    st.rerun()

if not halt_workflow and (execute_clicked or (chat_submitted and prompt)):
    if _check_stop("agent iş axını"):
        st.rerun()
    if not provider_ready:
        st.error(provider_issue or "Provayder hazır deyil.")
    else:
        extracted_instructions = None
        image_step_lines = []
        if execute_clicked and uploaded_image is not None:
            with st.status("Agent işləyir...", expanded=True) as image_status:
                _write_agent_progress(
                    image_status,
                    image_step_lines,
                    {"event": "planning", "step_number": 1, "total_steps": 1},
                )
                _write_agent_progress(
                    image_status,
                    image_step_lines,
                    {"event": "tool_start", "name": "extract_task_instructions_from_image"},
                )
                try:
                    extracted_instructions = extract_task_instructions_from_image(
                        uploaded_image.getvalue(),
                        provider_mode=provider_mode,
                        model_name=model_name,
                        api_key=provider_api_key,
                        custom_provider=custom_provider,
                    )
                    _write_agent_progress(
                        image_status,
                        image_step_lines,
                        {"event": "tool_finish", "name": "extract_task_instructions_from_image", "success": True},
                    )
                    image_status.update(label="Agent tamamlandı", state="complete", expanded=False)
                except Exception as exc:
                    _write_agent_progress(
                        image_status,
                        image_step_lines,
                        {"event": "tool_finish", "name": "extract_task_instructions_from_image", "success": False},
                    )
                    image_status.update(label="Agent uğursuz oldu", state="error", expanded=False)
                    st.error(f"Şəkil tapşırığı oxunmadı: {exc}")

        user_message = extracted_instructions or prompt or DEFAULT_TASK
        combined_instructions = "\n\n".join(
            part for part in (extracted_instructions, multisheet_context) if part
        ) or None
        conversation_history = list(st.session_state.messages)
        if _is_duplicate_pending_user_message(user_message):
            conversation_history = conversation_history[:-1]
        else:
            _append_user_message_once(user_message)
        has_prior_analysis = any(
            item.get("role") == "assistant" and item.get("outputs")
            for item in conversation_history
        )
        run_full_analysis = bool(execute_clicked or not has_prior_analysis or not DEFAULT_CLEANED.exists())
        st.session_state.session_dataset = st.session_state.get("active_dataset_name") or Path(data_path).name

        if run_full_analysis:
            if _check_stop("dataset və LLM iş axını"):
                st.rerun()
            agent_step_lines = list(image_step_lines)
            with st.status("Agent işləyir...", expanded=True) as agent_status:
                with trace_step(st.session_state.agent_traces, "Orchestrator", "dataset_load_and_clean", "Python_Sandbox") as dataset_event:
                    dataset_event["details"] = f"Dataset: {st.session_state.get('active_dataset_name') or Path(data_path).name}"
                    with trace_step(
                        st.session_state.agent_traces,
                        "BI_Data_Agent",
                        "llm_inference",
                        _provider_transport(provider_mode, custom_provider),
                    ) as llm_event:
                        llm_event["details"] = f"Model: {model_name or 'default'}"
                        answer, trace = run_bi_agent(
                            user_message,
                            str(data_path),
                            model_name=model_name,
                            provider_mode=provider_mode,
                            api_key=provider_api_key,
                            custom_provider=custom_provider,
                            extra_instructions=combined_instructions,
                            conversation_history=conversation_history,
                            trace_callback=lambda entry: _append_backend_trace(entry, provider_mode),
                            on_step=lambda event: _write_agent_progress(
                                agent_status,
                                agent_step_lines,
                                event,
                            ),
                        )
                _append_assistant(answer, None, trace, agent_steps=agent_step_lines)
                if _check_stop("Excel hesabatı"):
                    agent_status.update(label="Agent dayandırıldı", state="complete", expanded=False)
                    st.rerun()
                if EXCEL_REPORT_PATH.exists() and _has_real_outputs(_latest_outputs()):
                    _write_agent_progress(
                        agent_status,
                        agent_step_lines,
                        {"event": "tool_start", "name": "excel_generation"},
                    )
                    with trace_step(st.session_state.agent_traces, "BI_Data_Agent", "excel_generation", "Python_Sandbox") as excel_event:
                        st.session_state.excel_report_bytes = EXCEL_REPORT_PATH.read_bytes()
                        excel_event["details"] = f"Excel hazırdır: {EXCEL_REPORT_PATH.name}"
                    _write_agent_progress(
                        agent_status,
                        agent_step_lines,
                        {"event": "tool_finish", "name": "excel_generation", "success": True},
                    )
                    if st.session_state.obsidian_auto_export:
                        if _check_stop("Obsidian MCP yazması"):
                            agent_status.update(label="Agent dayandırıldı", state="complete", expanded=False)
                            st.rerun()
                        _write_agent_progress(
                            agent_status,
                            agent_step_lines,
                            {"event": "tool_start", "name": "obsidian_export"},
                        )
                        with trace_step(st.session_state.agent_traces, "Obsidian_MCP_Agent", "obsidian_export", "MCP_STDIO") as obsidian_event:
                            _export_current_obsidian_report(st.session_state.get("obsidian_vault_path", "./obsidian_vault"))
                            result = st.session_state.obsidian_result or {}
                            transport = result.get("transport", "LOCAL_FALLBACK")
                            obsidian_event["transport"] = transport
                            if result.get("status") == "success":
                                obsidian_event["details"] = f"Obsidian qeydi: {result.get('path', '')}"
                            else:
                                obsidian_event["status"] = "ERROR"
                                obsidian_event["details"] = result.get("error") or "Obsidian ixracı uğursuz oldu"
                        _write_agent_progress(
                            agent_status,
                            agent_step_lines,
                            {
                                "event": "tool_finish",
                                "name": "obsidian_export",
                                "success": result.get("status") == "success",
                            },
                        )
                agent_status.update(label="Agent tamamlandı", state="complete", expanded=False)
                _save_session()
        else:
            if _check_stop("çat LLM çağırışı"):
                st.rerun()
            chat_step_lines = list(image_step_lines)
            with st.status("Agent işləyir...", expanded=True) as chat_status:
                answer, payload, trace = run_chat_request(
                    _with_multisheet_context(user_message),
                    _active_chat_data_path(),
                    model_name=model_name,
                    provider_mode=provider_mode,
                    api_key=provider_api_key,
                    custom_provider=custom_provider,
                    conversation_history=conversation_history,
                    trace_callback=lambda entry: _append_backend_trace(entry, provider_mode),
                    on_step=lambda event: _write_agent_progress(
                        chat_status,
                        chat_step_lines,
                        event,
                    ),
                )
                chat_status.update(label="Agent tamamlandı", state="complete", expanded=False)
            _append_assistant(answer, payload, trace, agent_steps=chat_step_lines)
        st.rerun()
