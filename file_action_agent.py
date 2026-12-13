from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from trace_logger import append_trace


ALLOWED_EXTENSIONS = {".xlsx", ".xls", ".csv"}
ALLOWED_OPERATIONS = {
    "replace_values",
    "cast_type",
    "add_calculated_column",
    "convert_format",
    "trim_whitespace",
}
ALLOWED_TARGET_TYPES = {"float", "int", "string", "datetime"}


@dataclass
class ProposedActionPlan:
    plan_id: str
    source_path: str
    operations: list[dict]
    create_backup: bool
    human_summary: list[str]
    risk_level: str
    output_path: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _trace(trace_list, action, status, details, duration_ms=0.0, agent="File_Action_Agent"):
    if trace_list is not None:
        append_trace(
            trace_list,
            agent=agent,
            action=action,
            transport="Python_Sandbox",
            status=status,
            duration_ms=duration_ms,
            details=details,
        )


def validate_local_path(file_path: str) -> Path:
    raw_path = str(file_path or "").strip()
    if not raw_path:
        raise ValueError("Fayl yolunu daxil edin.")
    try:
        path = Path(raw_path).expanduser().resolve(strict=True)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Fayl tapılmadı: {raw_path}. Yolu yoxlayın.") from exc
    except PermissionError as exc:
        raise PermissionError(
            f"Fayla giriş mümkün olmadı: {raw_path}. Fayl Excel-də açıqdırsa bağlayıb yenidən cəhd edin."
        ) from exc
    if not path.is_file():
        raise ValueError("Göstərilən yol adi fayl deyil. Faylın tam yolunu daxil edin.")
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError("Yalnız .xlsx, .xls və .csv faylları dəstəklənir.")
    return path


def _read_dataframe(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path, sep=None, engine="python", encoding="utf-8-sig")
    return pd.read_excel(path, sheet_name=0)


def _excel_sheet_names(path: Path) -> list[str]:
    if path.suffix.lower() not in (".xlsx", ".xls"):
        return []
    with pd.ExcelFile(path) as workbook:
        return list(workbook.sheet_names)


def _detect_anomalies(frame: pd.DataFrame) -> list[dict]:
    anomalies = []
    for column in frame.columns:
        series = frame[column]
        if pd.api.types.is_object_dtype(series.dtype) or pd.api.types.is_string_dtype(series.dtype):
            values = series.dropna().astype(str)
            if values.empty:
                continue
            trimmed = values.str.strip()
            whitespace_count = int((values != trimmed).sum())
            if whitespace_count:
                anomalies.append({
                    "type": "whitespace",
                    "column": str(column),
                    "count": whitespace_count,
                    "examples": values[values != trimmed].head(3).tolist(),
                })

            upper_values = trimmed.str.upper()
            currency_terms = {"EURO", "EUR", "USD", "AZN", "GBP"}
            found_currencies = sorted(set(upper_values) & currency_terms)
            if "EURO" in found_currencies and "EUR" in found_currencies:
                anomalies.append({
                    "type": "currency_inconsistency",
                    "column": str(column),
                    "count": int(upper_values.isin(["EURO", "EUR"]).sum()),
                    "values": found_currencies,
                    "examples": values[upper_values == "EURO"].head(3).tolist(),
                })
            elif "EURO" in found_currencies:
                anomalies.append({
                    "type": "currency_inconsistency",
                    "column": str(column),
                    "count": int((upper_values == "EURO").sum()),
                    "values": found_currencies,
                    "examples": values[upper_values == "EURO"].head(3).tolist(),
                })

            converted = pd.to_numeric(values, errors="coerce")
            convertible_count = int(converted.notna().sum())
            if 0 < convertible_count < len(values):
                anomalies.append({
                    "type": "mixed_numeric_text",
                    "column": str(column),
                    "count": convertible_count,
                    "examples": values.head(5).tolist(),
                })
    return anomalies


def inspect_local_file(file_path: str, trace_list: list) -> dict:
    started = datetime.now()
    try:
        path = validate_local_path(file_path)
        frame = _read_dataframe(path)
        result = {
            "status": "success",
            "file_name": path.name,
            "source_path": str(path),
            "extension": path.suffix.lower(),
            "size_kb": round(path.stat().st_size / 1024, 1),
            "sheet_names": _excel_sheet_names(path),
            "row_count": int(len(frame)),
            "column_count": int(len(frame.columns)),
            "column_names": [str(column) for column in frame.columns],
            "dtypes": {str(column): str(dtype) for column, dtype in frame.dtypes.items()},
            "missing_values": {str(column): int(count) for column, count in frame.isna().sum().items()},
            "sample_anomalies": _detect_anomalies(frame),
            "preview": frame.head(8).to_dict(orient="records"),
        }
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(
            trace_list,
            "inspect_local_file",
            "SUCCESS",
            f"{path.name}: {len(frame)} sətir, {len(frame.columns)} sütun, {path.suffix.lower()}",
            duration,
        )
        return result
    except PermissionError as exc:
        message = "Fayl Excel-də açıqdırsa, bağlayıb yenidən cəhd edin."
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(trace_list, "inspect_local_file", "ERROR", message, duration)
        return {"status": "error", "error": message, "details": str(exc)}
    except (OSError, ValueError, ImportError, pd.errors.ParserError) as exc:
        message = str(exc)
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(trace_list, "inspect_local_file", "ERROR", message, duration)
        return {"status": "error", "error": message}


def looks_like_file_action_request(instruction: str) -> bool:
    text = str(instruction or "").lower()
    action_terms = (
        "çevir", "dəyiş", "əvəz", "təmizlə",
        "trim", "boşluq", "tipini", "rəqəm et", "format", "sütun əlavə",
        "avtomatik təmizləmə", "faylı redaktə",
    )
    if any(term in text for term in action_terms):
        return True
    has_format = any(extension in text for extension in (".csv", ".xlsx", ".xls", " csv", " xlsx", " xls"))
    has_action = any(term in text for term in ("save", "export", "convert", "çevir", "yarat", "format"))
    return (has_format and has_action) or (
        "euro" in text and "eur" in text and any(term in text for term in (" et", "dəyiş", "deyis"))
    )


def _columns_from_profile(file_profile: dict) -> list[str]:
    columns = file_profile.get("column_names", []) if isinstance(file_profile, dict) else []
    return [str(column) for column in columns]


def _find_column(instruction: str, columns: list[str]) -> str | None:
    lowered = instruction.casefold()
    candidates = sorted(columns, key=len, reverse=True)
    for column in candidates:
        if column.casefold() in lowered:
            return column
    match = re.search(r"['\"]([^'\"]+)['\"]\s*(?:sütun|column)?", instruction, re.IGNORECASE)
    if match:
        value = match.group(1).strip()
        return next((column for column in columns if column.casefold() == value.casefold()), None)
    return None


def _deterministic_operations(instruction: str, file_profile: dict) -> list[dict]:
    text = str(instruction or "")
    lowered = text.casefold()
    columns = _columns_from_profile(file_profile)
    operations = []

    quick_clean = "avtomatik təmizləmə" in lowered or "avtomatik temizleme" in lowered
    anomalies = file_profile.get("sample_anomalies", []) if isinstance(file_profile, dict) else []

    replace_match = (
        "euro" in lowered and "eur" in lowered and
        any(term in lowered for term in ("et", "dəyiş", "deyis", "replace", "->", "→"))
    )
    if replace_match:
        currency_column = next(
            (column for column in columns if any(token in column.casefold() for token in ("currency", "valyuta"))),
            None,
        )
        if currency_column is None:
            currency_column = next(
                (
                    str(item.get("column"))
                    for item in anomalies
                    if item.get("type") == "currency_inconsistency" and item.get("column") in columns
                ),
                None,
            )
        if currency_column:
            operations.append({
                "type": "replace_values",
                "column": currency_column,
                "old_value": "EURO",
                "new_value": "EUR",
            })

    cast_column = _find_column(text, columns)
    cast_requested = any(term in lowered for term in ("tipini", "tipə", "tipi", "rəqəm et", "numeric", "float", "integer", "tam ədəd"))
    if cast_column and cast_requested:
        if any(term in lowered for term in ("tam ədəd", "integer", "int tip")):
            target_type = "int"
        elif any(term in lowered for term in ("tarix", "datetime", "date tip")):
            target_type = "datetime"
        elif any(term in lowered for term in ("mətn", "string", "text")):
            target_type = "string"
        else:
            target_type = "float"
        operations.append({"type": "cast_type", "column": cast_column, "target_type": target_type})

    if quick_clean:
        already_handled = {operation.get("column") for operation in operations}
        for anomaly in anomalies:
            column = anomaly.get("column")
            if column not in columns:
                continue
            if anomaly.get("type") == "whitespace" and column not in already_handled:
                operations.append({"type": "trim_whitespace", "columns": [column]})
            elif anomaly.get("type") == "currency_inconsistency" and column not in already_handled:
                examples = [str(value).upper() for value in anomaly.get("examples", [])]
                if "EURO" in examples:
                    operations.append({
                        "type": "replace_values",
                        "column": column,
                        "old_value": "EURO",
                        "new_value": "EUR",
                    })
            elif anomaly.get("type") == "mixed_numeric_text" and column not in already_handled:
                operations.append({"type": "cast_type", "column": column, "target_type": "float"})

    if any(term in lowered for term in ("csv", ".csv")) and any(
        term in lowered for term in ("çevir", "csv-y", "format", "convert", "export", "csv-ə", ".csv")
    ):
        output_path = _new_conversion_path(file_profile["source_path"], "csv")
        delimiter = ";" if "nöqtəli vergül" in lowered or "semicolon" in lowered else ","
        operations.append({
            "type": "convert_format",
            "target_format": "csv",
            "delimiter": delimiter,
            "output_path": str(output_path),
        })
    elif any(term in lowered for term in ("xlsx", ".xlsx")) and any(
        term in lowered for term in ("çevir", "format", "convert", "export", ".xlsx")
    ):
        output_path = _new_conversion_path(file_profile["source_path"], "xlsx")
        operations.append({
            "type": "convert_format",
            "target_format": "xlsx",
            "delimiter": ",",
            "output_path": str(output_path),
        })
    return operations


def _new_conversion_path(source_path: str, target_format: str) -> Path:
    source = Path(source_path)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return source.with_name(f"{source.stem}_converted_{stamp}.{target_format}")


def _normalize_operations(operations: Any, source_path: Path, columns: list[str]) -> list[dict]:
    if not isinstance(operations, list) or not operations:
        raise ValueError("Təlimatdan dəstəklənən fayl əməliyyatı müəyyən edilmədi.")
    normalized = []
    conversion_count = 0
    for raw in operations:
        if not isinstance(raw, dict):
            raise ValueError("Hər əməliyyat obyekt formatında olmalıdır.")
        operation = dict(raw)
        kind = operation.get("type") or operation.get("operation")
        if kind not in ALLOWED_OPERATIONS:
            raise ValueError(f"Dəstəklənməyən əməliyyat: {kind}")
        operation["type"] = kind
        if kind in ("replace_values", "cast_type"):
            column = str(operation.get("column", ""))
            if column not in columns:
                raise ValueError(f"'{column}' sütunu faylda tapılmadı.")
            if kind == "cast_type":
                target_type = str(operation.get("target_type", "")).lower()
                if target_type not in ALLOWED_TARGET_TYPES:
                    raise ValueError(f"Dəstəklənməyən sütun tipi: {target_type}")
                operation["target_type"] = target_type
            elif "old_value" not in operation or "new_value" not in operation:
                raise ValueError("Dəyər əvəzləməsi üçün old_value və new_value tələb olunur.")
        elif kind == "trim_whitespace":
            selected = operation.get("columns")
            if not isinstance(selected, list) or not selected:
                raise ValueError("Boşluqları təmizləmək üçün sütun siyahısı tələb olunur.")
            missing = [str(column) for column in selected if str(column) not in columns]
            if missing:
                raise ValueError(f"Sütun tapılmadı: {', '.join(missing)}")
            operation["columns"] = [str(column) for column in selected]
        elif kind == "add_calculated_column":
            formula_type = str(operation.get("formula_type", ""))
            if formula_type not in {"multiply", "currency_to_azn", "sum_columns"}:
                raise ValueError(f"Dəstəklənməyən formula tipi: {formula_type}")
            operation["formula_type"] = formula_type
            operation["params"] = operation.get("params") or {}
            name = str(operation.get("column_name", "")).strip()
            if not name:
                raise ValueError("Yeni hesablanmış sütun üçün column_name tələb olunur.")
            operation["column_name"] = name
        elif kind == "convert_format":
            conversion_count += 1
            target = str(operation.get("target_format", "")).lower()
            if target not in {"csv", "xlsx"}:
                raise ValueError(f"Dəstəklənməyən çıxış formatı: {target}")
            output_path = Path(str(operation.get("output_path", ""))).expanduser().resolve()
            if output_path == source_path or output_path.parent != source_path.parent:
                raise ValueError("Çevrilmiş fayl eyni qovluqda ayrıca fayl olmalıdır.")
            if output_path.suffix.lower() != f".{target}":
                raise ValueError("Çıxış faylının uzantısı seçilmiş formata uyğun deyil.")
            if output_path.exists():
                raise FileExistsError(f"Çıxış faylı artıq mövcuddur: {output_path}")
            operation.update({
                "target_format": target,
                "delimiter": str(operation.get("delimiter", ",")),
                "output_path": str(output_path),
            })
        normalized.append(operation)
    if conversion_count > 1:
        raise ValueError("Bir planda yalnız bir format çevirmə əməliyyatı ola bilər.")
    return normalized


def _plan_summary(operations: list[dict], source_path: Path, inplace: bool) -> list[str]:
    summary = []
    if inplace:
        backup_name = f"{source_path.stem}_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}{source_path.suffix}"
        summary.append(f"Orijinal faylın ehtiyat nüsxəsi yaradılacaq: {backup_name}")
    for operation in operations:
        kind = operation["type"]
        if kind == "replace_values":
            summary.append(
                f"'{operation['column']}' sütununda '{operation['old_value']}' dəyərləri "
                f"'{operation['new_value']}' olaraq dəyişdiriləcək"
            )
        elif kind == "cast_type":
            display = {"float": "Decimal (float)", "int": "tam ədəd", "string": "mətn", "datetime": "tarix/vaxt"}
            summary.append(f"'{operation['column']}' sütununun tipi {display[operation['target_type']]} ediləcək")
        elif kind == "trim_whitespace":
            summary.append(f"Bu sütunlardakı kənar boşluqlar silinəcək: {', '.join(operation['columns'])}")
        elif kind == "add_calculated_column":
            summary.append(
                f"'{operation['column_name']}' hesablanmış sütunu əlavə ediləcək "
                f"({operation['formula_type']})"
            )
        elif kind == "convert_format":
            summary.append(f"Nəticə {operation['output_path']} yolunda .{operation['target_format']} formatında yaradılacaq")
    if not inplace:
        summary.append("Mənbə fayl dəyişdirilməyəcək.")
    return summary


def _parse_llm_operations(llm_callable, instruction, profile):
    if llm_callable is None:
        return None
    response = llm_callable(instruction, profile)
    if isinstance(response, str):
        response = json.loads(response)
    if not isinstance(response, dict):
        raise ValueError("LLM cavabı JSON obyekt formatında deyil.")
    return response.get("operations")


def propose_file_action_plan(
    file_path: str,
    user_instruction: str,
    file_profile: dict,
    llm_callable=None,
    trace_list: list | None = None,
) -> dict:
    started = datetime.now()
    try:
        source_path = validate_local_path(file_path)
        profile = file_profile if isinstance(file_profile, dict) else {}
        columns = _columns_from_profile(profile)
        if not columns:
            inspection = inspect_local_file(str(source_path), trace_list or [])
            if inspection.get("status") != "success":
                raise ValueError(inspection.get("error", "Faylı oxumaq mümkün olmadı."))
            profile = inspection
            columns = _columns_from_profile(profile)

        llm_error = None
        operations = None
        if llm_callable is not None:
            try:
                operations = _parse_llm_operations(llm_callable, user_instruction, profile)
            except Exception as exc:
                llm_error = f"LLM planı alınmadı; qayda əsaslı plan istifadə olunur: {type(exc).__name__}"
        if not operations:
            operations = _deterministic_operations(user_instruction, profile)

        operations = _normalize_operations(operations, source_path, columns)
        conversion = next((item for item in operations if item["type"] == "convert_format"), None)
        inplace = conversion is None
        summary = _plan_summary(operations, source_path, inplace)
        if llm_error:
            summary.insert(0, llm_error)
        plan = ProposedActionPlan(
            plan_id=uuid.uuid4().hex[:10],
            source_path=str(source_path),
            operations=operations,
            create_backup=True,
            human_summary=summary,
            risk_level="MEDIUM" if inplace else "LOW",
            output_path=conversion["output_path"] if conversion else str(source_path),
        ).to_dict()
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(
            trace_list,
            "propose_action_plan",
            "AWAITING_APPROVAL",
            f"Plan {plan['plan_id']}: {len(operations)} əməliyyat; təsdiq gözlənilir",
            duration,
        )
        _trace(
            trace_list,
            "awaiting_approval",
            "AWAITING_APPROVAL",
            "Fayl əməliyyatı istifadəçi təsdiqini gözləyir",
        )
        return {"status": "success", **plan}
    except Exception as exc:
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(trace_list, "propose_action_plan", "ERROR", str(exc), duration)
        return {"status": "error", "error": str(exc)}


def _apply_operation(frame: pd.DataFrame, operation: dict) -> tuple[pd.DataFrame, int, str]:
    kind = operation["type"]
    if kind == "replace_values":
        column = operation["column"]
        mask = frame[column].eq(operation["old_value"])
        count = int(mask.sum())
        frame.loc[mask, column] = operation["new_value"]
        return frame, count, f"{column}: {operation['old_value']} -> {operation['new_value']} ({count} sətir)"
    if kind == "cast_type":
        column = operation["column"]
        source = frame[column]
        count = int(source.notna().sum())
        target_type = operation["target_type"]
        if target_type in ("float", "int"):
            converted = pd.to_numeric(source, errors="raise")
            if target_type == "int":
                non_null = converted.dropna()
                if not bool((non_null % 1 == 0).all()):
                    raise ValueError(f"'{column}' sütununda kəsrli dəyər var; tam ədədə çevirmək mümkün deyil.")
                converted = converted.astype("Int64")
            else:
                converted = converted.astype("float64")
        elif target_type == "datetime":
            converted = pd.to_datetime(source, errors="raise")
        else:
            converted = source.astype("string")
        frame[column] = converted
        return frame, count, f"{column}: {target_type} tipi ({count} sətir)"
    if kind == "trim_whitespace":
        affected = set()
        for column in operation["columns"]:
            series = frame[column]
            string_mask = series.map(lambda value: isinstance(value, str))
            trimmed = series.where(~string_mask, series.astype("string").str.strip())
            changed = series.astype("string").fillna("\0") != trimmed.astype("string").fillna("\0")
            affected.update(frame.index[changed].tolist())
            frame[column] = trimmed
        return frame, len(affected), f"Boşluqlar silindi ({len(affected)} sətir)"
    if kind == "add_calculated_column":
        name = operation["column_name"]
        params = operation["params"]
        formula = operation["formula_type"]
        if formula == "multiply":
            source_column = params["source_column"]
            factor = float(params["factor"])
            result = pd.to_numeric(frame[source_column], errors="raise") * factor
        elif formula == "sum_columns":
            source_columns = params["source_columns"]
            result = frame[source_columns].apply(pd.to_numeric, errors="raise").sum(axis=1)
        else:
            value_column = params["value_column"]
            currency_column = params["currency_column"]
            rates = {str(key).upper(): float(value) for key, value in params["rates"].items()}
            currencies = frame[currency_column].astype("string").str.strip().str.upper()
            unknown = sorted(set(currencies.dropna()) - set(rates))
            if unknown:
                raise ValueError(f"Məzənnəsi olmayan valyutalar: {', '.join(unknown)}")
            result = pd.to_numeric(frame[value_column], errors="raise") * currencies.map(rates)
        frame[name] = result
        return frame, int(frame[name].notna().sum()), f"{name} hesablanmış sütunu əlavə edildi"
    if kind == "convert_format":
        return frame, 0, f"{operation['target_format']} çevrilməsi hazırlanır"
    raise ValueError(f"Dəstəklənməyən əməliyyat: {kind}")


def _create_backup(source_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = source_path.with_name(f"{source_path.stem}_backup_{stamp}{source_path.suffix}")
    counter = 1
    while backup.exists():
        backup = source_path.with_name(
            f"{source_path.stem}_backup_{stamp}_{counter}{source_path.suffix}"
        )
        counter += 1
    shutil.copy2(source_path, backup)
    return backup


def _save_in_place(frame: pd.DataFrame, source_path: Path):
    suffix = source_path.suffix.lower()
    if suffix == ".csv":
        frame.to_csv(source_path, index=False, encoding="utf-8-sig")
        return
    if suffix == ".xlsx":
        sheet_name = _excel_sheet_names(source_path)[0]
        with pd.ExcelWriter(
            source_path,
            engine="openpyxl",
            mode="a",
            if_sheet_exists="replace",
        ) as writer:
            frame.to_excel(writer, index=False, sheet_name=sheet_name)
        return
    raise ValueError(".xls faylı yerində redaktə edilə bilməz; əvvəlcə .xlsx və ya .csv formatına çevirin.")


def execute_approved_plan(plan: dict, trace_list: list) -> dict:
    started = datetime.now()
    backup_path = None
    output_path = None
    change_log = []
    try:
        if not isinstance(plan, dict) or plan.get("status") != "success":
            raise ValueError("Təsdiqlənmiş və etibarlı fəaliyyət planı tələb olunur.")
        source_path = validate_local_path(plan.get("source_path", ""))
        columns = plan.get("file_profile_columns")
        operations = _normalize_operations(
            plan.get("operations"),
            source_path,
            columns or _read_dataframe(source_path).columns.astype(str).tolist(),
        )
        conversion = next((item for item in operations if item["type"] == "convert_format"), None)
        inplace = conversion is None
        if inplace and plan.get("create_backup") is not True:
            raise ValueError("Yerində dəyişiklik üçün ehtiyat nüsxə məcburidir.")

        if inplace:
            backup_started = datetime.now()
            backup_path = _create_backup(source_path)
            backup_duration = (datetime.now() - backup_started).total_seconds() * 1000
            _trace(
                trace_list,
                "create_backup",
                "SUCCESS",
                f"Ehtiyat nüsxə yaradıldı: {backup_path}",
                backup_duration,
            )

        frame = _read_dataframe(source_path)
        affected_by_operation = []
        for operation in operations:
            frame, affected, description = _apply_operation(frame, operation)
            affected_by_operation.append({"operation": operation["type"], "affected_rows": affected})
            change_log.append(description)

        if conversion:
            output_path = Path(conversion["output_path"])
            if output_path.exists():
                raise FileExistsError(f"Çıxış faylı artıq mövcuddur: {output_path}")
            if conversion["target_format"] == "csv":
                frame.to_csv(
                    output_path,
                    index=False,
                    sep=conversion["delimiter"],
                    encoding="utf-8-sig",
                )
            else:
                frame.to_excel(output_path, index=False, engine="openpyxl")
            _trace(
                trace_list,
                "file_converted",
                "SUCCESS",
                f"{conversion['target_format']} faylı yaradıldı: {output_path}",
            )
        else:
            output_path = source_path
            try:
                _save_in_place(frame, source_path)
            except PermissionError as exc:
                raise PermissionError(
                    "Fayl Excel-də açıqdır, bağlayıb yenidən cəhd edin"
                ) from exc
            _trace(
                trace_list,
                "file_modified",
                "SUCCESS",
                f"Fayl yeniləndi: {output_path}; əməliyyatlar: {len(operations)}",
            )

        duration = (datetime.now() - started).total_seconds() * 1000
        details = {
            "affected_rows": affected_by_operation,
            "backup_path": str(backup_path) if backup_path else None,
            "output_path": str(output_path),
        }
        _trace(trace_list, "execute_file_plan", "SUCCESS", json.dumps(details, ensure_ascii=False), duration)
        return {
            "status": "success",
            "backup_path": str(backup_path) if backup_path else None,
            "output_path": str(output_path),
            "affected_rows": affected_by_operation,
            "change_log": change_log,
            "preview_df": frame.head(20).copy(),
        }
    except PermissionError as exc:
        message = "Fayl Excel-də açıqdır, bağlayıb yenidən cəhd edin"
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(trace_list, "execute_file_plan", "ERROR", message, duration)
        return {
            "status": "error",
            "error": message,
            "backup_path": str(backup_path) if backup_path else None,
            "output_path": str(output_path) if output_path else None,
            "change_log": change_log,
            "preview_df": None,
        }
    except Exception as exc:
        duration = (datetime.now() - started).total_seconds() * 1000
        _trace(trace_list, "execute_file_plan", "ERROR", str(exc), duration)
        return {
            "status": "error",
            "error": str(exc),
            "backup_path": str(backup_path) if backup_path else None,
            "output_path": str(output_path) if output_path else None,
            "change_log": change_log,
            "preview_df": None,
        }
