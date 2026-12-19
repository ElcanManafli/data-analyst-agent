"""Per-user cooperative cancellation and bounded progress state."""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, Lock
import time

from fastapi import HTTPException
from backend.access import principal

_jobs = {}
_lock = Lock()
_active = ContextVar("active_job", default=None)


@contextmanager
def operation(job_id):
    if not job_id:
        yield
        return
    key = principal.get(), job_id
    state = {"cancel": Event(), "stage": "Reading files", "rows": 0}
    with _lock:
        if key in _jobs:
            raise HTTPException(409, "This operation is already running.")
        _jobs[key] = state
    token = _active.set(state)
    try:
        yield
    finally:
        _active.reset(token)
        with _lock:
            _jobs.pop(key, None)


def checkpoint(stage, rows=0):
    state = _active.get()
    if state:
        state.update(stage=stage, rows=rows)
        if state["cancel"].is_set():
            raise HTTPException(409, "Operation cancelled. Originals are unchanged.")


def status(job_id, cancel=False):
    with _lock:
        state = _jobs.get((principal.get(), job_id))
        if not state:
            return {"stage": "Waiting for server", "rows": 0}
        if cancel:
            state["cancel"].set()
        return {"stage": state["stage"], "rows": state["rows"]}
