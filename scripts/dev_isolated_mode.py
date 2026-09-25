"""Run a SECOND Seymour beside a running one, for UI work.

dev_setup_mode.py boots without weights, but it still shares ~/.seymour
with whatever Seymour is already running — and the shared database's
saved model choice makes the newcomer try to adopt the live engine at
boot (2026-09-16: the adoption handshake failed with a 422 and the
process died). This twin isolates everything: its own data directory
(~/.seymour-dev — persistent, so "does the theme survive a restart" can
actually be tested), no model, its own port (8000, not 8765). Chat
answers 503; views, theming, prefs and onboarding all work.
"""

import os
from pathlib import Path

import uvicorn

# Isolation: a separate database, workspace and uploads root. Set BEFORE
# seymour.config loads (uvicorn imports the app lazily, after this).
os.environ.setdefault("SEYMOUR_DATA_DIR", str(Path.home() / ".seymour-dev"))
# The nonexistent path IS the feature: app.py sees it missing and boots
# in setup mode instead of launching (or adopting) an engine.
os.environ["SEYMOUR_MODEL_PATH"] = "/nonexistent/setup-mode.gguf"
# Run from the repo root so static/ resolves, wherever we were launched.
os.chdir(Path(__file__).resolve().parent.parent)

# The port: the preview harness's assigned PORT first (autoPort — 8000 is
# taken by Docker's backend on this Mac, 2026-09-24), then the explicit
# override, then 8000. Loopback only; nothing needs a fixed number.
port = int(os.environ.get("PORT") or os.environ.get("SEYMOUR_DEV_PORT") or "8000")
uvicorn.run("seymour.app:app", host="127.0.0.1", port=port)
