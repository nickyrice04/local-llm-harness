"""Desk timer regression test. Run after npm run build with the local Playwright browser."""
import os
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"

# Count callbacks, including ones that run just to check whether the tab is hidden.
MOCKS = """
window.counts = [0, 0, 0];
const interval = window.setInterval;
window.setInterval = (callback, delay, ...args) => interval(() => {
  if (delay === 700) counts[0]++;
  if (delay === 8000) counts[1]++;
  callback(...args);
}, delay);
window.fetch = async url => {
  if (url === "/api/desk") {
    counts[2]++;
    return Response.json({agents:{claude:"disabled",seymour:"ready",codex:"disabled"},
      turns:[], pulse:{state:"tea", slots:1, busy:0}, palette:{}});
  }
  if (url === "/api/events") return new Promise(() => {});
  if (url === "/api/sessions" || url === "/api/gallery") return Response.json([]);
  return new Response("", {status:404});
};
window.hide = value => {
  Object.defineProperty(document, "hidden", {configurable:true, value});
  document.dispatchEvent(new Event("visibilitychange"));
};
window.motion = motion => {
  localStorage.setItem("seymour-prefs", JSON.stringify({motion}));
  window.dispatchEvent(new StorageEvent("storage", {key:"seymour-prefs"}));
};
"""


def check(browser):
    page = browser.new_page(reduced_motion="no-preference")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.clock.install(time="2026-01-01T00:00:00Z")
    page.clock.pause_at("2026-01-01T00:00:01Z")

    def offline(route):
        path = route.request.url.split("?")[0]
        if path == "http://localhost/":
            html = (STATIC / "index.html").read_text().replace(
                '<script src=', f'<script>{MOCKS}</script><script src=')
            route.fulfill(body=html, content_type="text/html")
        elif path in ("http://localhost/app.js", "http://localhost/styles.css"):
            route.fulfill(path=STATIC / path.split("/")[-1])
        else:
            route.abort()

    page.route("**/*", offline)
    page.goto("http://localhost/#desk")
    page.locator(".desk-live").wait_for()

    def system_motion(setting):
        page.evaluate("""() => {
          const pref = matchMedia("(prefers-reduced-motion: reduce)");
          window.changed = new Promise(done => pref.addEventListener("change", () => done(), {once:true}));
        }""")
        page.emulate_media(reduced_motion=setting)
        page.evaluate("changed")

    def expect(ms, expected):
        page.clock.run_for(ms)
        actual = page.evaluate("counts.splice(0, 3, 0, 0, 0)")
        assert actual == expected, (ms, actual, expected, errors)

    # Columns are frame callbacks, sync callbacks and board requests.
    expect(56_000, [0, 7, 8])
    page.evaluate("document.querySelector('.desk-live').click()")
    expect(1_500, [2, 0, 0])
    page.evaluate("hide(true)")
    expect(56_000, [0, 0, 0])
    page.evaluate("hide(false); hide(false)")
    expect(1_500, [2, 0, 1])
    page.evaluate("motion('reduced')")
    expect(1_500, [0, 0, 0])
    system_motion("reduce")
    page.evaluate("motion('full')")
    expect(1_500, [0, 0, 0])
    system_motion("no-preference")
    expect(1_500, [2, 0, 0])
    # The browser queues a close event. Let it run before advancing the clock.
    page.evaluate("""new Promise(done => {
      const dialog = document.querySelector('dialog[open]');
      dialog.addEventListener('close', () => done(), {once:true});
      dialog.close();
    })""")
    expect(2_500, [0, 1, 1])
    page.evaluate("document.querySelector('.desk-live').click()")
    page.evaluate("document.querySelector('.nav-btn[data-view=gallery]').click()")
    page.evaluate("hide(true); hide(false)")
    expect(8_500, [0, 0, 0])
    assert not errors, errors
    page.close()
    print("PASS • Desk idle, hidden, resumed, reduced motion, closed and unmounted")


if __name__ == "__main__":
    (ROOT / "out").mkdir(exist_ok=True)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    if sys.platform == "darwin":
        cache = Path.home() / "Library/Caches"
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as state:
        os.environ.update(TMPDIR=state, HOME=state)
        with sync_playwright() as playwright:
            check(playwright.chromium.launch(headless=True))
