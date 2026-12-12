"""End-to-end Desk check. Use existing headless Chromium. Never launches a provider."""

import asyncio
import os
import socket
import sys
import tempfile
from pathlib import Path

import uvicorn
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def check():
    from seymour import desk, runtime, native_apps
    from seymour.team import team
    from seymour.config import settings
    from seymour.app import app
    from seymour.engine.fake import FakeEngine
    from seymour.scheduler.core import Scheduler

    calls = []
    native = []
    team.folder = Path(os.environ["SEYMOUR_DATA_DIR"]) / "s"

    async def launch(name, action):
        native.append((name, action))
        return "requested"

    async def apps():
        return {key: dict(app=label, installed=True, workspace=None, bring=False)
                for key, label in [("claude", "Claude Desktop"), ("codex", "ChatGPT · Codex")]}

    native_apps.inventory = apps
    native_apps.activate = launch
    sample = "How should we test the cache when the theme changes?"
    replies = {
        "claude": "Check the **transition** between themes. Start with a warm cache, change the theme once and assert that the next frame uses the new palette.",
        "codex": "Add one regression test around the icon renderer. A stale entry should be easy to spot.\n\n```python\na = icon(\"moon\", night)\nb = icon(\"moon\", light)\nassert a != b\n```",
        "seymour": "Keep the icon fixed and vary only the theme. Include `theme.id` in the cache key so a change invalidates exactly the entries it needs.",
    }

    class Local(FakeEngine):
        async def _generate(self, req):
            words = iter(replies["seymour"].split(" "))
            async for _ in super()._generate(req):
                yield next(words, "") + " "

    async def answer(provider, prompt):
        calls.append((provider, prompt))
        await asyncio.sleep(.2)
        return replies[provider] if prompt == sample else "<script>throw 1</script>"

    desk._cli = answer
    desk.binary = lambda name: "/fake/" + name
    settings.desk_cloud = False
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        running = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if running.done():
                        await running
                        raise RuntimeError("Preview server did not start")
                    await asyncio.sleep(.05)
            engine = Local(tokens=32, delay=.02)
            runtime.engine = engine
            runtime.caps = await engine.capabilities()
            runtime.scheduler = Scheduler(engine, runtime.caps)
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                page = await browser.new_page(viewport={"width": 1320, "height": 810})
                page.set_default_timeout(5000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                await page.goto(url + "/#desk")
                await page.get_by_text("Local model ready").wait_for()
                assert await page.get_by_role("checkbox", name="Claude").is_disabled()
                await page.locator(".desk-apps .claude").wait_for()
                await page.screenshot(path=str(ROOT / "out/desk-local.png"))
                await page.locator(".desk-agents .claude").click()
                await page.get_by_text("Claude setup", exact=True).wait_for()
                await page.keyboard.press("Escape")
                settings.desk_cloud = True
                await page.reload()
                await page.get_by_text("Local model ready").wait_for()
                await page.screenshot(path=str(ROOT / "out/desk-empty.png"))
                assert await page.get_by_text("CLI found").count() == 2
                await page.get_by_text("Local model ready").click()
                await page.get_by_role("dialog", name="Local engine").wait_for()
                await page.keyboard.press("Escape")
                await page.get_by_title("Collapse sidebar").click()
                await page.get_by_title("Open sidebar").click()
                text = page.get_by_role("textbox", name="Task or handoff")
                await page.get_by_title("Review code").click()
                assert "Review the following code" in await text.input_value()
                await text.fill(sample)
                await page.get_by_role("checkbox", name="Claude").check()
                await page.get_by_role("checkbox", name="Codex").check()
                await page.get_by_role("button", name="Review & send").click()
                await page.screenshot(path=str(ROOT / "out/desk-review.png"))
                await page.get_by_text("Back to editing").click()
                assert not calls and not engine.served
                await page.get_by_role("button", name="Review & send").click()
                await page.get_by_text("Send to Claude + Seymour + Codex").click()
                await page.locator(".seymour .desk-actions").get_by_text("Follow up").wait_for()
                assert len(calls) == 2 and len(engine.served) == 1
                assert await page.locator(".desk-request").count() == 1
                assert await page.locator(".desk-author").count() == 3
                await page.screenshot(path=str(ROOT / "out/desk-turn.png"))
                await page.get_by_role("button", name="Compare side by side").click()
                await page.screenshot(path=str(ROOT / "out/desk-compare.png"))
                await page.locator(".desk-answer pre code").evaluate("el => el.textContent = 'x'.repeat(200)")
                assert await page.locator(".desk-answer pre").evaluate("e => e.scrollWidth <= e.clientWidth")
                await page.get_by_role("button", name="Show transcript").click()
                await page.keyboard.press("Control+k")
                await page.get_by_role("searchbox").fill("stale entry")
                await page.keyboard.press("Enter")
                await page.locator(".desk-recent .chosen").wait_for()
                await page.get_by_title("New task").click()
                await page.get_by_role("heading", name="What are we working on?").wait_for()

                async def viewport(width, height):
                    await page.set_viewport_size({"width": width, "height": height})
                    await page.wait_for_function(
                        "document.querySelector('.desk-side').hidden === (innerWidth <= 860)")
                    for selector in (".desk", ".desk-work", ".desk-input:visible", ".desk-row:visible", ".desk-bar"):
                        assert await page.locator(selector).evaluate(
                            "el => el.scrollWidth <= el.clientWidth"), (width, selector)

                for width in (320, 375, 430, 768, 862, 1024):
                    await viewport(width, 780)
                await viewport(390, 844)
                await page.screenshot(path=str(ROOT / "out/desk-narrow.png"))
                await page.get_by_title("Open sidebar").click()
                await page.get_by_title("All activity").click()
                await page.locator(".desk-request").wait_for()
                await page.screenshot(path=str(ROOT / "out/desk-phone.png"))
                await viewport(1320, 810)
                await page.locator(".codex .desk-actions").get_by_text("Seymour").click()
                assert "regression test" in await text.input_value()
                await page.get_by_role("button", name="Ask Seymour").click()
                await page.locator(".seymour .desk-actions").get_by_text("Follow up").nth(1).wait_for()
                assert len(calls) == 2 and len(engine.served) == 2
                await page.reload()
                await page.locator(".seymour .desk-actions").get_by_text("Follow up").nth(1).wait_for()
                await page.get_by_title("New task").click()
                await text.fill("Check that untrusted replies remain inert.")
                await page.get_by_role("checkbox", name="Seymour").uncheck()
                await page.get_by_role("checkbox", name="Claude").check()
                await text.press("Control+Enter")
                await page.get_by_text("Send to Claude", exact=True).click()
                await page.locator(".claude .desk-actions").get_by_text("Follow up").wait_for()
                assert not await page.locator(".desk-answer script").count()
                await page.get_by_title("New task").click()
                await text.fill("A cancellable request")
                await text.press("Control+Enter")
                await page.get_by_text("Stop", exact=True).click()
                await page.get_by_text("Edit & retry").click()
                assert await text.input_value() == "A cancellable request"
                await page.locator(".desk-links").get_by_text("Memory").click()
                await page.get_by_placeholder("Teach Seymour").fill("A jar of thyme")
                await page.get_by_role("button", name="Remember", exact=True).click()
                await page.get_by_role("button", name="Edit", exact=True).click()
                await page.get_by_role("textbox", name="Correct this memory").fill("A jar of rosemary")
                await page.get_by_text("Save correction").click()
                await page.get_by_text("A jar of rosemary").wait_for()
                await page.screenshot(path=str(ROOT / "out/desk-memory.png"))
                await page.locator(".nav-btn[data-view=chat]").click()
                await page.locator(".composer-card").wait_for()
                await page.locator(".chat-log .hero").wait_for()
                await page.screenshot(path=str(ROOT / "out/desk-chat.png"))
                await page.locator(".nav-btn[data-view=desk]").click()
                await page.get_by_text("Local model ready").wait_for()
                assert await text.input_value() == "A cancellable request"
                page.once("dialog", lambda dialog: asyncio.create_task(dialog.accept()))
                await page.get_by_title("Clear desk").click()
                await page.get_by_role("heading", name="What are we working on?").wait_for()
                assert not desk.history()
                await page.get_by_title("Team", exact=True).click()
                await page.get_by_role("button", name="Enable Team", exact=True).wait_for()
                await page.mouse.move(500, 15)
                await page.screenshot(path=str(ROOT / "out/desk-team-off.png"), animations="disabled")
                await page.get_by_role("button", name="Enable Team", exact=True).click()
                composer = page.get_by_role("textbox", name="Team message")
                await composer.fill("Suggest a single variable to change in this theme cache test.")
                await page.get_by_role("button", name="Ask locally").click()
                await page.get_by_text("Complete", exact=True).wait_for()
                await page.locator(".team-messages .desk-actions").get_by_text("Codex").click()
                assert "theme.id" in await composer.input_value()
                await page.get_by_text("Queue for review").click()
                await page.get_by_text("Review handoff").wait_for()
                assert team.tool("codex", "team_inbox", {})["untrusted_tasks"] == []
                await page.screenshot(path=str(ROOT / "out/desk-team.png"))
                await page.get_by_text("Review handoff").click()
                await page.screenshot(path=str(ROOT / "out/desk-team-review.png"))
                await page.get_by_text("Approve for Codex").click()
                await page.get_by_text("In app inbox").wait_for()
                tasks = team.tool("codex", "team_inbox", {})["untrusted_tasks"]
                assert len(tasks) == 1 and "theme.id" in tasks[0]["text"]
                await viewport(390, 844)
                await page.screenshot(path=str(ROOT / "out/desk-team-phone.png"))
                await viewport(1320, 810)
                page.once("dialog", lambda dialog: asyncio.create_task(dialog.accept()))
                await page.get_by_text("Turn off", exact=True).click()
                await page.get_by_role("button", name="Enable Team", exact=True).wait_for()
                assert not team.messages and not team.enabled
                await page.locator(".desk-apps .claude").click()
                await page.get_by_text("Open request accepted").wait_for()
                assert native == [("claude", "open")]
                assert not errors, errors
                print("PASS • review, handoff, comparison, search, mobile, retry, memory, Chat, history, native adapter, Team")
                await browser.close()
        finally:
            server.should_exit = True
            await running


if __name__ == "__main__":
    (ROOT / "out").mkdir(exist_ok=True)
    if sys.platform == "darwin":
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / "Library/Caches/ms-playwright"))
    elif sys.platform.startswith("linux"):
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as state:
        os.environ.update(SEYMOUR_DATA_DIR=state, SEYMOUR_MODELS_DIR=state,
                          SEYMOUR_MODEL_PATH=state + "/absent.gguf", SEYMOUR_DESKTOP="0",
                          SEYMOUR_EMBED_MODEL_PATH=state + "/absent-embed.gguf",
                          TMPDIR=state, HOME=state)
        asyncio.run(check())
