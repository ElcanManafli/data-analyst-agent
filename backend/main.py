from __future__ import annotations

import io
import json
import logging
import os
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
    PROVIDER_BYOK,
    PROVIDER_ENV_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_MODES,
    check_ollama_status,
    gemini_model_options,
    run_chat_request,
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
    provider_mode: str = PROVIDER_ENV_GEMINI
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


def _health_payload() -> dict[str, Any]:
    local_ok, local_message, models = check_ollama_status()
    gemini_key = bool(os.getenv("GEMINI_API_KEY"))
    return {
        "status": "ok",
        "service": "autonomous-bi-agent-api",
        "python_backend": "connected",
        "providers": {
            "local_ollama": {"available": local_ok, "message": local_message, "models": models[:8]},
            "gemini_env": {"configured": gemini_key},
            "byok": {"supported": True},
            "modes": PROVIDER_MODES,
        },
        "defaults": {"provider_mode": PROVIDER_ENV_GEMINI if gemini_key else PROVIDER_LOCAL},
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
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is required for voice transcription.")
    try:
        from google import genai
        from google.genai import types
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gemini client unavailable: {exc}") from exc
    client = genai.Client(api_key=api_key)
    prompt = (
        "Transcribe this voice command exactly. The language may be Azerbaijani or English. "
        "Return only the transcript text, no commentary."
    )
    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=[prompt, types.Part.from_bytes(data=content, mime_type=mime_type or "audio/webm")],
    )
    text = (getattr(response, "text", None) or "").strip()
    if not text:
        raise HTTPException(status_code=500, detail="Transcription returned empty text.")
    return text


def _wants_obsidian_save(message: str) -> bool:
    q = (message or "").lower()
    keys = ["obsidian", "vault", "save to obsidian", "export to obsidian", "qeyde al", "obsidiana", "yadda saxla obsidian"]
    return any(k in q for k in keys)


def _run_chat(message: str, path: str, request: ChatRequest) -> tuple[str, Any, Any]:
    history = _normalize_history(request.history)
    try:
        try:
            return run_chat_request(
                message,
                file_path=path,
                model_name=request.model_name,
                provider_mode=request.provider_mode,
                api_key=request.api_key,
                custom_provider=request.custom_provider,
                conversation_history=history,
            )
        except TypeError:
            return run_chat_request(
                message,
                path,
                request.model_name,
                request.provider_mode,
                request.api_key,
                request.custom_provider,
                history,
            )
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
    answer, payload, trace = _run_chat(request.message, path, request)
    script = _extract_executed_script(trace)
    return {"status": "success", "answer": answer, "payload": payload, "trace": trace, "executed_script": script}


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
    provider_mode: str = Form(default=PROVIDER_ENV_GEMINI),
    model_name: str | None = Form(default=None),
    api_key: str | None = Form(default=None),
    custom_provider: str | None = Form(default=None),
    save_to_obsidian: bool = Form(default=False),
) -> dict[str, Any]:
    content = await audio.read()
    if not content:
        raise HTTPException(status_code=400, detail="Audio file is empty.")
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

