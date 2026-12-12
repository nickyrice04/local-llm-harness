"""Run real stdio clients and a loopback ASGI owner. No account, cloud or config writes."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
import tempfile

import httpx
import pytest

from seymour import runtime, tools
from seymour.app import app
from seymour.engine.fake import FakeEngine
from seymour.scheduler.core import Scheduler
from seymour.team import Team, team
from seymour.tools import context

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8765"
HEADERS = {"Origin": URL, "X-Seymour-Desk": "owner"}


@pytest.fixture
async def service(monkeypatch):
    model = FakeEngine(tokens=3, delay=.001)
    caps = await model.capabilities()
    for name, value in dict(engine=model, caps=caps, scheduler=Scheduler(model, caps)).items():
        monkeypatch.setattr(runtime, name, value)
    (ROOT/"out").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/"out") as path:
        monkeypatch.setattr(team, "folder", Path(path))
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=URL,
                                         headers=HEADERS) as client:
                yield client, model
        finally:
            await team.close()


@asynccontextmanager
async def bridge(name):
    p = await asyncio.create_subprocess_exec(sys.executable, "-I", "-B", str(ROOT/"scripts/team_mcp.py"),
            name, str(team.folder), stdin=-1, stdout=-1, stderr=-1)
    n = 0
    async def rpc(method, params=None, notify=False):
        nonlocal n
        n += 1
        row = dict(jsonrpc="2.0", method=method, params=params or {})
        if not notify:
            row.update(id=n)
        p.stdin.write(json.dumps(row).encode() + b"\n")
        await p.stdin.drain()
        if notify:
            return
        reply = json.loads(await asyncio.wait_for(p.stdout.readline(), 4))
        assert reply["id"] == n
        return reply
    async def call(tool, fail=False, **kwargs):
        result = (await rpc("tools/call", {"name": tool, "arguments": kwargs}))["result"]
        assert result["isError"] is fail
        if not fail:
            return json.loads(result["content"][0]["text"])
    try:
        assert "error" in await rpc("tools/list")
        first = (await rpc("initialize", {"protocolVersion": "2025-06-18"}))["result"]
        assert first["protocolVersion"] == "2025-06-18" and "Seymour" in first["instructions"]
        await rpc("notifications/initialized", notify=True)
        assert len((await rpc("tools/list"))["result"]["tools"]) == 5
        assert "error" in await rpc("tools/call", {"name": "approve", "arguments": {}})
        yield call
    finally:
        p.stdin.close()
        await asyncio.wait_for(p.wait(), 4)
        assert not (await p.stderr.read()) and p.returncode == 0


async def test_local_isolated_and_reviewed(service):
    c, model = service
    assert not (await c.get("/api/team")).json()["enabled"]
    for h in ({"Origin": "https://elsewhere.invalid"}, {"X-Seymour-Desk": ""}, {"Host":"bad.invalid"}):
        assert (await c.post("/api/team/enable", headers=h)).status_code == 403
    assert (await c.post("/api/team/enable")).json()["enabled"]
    assert (team.folder/"claude.sock").stat().st_mode & 0o777 == 0o600
    async with bridge("claude") as claude, bridge("codex") as codex:
        directory = await codex("team_directory")
        assert len(directory["agents"]) == 3 and all(a["connected"] for a in directory["agents"])
        task = await claude("team_delegate", recipient="seymour", text="List three kinds of tea.")
        assert task["status"] == "running"
        await asyncio.gather(*team.tasks.values())
        assert (await claude("team_result", **{"id": task["id"]}))["untrusted_answer"]
        await codex("team_result", id=task["id"], fail=True)
        assert len(model.served) == 1 and len(model.served[0].messages) == 2
        assert model.served[0].tools is None and model.served[0].cache_key is None
        await claude("team_delegate", recipient="claude", text="wrong", fail=True)
        await claude("team_delegate", recipient="codex", text="no", sender="owner", fail=True)
        row = await codex("team_delegate", recipient="claude", text="Review this line.")
        key = row["id"]
        assert row["status"] == "review"
        assert not (await claude("team_inbox"))["untrusted_tasks"]
        await claude("team_reply", id=key, text="too early", fail=True)
        assert (await c.post(f"/api/team/{key}/approve")).status_code == 200
        assert (await c.post(f"/api/team/{key}/approve")).status_code == 409
        assert (await claude("team_inbox"))["untrusted_tasks"] == [
            dict(id=key, sender="codex", text="Review this line.")]
        await codex("team_reply", id=key, text="spoof", fail=True)
        result = await claude("team_reply", id=key, text="🫖 Looks good")
        assert result["status"] == "review"
        assert not (await codex("team_inbox"))["untrusted_tasks"]
        assert await codex("team_result", id=key) == dict(status="returning", untrusted_answer=None)
        await c.post("/api/team/%d/approve" % result["id"])
        assert not (await codex("team_inbox"))["untrusted_tasks"]
        assert await codex("team_result", id=key) == dict(status="done", untrusted_answer="🫖 Looks good")
        await codex("team_reply", id=result["id"], text="no loop", fail=True)
        async with asyncio.timeout(2):
            assert (await c.post("/api/team/disable")).json()["messages"] == []
        assert not (team.folder/"codex.sock").exists()
        await codex("team_directory", fail=True)


async def test_owner_and_seymour(service):
    c, _ = service
    msg = {"recipient": "claude", "text": "A"*4000}
    assert (await c.post("/api/team", json=msg)).status_code == 409
    await c.post("/api/team/enable")
    assert (await c.post("/api/team", json=dict(msg, sender="seymour"))).status_code == 422
    first = (await c.post("/api/team", json=msg)).json()["messages"][0]
    assert (await c.post("/api/team/%d/cancel" % first["id"])).status_code == 200
    assert (await c.post("/api/team/%d/approve" % first["id"])).status_code == 409
    assert "Seymour" in await tools.execute("team_directory", {})
    token = context.permission.set("read")
    try:
        assert (await tools.execute("team_delegate", msg)).startswith("Refused:")
        context.permission.set("workspace_write")
        row = json.loads(await tools.execute("team_delegate", msg))
        assert row["status"] == "review"
        team.approve(row["id"])
        team.tool("claude", "team_reply", dict(id=row["id"], text="check this"))
        data = await tools.execute("team_result", {"id": str(row["id"])})
        assert json.loads(data)["untrusted_answer"] == "check this"
    finally:
        context.permission.reset(token)
    for text in ("", " ", "a"*4001, "\0", "\ud800"):
        with pytest.raises(ValueError):
            team.submit("owner", "claude", text)
    task = team.submit("owner", "seymour", "draft")
    team.cancel(task["id"])
    await asyncio.gather(*team.tasks.values(), return_exceptions=True)
    assert task["status"] == "cancelled"
    await team.close()
    await team.start()
    with pytest.raises(ValueError):
        team.approve(first["id"])


async def test_lock_and_unexpected_files(service):
    await team.start()
    other = Team(team.folder)
    with pytest.raises(OSError):
        await other.start()
    await team.close()
    path = team.folder / "codex.sock"
    path.write_text("unrelated")
    with pytest.raises(ValueError):
        await other.start()
    assert path.read_text() == "unrelated" and not other.enabled
    assert not (team.folder / "claude.sock").exists()


async def test_disallow_external_and_flood(service, monkeypatch):
    await team.start()
    monkeypatch.setattr(runtime.engine, "external", True, raising=False)
    with pytest.raises(ValueError):
        team.submit("claude", "seymour", "private")
    for _ in range(100):
        team.submit("owner", "codex", "draft")
    with pytest.raises(ValueError):
        team.submit("owner", "claude", "overflow")

async def test_pages_and_reconnect(service):
    await team.start()
    async with bridge("codex") as codex:
        await team.close()
        await team.start()
        keys = [team.submit("owner", "codex", f"check {i}")["id"] for i in range(6)]
        for key in keys:
            team.approve(key)
        page = await codex("team_inbox")
        assert [row["id"] for row in page["untrusted_tasks"]] == keys[:4]
        page = await codex("team_inbox", after=page["next_after"])
        assert [row["id"] for row in page["untrusted_tasks"]] == keys[4:]
        assert page["next_after"] is None
        await codex("team_inbox", after=True, fail=True)
        await team.close()
        await team.start()
        await codex("team_delegate", recipient="claude", text="No replay", fail=True)
        assert team.messages == {}
        assert (await codex("team_directory"))["agents"][2]["connected"]


async def test_reserved_reply_and_rejection(service):
    await team.start()
    key = team.submit("claude", "codex", "Check this.")["id"]
    team.approve(key)
    for _ in range(98):
        team.submit("owner", "claude", "draft")
    with pytest.raises(ValueError):
        team.submit("owner", "claude", "overflow")
    result = team.tool("codex", "team_reply", dict(id=key, text="Do not release"))
    team.cancel(result["id"])
    with pytest.raises(ValueError):
        team.approve(result["id"])
    assert team.tool("claude", "team_result", dict(id=key)) == dict(status="cancelled", untrusted_answer=None)
