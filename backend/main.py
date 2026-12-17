from __future__ import annotations

import io
import hashlib
import json
import logging
import os
import time
from uuid import uuid4
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent import (
    LOCAL_MODEL_DEFAULT,
    OLLAMA_BASE_URL,
    PROVIDER_LOCAL,
    PROVIDER_ENV_GEMINI,
    check_ollama_status,
    default_chat_provider_mode,
    is_configured_secret,
    normalize_provider_mode,
    run_chat_request,
    _env_gemini_key,
)
from obsidian_agent import build_obsidian_markdown, save_report_via_mcp
from tools import (
    ANALYSIS_STATE_PATH,
    AUDIT_LOG_PATH,
    AUDIT_VERIFICATION_PATH,
    CHARTS_PATH,
    DEFAULT_CLEANED,
    EXCEL_REPORT_PATH,
    OUTPUT_DIR,
    PROJECT_ROOT,
    REPORT_PATH,
    _read_dataframe,
    _resolve_columns,
    analyze_kpis_and_anomalies,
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
    payload = exact_outbound_payload if isinstance(exact_outbound_payload, list) else None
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

app = FastAPI(title="Autonomous BI Agent API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ],
    allow_origin_regex=r"https://.*\\.vercel\\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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


class ChatRequest(BaseModel):
    message: str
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
    if PROJECT_ROOT not in path.parents and path != PROJECT_ROOT:
        allowed_roots = [(PROJECT_ROOT / "data").resolve(), OUTPUT_DIR.resolve(), UPLOAD_DIR.resolve()]
        if not any(root == path or root in path.parents for root in allowed_roots):
            raise HTTPException(status_code=400, detail="Path is outside allowed project directories.")
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {path.name}")
    return path


def _dataset_meta(path: Path) -> dict[str, Any]:
    frame, resolved = _read_dataframe(str(path))
    columns = []
    for column in frame.columns:
        series = frame[column]
        dtype = str(series.dtype)
        kind = "number" if pd.api.types.is_numeric_dtype(series.dtype) else "date" if pd.api.types.is_datetime64_any_dtype(series.dtype) else "category" if series.nunique(dropna=True) <= max(20, len(frame) * 0.2) else "text"
        columns.append({
            "name": str(column),
            "dtype": dtype,
            "kind": kind,
            "missing": int(series.isna().sum()),
            "unique": int(series.nunique(dropna=True)),
            "sample": None if series.dropna().empty else str(series.dropna().iloc[0])[:80],
        })
    preview = frame.head(25).copy().where(pd.notnull(frame.head(25)), None)
    return {
        "file_name": resolved.name,
        "file_path": str(resolved),
        "rows": int(len(frame)),
        "columns": int(len(frame.columns)),
        "column_profiles": columns,
        "preview_rows": preview.to_dict(orient="records"),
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
        return float(value)
    except Exception:
        return None


def _build_cleaning_diff(verification: dict[str, Any], audit_log: list[dict[str, Any]], before_rows: int) -> dict[str, Any]:
    changes_by_column: dict[str, int] = {}
    flag_counts: dict[str, int] = {}
    for entry in audit_log:
        column = str(entry.get("column") or "row")
        action = str(entry.get("action") or "")
        if action and action != "ROW_KEPT":
            changes_by_column[column] = changes_by_column.get(column, 0) + 1
        for flag in str(entry.get("audit_flag") or "").split("|"):
            flag = flag.strip()
            if flag and flag != "CLEAN":
                flag_counts[flag] = flag_counts.get(flag, 0) + 1
    top_columns = [
        {"column": name, "changes": count}
        for name, count in sorted(changes_by_column.items(), key=lambda item: (-item[1], item[0]))[:8]
    ]
    rows_after = int(verification.get("rows_after") or before_rows or 0)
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
    missing = int(frame.isna().sum().sum())
    return round(((total - missing) / total) * 100, 2)


def _kpis(frame_before: pd.DataFrame, cleaned: pd.DataFrame, analysis: dict[str, Any], verification: dict[str, Any]) -> list[dict[str, Any]]:
    resolved = _resolve_columns(cleaned)
    numeric_cols = resolved.get("numeric_columns") or []
    metric_col = resolved.get("revenue") or (numeric_cols[0] if numeric_cols else None)
    metric_total = None
    if metric_col and metric_col in cleaned.columns:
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
    return [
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
        {
            "label": metric_col or "Key metric",
            "value": round(float(metric_total), 2) if metric_total is not None and not pd.isna(metric_total) else 0,
            "display": f"{float(metric_total):,.2f}" if metric_total is not None and not pd.isna(metric_total) else "N/A",
            "delta": "profiled from cleaned data",
            "tone": "positive",
        },
        {
            "label": "Anomalies detected",
            "value": anomalies,
            "display": str(anomalies),
            "delta": "flagged for review",
            "tone": "negative" if anomalies > 0 else "positive",
        },
    ]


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
        for label, value in list(zip(x, y))[:30]:
            num = _numeric(value)
            if num is None:
                continue
            points.append({"label": str(label), "value": num})
        if points:
            simplified[name] = {
                "title": ((fig.get("layout") or {}).get("title") or {}).get("text") or name.replace("_", " ").title(),
                "points": points,
                "kind": trace.get("type") or "bar",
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


def _analysis_response(source_path: Path, before: pd.DataFrame) -> dict[str, Any]:
    verification = _json_load(AUDIT_VERIFICATION_PATH, {})
    charts = _json_load(CHARTS_PATH, {})
    analysis = {}
    cleaned, _ = _read_dataframe(str(DEFAULT_CLEANED))
    analysis_result = json.loads(analyze_kpis_and_anomalies(str(DEFAULT_CLEANED)))
    if isinstance(analysis_result, dict):
        analysis = analysis_result
    audit_log: list[dict[str, Any]] = []
    if AUDIT_LOG_PATH.exists():
        try:
            audit_log = pd.read_csv(AUDIT_LOG_PATH).fillna("").to_dict(orient="records")
        except Exception:
            audit_log = []
    cleaning_diff = _build_cleaning_diff(verification if isinstance(verification, dict) else {}, audit_log, len(before))
    cleaning_diff["completeness_before_pct"] = _completeness(before)
    cleaning_diff["completeness_after_pct"] = _completeness(cleaned)
    cleaning_diff["audit_preview"] = audit_log[:12]
    cleaning_diff["audit_entries"] = audit_log[:200]
    preview = cleaned.head(25).copy().where(pd.notnull(cleaned.head(25)), None)
    report_md = _report_markdown()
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
            "preview_rows": preview.to_dict(orient="records"),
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
        "anomalies": (analysis.get("anomalies") or {}),
        "charts": _chart_payload(charts if isinstance(charts, dict) else {}, cleaned),
        "report": {
            "markdown": report_md,
            "report_path": str(REPORT_PATH) if REPORT_PATH.exists() else None,
            "excel_path": str(EXCEL_REPORT_PATH) if EXCEL_REPORT_PATH.exists() else None,
        },
        "artifacts": {
            "cleaned_csv": str(DEFAULT_CLEANED),
            "audit_log_csv": str(AUDIT_LOG_PATH),
            "executive_report_xlsx": str(EXCEL_REPORT_PATH),
            "charts_json": str(CHARTS_PATH),
        },
        "trace": [
            {"step": 1, "label": "Schema scan", "status": "done", "detail": "Profiled columns and types"},
            {"step": 2, "label": "Cleaning messy rows", "status": "done", "detail": "Standardized values and preserved rows"},
            {"step": 3, "label": "Anomaly detection", "status": "done", "detail": "Flagged outliers and risky records"},
            {"step": 4, "label": "Generating insights", "status": "done", "detail": "Built KPIs, charts, and report"},
        ],
    }



def _inspect_dataset(source: Path) -> dict[str, Any]:
    frame, resolved = _read_dataframe(str(source))
    issues: list[dict[str, Any]] = []
    total_missing = int(frame.isna().sum().sum())
    dup_count = int(frame.duplicated().sum())
    if dup_count > 0:
        issues.append({
            "id": "duplicates",
            "title": "Duplicate rows",
            "description": f"Flag {dup_count} exact duplicate rows for review while preserving every source row.",
            "affected_rows": dup_count,
            "recommended_action": "flag_duplicates",
            "default_enabled": True,
        })
    if total_missing > 0:
        missing_cols = {col: int(frame[col].isna().sum()) for col in frame.columns if int(frame[col].isna().sum()) > 0}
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
    # mixed/currency/format anomalies (string columns containing currency or numeric-like strings)
    mixed_cols = []
    for col in frame.columns:
        if frame[col].dtype == object:
            sample = frame[col].dropna().astype(str).head(30).tolist()
            if any(any(sym in v for sym in ["$", "€", "₼", "£"]) or "%" in v for v in sample):
                mixed_cols.append(col)
    if mixed_cols:
        issues.append({
            "id": "format_normalization",
            "title": "Formatting / currency anomalies",
            "description": f"Normalize numeric/currency/percent strings in: {', '.join(mixed_cols[:5])}.",
            "affected_rows": int(len(frame)),
            "recommended_action": "normalize_formats",
            "default_enabled": True,
        })
    # outliers via simple numeric z-score
    outlier_rows = 0
    num_cols = frame.select_dtypes(include=["number"]).columns.tolist()
    for col in num_cols:
        series = pd.to_numeric(frame[col], errors="coerce")
        std = series.std(ddof=0)
        if std and std > 0:
            z = ((series - series.mean()) / std).abs()
            outlier_rows = max(outlier_rows, int((z > 3).sum()))
    if outlier_rows > 0:
        issues.append({
            "id": "outliers",
            "title": "Outlier values",
            "description": f"Flag {outlier_rows} potential outlier rows (z-score > 3) for review; values are preserved.",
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

    script = f"""import pandas as pd

# RowVault reproducible cleaning script
# Source: {resolved.name}

df = pd.read_csv(r\"{resolved}\") if r\"{resolved}\".lower().endswith('.csv') else pd.read_excel(r\"{resolved}\")
before_rows = len(df)

# 1) Flag exact duplicate rows without dropping source records
df['__duplicate_flag__'] = df.duplicated(keep='first')

# 2) Normalize currency/percent strings
for col in df.select_dtypes(include=['object']).columns:
    df[col] = df[col].astype(str).str.replace(r'[\\$,€£₼%]', '', regex=True).str.strip()
    df[col] = df[col].replace({{'': pd.NA, 'nan': pd.NA, 'None': pd.NA}})

# 3) Impute missing values (median for numeric, mode for others)
for col in df.columns:
    if pd.api.types.is_numeric_dtype(df[col]):
        if df[col].isna().any():
            df[col] = df[col].fillna(df[col].median())
    else:
        if df[col].isna().any():
            mode = df[col].mode(dropna=True)
            df[col] = df[col].fillna(mode.iloc[0] if not mode.empty else \"Unknown\")

# 4) Flag outliers (z-score > 3) as an audit column (values preserved)
df['__outlier_flag__'] = False
for col in df.select_dtypes(include=['number']).columns:
    series = pd.to_numeric(df[col], errors='coerce')
    std = series.std(ddof=0)
    if std and std > 0:
        df.loc[((series - series.mean()) / std).abs() > 3, '__outlier_flag__'] = True

df.to_csv('cleaned_output.csv', index=False)
print({{'rows_before': before_rows, 'rows_after': len(df), 'outliers_flagged': int(df['__outlier_flag__'].sum())}})
"""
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
    return {
        "rows": json.loads(subset.to_json(orient="records", date_format="iso")),
        "indices": [int(index) for index in subset.index.tolist()],
        "total": total,
    }


@app.post("/api/upload")
async def upload_dataset(file: UploadFile = File(...)) -> dict[str, Any]:
    suffix = Path(file.filename or "upload.csv").suffix.lower()
    if suffix not in {".csv", ".xlsx", ".xls"}:
        raise HTTPException(status_code=400, detail="Only CSV/XLSX/XLS files are supported.")
    target = UPLOAD_DIR / f"{uuid.uuid4().hex[:10]}_{Path(file.filename).name}"
    content = await file.read()
    target.write_bytes(content)
    return {"status": "success", "dataset": _dataset_meta(target)}


def _executed_cleaning_script(source: Path, selected_issue_ids: list[str] | None = None, skip_cleaning: bool = False, apply_defaults: bool = True) -> str:
    selected = set(selected_issue_ids or [])
    def enabled(key: str) -> bool:
        return (apply_defaults and not selected) or key in selected
    lines = [
        "import pandas as pd",
        "",
        "# RowVault reproducible cleaning script",
        f"# Source: {source.name}",
        f"df = pd.read_csv(r\"{source}\") if r\"{source}\".lower().endswith('.csv') else pd.read_excel(r\"{source}\")",
        "before_rows = len(df)",
    ]
    if skip_cleaning:
        lines += ["# Cleaning skipped by user (raw analysis).", "df.to_csv('cleaned_output.csv', index=False)", "print({'rows_before': before_rows, 'rows_after': len(df), 'mode': 'raw'})"]
        return "\n".join(lines)
    if enabled('duplicates'):
        lines += ["", "# Flag exact duplicate rows while preserving source records", "df['__duplicate_flag__'] = df.duplicated(keep='first')"]
    if enabled('format_normalization'):
        lines += ["", "# Normalize currency/percent strings", "for col in df.select_dtypes(include=['object']).columns:",
                  "    s = df[col].astype(str).str.replace(r'[\\$,€£₼%]', '', regex=True).str.strip()",
                  "    df[col] = s.replace({'': pd.NA, 'nan': pd.NA, 'None': pd.NA})"]
    if enabled('missing_values'):
        lines += ["", "# Impute missing values (median numeric, mode categorical)",
                  "for col in df.columns:",
                  "    if pd.api.types.is_numeric_dtype(df[col]):",
                  "        if df[col].isna().any():",
                  "            df[col] = df[col].fillna(df[col].median())",
                  "    else:",
                  "        if df[col].isna().any():",
                  "            mode = df[col].mode(dropna=True)",
                  "            df[col] = df[col].fillna(mode.iloc[0] if not mode.empty else 'Unknown')"]
    if enabled('outliers'):
        lines += ["", "# Flag outliers (z-score > 3) - values preserved",
                  "df['__outlier_flag__'] = False",
                  "for col in df.select_dtypes(include=['number']).columns:",
                  "    series = pd.to_numeric(df[col], errors='coerce')",
                  "    std = series.std(ddof=0)",
                  "    if std and std > 0:",
                  "        df.loc[((series - series.mean()) / std).abs() > 3, '__outlier_flag__'] = True"]
    lines += ["", "df.to_csv('cleaned_output.csv', index=False)", "print({'rows_before': before_rows, 'rows_after': len(df)})"]
    return "\n".join(lines)


@app.post("/api/inspect")
def inspect_dataset(request: InspectRequest) -> dict[str, Any]:
    source = _safe_path(request.file_path)
    return _inspect_dataset(source)


def _apply_selected_cleaning(before: pd.DataFrame, selected_issue_ids: list[str] | None, skip_cleaning: bool, apply_defaults: bool = True) -> tuple[pd.DataFrame, list[dict[str, Any]], list[str]]:
    frame = before.copy()
    audit: list[dict[str, Any]] = []
    log: list[str] = []
    selected = set(selected_issue_ids or [])
    def enabled(key: str) -> bool:
        return bool(selected) and key in selected
    if skip_cleaning:
        log.append("Cleaning skipped by user (raw analysis).")
        return frame, audit, log

    # Legacy calls with no selected-issue field retain the default cleaning profile.
    if not selected and apply_defaults:
        selected = {"duplicates", "missing_values", "format_normalization", "outliers"}
        def enabled(key: str) -> bool:  # type: ignore[no-redef]
            return key in selected

    if enabled("duplicates"):
        duplicate_mask = frame.duplicated(keep="first")
        dup = int(duplicate_mask.sum())
        frame["__duplicate_flag__"] = duplicate_mask
        if dup > 0:
            audit.append({"column":"__duplicate_flag__","issue":"duplicate_rows","action":"flag_duplicates","rows_affected":dup,"before":f"{len(before)} rows","after":f"{len(frame)} rows"})
            log.append(f"Flagged {dup} duplicate rows; all source rows were preserved.")

    if enabled("format_normalization"):
        affected = 0
        cols = []
        for col in frame.select_dtypes(include=["object"]).columns:
            s0 = frame[col].astype(str)
            s1 = s0.str.replace(r"[\$,€£₼%]", "", regex=True).str.strip()
            changed = int((s0 != s1).sum())
            if changed > 0:
                frame[col] = s1.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})
                affected += changed
                cols.append(col)
                audit.append({"column":col,"issue":"format_anomaly","action":"normalize_currency_percent_strings","rows_affected":changed,"before":"mixed/currency strings","after":"normalized numeric strings"})
        if cols:
            log.append(f"Normalized formatting in {len(cols)} columns ({affected} values).")

    if enabled("missing_values"):
        for col in frame.columns:
            miss = int(frame[col].isna().sum())
            if miss <= 0:
                continue
            if pd.api.types.is_numeric_dtype(frame[col]):
                fill = frame[col].median()
                frame[col] = frame[col].fillna(fill)
                action = "fill_missing_median"
            else:
                mode = frame[col].mode(dropna=True)
                fill = mode.iloc[0] if not mode.empty else "Unknown"
                frame[col] = frame[col].fillna(fill)
                action = "fill_missing_mode"
            audit.append({"column":col,"issue":"missing_values","action":action,"rows_affected":miss,"before":"null","after":str(fill)[:80]})
        if any(a["issue"]=="missing_values" for a in audit):
            total = sum(a["rows_affected"] for a in audit if a["issue"]=="missing_values")
            log.append(f"Imputed {total} missing values.")

    if enabled("outliers"):
        frame["__outlier_flag__"] = False
        flagged = 0
        for col in frame.select_dtypes(include=["number"]).columns:
            if col == "__outlier_flag__":
                continue
            series = pd.to_numeric(frame[col], errors="coerce")
            std = series.std(ddof=0)
            if std and std > 0:
                mask = ((series - series.mean()) / std).abs() > 3
                n = int(mask.sum())
                if n > 0:
                    frame.loc[mask, "__outlier_flag__"] = True
                    flagged += n
                    audit.append({"column":col,"issue":"outlier","action":"flag_outlier_zscore_gt_3","rows_affected":n,"before":"unflagged","after":"flagged"})
        log.append(f"Flagged {int(frame['__outlier_flag__'].sum())} outlier rows." if "__outlier_flag__" in frame.columns else "Outlier scan completed.")
        if "__outlier_flag__" in frame.columns:
            frame = frame.drop(columns=["__outlier_flag__"])  # keep cleaned output schema stable

    if not log:
        log.append("No cleaning actions selected.")
    return frame, audit, log


@app.post("/api/analyze")
def analyze(request: AnalyzeRequest) -> dict[str, Any]:
    source = _safe_path(request.file_path)
    before, _ = _read_dataframe(str(source))
    selected = request.selected_issue_ids or []
    selected_provided = "selected_issue_ids" in request.model_fields_set
    use_script_path = bool(request.skip_cleaning or selected_provided)

    if use_script_path:
        cleaned, script_audit, script_log = _apply_selected_cleaning(before, selected, request.skip_cleaning, apply_defaults=not selected_provided)
        DEFAULT_CLEANED.parent.mkdir(parents=True, exist_ok=True)
        cleaned.to_csv(DEFAULT_CLEANED, index=False)
        audit_frame = pd.DataFrame(script_audit, columns=["column", "issue", "action", "rows_affected", "before", "after"])
        AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        audit_frame.to_csv(AUDIT_LOG_PATH, index=False)
        clean_result = {"status":"success","rows_before":len(before),"rows_after":len(cleaned),"cleaning_audit_log":script_log}
    else:
        clean_result = json.loads(profile_and_clean_data(str(source), mode="clean"))
        if clean_result.get("status") != "success":
            raise HTTPException(status_code=500, detail=clean_result.get("error") or "Cleaning failed.")
        script_audit, script_log = [], []

    analysis = json.loads(analyze_kpis_and_anomalies(str(DEFAULT_CLEANED)))
    if analysis.get("status") != "success":
        raise HTTPException(status_code=500, detail=analysis.get("error") or "Analysis failed.")
    rows = int(clean_result.get("rows_after") or len(before))
    anomalies_obj = analysis.get("anomalies")
    if isinstance(anomalies_obj, dict):
        anomaly_count = int(anomalies_obj.get("count") or 0)
    elif isinstance(anomalies_obj, list):
        anomaly_count = len(anomalies_obj)
    else:
        anomaly_count = int(analysis.get("anomaly_count") or 0)
    metric = ((analysis.get("kpis") or {}).get("primary_metric_column")) or analysis.get("primary_metric") or "key metric"
    executive_summary = (
        "## Executive Summary\n"
        f"- **Dataset `{source.name}`** audited with **{rows} rows preserved** and primary metric **{metric}** profiled.\n"
        f"- **Anomaly signal:** **{anomaly_count} anomalies** detected; review spikes and outliers before business decisions.\n"
        "- **Next actions:** 1) Validate top anomalies with owners 2) Refresh source data and rerun the analysis."
    )
    report = json.loads(generate_bi_outputs(str(DEFAULT_CLEANED), executive_summary))
    if report.get("status") != "success":
        report = {"status": "warning", "error": report.get("error")}
    response = _analysis_response(source, before)
    if use_script_path:
        # merge script audit into cleaning response for transparency
        cleaning = response.get("cleaning") or {}
        cleaning["audit_entries"] = script_audit
        cleaning["audit_entry_count"] = len(script_audit)
        cleaning["audit_preview"] = [f"{a.get('action')} | {a.get('column')} | rows={a.get('rows_affected')} | {a.get('before')} -> {a.get('after')}" for a in script_audit][:20]
        cleaning["summary"] = script_log
        response["cleaning"] = cleaning
    response["executed_script"] = _executed_cleaning_script(source, request.selected_issue_ids, request.skip_cleaning, apply_defaults=not selected_provided)
    response["script_language"] = "python"
    response["selected_issue_ids"] = request.selected_issue_ids
    response["skipped_cleaning"] = bool(request.skip_cleaning)
    return response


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


def _run_chat(message: str, path: str, request: ChatRequest) -> tuple[str, Any, Any, dict[str, Any]]:
    history = _normalize_history(request.history)
    provider_mode = normalize_provider_mode(request.provider_mode)
    try:
        try:
            answer, payload, trace, meta = run_chat_request(
                message,
                file_path=path,
                model_name=request.model_name,
                provider_mode=provider_mode,
                conversation_history=history,
                api_key=request.api_key,
                custom_provider=request.custom_provider,
            )
        except TypeError:
            # backward compat
            result = run_chat_request(
                message,
                path,
                request.model_name,
                provider_mode,
                None,
                request.api_key,
                request.custom_provider,
                history,
            )
            if isinstance(result, tuple) and len(result) == 4:
                answer, payload, trace, meta = result
            else:
                answer, payload, trace = result
                meta = {"provider_used": "local", "model_used": request.model_name or LOCAL_MODEL_DEFAULT, "context_mode": "local", "sent_fields": ["local_runtime"], "column_names_sent": [], "rows_sent": 0}
        return answer, payload, trace, meta
    except ValueError as exc:
        # actionable config errors (missing key etc.)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Chat request failed")
        raise HTTPException(status_code=500, detail=f"Chat failed: {exc}") from exc


def _extract_executed_script(trace: list[dict[str, Any]] | None) -> str | None:
    for item in reversed(trace or []):
        if not isinstance(item, dict):
            continue
        result = item.get('result') if isinstance(item.get('result'), dict) else {}
        for key in ('python_code', 'code', 'script', 'executed_script'):
            val = result.get(key)
            if isinstance(val, str) and val.strip():
                return val
        args = item.get('arguments') if isinstance(item.get('arguments'), dict) else {}
        for key in ('python_code', 'code', 'script'):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                return val
        details = item.get('details') if isinstance(item.get('details'), dict) else {}
        for key in ('python_code', 'code', 'script'):
            val = details.get(key)
            if isinstance(val, str) and val.strip():
                return val
        # sometimes trace stores tool call payload directly
        for key in ('python_code', 'executed_script'):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return None



@app.post("/api/chat")
def chat(request: ChatRequest) -> dict[str, Any]:
    path = str(_safe_path(request.file_path)) if request.file_path else str(DEFAULT_CLEANED)
    answer, payload, trace, meta = _run_chat(request.message, path, request)
    script = _extract_executed_script(trace)
    # Normalize privacy audit for all chat responses
    provider_used = str(meta.get("provider_used") or ("gemini" if normalize_provider_mode(request.provider_mode) == PROVIDER_ENV_GEMINI else "ollama"))
    if provider_used == "local":
        provider_used = "ollama"
    context_mode = str(meta.get("context_mode") or ("headers_only" if provider_used == "gemini" else "local_ollama"))
    if provider_used == "ollama":
        context_mode = "local_ollama"
    audit = _privacy_audit_base(
        provider_used=provider_used,
        model_used=meta.get("model_used"),
        context_mode=context_mode,
        consent_given=bool(meta.get("consent_given", False)),
        preview_id=meta.get("preview_id"),
        privacy_guard_passed=bool(meta.get("privacy_guard_passed", True if provider_used != "gemini" else False)),
        raw_rows_sent=int(meta.get("raw_rows_sent", 0)),
        sent_fields=list(meta.get("sent_fields", [])),
        column_names_sent=list(meta.get("column_names_sent", [])),
        approved_summary_sent=meta.get("approved_summary_sent"),
        filtered_out_items=list(meta.get("filtered_out_items", [])),
        kept_local_items=list(meta.get("kept_local_items", ["original_uploaded_file","raw_rows","cell_values","excel_metadata_sheets","full_computed_tables","audit_log_csv","python_execution_stdout"])),
        exact_outbound_payload=meta.get("exact_outbound_payload"),
    )
    # Keep legacy fields for compatibility
    meta_out = dict(meta or {})
    meta_out.update({k: audit[k] for k in ("request_id","timestamp","provider_used","model_used","context_mode","consent_given","preview_id","privacy_guard_passed","raw_rows_sent","sent_fields","column_names_sent","approved_summary_sent","filtered_out_items","kept_local_items","payload_bytes","exact_outbound_payload")})
    return {
        "status": "success",
        "answer": answer,
        "payload": payload,
        "trace": trace,
        "executed_script": script,
        "provider_used": audit["provider_used"],
        "model_used": audit["model_used"],
        "context_mode": audit["context_mode"],
        "sent_fields": audit["sent_fields"],
        "column_names_sent": audit["column_names_sent"],
        "privacy": meta_out,
        "privacy_audit": audit,
    }


@app.post("/api/chat/summary-preview")
def chat_summary_preview(request: SummaryPreviewRequest) -> dict[str, Any]:
    path = str(_safe_path(request.file_path)) if request.file_path else str(DEFAULT_CLEANED)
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
    _cleanup_preview_store()
    if request.consent_approved is not True:
        raise HTTPException(status_code=403, detail="Consent required: set consent_approved=true after reviewing the exact preview.")
    preview = _PREVIEW_STORE.get(request.preview_id)
    if not preview:
        raise HTTPException(status_code=400, detail="Preview not found or expired. Generate a new summary preview.")
    if str(request.preview_hash) != str(preview.get("preview_hash")):
        raise HTTPException(status_code=400, detail="Preview hash mismatch. Regenerate the summary preview.")
    if request.file_path:
        req_path = str(_safe_path(request.file_path))
        if req_path != str(preview.get("file_path")):
            raise HTTPException(status_code=400, detail="Preview file_path mismatch.")
    selected_ids = [str(x) for x in (request.selected_item_ids or [])]
    if not selected_ids:
        raise HTTPException(status_code=400, detail="Select at least one approved summary item.")
    allowed = {str(item["id"]): item for item in (preview.get("candidate_items") or [])}
    unknown = [i for i in selected_ids if i not in allowed]
    if unknown:
        raise HTTPException(status_code=400, detail="Selected items do not match the stored preview.")
    selected_items = [allowed[i] for i in selected_ids][:10]
    # Re-run PII guard on final selected metrics
    for item in selected_items:
        blob = json.dumps(item, ensure_ascii=False)
        reasons = _contains_pii_value(blob)
        if reasons or _is_sensitive_column(str(item.get("label") or "")):
            raise HTTPException(status_code=400, detail=f"Privacy guard blocked selected item: {item.get('id')}")

    provider_mode = normalize_provider_mode(request.provider_mode or PROVIDER_ENV_GEMINI)
    if provider_mode != PROVIDER_ENV_GEMINI:
        # approved-summary endpoint is specifically for Gemini cloud explanation; keep behavior explicit
        raise HTTPException(status_code=400, detail="Approved-summary explanation currently supports provider_mode='gemini' only.")

    column_names = list(preview.get("column_names") or [])[:200]
    approved_summary_sent = [{k: item[k] for k in ("id","label","value","unit_or_type")} for item in selected_items]
    system_prompt = (
        "You are a data analyst. Explain ONLY the approved aggregate metrics provided by the user. "
        "Do not invent missing figures, do not request raw rows, and do not mention individual records. "
        "If the answer is uncertain from aggregates alone, say so clearly."
    )
    user_content = (
        "Column names (headers only): " + json.dumps(column_names, ensure_ascii=False)
        + "\nUser question: " + str(request.user_question).strip()
        + "\nApproved aggregate metrics (user-approved): " + json.dumps(approved_summary_sent, ensure_ascii=False)
        + "\nWrite a concise explanation based only on these metrics."
    )
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_content}]

    # Reuse Gemini-compatible call path with explicit guard
    from agent import _gemini_client_for_provider, _payload_bytes, _assert_no_pii
    provider, client = _gemini_client_for_provider(provider_mode, request.model_name, request.api_key, request.custom_provider)
    # Guard: only allowed fields
    for msg in messages:
        _assert_no_pii(json.dumps(msg, ensure_ascii=False), "approved-summary outbound payload")
    # no raw-row markers
    blob = json.dumps(messages, ensure_ascii=False).lower()
    for marker in ["raw_rows", "sample_rows", "preview_rows", "audit_log", "traceback"]:
        if marker in blob:
            raise HTTPException(status_code=400, detail=f"Privacy guard blocked marker: {marker}")

    request_payload = {"model": provider["model"], "messages": messages}
    try:
        response = client.chat.completions.create(**request_payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Approved-summary Gemini call failed")
        raise HTTPException(status_code=502, detail=f"Gemini request failed: {exc}") from exc
    answer = str(response.choices[0].message.content or "").strip()
    audit = _privacy_audit_base(
        provider_used="gemini",
        model_used=provider.get("model"),
        context_mode="approved_summary",
        consent_given=True,
        preview_id=request.preview_id,
        privacy_guard_passed=True,
        raw_rows_sent=0,
        sent_fields=["column_names", "user_question", "approved_summary_metrics"],
        column_names_sent=column_names,
        approved_summary_sent=approved_summary_sent,
        filtered_out_items=preview.get("filtered_out_items", []),
        kept_local_items=["original_uploaded_file","raw_rows","cell_values","excel_metadata_sheets","full_computed_tables","audit_log_csv","python_execution_stdout"],
        exact_outbound_payload=messages,
    )
    return {
        "status": "success",
        "answer": answer,
        "provider_used": audit["provider_used"],
        "model_used": audit["model_used"],
        "context_mode": audit["context_mode"],
        "sent_fields": audit["sent_fields"],
        "column_names_sent": audit["column_names_sent"],
        "privacy": audit,
        "privacy_audit": audit,
        "approved_item_count": len(approved_summary_sent),
    }


@app.post("/api/obsidian/export")
def export_obsidian(request: ObsidianExportRequest) -> dict[str, Any]:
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
    content = await audio.read()
    if not content:
        raise HTTPException(status_code=400, detail="Audio file is empty.")
    engine = _engine_status()
    effective_mode = provider_mode or engine.get("provider_mode") or PROVIDER_LOCAL
    is_local = effective_mode == PROVIDER_LOCAL or str(effective_mode).lower().startswith("local")
    if is_local and engine.get("active") == "local":
        raise HTTPException(status_code=400, detail="Voice transcription requires cloud mode (Gemini). Local/offline mode blocks cloud calls. Switch to Gemini/cloud demo mode.")
    transcript = _transcribe_audio_bytes(content, audio.content_type or "audio/webm")
    try:
        parsed_history = json.loads(history) if history else []
        if not isinstance(parsed_history, list):
            parsed_history = []
    except Exception:
        parsed_history = []

    resolved_file = file_path
    if not resolved_file and dataset_id:
        for item in SAMPLE_DATASETS:
            if item["id"] == dataset_id:
                resolved_file = item["path"]
                break

    req = ChatRequest(
        message=transcript,
        file_path=resolved_file,
        history=parsed_history,
        provider_mode=provider_mode,
        model_name=model_name,
        api_key=api_key,
        custom_provider=custom_provider,
    )
    path = str(_safe_path(resolved_file)) if resolved_file else str(DEFAULT_CLEANED)
    answer, payload, trace = _run_chat(transcript, path, req)
    obsidian = {"obsidian_saved": False, "obsidian_path": None}
    if save_to_obsidian or _wants_obsidian_save(transcript):
        obsidian = _save_to_obsidian(
            title=f"Voice Analysis - {Path(path).name}",
            answer=answer,
            dataset_name=Path(path).name,
            trace=trace if isinstance(trace, list) else [],
        )
    return {
        "status": "success",
        "transcript": transcript,
        "answer": answer,
        "payload": payload,
        "trace": trace,
        "executed_script": _extract_executed_script(trace),
        **obsidian,
    }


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
        audit_frame = pd.read_csv(AUDIT_LOG_PATH).fillna("")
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

