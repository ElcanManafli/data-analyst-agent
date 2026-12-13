from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Iterator, MutableSequence

import pandas as pd

from trace_logger import trace_excel_live

_NO_EXCEL_ERROR = "Açıq Excel faylı tapılmadı. Zəhmət olmasa Microsoft Excel-də faylı açıb yenidən yoxlayın."


@contextmanager
def _com_context() -> Iterator[bool]:
    pythoncom = None
    try:
        import pythoncom
    except Exception:
        pythoncom = None
    initialized = False
    if pythoncom is not None:
        try:
            pythoncom.CoInitialize()
            initialized = True
        except Exception:
            initialized = False
    try:
        yield initialized
    finally:
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _active_book_sheet():
    import xlwings as xw

    book = xw.books.active
    if book is None:
        raise RuntimeError(_NO_EXCEL_ERROR)
    sheet = book.sheets.active
    if sheet is None:
        raise RuntimeError(_NO_EXCEL_ERROR)
    return book, sheet


def _connection_info(book, sheet, used=None) -> dict:
    rows = 0
    cols = 0
    if used is not None:
        try:
            rows = int(used.rows.count)
        except Exception:
            rows = 0
        try:
            cols = int(used.columns.count)
        except Exception:
            cols = 0
    return {
        "connected": True,
        "workbook_name": str(getattr(book, "name", "") or ""),
        "sheet_name": str(getattr(sheet, "name", "") or ""),
        "full_path": str(getattr(book, "fullname", "") or ""),
        "rows": rows,
        "cols": cols,
    }


def _sheet_has_data(sheet) -> bool:
    try:
        raw = sheet.used_range.value
    except Exception:
        return False
    if raw is None:
        return False
    if isinstance(raw, (list, tuple)):
        for row in raw:
            values = row if isinstance(row, (list, tuple)) else (row,)
            if any(value not in (None, "") for value in values):
                return True
        return False
    return str(raw).strip() != ""


def _trace_action(trace_list, action, status, details, started) -> None:
    duration_ms = (time.perf_counter() - started) * 1000.0
    trace_excel_live(trace_list if trace_list is not None else [], action, status, details, duration_ms)


def _error_text(exc: Exception) -> str:
    if isinstance(exc, ValueError):
        return str(exc) or _NO_EXCEL_ERROR
    message = str(exc).lower()
    lowered_type = type(exc).__name__.lower()
    if "xlwings" in lowered_type or any(
        token in message for token in ("active app", "excel", "com", "dispatch", "book", "workbook")
    ):
        return _NO_EXCEL_ERROR
    return f"Canlı Excel əməliyyatı uğursuz oldu: {type(exc).__name__}: {exc}"


def check_live_excel(trace_list: MutableSequence[dict] | None = None) -> dict:
    started = time.perf_counter()
    try:
        with _com_context():
            book, sheet = _active_book_sheet()
            used = sheet.used_range
            result = _connection_info(book, sheet, used)
        _trace_action(
            trace_list,
            "check_live_excel",
            "SUCCESS",
            f"Aktiv workbook: {result['workbook_name']} / {result['sheet_name']}",
            started,
        )
        return result
    except Exception as exc:
        result = {"connected": False, "error": _NO_EXCEL_ERROR}
        _trace_action(trace_list, "check_live_excel", "SKIPPED", _error_text(exc), started)
        return result


def _read_all_active_excel_sheets(trace_list, action):
    started = time.perf_counter()
    try:
        with _com_context():
            book, active_sheet = _active_book_sheet()
            all_sheets: dict[str, pd.DataFrame] = {}
            for sheet in book.sheets:
                if not _sheet_has_data(sheet):
                    continue
                used = sheet.used_range
                frame = used.options(pd.DataFrame, header=1, index=False).value
                if frame is None:
                    frame = pd.DataFrame()
                elif not isinstance(frame, pd.DataFrame):
                    frame = pd.DataFrame(frame)
                if frame.empty:
                    continue
                all_sheets[str(sheet.name)] = frame
            if not all_sheets:
                raise ValueError("Aktiv Excel kitabında oxuna bilən vərəq yoxdur.")
            active_name = str(active_sheet.name)
            primary_name = active_name if active_name in all_sheets else next(iter(all_sheets))
            primary_sheet = book.sheets[primary_name]
            primary_df = all_sheets[primary_name]
            info = _connection_info(book, primary_sheet, primary_sheet.used_range)
            info["rows"] = int(len(primary_df.index))
            info["cols"] = int(len(primary_df.columns))
            info["sheet_names"] = list(all_sheets.keys())
            info["sheet_count"] = len(all_sheets)
            info["primary_sheet"] = primary_name
        _trace_action(
            trace_list,
            action,
            "SUCCESS",
            f"Oxundu: {info['workbook_name']} · {info['sheet_count']} vərəq",
            started,
        )
        return primary_df, all_sheets, info
    except Exception as exc:
        info = {
            "connected": False,
            "error": _error_text(exc),
            "sheet_names": [],
            "sheet_count": 0,
        }
        _trace_action(trace_list, action, "SKIPPED", _error_text(exc), started)
        return None, {}, info


def read_all_active_excel_sheets(
    trace_list: MutableSequence[dict] | None = None,
) -> tuple[pd.DataFrame | None, dict[str, pd.DataFrame], dict]:
    return _read_all_active_excel_sheets(trace_list, "read_all_live_sheets")


def read_active_excel_sheet(
    trace_list: MutableSequence[dict] | None = None,
) -> tuple[pd.DataFrame | None, dict]:
    frame, _, info = _read_all_active_excel_sheets(trace_list, "read_live_sheet")
    return frame, info


def update_active_excel_sheet_inplace(
    df: pd.DataFrame,
    target_sheet_name: str | None = None,
    trace_list: MutableSequence[dict] | None = None,
) -> dict:
    started = time.perf_counter()
    try:
        if not isinstance(df, pd.DataFrame) or df.empty:
            raise ValueError("Yazılacaq təmiz data mövcud deyil.")
        target_name = str(target_sheet_name or "").strip()
        with _com_context():
            book, active_sheet = _active_book_sheet()
            sheet = book.sheets[target_name] if target_name else active_sheet
            sheet.used_range.clear_contents()
            sheet.range("A1").options(index=False).value = df
            sheet.autofit()
            result = {
                "status": "success",
                "mode": "inplace",
                "workbook_name": str(getattr(book, "name", "") or ""),
                "sheet_name": str(getattr(sheet, "name", "") or ""),
                "full_path": str(getattr(book, "fullname", "") or ""),
                "rows": int(len(df.index)),
                "cols": int(len(df.columns)),
            }
        _trace_action(
            trace_list,
            "update_live_sheet_inplace",
            "SUCCESS",
            f"Birbaşa yeniləndi: {result['sheet_name']} · {result['rows']} sətir",
            started,
        )
        return result
    except Exception as exc:
        result = {"status": "error", "mode": "inplace", "error": _error_text(exc)}
        _trace_action(trace_list, "update_live_sheet_inplace", "ERROR", _error_text(exc), started)
        return result


def write_df_to_new_live_sheet(
    df: pd.DataFrame,
    target_sheet_name: str = "AI_Cleaned_Data",
    trace_list: MutableSequence[dict] | None = None,
) -> dict:
    started = time.perf_counter()
    try:
        if not isinstance(df, pd.DataFrame) or df.empty:
            raise ValueError("Yazılacaq təmiz data mövcud deyil.")
        sheet_name = str(target_sheet_name or "AI_Cleaned_Data").strip() or "AI_Cleaned_Data"
        with _com_context():
            book, _ = _active_book_sheet()
            existing_names = {str(sheet.name) for sheet in book.sheets}
            if sheet_name in existing_names:
                sheet = book.sheets[sheet_name]
                sheet.clear()
            else:
                sheet = book.sheets.add(sheet_name)
            sheet.range("A1").options(pd.DataFrame, header=True, index=False).value = df
            sheet.autofit()
            sheet.activate()
            result = {
                "status": "success",
                "workbook_name": str(getattr(book, "name", "") or ""),
                "sheet_name": str(getattr(sheet, "name", "") or ""),
                "full_path": str(getattr(book, "fullname", "") or ""),
                "rows": int(len(df.index)),
                "cols": int(len(df.columns)),
            }
        _trace_action(
            trace_list,
            "write_live_sheet",
            "SUCCESS",
            f"Yazıldı: {result['sheet_name']} · {result['rows']} sətir",
            started,
        )
        return result
    except Exception as exc:
        result = {"status": "error", "error": _error_text(exc)}
        _trace_action(trace_list, "write_live_sheet", "ERROR", _error_text(exc), started)
        return result
