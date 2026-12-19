"""Opt-in local worker. Never accept filesystem configuration from HTTP clients."""
import argparse
from calendar import monthrange
from datetime import datetime, timedelta, date
import json
from pathlib import Path
import sqlite3
import time
from typing import Literal
from uuid import uuid4, uuid5, NAMESPACE_URL
import os
from tempfile import TemporaryDirectory
from backend.storage import atomic_json

from pydantic import Field

from backend.plans import Strict
from backend.reports import export_report
from backend.workflows import Workflow, run_workflow


class Schedule(Strict):
    name: str = Field(min_length=1)
    frequency: Literal["daily", "weekly", "monthly"]
    at: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    weekday: int = Field(default=0, ge=0, le=6)
    day: int = Field(default=1, ge=1, le=31)
    folder: str
    files: list[str] = Field(min_length=1, max_length=20)
    workflow: str | Workflow
    created: str | None = None

    def due(self, now):
        if now.strftime("%H:%M") < self.at:
            return False
        if self.frequency == "weekly":
            return now.weekday() == self.weekday
        if self.frequency == "monthly":
            return now.day == min(self.day, monthrange(now.year, now.month)[1])
        return True


def run_job(job, output, destination):
    root = Path(job.folder).resolve(strict=True)
    if not root.is_dir() or not Path(job.folder).is_absolute():
        raise ValueError("Provide an absolute input folder.")
    paths = [(root / filename).resolve(strict=True) for filename in job.files]
    if any(p.parent != root or not p.is_file() or p.suffix.lower() not in {".csv", ".xlsx"} for p in paths):
        raise ValueError("Inputs must be CSV/XLSX files directly inside the configured folder.")
    if output.resolve().is_relative_to(root):
        raise ValueError("Choose a report directory outside the input folder.")
    workflow = job.workflow if isinstance(job.workflow, Workflow) else Workflow.model_validate_json(Path(job.workflow).read_text(encoding="utf-8-sig"))
    result, frames = run_workflow(paths, workflow)
    with TemporaryDirectory(dir=output) as tmp:
        folder = Path(tmp) / "ready"
        export_report(folder, result, frames)
        folder.rename(destination)
    return str(destination)


def occasions(job, now, previous):
    today = now.date()
    start = date.fromisoformat(previous) if previous else today
    if job.created:
        created = datetime.fromisoformat(job.created)
        start = max(start, created.date()) if previous else created.date()
    day = start
    while day <= today:
        point = now if day == today else now.replace(year=day.year, month=day.month, day=day.day, hour=23, minute=59)
        if job.due(point) and (not job.created or day > created.date() or job.at >= created.strftime("%H:%M")):
            yield day.isoformat()
        day += timedelta(days=1)


def tick(jobs, output, now):
    output.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(output / "history.sqlite", timeout=30)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS history
            (name TEXT, day TEXT, started TEXT, status TEXT, detail TEXT, PRIMARY KEY (name,day))""")
        for job in jobs:
            last = db.execute("SELECT max(day) FROM history WHERE name=?", (job.name,)).fetchone()[0]
            due = list(occasions(job, now, last))
            pending = db.execute("SELECT day FROM history WHERE name=? AND status IN ('failed','running')",
                                 (job.name,)).fetchall()
            for day in sorted(set(due + [x[0] for x in pending])):
                key = (job.name, day)
                dest = output / uuid5(NAMESPACE_URL, json.dumps(key)).hex
                # A transaction is the interprocess claim. A crash releases it.
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute("SELECT status,started,detail FROM history WHERE name=? AND day=?",key).fetchone()
                    if row and row[0] == "complete":
                        continue
                    attempts = 0
                    if row and row[0] == "failed":
                        try:
                            attempts = int(row[2].split(" ",1)[0])
                        except ValueError:
                            attempts = 1
                        if attempts >= 3 or now.timestamp() - datetime.fromisoformat(row[1]).timestamp() < 900:
                            continue
                    try:
                        if not dest.exists():
                            run_job(job, output, dest)
                        status, detail = "complete", str(dest)
                    except Exception as exc:
                        status = "failed"
                        detail = f"{attempts+1} {type(exc).__name__} — check input files, mapping and output space"
                    db.execute("INSERT OR REPLACE INTO history VALUES(?,?,?,?,?)",
                               (*key, now.isoformat(), status, detail))
                    print(now.isoformat(), job.name, day, status, flush=True)
    finally:
        db.close()


def managed_root():
    return Path(os.getenv("ROWVAULT_SCHEDULE_OUTPUT", "scheduled-reports")).resolve()


def managed_jobs():
    jobs = []
    for f in (managed_root() / "schedules").glob("*.json"):
        jobs.append(Schedule.model_validate_json(f.read_bytes()))
    return jobs


def history():
    path = managed_root() / "history.sqlite"
    if not path.exists():
        return []
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT name,day,started,status,CASE WHEN status='failed' THEN detail ELSE '' END AS error "
            "FROM history ORDER BY started DESC LIMIT 100")]
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path, nargs="?")
    parser.add_argument("--managed", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("scheduled-reports"))
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if not args.managed and not args.config:
        parser.error("Specify a config or --managed.")
    jobs = [] if args.managed else [Schedule.model_validate(item) for item in json.loads(args.config.read_text(encoding="utf-8-sig"))]
    if len({j.name for j in jobs}) != len(jobs):
        parser.error("Schedule names must be unique.")
    while True:
        try:
            tick(managed_jobs() if args.managed else jobs, managed_root() if args.managed else args.output,
                 datetime.now().astimezone())
        except (sqlite3.Error, OSError, ValueError) as exc:
            if args.once:
                raise
            print("Worker will retry:", type(exc).__name__, flush=True)
        if args.once:
            break
        time.sleep(30)


if __name__ == "__main__":
    main()
