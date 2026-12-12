#!/usr/bin/env python3
"""Build machine-local setup files. Never edit an app's installed configuration."""
import json
import os
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    os.umask(0o077)
    out = ROOT / "out/team"
    out.mkdir(parents=True, exist_ok=True)
    endpoint = str(ROOT / "out/team-run")
    if len(os.fsencode(endpoint + "/claude.sock")) >= 104:
        raise SystemExit("Use a shorter project path for the private sockets.")
    py = str(Path(sys.executable).absolute())
    script = ROOT / "scripts/team_mcp.py"
    def client(name, path):
        return {"command": py, "args": ["-I", "-B", path, name, endpoint]}
    entry = "server/team_mcp.py"
    manifest = dict(manifest_version="0.3", name="seymour-team", display_name="Seymour Team",
                    version="1.0.0", license="AGPL-3.0-or-later", author={"name": "Seymour contributors"},
                    description="Delegate short text tasks to local Seymour and exchange reviewed work with Codex.",
                    server=dict(type="python", entry_point=entry,
                                mcp_config=client("claude", "${__dirname}/" + entry)),
                    compatibility={"platforms": ["darwin", "linux"], "runtimes": {"python": ">=3.11"}})
    with zipfile.ZipFile(out / "seymour-team.mcpb", "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
        bundle.write(script, entry)
        bundle.write(ROOT / "LICENSE", "LICENSE")
    codex = client("codex", str(script))
    (out / "codex.toml").write_text("[mcp_servers.seymour_team]\ncommand = "
        + json.dumps(py, ensure_ascii=False) + "\nargs = "
        + json.dumps(codex["args"], ensure_ascii=False) + "\n")
    (out / "claude.json").write_text(json.dumps(
        {"mcpServers": {"seymour_team": client("claude", str(script))}}, indent=2) + "\n")
    print("Prepared local setup in out/team. No app or settings were changed.")


if __name__ == "__main__":
    main()
