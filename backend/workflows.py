"""Deterministic workflow engine. File order defines the reconciliation baseline."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json
from tempfile import TemporaryFile
from backend.progress import checkpoint
import re
from typing import Literal

import pandas as pd
from pydantic import Field

from backend.plans import Plan, Strict, execute
from backend.tools import _read_dataframe


class Mapping(Strict):
    key: str = ""
    amount: str = ""
    date: str = ""
    currency: str = ""
    unit: str = ""
    separator: Literal[".", ","] = "."
    date_format: str = "%Y-%m-%d"


class Rule(Strict):
    column: str
    kind: Literal["required", "range", "unique", "exists"]
    low: str = ""
    high: str = ""
    file: int = Field(default=0, ge=0)


class Workflow(Strict):
    name: str = Field(min_length=1, max_length=100)
    mappings: list[Mapping] = Field(min_length=1, max_length=20)
    rules: list[Rule] = Field(default_factory=list, max_length=100)
    steps: list[Plan | None] = Field(default_factory=list)
    tolerance: str = "0"
    days: int = Field(default=0, ge=0, le=3660)


def money(value, separator="."):
    if pd.isna(value):
        return None
    text = str(value).strip().replace("−", "-")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1].strip()
    if not isinstance(value, str):
        separator = "."
    grouping = "," if separator == "." else "."
    pattern = rf"[+-]?(?:\d+|\d{{1,3}}(?:\{grouping}\d{{3}})+)(?:\{separator}\d+)?"
    if not re.fullmatch(pattern, text):
        return None
    try:
        n = Decimal(text.replace(grouping, "").replace(separator, "."))
        return n if len(n.as_tuple().digits) <= 32 and n.as_tuple().exponent >= -12 else None
    except InvalidOperation:
        return None


def parsed_date(value, fmt):
    if pd.isna(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    try:
        return datetime.strptime(str(value).strip(), fmt).date()
    except ValueError:
        return None


def indexed(frame, m, dataset):
    if not m.key:
        raise ValueError("Map a key for each file.")
    required = {m.key, m.amount, m.date, m.currency} - {""}
    unknown = required - set(frame.columns)
    if unknown:
        raise ValueError("Missing mapped columns: " + ", ".join(sorted(unknown)))
    if m.amount and not m.currency and not m.unit.strip():
        raise ValueError("Map a currency or specify the single currency for each file.")
    if m.amount and not m.currency and any(str(c).casefold() in {"currency","currency_code","ccy","valyuta"} for c in frame):
        raise ValueError("Map the currency column to keep totals separate.")
    keys = frame[m.key].fillna("").astype(str).str.strip().to_numpy()
    codes = (frame[m.currency].fillna("").astype(str).str.strip().str.upper().to_numpy()
             if m.currency else None)
    unit = m.unit.strip().upper() if m.amount else "N/A"
    positions = {}
    for i, key in enumerate(keys):
        if i % 4096 == 0:
            checkpoint("Indexing transactions", i)
        group = key, codes[i] if codes is not None and m.amount else unit
        prev = positions.get(group)
        if prev is None:
            positions[group] = i
        elif isinstance(prev, list):
            prev.append(i)
        else:
            positions[group] = [prev, i]
    amounts = frame[m.amount].to_numpy() if m.amount else None
    dates = frame[m.date].to_numpy() if m.date else None

    def lookup(group):
        pos = positions.get(group)
        if pos is None:
            return []
        return [(f"{dataset}:{frame.index[i] + 2}",
                 money(amounts[i], m.separator) if amounts is not None else None,
                 parsed_date(dates[i], m.date_format) if dates is not None else None)
                for i in (pos if isinstance(pos, list) else (pos,))]
    return positions, lookup


class DetailStream:
    """Spill high-cardinality results to a temporary file, retaining only a preview."""
    def __init__(self):
        self.stream = TemporaryFile(mode="w+t", encoding="utf8")
        self.count = 0
        self.exceptions = []
        self.matches = []

    def append(self, item):
        self.count += 1
        preview = self.matches if item["status"] == "matched" else self.exceptions
        if len(preview) < 100:
            preview.append(item)
        self.stream.write(json.dumps(item, ensure_ascii=False) + "\n")

    def __len__(self):
        return self.count

    def __iter__(self):
        self.stream.seek(0)
        for line in self.stream:
            yield json.loads(line)


def compare(left, right, mapping, tolerance, days, pair, details):
    counts = Counter()
    totals = defaultdict(lambda: [Decimal(0), Decimal(0)])
    start = len(details)
    from itertools import chain
    for key, code in chain(left[0], (k for k in right[0] if k not in left[0])):
        if len(details) % 4096 == 0:
            checkpoint("Comparing transactions", len(details))
        a, b = left[1]((key, code)), right[1]((key, code))
        issues = []
        delta = None
        if not key or not code:
            issues.append("missing key/currency")
        if len(a) > 1 or len(b) > 1:
            issues.append("ambiguous duplicate")
        if mapping.amount and any(row[1] is None for row in a + b):
            issues.append("invalid amount")
        if mapping.date and any(row[2] is None for row in a + b):
            issues.append("invalid date")
        invalid = bool(issues)
        if not a:
            issues.append("missing baseline")
        elif not b:
            issues.append("missing comparison")
        if not invalid:
            if mapping.amount:
                delta = (b[0][1] if b else Decimal(0)) - (a[0][1] if a else Decimal(0))
                if a and b and abs(delta) > tolerance:
                    issues.append("amount mismatch")
                if issues:
                    totals[code][0] += delta
                    totals[code][1] += abs(delta)
                else:
                    totals[code]
            if mapping.date and a and b and abs((a[0][2] - b[0][2]).days) > days:
                issues.append("date mismatch")
        status = ", ".join(issues) or "matched"
        counts.update(issues or ["matched"])
        details.append({"pair": pair, "key": key, "currency": code, "status": status,
                        "baseline": ", ".join(r[0] for r in a), "comparison": ", ".join(r[0] for r in b),
                        "difference": str(delta) if delta is not None else None})
    summary = {"pair": pair, "groups": len(details) - start, "matched": counts["matched"],
               "exceptions": len(details) - counts["matched"], "counts": dict(counts),
               "totals": [{"currency": c, "net": str(v[0]), "absolute": str(v[1])} for c, v in totals.items()]}
    return summary


def run_workflow(paths, workflow):
    if len(paths) != len(workflow.mappings) or len(set(paths)) != len(paths):
        raise ValueError("Select one distinct file for each mapping.")
    if workflow.steps and len(workflow.steps) != len(paths):
        raise ValueError("Supply one optional plan per file.")
    if any(rule.file >= len(paths) for rule in workflow.rules):
        raise ValueError("Validation references a missing file.")
    tolerance = money(workflow.tolerance) if re.fullmatch(r"\d+(?:\.\d+)?", workflow.tolerance) else None
    if tolerance is None or tolerance < 0:
        raise ValueError("Use a nonnegative tolerance with a decimal point.")
    files, audit, validation, pairs, details, frames = [], [], [], [], [], []
    base = workflow.mappings[0]
    for i, (path, mapping) in enumerate(zip(paths, workflow.mappings)):
        checkpoint("Reading input", i)
        frame, _ = _read_dataframe(path)
        dataset = frame.attrs.get("source_sha256") or hashlib.sha256(path.read_bytes()).hexdigest()
        before = len(frame)
        plan = workflow.steps[i] if workflow.steps else None
        if plan:
            if len(paths) > 1:
                for step in plan.steps:
                    if step.action == "deduplicate" and (step.column or step.columns):
                        raise ValueError("Financial deduplication requires full-row equality.")
                    if step.action not in {"trim_whitespace", "filter_rows", "deduplicate", "sort_top_n"}:
                        raise ValueError("Reconciliation permits only trimming, filtering, sorting and deduplication before matching.")
            original_index = frame.index
            frame, changes = execute(frame, plan)
            if len(paths) > 1 and len(frame) < before:
                audit.extend({"file": i+1, "action": "excluded by explicit workflow step",
                              "source_row": f"{dataset}:{int(idx)+2}"}
                             for idx in original_index.difference(frame.index))
            audit.extend({**item, "file": i + 1} for item in changes)
        files.append({"file": i + 1, "name": path.name, "dataset_id": dataset, "before": before,
                      "after": len(frame), "duplicates": int(frame.duplicated().sum()), "missing": int(frame.isna().sum().sum())})
        frames.append(frame)
        for rule in workflow.rules:
            if rule.file != i:
                continue
            if rule.column not in frame:
                validation.append({"file": i + 1, "column": rule.column, "issue": "missing column", "count": 1})
                continue
            series = frame[rule.column]
            if rule.kind == "exists":
                continue
            if rule.kind == "required":
                mask = series.isna() | series.astype(str).str.strip().eq("")
            elif rule.kind == "unique":
                mask = series.duplicated(keep=False)
            else:
                low, high = money(rule.low), money(rule.high)
                if low is None or high is None or low > high:
                    raise ValueError("Enter valid range bounds.")
                mask = series.map(lambda v: (n := money(v, mapping.separator)) is None or not low <= n <= high)
            if mask.any():
                validation.append({"file": i + 1, "column": rule.column, "issue": rule.kind,
                                   "count": int(mask.sum()), "first_rows": [int(x)+2 for x in frame.index[mask][:20]]})
        if len(paths) > 1:
            if bool(mapping.amount) != bool(base.amount) or bool(mapping.date) != bool(base.date):
                raise ValueError("Map amounts and dates consistently across files.")
            if i == 0 and len(frame) > 25000:
                details = DetailStream()
            group = indexed(frame, mapping, dataset)
            if i == 0:
                baseline = group
            else:
                with localcontext() as ctx:
                    ctx.prec = 64
                    summary = compare(baseline, group, base, tolerance, workflow.days, f"1 vs {i + 1}", details)
                pairs.append(summary)
                del group
    audit.append({"time": datetime.now(timezone.utc).isoformat(), "action": "validate and reconcile",
                  "parameters": workflow.model_dump(), "affected": sum(len(f) for f in frames)})
    return {"files": files, "pairs": pairs, "validation": validation, "details": details, "audit": audit}, frames
