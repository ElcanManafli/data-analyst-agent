"""Compatibility shim: the canonical RowVault engine lives in backend/tools.py."""

from __future__ import annotations

import backend.tools as _engine
from backend.tools import *  # noqa: F401,F403

for _name in dir(_engine):
    if not _name.startswith("__"):
        globals()[_name] = getattr(_engine, _name)

del _name
