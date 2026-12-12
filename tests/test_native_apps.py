"""Runtime inventory is read-only. All native activation calls are intercepted."""
import json
from pathlib import Path
import plistlib

import httpx
import pytest

from seymour import desktop, native_apps as apps
from seymour.app import app
from seymour.config import settings


@pytest.fixture
def launches(monkeypatch):
    calls = []

    async def run(*args):
        calls.append(args)
        return True

    monkeypatch.setattr(apps, "_run", run)
    monkeypatch.setattr(apps, "_cached", None)
    return calls


async def test_mac_vendor_and_path_only(monkeypatch, tmp_path, launches):
    monkeypatch.setattr(apps, "APPLICATIONS", tmp_path)
    monkeypatch.setattr(apps, "_platform", "darwin")
    bundle = tmp_path / "ChatGPT.app"
    path = bundle / "Contents" / "Info.plist"
    path.parent.mkdir(parents=True)
    path.write_bytes(plistlib.dumps({"CFBundlePackageType": "APPL", "CFBundleIdentifier": "other"}))
    assert not apps.installed("codex")
    path.write_bytes(plistlib.dumps({"CFBundlePackageType": "APPL", "CFBundleIdentifier": "com.openai.codex"}))
    info = await apps.inventory()
    assert info["codex"]["installed"] and not info["claude"]["installed"]
    assert not launches
    assert await apps.activate("codex", "open") == "requested"
    verify, activate = launches
    assert verify[:3] == ("/usr/bin/codesign", "--verify", "--strict")
    assert "2DC432GLL2" in verify[3] and "com.openai.codex" in verify[3]
    assert activate == ("/usr/bin/open", str(bundle))
    with pytest.raises(ValueError):
        await apps.activate("codex", "here")


async def test_rejected_signature(monkeypatch, launches):
    async def refuse(*args):
        launches.append(args)
        return False

    monkeypatch.setattr(apps, "_run", refuse)
    monkeypatch.setattr(apps, "_platform", "darwin")
    monkeypatch.setattr(apps, "installed", lambda name: Path("/Applications/Claude.app"))
    with pytest.raises(ValueError, match="signature"):
        await apps.activate("claude", "open")
    assert len(launches) == 1 and launches[0][0] == "/usr/bin/codesign"


async def test_hyprland_window(monkeypatch, launches):
    dispatch = []
    rows = [{"class": "claude-desktop", "address": "0xabc", "mapped": True, "workspace": {"id": 5},
             "title": "not exposed"},
            {"class": "codex-helper", "address": "0xc", "mapped": True, "workspace": {"id": 4}}]

    async def hypr(*args):
        if args == ("-j", "clients"):
            return json.dumps(rows)
        if args == ("-j", "activeworkspace"):
            return '{"id":3}'
        dispatch.append(args)
        return "ok"

    monkeypatch.setattr(desktop, "_hypr", hypr)
    monkeypatch.setattr(apps, "_platform", "linux")
    monkeypatch.setattr(settings, "desktop", True)
    monkeypatch.setattr(apps, "installed", lambda name: None)
    data = await apps.inventory()
    assert data["claude"]["bring"] and data["codex"]["workspace"] is None
    assert "0xabc" not in str(data) and "not exposed" not in str(data)
    assert await apps.activate("claude", "here") == "focused"
    assert dispatch == [("dispatch", "movetoworkspacesilent", "3,address:0xabc"),
                        ("dispatch", "focuswindow", "address:0xabc")]
    rows[0]["address"] = "0x1;bogus"
    with pytest.raises(ValueError):
        await apps.activate("claude", "here")
    assert not launches


async def test_activation_http(monkeypatch, launches):
    monkeypatch.setattr(apps, "_platform", "linux")
    monkeypatch.setattr(settings, "desktop", False)
    monkeypatch.setattr(apps, "installed", lambda name: Path("/usr/bin/chatgpt"))
    base = "http://127.0.0.1:8765"
    route = "/api/desk/apps/codex/open"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base) as c:
        assert (await c.post(route)).status_code == 403
        c.headers.update({"origin": base, "x-seymour-desk": "owner"})
        assert (await c.post(route, json={"prompt": "not allowed"})).status_code == 422
        assert (await c.post(route + "?path=other")).status_code == 422
        assert (await c.post("/api/desk/apps/browser/open")).status_code == 422
        assert (await c.post("/api/desk/apps/claude/type")).status_code == 422
        assert not launches
        assert (await c.post(route)).json() == {"status": "requested"}
        assert len(launches) == 1 and launches[0][-1] == "/usr/bin/chatgpt"
