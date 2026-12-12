"""Checks for the Linux workspace boundary, independent of the host OS."""

import pytest

from seymour.tools import jobs, shell, paths


async def test_no_unsandboxed_fallback(monkeypatch):
    monkeypatch.setattr(shell, "SANDBOX_EXEC", "")
    monkeypatch.setattr(shell, "BWRAP", "")
    with pytest.raises(PermissionError):
        await shell.run("true")
    with pytest.raises(PermissionError):
        await shell._open_session("missing-sandbox")
    with pytest.raises(PermissionError):
        await jobs.start("true")


@pytest.mark.parametrize("job", [True, False])
def test_bwrap_arguments(monkeypatch, tmp_path, job):
    monkeypatch.setattr(shell, "SANDBOX_EXEC", "")
    monkeypatch.setattr(shell, "BWRAP", "/usr/bin/bwrap")
    command = ["/bin/sh", "-c", "echo hello"]
    argv = shell.confined(tmp_path, command, job=job)
    assert argv[:2] == ["/usr/bin/bwrap", "--unshare-all"]
    assert "--share-net" not in argv and argv.count("--bind") == 1
    assert argv[argv.index("--bind"):] == [
        "--bind", str(tmp_path), str(tmp_path), "--chdir", str(tmp_path), "--", *command]
    assert "/home" not in argv and "/run" not in argv


def test_cli_homes_are_private():
    for directory in (".codex", ".claude"):
        assert directory in paths.FORBIDDEN_ROOTS
        assert directory in shell.SECRET_HOME_DIRS


async def test_memory_correction_preserves_provenance_and_reindexes(monkeypatch):
    from seymour.db import init_db, SessionLocal, MemoryEntry
    from seymour.memory import store
    from seymour.routes.memory import correct, Correction
    from fastapi import HTTPException
    init_db()
    old = "Summer favourite is chrysanthemum iced tea"
    new = "On winter days I choose peppermint"
    mid = (await store.add_memory(old, "preference", "agent"))["id"]
    twin = (await store.add_memory("Museum closes on Tuesdays"))["id"]
    store.set_pinned(mid, True)
    store.increment_uses([mid])
    try:
        assert await correct(mid, Correction(previous=old, content=new)) == {"id": mid}
        item = next(x for x in store.list_memories() if x["id"] == mid)
        assert item["uses"] == 1 and item["pinned"]
        assert item["kind"] == "preference" and item["source"] == "agent"
        assert any(x["id"] == mid for x in await store.retrieve("peppermint"))
        for before, after, code in [(old, "stale", 409), (new, " ", 422),
                                    (new, "museum closes ON Tuesdays", 409)]:
            with pytest.raises(HTTPException) as exc:
                await correct(mid, Correction(previous=before, content=after))
            assert exc.value.status_code == code

        async def down(_):
            raise OSError

        monkeypatch.setattr(store.emb.active, "embed", down)
        assert await store.edit_memory(mid, "Blackcurrant", new) == "ok"
        with SessionLocal() as db:
            row = db.get(MemoryEntry, mid)
            assert row.embedding == "[]" and row.embedder == "none"
            assert row.content == "Blackcurrant"
    finally:
        for key in [mid, twin]:
            store.delete_memory(key)
    assert await store.edit_memory(mid, new, old) == "missing"
