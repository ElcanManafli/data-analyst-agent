"""Regression coverage for persistence, provider failures, financial edges, schedules and offline mode."""
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
from openpyxl import load_workbook
import openai
import pytest

from backend import main, plans
from backend.scheduler import Schedule, tick
from backend.workflows import Mapping, Workflow


@pytest.fixture
def local_output(tmp_path, monkeypatch):
    out = tmp_path / "outputs"
    (out / "uploads").mkdir(parents=True)
    monkeypatch.setattr(main, "OUTPUT_DIR", out)
    monkeypatch.setattr(main, "UPLOAD_DIR", out / "uploads")
    return out


def upload(client, name, raw):
    response = client.post("/api/upload", files={"file": (name, raw)})
    assert response.status_code == 200, response.text[:300]
    return response.json()["dataset"]["file_path"]


def test_local_versions_survive_restart_restore_and_crash(local_output):
    client = TestClient(main.app)
    raw = b"id,amount\nA,10\nA,10\nB,20\n"
    path = upload(client, "personal.csv", raw)
    first = client.post("/api/analyze", json={"file_path": path})
    assert first.status_code == 200, first.text[:300]
    run1 = first.json()["run"]
    second = client.post("/api/analyze", json={"file_path": path})
    assert second.status_code == 200, second.text[:300]
    run2 = second.json()["run"]
    assert run1 != run2

    # A crash after creating the run folder must not publish a version or alter the head.
    crashing = TestClient(main.app, raise_server_exceptions=False)
    with patch("backend.tools.clean_frame", side_effect=RuntimeError("disk interrupted")):
        failed = crashing.post("/api/analyze", json={"file_path": path})
    assert failed.status_code == 500
    assert path and Path(path).read_bytes() == raw
    assert len(list((local_output / "runs").iterdir())) == 2

    restored = client.post("/api/datasets/restore", json={"file_path": path, "version": run1})
    assert restored.status_code == 200
    assert restored.json()["analysis"]["run"] == run1
    assert restored.json()["versions"][0]["version"] == run2

    # A fresh application instance (restart) reads the persisted head and versions.
    restarted = TestClient(main.app)
    opened = restarted.post("/api/datasets/open", json={"file_path": path})
    assert opened.status_code == 200
    body = opened.json()
    assert body["analysis"]["run"] == run1
    assert {item["version"] for item in body["versions"]} == {run1, run2}
    assert Path(path).read_bytes() == raw

    deleted = restarted.request("DELETE", "/api/datasets/upload", json={"file_path": path})
    assert deleted.status_code == 200
    assert not Path(path).exists()
    assert not (local_output / "runs" / run1).exists()
    assert not (local_output / "runs" / run2).exists()
    assert not list((local_output / "heads").glob("*.json"))


def test_provider_failures_are_reported_without_leaking_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mock-secret-key-sentinel-123456")
    request = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    cases = [
        (openai.APITimeoutError(request=request), "timed out"),
        (openai.RateLimitError("limited", response=httpx.Response(429, request=request), body=None), "rate limit"),
        (openai.AuthenticationError("denied", response=httpx.Response(401, request=request), body=None), "authorization failed"),
        (openai.APIConnectionError(request=request), "unavailable"),
        (openai.APIError("broken", request, body=None), "request failed"),
    ]

    class FakeOpenAI:
        def __init__(self, *args, exc, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            self.exc = exc

        def create(self, **kwargs):
            raise self.exc

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    body = {"model": "gemini-test", "messages": [{"role": "user", "content": "{}"}]}
    for exc, expected in cases:
        with patch("agent.OpenAI", side_effect=lambda *a, exc=exc, **kw: FakeOpenAI(*a, exc=exc, **kw)):
            with pytest.raises(ValueError, match=expected) as caught:
                plans.translate(body, "gemini")
        assert "mock-secret-key-sentinel" not in str(caught.value)

    class FakeInvalid:
        def __init__(self, *args, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(
                create=lambda **k: SimpleNamespace(choices=[SimpleNamespace(
                    message=SimpleNamespace(content="not json"))])))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with pytest.raises(ValueError, match="Invalid or unsupported plan"):
        with patch("agent.OpenAI", FakeInvalid):
            plans.translate(body, "gemini")


@pytest.mark.parametrize("url", [
    "http://internal.example/v1", "https://user:pass@example.com/v1",
    "https://example.com/v1?token=1", "https://example.com/v1#frag",
])
def test_enterprise_requires_plain_https(monkeypatch, url):
    monkeypatch.setenv("ROWVAULT_ENTERPRISE_URL", url)
    with pytest.raises(ValueError, match="HTTPS enterprise endpoint"):
        plans.translate({"model": "m", "messages": []}, "enterprise")


def test_offline_mode_blocks_ai_and_keeps_local_tools(local_output, monkeypatch):
    monkeypatch.setenv("ROWVAULT_OFFLINE", "1")
    client = TestClient(main.app)
    path = upload(client, "offline.csv", b"id,amount\nA,10\nA,10\nB,20\n")
    analyzed = client.post("/api/analyze", json={"file_path": path})
    assert analyzed.status_code == 200, analyzed.text[:300]
    assert analyzed.json()["cleaning"]["rows_after"] == 2
    review = client.post("/api/chat/review", json={
        "message": "count rows", "file_path": path, "provider_mode": "gemini"})
    assert review.status_code == 400 and "offline" in review.json()["detail"].lower()
    obsidian = client.post("/api/obsidian/export", json={"title": "t", "content": "c"})
    assert obsidian.status_code == 403


def test_demo_sources_have_no_external_assets():
    root = Path(__file__).resolve().parents[1] / "frontend" / "src"
    demo = (root / "app" / "demo" / "page.tsx").read_text(encoding="utf8")
    layout = (root / "app" / "layout.tsx").read_text(encoding="utf8")
    css = (root / "app" / "globals.css").read_text(encoding="utf8")
    combined = demo + layout + css
    for marker in ("fonts.googleapis.com", "fonts.gstatic.com", "cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare"):
        assert marker not in combined
    assert "@font-face" not in css or "url(http" not in css


def test_partial_payments_and_large_amounts_are_flagged_and_exported(local_output):
    client = TestClient(main.app)
    left = upload(client, "left.csv", b"id,amount,ccy\nP1,100,USD\nP2,50,USD\nBIG,123456789012345678901234567890123,USD\nTINY,0.0000000000001,USD\n")
    right = upload(client, "right.csv", b"ref,total,unit\nP1,60,USD\nP1,40,USD\nP2,50,USD\nBIG,1,USD\nTINY,0,USD\n")
    workflow = {
        "name": "edge check", "tolerance": "0", "days": 0,
        "mappings": [
            {"key": "id", "amount": "amount", "currency": "ccy"},
            {"key": "ref", "amount": "total", "currency": "unit"},
        ],
        "rules": [], "steps": [None, None],
    }
    response = client.post("/api/workflows/run", json={"files": [left, right], "workflow": workflow})
    assert response.status_code == 200, response.text[:400]
    result = response.json()
    pair = result["pairs"][0]
    assert pair["groups"] == 4
    assert pair["matched"] == 1
    assert pair["exceptions"] == 3
    assert pair["counts"]["ambiguous duplicate"] == 1
    assert pair["counts"]["invalid amount"] == 2
    assert pair["totals"] == [{"currency": "USD", "net": "0", "absolute": "0"}]
    assert result["total"] == 4
    statuses = {row["key"]: row for row in result["details"]}
    assert set(statuses) == {"P1", "P2", "BIG", "TINY"}
    assert "ambiguous duplicate" in statuses["P1"]["status"]
    assert statuses["P1"]["comparison"].count(":") == 2
    assert "invalid amount" in statuses["BIG"]["status"]
    assert statuses["P2"]["status"] == "matched"

    audit = client.get(f"/api/runs/{result['run']}/audit.json")
    assert audit.status_code == 200
    payload = audit.json()
    assert len(payload["details"]) == 4
    assert {row["key"] for row in payload["details"]} == {"P1", "P2", "BIG", "TINY"}

    report = client.get(f"/api/runs/{result['run']}/report.xlsx")
    book = load_workbook(io.BytesIO(report.content))
    assert book["Exceptions"].max_row == 4
    assert book["Summary"].max_row >= 3
    headers = [cell.value for cell in book["Exceptions"][1]]
    assert {"key", "status", "baseline", "comparison"}.issubset(headers)


def _write_schedule_inputs(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    source = folder / "sample.csv"
    source.write_text("item,price\n A ,3\nB,5\n", encoding="utf8")
    workflow = Workflow(name="trim", mappings=[Mapping()], steps=[plans.Plan.model_validate(
        {"steps": [{"action": "trim_whitespace"}]})])
    config = tmp_path / "workflow.json"
    config.write_text(workflow.model_dump_json(), encoding="utf8")
    return folder, source, config


def test_scheduler_no_duplicates_backfill_and_interrupted_recovery(tmp_path):
    folder, source, config = _write_schedule_inputs(tmp_path)
    job = Schedule(name="daily", frequency="daily", at="09:00", folder=str(folder),
                   files=["sample.csv"], workflow=str(config))
    now = datetime(2026, 2, 28, 10, 0, 0)

    first = tmp_path / "first"
    tick([job], first, now)
    tick([job], first, now)
    import sqlite3
    with sqlite3.connect(first / "history.sqlite") as db:
        assert db.execute("SELECT day,status FROM history").fetchall() == [("2026-02-28", "complete")]
    assert len(list(first.glob("*/report.xlsx"))) == 1

    # A missed prior window is backfilled exactly once per missed day.
    missed = tmp_path / "missed"
    missed.mkdir()
    with sqlite3.connect(missed / "history.sqlite") as db:
        db.execute("CREATE TABLE history (name TEXT, day TEXT, started TEXT, status TEXT, detail TEXT, PRIMARY KEY (name,day))")
        db.execute("INSERT INTO history VALUES(?,?,?,?,?)",
                   ("daily", "2026-02-25", "2026-02-25T09:05:00", "complete", "old"))
    tick([job], missed, now)
    tick([job], missed, now)
    with sqlite3.connect(missed / "history.sqlite") as db:
        rows = db.execute("SELECT day,status FROM history ORDER BY day").fetchall()
    assert rows == [("2026-02-25", "complete"), ("2026-02-26", "complete"),
                    ("2026-02-27", "complete"), ("2026-02-28", "complete")]

    # A worker crash leaves a 'running' claim with no output; a restart repairs it.
    interrupted = tmp_path / "interrupted"
    tick([job], interrupted, now)
    report_dir = next(interrupted.glob("*/report.xlsx")).parent
    import shutil
    shutil.rmtree(report_dir)
    with sqlite3.connect(interrupted / "history.sqlite") as db:
        db.execute("UPDATE history SET status='running', detail='' WHERE day='2026-02-28'")
    tick([job], interrupted, now)
    with sqlite3.connect(interrupted / "history.sqlite") as db:
        assert db.execute("SELECT status,detail FROM history").fetchall() == [
            ("complete", str(report_dir))]
    assert (report_dir / "report.xlsx").is_file()
    assert source.read_text(encoding="utf8").startswith("item,price\n A ,3")


def test_repeated_uploads_are_deduplicated(local_output):
    client = TestClient(main.app)
    raw = b"id,amount\nA,10\nB,20\n"
    first = upload(client, "report.csv", raw)
    second = upload(client, "report.csv", raw)
    assert second == first
    items = client.get("/api/datasets/history").json()["items"]
    assert [(item["name"], item["file_path"]) for item in items] == [("report.csv", first)]

    changed = upload(client, "report.csv", b"id,amount\nA,10\nB,21\n")
    assert changed != first
    assert Path(changed).read_bytes() == b"id,amount\nA,10\nB,21\n"
    items = client.get("/api/datasets/history").json()["items"]
    assert [(item["name"], item["file_path"]) for item in items] == [("report.csv", changed)]

    other = upload(client, "other.csv", b"id,amount\nC,3\n")
    items = client.get("/api/datasets/history").json()["items"]
    assert {item["name"] for item in items} == {"report.csv", "other.csv"}
    assert {item["file_path"] for item in items} == {changed, other}


def test_scheduler_retries_failed_job_three_times_then_stops(tmp_path):
    folder, _, config = _write_schedule_inputs(tmp_path)
    job = Schedule(name="broken", frequency="daily", at="09:00", folder=str(folder),
                   files=["absent.csv"], workflow=str(config))
    output = tmp_path / "out"
    now = datetime(2026, 2, 28, 10, 0, 0)
    tick([job], output, now)
    import sqlite3
    with sqlite3.connect(output / "history.sqlite") as db:
        assert db.execute("SELECT status, detail FROM history").fetchone()[0] == "failed"
    # Inside the backoff window nothing changes.
    tick([job], output, now + timedelta(minutes=5))
    with sqlite3.connect(output / "history.sqlite") as db:
        assert db.execute("SELECT detail FROM history").fetchone()[0].startswith("1 ")
    for minutes, attempt in ((20, 2), (40, 3)):
        tick([job], output, now + timedelta(minutes=minutes))
        with sqlite3.connect(output / "history.sqlite") as db:
            detail = db.execute("SELECT detail FROM history").fetchone()[0]
        assert detail.startswith(f"{attempt} ")
    tick([job], output, now + timedelta(minutes=90))
    with sqlite3.connect(output / "history.sqlite") as db:
        assert db.execute("SELECT detail FROM history").fetchone()[0].startswith("3 ")


def test_schedule_api_uses_configured_folders_and_blocks_duplicates(tmp_path, monkeypatch):
    folder, _, _ = _write_schedule_inputs(tmp_path)
    managed = tmp_path / "managed"
    monkeypatch.setenv("ROWVAULT_SCHEDULE_INPUT", str(folder))
    monkeypatch.setenv("ROWVAULT_SCHEDULE_OUTPUT", str(managed))
    client = TestClient(main.app)
    listing = client.get("/api/schedules/list").json()
    assert listing == {"enabled": True, "jobs": [], "history": []}
    payload = {
        "workflow": {"name": "Monthly check", "mappings": [{"key": "item"}],
                     "rules": [], "steps": [], "tolerance": "0", "days": 0},
        "frequency": "daily", "at": "09:00", "weekday": 0, "day": 1, "files": ["sample.csv"],
    }
    assert client.post("/api/schedules/save", json=payload).status_code == 200
    assert client.post("/api/schedules/save", json=payload).status_code == 409
    jobs = client.get("/api/schedules/list").json()["jobs"]
    assert jobs == [{"name": "Monthly check", "frequency": "daily", "at": "09:00"}]
    assert client.delete("/api/schedules/remove", params={"name": "Monthly check"}).status_code == 200
    assert client.get("/api/schedules/list").json()["jobs"] == []

    monkeypatch.setenv("ROWVAULT_SCHEDULE_INPUT", str(tmp_path / "missing"))
    assert client.post("/api/schedules/save", json=payload).status_code == 400
