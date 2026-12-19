"""Additional browser E2E coverage: search/filter, AI chat filter, validation, schedules, offline, restart."""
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


pytestmark = pytest.mark.skipif(not os.getenv("ROWVAULT_BROWSER"), reason="requires a running Next server")
URL = os.getenv("ROWVAULT_URL", "http://127.0.0.1:3001/demo")


@pytest.fixture(scope="module")
def app_server(tmp_path_factory):
    root = tmp_path_factory.mktemp("browser-e2e")
    outputs = root / "outputs"
    outputs.mkdir()
    schedule_input = root / "schedule-input"
    schedule_input.mkdir()
    (schedule_input / "left.csv").write_text("id,amount,currency\nA,0.10,USD\nB,2.32,USD\n", encoding="utf8")
    (schedule_input / "right.csv").write_text("ref,total,unit\nA,0.30,USD\nB,2.32,USD\n", encoding="utf8")
    env = {
        "ROWVAULT_SCHEDULE_INPUT": str(schedule_input),
        "ROWVAULT_SCHEDULE_OUTPUT": str(root / "scheduled"),
    }
    calls = []
    provider_meta = []

    def mock(request):
        payload = json.loads(request.content)
        calls.append(payload)
        question = json.loads(payload["messages"][-1]["content"]).get("question", "").lower().strip()
        if question in {"hi", "hello", "hey"}:
            content = "Hello from mocked Gemini. How can I help with your dataset?"
        elif "greater than 1" in question:
            content = json.dumps({"steps": [{"action": "filter_rows", "column": "amount", "op": "gt", "value": 1}]})
        elif "top" in question:
            content = json.dumps({"steps": [{"action": "sort_top_n", "column": "amount", "limit": 1}]})
        else:
            content = json.dumps({"steps": [{"action": "group_aggregate", "agg": "count"}]})
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})

    sdk = agent.OpenAI

    def fake_client(**kw):
        provider_meta.append({"base_url": kw.get("base_url"), "api_key": kw.get("api_key")})
        return sdk(**{**kw, "http_client": httpx.Client(transport=httpx.MockTransport(mock))})

    patches = [
        patch.object(main, "OUTPUT_DIR", outputs),
        patch("agent.OpenAI", side_effect=fake_client),
        patch("agent._env_gemini_key", return_value="mock-only-key-123456789"),
        patch.dict(os.environ, env),
    ]
    for item in patches:
        item.start()
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=8000, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    try:
        yield {"root": root, "calls": calls, "provider_meta": provider_meta}
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        for item in reversed(patches):
            item.stop()


@pytest.fixture(scope="module")
def browser(app_server):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel=os.environ.get("ROWVAULT_BROWSER_CHANNEL", "chrome"),
            args=["--no-proxy-server"], proxy={"server": "direct://"})
        yield browser
        browser.close()


def goto_ready(page):
    with page.expect_response(lambda response: "/api/datasets/history" in response.url, timeout=60000):
        page.goto(URL, timeout=120000)
    page.wait_for_timeout(400)


def open_page(browser):
    page = browser.new_page(viewport={"width": 1560, "height": 990})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(15000)
    return page, errors


def test_search_ai_filter_clean_and_restart_persistence(browser, app_server):
    page, errors = open_page(browser)
    goto_ready(page)
    raw = b"id,amount,currency\nA,0.10,USD\nA,0.10,USD\nB,2.32,USD\n"
    page.locator('label input[type="file"]').first.set_input_files(
        {"name": "persist.csv", "mimeType": "text/csv", "buffer": raw})
    expect(page.get_by_text("persist.csv loaded", exact=False).first).to_be_visible()
    tab = lambda name: page.get_by_role("tab", name=name, exact=True).click()
    button = lambda name: page.get_by_role("button", name=name, exact=True).click()

    tab("Data Grid")
    page.get_by_label("Search rows").fill("B")
    expect(page.locator('[id^="demo-row-"]')).to_have_count(1)
    expect(page.locator("#demo-row-0")).to_contain_text("B")
    page.get_by_label("Search rows").fill("")
    expect(page.locator('[id^="demo-row-"]')).to_have_count(3)

    page.locator('summary[aria-label^="Model provider"]').click()
    page.get_by_role("menuitemradio", name="Gemini - Headers Only").click()
    page.get_by_label("Ask RowVault about this dataset").fill("show rows where amount is greater than 1")
    page.get_by_label("Ask RowVault about this dataset").press("Enter")
    expect(page.get_by_role("dialog", name="Review AI request")).to_be_visible()
    button("Approve and send")
    expect(page.get_by_text("1 result rows.", exact=False).first).to_be_visible()
    assert len(app_server["calls"]) == 1

    page.once("dialog", lambda dialog: dialog.accept())
    button("Clean All Data")
    expect(page.get_by_text("Cleaning + analysis complete.", exact=False)).to_be_visible(timeout=45000)
    tab("Data Grid")
    expect(page.get_by_text("Cleaned records", exact=False)).to_be_visible()

    # Reload simulates closing and reopening the app: version head comes from persisted disk state.
    page.reload(timeout=120000)
    expect(page.get_by_label("Dataset version")).to_be_visible(timeout=30000)
    expect(page.get_by_label("Dataset version")).not_to_have_value("")
    tab("Data Grid")
    expect(page.get_by_text("Cleaned records", exact=False)).to_be_visible()
    assert not errors, errors
    page.close()


def test_gemini_selector_routes_greeting_to_provider(browser, app_server):
    page, errors = open_page(browser)
    goto_ready(page)
    page.locator('label input[type="file"]').first.set_input_files(
        {"name": "greet.csv", "mimeType": "text/csv", "buffer": b"id,amount\nA,10\nB,20\n"})
    expect(page.get_by_text("greet.csv loaded", exact=False).first).to_be_visible()
    page.locator('summary[aria-label^="Model provider"]').click()
    page.get_by_role("menuitemradio", name="Gemini - Headers Only").click()
    page.get_by_label("Ask RowVault about this dataset").fill("hi")
    page.get_by_label("Ask RowVault about this dataset").press("Enter")
    expect(page.get_by_role("dialog", name="Review AI request")).to_be_visible()
    page.get_by_role("button", name="Approve and send", exact=True).click()
    expect(page.get_by_text("Hello from mocked Gemini. How can I help with your dataset?", exact=True).first).to_be_visible()
    assert app_server["provider_meta"][-1]["base_url"] == agent.GEMINI_BASE_URL
    assert app_server["provider_meta"][-1]["api_key"] == "mock-only-key-123456789"
    assert json.loads(app_server["calls"][-1]["messages"][-1]["content"])["question"] == "hi"
    assert not errors, errors
    page.close()


def test_validation_and_schedule_controls(browser, app_server):
    page, errors = open_page(browser)
    goto_ready(page)
    tab = lambda name: page.get_by_role("tab", name=name, exact=True).click()
    button = lambda name: page.get_by_role("button", name=name, exact=True).click()
    tab("Reconcile")
    expect(page.locator("input[type=file][multiple]")).to_be_attached(timeout=15000)
    page.locator("input[type=file][multiple]").set_input_files([
        {"name": "val_messy.csv", "mimeType": "text/csv", "buffer": b"id,amount\nA,10\nB,\n"},
        {"name": "val_clean.csv", "mimeType": "text/csv", "buffer": b"ref,total\nA,10\nB,20\n"},
    ])
    expect(page.get_by_text("2. val_clean.csv")).to_be_visible()
    page.locator('label:has-text("val_clean.csv") input[type="checkbox"]').uncheck()
    fieldset = page.locator("fieldset").filter(has_text="1. val_messy.csv")
    fieldset.get_by_role("button", name="Add validation rule", exact=True).click()
    fieldset.get_by_label("Expected column").fill("amount")
    button("Run workflow")
    expect(page.get_by_text("1 validation issues", exact=True)).to_be_visible(timeout=30000)
    expect(page.get_by_text("File 1 · amount · required · 1")).to_be_visible()

    # Scheduling controls use the configured input folder and reject duplicates on the backend.
    page.locator("input[type=file][multiple]").set_input_files([
        {"name": "left.csv", "mimeType": "text/csv", "buffer": b"id,amount,currency\nA,0.10,USD\nB,2.32,USD\n"},
        {"name": "right.csv", "mimeType": "text/csv", "buffer": b"ref,total,unit\nA,0.30,USD\nB,2.32,USD\n"},
    ])
    expect(page.get_by_text("2. right.csv")).to_be_visible()
    page.locator("summary", has_text="Schedule and job history").click()
    expect(page.get_by_role("button", name="Save schedule", exact=True)).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())
    button("Save schedule")
    expect(page.get_by_text("Monthly reconciliation · daily · 09:00", exact=False)).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())
    button("Remove schedule")
    expect(page.get_by_text("Monthly reconciliation · daily · 09:00", exact=False)).to_have_count(0)
    expect(page.get_by_role("button", name="Refresh history", exact=True)).to_be_visible()
    assert not errors, errors
    page.close()


def test_offline_mode_blocks_external_requests(browser, app_server):
    context = browser.new_context(viewport={"width": 1560, "height": 990})
    page = context.new_page()
    errors = []
    external = []
    environment_injected = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route_handler(route):
        url = route.request.url
        if url.startswith(("http://127.0.0.1:", "http://localhost:", "data:", "blob:")):
            route.continue_()
        elif "gc.kis.v2.scr.kaspersky-labs.com" in url:
            environment_injected.append(url)
            route.abort()
        else:
            external.append(url)
            route.abort()

    page.route("**/*", route_handler)
    page.set_default_timeout(15000)
    goto_ready(page)
    page.get_by_label("Offline Mode", exact=True).check()
    expect(page.get_by_text("AI and external integrations disabled")).to_be_visible()
    page.locator('label input[type="file"]').first.set_input_files(
        {"name": "offline.csv", "mimeType": "text/csv", "buffer": b"id,amount\nA,5\nA,5\nB,7\n"})
    expect(page.get_by_text("offline.csv loaded", exact=False).first).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Clean All Data", exact=True).click()
    expect(page.get_by_text("Cleaning + analysis complete.", exact=False)).to_be_visible(timeout=45000)
    assert not errors, errors
    context.close()
    assert not external, f"Non-loopback requests observed in offline mode: {external}"
