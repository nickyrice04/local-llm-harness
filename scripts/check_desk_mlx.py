"""Offline Desk acceptance check with a trusted local MLX checkpoint."""

import argparse
import asyncio
import json
import logging
import os
import socket
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def main():
    import httpx
    from seymour import runtime
    from seymour.app import app
    from seymour.config import settings

    logging.getLogger("httpx").setLevel(logging.WARNING)
    local = "http://127.0.0.1:8765"
    async with app.router.lifespan_context(app):
        assert not settings.desk_cloud and not settings.desktop
        assert runtime.engine and not runtime.engine.external
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=local,
                                     headers={"Origin": local, "X-Seymour-Desk": "owner"}) as c:
            passed = True
            for test, prompt, expected in [
                ("copy", "Reply only with the exact word: blue", "blue"),
                ("addition", "What is 17 + 25? Reply only with the number.", "42"),
                ("plus", "What is 17 plus 25? Give only the number.", "42"),
            ]:
                item = {"agents": ["seymour"], "prompt": prompt}
                response = await c.post("/api/desk", json=item)
                key, = response.raise_for_status().json()["ids"]
                async with asyncio.timeout(45):
                    while True:
                        board = (await c.get("/api/desk")).raise_for_status().json()
                        turn = board["turns"][-1]
                        assert turn["id"] == key
                        if turn["status"] != "running":
                            break
                        await asyncio.sleep(.05)
                ok = turn["status"] == "done" and turn["answer"] == expected
                print(json.dumps({"test": test, "temperature": settings.temperature,
                                  "engine": runtime.caps.engine_name, "mode": board["pulse"]["mode"],
                                  "slots": board["pulse"]["slots"], "status": turn["status"],
                                  "answer": turn["answer"][:80], "correct": ok,
                                  "elapsed_seconds": round(turn["finished"] - turn["started"], 3)}))
                passed &= ok
    if not passed:
        raise SystemExit("Desk completed the check but failed an exact answer.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--serve", action="store_true",
                        help="Serve an isolated, temporary Desk instead of testing answers.")
    args = parser.parse_args()
    model = args.model.resolve(strict=True)
    if not (model / "config.json").is_file() or not any(model.glob("*.safetensors")):
        raise SystemExit("Expected an existing MLX checkpoint directory.")
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    (ROOT / "out").mkdir(exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    # Keep every cache, the temporary SQLite database and logs apart from the user's state.
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as state:
        os.environ.clear()
        os.environ.update(PATH="/usr/bin:/bin", HOME=state, TMPDIR=state,
                          HF_HOME=state, HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                          TRANSFORMERS_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1",
                          XDG_CACHE_HOME=state, MPLCONFIGDIR=state, PYTHONNOUSERSITE="1",
                          SEYMOUR_DATA_DIR=state, SEYMOUR_MODELS_DIR=state,
                          SEYMOUR_EMBED_MODEL_PATH=state + "/absent.gguf",
                          SEYMOUR_MODEL_PATH=str(model), SEYMOUR_MLX_PORT=port,
                          SEYMOUR_HOST="127.0.0.1", SEYMOUR_LLAMA_HOST="127.0.0.1",
                          SEYMOUR_MLX_SERVER="mlx-lm", SEYMOUR_MAX_TOKENS="64",
                          SEYMOUR_TEMPERATURE="0", SEYMOUR_PORT="8765", SEYMOUR_DESKTOP="0", SEYMOUR_DESK_CLOUD="0")
        if args.serve:
            import uvicorn
            from fastapi import Request
            from fastapi.responses import JSONResponse
            from seymour.app import app

            @app.middleware("http")
            async def demo_only(request: Request, call_next):
                # No browser, search, downloads, workspace access, MCP or
                # autonomous jobs in this disposable Desk preview.
                path = request.url.path
                allowed = ("/api/desk", "/api/memories", "/api/prefs")
                if path.startswith("/api/") and not (
                    any(path == prefix or path.startswith(prefix + "/") for prefix in allowed)
                    or (request.method == "GET" and path in {
                        "/api/events", "/api/status", "/api/sessions", "/api/agent",
                        "/api/onboarding", "/api/models/local"})
                ):
                    return JSONResponse({"detail": "This preview supports only Desk and Memory."}, status_code=403)
                return await call_next(request)

            print("Temporary preview at http://127.0.0.1:8765/#desk · Ctrl+C clears its data", flush=True)
            uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
        else:
            asyncio.run(main())
