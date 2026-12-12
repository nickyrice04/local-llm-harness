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
    from seymour import desk, runtime
    from seymour.config import settings
    from seymour.app import app
    from seymour.engine.fake import FakeEngine
    from seymour.scheduler.core import Scheduler

    calls = []

    async def answer(provider, prompt):
        calls.append((provider, prompt))
        await asyncio.sleep(.2)
        return "Fixture reply from " + provider + ". <script>throw 1</script>"

    desk._cli = answer
    desk.binary = lambda name: "/fake/" + name
    settings.desk_cloud = True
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
            engine = FakeEngine(tokens=25, delay=.03)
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
                await page.get_by_text("Ready when you are.").wait_for()
                await page.screenshot(path=str(ROOT / "out/desk-preview.png"))
                text = page.get_by_role("textbox", name="Task or handoff")
                await text.fill("Test task")
                await page.get_by_role("checkbox", name="Claude").check()
                await page.get_by_role("checkbox", name="Codex").check()
                await page.get_by_text("Review & send").click()
                await page.get_by_text("Back to editing").click()
                assert not calls and not engine.served
                await page.get_by_text("Review & send").click()
                await page.get_by_text("Send to Claude + Seymour + Codex").click()
                await page.locator(".seymour .desk-actions").get_by_text("Follow up").wait_for()
                assert len(calls) == 2 and len(engine.served) == 1
                await page.locator(".codex .desk-actions").get_by_text("→ Seymour").click()
                assert "Fixture reply from codex" in await text.input_value()
                await page.get_by_text("Ask Seymour").click()
                await page.locator(".seymour .desk-actions").get_by_text("Follow up").nth(1).wait_for()
                assert len(calls) == 2 and len(engine.served) == 2
                await page.reload()
                await page.locator(".seymour .desk-actions").get_by_text("Follow up").nth(1).wait_for()
                await page.locator(".desk-links").get_by_text("Memory").click()
                await page.get_by_placeholder("Teach Seymour").fill("A jar of thyme")
                await page.get_by_role("button", name="Remember", exact=True).click()
                await page.get_by_role("button", name="Edit", exact=True).click()
                await page.get_by_role("textbox", name="Correct this memory").fill("A jar of rosemary")
                await page.get_by_text("Save correction").click()
                await page.get_by_text("A jar of rosemary").wait_for()
                assert not errors, errors
                print("PASS • preview, review, cancellation, fan-out, edited handoff, reload, memory correction")
                await browser.close()
        finally:
            server.should_exit = True
            await running


if __name__ == "__main__":
    (ROOT / "out").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as state:
        os.environ.update(SEYMOUR_DATA_DIR=state, SEYMOUR_MODELS_DIR=state,
                          SEYMOUR_MODEL_PATH=state + "/absent.gguf", SEYMOUR_DESKTOP="0",
                          SEYMOUR_EMBED_MODEL_PATH=state + "/absent-embed.gguf",
                          TMPDIR=state, HOME=state)
        asyncio.run(check())
