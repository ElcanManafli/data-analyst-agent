"""Cleanup only RowVault-owned uploads and run directories. Retention is opt-in."""
import json
from pathlib import Path
import re
import shutil
import time


def run_directories(root: Path):
    for folder in (root / "runs").glob("*"):
        if (re.fullmatch(r"[a-f0-9]{32}", folder.name) and folder.is_dir()
                and folder.resolve().parent == (root / "runs").resolve() and not folder.is_symlink()):
            yield folder


def remove_upload(root: Path, path: Path):
    if (path.parent != (root / "uploads").resolve() or
            not re.fullmatch(r"[a-f0-9]{10}_.+\.(csv|xlsx|xls)", path.name, re.I)):
        raise ValueError("Only uploaded datasets can be deleted.")
    remove = {str(path)}
    # Include derived versions and workflows that used this upload.
    folders = list(run_directories(root))
    changed = True
    while changed:
        changed = False
        for folder in folders[:]:
            manifest = folder / "sources.json"
            if manifest.is_file() and remove.intersection(json.loads(manifest.read_text(encoding="utf8"))):
                remove.add(str(folder / "cleaned_data.csv"))
                shutil.rmtree(folder)
                folders.remove(folder)
                changed = True
    path.unlink()


def expire(root: Path, hours: int):
    if hours <= 0:
        return
    cutoff = time.time() - hours * 3600
    for folder in run_directories(root):
        if folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder)
    for path in (root / "uploads").glob("*"):
        if (not path.is_symlink() and path.is_file() and path.stat().st_mtime < cutoff
                and re.fullmatch(r"[a-f0-9]{10}_.+\.(csv|xlsx|xls)", path.name, re.I)):
            path.unlink()


def atomic_json(path, payload):
    """Write a complete snapshot before replacing the previous committed pointer."""
    import os
    from uuid import uuid4
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(uuid4().hex + ".pending")
    try:
        with pending.open("x", encoding="utf8") as stream:
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False, default=str)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
