from __future__ import annotations

import os
import time
from pathlib import Path
from typing import MutableSequence

import pandas as pd

from trace_logger import trace_google_sheets

_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
_BAD_URL_ERROR = "Google Sheets linki düzgün deyil. https://docs.google.com/spreadsheets/d/... formatında link daxil edin."
_NO_CREDENTIALS_ERROR = "Service Account JSON faylı tapılmadı. Zəhmət olmasa etibarlı JSON yolu daxil edin."
_NO_LIBRARY_ERROR = "Google Sheets kitabxanası quraşdırılmayıb. gspread və google-auth paketlərini quraşdırın."
_GENERIC_ERROR = "Google Sheets əməliyyatı uğursuz oldu. Link və ya Service Account təfərrüatlarını yoxlayın."


def _clean_sheet_url(sheet_url: str) -> tuple[str | None, str | None]:
    value = str(sheet_url or "").strip()
    if not value.startswith("https://docs.google.com/") or "/spreadsheets/d/" not in value:
        return None, _BAD_URL_ERROR
    return value, None


def _clean_credentials_path(credentials_path: str) -> tuple[str | None, str | None]:
    value = str(credentials_path or "").strip()
    if not value:
        value = str(os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "") or "").strip()
    if not value:
        return None, _NO_CREDENTIALS_ERROR
    path = Path(value).expanduser()
    if not path.is_file():
        return None, _NO_CREDENTIALS_ERROR
    return str(path), None


def _connect(sheet_url: str, credentials_path: str):
    url, url_error = _clean_sheet_url(sheet_url)
    if url_error or url is None:
        raise ValueError(url_error or _BAD_URL_ERROR)
    credentials_file, credentials_error = _clean_credentials_path(credentials_path)
    if credentials_error or credentials_file is None:
        raise ValueError(credentials_error or _NO_CREDENTIALS_ERROR)
    try:
        import gspread
        from google.oauth2.service_account import Credentials
    except Exception as exc:
        raise ImportError(_NO_LIBRARY_ERROR) from exc
    try:
        Credentials.from_service_account_file(credentials_file, scopes=_SCOPES)
    except Exception as exc:
        raise ValueError(f"Service Account JSON oxunmadı: {type(exc).__name__}: {exc}") from exc
    try:
        client = gspread.service_account(filename=credentials_file, scopes=_SCOPES)
    except TypeError:
        client = gspread.service_account(filename=credentials_file)
    spreadsheet = client.open_by_url(url)
    return spreadsheet, url, credentials_file


def _cell_value(value) -> str:
    try:
        if bool(pd.isna(value)):
            return ""
    except (TypeError, ValueError):
        pass
    if hasattr(value, "isoformat"):
        try:
            return str(value.isoformat())
        except Exception:
            pass
    return str(value)


def _trace_action(trace_list, action, status, details, started) -> None:
    duration_ms = (time.perf_counter() - started) * 1000.0
    trace_google_sheets(trace_list if trace_list is not None else [], action, status, details, duration_ms)


def _error_text(exc: Exception) -> str:
    if isinstance(exc, ValueError):
        return str(exc) or _GENERIC_ERROR
    if isinstance(exc, ImportError):
        return _NO_LIBRARY_ERROR
    message = str(exc).lower()
    if any(
        token in message
        for token in ("permission", "credential", "service account", "not found", "404", "401", "403")
    ):
        return _GENERIC_ERROR
    return f"Google Sheets əməliyyatı uğursuz oldu: {type(exc).__name__}: {exc}"


def read_google_sheet(
    sheet_url: str,
    credentials_path: str,
    worksheet_name: str | None = None,
    trace_list: MutableSequence[dict] | None = None,
) -> tuple[pd.DataFrame | None, dict]:
    started = time.perf_counter()
    try:
        spreadsheet, _, _ = _connect(sheet_url, credentials_path)
        requested_name = str(worksheet_name or "").strip()
        worksheet = spreadsheet.worksheet(requested_name) if requested_name else spreadsheet.sheet1
        records = worksheet.get_all_records() or []
        frame = pd.DataFrame(records)
        info = {
            "connected": True,
            "title": str(getattr(spreadsheet, "title", "") or ""),
            "worksheet": str(getattr(worksheet, "title", "") or ""),
            "rows": int(len(frame.index)),
            "cols": int(len(frame.columns)),
        }
        _trace_action(
            trace_list,
            "read_google_sheet",
            "SUCCESS",
            f"Oxundu: {info['title']} / {info['worksheet']} · {info['rows']} sətir",
            started,
        )
        return frame, info
    except Exception as exc:
        info = {"connected": False, "error": _error_text(exc)}
        _trace_action(trace_list, "read_google_sheet", "SKIPPED", _error_text(exc), started)
        return None, info


def write_df_to_google_sheet(
    df: pd.DataFrame,
    sheet_url: str,
    credentials_path: str,
    target_worksheet: str = "AI_Cleaned_Data",
    trace_list: MutableSequence[dict] | None = None,
) -> dict:
    started = time.perf_counter()
    try:
        if not isinstance(df, pd.DataFrame) or df.empty:
            raise ValueError("Yazılacaq təmiz data mövcud deyil.")
        worksheet_name = str(target_worksheet or "AI_Cleaned_Data").strip() or "AI_Cleaned_Data"
        spreadsheet, _, _ = _connect(sheet_url, credentials_path)
        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
        except Exception:
            worksheet = spreadsheet.add_worksheet(
                title=worksheet_name,
                rows=max(int(len(df.index)) + 1, 2),
                cols=max(int(len(df.columns)), 1),
            )
        else:
            worksheet.clear()
        values = [[_cell_value(value) for value in row] for row in df.itertuples(index=False, name=None)]
        values.insert(0, [_cell_value(column) for column in df.columns])
        worksheet.update(values=values, range_name="A1")
        result = {
            "status": "success",
            "title": str(getattr(spreadsheet, "title", "") or ""),
            "worksheet": str(getattr(worksheet, "title", "") or ""),
            "rows": int(len(df.index)),
            "cols": int(len(df.columns)),
        }
        _trace_action(
            trace_list,
            "write_google_sheet",
            "SUCCESS",
            f"Yazıldı: {result['worksheet']} · {result['rows']} sətir",
            started,
        )
        return result
    except Exception as exc:
        result = {"status": "error", "error": _error_text(exc)}
        _trace_action(trace_list, "write_google_sheet", "ERROR", _error_text(exc), started)
        return result
