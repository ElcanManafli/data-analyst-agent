"""Bounded-memory workbooks and complete, machine-readable audit reports."""
import html
import json
from itertools import chain
from tempfile import TemporaryDirectory

import pandas as pd
import xlsxwriter

from backend.progress import checkpoint


def workbook(path, frames, summary, exceptions, audit, raw=False, records_columns=None):
    with TemporaryDirectory() as tmp:
        book = xlsxwriter.Workbook(path, {"constant_memory": True, "tmpdir": tmp,
            "strings_to_formulas": False, "strings_to_urls": False, "default_date_format": "yyyy-mm-dd hh:mm:ss"})

        def sheet(title, columns, rows):
            page = None
            columns = [str(c) for c in columns]
            if len(columns) > 16384 or any(len(c) > 32767 for c in columns):
                raise ValueError("Excel column limits exceeded.")
            for offset, row in enumerate(chain([None], rows)):
                if offset % 2048 == 0:
                    checkpoint("Exporting " + title, offset)
                if offset == 0 or (offset > 1 and (offset-1) % 1048575 == 0):
                    page = book.add_worksheet(title if not offset else f"{title} {1+(offset-1)//1048575}")
                    page.freeze_panes(1, 0)
                    page.write_row(0, 0, columns)
                if row is None:
                    continue
                values = []
                for v in row:
                    if isinstance(v, (list, dict)):
                        v = json.dumps(v, ensure_ascii=False, default=str)
                    if isinstance(v, str):
                        if len(v) > 32767:
                            raise ValueError("Text exceeds Excel cell limits. Split this group or column.")
                    elif pd.isna(v):
                        v = None
                    elif isinstance(v, int) and abs(v) >= 10**15:
                        v = str(v)
                    values.append(v)
                if page.write_row((offset-1) % 1048575 + 1, 0, values) != 0:
                    raise ValueError("Excel row could not be written.")

        def records(title, values, columns=None):
            columns = columns or list(dict.fromkeys(k for item in values for k in item)) or ["No exceptions"]
            sheet(title, columns, ([item.get(c) for c in columns] for item in values))

        try:
            records("Summary", summary)
            for i, frame in enumerate(frames):
                title = ("Original Data" if raw else "Cleaned Data") if i == 0 else f"Data {i+1}"
                sheet(title, frame.columns, frame.itertuples(index=False, name=None))
            records("Exceptions", exceptions, records_columns)
            records("Audit Log", audit)
            checkpoint("Finalizing workbook")
            book.close()
        finally:
            for page in book.worksheets():
                if page.row_data_fh and not page.row_data_fh.closed:
                    page.row_data_fh.close()


def export_report(folder, result, frames):
    folder.mkdir(parents=True, exist_ok=True)
    details = result["details"]
    exceptions = chain(result["validation"], (r for r in details if r["status"] != "matched"))
    summary = result["files"] + result["pairs"]
    workbook(folder / "report.xlsx", frames, summary, exceptions, result["audit"],
             records_columns=["file","column","issue","count","first_rows","pair","key","currency","status",
                              "baseline","comparison","difference"])
    with (folder / "audit.json").open("w", encoding="utf8") as out:
        base = {k:v for k,v in result.items() if k != "details"}
        out.write(json.dumps(base, ensure_ascii=False, default=str)[:-1] + ', "details":[')
        stream = getattr(details, "stream", None)
        if stream:
            stream.seek(0)
        for n, row in enumerate(stream if stream else details):
            if n % 4096 == 0:
                checkpoint("Exporting audit", n)
            if n:
                out.write(",")
            out.write(row if stream else json.dumps(row, ensure_ascii=False))
        out.write("]}")
    printable = json.dumps({"summary": summary, "validation": result["validation"], "audit": result["audit"]},
                           indent=2, ensure_ascii=False, default=str)
    (folder / "summary.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>RowVault audit</title><h1>RowVault audit</h1>'
        '<pre style="white-space:pre-wrap;overflow-wrap:anywhere">' + html.escape(printable) + '</pre>', encoding="utf8")
