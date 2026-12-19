from __future__ import annotations

import io
import hashlib
import json
import logging
import math
import os
import time
from uuid import uuid4
import re
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, Response
from pydantic import BaseModel, Field
from backend.workflows import Workflow, run_workflow
from backend.storage import remove_upload, expire, atomic_json, run_directories
from backend.access import Access, workspace, principal
from starlette.concurrency import run_in_threadpool
from backend.progress import operation, status, checkpoint
from backend.reports import export_report, workbook

_APP_ROOT = Path(__file__).resolve().parent.parent
if str(_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(_APP_ROOT))

from agent import (
    LOCAL_MODEL_DEFAULT,
    OLLAMA_BASE_URL,
    PROVIDER_LOCAL,
    PROVIDER_ENV_GEMINI,
    check_ollama_status,
    default_chat_provider_mode,
    is_configured_secret,
    normalize_provider_mode,
    _is_simple_conversational_message,

    _env_gemini_key,
)
from obsidian_agent import build_obsidian_markdown, save_report_via_mcp
from backend.tools import (
    ANALYSIS_STATE_PATH,
    AUDIT_LOG_PATH,
    AUDIT_VERIFICATION_PATH,
    CHARTS_PATH,
    DEFAULT_CLEANED,
    EXCEL_REPORT_PATH,
    OUTPUT_DIR,
    PROJECT_ROOT,
    REPORT_PATH,
    _date_columns,
    _is_missing_like,
    _normalize_date,
    _numeric_columns,
    _numeric_value,
    _read_dataframe,
    _resolve_columns,
    analyze_kpis_and_anomalies,
    export_excel_report,
    generate_bi_outputs,
    get_dataframe_columns,
    profile_and_clean_data,
)

load_dotenv(PROJECT_ROOT / ".env")
_PREVIEW_TTL_SECONDS = 15 * 60
_PREVIEW_STORE: dict[str, dict[str, Any]] = {}
_PREVIEW_MAX_ITEMS = 200

_SENSITIVE_COL_RE = re.compile(r"(?i)(^|[_\W])(name|full_?name|first_?name|last_?name|customer|client|user|email|mail|phone|tel|mobile|address|addr|street|id|uuid|ssn|fin|tin|card|iban|account|acct|note|comment|description|desc|url|link|ad|soyad|musteri|must[?e]ri|telefon|nomre|n[o?]mr[e?]|unvan|[u?]nvan|qeyd|kart|hesab)([_\W]|$)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\b(?:\+?\d[\d\s().-]{7,}\d)\b")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_URL_RE = re.compile(r"https?://|www\.", re.I)
_LONG_DIGITS_RE = re.compile(r"\b\d{7,}\b")

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def _json_bytes(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

def _contains_pii_value(value: Any) -> list[str]:
    text = str(value or "")
    reasons = []
    if _EMAIL_RE.search(text): reasons.append("email_pattern")
    if _PHONE_RE.search(text): reasons.append("phone_pattern")
    if _IBAN_RE.search(text.replace(" ", "")): reasons.append("iban_pattern")
    if _CARD_RE.search(text): reasons.append("card_or_long_digits")
    if _URL_RE.search(text): reasons.append("url_pattern")
    if _LONG_DIGITS_RE.search(text) and not reasons: reasons.append("long_digit_sequence")
    return reasons

def _is_sensitive_column(name: str) -> bool:
    return bool(_SENSITIVE_COL_RE.search(str(name or "").strip()))

def _cleanup_preview_store() -> None:
    now = time.time()
    expired = [k for k, v in _PREVIEW_STORE.items() if float(v.get("expires_at", 0)) <= now]
    for k in expired:
        _PREVIEW_STORE.pop(k, None)
    # bound size
    if len(_PREVIEW_STORE) > _PREVIEW_MAX_ITEMS:
        for k in sorted(_PREVIEW_STORE.keys(), key=lambda x: _PREVIEW_STORE[x].get("created_at_ts", 0))[: len(_PREVIEW_STORE)-_PREVIEW_MAX_ITEMS]:
            _PREVIEW_STORE.pop(k, None)

def _preview_hash(items: list[dict[str, Any]]) -> str:
    canonical = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

def _safe_metric_value(v: Any) -> Any:
    if isinstance(v, (int, float)):
        if isinstance(v, float):
            if not (v == v and abs(v) != float("inf")):
                return None
            return round(v, 4)
        return v
    if isinstance(v, str):
        # only allow short non-PII category labels/numbers
        if len(v) > 80: return None
        if _contains_pii_value(v): return None
        return v
    if isinstance(v, list):
        out = []
        for x in v[:10]:
            sv = _safe_metric_value(x)
            if sv is not None:
                out.append(sv)
        return out
    if isinstance(v, dict):
        # flatten simple dicts of safe scalars only
        out = {}
        for k, val in list(v.items())[:10]:
            sk = str(k)[:60]
            if _is_sensitive_column(sk):
                return None
            sv = _safe_metric_value(val)
            if sv is not None:
                out[sk] = sv
        return out
    return None

def _build_summary_preview(file_path: str, user_question: str = "", max_items: int = 8) -> dict[str, Any]:
    _cleanup_preview_store()
    safe_path = str(_safe_path(file_path))
    # local-only computation
    analysis_raw = analyze_kpis_and_anomalies(safe_path)
    analysis = json.loads(analysis_raw)
    if not isinstance(analysis, dict) or analysis.get("status") != "success":
        raise HTTPException(status_code=400, detail=f"Could not build local summary preview: {analysis.get('error') if isinstance(analysis, dict) else 'analysis failed'}")
    df, _resolved = _read_dataframe(safe_path)
    row_count = int(len(df))
    col_count = int(len(df.columns))
    column_names = [str(c) for c in df.columns]
    filtered_out: list[dict[str, str]] = []
    candidates: list[dict[str, Any]] = []

    def add_candidate(label: str, value: Any, unit_or_type: str, source: str, included_by_default=True, warning: str | None = None, column_name: str | None = None):
        if column_name and _is_sensitive_column(column_name):
            filtered_out.append({"item": label, "reason": "sensitive_column_name"})
            return
        reasons = _contains_pii_value(value)
        if reasons:
            filtered_out.append({"item": label, "reason": f"pii_{reasons[0]}"})
            return
        safe_val = _safe_metric_value(value)
        if safe_val is None:
            filtered_out.append({"item": label, "reason": "unsupported_or_unsafe_value"})
            return
        item = {
            "id": f"m{len(candidates)+1}",
            "label": str(label)[:120],
            "value": safe_val,
            "unit_or_type": str(unit_or_type)[:40],
            "source": str(source)[:60],
            "included_by_default": bool(included_by_default),
        }
        if warning:
            item["warning"] = str(warning)[:160]
            item["included_by_default"] = False
        candidates.append(item)

    add_candidate("Row count", row_count, "count", "dataset_shape")
    add_candidate("Column count", col_count, "count", "dataset_shape")

    numeric = analysis.get("numeric_summary") or analysis.get("numeric_metrics") or {}
    if isinstance(numeric, dict):
        for col, stats in list(numeric.items())[:20]:
            if _is_sensitive_column(str(col)):
                filtered_out.append({"item": f"Numeric stats for {col}", "reason": "sensitive_column_name"})
                continue
            if not isinstance(stats, dict):
                continue
            for metric_name, unit in [("sum","sum"),("mean","average"),("min","min"),("max","max"),("count","count")]:
                if metric_name in stats:
                    add_candidate(f"{col} {metric_name}", stats.get(metric_name), unit, f"numeric_summary.{col}")
            if "pct_change" in stats:
                add_candidate(f"{col} percent change", stats.get("pct_change"), "percent_change", f"numeric_summary.{col}")

    # category counts (non-singleton only). Support both shapes.
    cats = analysis.get("categorical_summary") or {}
    if isinstance(cats, dict) and cats:
        cat_items = list(cats.items())
    else:
        cat_items = []
        for col, rows in (analysis.get("group_breakdowns") or {}).items():
            if isinstance(rows, list):
                cat_items.append((col, {"top_values": {str(r.get("name")): r.get("count", r.get("metric")) for r in rows if isinstance(r, dict)}}))
    for col, info in cat_items[:20]:
        if _is_sensitive_column(str(col)):
            filtered_out.append({"item": f"Category counts for {col}", "reason": "sensitive_column_name"})
            continue
        top = (info or {}).get("top_values") if isinstance(info, dict) else None
        if isinstance(top, dict):
            safe_counts = {}
            for k, v in list(top.items())[:10]:
                label = str(k)
                if _contains_pii_value(label):
                    filtered_out.append({"item": f"{col} category '{label[:20]}'", "reason": "pii_category_label"})
                    continue
                try:
                    count_v = int(float(v))
                except Exception:
                    continue
                if count_v <= 1:
                    filtered_out.append({"item": f"{col} category '{label[:40]}'", "reason": "singleton_group_count_1"})
                    continue
                safe_counts[label[:60]] = count_v
            if safe_counts:
                add_candidate(f"{col} top category counts (non-singleton)", safe_counts, "category_counts", f"categorical_summary.{col}")

    # Deduplicate by label+value
    seen = set()
    deduped = []
    for item in candidates:
        key = (item["label"], json.dumps(item["value"], ensure_ascii=False, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    candidates = deduped[:max_items]

    exact_messages_preview = [
        {"role": "system", "content": "You are a data analyst. Explain ONLY the approved aggregate metrics provided. Do not invent missing figures or request raw rows."},
        {"role": "user", "content": f"Column names: {json.dumps(column_names[:200], ensure_ascii=False)}\nUser question: {str(user_question or '').strip()}\nApproved aggregate metrics: {json.dumps([{k:i[k] for k in ('label','value','unit_or_type')} for i in candidates if i.get('included_by_default')], ensure_ascii=False)}"},
    ]
    preview = {
        "preview_id": uuid4().hex,
        "preview_hash": _preview_hash(candidates),
        "candidate_items": candidates,
        "filtered_out_items": filtered_out[:100],
        "estimated_bytes": _json_bytes(exact_messages_preview),
        "exact_messages_preview": exact_messages_preview,
        "column_names": column_names[:200],
        "created_at": _now_iso(),
        "created_at_ts": time.time(),
        "expires_at": time.time() + _PREVIEW_TTL_SECONDS,
        "file_path": safe_path,
    }
    _PREVIEW_STORE[preview["preview_id"]] = preview
    return preview

def _privacy_audit_base(*, provider_used: str, model_used: str | None, context_mode: str, consent_given: bool, preview_id: str | None, privacy_guard_passed: bool, raw_rows_sent: int, sent_fields: list[str], column_names_sent: list[str], approved_summary_sent: list[dict[str, Any]] | None, filtered_out_items: list[dict[str, Any]], kept_local_items: list[str], exact_outbound_payload: Any) -> dict[str, Any]:
    payload = exact_outbound_payload if isinstance(exact_outbound_payload, dict) else None
    return {
        "request_id": uuid4().hex,
        "timestamp": _now_iso(),
        "provider_used": provider_used,
        "model_used": model_used,
        "context_mode": context_mode,
        "consent_given": bool(consent_given),
        "preview_id": preview_id,
        "privacy_guard_passed": bool(privacy_guard_passed),
        "raw_rows_sent": int(raw_rows_sent),
        "sent_fields": list(sent_fields or []),
        "column_names_sent": list(column_names_sent or []),
        "approved_summary_sent": approved_summary_sent,
        "filtered_out_items": list(filtered_out_items or []),
        "kept_local_items": list(kept_local_items or []),
        "payload_bytes": _json_bytes(payload) if payload is not None else 0,
        "exact_outbound_payload": payload,
    }


logger = logging.getLogger(__name__)

app = FastAPI(title="RowVault Data Quality API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(Access)


def output_root():
    return workspace.get() or OUTPUT_DIR


UPLOAD_DIR = OUTPUT_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

SAMPLE_DATASETS = [
    {
        "id": "retail-ops",
        "name": "Retail Operations",
        "description": "E-commerce orders with messy channels, duplicates, missing values, and a negative-quantity anomaly.",
        "path": "data/retail_operations_messy.csv",
        "format": "csv",
        "domain": "E-commerce",
        "issues": ["Mixed casing", "Missing values", "Negative quantity"],
    },
    {
        "id": "finance-expenses",
        "name": "Finance Expenses",
        "description": "Department spend with mixed currencies, duplicate invoices, missing amounts, and a cloud-cost spike.",
        "path": "data/finance_expenses_messy.csv",
        "format": "csv",
        "domain": "Finance",
        "issues": ["Mixed currencies", "Duplicate invoices", "Cost spike"],
    },
    {
        "id": "sales-demo",
        "name": "Sales Demo",
        "description": "Built-in sales dataset with formatting inconsistencies, duplicates, and outlier revenue.",
        "path": "data/dirty_sales.csv",
        "format": "csv",
        "domain": "Sales",
        "issues": ["Format drift", "Duplicates", "Revenue outlier"],
    },
]


class AnalyzeRequest(BaseModel):
    job_id: str | None = Field(None, max_length=64)
    file_path: str = Field(..., description="Absolute or project-relative dataset path")
    instructions: str = Field(
        default=(
            "Audit this dataset, preserve all rows, standardize messy values, compute KPIs and anomalies, "
            "and produce an executive-ready summary with chart-ready insights."
        )
    )
    selected_issue_ids: list[str] = Field(default_factory=list)
    skip_cleaning: bool = False


class InspectRequest(BaseModel):
    file_path: str


class GridRowsRequest(BaseModel):
    file_path: str
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=250)
    search: str = Field(default="", max_length=200)
    sort_column: str | None = Field(default=None, max_length=256)
    sort_direction: str = "asc"


class WorkflowRequest(BaseModel):
    job_id: str | None = Field(None, max_length=64)
    files: list[str]
    workflow: Workflow


class ChatRequest(BaseModel):
    reconciliation: WorkflowRequest | None = None
    message: str = Field(min_length=1, max_length=8000)
    approval: str | None = None
    offline: bool = False
    file_path: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)
    provider_mode: str | None = None
    model_name: str | None = None
    api_key: str | None = None
    custom_provider: str | None = None


class SummaryPreviewRequest(BaseModel):
    file_path: str | None = None
    user_question: str = ""
    max_items: int = Field(default=8, ge=1, le=10)
    source: str | None = "auto"  # auto|analyze|chat


class ExplainApprovedRequest(BaseModel):
    preview_id: str
    preview_hash: str
    selected_item_ids: list[str] = Field(default_factory=list)
    user_question: str = Field(..., min_length=1, max_length=4000)
    file_path: str | None = None
    consent_approved: bool = False
    provider_mode: str | None = "gemini"
    model_name: str | None = None
    api_key: str | None = None
    custom_provider: str | None = None


class ObsidianExportRequest(BaseModel):
    title: str = Field(default="RowVault Analyst Note")
    content: str
    dataset_name: str | None = None
    file_name: str | None = None
    file_path: str | None = None


def _json_load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _safe_path(file_path: str) -> Path:
    path = Path(str(file_path)).expanduser()
    if not path.is_absolute():
        path = (PROJECT_ROOT / path).resolve()
    else:
        path = path.resolve()
    roots = [output_root().resolve()]
    if workspace.get():
        if path in {(PROJECT_ROOT / item["path"]).resolve() for item in SAMPLE_DATASETS}:
            roots.append((PROJECT_ROOT / "data").resolve())
    else:
        roots.append((PROJECT_ROOT / "data").resolve())
    if path.suffix.lower() not in {".csv", ".xlsx", ".xls"} or not any(root in path.parents for root in roots):
        raise HTTPException(status_code=400, detail="Select a sample, upload or cleaned dataset.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path.name}")
    return path


def _dataset_meta(path: Path) -> dict[str, Any]:
    frame, resolved = _read_dataframe(str(path))
    numeric_cols = set(_numeric_columns(frame))
    date_cols = set(_date_columns(frame))
    columns = []
    for column in frame.columns:
        series = frame[column]
        dtype = str(series.dtype)
        if column in numeric_cols:
            kind = "number"
        elif column in date_cols:
            kind = "date"
        elif series.nunique(dropna=True) <= max(20, len(frame) * 0.2):
            kind = "category"
        else:
            kind = "text"
        non_missing = series[~series.map(_is_missing_like)]
        columns.append({
            "name": str(column),
            "dtype": dtype,
            "kind": kind,
            "missing": int(series.map(_is_missing_like).sum()),
            "unique": int(non_missing.nunique(dropna=True)),
            "sample": None if non_missing.empty else str(non_missing.iloc[0])[:80],
        })
    preview = frame.head(25).copy().where(pd.notnull(frame.head(25)), None)
    return {
        "dataset_id": frame.attrs.get("source_sha256"),
        "file_name": resolved.name,
        "file_path": str(resolved),
        "rows": int(len(frame)),
        "columns": int(len(frame.columns)),
        "column_names": [str(column) for column in frame.columns],
        "column_profiles": columns,
        "preview_rows": json.loads(preview.to_json(orient="records", date_format="iso")),
        "size_bytes": resolved.stat().st_size,
        "updated_at": datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc).isoformat(),
    }


def _sample_by_id(sample_id: str) -> dict[str, Any]:
    for item in SAMPLE_DATASETS:
        if item["id"] == sample_id:
            return item
    raise HTTPException(status_code=404, detail="Unknown sample dataset.")


def _engine_status() -> dict[str, Any]:
    local_ok, local_message, models = check_ollama_status()
    gemini_configured = is_configured_secret(_env_gemini_key())
    default_mode = default_chat_provider_mode()
    return {
        "active": "gemini" if default_mode == PROVIDER_ENV_GEMINI else "local",
        "provider_mode": default_mode,
        "model": None if default_mode == PROVIDER_ENV_GEMINI else LOCAL_MODEL_DEFAULT,
        "base_url": OLLAMA_BASE_URL,
        "local_available": local_ok,
        "local_message": local_message,
        "local_models": (models or [])[:8],
        "gemini_configured": gemini_configured,
        "cloud_available": gemini_configured,
        "privacy": "headers_only" if default_mode == PROVIDER_ENV_GEMINI else "local",
        "default_provider": "gemini" if default_mode == PROVIDER_ENV_GEMINI else "local",
    }


def _health_payload() -> dict[str, Any]:
    local_ok, local_message, models = check_ollama_status()
    engine = _engine_status()
    gemini_configured = bool(engine.get("gemini_configured"))
    return {
        "status": "ok",
        "service": "rowvault-backend",
        "python_backend": "connected",
        "providers": {
            "local_ollama": {"available": local_ok, "message": local_message, "models": (models or [])[:8]},
            "gemini": {"configured": gemini_configured, "mode": "headers_only", "note": "Configured via GEMINI_API_KEY env var" if gemini_configured else "Set GEMINI_API_KEY in .env to enable Gemini (headers-only)."},
            "modes": [PROVIDER_LOCAL, PROVIDER_ENV_GEMINI],
        },
        "engine": engine,
        "defaults": {
            "provider_mode": engine["provider_mode"],
            "model_name": engine["model"],
            "base_url": engine["base_url"],
            "default_provider": engine.get("default_provider"),
        },
    }


def _numeric(value: Any) -> float | None:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return None
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _build_cleaning_diff(verification: dict[str, Any], audit_log: list[dict[str, Any]], before_rows: int) -> dict[str, Any]:
    changes_by_column: dict[str, int] = {}
    flag_counts: dict[str, int] = {}
    for entry in audit_log:
        column = str(entry.get("column") or entry.get("issue") or "row")
        action = str(entry.get("action") or "")
        rows_affected = entry.get("rows_affected")
        increment = int(rows_affected) if str(rows_affected or "").isdigit() else 1
        if action and action not in {"ROW_KEPT", "no_changes"}:
            changes_by_column[column] = changes_by_column.get(column, 0) + increment
        flag_value = entry.get("issue_flag") or entry.get("audit_flag") or ""
        for flag in str(flag_value).split("|"):
            flag = flag.strip()
            if flag and flag != "CLEAN":
                flag_counts[flag] = flag_counts.get(flag, 0) + increment
    top_columns = [
        {"column": name, "changes": count}
        for name, count in sorted(changes_by_column.items(), key=lambda item: (-item[1], item[0]))[:8]
    ]
    rows_after = int(verification.get("rows_after", before_rows))
    rows_before = int(verification.get("rows_before") or before_rows or 0)
    return {
        "rows_before": rows_before,
        "rows_after": rows_after,
        "rows_preserved_pct": round((rows_after / rows_before) * 100, 2) if rows_before else 100.0,
        "completeness_before_pct": None,
        "completeness_after_pct": None,
        "flag_counts": flag_counts,
        "top_changed_columns": top_columns,
        "audit_entry_count": len(audit_log),
    }


def _series_payload(frame: pd.DataFrame, max_points: int = 24) -> list[dict[str, Any]]:
    resolved = _resolve_columns(frame)
    metric = resolved.get("revenue") or (resolved.get("numeric_columns") or [None])[0]
    date_col = resolved.get("date")
    category_col = resolved.get("category")
    payload: list[dict[str, Any]] = []
    if date_col and metric and date_col in frame.columns and metric in frame.columns:
        work = frame[[date_col, metric]].copy()
        work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
        work[metric] = pd.to_numeric(work[metric], errors="coerce")
        work = work.dropna(subset=[date_col, metric]).sort_values(date_col)
        if not work.empty:
            grouped = work.groupby(work[date_col].dt.to_period("D"))[metric].sum().reset_index()
            grouped[date_col] = grouped[date_col].astype(str)
            for _, row in grouped.tail(max_points).iterrows():
                payload.append({"label": str(row[date_col]), "value": round(float(row[metric]), 2)})
    if not payload and category_col and metric and category_col in frame.columns and metric in frame.columns:
        work = frame[[category_col, metric]].copy()
        work[metric] = pd.to_numeric(work[metric], errors="coerce")
        grouped = work.dropna(subset=[metric]).groupby(category_col)[metric].sum().sort_values(ascending=False).head(max_points)
        for label, value in grouped.items():
            payload.append({"label": str(label), "value": round(float(value), 2)})
    return payload


def _completeness(frame: pd.DataFrame) -> float:
    total = int(frame.size) or 1
    missing = int(frame.apply(lambda column: column.map(_is_missing_like)).sum().sum())
    return round(((total - missing) / total) * 100, 2)


def _kpis(frame_before: pd.DataFrame, cleaned: pd.DataFrame, analysis: dict[str, Any], verification: dict[str, Any]) -> list[dict[str, Any]]:
    resolved = _resolve_columns(cleaned)
    numeric_cols = resolved.get("numeric_columns") or []
    metric_col = resolved.get("revenue") or (numeric_cols[0] if numeric_cols else None)
    metric_total = None
    if metric_col and metric_col in cleaned.columns and not analysis.get("mixed_currencies"):
        metric_total = pd.to_numeric(cleaned[metric_col], errors="coerce").sum()
    anomalies_obj = analysis.get("anomalies")
    if isinstance(anomalies_obj, dict):
        anomalies = int(anomalies_obj.get("count") or 0)
    elif isinstance(anomalies_obj, list):
        anomalies = len(anomalies_obj)
    else:
        anomalies = int(analysis.get("anomaly_count") or 0)
    before_comp = _completeness(frame_before)
    after_comp = _completeness(cleaned)
    rows_before = int(verification.get("rows_before") or len(frame_before))
    rows_after = int(verification.get("rows_after") or len(cleaned))
    cards = [
        {
            "label": "Total records",
            "value": rows_after,
            "display": f"{rows_after:,}",
            "delta": f"{rows_after - rows_before:+,} rows",
            "tone": "neutral",
        },
        {
            "label": "Data health",
            "value": after_comp,
            "display": f"{after_comp:.1f}%",
            "delta": f"{after_comp - before_comp:+.1f} pts",
            "tone": "positive" if after_comp >= before_comp else "warning",
        },
    ]
    if metric_col and metric_total is not None and not pd.isna(metric_total):
        cards.append({
            "label": metric_col,
            "value": round(float(metric_total), 2),
            "display": f"{float(metric_total):,.2f}",
            "delta": "profiled from cleaned data",
            "tone": "positive",
        })
    cards.append({
        "label": "Anomalies detected",
        "value": anomalies,
        "display": str(anomalies),
        "delta": "flagged for review",
        "tone": "negative" if anomalies > 0 else "positive",
    })
    return cards


def _chart_payload(charts: dict[str, Any], cleaned: pd.DataFrame) -> dict[str, Any]:
    figures = charts.get("figures") or {}
    simplified: dict[str, Any] = {}
    for name, fig in figures.items():
        if not isinstance(fig, dict):
            continue
        data = fig.get("data") or []
        if not data:
            continue
        trace = data[0]
        x = trace.get("x") or []
        y = trace.get("y") or []
        points = []
        horizontal = str(trace.get("orientation") or "") == "h"
        for label, value in list(zip(x, y))[:60]:
            if horizontal:
                num = _numeric(label)
                text = str(value)
            else:
                num = _numeric(value)
                text = str(label)
            if num is None:
                continue
            points.append({"label": text, "value": num})
        if points:
            trace_type = str(trace.get("type") or "bar")
            mode = str(trace.get("mode") or "")
            kind = "line" if trace_type == "scatter" and "lines" in mode else ("scatter" if trace_type == "scatter" else trace_type)
            layout_title = (fig.get("layout") or {}).get("title")
            title = layout_title.get("text") if isinstance(layout_title, dict) else str(layout_title or "")
            simplified[name] = {
                "title": title or name.replace("_", " ").title(),
                "points": points,
                "kind": kind,
            }
    if not simplified:
        points = _series_payload(cleaned)
        if points:
            simplified["primary_metric"] = {"title": "Primary metric trend", "points": points, "kind": "line"}
    return simplified


def _report_markdown() -> str | None:
    if not REPORT_PATH.exists():
        return None
    try:
        return REPORT_PATH.read_text(encoding="utf-8")
    except Exception:
        return None


def _analysis_response(source_path, before, cleaned, analysis, audit_log, charts, folder, report_md, mixed):
    verification = {"rows_before": len(before), "rows_after": len(cleaned)}
    DEFAULT_CLEANED = folder / "cleaned_data.csv"
    AUDIT_LOG_PATH = folder / "audit_log.csv"
    REPORT_PATH = folder / "summary.md"
    EXCEL_REPORT_PATH = folder / "report.xlsx"
    CHARTS_PATH = folder / "charts.json"
    cleaning_diff = _build_cleaning_diff(verification if isinstance(verification, dict) else {}, audit_log, len(before))
    cleaning_diff["completeness_before_pct"] = _completeness(before)
    cleaning_diff["completeness_after_pct"] = _completeness(cleaned)
    cleaning_diff["audit_preview"] = audit_log[:12]
    cleaning_diff["audit_entries"] = audit_log
    preview = cleaned.head(25).copy().where(pd.notnull(cleaned.head(25)), None)
    numeric_metrics = analysis.get("numeric_metrics") or {}
    for metric in numeric_metrics.values():
        if isinstance(metric, dict):
            metric["average"] = metric.get("mean")
    group_breakdowns = analysis.get("group_breakdowns") or {}
    return {
        "status": "success",
        "source": {"file_name": source_path.name, "file_path": str(source_path)},
        "dataset": _dataset_meta(source_path),
        "cleaned": {
            "file_path": str(DEFAULT_CLEANED),
            "rows": int(len(cleaned)),
            "columns": int(len(cleaned.columns)),
            "column_names": [str(column) for column in cleaned.columns],
            "preview_rows": json.loads(preview.to_json(orient="records", date_format="iso")),
        },
        "kpis": _kpis(before, cleaned, analysis, verification if isinstance(verification, dict) else {}),
        "summary": {
            "numeric_metrics": numeric_metrics,
            "group_breakdowns": group_breakdowns,
            "top_n": {
                column: values[:10]
                for column, values in group_breakdowns.items()
                if isinstance(values, list)
            },
        },
        "cleaning": cleaning_diff,
        "anomalies": analysis.get("anomalies") if isinstance(analysis.get("anomalies"), list) else [],
        "anomaly_count": len(analysis.get("anomalies") or []) if isinstance(analysis.get("anomalies"), list) else 0,
        "charts": {} if mixed else _chart_payload(charts, cleaned),
        "report": {
            "markdown": report_md,
            "report_path": str(REPORT_PATH) if REPORT_PATH.exists() else None,
            "excel_path": str(EXCEL_REPORT_PATH),
        },
        "artifacts": {
            "cleaned_csv": str(DEFAULT_CLEANED),
            "audit_log_csv": str(AUDIT_LOG_PATH),
            "executive_report_xlsx": str(EXCEL_REPORT_PATH),
            "charts_json": str(CHARTS_PATH),
        },
        "trace": [
            {"step": 1, "label": "Schema scan", "status": "done", "detail": "Profiled columns and types"},
            {"step": 2, "label": "Cleaning messy rows", "status": "done", "detail": "Applied local cleaning policy"},
            {"step": 3, "label": "Anomaly detection", "status": "done", "detail": "Flagged outliers and risky records"},
            {"step": 4, "label": "Generating insights", "status": "done", "detail": "Built KPIs, charts, and report"},
        ],
    }



def _inspect_dataset(source: Path) -> dict[str, Any]:
    frame, resolved = _read_dataframe(str(source))
    issues: list[dict[str, Any]] = []
    missing_by_col = {
        str(column): int(frame[column].map(_is_missing_like).sum())
        for column in frame.columns
    }
    total_missing = int(sum(missing_by_col.values()))
    dup_count = int(frame.duplicated().sum())
    if dup_count > 0:
        issues.append({
            "id": "duplicates",
            "title": "Duplicate rows",
            "description": f"Remove {dup_count} exact duplicate rows from the cleaned copy.",
            "affected_rows": dup_count,
            "recommended_action": "remove_exact_duplicates",
            "default_enabled": True,
        })
    if total_missing > 0:
        missing_cols = {col: count for col, count in missing_by_col.items() if count > 0}
        top = sorted(missing_cols.items(), key=lambda x: -x[1])[:3]
        detail = ", ".join([f"{k}: {v}" for k, v in top])
        issues.append({
            "id": "missing_values",
            "title": "Missing values",
            "description": f"Fill missing values using median/mode rules. Affected columns: {detail}.",
            "affected_rows": int(sum(missing_cols.values())),
            "recommended_action": "impute_missing",
            "default_enabled": True,
        })
    mixed_cols = []
    for col in frame.columns:
        sample = frame[col].dropna().astype(str).head(40).tolist()
        if any(any(sym in v for sym in ["$", "€", "₼", "£"]) or "%" in v for v in sample):
            mixed_cols.append(str(col))
    date_cols = [str(col) for col in _date_columns(frame)]
    non_iso_dates = []
    for col in date_cols:
        values = frame[col].tolist()
        if any(
            not _is_missing_like(value)
            and _normalize_date(value) is not None
            and str(value) != _normalize_date(value)
            for value in values
        ):
            non_iso_dates.append(col)
    if mixed_cols or non_iso_dates:
        parts = []
        if mixed_cols:
            parts.append(f"numeric/currency/percent strings in: {', '.join(mixed_cols[:5])}")
        if non_iso_dates:
            parts.append(f"mixed date formats in: {', '.join(non_iso_dates[:5])}")
        issues.append({
            "id": "format_normalization",
            "title": "Formatting / date / currency anomalies",
            "description": "Normalize " + "; ".join(parts) + ".",
            "affected_rows": int(len(frame)),
            "recommended_action": "normalize_formats",
            "default_enabled": True,
        })
    outlier_rows = 0
    outlier_cells = 0
    for col in _numeric_columns(frame, exclude=date_cols):
        series = pd.to_numeric(frame[col].map(_numeric_value), errors="coerce")
        valid = series.dropna()
        if len(valid) < 4:
            continue
        std = valid.std(ddof=0)
        q1, q3 = valid.quantile(0.25), valid.quantile(0.75)
        iqr = q3 - q1
        mask = pd.Series(False, index=frame.index)
        if std and std > 0:
            mask = mask | (((series - valid.mean()) / std).abs() > 2.5)
        if iqr and iqr > 0:
            mask = mask | (series > q3 + 1.5 * iqr) | (series < q1 - 1.5 * iqr)
        count = int(mask.fillna(False).sum())
        if count:
            outlier_cells += count
            outlier_rows = max(outlier_rows, count)
    if outlier_rows > 0:
        issues.append({
            "id": "outliers",
            "title": "Outlier values",
            "description": f"Flag {outlier_cells} potential outlier cells (z-score / IQR) for review; values are preserved.",
            "affected_rows": outlier_rows,
            "recommended_action": "flag_outliers",
            "default_enabled": True,
        })
    if not issues:
        issues.append({
            "id": "no_major_issues",
            "title": "No major issues detected",
            "description": "Dataset appears structurally clean. You can still run the standard profiling pipeline.",
            "affected_rows": 0,
            "recommended_action": "profile_only",
            "default_enabled": True,
        })

    script = _executed_cleaning_script(source)
    return {
        "status": "success",
        "source": {"file_name": resolved.name, "file_path": str(resolved)},
        "dataset": _dataset_meta(resolved),
        "issues": issues,
        "proposed_script": script,
    }
@app.get("/api/health")
def health() -> dict[str, Any]:
    return _health_payload()


@app.get("/api/datasets/samples")
def list_samples() -> dict[str, Any]:
    items = []
    for item in SAMPLE_DATASETS:
        path = (PROJECT_ROOT / item["path"]).resolve()
        meta = _dataset_meta(path)
        items.append({**item, "file_path": str(path), "rows": meta["rows"], "columns": meta["columns"], "size_bytes": meta["size_bytes"]})
    return {"items": items}


@app.get("/api/datasets/sample/{sample_id}")
def get_sample(sample_id: str) -> dict[str, Any]:
    item = _sample_by_id(sample_id)
    path = (PROJECT_ROOT / item["path"]).resolve()
    return {**item, "dataset": _dataset_meta(path)}


@app.post("/api/datasets/rows")
def get_dataset_rows(request: GridRowsRequest) -> dict[str, Any]:
    path = _safe_path(request.file_path)
    frame, _ = _read_dataframe(str(path))
    resolved = _resolve_columns(frame)
    for column in resolved.get("numeric_columns", []):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column].map(_numeric_value), errors="coerce")
    if request.search.strip():
        query = request.search.strip()[:200]
        matches = frame.astype("string").apply(lambda column: column.str.contains(query, case=False, regex=False, na=False))
        frame = frame.loc[matches.any(axis=1)]
    total = int(len(frame))
    if request.sort_column and request.sort_column in frame.columns:
        ascending = request.sort_direction.lower() != "desc"
        frame = frame.sort_values(request.sort_column, ascending=ascending, na_position="last", kind="stable")
    start = request.offset
    subset = frame.iloc[start : start + request.limit]
    lineage = path.parent / "lineage.csv"
    source_indices = subset.index
    dataset_id = frame.attrs.get("source_sha256", "")
    if path.name == "cleaned_data.csv" and lineage.is_file():
        source_indices = pd.read_csv(lineage)["source_row"].iloc[subset.index].to_numpy() - 2
        dataset_id = _json_load(path.parent / "audit.json", {}).get("operation", {}).get("dataset_id", dataset_id)
    return {
        "row_ids": [f"{dataset_id}:{i+2}" for i in source_indices],
        "rows": json.loads(subset.to_json(orient="records", date_format="iso")),
        "indices": [int(index) for index in subset.index.tolist()],
        "total": total,
    }


@app.post("/api/upload")
async def upload_dataset(file: UploadFile = File(...)) -> dict[str, Any]:
    expire(output_root(), int(os.getenv("ROWVAULT_RETENTION_HOURS", "0")))
    suffix = Path(file.filename or "upload.csv").suffix.lower()
    if suffix not in {".csv", ".xlsx", ".xls"}:
        raise HTTPException(status_code=400, detail="Only CSV/XLSX/XLS files are supported.")
    return await run_in_threadpool(_store_upload, file, suffix)


def _store_upload(file, suffix):
    import codecs
    directory = output_root() / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(file.filename).name)[-130:]
    staging = directory / f".{uuid.uuid4().hex}.pending{suffix}"
    warning = None
    limit = 64 if workspace.get() else 512
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    digest = hashlib.sha256()
    try:
        with staging.open("xb") as handle:
            while block := file.file.read(1024 * 1024):
                if handle.tell() + len(block) > limit * 1024**2:
                    raise HTTPException(413, f"File exceeds {limit} MiB.")
                if suffix == ".csv":
                    if b"\0" in block:
                        raise ValueError("Unsupported encoding")
                    try:
                        if not warning:
                            decoder.decode(block)
                    except UnicodeDecodeError:
                        warning = "Read as Latin-1. Check accented characters or save as UTF-8 CSV."
                digest.update(block)
                handle.write(block)
            handle.flush()
            os.fsync(handle.fileno())
        target = directory / f"{digest.hexdigest()[:10]}_{name}"
        if target.is_file() and not target.is_symlink():
            os.utime(target, None)
            dataset = _dataset_meta(target)
            dataset.update(file_name=target.name, file_path=str(target))
            return {"status": "success", "dataset": dataset, "warning": warning}
        dataset = _dataset_meta(staging)
        staging.rename(target)
        dataset.update(file_name=target.name, file_path=str(target))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Cannot read this file. Check the header and data rows, or save as UTF-8 CSV or XLSX.") from exc
    finally:
        staging.unlink(missing_ok=True)
    return {"status": "success", "dataset": dataset, "warning": warning}


def _executed_cleaning_script(source: Path, selected_issue_ids: list[str] | None = None, skip_cleaning: bool = False, apply_defaults: bool = True) -> str:
    # Keep the downloadable script aligned with the exact local implementation.
    return "\n".join([
        "from backend.main import AnalyzeRequest, analyze",
        f"request = AnalyzeRequest(file_path={str(source)!r}, skip_cleaning={skip_cleaning!r})",
        "if __name__ == '__main__':",
        "    print(analyze(request)['cleaned']['file_path'])",
    ])


class RestoreRequest(InspectRequest):
    version: str | None = None


def head_file(source):
    return output_root() / "heads" / (hashlib.sha256(str(source).encode()).hexdigest() + ".json")


def save_head(source, version):
    atomic_json(head_file(source), {"version": version})


def versions(source):
    for folder in run_directories(output_root()):
        item = folder / "version.json"
        if item.is_file() and (folder / "cleaned_data.csv").is_file() and _json_load(folder / "sources.json", []) == [str(source)]:
            yield {"version": folder.name, "time": item.stat().st_mtime}


@app.get("/api/datasets/history")
def history():
    uploads = output_root() / "uploads"
    sources = sorted((f for f in uploads.glob("*") if f.is_file() and not f.is_symlink()
                      and re.fullmatch(r"[a-f0-9]{10}_.+\.(csv|xlsx|xls)", f.name, re.I)),
                     key=lambda f: (f.stat().st_mtime, f.name), reverse=True)
    seen = set()
    items = []
    for source in sources:
        name = source.name[11:]
        if name in seen:
            continue
        seen.add(name)
        items.append({"file_path": str(source), "name": name})
    return {"principal": principal.get(), "items": items}


@app.post("/api/datasets/open")
def open_dataset(request: InspectRequest):
    source = _safe_path(request.file_path)
    items = sorted(versions(source), key=lambda x: x["time"], reverse=True)
    head = _json_load(head_file(source), {}).get("version")
    current = None
    if head and any(item["version"] == head for item in items):
        current = _json_load(output_root() / "runs" / head / "version.json", None)
    return {"dataset": _dataset_meta(source), "versions": items, "analysis": current}


@app.post("/api/datasets/restore")
def restore(request: RestoreRequest):
    source = _safe_path(request.file_path)
    if request.version is not None and not any(x["version"] == request.version for x in versions(source)):
        raise HTTPException(404, "This version is unavailable.")
    save_head(source, request.version)
    return open_dataset(request)


@app.post("/api/inspect")
def inspect_dataset(request: InspectRequest) -> dict[str, Any]:
    source = _safe_path(request.file_path)
    return _inspect_dataset(source)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    return status(job_id)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    return status(job_id, True)


@app.post("/api/workflows/run")
def run_rules(request: WorkflowRequest):
    with operation(request.job_id):
        return _run_rules(request)


def _run_rules(request):
    paths = [_safe_path(f) for f in request.files]
    folder = output_root() / "runs" / uuid4().hex
    try:
        result, frames = run_workflow(paths, request.workflow)
        export_report(folder, result, frames)
        checkpoint("Publishing report")
        atomic_json(folder / "sources.json", list(map(str, paths)))
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)[:300]) from exc
    finally:
        if folder.exists() and not (folder / "sources.json").exists():
            shutil.rmtree(folder, ignore_errors=True)
    # Bound the preview. The complete reconciliation is in audit.json.
    details = result.pop("details")
    if hasattr(details, "stream"):
        preview = (details.exceptions + details.matches)[:100]
        details.stream.close()
    else:
        preview = sorted(details, key=lambda row: row["status"] == "matched")[:100]
    return {**result, "run": folder.name, "total": len(details), "details": preview}


@app.get("/api/runs/{run}/{artifact}")
def run_file(run: str, artifact: str):
    if not re.fullmatch("[a-f0-9]{32}", run) or artifact not in {
        "report.xlsx", "audit.json", "summary.html", "cleaned_data.csv"
    }:
        raise HTTPException(404, "Unknown artifact.")
    path = output_root() / "runs" / run / artifact
    if not path.is_file() or not (path.parent / "sources.json").is_file():
        raise HTTPException(404, "Report has expired. Run the workflow again.")
    return FileResponse(path, filename=artifact)


@app.delete("/api/datasets/upload")
def delete_upload(request: InspectRequest):
    try:
        source = _safe_path(request.file_path)
        remove_upload(output_root(), source)
        head_file(source).unlink(missing_ok=True)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, "Could not remove the selected upload and its derived reports.") from exc
    return {"deleted": True}


@app.post("/api/datasets/export/{kind}")
def export_dataset(kind: str, request: InspectRequest):
    if kind not in {"csv", "json", "xlsx"}:
        raise HTTPException(400, "Choose CSV, JSON or XLSX.")
    path = _safe_path(request.file_path)
    if path.suffix.lower() == "." + kind:
        return FileResponse(path)
    frame, _ = _read_dataframe(path)
    if kind == "json":
        return Response(frame.to_json(orient="records", date_format="iso", force_ascii=False),
                        media_type="application/json")
    if kind == "csv":
        return Response(frame.to_csv(index=False), media_type="text/csv")
    output = io.BytesIO()
    workbook(output, [frame], [{"source": path.name, "rows": len(frame)}], [], [], raw=True)
    return Response(output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/datasets/original")
def original(request: InspectRequest):
    path = _safe_path(request.file_path)
    return FileResponse(path, filename=path.name)


@app.post("/api/analyze")
def analyze(request: AnalyzeRequest) -> dict[str, Any]:
    with operation(request.job_id):
        folder = output_root() / "runs" / uuid4().hex
        try:
            return _clean_version(request, folder)
        finally:
            if folder.exists() and not (folder / "version.json").exists():
                shutil.rmtree(folder, ignore_errors=True)


def _clean_version(request, folder):
    from backend.tools import clean_frame, _compute_analysis, _build_figures, _sanitize
    source = _safe_path(request.file_path)
    before, _ = _read_dataframe(source)
    dataset_id = before.attrs["source_sha256"]
    checkpoint("Cleaning", len(before))
    folder.mkdir(parents=True)
    timestamp = _now_iso()
    if request.skip_cleaning:
        cleaned, retained, audit = before.copy(), before, []
    else:
        cleaned, audit, _, _, retained = clean_frame(before)
    checkpoint("Computing metrics", len(cleaned))
    cleaned.to_csv(folder / "cleaned_data.csv", index=False)
    parameters = {} if request.skip_cleaning else {
        "deduplicate": "exact first", "impute": "median/mode/unknown", "outliers": "flag IQR and z-score"}
    for entry in audit:
        entry.update(time=timestamp, affected=1, row_id=f"{dataset_id}:{entry['row_number']}")
    pd.DataFrame(audit).to_csv(folder / "audit_log.csv", index=False)
    pd.DataFrame({"source_row": retained.index + 2}).to_csv(folder / "lineage.csv", index=False)
    mixed = any(str(c).casefold() in {"currency","ccy","currency_code","valyuta"} and
                before[c].nunique(dropna=False) > 1 for c in before)
    charts = {"figures": {}}
    if mixed:
        analysis = {"mixed_currencies": True, "anomalies": [
            {"metric": a["column"], "value": a["original_value"], "direction": "outlier",
             "rules_triggered": ["review within currency"]} for a in audit if a["action"] == "flag_outlier"]}
    else:
        analysis = _compute_analysis(cleaned)
        try:
            charts["figures"] = {name: json.loads(fig.to_json()) for name, fig in _build_figures(analysis).items()}
        except (ValueError, TypeError, KeyError, IndexError):
            logger.warning("Using basic metric chart for this schema.")
        analysis.pop("primary_metric_values", None)
        analysis = _sanitize(analysis)
    (folder / "charts.json").write_text(json.dumps(charts), encoding="utf8")
    count = len(analysis.get("anomalies", []))
    report = (f"# Data quality audit\n\n{source.name} · {timestamp}\n\n"
              f"Rows: {len(before)} → {len(cleaned)}. Audit events: {len(audit)}. "
              f"Anomalies for review: {count}.\n")
    if mixed:
        report += "Multiple currencies detected. Use Reconcile for separate currency totals."
    (folder / "summary.md").write_text(report, encoding="utf8")
    result = _analysis_response(source, before, cleaned, analysis, audit, charts, folder, report, mixed)
    result.update(run=folder.name, executed_script=_executed_cleaning_script(source, skip_cleaning=request.skip_cleaning),
                  script_language="python", skipped_cleaning=request.skip_cleaning)
    cleaning = result["cleaning"]
    cleaning["operation"] = {"time": timestamp, "action": "skip" if request.skip_cleaning else "clean",
                             "parameters": parameters, "dataset_id": dataset_id,
                             "affected": len({r["row_number"] for r in audit})}
    workbook(folder / "report.xlsx", [cleaned], [{k: v for k, v in cleaning.items()
             if k not in {"audit_entries", "audit_preview"}}], result["anomalies"], audit)
    (folder / "audit.json").write_text(json.dumps(cleaning, default=str), encoding="utf8")
    (folder / "sources.json").write_text(json.dumps([str(source)]), encoding="utf8")
    cleaning["audit_entries"] = audit[:200]
    result["anomalies"] = result["anomalies"][:100]
    checkpoint("Publishing version")
    atomic_json(folder / "version.json", result)
    save_head(source, folder.name)
    return result


def _normalize_history(items: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    history: list[dict[str, str]] = []
    for item in items or []:
        role = str((item or {}).get("role") or "user")
        content = str((item or {}).get("content") or "")
        if content.strip():
            history.append({"role": role, "content": content})
    return history


def _obsidian_vault_path() -> Path | None:
    raw = (os.getenv("OBSIDIAN_VAULT_PATH") or "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def _save_to_obsidian(*, title: str, answer: str, dataset_name: str, trace: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    vault = _obsidian_vault_path()
    if not vault:
        return {"obsidian_saved": False, "obsidian_error": "OBSIDIAN_VAULT_PATH is not configured."}
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in (title or "RowVault_Report")).strip("_")[:60] or "RowVault_Report"
    filename = f"{safe}_{stamp}.md"
    markdown = build_obsidian_markdown(
        report_title=title,
        dataset_name=dataset_name,
        kpi_dict={},
        summary_bullets=[line.strip("- ").strip() for line in str(answer or "").splitlines() if line.strip()][:8],
        dax_snippets="",
        audit_summary="Generated from RowVault web workspace.",
    )
    trace_list = list(trace or [])
    result = save_report_via_mcp(str(vault), filename, markdown, trace_list)
    return {
        "obsidian_saved": result.get("status") == "success",
        "obsidian_path": result.get("path"),
        "obsidian_transport": result.get("transport"),
        "obsidian_error": result.get("error"),
    }


def _transcribe_audio_bytes(content: bytes, mime_type: str = "audio/webm") -> str:
    raise HTTPException(
        status_code=501,
        detail="Voice transcription is unavailable in offline mode. Use text chat instead.",
    )


def _wants_obsidian_save(message: str) -> bool:
    q = (message or "").lower()
    keys = ["obsidian", "vault", "save to obsidian", "export to obsidian", "qeyde al", "obsidiana", "yadda saxla obsidian"]
    return any(k in q for k in keys)


def _prepare(request: ChatRequest):
    from backend.plans import provider_request
    if request.reconciliation:
        if request.reconciliation.files[:1] != [request.file_path]:
            raise HTTPException(400, "The first mapping must match the selected source.")
        for path in request.reconciliation.files:
            _safe_path(path)
    if request.offline or not request.file_path:
        raise HTTPException(400, "Choose a dataset and enable AI before requesting a plan.")
    try:
        return provider_request(request.message, _safe_path(request.file_path), request.provider_mode, request.model_name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/chat/review")
def review(request: ChatRequest):
    from backend.plans import fingerprint
    body, _ = _prepare(request)
    return {"body": body, "approval": fingerprint(body)}


def _preview_query_rows(rows, limit=5):
    return json.dumps(rows[:limit], ensure_ascii=False, default=str)


def _format_plan_answer(plan, result, rows, frame, trace):
    from backend.plans import CLEANING_ACTIONS
    parts = []
    cleaning = [entry for entry in trace if entry.get("action") in CLEANING_ACTIONS]
    if cleaning:
        parts.append("Executed locally in memory; original file unchanged.")
        for entry in cleaning:
            parts.append(
                f"{entry['action']} affected {entry.get('affected', 0)} row(s) "
                f"({entry.get('rows_before', 0)} -> {entry.get('rows_after', 0)})."
            )
    analytical = [step.action for step in plan.steps if step.action not in CLEANING_ACTIONS]
    if not analytical:
        return " ".join(parts)
    if "describe_dataset" in analytical:
        lines = [f"Dataset has {len(frame)} rows and {len(frame.columns)} columns."]
        for row in rows[:60]:
            if isinstance(row, dict) and "column" in row:
                lines.append(
                    f"- {row.get('column')} ({row.get('dtype')}): {row.get('non_null')} non-null, "
                    f"{row.get('missing')} missing, {row.get('unique')} distinct"
                )
        if len(rows) > 60:
            lines.append(f"... and {len(rows) - 60} more columns.")
        return (" ".join(parts) + "\n" if parts else "") + "\n".join(lines)
    if plan.steps[-1].action == "count_rows":
        count = rows[0].get("count", 0) if rows and isinstance(rows[0], dict) else int(len(result))
        summary = f"{count} rows match the request."
        return (" ".join(parts) + " " if parts else "") + summary
    prefix = f"{len(result)} result rows."
    if parts:
        prefix = " ".join(parts) + " " + prefix
    label = " Grouped/aggregated result:" if plan.steps[-1].action == "group_aggregate" else ""
    detail = _preview_query_rows(rows)
    if len(result) > len(rows[:5]):
        detail += f" (showing first 5 of {len(result)} result rows)"
    return f"{prefix}{label} {detail}".strip()


@app.post("/api/chat")
def chat(request: ChatRequest):
    from backend.plans import (
        CLEANING_ACTIONS, SUPPORTED_ACTIONS_HINT, execute, fingerprint, is_schema_question,
        metadata_answer, response_plain_text, respond_text, try_parse_plan, translate,
    )
    body, frame = _prepare(request)
    mode = request.provider_mode
    if request.approval != fingerprint(body):
        raise HTTPException(409, "Review the current request before sending.")
    audit = _privacy_audit_base(
        provider_used="ollama" if mode == "local" else mode, model_used=body["model"],
        context_mode="headers_only", consent_given=True, preview_id=None,
        privacy_guard_passed=True, raw_rows_sent=0,
        sent_fields=["column_names", "dtypes", "row_count", "null_counts", "question"],
        column_names_sent=list(frame.columns), approved_summary_sent=None, filtered_out_items=[],
        kept_local_items=["original file", "rows", "cell values", "history", "results", "audit log"],
        exact_outbound_payload=body,
    )
    conversational = _is_simple_conversational_message(request.message)
    schema = is_schema_question(request.message)
    result = None
    plan = None
    trace = []
    kind = None
    answer = ""
    try:
        if conversational or schema:
            content = respond_text(body, mode).strip()
            if schema:
                schema_plan = try_parse_plan(content)
                if schema_plan is not None and not all(step.action == "describe_dataset" for step in schema_plan.steps):
                    schema_plan = None
                if schema_plan is not None:
                    plan = schema_plan
                else:
                    answer = response_plain_text(content) or metadata_answer(frame)
                    payload, kind = {"status": "success", "kind": "schema", "answer": answer}, "schema"
            else:
                answer = content or "Hello! I'm ready to help analyze this dataset. Ask about cleaning, totals, anomalies, exports, or reconciliation."
                payload, kind = {"status": "success", "kind": "conversation", "message": answer}, "conversation"
        if plan is None and not conversational and not (schema and kind == "schema"):
            plan = translate(body, mode)
        if plan is not None:
            def compare_selected():
                selection = request.reconciliation
                if not selection or len(selection.files) < 2 or selection.files[0] != request.file_path:
                    raise ValueError("Select the source files and mappings in Reconcile first.")
                result = run_rules(selection)
                return result["pairs"]

            if any(step.action == "reconcile_files" for step in plan.steps) and len(plan.steps) != 1:
                raise ValueError("Reconciliation requires a standalone plan.")
            result, trace = execute(frame, plan, compare_selected)
            query_folder = output_root() / "runs" / uuid4().hex
            query_folder.mkdir(parents=True)
            sources = request.reconciliation.files if request.reconciliation else [request.file_path]
            (query_folder / "sources.json").write_text(json.dumps([str(_safe_path(path)) for path in sources]), encoding="utf8")
            (query_folder / "audit.json").write_text(json.dumps({"plan": plan.model_dump(), "audit": trace,
                "rows": json.loads(result.to_json(orient="records", date_format="iso"))}, ensure_ascii=False), encoding="utf8")
            rows = json.loads(result.head(100).to_json(orient="records", date_format="iso"))
            kind = ("cleaning" if any(step.action in CLEANING_ACTIONS for step in plan.steps)
                    else "schema" if all(step.action == "describe_dataset" for step in plan.steps) else "query")
            payload = {"status": "success", "run": query_folder.name, "plan": plan.model_dump(exclude_defaults=True),
                       "rows": rows, "row_count": len(result), "audit": trace, "kind": kind}
            answer = _format_plan_answer(plan, result, rows, frame, trace)
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        message = str(exc)
        if "Invalid or unsupported plan" in message:
            answer = message[:800]
        elif conversational:
            answer = message[:400] or "Could not complete that message."
        elif schema and plan is None:
            answer = message[:400] or "Could not answer the schema question."
        else:
            answer = f"Plan could not run: {message[:500]} {SUPPORTED_ACTIONS_HINT}".strip()
        payload, trace = {"status": "error", "error": answer}, []
    except Exception:
        answer = "Provider unavailable or plan failed. Check the endpoint, configuration and selected columns."
        payload, trace = {"status": "error", "error": answer}, []
    chart = None
    last_action = plan.steps[-1].action if plan is not None else None
    if (last_action in {"group_aggregate", "filter_rows", "sort_top_n", "count_rows"}
            and payload["status"] == "success" and result is not None
            and len(result.columns) == 2 and pd.api.types.is_numeric_dtype(result.iloc[:, 1])):
        points = [{"label": str(k), "value": float(v)} for k, v in result.head(30).itertuples(index=False, name=None)
                  if pd.notna(v) and _numeric(v) is not None]
        chart = {"title": f"{result.columns[1]} by {result.columns[0]}", "kind": "bar", "points": points}
    return {"status": payload["status"], "answer": answer, "payload": payload, "trace": trace, "chart": chart,
            "context_mode": "headers_only", "privacy_audit": audit, "provider_used": audit["provider_used"]}


@app.post("/api/chat/summary-preview")
def chat_summary_preview(request: SummaryPreviewRequest) -> dict[str, Any]:
    if not request.file_path:
        raise HTTPException(400, "Select a dataset first.")
    path = str(_safe_path(request.file_path))
    preview = _build_summary_preview(path, request.user_question, request.max_items)
    audit = _privacy_audit_base(
        provider_used="none_local_only",
        model_used=None,
        context_mode="approved_summary",
        consent_given=False,
        preview_id=preview["preview_id"],
        privacy_guard_passed=True,
        raw_rows_sent=0,
        sent_fields=[],
        column_names_sent=[],
        approved_summary_sent=None,
        filtered_out_items=preview.get("filtered_out_items", []),
        kept_local_items=["original_uploaded_file","raw_rows","cell_values","excel_metadata_sheets","full_computed_tables","audit_log_csv","python_execution_stdout"],
        exact_outbound_payload=None,
    )
    return {
        "status": "success",
        "provider_used": "none_local_only",
        "model_used": None,
        "context_mode": "approved_summary",
        "sent_fields": [],
        "column_names_sent": [],
        "privacy_audit": audit,
        **{k: preview[k] for k in ("preview_id","preview_hash","candidate_items","filtered_out_items","estimated_bytes","exact_messages_preview","created_at")},
    }


@app.post("/api/chat/explain-approved")
def chat_explain_approved(request: ExplainApprovedRequest) -> dict[str, Any]:
    raise HTTPException(403, "Metadata-only mode keeps aggregate metrics local.")


@app.post("/api/obsidian/export")
def export_obsidian(request: ObsidianExportRequest) -> dict[str, Any]:
    if os.getenv("ROWVAULT_OFFLINE", "").lower() in {"1", "true"}:
        raise HTTPException(403, "Integrations are disabled in offline mode.")
    content = (request.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Content is required.")
    dataset_name = request.dataset_name or request.file_name or (Path(request.file_path).name if request.file_path else "dataset")
    result = _save_to_obsidian(
        title=request.title,
        answer=content,
        dataset_name=dataset_name,
        trace=[],
    )
    if not result.get("obsidian_saved"):
        raise HTTPException(status_code=400, detail=result.get("obsidian_error") or "Obsidian export failed.")
    return {"status": "success", **result}


@app.post("/api/voice-command")
async def voice_command(
    audio: UploadFile = File(...),
    file_path: str | None = Form(default=None),
    dataset_id: str | None = Form(default=None),
    history: str = Form(default="[]"),
    provider_mode: str = Form(default=PROVIDER_LOCAL),
    model_name: str | None = Form(default=None),
    api_key: str | None = Form(default=None),
    custom_provider: str | None = Form(default=None),
    save_to_obsidian: bool = Form(default=False),
) -> dict[str, Any]:
    raise HTTPException(501, "Use text chat to review the metadata-only request.")


@app.get("/api/artifacts/{name}")
def get_artifact(name: str, format: str | None = None):
    export_format = (format or "").lower()
    if name == "cleaned" and export_format in {"json", "xlsx"}:
        frame, _ = _read_dataframe(str(DEFAULT_CLEANED))
        if export_format == "json":
            return JSONResponse(
                content=json.loads(frame.to_json(orient="records", date_format="iso")),
                headers={"Content-Disposition": 'attachment; filename="cleaned_dataset.json"'},
            )
        output = io.BytesIO()
        frame.to_excel(output, index=False)
        output.seek(0)
        return StreamingResponse(
            output,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="cleaned_dataset.xlsx"'},
        )
    if name == "audit" and export_format == "json":
        if not AUDIT_LOG_PATH.exists():
            raise HTTPException(status_code=404, detail="Artifact not found.")
        audit_frame = pd.read_csv(AUDIT_LOG_PATH, keep_default_na=False, dtype={"original_value": str, "new_value": str})
        return JSONResponse(
            content=json.loads(audit_frame.to_json(orient="records")),
            headers={"Content-Disposition": 'attachment; filename="rowvault_audit.json"'},
        )
    mapping = {
        "cleaned": DEFAULT_CLEANED,
        "audit": AUDIT_LOG_PATH,
        "report": REPORT_PATH,
        "excel": EXCEL_REPORT_PATH,
        "charts": CHARTS_PATH,
    }
    path = mapping.get(name)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Artifact not found.")
    return FileResponse(str(path), filename=path.name)


class ScheduleInput(BaseModel):
    workflow: Workflow
    frequency: str
    at: str
    weekday: int = Field(0, ge=0, le=6)
    day: int = Field(1, ge=1, le=31)
    files: list[str]


@app.get("/api/schedules/list")
def schedules():
    from backend.scheduler import history, managed_jobs
    return {"enabled": bool(os.getenv("ROWVAULT_SCHEDULE_INPUT")),
            "jobs": [{"name": j.name, "frequency": j.frequency, "at": j.at} for j in managed_jobs()],
            "history": history()}


@app.post("/api/schedules/save")
def save_schedule(request: ScheduleInput):
    from backend.scheduler import Schedule, managed_root, managed_jobs
    root = os.getenv("ROWVAULT_SCHEDULE_INPUT")
    if not root or not Path(root).is_absolute() or not Path(root).is_dir():
        raise HTTPException(400, "Configure a local schedule input folder first.")
    if len(request.files) != len(request.workflow.mappings) or any(
        not name or Path(name).name != name or Path(name).suffix.lower() not in {".csv", ".xlsx"}
        for name in request.files
    ):
        raise HTTPException(400, "Use a CSV or XLSX filename for each mapping.")
    if any(job.name == request.workflow.name for job in managed_jobs()):
        raise HTTPException(409, "Choose a new schedule name or remove the existing schedule.")
    try:
        job = Schedule(**request.model_dump(), name=request.workflow.name, folder=root,
                       created=datetime.now().astimezone().isoformat())
    except ValueError as exc:
        raise HTTPException(422, "Check schedule frequency, time and mappings.") from exc
    target = managed_root() / "schedules" / (hashlib.sha256(job.name.encode()).hexdigest()+".json")
    atomic_json(target, job.model_dump())
    return {"saved": True}


@app.delete("/api/schedules/remove")
def remove_schedule(name: str):
    from backend.scheduler import managed_root
    target = managed_root() / "schedules" / (hashlib.sha256(name.encode()).hexdigest()+".json")
    target.unlink(missing_ok=True)
    return {"deleted": True}
