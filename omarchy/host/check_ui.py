#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exercise the hosted Desk UI with synthetic data and no listening server."""
from pathlib import Path
import sys
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
STATIC = HERE.parents[1] / "static"
sys.path.insert(0, str(HERE))
from start import client

board = dict(turns=[], agents=dict(seymour="ready", codex="disabled", claude="disabled"),
             desktop=True, palette={}, pulse=dict(state="tea", mode="serial", slots=1, busy=0))
tasks = [
    dict(id=1, sender="codex", recipient="claude", status="returning", parent=None,
         text="Review the checklist.", answer=""),
    dict(id=2, sender="claude", recipient="codex", status="review", parent=1,
         is_reply=True, text="Add a keyboard check.", answer=""),
]
team = dict(enabled=True, agents=[], messages=tasks)
errors = []


def intercept(route):
    url = urlsplit(route.request.url)
    path = url.path
    if url.hostname == "desk.invalid" and path == "/api/prefs":
        return route.fulfill(json={"saved": True, "prefs": {}})
    if url.hostname == "desk.invalid" and path == "/api/team/2/approve" and route.request.method == "POST":
        tasks[0].update(status="done", answer=tasks[1]["text"])
        tasks[1].update(status="done")
        return route.fulfill(json=team)
    if url.hostname != "desk.invalid" or route.request.method != "GET":
        errors.append(route.request.method + " " + path)
        return route.abort()
    if path.startswith("/api/desk/"):
        errors.append(path)
        return route.abort()
    if path == "/api/status":
        return route.fulfill(json=dict(pulse=board["pulse"], capabilities=None,
                                       engine={}, scheduler={}, battery={}, system={}))
    if path.startswith("/api/"):
        return route.fulfill(json={"/api/desk": board, "/api/team": team,
                                   "/api/sessions": [], "/api/agent": {"tasks": []}}.get(path, {}))
    asset = (STATIC / (path.lstrip("/") or "index.html")).resolve()
    if asset.is_relative_to(STATIC) and asset.is_file():
        return route.fulfill(path=asset)
    return route.abort()


def check():
    with sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1320, "height": 810}, service_workers="block")
        page.set_default_timeout(4000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        for requested, keys in [(["desk"], []), (["codex", "desk"], ["Ctrl+3"]),
                                (["desk", "claude", "codex"], ["Ctrl+2", "Ctrl+3"])]:
            argv, env = client("desk", "synthetic", "/private-profile", requested)
            assert env["WAYLAND_DISPLAY"] == "synthetic-0"
            url = next(a.removeprefix("--app=") for a in argv if a.startswith("--app="))
            assert "synthetic" not in url
            page.goto(url.replace("127.0.0.1:8765", "desk.invalid"))
            page.get_by_text("Local model ready").wait_for()
            page.get_by_text("Host tabs", exact=True).wait_for()
            assert page.locator(".desk-apps kbd").all_text_contents() == keys
            assert not page.locator(".desk-apps button").count()
            assert not page.get_by_title("Windows", exact=True).is_visible()
        page.get_by_title("Team", exact=True).click()
        page.get_by_text("Reply awaiting review", exact=True).wait_for()
        pending = page.locator(".team-messages article").first
        assert not pending.locator("button").count()
        page.get_by_text("Review reply", exact=True).click()
        assert page.get_by_role("dialog").locator("pre").inner_text() == tasks[1]["text"]
        page.get_by_role("button", name="Approve for Codex app").click()
        page.get_by_text("Complete", exact=True).wait_for()
        assert pending.locator(".team-answer").inner_text() == tasks[1]["text"]
        assert page.locator(".team-messages article").count() == 1
        assert not errors, errors
        browser.close()
        print("PASS • hosted tab hints, no outer window controls, reviewed return")


if __name__ == "__main__":
    check()
