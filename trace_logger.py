from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from threading import Lock
from typing import Iterator, MutableSequence


_TRACE_LOCK = Lock()


def _truncate(value, limit=300):
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def append_trace(
    trace_list: MutableSequence[dict],
    agent: str,
    action: str,
    transport: str,
    status: str,
    duration_ms: float,
    details: str,
) -> dict:
    normalized_status = status if status in {
        "SUCCESS",
        "ERROR",
        "SKIPPED",
        "AWAITING_APPROVAL",
    } else "SKIPPED"
    now = datetime.now()
    event = {
        "timestamp": now.strftime("%H:%M:%S.") + f"{now.microsecond // 1000:03d}",
        "agent": str(agent),
        "action": str(action),
        "transport": str(transport),
        "status": normalized_status,
        "duration_ms": round(float(duration_ms), 1),
        "details": (
            str(details or "").strip()
            if normalized_status == "ERROR"
            else _truncate(details)
        ),
    }
    with _TRACE_LOCK:
        event["step_id"] = len(trace_list) + 1
        trace_list.append(event)
    return event


def trace_excel_live(
    trace_list: MutableSequence[dict],
    action: str,
    status: str,
    details: str,
    duration_ms: float = 0.0,
) -> dict:
    return append_trace(
        trace_list,
        "Excel_Live_Bridge",
        action,
        "Excel_COM",
        status,
        duration_ms,
        details,
    )


def trace_google_sheets(
    trace_list: MutableSequence[dict],
    action: str,
    status: str,
    details: str,
    duration_ms: float = 0.0,
) -> dict:
    return append_trace(
        trace_list,
        "Google_Sheets_Bridge",
        action,
        "Google_Sheets_API",
        status,
        duration_ms,
        details,
    )


@contextmanager
def trace_step(trace_list: MutableSequence[dict], agent: str, action: str, transport: str) -> Iterator[dict]:
    started = datetime.now()
    event = {
        "step_id": len(trace_list) + 1,
        "timestamp": started.strftime("%H:%M:%S.") + f"{started.microsecond // 1000:03d}",
        "agent": str(agent),
        "action": str(action),
        "transport": str(transport),
        "status": "SUCCESS",
        "duration_ms": 0.0,
        "details": "",
    }
    try:
        yield event
    except Exception as exc:
        event["status"] = "ERROR"
        event["details"] = f"{type(exc).__name__}: {exc}"
        raise
    else:
        if not event.get("details"):
            event["details"] = "Uğurla tamamlandı"
    finally:
        elapsed = (datetime.now() - started).total_seconds() * 1000.0
        event["duration_ms"] = round(elapsed, 1)
        if event.get("status") != "ERROR":
            event["details"] = _truncate(event.get("details", ""))
        with _TRACE_LOCK:
            event["step_id"] = len(trace_list) + 1
            trace_list.append(dict(event))
