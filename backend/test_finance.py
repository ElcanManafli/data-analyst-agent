from datetime import datetime
from decimal import Decimal
import os
import sqlite3

import pytest
from openpyxl import load_workbook

from backend.benchmark import benchmark
from backend.plans import Plan, provider_request
from backend.scheduler import Schedule, tick
from backend.storage import expire, remove_upload
from backend.workflows import Mapping, Rule, Workflow, money, run_workflow


@pytest.mark.parametrize(("text","separator","result"), [
    ("-1.234,50", ",", "-1234.50"), ("(1,234.50)", ".", "-1234.50"),
    ("0.000001", ".", "0.000001"), ("1,2.3", ".", None), ("", ".", None), ("N/A", ".", None),
])
def test_decimal(text, separator, result):
    assert money(text, separator) == (Decimal(result) if result else None)


def test_multiple_files_dates_and_duplicates(tmp_path):
    files = [tmp_path / f"{n}.csv" for n in range(3)]
    files[0].write_text("id;amount;date\nA;10,00;01/01/2026\nA;10,00;01/01/2026\nB;-5,02;01/02/2026\nC;0,10;01/03/2026\nD;;01/03/2026\nE;9,10;bad\nF;9,10;01/03/2026\n")
    files[1].write_text("id,amount,date\nA,10.00,2026-01-01\nB,-5.00,2026-02-02\nC,0.11,2026-03-02\nD,1,2026-03-01\nE,9.10,2026-03-01\nF,9.10,2026-03-03\n")
    files[2].write_bytes(files[1].read_bytes())
    base = Mapping(key="id", amount="amount", date="date", unit="AZN", separator=",", date_format="%d/%m/%Y")
    other = Mapping(key="id", amount="amount", date="date", unit="AZN")
    workflow = Workflow(name="review", mappings=[base,other,other], tolerance="0.01", days=1)
    result, _ = run_workflow(files, workflow)
    assert len(result["pairs"]) == 2
    for pair in result["pairs"]:
        assert pair["counts"] == {"ambiguous duplicate":1, "amount mismatch":1, "matched":1,
                                   "invalid amount":1, "invalid date":1, "date mismatch":1}
        assert pair["totals"] == [{"currency":"AZN","net":"0.02","absolute":"0.02"}]


def test_validation_and_missing_columns(tmp_path):
    source = tmp_path / "one.csv"
    source.write_text("key,quantity\n1,10\n1,text\n3,\n")
    rules = [Rule(kind="exists", column="unknown"), Rule(kind="required", column="quantity"),
             Rule(kind="unique", column="key"), Rule(kind="range", column="quantity", low="0", high="10")]
    wf = Workflow(name="validation", mappings=[Mapping()], rules=rules)
    report, _ = run_workflow([source], wf)
    assert [v["count"] for v in report["validation"]] == [1,1,2,2]
    second = tmp_path / "two.csv"
    second.write_bytes(source.read_bytes())
    with pytest.raises(ValueError, match="Missing mapped"):
        run_workflow([source,second], Workflow(name="invalid", mappings=[Mapping(key="absent")]*2))


def test_schedules_and_failure_history(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    path = folder / "sample.csv"
    raw = b"item,price\n A ,3\nB,5\n"
    path.write_bytes(raw)
    plan = Plan.model_validate({"steps":[{"action":"trim_whitespace"}]})
    workflow = Workflow(name="trim",mappings=[Mapping()],steps=[plan])
    config = tmp_path / "workflow.json"
    config.write_text(workflow.model_dump_json())
    daily = Schedule(name="daily",frequency="daily",at="09:00",folder=str(folder),
                     files=["sample.csv"],workflow=str(config))
    weekly = daily.model_copy(update={"name":"weekly","frequency":"weekly","weekday":5,"files":["absent.csv"]})
    monthly = daily.model_copy(update={"name":"monthly","frequency":"monthly","day":31})
    now = datetime(2026,2,28,10)
    assert monthly.due(now) and weekly.due(now)
    assert not daily.due(now.replace(hour=8))
    output = tmp_path / "results"
    for _ in range(2):
        tick([daily, weekly, monthly],output,now)
    db = sqlite3.connect(output / "history.sqlite")
    assert db.execute("SELECT status, count(*) FROM history GROUP BY status ORDER BY status").fetchall() == [("complete",2),("failed",1)]
    db.close()
    assert path.read_bytes() == raw
    assert load_workbook(next(output.glob("*/report.xlsx")))["Cleaned Data"]["A2"].value == "A"


def test_offline_and_pii(tmp_path, monkeypatch):
    source = tmp_path / "one.csv"
    source.write_text("id,amount\n1,10\n")
    monkeypatch.setenv("ROWVAULT_OFFLINE","1")
    with pytest.raises(ValueError,match="offline"):
        provider_request("count",source,"gemini")
    monkeypatch.delenv("ROWVAULT_OFFLINE")
    with pytest.raises(ValueError,match="PII"):
        provider_request("Show user@example.com",source,"gemini")


def test_cleanup(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    source = root / "0123456789_data.csv"
    source.write_text("id\n1")
    unrelated = root / "keep.csv"
    unrelated.write_text("id\n1")
    os.utime(source, (0,0))
    expire(tmp_path,0)
    assert source.exists()
    expire(tmp_path,1)
    assert not source.exists()
    with pytest.raises(ValueError):
        remove_upload(tmp_path,unrelated)
    assert unrelated.exists()


def test_large_csv():
    benchmark(10000)
