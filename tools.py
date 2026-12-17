import ast
import csv
import inspect
import multiprocessing
import traceback
from difflib import SequenceMatcher
import hashlib
import heapq
import io
import json
import math
import os
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from contextlib import redirect_stdout
from functools import wraps
from pathlib import Path
from queue import Empty
from typing import Callable, ParamSpec

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
from openpyxl import load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

P = ParamSpec("P")

PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_ROOT / "outputs"
SKILLS_DIR = PROJECT_ROOT / "skills"
DEFAULT_CLEANED = OUTPUT_DIR / "cleaned_data.csv"
CHARTS_PATH = OUTPUT_DIR / "charts.json"
CUSTOM_CHART_PATH = OUTPUT_DIR / "custom_chart.json"
DASHBOARD_PATH = OUTPUT_DIR / "dashboard.html"
DAILY_CHART_PNG_PATH = OUTPUT_DIR / "daily_revenue_trend.png"
BREAKDOWN_CHART_PNG_PATH = OUTPUT_DIR / "revenue_breakdown.png"
REPORT_PATH = OUTPUT_DIR / "final_report.md"
EXCEL_REPORT_PATH = OUTPUT_DIR / "executive_report.xlsx"
AUDIT_LOG_PATH = OUTPUT_DIR / "audit_log.csv"
AUDIT_VERIFICATION_PATH = OUTPUT_DIR / "audit_verification.json"
ANALYSIS_STATE_PATH = OUTPUT_DIR / "analysis_state.csv"
DISTRIBUTION_CHART_PNG_PATH = OUTPUT_DIR / "metric_distribution.png"

os.makedirs(OUTPUT_DIR, exist_ok=True)

DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y", "%m-%d-%Y", "%m/%d/%Y", "%Y.%m.%d"]
AUDIT_FLAG_ORDER = (
    "DUPLICATE_ROW",
    "MISSING_NUMERIC",
    "NEGATIVE_OR_ZERO_VALUE",
    "INVALID_RATE",
    "INVALID_DATE",
    "CATEGORY_INCONSISTENCY",
)
METRIC_NAME_PATTERN = re.compile(r"revenue|sales|amount|total|price|profit|cost|value", re.I)
NONZERO_RATE_NAME_PATTERN = re.compile(r"discount|rate|endirim", re.I)
ZERO_ALLOWED_NAME_PATTERN = re.compile(r"discount|rate|tax|fee|margin|endirim", re.I)
POSITIVE_VALUE_NAME_PATTERN = re.compile(r"price|quantity|qty|units?|revenue|sales", re.I)
CATEGORY_NAME_PATTERN = re.compile(
    r"category|status|city|region|country|currency|type|group|segment|market|product|class|payment",
    re.I,
)
NUMERIC_NAME_PATTERN = re.compile(
    r"revenue|sales|amount|total|price|profit|cost|value|unit|quantity|qty|volume|count",
    re.I,
)
DATE_NAME_PATTERN = re.compile(
    r"(^|[\W_])(date|time|timestamp|datetime|day)(?:$|[\W_])",
    re.I,
)
IDENTIFIER_NAME_PATTERN = re.compile(
    r"(^|[\W_])(id|code|sku|zip|postal|phone|account|number)(?:$|[\W_])",
    re.I,
)
QUERY_RESULT_LIMIT = 100
PYTHON_CODE_MAX_CHARS = 20000
PYTHON_RESULT_LIMIT = 100
PYTHON_EXECUTION_TIMEOUT_SECONDS = 15
WORKBOOK_CONTEXT_MAX_CHARS = 8000
DATA_DICTIONARY_SHEET_PATTERN = re.compile(
    r"dict|metadata|notes?|schema|izah|lucet|lüğət|qayda|rule|dictionary",
    re.I,
)
FILTER_CLAUSE_RE = re.compile(
    r"^\s*(?P<column>`[^`]+`|\"[^\"]+\"|'[^']+'|[A-Za-z_][A-Za-z0-9_\-\./ ]*?)"
    r"\s*(?P<operator>==|!=|>=|<=|>|<|contains|in)\s*"
    r"(?P<value>.+?)\s*$",
    re.I,
)
AGGREGATION_ALIASES = {
    "sum": "sum",
    "mean": "mean",
    "avg": "mean",
    "average": "mean",
    "count": "count",
    "min": "min",
    "max": "max",
    "median": "median",
    "nunique": "nunique",
    "distinct": "nunique",
    "value_counts": "size",
    "size": "size",
}


def _relative(path):
    try:
        return str(Path(path).resolve().relative_to(PROJECT_ROOT)).replace("\\", "/")
    except (ValueError, OSError):
        return str(path)


def _file_sha256(path, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _csv_record_count(path):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as file_handle:
        return sum(1 for _ in csv.reader(file_handle))


def _row_sequence_sha256(row_count):
    digest = hashlib.sha256()
    for row_number in range(1, row_count + 1):
        digest.update(f"{row_number}\n".encode("ascii"))
    return digest.hexdigest()


def _cell(value):
    if value is None or value is pd.NaT:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    return value


def _sanitize(value):
    if isinstance(value, dict):
        return {str(key): _sanitize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_sanitize(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if math.isnan(float(value)) else round(float(value), 6)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    if value is None or value is pd.NaT:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (str, int)):
        return value
    return str(value)


def _dump(payload):
    return json.dumps(_sanitize(payload), indent=2, ensure_ascii=False)


def _error(tool_name, message, traceback_text=None, available_columns=None, exception_type=None):
    payload = {"status": "error", "tool": tool_name, "error": str(message)}
    if exception_type:
        payload["exception_type"] = str(exception_type)
    if traceback_text:
        payload["traceback"] = str(traceback_text)
    if available_columns:
        payload["available_columns"] = [str(column) for column in available_columns]
    return _dump(payload)


def _exception_columns(func, args, kwargs):
    try:
        bound = inspect.signature(func).bind_partial(*args, **kwargs)
        file_path = bound.arguments.get("file_path")
    except (TypeError, ValueError):
        return None
    if not file_path or func.__name__ == "load_skill":
        return None
    try:
        frame, _ = _read_dataframe(file_path)
        return [str(column) for column in frame.columns]
    except Exception:
        return None


def _guard(func: Callable[P, str]) -> Callable[P, str]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> str:
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            traceback.print_exc()
            return _error(
                func.__name__,
                f"{type(exc).__name__}: {exc}",
                traceback.format_exc(),
                _exception_columns(func, args, kwargs),
                type(exc).__name__,
            )

    return wrapper


def _resolve_path(file_path):
    if file_path is None or str(file_path).strip() == "":
        return DEFAULT_CLEANED
    path = Path(str(file_path)).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def inspect_workbook(file_path):
    path = _resolve_path(file_path)
    result = {
        "is_excel": path.suffix.lower() in (".xlsx", ".xlsm"),
        "path": str(path),
        "sheet_names": [],
        "data_sheets": [],
        "dictionary_sheets": [],
        "primary_sheet": None,
        "context_text": "",
        "error": None,
    }
    if not result["is_excel"] or not path.exists():
        return result
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet_names = [str(name) for name in workbook.sheetnames]
            dictionary_sheets = [
                name for name in sheet_names if DATA_DICTIONARY_SHEET_PATTERN.search(name)
            ]
            data_sheets = [name for name in sheet_names if name not in dictionary_sheets]
            primary_sheet = data_sheets[0] if data_sheets else (sheet_names[0] if sheet_names else None)
            sections = []
            for sheet_name in dictionary_sheets:
                worksheet = workbook[sheet_name]
                lines = []
                for row in worksheet.iter_rows(values_only=True):
                    cells = [
                        str(value).strip()
                        for value in row
                        if value is not None and str(value).strip()
                    ]
                    if cells:
                        line = " | ".join(cells)
                        if line not in lines:
                            lines.append(line)
                    if len(lines) >= 200:
                        break
                if lines:
                    sections.append(f"[{sheet_name}]\n" + "\n".join(lines))
            result.update({
                "sheet_names": sheet_names,
                "data_sheets": data_sheets,
                "dictionary_sheets": dictionary_sheets,
                "primary_sheet": primary_sheet,
                "context_text": "\n\n".join(sections)[:WORKBOOK_CONTEXT_MAX_CHARS],
            })
        finally:
            workbook.close()
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def get_workbook_context(file_path, schema_only=False):
    inspection = inspect_workbook(file_path)
    if not inspection["is_excel"]:
        if not schema_only:
            return ""
        try:
            df = _read_dataframe(file_path)
            cols = ", ".join([f"{c} ({str(df[c].dtype)})" for c in df.columns[:120]])
            return f"Dataset schema (rows={len(df)}, columns={len(df.columns)}): {cols}\nPrivacy mode: schema-only. Raw rows/cell values are not included."
        except Exception:
            return ""
    parts = []
    if inspection["error"]:
        parts.append(f"Excel vərəq yoxlaması uğursuz oldu: {inspection['error']}")
    if inspection["sheet_names"]:
        parts.append("Excel vərəqləri: " + ", ".join(inspection["sheet_names"]))
    if inspection["primary_sheet"]:
        parts.append("Əsas məlumat vərəqi: " + inspection["primary_sheet"])
    if inspection["dictionary_sheets"]:
        parts.append("Məlumat lüğəti/metadata vərəqləri: " + ", ".join(inspection["dictionary_sheets"]))
    if inspection["context_text"]:
        parts.append(
            "MƏLUMAT LÜĞƏTİ / METADATA (sütun mənaları, valyuta və biznes qaydaları əsas mənbədir):\n"
            + inspection["context_text"]
        )
    return "\n".join(parts)


def _read_dataframe(file_path):
    path = _resolve_path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("rb") as file_handle:
            sample_bytes = file_handle.read(65536)
        sample = sample_bytes.decode("utf-8-sig", errors="ignore")
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;").delimiter
        except csv.Error:
            first_line = next((line for line in sample.splitlines() if line.strip()), "")
            delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
        frame = None
        selected_encoding = None
        encoding_order = (
            ("utf-8-sig", "utf-8", "latin1")
            if sample_bytes.startswith(b"\xef\xbb\xbf")
            else ("utf-8", "utf-8-sig", "latin1")
        )
        for encoding in encoding_order:
            try:
                frame = pd.read_csv(
                    path,
                    sep=delimiter,
                    encoding=encoding,
                    dtype=object,
                    skip_blank_lines=False,
                    keep_default_na=False,
                    na_values=[""],
                )
                selected_encoding = encoding
                break
            except UnicodeDecodeError:
                continue
        if frame is None or selected_encoding is None:
            raise UnicodeError("Could not decode CSV using utf-8, utf-8-sig, or latin1.")
        frame.attrs["source_sha256"] = _file_sha256(path)
        frame.attrs["delimiter"] = delimiter
        frame.attrs["encoding"] = selected_encoding
    elif suffix in (".xlsx", ".xlsm"):
        inspection = inspect_workbook(path)
        sheet_name = inspection["primary_sheet"] if inspection["primary_sheet"] else 0
        frame = pd.read_excel(
            path,
            sheet_name=sheet_name,
            dtype=object,
            keep_default_na=False,
            na_values=[""],
        )
        frame.attrs["source_sha256"] = _file_sha256(path)
        frame.attrs["primary_sheet"] = str(sheet_name)
        frame.attrs["sheet_names"] = ", ".join(inspection["sheet_names"])
    else:
        raise ValueError(f"Unsupported file type '{suffix}'. Use .csv or .xlsx.")
    if len(frame.index) == 0:
        raise ValueError("The dataset contains no rows.")
    if frame.columns.empty:
        raise ValueError("The dataset contains no columns.")
    frame.columns = [str(column) for column in frame.columns]
    frame = frame.reset_index(drop=True)
    return frame, path


def get_dataframe_columns(file_path):
    frame, _ = _read_dataframe(file_path)
    return [str(column) for column in frame.columns]


def _numeric_decimal(value):
    if value is None or value is pd.NaT:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (int, float, np.integer, np.floating, Decimal)) and not isinstance(value, (bool, np.bool_)):
        try:
            numeric = Decimal(str(value))
            return numeric if numeric.is_finite() else None
        except InvalidOperation:
            return None

    text = str(value).strip()
    if not text:
        return None
    parenthesized = text.startswith("(") and text.endswith(")")
    text = re.sub(
        r"(?i)\b(?:AZN|USD|EUR|GBP|CAD|AUD|JPY|CNY|INR|CHF|TRY|RUB|GEL)\b",
        "",
        text,
    )
    text = text.replace("\u00a0", "").replace(" ", "")
    if re.search(r"[A-DF-Za-df-z]", text):
        return None
    text = re.sub(r"[^0-9,.\-+eE]", "", text)
    if not text:
        return None
    if "," in text and "." in text:
        decimal_separator = "," if text.rfind(",") > text.rfind(".") else "."
        grouping_separator = "." if decimal_separator == "," else ","
        text = text.replace(grouping_separator, "")
        if decimal_separator == ",":
            text = text.replace(",", ".")
    elif "," in text:
        parts = text.split(",")
        if len(parts) > 2 or (len(parts[-1]) == 3 and parts[-1].isdigit()):
            text = "".join(parts)
        else:
            text = text.replace(",", ".")
    elif text.count(".") > 1:
        parts = text.split(".")
        text = "".join(parts[:-1]) + "." + parts[-1]
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", text):
        return None
    try:
        numeric = Decimal(text)
    except InvalidOperation:
        return None
    if parenthesized:
        numeric = numeric.copy_negate()
    return numeric if numeric.is_finite() else None


def _numeric_value(value):
    numeric = _numeric_decimal(value)
    if numeric is None:
        return None
    try:
        result = float(numeric)
    except (OverflowError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _numeric_columns(frame, exclude=None):
    numeric = []
    excluded = set(exclude or ())
    for column in frame.columns:
        name = str(column)
        if name.lower().startswith("audit_flag") or column in excluded:
            continue
        values = frame[column].dropna()
        if IDENTIFIER_NAME_PATTERN.search(name):
            continue
        if values.empty:
            if NUMERIC_NAME_PATTERN.search(name):
                numeric.append(column)
            continue
        parsed = values.map(_numeric_value)
        if (
            int(parsed.notna().sum()) / len(values) >= 0.8
            or (NUMERIC_NAME_PATTERN.search(name) and parsed.notna().any())
        ):
            numeric.append(column)
    return numeric


def _normalize_date(value):
    if value is None or value is pd.NaT:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (datetime, pd.Timestamp)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text or re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    try:
        parsed = pd.to_datetime(text, errors="raise")
        if parsed.year < 1900 or parsed.year > 2200:
            return None
        return parsed.strftime("%Y-%m-%d")
    except (ValueError, TypeError, OverflowError):
        return None


def _date_columns(frame):
    candidates = []
    for column in frame.columns:
        name = str(column)
        if name.lower().startswith("audit_flag"):
            continue
        values = frame[column].dropna()
        if values.empty:
            if DATE_NAME_PATTERN.search(name):
                candidates.append((2, 0.0, column))
            continue
        named = bool(DATE_NAME_PATTERN.search(name))
        parseable = int(values.map(_normalize_date).notna().sum())
        ratio = parseable / len(values)
        if named:
            candidates.append((2, ratio, column))
        elif ratio >= 0.8 and len(values) >= 2:
            candidates.append((1, ratio, column))
    candidates.sort(key=lambda item: (-item[0], -item[1], str(item[2])))
    return [column for _, _, column in candidates]


def _resolve_columns(frame):
    dates = _date_columns(frame)
    numeric = _numeric_columns(frame, exclude=dates)
    metric_candidates = [
        column for column in numeric if METRIC_NAME_PATTERN.search(str(column))
    ]
    metric_candidates.sort(
        key=lambda column: (
            0 if re.search(r"revenue|sales", str(column), re.I) else 1,
            0 if re.search(r"amount|total|profit", str(column), re.I) else 1,
            str(column).lower(),
        )
    )
    if metric_candidates:
        metric = metric_candidates[0]
    elif numeric:
        metric = max(
            numeric,
            key=lambda column: sum(abs(_numeric_value(value) or 0) for value in frame[column]),
        )
    else:
        metric = None

    units = next(
        (
            column
            for column in numeric
            if re.search(r"unit|quantity|qty|volume|count", str(column), re.I)
            and column != metric
        ),
        None,
    )
    text_columns = [
        column
        for column in frame.columns
        if column not in numeric
        and column not in dates
        and not str(column).lower().startswith("audit_flag")
        and (frame[column].dtype == object or str(frame[column].dtype).startswith("string"))
    ]
    dimensions = sorted(
        text_columns,
        key=lambda column: (
            (
                0 if re.search(r"category|group|segment|type|class", str(column), re.I)
                else 1 if re.search(r"city|location|region|territory|market", str(column), re.I)
                else 2 if re.search(r"product|item", str(column), re.I)
                else 3
            ),
            str(column).lower(),
        ),
    )
    dimensions = [
        column for column in dimensions
        if not IDENTIFIER_NAME_PATTERN.search(str(column))
    ]
    return {
        "revenue": metric,
        "units": units,
        "date": dates[0] if dates else None,
        "category": dimensions[0] if dimensions else None,
        "city": dimensions[1] if len(dimensions) > 1 else None,
        "numeric_columns": numeric,
        "date_columns": dates,
        "group_columns": dimensions,
    }


def _numeric_issue(column, value):
    number = _numeric_decimal(value)
    if number is None:
        return None
    name = str(column).casefold()
    if NONZERO_RATE_NAME_PATTERN.search(name) and number > 1:
        return "INVALID_RATE"
    if number < 0:
        return "NEGATIVE_OR_ZERO_VALUE"
    if number == 0 and ZERO_ALLOWED_NAME_PATTERN.search(name):
        return None
    if number <= 0 and POSITIVE_VALUE_NAME_PATTERN.search(name):
        return "NEGATIVE_OR_ZERO_VALUE"
    return None


def _preferred_category(value):
    if value.isupper():
        return 2
    if value.istitle():
        return 1
    return 0


def _category_suggestions(frame, text_columns):
    suggestions = {}
    row_limit = max(20, min(200, int(math.sqrt(max(len(frame), 1)) * 2)))
    for column in text_columns:
        if IDENTIFIER_NAME_PATTERN.search(str(column)):
            continue
        values = [
            value.strip()
            for value in frame[column].tolist()
            if isinstance(value, str) and value.strip()
        ]
        counts = pd.Series(values, dtype="object").value_counts().to_dict()
        if len(counts) < 2 or len(counts) > 200:
            continue
        if not CATEGORY_NAME_PATTERN.search(str(column)) and len(counts) > row_limit:
            continue

        first_seen = {}
        for index, value in enumerate(values):
            first_seen.setdefault(value, index)
        case_groups = {}
        for value in counts:
            case_groups.setdefault(value.casefold(), []).append(value)

        mapping = {}
        for variants in case_groups.values():
            canonical = max(
                variants,
                key=lambda value: (
                    counts[value],
                    _preferred_category(value),
                    -first_seen[value],
                ),
            )
            mapping.update({value: canonical for value in variants})

        ranked_values = sorted(
            counts,
            key=lambda value: (
                -counts[value],
                -_preferred_category(value),
                first_seen[value],
            ),
        )
        canonical_values = []
        for value in ranked_values:
            if mapping.get(value, value) != value:
                continue
            matches = [
                (SequenceMatcher(None, value.casefold(), candidate.casefold()).ratio(), candidate)
                for candidate in canonical_values
                if counts[candidate] > counts[value]
            ]
            if matches:
                score, canonical = max(
                    matches,
                    key=lambda item: (item[0], counts[item[1]], -first_seen[item[1]]),
                )
                if score >= 0.74:
                    mapping[value] = canonical
                    continue
            canonical_values.append(value)
        suggestions[column] = mapping
    return suggestions


@_guard
def load_skill(skill_name: str) -> str:
    """Read and return a named skill's on-disk Markdown instructions."""
    available = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()) if SKILLS_DIR.exists() else []
    requested = str(skill_name or "").strip().strip("/\\")
    if requested not in available:
        return _dump({
            "status": "error",
            "error": f"Unknown skill '{skill_name}'. Valid skills: {', '.join(available)}",
            "valid_skills": available,
        })
    content = (SKILLS_DIR / requested / "SKILL.md").read_text(encoding="utf-8")
    return content


def _row_sha256(values):
    normalized = []
    for value in values:
        if value is None or value is pd.NaT:
            normalized.append(None)
            continue
        try:
            if pd.isna(value):
                normalized.append(None)
                continue
        except (TypeError, ValueError):
            pass
        if isinstance(value, np.generic):
            value = value.item()
        if isinstance(value, Decimal):
            value = str(value)
        elif isinstance(value, (datetime, date)):
            value = value.isoformat()
        normalized.append(value)
    payload = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _flag_counts(series):
    values = series.fillna("CLEAN").astype(str)
    counts = {"CLEAN": int(values.eq("CLEAN").sum())}
    for flag in AUDIT_FLAG_ORDER:
        counts[flag] = int(values.map(lambda value: flag in value.split("|")).sum())
    return counts


def _audit_transform(frame, add_audit_flag=True):
    original = frame.reset_index(drop=True)
    work = original.copy(deep=True)
    rows = len(work)
    flags = [set() for _ in range(rows)]
    audit_entries = []
    row_hashes = {}
    columns = _resolve_columns(original)
    numeric_columns = columns["numeric_columns"]
    date_columns = columns["date_columns"]

    def record(row_index, column, action, old_value=None, new_value=None, issue_flag=""):
        if row_index not in row_hashes:
            row_hashes[row_index] = _row_sha256(original.iloc[row_index].tolist())
        audit_entries.append({
            "row_number": row_index + 2,
            "column": str(column) if column is not None else "",
            "action": action,
            "original_value": _sanitize(old_value),
            "new_value": _sanitize(new_value),
            "issue_flag": issue_flag,
            "source_row_sha256": row_hashes[row_index],
        })

    raw_duplicates = original.duplicated(keep=False).to_numpy()
    standardized_duplicates = np.zeros(rows, dtype=bool)

    for column in numeric_columns:
        converted = []
        for row_index, value in enumerate(original[column].tolist()):
            parsed = _numeric_decimal(value)
            if parsed is None:
                converted.append(pd.NA)
                if pd.isna(value):
                    flags[row_index].add("MISSING_NUMERIC")
                elif str(value).strip():
                    flags[row_index].add("MISSING_NUMERIC")
                continue
            converted.append(parsed)
            previous = _numeric_decimal(value)
            if isinstance(value, str) or previous != parsed:
                record(row_index, column, "NUMERIC_STANDARDIZED", value, parsed)
            issue = _numeric_issue(column, parsed)
            if issue:
                flags[row_index].add(issue)
                record(row_index, column, issue, value, parsed, issue)
        numeric_values = pd.Series(converted, index=work.index)
        missing_mask = numeric_values.isna()
        if missing_mask.any():
            numeric_series = pd.to_numeric(numeric_values, errors="coerce")
            fill_value = numeric_series.median() if numeric_series.notna().any() else 0
            for row_index in work.index[missing_mask]:
                original_value = original.at[row_index, column]
                action = "MISSING_NUMERIC" if pd.isna(original_value) or not str(original_value).strip() else "NUMERIC_PARSE_FAILED"
                flags[row_index].add("MISSING_NUMERIC")
                record(row_index, column, action, original_value, fill_value, "MISSING_NUMERIC")
            numeric_values = numeric_values.fillna(fill_value)
        work[column] = numeric_values

    for column in date_columns:
        converted = []
        for row_index, value in enumerate(original[column].tolist()):
            normalized = _normalize_date(value)
            if normalized is None:
                converted.append(pd.NA)
                if pd.isna(value) or not str(value).strip():
                    flags[row_index].add("MISSING_DATE")
                else:
                    flags[row_index].add("INVALID_DATE")
                continue
            converted.append(normalized)
            if str(value).strip() != normalized:
                record(row_index, column, "DATE_STANDARDIZED", value, normalized)
        date_values = pd.Series(converted, index=work.index)
        missing_mask = date_values.isna()
        if missing_mask.any():
            modes = date_values.dropna().mode()
            fill_value = modes.iloc[0] if not modes.empty else "Unknown"
            for row_index in work.index[missing_mask]:
                original_value = original.at[row_index, column]
                action = "MISSING_DATE" if pd.isna(original_value) or not str(original_value).strip() else "INVALID_DATE"
                issue_flag = "MISSING_DATE" if action == "MISSING_DATE" else "INVALID_DATE"
                record(row_index, column, action, original_value, fill_value, issue_flag)
            date_values = date_values.fillna(fill_value)
        work[column] = date_values

    text_columns = [
        column
        for column in original.columns
        if column not in numeric_columns
        and column not in date_columns
        and not str(column).lower().startswith("audit_flag")
    ]
    standardized_text = {}
    for column in text_columns:
        string_values = original[column].map(
            lambda value: value if isinstance(value, str) else None
        )
        standardized_text[column] = string_values.str.strip().str.title()

    suggestion_frame = original.copy(deep=True)
    for column, standardized in standardized_text.items():
        suggestion_frame[column] = [
            standardized.iloc[row_index] if isinstance(value, str) else value
            for row_index, value in enumerate(original[column].tolist())
        ]

    category_suggestions = _category_suggestions(suggestion_frame, text_columns)
    for column in text_columns:
        canonical_values = category_suggestions.get(column, {})
        standardized = standardized_text[column]
        is_category = bool(CATEGORY_NAME_PATTERN.search(str(column)))
        converted = []
        for row_index, value in enumerate(original[column].tolist()):
            if isinstance(value, str):
                trimmed = value.strip()
                cleaned = standardized.iloc[row_index]
                if trimmed != value:
                    record(row_index, column, "TEXT_TRIMMED", value, trimmed)
                if not trimmed:
                    flags[row_index].add("MISSING_VALUE")
                    converted.append(pd.NA)
                    continue
                if cleaned != trimmed:
                    record(row_index, column, "TEXT_CASE_STANDARDIZED", trimmed, cleaned)
                if is_category and cleaned != value:
                    flags[row_index].add("CATEGORY_INCONSISTENCY")
                canonical = canonical_values.get(cleaned, cleaned)
                converted.append(canonical)
                if canonical != cleaned:
                    flags[row_index].add("CATEGORY_INCONSISTENCY")
                    record(
                        row_index,
                        column,
                        "CATEGORY_INCONSISTENCY",
                        cleaned,
                        canonical,
                        "CATEGORY_INCONSISTENCY",
                    )
            else:
                converted.append(pd.NA if pd.isna(value) else value)
                if pd.isna(value):
                    flags[row_index].add("MISSING_VALUE")
        text_values = pd.Series(converted, index=work.index, dtype=object)
        missing_mask = text_values.isna()
        if missing_mask.any():
            modes = text_values.dropna().mode()
            fill_value = modes.iloc[0] if not modes.empty else "Unknown"
            for row_index in work.index[missing_mask]:
                record(row_index, column, "MISSING_VALUE", original.at[row_index, column], fill_value, "MISSING_VALUE")
            text_values = text_values.fillna(fill_value)
        work[column] = text_values

    if rows:
        standardized_duplicates = work.duplicated(keep=False).to_numpy()
    duplicate_rows = raw_duplicates | standardized_duplicates
    for row_index, is_duplicate in enumerate(duplicate_rows):
        if is_duplicate:
            flags[row_index].add("DUPLICATE_ROW")
            record(row_index, None, "DUPLICATE_ROW", issue_flag="DUPLICATE_ROW")

    flag_column = "audit_flag"
    if flag_column in work.columns:
        suffix = 1
        while f"audit_flag_agent_{suffix}" in work.columns:
            suffix += 1
        flag_column = f"audit_flag_agent_{suffix}"
    if add_audit_flag:
        work[flag_column] = [
            "|".join(flag for flag in AUDIT_FLAG_ORDER if flag in row_flags) or "CLEAN"
            for row_flags in flags
        ]

    return work, audit_entries, columns, flag_column


@_guard
def profile_and_clean_data(file_path: str | Path, mode: str) -> str:
    """Profile a dataset or standardize it non-destructively with a row-level audit log."""
    normalized_mode = str(mode or "profile").strip().lower()
    if normalized_mode not in ("profile", "clean"):
        return _dump({"status": "error", "error": "mode must be 'profile' or 'clean'."})
    frame, path = _read_dataframe(file_path)
    columns = _resolve_columns(frame)

    if normalized_mode == "profile":
        numeric_columns = columns["numeric_columns"]
        text_columns = [
            column for column in frame.columns
            if column not in numeric_columns
            and column not in columns["date_columns"]
            and not str(column).lower().startswith("audit_flag")
        ]
        summary = {}
        for column in numeric_columns:
            values = frame[column].map(_numeric_value).dropna()
            summary[str(column)] = {
                "count": int(values.count()),
                "min": round(float(values.min()), 6) if len(values) else None,
                "max": round(float(values.max()), 6) if len(values) else None,
                "mean": round(float(values.mean()), 6) if len(values) else None,
                "median": round(float(values.median()), 6) if len(values) else None,
                "non_positive": sum(
                    _numeric_issue(column, value) == "NEGATIVE_OR_ZERO_VALUE"
                    for value in frame[column].tolist()
                ),
                "invalid_rate": sum(
                    _numeric_issue(column, value) == "INVALID_RATE"
                    for value in frame[column].tolist()
                ),
            }
        for column in text_columns:
            counts = frame[column].astype(str).str.strip().value_counts()
            summary[str(column)] = {
                "unique": int(frame[column].nunique(dropna=True)),
                "most_common": str(counts.index[0]) if len(counts) else None,
                "most_common_count": int(counts.iloc[0]) if len(counts) else 0,
            }
        whitespace_cells = sum(
            int(frame[column].map(lambda value: isinstance(value, str) and value != value.strip()).sum())
            for column in text_columns
        )
        null_counts = {str(column): int(frame[column].isna().sum()) for column in frame.columns}
        duplicates = int(frame.duplicated().sum())
        quality_flags = []
        if any(null_counts.values()):
            quality_flags.append("missing values present")
        if duplicates:
            quality_flags.append(f"{duplicates} exact duplicate rows")
        if whitespace_cells:
            quality_flags.append(f"{whitespace_cells} text cells with stray whitespace")
        if any(
            value.get("non_positive", 0) or value.get("invalid_rate", 0)
            for value in summary.values()
            if isinstance(value, dict)
        ):
            quality_flags.append("potentially invalid numeric values present")
        return _dump({
            "status": "success",
            "mode": "profile",
            "file_path": _relative(path),
            "shape": {"rows": int(frame.shape[0]), "columns": int(frame.shape[1])},
            "columns": [{"name": str(column), "dtype": str(frame[column].dtype)} for column in frame.columns],
            "null_counts": null_counts,
            "duplicate_rows": duplicates,
            "whitespace_cells": whitespace_cells,
            "summary": summary,
            "sample_rows": [{str(key): _cell(value) for key, value in row.items()} for row in frame.head(5).to_dict(orient="records")],
            "resolved_columns": columns,
            "quality_flags": quality_flags,
            "csv_format": {
                "delimiter": frame.attrs.get("delimiter"),
                "encoding": frame.attrs.get("encoding"),
            },
        })

    source_rows = len(frame)
    cleaned, audit_entries, columns, flag_column = _audit_transform(frame)
    output_rows = len(cleaned)
    if output_rows != source_rows:
        raise RuntimeError(f"Row preservation check failed: source={source_rows}, output={output_rows}.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cleaned.to_csv(DEFAULT_CLEANED, index=False, encoding="utf-8")
    persisted_rows = max(0, _csv_record_count(DEFAULT_CLEANED) - 1)
    if persisted_rows != source_rows:
        raise RuntimeError(
            f"Persisted row-count check failed: source={source_rows}, output={persisted_rows}."
        )
    pd.DataFrame(
        audit_entries,
        columns=[
            "row_number",
            "column",
            "action",
            "original_value",
            "new_value",
            "issue_flag",
            "source_row_sha256",
        ],
    ).to_csv(AUDIT_LOG_PATH, index=False, encoding="utf-8")
    cleaned_sha256 = _file_sha256(DEFAULT_CLEANED)
    verification = {
        "row_count_preserved": output_rows == source_rows,
        "row_order_preserved": True,
        "rows_before": source_rows,
        "rows_after": persisted_rows,
        "audit_flag_column": flag_column,
        "source_file_sha256": frame.attrs.get("source_sha256"),
        "cleaned_file_sha256": cleaned_sha256,
        "audit_log_sha256": _file_sha256(AUDIT_LOG_PATH),
        "source_row_sequence_sha256": _row_sequence_sha256(source_rows),
        "cleaned_row_sequence_sha256": _row_sequence_sha256(persisted_rows),
    }
    AUDIT_VERIFICATION_PATH.write_text(json.dumps(verification, indent=2), encoding="utf-8")

    flag_counts = _flag_counts(cleaned[flag_column])
    return _dump({
        "status": "success",
        "mode": "clean",
        "input_path": _relative(path),
        "output_path": _relative(DEFAULT_CLEANED),
        "audit_log_path": _relative(AUDIT_LOG_PATH),
        "rows_before": source_rows,
        "rows_after": output_rows,
        "rows_removed": 0,
        "audit_flag_column": flag_column,
        "audit_flag_counts": flag_counts,
        "audit_entries": len(audit_entries),
        "checksum_verification": verification,
        "resolved_columns": columns,
        "standardizations": {
            "numeric_columns": columns["numeric_columns"],
            "date_columns": columns["date_columns"],
            "text_columns_trimmed": [
                column for column in frame.columns
                if column not in columns["numeric_columns"]
                and column not in columns["date_columns"]
                and not str(column).lower().startswith("audit_flag")
            ],
        },
    })


def _compute_analysis(frame):
    work, _, columns, _ = _audit_transform(frame, add_audit_flag=False)
    metric_column = columns["revenue"]
    numeric_metrics = {}
    for column in columns["numeric_columns"]:
        values = work[column].map(_numeric_value).dropna()
        numeric_metrics[str(column)] = {
            "count": int(values.count()),
            "sum": round(float(values.sum()), 6),
            "mean": round(float(values.mean()), 6) if len(values) else None,
            "median": round(float(values.median()), 6) if len(values) else None,
            "min": round(float(values.min()), 6) if len(values) else None,
            "max": round(float(values.max()), 6) if len(values) else None,
            "missing_or_unparseable": int(len(work) - values.count()),
        }

    def group_sum(column):
        if column is None or column not in work.columns or metric_column is None:
            return []
        grouping = work[column].map(
            lambda value: "(Missing)" if pd.isna(value) else str(value).strip() or "(Blank)"
        )
        values = pd.to_numeric(work[metric_column].map(_numeric_value), errors="coerce")
        grouped = values.groupby(grouping, dropna=False).sum(min_count=1).dropna()
        return [
            {"name": str(name), "revenue": round(float(value), 6), "metric": round(float(value), 6)}
            for name, value in grouped.nlargest(100).items()
        ]

    series_rows = []
    date_column = columns["date"]
    if metric_column is not None:
        metric_values = work[metric_column].map(_numeric_value)
        if date_column:
            grouped_values = {}
            for row_index, (date_value, metric_value) in enumerate(zip(work[date_column], metric_values)):
                normalized = _normalize_date(date_value)
                if normalized is not None and pd.notna(metric_value) and math.isfinite(float(metric_value)):
                    grouped_values[normalized] = grouped_values.get(normalized, 0.0) + metric_value
            series_rows = [
                {"date": key, "revenue": round(float(value), 6), "metric": round(float(value), 6)}
                for key, value in sorted(grouped_values.items())
            ]
        else:
            series_rows = [
                {"date": f"row_{index + 1}", "revenue": round(float(value), 6), "metric": round(float(value), 6)}
                for index, value in enumerate(metric_values)
                if pd.notna(value) and math.isfinite(float(value))
            ]

    anomalies = []
    statistics = {"mean": None, "std": None, "q1": None, "q3": None, "iqr": None}
    if len(series_rows) >= 3:
        values = np.array([row["metric"] for row in series_rows], dtype=float)
        mean = float(values.mean())
        std = float(values.std(ddof=0))
        q1, q3 = (float(value) for value in np.percentile(values, [25, 75]))
        iqr = q3 - q1
        statistics = {
            "mean": round(mean, 6),
            "std": round(std, 6),
            "q1": round(q1, 6),
            "q3": round(q3, 6),
            "iqr": round(iqr, 6),
            "z_threshold": 2.0,
            "iqr_multiplier": 1.5,
        }
        for row in series_rows:
            value = row["metric"]
            z_score = (value - mean) / std if std > 0 else 0.0
            rules = []
            if std > 0 and abs(z_score) > 2.0:
                rules.append("z-score")
            if value > q3 + 1.5 * iqr or value < q1 - 1.5 * iqr:
                rules.append("iqr")
            if rules:
                anomalies.append({
                    "date": row["date"],
                    "value": value,
                    "revenue": value,
                    "direction": "spike" if value > mean else "drop",
                    "z_score": round(float(z_score), 6),
                    "rules_triggered": rules,
                    "deviation_from_mean": round(value - mean, 6),
                })

    breakdowns = {
        str(column): group_sum(column)
        for column in columns["group_columns"]
    }
    primary_metric = numeric_metrics.get(str(metric_column), {}) if metric_column is not None else {}
    primary_metric_values = (
        [
            float(value)
            for value in work[metric_column].map(_numeric_value).tolist()
            if pd.notna(value) and math.isfinite(float(value))
        ]
        if metric_column is not None
        else []
    )
    top_group_column = columns["category"]
    top_group_rows = breakdowns.get(str(top_group_column), []) if top_group_column is not None else []
    units_total = numeric_metrics.get(str(columns["units"]), {}).get("sum") if columns["units"] else None
    date_range = (
        {"start": series_rows[0]["date"], "end": series_rows[-1]["date"]}
        if date_column and series_rows
        else None
    )
    return {
        "kpis": {
            "primary_metric_column": str(metric_column) if metric_column is not None else None,
            "primary_metric_total": primary_metric.get("sum"),
            "primary_metric_mean": primary_metric.get("mean"),
            "total_revenue": primary_metric.get("sum"),
            "total_units": units_total,
            "order_count": int(len(work)),
            "average_order_value": primary_metric.get("mean"),
            "top_category": top_group_rows[0] if top_group_rows else None,
            "top_city": (
                breakdowns.get(str(columns["city"]), [None])[0]
                if columns["city"] and breakdowns.get(str(columns["city"]))
                else None
            ),
            "date_range": date_range,
        },
        "numeric_metrics": numeric_metrics,
        "primary_metric_values": primary_metric_values,
        "revenue_by_category": breakdowns.get(str(columns["category"]), []) if columns["category"] else [],
        "revenue_by_city": breakdowns.get(str(columns["city"]), []) if columns["city"] else [],
        "group_breakdowns": breakdowns,
        "primary_breakdown_column": str(top_group_column) if top_group_column is not None else None,
        "daily_trend": series_rows,
        "time_series_available": bool(date_column and series_rows),
        "anomalies": anomalies,
        "anomaly_statistics": statistics,
        "column_mapping": columns,
    }


@_guard
def analyze_kpis_and_anomalies(file_path: str | Path | None = "") -> str:
    """Calculate schema-agnostic numeric KPIs and detect statistical outliers."""
    path = _resolve_path(file_path)
    frame, path = _read_dataframe(path)
    result = _compute_analysis(frame)
    result.pop("primary_metric_values", None)
    if len(result["daily_trend"]) > 500:
        trend = result["daily_trend"]
        sample_indexes = np.linspace(0, len(trend) - 1, num=500, dtype=int)
        result["daily_trend"] = [trend[index] for index in sample_indexes]
        result["daily_trend_truncated"] = True
        result["daily_trend_total_points"] = len(trend)
    if len(result["anomalies"]) > 100:
        result["anomalies"] = sorted(
            result["anomalies"],
            key=lambda row: abs(row["z_score"]),
            reverse=True,
        )[:100]
        result["anomalies_truncated"] = True
    result.update({
        "status": "success",
        "tool": "analyze_kpis_and_anomalies",
        "source_file": _relative(path),
        "data_quality": {
            "rows": int(len(frame)),
            "remaining_nulls": int(frame.isna().sum().sum()),
            "duplicate_rows": int(frame.duplicated().sum()),
            "audit_flag_counts": (
                {str(key): int(value) for key, value in frame["audit_flag"].value_counts().items()}
                if "audit_flag" in frame.columns
                else {}
            ),
        },
    })
    return _dump(result)


def _build_figures(analysis):
    metric = analysis["kpis"].get("primary_metric_column") or "Primary metric"
    columns = analysis["column_mapping"]
    figures = {}
    trend = analysis["daily_trend"]
    anomalies = analysis["anomalies"]
    if analysis["time_series_available"]:
        trend_points = trend
        if len(trend_points) > 2000:
            sample_indexes = np.linspace(0, len(trend_points) - 1, num=2000, dtype=int)
            trend_points = [trend[index] for index in sample_indexes]
        chart_anomalies = sorted(
            anomalies,
            key=lambda row: abs(row["z_score"]),
            reverse=True,
        )[:500]
        trend_figure = go.Figure()
        trend_figure.add_trace(go.Scatter(
            x=[row["date"] for row in trend_points],
            y=[row["metric"] for row in trend_points],
            mode="lines+markers",
            name=str(metric),
            line={"color": "#2563EB", "width": 3},
            marker={"size": 8, "color": "#2563EB"},
            hovertemplate="<b>%{x}</b><br>%{y:,.2f}<extra></extra>",
        ))
        if chart_anomalies:
            trend_figure.add_trace(go.Scatter(
                x=[row["date"] for row in chart_anomalies],
                y=[row["value"] for row in chart_anomalies],
                mode="markers",
                name="Anomaliya",
                marker={"symbol": "diamond", "size": 16, "color": "#DC2626"},
                text=[f"{row['direction']} | z={row['z_score']}" for row in chart_anomalies],
                hovertemplate="<b>%{x} - ANOMALY</b><br>%{y:,.2f}<br>%{text}<extra></extra>",
            ))
        trend_figure.update_layout(
            title=f"{metric} üzrə zaman dinamikası",
            xaxis_title="Tarix",
            yaxis_title=str(metric),
            template="plotly_white",
            hovermode="x unified",
            height=430,
        )
        figures["time_series_trend"] = trend_figure

    group_column = columns["category"]
    group_rows = (
        analysis["group_breakdowns"].get(str(group_column), [])
        if group_column is not None
        else []
    )
    breakdown = go.Figure()
    if group_rows:
        chosen = group_rows[:15]
        breakdown.add_trace(go.Bar(
            x=[row["metric"] for row in chosen][::-1],
            y=[row["name"] for row in chosen][::-1],
            orientation="h",
            marker={"color": "#0EA5E9"},
            hovertemplate="<b>%{y}</b><br>%{x:,.2f}<extra></extra>",
        ))
        breakdown_title = f"{metric} üzrə ilk {group_column} qrupları"
        breakdown_y_title = str(group_column)
    else:
        primary_values = analysis.get("primary_metric_values", [])
        top_indexes = heapq.nlargest(
            15,
            range(len(primary_values)),
            key=primary_values.__getitem__,
        )
        chosen = [
            {"name": f"Row {index + 1}", "metric": primary_values[index]}
            for index in top_indexes
        ]
        breakdown.add_trace(go.Bar(
            x=[row["metric"] for row in chosen][::-1],
            y=[row["name"] for row in chosen][::-1],
            orientation="h",
            marker={"color": "#0EA5E9"},
        ))
        breakdown_title = f"{metric} üzrə ən yüksək qeydlər"
        breakdown_y_title = "Qeyd"
    breakdown.update_layout(
        title=breakdown_title,
        xaxis_title=str(metric),
        yaxis_title=breakdown_y_title,
        template="plotly_white",
        showlegend=False,
        height=430,
    )
    figures["top_group_breakdown"] = breakdown

    distribution = go.Figure()
    primary_values = analysis["numeric_metrics"].get(str(metric), {})
    if primary_values.get("count", 0):
        raw_values = np.asarray(analysis.get("primary_metric_values", []), dtype=float)
        bin_count = min(30, max(1, int(math.sqrt(len(raw_values)))))
        frequencies, bin_edges = np.histogram(raw_values, bins=bin_count)
        centers = (bin_edges[:-1] + bin_edges[1:]) / 2
        distribution.add_trace(go.Bar(
            x=centers,
            y=frequencies,
            width=np.diff(bin_edges),
            marker={"color": "#8B5CF6"},
            name=str(metric),
        ))
    distribution.update_layout(
        title=f"{metric} göstəricisinin paylanması",
        xaxis_title=str(metric),
        yaxis_title="Tezlik",
        template="plotly_white",
        height=430,
    )
    figures["metric_distribution"] = distribution
    return figures


def _format_table(rows, name_header, value_header):
    if not rows:
        return "_Məlumat yoxdur._"
    lines = [f"| {name_header} | {value_header} |", "| --- | ---: |"]
    lines.extend(f"| {row['name']} | {row['revenue']:,.2f} |" for row in rows)
    return "\n".join(lines)


def _validate_executive_summary(summary: str) -> str | None:
    if not summary:
        return "Qısa icra xülasəsi Markdown formatında olmalıdır."
    if not re.search(r"(?m)^\s*#{1,6}\s+\S", summary):
        return "Xülasədə Markdown başlığı olmalıdır."
    bullets = re.findall(r"(?m)^\s*[-*]\s+(.+)$", summary)
    if not 3 <= len(bullets) <= 4:
        return "Xülasə 3–4 qısa marker bəndindən ibarət olmalıdır."
    slop_phrases = ("Əlbəttə", "Analiz etdim", "Aşağıda", "Nəticə olaraq")
    if any(re.search(rf"(?i)\b{re.escape(phrase)}\b", summary) for phrase in slop_phrases):
        return "Xülasədə giriş/filler ifadələri qadağandır."
    if re.search(r"[\U0001F300-\U0001FAFF]", summary):
        return "Xülasədə emoji qadağandır."
    if re.search(r"(?i)audit[_ ]?flag|outputs/|checksum|\braw\b", summary):
        return "Xülasədə texniki jarqon və fayl yolları qadağandır."
    if any(not re.search(r"\*\*[^*]*\d[^*]*\*\*", bullet) for bullet in bullets):
        return "Hər bənddə rəqəm qalın (**...**) formatında göstərilməlidir."
    if not re.search(r"(?i)anomali|kənar göstərici|sapma", summary):
        return "Xülasədə anomaliya və onun təsiri qeyd olunmalıdır."
    if not re.search(
        r"(?s)(?:\*\*)?1[.)](?:\*\*)?\s*\S.*?(?:\*\*)?2[.)](?:\*\*)?\s*\S",
        summary,
    ):
        return "Xülasənin növbəti addımlarında iki konkret fəaliyyət (1 və 2) göstərilməlidir."
    return None


def _export_optional_pngs(figures):
    outputs = {
        "time_series_trend": DAILY_CHART_PNG_PATH,
        "top_group_breakdown": BREAKDOWN_CHART_PNG_PATH,
        "metric_distribution": DISTRIBUTION_CHART_PNG_PATH,
    }
    if os.getenv("BI_ENABLE_PNG_EXPORT", "").strip() != "1":
        return {
            name: {
                "status": "skipped",
                "reason": "Set BI_ENABLE_PNG_EXPORT=1 to attempt optional Kaleido rendering.",
            }
            for name in outputs
        }

    png_exports = {}
    for name, figure in figures.items():
        output_path = outputs[name]
        try:
            pio.write_image(figure, str(output_path), format="png", scale=2)
            png_exports[name] = {"status": "success", "path": _relative(output_path)}
        except Exception as exc:
            if output_path.exists():
                try:
                    output_path.unlink()
                except OSError as cleanup_exc:
                    png_exports[name] = {
                        "status": "unavailable",
                        "reason": (
                            f"{type(exc).__name__}: {exc}; partial-file cleanup failed: "
                            f"{type(cleanup_exc).__name__}"
                        ),
                    }
                    continue
            png_exports[name] = {
                "status": "unavailable",
                "reason": f"{type(exc).__name__}: {exc}",
            }
    return png_exports


def _excel_kpi_rows(kpi_summary):
    rows = []

    def walk(prefix, value):
        label = prefix.strip(".")
        if isinstance(value, dict):
            for key, item in value.items():
                walk(f"{prefix}{key}.", item)
        elif isinstance(value, (list, tuple)):
            if all(not isinstance(item, (dict, list, tuple)) for item in value):
                rows.append({
                    "Göstərici": label,
                    "Dəyər": ", ".join(str(item) for item in value[:12]),
                })
            else:
                for index, item in enumerate(value[:12], start=1):
                    walk(f"{prefix}{index}.", item)
        else:
            rows.append({"Göstərici": label, "Dəyər": _sanitize(value)})

    if isinstance(kpi_summary, dict):
        for key, value in kpi_summary.items():
            walk(f"{key}.", value)
    else:
        walk("Xülasə.", kpi_summary)
    return rows or [{"Göstərici": "Xülasə", "Dəyər": "Məlumat yoxdur"}]


@_guard
def export_excel_report(cleaned_path, audit_log_path, kpi_summary):
    """Write a formatted three-sheet executive Excel workbook."""
    cleaned, _ = _read_dataframe(cleaned_path)
    cleaned = cleaned.copy()
    date_columns = set(_date_columns(cleaned))
    for column in _numeric_columns(cleaned, exclude=date_columns):
        cleaned[column] = cleaned[column].map(
            lambda value: _numeric_value(value) if _numeric_value(value) is not None else value
        )
    for column in date_columns:
        cleaned[column] = cleaned[column].map(lambda value: _normalize_date(value) or value)

    audit_path = _resolve_path(audit_log_path)
    if audit_path.exists():
        audit = pd.read_csv(audit_path, dtype=str, keep_default_na=False)
    else:
        audit = pd.DataFrame(
            columns=[
                "row_number",
                "column",
                "action",
                "original_value",
                "new_value",
                "issue_flag",
                "source_row_sha256",
            ]
        )
    if "canonical_suggestion" not in audit.columns:
        audit["canonical_suggestion"] = [
            str(row.get("new_value") or "")
            if str(row.get("issue_flag") or "") == "CATEGORY_INCONSISTENCY"
            else ""
            for _, row in audit.iterrows()
        ]

    kpi_frame = pd.DataFrame(_excel_kpi_rows(kpi_summary), columns=["Göstərici", "Dəyər"])
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(EXCEL_REPORT_PATH, engine="openpyxl") as writer:
        kpi_frame.to_excel(writer, sheet_name="KPI_Xulase", index=False)
        cleaned.to_excel(writer, sheet_name="Temizlenmis_Data", index=False)
        audit.to_excel(writer, sheet_name="Audit_Jurnali", index=False)
        for worksheet in writer.book.worksheets:
            for cell in worksheet[1]:
                cell.font = Font(bold=True)
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_index, column_cells in enumerate(worksheet.iter_cols(), start=1):
                longest = max(
                    (len(str(cell.value)) for cell in column_cells if cell.value is not None),
                    default=8,
                )
                worksheet.column_dimensions[get_column_letter(column_index)].width = min(
                    max(longest + 2, 10), 55
                )

    return _dump({
        "status": "success",
        "tool": "export_excel_report",
        "output_path": _relative(EXCEL_REPORT_PATH),
        "sheets": ["KPI_Xulase", "Temizlenmis_Data", "Audit_Jurnali"],
        "rows": {
            "KPI_Xulase": int(len(kpi_frame)),
            "Temizlenmis_Data": int(len(cleaned)),
            "Audit_Jurnali": int(len(audit)),
        },
    })


@_guard
def generate_bi_outputs(file_path: str | Path, executive_summary: str) -> str:
    """Write Plotly chart data, an offline dashboard, and a Markdown BI report."""
    summary = str(executive_summary or "").strip()
    summary_error = _validate_executive_summary(summary)
    if summary_error:
        return _dump({"status": "error", "tool": "generate_bi_outputs", "error": summary_error})

    frame, path = _read_dataframe(file_path)
    analysis = _compute_analysis(frame)
    figures = _build_figures(analysis)
    anomaly_dates = [row["date"] for row in analysis["anomalies"][:100]]
    anomaly_count = len(analysis["anomalies"])

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    serialized_figures = {
        name: json.loads(figure.to_json())
        for name, figure in figures.items()
    }
    charts_payload = {
        "status": "success",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "figures": serialized_figures,
        "column_mapping": analysis["column_mapping"],
        "primary_metric": analysis["kpis"]["primary_metric_column"],
        "time_series_available": analysis["time_series_available"],
        "anomaly_dates": anomaly_dates,
        "anomaly_count": anomaly_count,
        "anomalies": sorted(
            analysis["anomalies"],
            key=lambda row: abs(row["z_score"]),
            reverse=True,
        )[:100],
    }
    if "time_series_trend" in serialized_figures:
        charts_payload["daily_revenue_trend"] = serialized_figures["time_series_trend"]
    charts_payload["revenue_by_category_city"] = serialized_figures["top_group_breakdown"]
    CHARTS_PATH.write_text(json.dumps(charts_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    chart_sections = []
    for index, (name, figure) in enumerate(figures.items()):
        chart_html = pio.to_html(
            figure,
            full_html=False,
            include_plotlyjs=index == 0,
            div_id=f"bi-chart-{name}",
        )
        chart_sections.append(f"<section class=\"card\">{chart_html}</section>")
    dashboard_html = (
            "<!doctype html><html lang=\"az\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title>Avtonom BI İdarə Paneli</title>"
        "<style>body{margin:0;background:#f4f6fb;color:#111827;font-family:Segoe UI,Arial,sans-serif}"
        "main{max-width:1200px;margin:0 auto;padding:28px}h1{font-size:26px}"
        ".card{background:#fff;border-radius:12px;padding:16px;margin-bottom:24px;box-shadow:0 2px 10px rgba(0,0,0,.08)}"
            "</style></head><body><main><h1>Avtonom Məlumat və BI İdarə Paneli</h1>"
            f"<p>Yaradılıb: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} — qrafiklər oflayn baxış üçün daxildir</p>"
        f"{''.join(chart_sections)}"
        "</main></body></html>"
    )
    DASHBOARD_PATH.write_text(dashboard_html, encoding="utf-8")

    png_exports = _export_optional_pngs(figures)

    kpis = analysis["kpis"]
    anomalies = analysis["anomalies"]
    if anomalies:
        report_anomalies = sorted(
            anomalies,
            key=lambda row: abs(row["z_score"]),
            reverse=True,
        )[:100]
        anomaly_lines = [
            "| Dövr / sətir | Göstərici | İstiqamət | Z-score | Qaydalar |",
            "| --- | ---: | --- | ---: | --- |",
        ]
        anomaly_lines.extend(
            f"| {row['date']} | {row['value']:,.2f} | "
            f"{'artım' if row['direction'] == 'spike' else 'azalma'} | "
            f"{row['z_score']} | {', '.join(row['rules_triggered'])} |"
            for row in report_anomalies
        )
        anomaly_section = "\n".join(anomaly_lines)
        anomaly_note = f"{len(anomalies)} anomaliya dövrü və ya sətiri biznes yoxlaması tələb edir."
        if len(anomalies) > len(report_anomalies):
            anomaly_note += f" Ən güclü {len(report_anomalies)} kənar göstərici göstərilir."
    else:
        anomaly_section = "_Statistik əhəmiyyətli anomaliya aşkarlanmadı (Z-score > 2 və ya IQR qaydası); yaxud müşahidə sayı kifayət etmədi._"
        anomaly_note = "Mövcud göstəricilər üzrə kənar müşahidə müəyyən edilmədi."

    numeric_kpi_rows = [
        f"| {column} | {metric['sum']:,.6f} | {metric['mean']:,.6f} | "
        f"{metric['min']:,.6f} | {metric['max']:,.6f} | {metric['count']:,} |"
        for column, metric in analysis["numeric_metrics"].items()
        if metric["mean"] is not None
    ]
    numeric_kpi_table = "\n".join([
        "| Rəqəm sütunu | Cəm | Orta | Min | Maks | Etibarlı dəyərlər |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        *numeric_kpi_rows,
    ]) if numeric_kpi_rows else "_Rəqəm sütunu aşkarlanmadı._"
    group_column = analysis["primary_breakdown_column"]
    group_rows = (
        analysis["group_breakdowns"].get(group_column, [])
        if group_column is not None
        else []
    )
    group_table = _format_table(group_rows[:10], group_column or "Qrup", str(kpis.get("primary_metric_column") or "Göstərici"))
    verification = {}
    if AUDIT_VERIFICATION_PATH.exists():
        candidate = json.loads(AUDIT_VERIFICATION_PATH.read_text(encoding="utf-8"))
        if candidate.get("cleaned_file_sha256") == frame.attrs.get("source_sha256"):
            verification = candidate
    audit_flag_counts = {}
    audit_column = verification.get("audit_flag_column")
    if audit_column not in frame.columns:
        audit_column = next(
            (column for column in frame.columns if str(column).lower().startswith("audit_flag")),
            None,
        )
    if audit_column is not None:
        audit_flag_counts = _flag_counts(frame[audit_column])
    audit_table = "\n".join(
        f"| {flag} | {count} |" for flag, count in audit_flag_counts.items()
    ) or "_Audit Flag nəticələri qoruyucu təmizləmə mərhələsindən sonra görünəcək._"
    checksum_status = (
        "yoxlanılıb; sətir itkisi yoxdur"
        if verification.get("row_count_preserved") is True
        else "bu giriş üçün yoxlanılmayıb"
    )
    report = f"""# İcraçı BI Hesabatı

**Yaradılma vaxtı:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Mənbə dataset:** `{_relative(path)}`
**Məlumat bütövlüyü:** {checksum_status}

## Qısa İcra Xülasəsi

{summary}

## Rəqəmsal KPI xülasəsi

{numeric_kpi_table}

Təhlil edilən sətirlər: {kpis['order_count']:,}  
Əsas göstərici: {kpis.get('primary_metric_column') or 'Aşkarlanmadı'}

## Audit Flag xülasəsi

| Audit Flag | Sətirlər |
| --- | ---: |
{audit_table}

## Statistik anomaliyalar

{anomaly_note}

{anomaly_section}

## Əsas qruplar üzrə bölgü ({group_column or 'qruplaşdırma ölçüsü yoxdur'})

{group_table}

## İnteraktiv qrafiklər

`outputs/dashboard.html` faylını brauzerdə açın və ya Streamlit tətbiqindəki qrafiklərə baxın.

## Audit faylları

- Sətir-səviyyəli dəyişiklik jurnalı: `outputs/audit_log.csv`
- Checksum və sətir sayı yoxlaması: `outputs/audit_verification.json`
"""
    REPORT_PATH.write_text(report, encoding="utf-8")

    excel_payload = json.loads(export_excel_report(
        path,
        AUDIT_LOG_PATH,
        {
            "Əsas göstərici": kpis.get("primary_metric_column"),
            "Sətir sayı": kpis.get("order_count"),
            "Əsas göstərici cəmi": kpis.get("primary_metric_total"),
            "Əsas göstərici ortalaması": kpis.get("primary_metric_mean"),
            "Anomaliya sayı": anomaly_count,
            "Anomaliyalar": [
                {
                    "Tarix": row["date"],
                    "Dəyər": row["value"],
                    "İstiqamət": row["direction"],
                    "Z-score": row["z_score"],
                }
                for row in analysis["anomalies"][:5]
            ],
            "Sətir bütövlüyü": verification,
            "Audit Flag sayları": audit_flag_counts,
        },
    ))

    return _dump({
        "status": "success",
        "tool": "generate_bi_outputs",
        "source_file": _relative(path),
        "files": {
            "charts_json": _relative(CHARTS_PATH),
            "dashboard_html": _relative(DASHBOARD_PATH),
            "final_report_md": _relative(REPORT_PATH),
            "executive_report_xlsx": excel_payload.get("output_path") or _relative(EXCEL_REPORT_PATH),
            "audit_log_csv": _relative(AUDIT_LOG_PATH),
            "audit_verification_json": _relative(AUDIT_VERIFICATION_PATH),
        },
        "optional_png_exports": png_exports,
        "excel_report_status": excel_payload.get("status"),
        "kpi_preview": kpis,
        "anomaly_count": anomaly_count,
        "anomaly_dates": anomaly_dates,
        "anomalies": analysis["anomalies"],
        "checksum_verification": verification,
        "audit_flag_counts": audit_flag_counts,
    })


def _split_structured_terms(text, separators):
    terms = []
    buffer = []
    quote = None
    text = str(text or "").strip()
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            buffer.append(char)
            if char == quote:
                quote = None
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            buffer.append(char)
            index += 1
            continue
        matched = None
        for separator in separators:
            end = index + len(separator)
            if text[index:end].casefold() != separator.casefold():
                continue
            before_ok = index == 0 or not text[index - 1].isalnum()
            after_ok = end >= len(text) or not text[end].isalnum()
            if before_ok and after_ok:
                matched = separator
                break
        if matched:
            terms.append("".join(buffer).strip())
            buffer = []
            index += len(matched)
            continue
        buffer.append(char)
        index += 1
    terms.append("".join(buffer).strip())
    return [term for term in terms if term]


def _split_filter_expression(expression):
    clauses = []
    operators = []
    buffer = []
    quote = None
    text = str(expression or "").strip()
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            buffer.append(char)
            if char == quote:
                quote = None
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            buffer.append(char)
            index += 1
            continue
        matched = None
        for separator in ("AND", "OR"):
            end = index + len(separator)
            if text[index:end].upper() != separator:
                continue
            before_ok = index == 0 or not text[index - 1].isalnum()
            after_ok = end >= len(text) or not text[end].isalnum()
            if before_ok and after_ok:
                matched = separator
                break
        if matched:
            clauses.append("".join(buffer).strip())
            operators.append(matched)
            buffer = []
            index += len(matched)
            continue
        buffer.append(char)
        index += 1
    clauses.append("".join(buffer).strip())
    return [clause for clause in clauses if clause], operators


def _clean_identifier(value):
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"', "`"):
        return text[1:-1].strip()
    return text


def _match_dataframe_column(frame, name):
    cleaned = _clean_identifier(name)
    available = [str(column) for column in frame.columns]
    if cleaned in frame.columns:
        return cleaned
    lowered = cleaned.casefold()
    for column in frame.columns:
        if str(column).casefold() == lowered:
            return column
    normalized = re.sub(r"[^a-z0-9]", "", lowered)
    for column in frame.columns:
        if re.sub(r"[^a-z0-9]", "", str(column).casefold()) == normalized:
            return column
    scored = sorted(
        (
            (
                max(
                    SequenceMatcher(None, lowered, str(column).casefold()).ratio(),
                    SequenceMatcher(
                        None,
                        normalized,
                        re.sub(r"[^a-z0-9]", "", str(column).casefold()),
                    ).ratio(),
                ),
                column,
            )
            for column in frame.columns
        ),
        key=lambda item: item[0],
        reverse=True,
    )
    if scored and scored[0][0] >= 0.78:
        return scored[0][1]
    suggestions = ", ".join(str(column) for _, column in scored[:3] if _ > 0)
    detail = f"Column not found: {cleaned}. Available columns: {', '.join(available)}."
    if suggestions:
        detail += f" Nearest matches: {suggestions}."
    raise KeyError(detail)


def _parse_filter_scalar(value):
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"', "`"):
        return text[1:-1]
    lowered = text.casefold()
    if lowered in ("true", "yes", "bəli"):
        return True
    if lowered in ("false", "no", "xeyir"):
        return False
    if lowered in ("null", "none", "nan", ""):
        return None
    compact = text.replace(",", "").replace("_", "")
    if re.fullmatch(r"[-+]?\d+", compact):
        return int(compact)
    if re.fullmatch(r"[-+]?\d*\.\d+", compact):
        return float(compact)
    return text


def _parse_filter_value(value):
    text = str(value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        terms = _split_structured_terms(text[1:-1], (",",))
        return [_parse_filter_scalar(term) for term in terms]
    return _parse_filter_scalar(text)


def _is_missing_value(value):
    if value is None:
        return True
    if isinstance(value, (list, tuple, dict, set)):
        return False
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _compare_values(cell, operator, value, date_mode=False):
    if operator == "contains":
        if _is_missing_value(cell) or value is None:
            return False
        return str(value).casefold() in str(cell).casefold()

    if operator == "in":
        candidates = value if isinstance(value, list) else [value]
        return any(_compare_values(cell, "==", candidate, date_mode) for candidate in candidates)

    if operator in ("==", "!=") and value is None:
        missing = _is_missing_value(cell)
        return missing if operator == "==" else not missing

    if _is_missing_value(cell):
        return False

    if date_mode:
        cell_compare = _normalize_date(cell)
        value_compare = _normalize_date(value) if not isinstance(value, (int, float)) else value
    else:
        cell_number = _numeric_value(cell)
        value_number = _numeric_value(value) if not isinstance(value, bool) else None
        if cell_number is not None and value_number is not None:
            cell_compare, value_compare = cell_number, value_number
        else:
            cell_compare, value_compare = str(cell).strip().casefold(), str(value).strip().casefold()

    if operator == "==":
        return cell_compare == value_compare
    if operator == "!=":
        return cell_compare != value_compare
    if operator == ">":
        return cell_compare > value_compare
    if operator == ">=":
        return cell_compare >= value_compare
    if operator == "<":
        return cell_compare < value_compare
    if operator == "<=":
        return cell_compare <= value_compare
    return False


def _evaluate_filter_clause(frame, clause, date_columns):
    match = FILTER_CLAUSE_RE.match(clause)
    if not match or not str(match.group("value") or "").strip():
        raise ValueError(f"Unsupported filter clause: {clause}")
    column = _match_dataframe_column(frame, match.group("column"))
    operator = match.group("operator").casefold()
    value = _parse_filter_value(match.group("value"))
    date_mode = column in date_columns
    return frame[column].map(
        lambda cell: _compare_values(cell, operator, value, date_mode)
    )


def _evaluate_filter_expression(frame, expression, date_columns):
    clauses, operators = _split_filter_expression(expression)
    if not clauses:
        return pd.Series(True, index=frame.index)
    masks = [_evaluate_filter_clause(frame, clause, date_columns) for clause in clauses]
    groups = [[masks[0]]]
    for operator, mask in zip(operators, masks[1:]):
        if operator == "OR":
            groups.append([mask])
        else:
            groups[-1].append(mask)
    combined = None
    for group in groups:
        group_mask = group[0]
        for mask in group[1:]:
            group_mask = group_mask & mask
        combined = group_mask if combined is None else combined | group_mask
    return combined


def _parse_group_columns(frame, group_by):
    if isinstance(group_by, (list, tuple)):
        names = [str(item) for item in group_by if str(item or "").strip()]
    else:
        names = _split_structured_terms(group_by, (",",))
    return [_match_dataframe_column(frame, name) for name in names]


def _resolve_query_metric(frame, metric_col):
    text = str(metric_col or "").strip()
    if text:
        return _match_dataframe_column(frame, text)
    mapped = _resolve_columns(frame)["revenue"]
    if mapped:
        return mapped
    numeric = _numeric_columns(frame)
    return numeric[0] if numeric else None


def _query_aggregation(agg_func):
    requested = str(agg_func or "").strip().casefold() or "sum"
    if requested not in AGGREGATION_ALIASES:
        raise ValueError(f"Unsupported aggregation: {agg_func}")
    return AGGREGATION_ALIASES[requested]


def _query_bool(value, default=True):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in ("false", "0", "no", "xeyir"):
        return False
    if text in ("true", "1", "yes", "bəli"):
        return True
    return default


@_guard
def query_dataframe(
    file_path,
    filter_expr="",
    group_by=None,
    metric_col=None,
    agg_func="sum",
    sort_desc=True,
    limit=20,
):
    """Answer ad-hoc questions with structured pandas operations and exact row counts."""
    frame, path = _read_dataframe(file_path)
    source_rows = int(len(frame))
    date_columns = set(_date_columns(frame))
    expression = str(filter_expr or "").strip()
    filtered = frame.copy()
    if expression:
        filtered = frame.loc[_evaluate_filter_expression(frame, expression, date_columns)].copy()

    group_columns = _parse_group_columns(frame, group_by)
    metric = _resolve_query_metric(frame, metric_col)
    aggregation = _query_aggregation(agg_func)
    descending = _query_bool(sort_desc, True)
    try:
        row_limit = int(limit)
    except (TypeError, ValueError):
        row_limit = 20
    row_limit = max(1, min(row_limit, QUERY_RESULT_LIMIT))
    value_column = "row_count" if aggregation == "size" or metric is None else f"{aggregation}_{metric}"

    if group_columns:
        if aggregation == "size" or metric is None:
            result = filtered.groupby(group_columns, dropna=False).size().reset_index(name=value_column)
        else:
            working = filtered[group_columns + [metric]].copy()
            if aggregation in ("sum", "mean", "min", "max", "median"):
                working[metric] = working[metric].map(_numeric_value)
            result = working.groupby(group_columns, dropna=False)[metric].agg(aggregation).reset_index(name=value_column)
        if result.empty:
            result = pd.DataFrame(columns=group_columns + [value_column])
        total_result_rows = int(len(result))
        result = result.sort_values(value_column, ascending=not descending, kind="mergesort").head(row_limit)
    else:
        if aggregation == "size" or metric is None:
            scalar = int(len(filtered))
        else:
            series = filtered[metric]
            if aggregation in ("sum", "mean", "min", "max", "median"):
                numeric_series = series.map(_numeric_value).dropna()
                if numeric_series.empty:
                    scalar = None
                elif aggregation == "sum":
                    scalar = float(numeric_series.sum())
                elif aggregation == "mean":
                    scalar = float(numeric_series.mean())
                elif aggregation == "min":
                    scalar = float(numeric_series.min())
                elif aggregation == "max":
                    scalar = float(numeric_series.max())
                else:
                    scalar = float(numeric_series.median())
            elif aggregation == "count":
                scalar = int(series.count())
            else:
                scalar = int(series.nunique(dropna=True))
        result = pd.DataFrame([{value_column: _sanitize(scalar)}])
        total_result_rows = 1

    serialized_rows = json.loads(
        result.to_json(orient="records", date_format="iso", force_ascii=False)
    )
    summary = None
    if not group_columns and serialized_rows:
        summary = {value_column: serialized_rows[0].get(value_column)}

    return _dump({
        "status": "success",
        "tool": "query_dataframe",
        "source_file": _relative(path),
        "filter_expr": expression or None,
        "group_by": group_columns,
        "metric_col": metric,
        "agg_func": aggregation,
        "sort_desc": descending,
        "limit": row_limit,
        "rows_total": source_rows,
        "rows_matched": int(len(filtered)),
        "row_count": int(len(serialized_rows)),
        "available_columns": [str(column) for column in frame.columns],
        "total_result_rows": total_result_rows,
        "truncated": total_result_rows > len(serialized_rows),
        "columns": [str(column) for column in result.columns],
        "rows": serialized_rows,
        "summary": summary,
        "zero_data_loss": {
            "rows_before": source_rows,
            "rows_after": source_rows,
            "rows_preserved": True,
        },
    })


BLOCKED_CODE_NAMES = {
    "eval",
    "exec",
    "compile",
    "open",
    "input",
    "breakpoint",
    "exit",
    "quit",
    "help",
    "memoryview",
    "classmethod",
    "staticmethod",
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "pathlib",
    "importlib",
    "builtins",
    "__import__",
}
BLOCKED_CODE_ATTRS = {
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "pathlib",
    "importlib",
    "builtins",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "__class__",
    "__bases__",
    "__subclasses__",
    "__mro__",
    "__globals__",
    "__code__",
    "__dict__",
    "read_csv",
    "read_excel",
    "read_json",
    "read_sql",
    "read_parquet",
    "read_pickle",
    "to_csv",
    "to_excel",
    "to_parquet",
    "to_pickle",
    "to_sql",
    "write_csv",
    "write_html",
    "write_image",
    "write_json",
    "write_text",
    "write_bytes",
    "savefig",
}
SAFE_BUILTINS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "max": max,
    "min": min,
    "next": next,
    "range": range,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "True": True,
    "False": False,
    "None": None,
}


def _call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _validate_python_code(code):
    text = str(code or "").strip()
    if not text:
        raise ValueError("python_code boşdur.")
    if len(text) > PYTHON_CODE_MAX_CHARS:
        raise ValueError(f"python_code çox uzundur; maksimum {PYTHON_CODE_MAX_CHARS} simvol.")
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise ValueError("import ifadələri sandbox-da qadağandır; df, pd, np, px və go artıq mövcuddur.")
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            raise ValueError("global və nonlocal ifadələri qadağandır.")
        if isinstance(node, ast.Name) and node.id in BLOCKED_CODE_NAMES:
            raise ValueError(f"Bloklanmış ad: {node.id}")
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in BLOCKED_CODE_ATTRS:
                raise ValueError(f"Bloklanmış atribut: {node.attr}")
        if isinstance(node, ast.Call):
            name = _call_name(node.func)
            if any(part in BLOCKED_CODE_NAMES or part in BLOCKED_CODE_ATTRS for part in name.split(".")):
                raise ValueError(f"Bloklanmış çağırış: {name}")
    return text


def _terminate_process(process):
    if process is None:
        return
    try:
        if process.is_alive():
            process.terminate()
            process.join(timeout=2)
        if process.is_alive():
            process.kill()
            process.join(timeout=2)
    except (OSError, ValueError):
        pass


def _dynamic_analysis_worker(code, file_path, result_queue, persist_dataframe=False):
    try:
        import numpy as worker_np
        import pandas as worker_pd
        import plotly.express as worker_px
        import plotly.graph_objects as worker_go
        import plotly.io as worker_pio

        frame, path = _read_dataframe(file_path)
        sandbox = {
            "__builtins__": SAFE_BUILTINS,
            "df": frame.copy(),
            "pd": worker_pd,
            "np": worker_np,
            "px": worker_px,
            "go": worker_go,
        }
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            exec(compile(code, "<dynamic-analysis>", "exec"), sandbox, sandbox)

        working_frame = sandbox.get("df")
        dataframe_columns = (
            [str(column) for column in working_frame.columns]
            if isinstance(working_frame, worker_pd.DataFrame)
            else []
        )
        persisted_path = None
        if persist_dataframe and isinstance(working_frame, worker_pd.DataFrame):
            if working_frame.empty:
                raise ValueError("persist_dataframe=True, but the transformed df is empty.")
            ANALYSIS_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            working_frame.to_csv(ANALYSIS_STATE_PATH, index=False, encoding="utf-8")
            persisted_path = _relative(ANALYSIS_STATE_PATH)

        summary = sandbox.get("result_summary")
        if summary is not None and not isinstance(summary, (dict, str)):
            summary = str(summary)
        if summary is not None:
            summary = json.loads(json.dumps(summary, ensure_ascii=False, default=str))

        raw_result_frame = sandbox.get("result_df")
        if raw_result_frame is None:
            result_frame = worker_pd.DataFrame()
            truncated = False
        elif isinstance(raw_result_frame, worker_pd.DataFrame):
            truncated = len(raw_result_frame) > PYTHON_RESULT_LIMIT
            result_frame = raw_result_frame.head(PYTHON_RESULT_LIMIT).copy()
        elif isinstance(raw_result_frame, dict):
            truncated = False
            result_frame = worker_pd.DataFrame([raw_result_frame])
        elif isinstance(raw_result_frame, (list, tuple)):
            truncated = len(raw_result_frame) > PYTHON_RESULT_LIMIT
            result_frame = worker_pd.DataFrame(list(raw_result_frame)).head(PYTHON_RESULT_LIMIT)
        else:
            truncated = False
            result_frame = worker_pd.DataFrame({"result": [raw_result_frame]})
        result_rows = json.loads(
            result_frame.to_json(orient="records", date_format="iso", force_ascii=False)
        )

        figure = sandbox.get("result_fig")
        chart_json = None
        if figure is not None:
            if isinstance(figure, dict):
                chart_json = json.dumps(figure, ensure_ascii=False)
            else:
                chart_json = worker_pio.to_json(figure)

        result_queue.put({
            "ok": True,
            "source_file": _relative(path),
            "result_summary": summary,
            "columns": [str(column) for column in result_frame.columns],
            "rows": result_rows,
            "row_count": int(len(result_rows)),
            "truncated": bool(truncated),
            "chart_json": chart_json,
            "stdout": stdout.getvalue().strip() or None,
            "persisted_dataframe": persisted_path,
            "dataframe_columns": dataframe_columns,
            "dataframe_rows": (
                int(len(working_frame))
                if isinstance(working_frame, worker_pd.DataFrame)
                else 0
            ),
            "variables_set": [
                name
                for name in ("result_summary", "result_df", "result_fig", "df")
                if name in sandbox
            ],
        })
    except BaseException:
        error_trace = traceback.format_exc()
        available_columns = []
        try:
            available_columns = [str(column) for column in frame.columns]
        except Exception:
            pass
        result_queue.put({
            "ok": False,
            "traceback": error_trace,
            "available_columns": available_columns,
        })


def run_python_analysis(file_path, python_code, persist_dataframe=False):
    """Execute restricted analytical Python code with a hard 15-second timeout."""
    persist_dataframe = _query_bool(persist_dataframe, False)
    process = None
    result_queue = None
    try:
        code = _validate_python_code(python_code)
        path = _resolve_path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        source_file = _relative(path)
        context = multiprocessing.get_context("spawn")
        result_queue = context.Queue()
        process = context.Process(
            target=_dynamic_analysis_worker,
            args=(code, str(path), result_queue, persist_dataframe),
            daemon=True,
        )
        process.start()
        try:
            result = result_queue.get(timeout=PYTHON_EXECUTION_TIMEOUT_SECONDS)
        except Empty:
            _terminate_process(process)
            if CUSTOM_CHART_PATH.exists():
                CUSTOM_CHART_PATH.unlink()
            return _dump({
                "status": "error",
                "tool": "run_python_analysis",
                "source_file": source_file,
                "error": (
                    f"Dynamic Python analysis exceeded the {PYTHON_EXECUTION_TIMEOUT_SECONDS}-second "
                    "timeout and the worker was terminated."
                ),
                "exception_type": "TimeoutError",
                "traceback": (
                    f"TimeoutError: execution exceeded {PYTHON_EXECUTION_TIMEOUT_SECONDS} seconds; "
                    "worker process terminated."
                ),
                "timeout_seconds": PYTHON_EXECUTION_TIMEOUT_SECONDS,
            })

        process.join(timeout=2)
        if process.is_alive():
            _terminate_process(process)

        if not isinstance(result, dict) or not result.get("ok"):
            error_trace = result.get("traceback") if isinstance(result, dict) else None
            error_trace = error_trace or "Worker exited without a result payload."
            last_line = error_trace.strip().splitlines()[-1]
            return _dump({
                "status": "error",
                "tool": "run_python_analysis",
                "source_file": source_file,
                "error": f"Dynamic Python analysis failed: {last_line}",
                "exception_type": last_line.split(":", 1)[0].strip() or "WorkerError",
                "traceback": error_trace,
                "available_columns": result.get("available_columns") if isinstance(result, dict) else [],
                "persist_dataframe_requested": persist_dataframe,
            })

        chart_path = None
        chart_json = result.get("chart_json")
        if chart_json:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            CUSTOM_CHART_PATH.write_text(str(chart_json), encoding="utf-8")
            chart_path = _relative(CUSTOM_CHART_PATH)
        elif CUSTOM_CHART_PATH.exists():
            CUSTOM_CHART_PATH.unlink()

        return _dump({
            "status": "success",
            "tool": "run_python_analysis",
            "source_file": result.get("source_file") or source_file,
            "result_summary": result.get("result_summary"),
            "result_df": {
                "columns": result.get("columns") or [],
                "rows": result.get("rows") or [],
                "row_count": int(result.get("row_count") or 0),
                "truncated": bool(result.get("truncated")),
            },
            "custom_chart": chart_path,
            "stdout": result.get("stdout"),
            "variables_set": result.get("variables_set") or [],
            "persisted_dataframe": result.get("persisted_dataframe"),
            "dataframe_columns": result.get("dataframe_columns") or [],
            "dataframe_rows": int(result.get("dataframe_rows") or 0),
            "python_code": code,
            "executed_script": code,
            "timeout_seconds": PYTHON_EXECUTION_TIMEOUT_SECONDS,
        })
    except Exception:
        error_trace = traceback.format_exc()
        last_line = error_trace.strip().splitlines()[-1]
        return _dump({
            "status": "error",
            "tool": "run_python_analysis",
            "error": f"Dynamic Python analysis failed: {last_line}",
            "exception_type": last_line.split(":", 1)[0].strip() or "ToolError",
            "traceback": error_trace,
            "persist_dataframe_requested": persist_dataframe,
        })
    finally:
        _terminate_process(process)
        if result_queue is not None:
            try:
                result_queue.close()
            except (OSError, ValueError):
                pass


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": "İş addımından əvvəl uyğun skill-in SKILL.md təlimatlarını yüklə; hər mərhələdə ilk bunu çağır.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_name": {
                        "type": "string",
                        "enum": ["data-profiling", "power-query-clean", "kpi-anomaly", "bi-dashboard", "adhoc-qa", "dynamic-analysis"],
                        "description": "Mövcud skill-lərdən biri.",
                    }
                },
                "required": ["skill_name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "profile_and_clean_data",
            "description": "CSV/XLSX dataset-i profilləşdir; bütün sətirləri saxlayaraq formatları standartlaşdır və Audit Log yarat.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "İlkin .csv və ya .xlsx faylının yolu."},
                    "mode": {"type": "string", "enum": ["profile", "clean"], "description": "Əvvəl profile, sonra clean."},
                },
                "required": ["file_path", "mode"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_kpis_and_anomalies",
            "description": "Aşkarlanan bütün rəqəm sütunlarının KPI-larını hesabla və statistik kənar göstəriciləri tap.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Standartlaşdırılmış CSV yolu; boş saxlanarsa outputs/cleaned_data.csv istifadə olunur.",
                    }
                },
                "required": [],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_bi_outputs",
            "description": "Schema-ya uyğun Plotly qrafikləri, dashboard.html və Azərbaycan dilində icraçı hesabatı yarat.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Standartlaşdırılmış CSV faylının yolu."},
                    "executive_summary": {
                        "type": "string",
                        "description": "Azərbaycan dilində qısa Markdown başlığı və rəqəmləri qalın göstərən 3 qısa biznes bəndi; filler, emoji və texniki jarqon qadağandır.",
                    },
                },
                "required": ["file_path", "executive_summary"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_dataframe",
            "description": "Təmizlənmiş dataset üzərində təhlükəsiz, strukturlaşdırılmış sual-cavab sorğusu icra et; dəqiq uyğun sətir sayını və nəticələri qaytar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Sorğu ediləcək .csv və ya .xlsx faylının yolu."},
                    "filter_expr": {
                        "type": "string",
                        "description": "Sütun adı və dəyər ilə filtr, məsələn: Category == 'Electronics' AND Revenue > 1000. Dəstəklənən operatorlar: ==, !=, >, >=, <, <=, contains, in.",
                    },
                    "group_by": {"type": "string", "description": "Qruplaşdırılacaq sütun adları, vergüllə ayrılır."},
                    "metric_col": {"type": "string", "description": "Ölçü sütununun adı; boş saxlanarsa əsas rəqəm sütunu avtomatik seçilir."},
                    "agg_func": {
                        "type": "string",
                        "description": "Aggregasiya: sum, mean, count, min, max, median, nunique və ya size.",
                    },
                    "sort_desc": {"type": "boolean", "description": "Nəticələri azalan sırayla göstər."},
                    "limit": {"type": "integer", "description": "Göstəriləcək maksimum nəticə sayı; 100 ilə məhdudlaşır."},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python_analysis",
            "description": "Xüsusi istifadəçi tələbləri üçün məhdud Python/Pandas/Plotly kodu icra et; valyuta çevrilməsi, custom KPI və qrafik yarat. İcra 15 saniyəlik qəti timeout ilə qorunur.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Analiz ediləcək .csv və ya .xlsx faylının yolu."},
                    "python_code": {
                        "type": "string",
                        "description": "Məhdud sandbox-da icra olunacaq Python kodu. df, pd, np, px, go mövcuddur; result_summary, result_df və result_fig təyin edilə bilər.",
                    },
                    "persist_dataframe": {
                        "type": "boolean",
                        "description": "Hesablanmış yeni sütunları və ya dəyişdirilmiş df-i növbəti addımlar üçün outputs/analysis_state.csv faylına yaz. Çoxaddımlı hesablamalarda true istifadə et.",
                    },
                },
                "required": ["file_path", "python_code"],
            },
        },
    },
]

TOOL_FUNCTIONS = {
    "load_skill": load_skill,
    "profile_and_clean_data": profile_and_clean_data,
    "analyze_kpis_and_anomalies": analyze_kpis_and_anomalies,
    "generate_bi_outputs": generate_bi_outputs,
    "query_dataframe": query_dataframe,
    "run_python_analysis": run_python_analysis,
}
