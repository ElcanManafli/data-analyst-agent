"""Run against RowVault Next dev on 127.0.0.1:3001. Backend is temporary."""
import json
import os
import threading
import time
from unittest.mock import patch

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright, expect

import agent
from backend import main
from backend import test_demo_workflows as fixtures


pytestmark = pytest.mark.skipif(not os.getenv("ROWVAULT_BROWSER"), reason="requires a running Next server")


@pytest.fixture(scope="module")
def workspace():
    case = fixtures.DemoWorkflows("test_csv_then_excel")
    case.setUp()
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=8000, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    calls = []
    errors = []
    external = []
    sdk = agent.OpenAI

    def mock(request):
        calls.append(json.loads(request.content))
        plan = {"steps": [{"action": "group_aggregate", "agg": "count"}]}
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps(plan)}}]})

    def client(**kw):
        return sdk(**{**kw, "http_client": httpx.Client(transport=httpx.MockTransport(mock))})

    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        with sync_playwright() as pw, patch("agent.OpenAI", side_effect=client), patch("agent._env_gemini_key", return_value="mock-only-key-123456789"):
            browser = pw.chromium.launch(channel=os.environ.get("ROWVAULT_BROWSER", "chrome"))
            page = browser.new_page(viewport={"width": 1560, "height": 990})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(15000)
            response = page.goto(os.getenv("ROWVAULT_URL","http://127.0.0.1:3001/demo"), timeout=120000)
            assert "content-security-policy" in response.headers
            raw = b"id,amount,currency\nA,0.10,USD\nB,2.32,USD\nB,2.32,USD\n"
            page.locator('input[type="file"]').last.wait_for(state="attached")
            page.locator('label input[type="file"]').first.set_input_files({"name":"bank.csv","mimeType":"text/csv","buffer":raw})
            expect(page.get_by_text("bank.csv loaded", exact=False).first).to_be_visible()
            tab = lambda name: page.get_by_role("tab", name=name, exact=True).click()
            button = lambda name: page.get_by_role("button", name=name, exact=True).click()
            tab("Outputs")
            with page.expect_download() as file:
                button("Download original")
            assert file.value.path().read_bytes() == raw
            page.locator('summary[aria-label^="Model provider"]').click()
            page.get_by_role("menuitemradio", name="Gemini - Headers Only").click()
            button("Calculate KPIs")
            expect(page.get_by_role("dialog", name="Review AI request")).to_be_visible()
            assert not calls
            button("Cancel")
            assert not calls
            button("Calculate KPIs")
            button("Approve and send")
            expect(page.get_by_text("Export plan, results and audit")).to_be_visible()
            tab("Data Audit")
            expect(page.get_by_text("No audit entries yet.", exact=False)).to_be_visible()
            tab("Data Sent to Gemini")
            expect(page.get_by_text("Exact outbound JSON", exact=True)).to_be_visible()
            assert json.loads(page.locator("pre code").last.inner_text()) == calls[0]
            page.on("dialog", lambda d: d.accept())
            page.get_by_label("Offline Mode", exact=True).check()
            page.on("request", lambda request: external.append(request.url.split("/")[2]) if not request.url.startswith(("http://127.0.0.1:", "data:", "blob:")) else None)
            button("Clean All Data")
            expect(page.get_by_text("Cleaning + analysis complete.", exact=False)).to_be_visible(timeout=45000)
            tab("Data Audit")
            expect(page.get_by_text("Rows removed · 1")).to_be_visible()
            tab("Outputs")
            with page.expect_download() as cleaned:
                button("Download Dataset - XLSX")
            from openpyxl import load_workbook
            with cleaned.value.path().open("rb") as handle:
                workbook = load_workbook(handle)
                assert workbook["Cleaned Data"].max_row == 3
                assert workbook["Audit Log"].max_row >= 2
            button("Restore previous version")
            expect(page.get_by_text("Previous dataset version restored.")).to_be_visible()
            tab("Reconcile")
            page.locator('input[multiple]').set_input_files([
                {"name": "left.csv","mimeType":"text/csv","buffer":raw},
                {"name": "right.csv","mimeType":"text/csv","buffer":b"ref,total,currency\nA,0.30,USD\nB,2.32,USD\n"}])
            expect(page.get_by_text("2. right.csv")).to_be_visible()
            button("Save workflow")
            button("Run saved")
            expect(page.get_by_text("USD · Net 0.20", exact=False)).to_be_visible()
            button("Delete upload")
            expect(page.get_by_text("Upload and derived reports deleted.")).to_be_visible()
            assert len(calls) == 1
            browser.close()
            return errors, external
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        case.doCleanups()

def test_workspace(workspace):
    errors, _ = workspace
    assert not errors, errors


def test_browser_wide_offline(workspace):
    _, external = workspace
    assert not external, f"Browser-wide offline check observed these hosts: {sorted(set(external))}"
