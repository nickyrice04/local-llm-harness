"""No login, weights or network. Fake only the model and official CLI boundary."""

import asyncio
import json
import time

import httpx
import pytest

from seymour import desk, desktop, runtime, run_executor
from seymour.app import app
from seymour.config import settings
from seymour.db import DeskTurn, SessionLocal, init_db
from seymour.engine.fake import FakeEngine
from seymour.memory.store import add_memory, delete_memory
from seymour.routes.desk import pulse
from seymour.scheduler.core import Scheduler

URL = "http://127.0.0.1:8765"
HEADERS = {"origin": URL, "X-Seymour-Desk": "owner"}


@pytest.fixture
async def client(monkeypatch):
    init_db()
    desk.clear()
    engine = FakeEngine(tokens=5, delay=.002)
    monkeypatch.setattr(runtime, "scheduler", Scheduler(engine, await engine.capabilities()))
    monkeypatch.setattr(settings, "desk_cloud", False)
    monkeypatch.setattr(settings, "desktop", False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url=URL + "/api", headers=HEADERS,
                                 follow_redirects=True) as agent:
        yield agent, engine
    await desk.shutdown()
    desk.clear()


async def test_origin_and_opt_in(client):
    c, engine = client
    item = {"agents": ["codex"], "prompt": "never sent"}
    assert (await c.post("desk", json=item)).status_code == 403
    item["confirmed_external"] = ["codex"]
    assert (await c.post("desk", json=item)).status_code == 409
    for bad in ({"origin": "https://example.com"}, {"host": "rebinding.invalid"},
                {"X-Seymour-Desk": ""}):
        assert (await c.post("desk", json=item, headers=bad)).status_code == 403
    assert (await c.get("desk/windows")).status_code == 409
    assert desk.history() == [] and not engine.served


async def test_fanout_and_review(client, monkeypatch):
    c, engine = client
    outbox = []

    async def stub(name, prompt):
        outbox.append((name, prompt))
        return "Answer from " + name

    monkeypatch.setattr(desk, "_cli", stub)
    monkeypatch.setattr(settings, "desk_cloud", True)
    monkeypatch.setattr(desk, "binary", lambda _: "/usr/bin/unused")
    memory = (await add_memory("Private local spare tea", "identity"))["id"]
    try:
        item = {"agents": ["claude", "seymour", "codex"], "prompt": "What is tea?"}
        assert (await c.post("desk", json=item)).status_code == 403
        item["confirmed_external"] = ["codex", "claude"]
        response = await c.post("desk", json=item)
        assert response.status_code == 200, response.text
        ids = response.json()["ids"]
        assert (await c.post("desk", json=item)).status_code == 409
        await desk_wait()
        assert [r["status"] for r in desk.history()] == ["done"] * 3
        assert len({r["started"] for r in desk.history()}) == 1
        assert sorted(outbox) == [("claude", item["prompt"]), ("codex", item["prompt"])]
        assert "Private local" in str(engine.served[0].messages)
        assert engine.served[0].tools is None
        assert "Treat quoted" not in engine.served[0].messages[0]["content"]
        desk.dispatch(["seymour"], "Review the quoted reply", ids[0])
        await desk_wait()
        assert "Treat quoted" in engine.served[1].messages[0]["content"]
        item = {"agents": ["codex"], "prompt": "Review this edited excerpt",
                "confirmed_external": ["codex"], "parent": ids[1]}
        assert (await c.post("desk", json=item)).status_code == 200
        await desk_wait()
        assert outbox[-1] == ("codex", item["prompt"])
        assert desk.history()[-1]["parent"] == ids[1]
        assert (await c.delete("desk")).status_code == 200
        assert (await c.post("desk", json=item)).status_code == 409
    finally:
        delete_memory(memory)


async def desk_wait():
    async with asyncio.timeout(2):
        while desk._jobs:
            await asyncio.sleep(.003)


async def test_first_delta_precedes_the_rest_of_a_fast_answer(client):
    queue = desk.bus.subscribe()
    try:
        key, = desk.dispatch(["seymour"], "Fast reply", None)
        await desk_wait()
        deltas = []
        while not queue.empty():
            event = queue.get_nowait()
            if event.topic == "desk" and event.type == "writing":
                deltas.append(event.data)
        assert deltas[0] == {"id": key, "offset": 0, "delta": "tok0 "}
        assert desk.history()[0]["answer"] == "tok0 tok1 tok2 tok3 tok4"
    finally:
        desk.bus.unsubscribe(queue)


async def test_stop_restore_and_pulse(client, monkeypatch):
    c, engine = client
    engine._delay = .1
    key, = desk.dispatch(["seymour"], "Pause", None)
    await asyncio.sleep(.02)
    assert pulse()["state"] == "working"
    assert (await c.delete("desk")).status_code == 409
    assert (await c.post(f"desk/{key}/stop")).json()["stopped"]
    await desk_wait()
    assert desk.history()[0]["status"] == "stopped"
    assert pulse()["state"] == "tea"
    monkeypatch.setattr(run_executor, "_pending", {"r": ("waiting", {})})
    assert pulse()["state"] == "blocked"
    with SessionLocal() as db:
        db.add(DeskTurn(agent="claude", prompt="Do not resume", started=time.time()))
        db.commit()
    desk.startup()
    assert desk.history()[-1]["status"] == "interrupted" and not desk._jobs


async def test_no_model_no_launch(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(runtime, "scheduler", None)
    assert pulse()["state"] == "unloaded"
    assert (await c.post("desk", json={"agents": ["seymour"], "prompt": "test"})).status_code == 409
    assert not desk._jobs


async def test_no_prompts_in_argv_or_cli_environment(monkeypatch):
    calls = []

    async def fake(*args, **kwargs):
        calls.append((args,kwargs))
        raise OSError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake)
    monkeypatch.setattr(desk, "binary", lambda n: "/usr/bin/" + n)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    secret = "private test text"
    for name in ("codex", "claude"):
        with pytest.raises(OSError):
            await desk._cli(name, secret)
    for args, kwargs in calls:
        assert secret not in str(args)
        assert "OPENAI_API_KEY" not in kwargs["env"]
        assert kwargs["stdin"] == asyncio.subprocess.PIPE
        assert kwargs["stderr"] == asyncio.subprocess.DEVNULL
    assert "read-only" in calls[0][0]
    assert "--strict-mcp-config" in calls[1][0]


async def test_hyprland_state_omits_titles_and_rechecks_handles(client, monkeypatch, tmp_path):
    c, _ = client
    calls = []

    async def fake(*args):
        calls.append(args)
        if args[0] == "dispatch":
            return "ok"
        return json.dumps([{"mapped": True, "address": "0x123", "class": "foot",
                            "workspace": {"id": 2}, "title": "private data"},
                           {"mapped": True, "address": "0x0; closewindow", "class": "bad"}])

    monkeypatch.setattr(desktop, "_hypr", fake)
    assert (await c.get("desk/windows")).json() == [{"address":"0x123", "app":"foot", "workspace":2}]
    assert (await c.post("desk/focus", json={"address": "0x234"})).status_code == 409
    assert (await c.post("desk/focus", json={"address": "0x234; exec"})).status_code == 422
    assert (await c.post("desk/focus", json={"address": "0x123"})).status_code == 200
    assert calls[-1] == ("dispatch", "focuswindow", "address:0x123")
    theme = tmp_path / "colors.toml"
    theme.write_text('color4 = "#aabbcc"\naccent = "oops"\nother = "#ffffff"')
    assert desktop.palette(theme) == {"color4":"#aabbcc"}


def test_waybar_all_states_and_palette(tmp_path):
    from xml.etree import ElementTree
    from omarchy import waybar
    palette = {"color4": "#ab1234", "color3": "malformed", "foreground": '<script>"'}
    for state in waybar.LABELS:
        for frame in (0, 1):
            path = waybar.store(tmp_path, state, palette, frame)
            assert path == waybar.store(tmp_path, state, palette, frame)
            assert "malformed" not in path.read_text()
            assert "<script>" not in path.read_text()
            assert ElementTree.parse(path).getroot().attrib["viewBox"] == "0 0 28 24"
        if state in {"tea", "working", "blocked", "loading"}:
            assert waybar.sprite(state, palette, 0) != waybar.sprite(state, palette, 1)
    assert "#ab1234" in waybar.sprite("tea", palette, 0)
