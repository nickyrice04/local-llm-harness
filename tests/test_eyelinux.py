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
