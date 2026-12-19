"""Provider-independent, read-only analytical and cleaning plans. No generated code or file paths."""
import hashlib
import json
import os
import re
from urllib.parse import urlsplit
from datetime import datetime, timezone
from typing import Literal

import openai
import httpx
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.tools import (
    MISSING_PLACEHOLDERS,
    _date_columns,
    _is_identifier_column,
    _normalize_date,
    _numeric_value,
    _read_dataframe,
    _strip_text,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


FILTER_OPERATORS = (
    "eq", "ne", "gt", "lt", "ge", "le",
    "contains", "not_contains", "in", "not_in",
    "starts_with", "ends_with", "between",
    "is_missing", "not_missing",
)

ACTION_ALIASES = {
    "filter": "filter_rows", "where": "filter_rows", "query": "filter_rows",
    "query_rows": "filter_rows", "select": "filter_rows", "select_rows": "filter_rows",
    "count": "count_rows",
    "aggregate": "group_aggregate", "aggregate_by": "group_aggregate",
    "group": "group_aggregate", "group_by": "group_aggregate", "groupby": "group_aggregate",
    "sort": "sort_top_n", "sort_by": "sort_top_n", "sort_rows": "sort_top_n",
    "top": "sort_top_n", "top_n": "sort_top_n",
    "schema": "describe_dataset", "describe": "describe_dataset", "describe_schema": "describe_dataset",
    "dataset_info": "describe_dataset", "schema_summary": "describe_dataset",
    "remove_duplicates": "deduplicate", "drop_duplicates": "deduplicate",
    "fill_missing": "handle_missing", "missing_values": "handle_missing", "clean_missing": "handle_missing",
    "outliers": "flag_outliers", "detect_outliers": "flag_outliers",
    "trim": "trim_whitespace", "trim_columns": "trim_whitespace",
    "cast": "cast_types", "convert_types": "cast_types",
    "normalize": "normalize_columns", "rename_columns": "normalize_columns",
    "reconcile": "reconcile_files",
}

FILTER_OPERATOR_ALIASES = {
    "=": "eq", "equal": "eq", "equals": "eq", "is": "eq",
    "!=": "ne", "<>": "ne", "neq": "ne", "not_equal": "ne", "not_equals": "ne",
    ">": "gt", "greater_than": "gt", "after": "gt", "older_than": "gt",
    ">=": "ge", "gte": "ge", "greater_or_equal": "ge", "at_least": "ge",
    "<": "lt", "less_than": "lt", "before": "lt",
    "<=": "le", "lte": "le", "less_or_equal": "le", "at_most": "le",
    "include": "contains", "includes": "contains", "has": "contains",
    "does_not_contain": "not_contains", "excludes": "not_contains",
    "nin": "not_in",
    "starts": "starts_with", "startswith": "starts_with", "begins_with": "starts_with",
    "ends": "ends_with", "endswith": "ends_with",
    "range": "between",
    "isnull": "is_missing", "is_null": "is_missing", "null": "is_missing",
    "missing": "is_missing", "empty": "is_missing", "blank": "is_missing",
    "is_empty": "is_missing", "is_blank": "is_missing", "is_nan": "is_missing", "nan": "is_missing",
    "notnull": "not_missing", "not_null": "not_missing", "is_not_null": "not_missing",
    "not_empty": "not_missing", "not_blank": "not_missing", "non_null": "not_missing",
    "non_empty": "not_missing", "present": "not_missing", "filled": "not_missing",
    "notna": "not_missing", "not_na": "not_missing", "not_nan": "not_missing",
}

AGGREGATION_ALIASES = {
    "avg": "mean", "average": "mean", "total": "sum",
    "distinct": "nunique", "unique": "nunique", "count_distinct": "nunique",
    "count_unique": "nunique", "rows": "size", "row_count": "size", "value_counts": "size",
}

MISSING_TOKENS = set(MISSING_PLACEHOLDERS) | {
    "nil", "missing", "#n/a", "#value!", "(blank)", "(missing)", "(empty)",
}

CLEANING_ACTIONS = frozenset({
    "deduplicate", "handle_missing", "flag_outliers", "normalize_columns",
    "trim_whitespace", "cast_types", "reconcile_files",
})
ANALYTICAL_ACTIONS = frozenset({
    "filter_rows", "count_rows", "group_aggregate", "sort_top_n", "describe_dataset",
})
SUPPORTED_ACTIONS_HINT = (
    "Supported actions: filter or count rows (including compound and missing-value checks), "
    "group and aggregate, sort, describe the dataset schema, or prepare cleaning steps "
    "(deduplicate, fill/drop missing values, trim whitespace, cast types, flag outliers, reconcile files)."
)


def _alias(value, mapping):
    text = str(value or "").strip().casefold().replace("-", "_")
    text = re.sub(r"\s+", "_", text)
    return mapping.get(text, text)


Scalar = str | int | float | bool | None
FilterValue = Scalar | list[Scalar]


class Condition(Strict):
    column: str = Field(min_length=1, max_length=256)
    op: Literal["eq", "ne", "gt", "lt", "ge", "le", "contains", "not_contains",
                "in", "not_in", "starts_with", "ends_with", "between",
                "is_missing", "not_missing"] = "eq"
    value: FilterValue = None

    @field_validator("op", mode="before")
    @classmethod
    def _normalize_operator(cls, value):
        return _alias(value, FILTER_OPERATOR_ALIASES)


class Command(Strict):
    action: Literal["deduplicate", "handle_missing", "flag_outliers", "normalize_columns",
                    "trim_whitespace", "cast_types", "filter_rows", "count_rows",
                    "group_aggregate", "sort_top_n", "describe_dataset", "reconcile_files"]
    columns: list[str] = Field(default_factory=list, max_length=100)
    column: str | None = Field(default=None, max_length=256)
    conditions: list[Condition] = Field(default_factory=list, max_length=20)
    logic: Literal["and", "or"] = "and"
    keep: Literal["first", "last"] = "first"
    strategy: Literal["drop", "fill_value", "mean", "median", "mode"] = "median"
    method: Literal["iqr", "zscore"] = "iqr"
    dtype: Literal["number", "date", "text"] = "text"
    op: Literal["eq", "ne", "gt", "lt", "ge", "le", "contains", "not_contains",
                "in", "not_in", "starts_with", "ends_with", "between",
                "is_missing", "not_missing"] = "eq"
    value: FilterValue = None
    agg: Literal["sum", "count", "mean", "min", "max", "median", "nunique", "size"] = "count"
    limit: int = Field(10, ge=1, le=1000)
    ascending: bool = False

    @field_validator("action", mode="before")
    @classmethod
    def _normalize_action(cls, value):
        return _alias(value, ACTION_ALIASES)

    @field_validator("op", mode="before")
    @classmethod
    def _normalize_operator(cls, value):
        return _alias(value, FILTER_OPERATOR_ALIASES)

    @field_validator("agg", mode="before")
    @classmethod
    def _normalize_agg(cls, value):
        return _alias(value, AGGREGATION_ALIASES)


class Plan(Strict):
    steps: list[Command] = Field(min_length=1, max_length=12)


def _is_missing(value):
    if isinstance(value, (list, tuple, dict, set)):
        return False
    if value is None:
        return True
    if isinstance(value, str):
        return _strip_text(value).casefold() in MISSING_TOKENS
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _clean_text(value):
    return _strip_text(value).casefold()


def _missing_mask(series):
    return series.map(_is_missing)


def _resolve_column(frame, name):
    if name in frame.columns:
        return name
    text = str(name or "").strip()
    if text in frame.columns:
        return text
    folded = text.casefold()
    for column in frame.columns:
        if str(column).strip().casefold() == folded:
            return column
    normalized = re.sub(r"[^a-z0-9]", "", folded)
    if normalized:
        matches = [column for column in frame.columns
                   if re.sub(r"[^a-z0-9]", "", str(column).casefold()) == normalized]
        if len(matches) == 1:
            return matches[0]
    return None


def _resolve_sort_column(frame, name):
    resolved = _resolve_column(frame, name)
    if resolved is not None:
        return resolved
    text = str(name or "").strip().casefold()
    candidates = [column for column in frame.columns
                  if str(column).casefold() in {"sum", "mean", "count", "min", "max", "median", "nunique", "size"}]
    if len(candidates) == 1:
        token = candidates[0]
        lower = str(token).casefold()
        if text.startswith(lower + "_") or text.endswith("_" + lower) or text in {lower, "total", "total_" + lower}:
            return token
    if len(candidates) == 1 and len(frame.columns) <= 4:
        return candidates[0]
    return None


def _cmp(left, right, op):
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "gt":
        return left > right
    if op == "ge":
        return left >= right
    if op == "lt":
        return left < right
    if op == "le":
        return left <= right
    return False


def _equal_cell(cell, value, date_mode, identifier):
    if date_mode:
        left, right = _normalize_date(cell), _normalize_date(value)
        if left is not None and right is not None:
            return left == right
    if not identifier:
        left, right = _numeric_value(cell), _numeric_value(value)
        if left is not None and right is not None:
            return left == right
    return _clean_text(cell) == _clean_text(value)


def _ordered_cell(cell, value, op, date_mode, identifier):
    if date_mode:
        left, right = _normalize_date(cell), _normalize_date(value)
        if left is not None and right is not None:
            return _cmp(left, right, op)
    if not identifier:
        left, right = _numeric_value(cell), _numeric_value(value)
        if right is not None:
            return False if left is None else _cmp(left, right, op)
    return _cmp(_clean_text(cell), _clean_text(value), op)


def _compare_cell(cell, op, value, date_mode=False, identifier=False):
    missing = _is_missing(cell)
    if op == "is_missing":
        return missing
    if op == "not_missing":
        return not missing
    if op in {"eq", "ne"} and _is_missing(value):
        return missing if op == "eq" else not missing
    if missing:
        return False
    if op == "contains":
        return False if _is_missing(value) else _clean_text(value) in _clean_text(cell)
    if op == "not_contains":
        return False if _is_missing(value) else _clean_text(value) not in _clean_text(cell)
    if op == "starts_with":
        return False if _is_missing(value) else _clean_text(cell).startswith(_clean_text(value))
    if op == "ends_with":
        return False if _is_missing(value) else _clean_text(cell).endswith(_clean_text(value))
    if op in {"in", "not_in"}:
        candidates = value if isinstance(value, list) else [value]
        found = any(not _is_missing(candidate) and _equal_cell(cell, candidate, date_mode, identifier)
                    for candidate in candidates)
        return found if op == "in" else not found
    if op == "between":
        if not isinstance(value, (list, tuple)) or len(value) != 2 or any(_is_missing(part) for part in value):
            return False
        return (_ordered_cell(cell, value[0], "ge", date_mode, identifier)
                and _ordered_cell(cell, value[1], "le", date_mode, identifier))
    if op in {"eq", "ne"}:
        matched = _equal_cell(cell, value, date_mode, identifier)
        return matched if op == "eq" else not matched
    if op in {"gt", "ge", "lt", "le"}:
        return _ordered_cell(cell, value, op, date_mode, identifier)
    return False


def _validate_condition(column, op, value):
    if op in {"is_missing", "not_missing"}:
        return
    if isinstance(value, list) and op not in {"in", "not_in", "between"}:
        raise ValueError(f"{op} requires a single value for {column}.")
    if op in {"in", "not_in"}:
        candidates = value if isinstance(value, list) else [value]
        if not candidates or any(_is_missing(candidate) for candidate in candidates):
            raise ValueError(f"{op} requires non-missing values for {column}.")
        return
    if op == "between":
        if not isinstance(value, (list, tuple)) or len(value) != 2 or any(_is_missing(part) for part in value):
            raise ValueError(f"between requires non-missing lower and upper values for {column}.")
        return
    if _is_missing(value) and op not in {"eq", "ne"}:
        raise ValueError(f"{op} requires a non-missing value for {column}.")


def _condition_mask(data, column, op, value, date_columns):
    date_mode = column in date_columns
    identifier = _is_identifier_column(column)
    return data[column].map(lambda cell: _compare_cell(cell, op, value, date_mode, identifier))


def _filter_conditions(step, resolved_column, resolved_conditions):
    if step.conditions:
        specs = resolved_conditions
    elif resolved_column is None:
        raise ValueError("filter_rows requires a column and operator, or a conditions list.")
    else:
        specs = [(resolved_column, step.op, step.value)]
    for column, op, value in specs:
        _validate_condition(column, op, value)
    return specs


def _apply_filter(data, conditions, logic, date_columns):
    if not conditions:
        raise ValueError("Provide at least one filter condition.")
    masks = [_condition_mask(data, column, op, value, date_columns)
             for column, op, value in conditions]
    combined = masks[0].astype(bool)
    for mask in masks[1:]:
        combined = (combined | mask.astype(bool)) if logic == "or" else (combined & mask.astype(bool))
    return data.loc[combined].copy()


def _numeric_agg(values, agg):
    numbers = values.map(_numeric_value).dropna()
    if numbers.empty:
        return None
    if agg == "sum":
        return float(numbers.sum())
    if agg == "mean":
        return float(numbers.mean())
    if agg == "median":
        return float(numbers.median())
    if agg == "min":
        return float(numbers.min())
    if agg == "max":
        return float(numbers.max())
    return None


def _handle_missing_values(data, cols, step):
    before = len(data)
    masks = {name: _missing_mask(data[name]).astype(bool) for name in cols}
    if step.strategy == "drop":
        combined = pd.Series(False, index=data.index)
        for mask in masks.values():
            combined |= mask
        data = data.loc[~combined].copy()
        return data, before - len(data)
    changed = pd.Series(False, index=data.index)
    for name in cols:
        mask = masks[name]
        if not bool(mask.any()):
            continue
        series = data[name]
        if step.strategy == "fill_value":
            if _is_missing(step.value):
                raise ValueError(f"Supply a fill value for {name}.")
            fill = step.value
        elif step.strategy in {"mean", "median"}:
            numbers = series[~mask].map(_numeric_value).dropna()
            if numbers.empty:
                raise ValueError(f"No numeric values available to fill {name}.")
            fill = float(numbers.mean() if step.strategy == "mean" else numbers.median())
        else:
            values = series[~mask].map(lambda item: _strip_text(item) if isinstance(item, str) else item)
            modes = values.mode()
            if modes.empty:
                raise ValueError(f"No values available to fill {name}.")
            fill = modes.iloc[0]
        data[name] = series.mask(mask, fill)
        changed |= mask
    return data, int(changed.sum())


def _describe_frame(data):
    records = []
    for column in data.columns:
        missing_mask = _missing_mask(data[column]).astype(bool)
        valid = data[column][~missing_mask]
        try:
            unique = int(valid.map(lambda item: _clean_text(item) if isinstance(item, str) else item).nunique(dropna=True))
        except (TypeError, ValueError):
            unique = None
        records.append({
            "column": str(column),
            "dtype": str(data[column].dtype),
            "non_null": int(len(data) - int(missing_mask.sum())),
            "missing": int(missing_mask.sum()),
            "unique": unique,
        })
    return pd.DataFrame(records, columns=["column", "dtype", "non_null", "missing", "unique"])


def execute(frame, plan, reconciliation=None):
    data = frame.copy()
    audit = []
    for step in plan.steps:
        before = len(data)
        action = step.action
        if step.conditions and action not in {"filter_rows", "count_rows"}:
            raise ValueError("conditions are only supported for filter_rows or count_rows.")
        relevant = set(step.columns)
        if step.column is not None:
            relevant.add(step.column)
        if action in {"filter_rows", "count_rows"}:
            relevant.update(condition.column for condition in step.conditions)
        resolved = {}
        missing = []
        for name in relevant:
            target = _resolve_column(data, name)
            if target is None and action == "sort_top_n" and name == step.column:
                target = _resolve_sort_column(data, name)
            if target is None:
                missing.append(str(name))
            else:
                resolved[name] = target
        if missing:
            available = ", ".join(str(column) for column in data.columns) or "(none)"
            raise ValueError(f"Unknown columns: {', '.join(sorted(missing))}. Available columns: {available}.")
        cols = [resolved[name] for name in step.columns]
        col = resolved.get(step.column) if step.column is not None else None
        conditions = [(resolved[condition.column], condition.op, condition.value) for condition in step.conditions]
        date_columns = set(_date_columns(data)) if action in {"filter_rows", "count_rows", "sort_top_n"} else set()
        affected = 0
        if action == "deduplicate":
            data = data.drop_duplicates(subset=cols or None, keep=step.keep).copy()
            affected = before - len(data)
        elif action == "normalize_columns":
            names = data.columns.str.strip().str.lower().str.replace(r"\s+", "_", regex=True)
            if not names.is_unique:
                raise ValueError("Normalization would produce duplicate column names.")
            affected = before if not names.equals(data.columns) else 0
            data.columns = names
        elif action == "handle_missing":
            data, affected = _handle_missing_values(data, cols or list(data.columns), step)
        elif action == "trim_whitespace":
            for name in cols or list(data.columns):
                data[name] = data[name].map(lambda item: _strip_text(item) if isinstance(item, str) else item)
            affected = before
        elif action == "cast_types":
            for name in cols or list(data.columns):
                series = data[name]
                if step.dtype == "number":
                    data[name] = series.map(_numeric_value)
                elif step.dtype == "date":
                    data[name] = series.map(_normalize_date)
                else:
                    data[name] = series.map(lambda item: "" if _is_missing(item) else str(item).strip())
            affected = before
        elif action == "filter_rows":
            specs = _filter_conditions(step, col, conditions)
            data = _apply_filter(data, specs, step.logic, date_columns)
            affected = before - len(data)
        elif action == "count_rows":
            if step.conditions or col is not None:
                specs = _filter_conditions(step, col, conditions)
                filtered = _apply_filter(data, specs, step.logic, date_columns)
            else:
                filtered = data
            data = pd.DataFrame([{"count": int(len(filtered))}])
            affected = before
        elif action == "sort_top_n":
            if col is None:
                raise ValueError("sort_top_n requires a column.")
            series = data[col]
            missing = _missing_mask(series).astype(bool)
            valid = series[~missing]
            numeric_ratio = float(valid.map(_numeric_value).notna().mean()) if len(valid) else 0.0
            if not _is_identifier_column(col) and numeric_ratio >= 0.8:
                key = series.map(_numeric_value)
                key = key.where(~missing, 0)
            elif col in date_columns:
                key = series.map(_normalize_date)
                key = key.where(~missing, "")
            else:
                key = series.map(lambda item: "" if _is_missing(item) else _clean_text(item))
            work = data.assign(_rv_missing=missing, _rv_sort=key)
            work = work.sort_values(["_rv_missing", "_rv_sort"], ascending=[True, step.ascending], kind="stable")
            data = work.head(step.limit).drop(columns=["_rv_missing", "_rv_sort"]).copy()
            affected = before
        elif action == "flag_outliers":
            if col is None:
                raise ValueError("flag_outliers requires a column.")
            numbers = data[col].map(_numeric_value)
            valid = numbers.dropna()
            mask = pd.Series(False, index=data.index)
            if not valid.empty:
                q1, q3 = valid.quantile([0.25, 0.75])
                if step.method == "zscore":
                    std = valid.std(ddof=0)
                    if pd.notna(std) and std > 0:
                        mask = (numbers - valid.mean()).abs() > 2.5 * std
                else:
                    spread = q3 - q1
                    if pd.notna(spread):
                        mask = ((numbers < q1 - 1.5 * spread) | (numbers > q3 + 1.5 * spread)).fillna(False)
            data[f"{col}_outlier"] = mask.fillna(False)
            affected = int(mask.fillna(False).sum())
        elif action == "group_aggregate":
            groups = list(dict.fromkeys(cols))
            aggregate = step.agg
            if aggregate in {"sum", "mean", "median", "min", "max"} and col is None:
                raise ValueError("Choose a numeric column for this aggregation.")
            if groups and col is not None and aggregate in {"sum", "mean", "median", "min", "max"}:
                for currency in data.columns:
                    if currency.casefold() in {"currency", "ccy", "currency_code", "valyuta"} and currency not in groups:
                        currency_values = data[currency][~_missing_mask(data[currency])].map(_clean_text)
                        if currency_values.nunique() > 1:
                            groups.append(currency)
            if groups:
                if aggregate == "size" or (aggregate == "count" and col is None):
                    result = data.groupby(groups, dropna=False, sort=False).size().reset_index(name=aggregate)
                elif aggregate == "count":
                    working = data[groups].copy()
                    working["_rv_value"] = (~_missing_mask(data[col])).astype(int)
                    result = working.groupby(groups, dropna=False, sort=False)["_rv_value"].sum().reset_index(name="count")
                elif aggregate == "nunique":
                    working = data[groups].copy()
                    working["_rv_value"] = data[col].map(lambda item: None if _is_missing(item) else _clean_text(item))
                    result = working.groupby(groups, dropna=False, sort=False)["_rv_value"].nunique().reset_index(name="nunique")
                else:
                    working = data[groups].copy()
                    working["_rv_value"] = data[col].map(_numeric_value)
                    grouped = working.groupby(groups, dropna=False, sort=False)["_rv_value"]
                    if aggregate == "sum":
                        values = grouped.sum(min_count=1)
                    else:
                        values = grouped.agg(aggregate)
                    result = values.reset_index(name=aggregate)
                data = result
            else:
                if aggregate in {"size"} or (aggregate == "count" and col is None):
                    scalar = before
                elif aggregate == "count":
                    scalar = int((~_missing_mask(data[col])).sum())
                elif aggregate == "nunique":
                    scalar = int(data[col].map(lambda item: None if _is_missing(item) else _clean_text(item)).nunique())
                else:
                    scalar = _numeric_agg(data[col], aggregate)
                data = pd.DataFrame([{aggregate: scalar}])
            affected = before
        elif action == "describe_dataset":
            data = _describe_frame(data)
            affected = before
        elif action == "reconcile_files":
            if reconciliation is None:
                raise ValueError("Select files and mappings in Reconcile to run this command.")
            data = pd.DataFrame(reconciliation())
            affected = len(data)
        audit.append({
            "time": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "parameters": step.model_dump(exclude_defaults=True),
            "rows_before": before,
            "rows_after": len(data),
            "affected": affected,
        })
    return data, audit


def is_schema_question(question):
    text = re.sub(r"\s+", " ", str(question or "").strip().casefold())
    if not text or len(text) > 260:
        return False
    tail = r"(?:\s+(?:are|is|does|do|exist|available|there|in|on|for|of|from|this|that|the|my|dataset|data|file|table|have|you|we))*[?.!]*$"
    patterns = [
        r"^(?:what|which|list|show|tell me|give me|describe|explain)\b.{0,35}\b(?:columns?|fields?|headers?|schema|structure|dtypes?|data types?)\b" + tail,
        r"^(?:what|which|list|show|tell me|give me)\b.{0,20}\b(?:data types?|dtypes?)\b" + tail,
        r"^how many (?:columns?|fields?|headers?)\b",
        r"^describe (?:the )?(?:dataset|data|file|table|schema)\b",
        r"^(?:what|which|show|describe) (?:is |are |does |do )?(?:the |this |my )?(?:dataset|data|file|table) (?:contain|have|look like|schema|structure)\b",
        r"\b(?:sütunlar|sütun adları|başlıqlar|data tipləri|məlumat növləri|sxem)\b.*\b(?:nədir|hansılardır|göstər|izah|var)\b",
    ]
    return any(re.search(pattern, text) for pattern in patterns)


def metadata_answer(frame):
    columns = ", ".join(
        f"{column} ({_dtype_label(frame[column])})" for column in frame.columns
    )
    return f"Dataset has {len(frame)} rows and {len(frame.columns)} columns. Columns: {columns or '(none)'}."


def _dtype_label(series):
    return "numeric" if pd.api.types.is_numeric_dtype(series) else str(series.dtype)


def provider_request(question, path, mode, model_name=None):
    import agent
    if mode not in {"local", "gemini", "enterprise"}:
        raise ValueError("Choose an AI provider or use deterministic tools offline.")
    if os.getenv("ROWVAULT_OFFLINE", "").lower() in {"true", "1"}:
        raise ValueError("AI is disabled by the backend offline setting.")
    frame, _ = _read_dataframe(path)
    headers = list(frame.columns)
    if any(agent._sanitize_column_name(c) != c for c in headers):
        raise ValueError("Review unusually long or irregular headers before sending.")
    metadata = {
        "column_names": headers,
        "dtypes": {c: str(t) for c, t in frame.dtypes.items()},
        "row_count": len(frame),
        "null_counts": {c: int(_missing_mask(frame[c]).sum()) for c in headers},
        "question": question,
    }
    agent._assert_no_pii(json.dumps(metadata, ensure_ascii=False), "schema or question")
    if mode == "gemini" and not agent.is_configured_secret(agent._env_gemini_key()):
        raise ValueError("GEMINI_API_KEY is not configured on the backend. Add it to .env or choose Local Ollama.")
    if mode == "enterprise":
        url = os.getenv("ROWVAULT_ENTERPRISE_URL", "")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Configure an HTTPS enterprise endpoint.")
        if not (model_name or os.getenv("ROWVAULT_ENTERPRISE_MODEL")):
            raise ValueError("Configure ROWVAULT_ENTERPRISE_MODEL and ROWVAULT_ENTERPRISE_URL first.")
    model = _provider_config(mode, model_name)["model"]
    if agent._is_simple_conversational_message(question):
        instruction = (
            "You are RowVault, a local-first BI assistant. Reply briefly and naturally to this greeting or "
            "short conversational message. Do not claim to have inspected raw row values or to have run "
            "an operation. If asked what you can do, mention analyzing schema and aggregate queries, cleaning "
            "CSV/XLSX data, reconciling files, grouping, filtering and exporting reports."
        )
    elif is_schema_question(question):
        instruction = (
            "You are RowVault, a local-first BI assistant. Answer this read-only schema or metadata question "
            "using only the provided column_names, dtypes, row_count and null_counts. Never invent row values, "
            "examples, totals or raw rows; raw data stays local. Be concise and truthful. If the question asks "
            "for calculations over values, say it can be run locally as a reviewed aggregate query."
        )
    else:
        instruction = (
            "Translate English or Azerbaijani data requests into a safe read-only JSON plan only. "
            "Use exact column names. Return one JSON object with a non-empty steps array. No code. "
            "Missing checks must use is_missing or not_missing, never literal comparisons against 'N/A', blank or null. "
            "Formatted numbers and currency values are parsed locally. For compound filters use filter_rows with "
            "conditions: [{column, op, value}] and logic 'and' or 'or'. For aggregation use group_aggregate: "
            "columns are group keys, column is the metric, agg is sum/count/mean/min/max/median/nunique/size; "
            "a grouped metric output column is named by agg (sum, mean, count, etc.) and sort_top_n may reference it. "
            "Use describe_dataset for schema summaries. Only use cleaning actions when the user asks to clean, "
            "fill/drop missing, deduplicate, trim, cast, flag outliers or reconcile. If a request asks for forecasts, "
            "predictions, external actions, arbitrary code, or anything not expressible with the supported actions, "
            "return a short plain-language explanation with supported alternatives instead of inventing fields. "
            "Schema: " + json.dumps(Plan.model_json_schema(), separators=(",", ":"))
        )
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(metadata, ensure_ascii=False)},
        ],
    }
    return body, frame


def _provider_config(mode, model_name=None):
    import agent
    if mode not in {"local", "gemini", "enterprise"}:
        raise ValueError("Choose an AI provider or use deterministic tools offline.")
    if os.getenv("ROWVAULT_OFFLINE", "").lower() in {"true", "1"}:
        raise ValueError("AI is disabled by the backend offline setting.")
    if mode == "local":
        model = str(os.getenv("ROWVAULT_OLLAMA_MODEL") or model_name or agent.LOCAL_MODEL_DEFAULT).strip()
        return {"base_url": "http://127.0.0.1:11434/v1", "api_key": "ollama", "model": model,
                "fallback_models": [m for m in agent.LOCAL_MODEL_FALLBACKS if m and m != model], "provider_used": "ollama"}
    if mode == "gemini":
        key = agent._env_gemini_key()
        if not agent.is_configured_secret(key):
            raise ValueError("GEMINI_API_KEY is not configured on the backend. Add it to .env or choose Local Ollama.")
        requested = os.getenv("ROWVAULT_GEMINI_MODEL") or model_name
        model, fallbacks, _ = agent.resolve_gemini_model(requested, key)
        return {"base_url": agent.GEMINI_BASE_URL, "api_key": key, "model": model,
                "fallback_models": fallbacks, "provider_used": "gemini"}
    url = os.getenv("ROWVAULT_ENTERPRISE_URL", "")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Configure an HTTPS enterprise endpoint.")
    model = str(model_name or os.getenv("ROWVAULT_ENTERPRISE_MODEL") or "").strip()
    if not model:
        raise ValueError("Configure ROWVAULT_ENTERPRISE_MODEL and ROWVAULT_ENTERPRISE_URL first.")
    return {"base_url": url, "api_key": os.getenv("ROWVAULT_ENTERPRISE_KEY", "local"), "model": model,
            "fallback_models": [], "provider_used": "enterprise"}


def fingerprint(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _model_fallback_error(exc):
    if getattr(exc, "status_code", None) in (404, 429, 503):
        return True
    text = str(exc).lower()
    return any(token in text for token in ("no longer available", "not found", "model is not supported", "unknown model")) or (
        "model" in text and "unavailable" in text)


def _complete(body, mode):
    import agent
    provider = _provider_config(mode, body.get("model"))
    request = dict(body)
    models = list(dict.fromkeys([str(body.get("model") or provider["model"]), *provider["fallback_models"]]))
    request["model"] = models[0]
    index = 0
    try:
        with httpx.Client(follow_redirects=False, trust_env=False, timeout=25) as transport:
            with agent.OpenAI(base_url=provider["base_url"], api_key=provider["api_key"], max_retries=0,
                              timeout=25, http_client=transport) as client:
                while True:
                    try:
                        response = client.chat.completions.create(**request)
                        break
                    except Exception as exc:
                        if index + 1 < len(models) and _model_fallback_error(exc):
                            index += 1
                            request["model"] = models[index]
                            continue
                        raise
    except openai.RateLimitError:
        raise ValueError("Provider rate limit reached. Wait before sending again.") from None
    except openai.APITimeoutError:
        raise ValueError("Provider timed out. Try a shorter question or retry later.") from None
    except (openai.AuthenticationError, openai.PermissionDeniedError):
        raise ValueError("Provider authorization failed. Check server credentials and model permissions.") from None
    except openai.APIConnectionError:
        raise ValueError("Provider is unavailable. Check that the configured service is running.") from None
    except (openai.APIError, httpx.HTTPError):
        raise ValueError("Provider request failed. Check the configured URL and model.") from None
    try:
        return str(response.choices[0].message.content or "").strip()
    except (IndexError, TypeError, AttributeError) as exc:
        raise ValueError("Provider returned an empty or malformed response. Try again.") from exc


def respond_text(body, mode):
    return _complete(body, mode)


def _plain_explanation(text):
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = re.sub(r"```.*?```", "", raw, flags=re.S).strip()
    if not raw or raw.startswith(("{", "[")):
        return ""
    return re.sub(r"\s+", " ", raw)[:600]


def response_plain_text(content):
    raw = str(content or "").strip()
    if not raw:
        return ""
    unfenced = re.sub(r"^```(?:json|text)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
    if unfenced.startswith("{"):
        try:
            obj = json.loads(unfenced)
        except (TypeError, ValueError):
            return ""
        if isinstance(obj, dict) and "steps" not in obj:
            for key in ("answer", "explanation", "message", "text", "reason", "detail"):
                if isinstance(obj.get(key), str) and obj[key].strip():
                    return obj[key].strip()[:1200]
        return ""
    if unfenced.startswith("```"):
        return ""
    return unfenced[:1200]


def _validation_message(exc):
    try:
        first = exc.errors()[0]
    except (AttributeError, IndexError):
        return "the response did not match the plan schema"
    location = ".".join(str(part) for part in first.get("loc", ()))
    bad = first.get("input")
    if location.endswith("action"):
        return f"action {str(bad)[:80]!r} is not supported"
    detail = str(first.get("msg") or "invalid plan field")
    if location:
        return f"{location}: {detail}"
    return detail


def _parse_plan(content):
    raw = str(content or "").strip()
    if not raw:
        raise ValueError(f"Invalid or unsupported plan. {SUPPORTED_ACTIONS_HINT}")
    candidates = [raw]
    fenced = re.search(r"```(?:json)?\s*(.+?)\s*```", raw, re.S | re.I)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        candidates.append(raw[start:end + 1])
    start, end = raw.find("["), raw.rfind("]")
    if start >= 0 and end > start:
        candidates.append(raw[start:end + 1])
    last_error = None
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
        except (TypeError, ValueError):
            continue
        if isinstance(obj, list):
            obj = {"steps": obj}
        if isinstance(obj, dict) and "steps" not in obj:
            if "action" in obj:
                obj = {"steps": [obj]}
            else:
                for key in ("explanation", "message", "answer", "text", "reason", "detail"):
                    if isinstance(obj.get(key), str) and obj[key].strip():
                        text = re.sub(r"\s+", " ", obj[key].strip())[:600]
                        raise ValueError(f"Invalid or unsupported plan: {text}. {SUPPORTED_ACTIONS_HINT}")
                continue
        if isinstance(obj, dict) and "steps" in obj and isinstance(obj["steps"], dict):
            obj = {**obj, "steps": [obj["steps"]]}
        try:
            return Plan.model_validate(obj)
        except ValidationError as exc:
            last_error = exc
    if last_error is not None:
        raise ValueError(f"Invalid or unsupported plan: {_validation_message(last_error)}. {SUPPORTED_ACTIONS_HINT}") from None
    explanation = _plain_explanation(raw)
    if explanation:
        raise ValueError(f"Invalid or unsupported plan: {explanation}. {SUPPORTED_ACTIONS_HINT}")
    raise ValueError(f"Invalid or unsupported plan. {SUPPORTED_ACTIONS_HINT}")


def try_parse_plan(content):
    try:
        return _parse_plan(content)
    except ValueError:
        return None


def translate(body, mode):
    content = _complete(body, mode)
    return _parse_plan(content)
