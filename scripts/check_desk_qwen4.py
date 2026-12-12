"""Serve a disposable, text-only Seymour Desk with one trusted Eyelinux Qwen4 decoder."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from seymour.engine.adapter import EngineAdapter, EngineCapabilities, GenerationStats

MODEL_ID = "Qwen4 35B"
CONTEXT = 2048
MAX_REPLY = 256


def validate(decoder, model):
    """Keep the trusted Python source and untrusted data in separate directories."""
    if decoder == model or decoder in model.parents or model in decoder.parents:
        raise ValueError("Use separate, non-nested decoder and model directories")
    for folder, names in (
        (decoder, ("checkpoint.py", "codec.py", "network.py", "oq8.json")),
        (model, ("config.json", "model.safetensors.index.json", "tiktoken.model")),
    ):
        for name in names:
            path = folder / name
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"Expected a regular {name} in {folder}")


def load_decoder(decoder):
    # Use only the three explicit, reviewed modules. Never add a model
    # directory (or even the decoder's whole source tree) to sys.path.
    loaded = {}
    for name in ("checkpoint", "codec", "network"):
        if name in sys.modules:
            raise RuntimeError(f"Module name collision: {name}. Start a fresh isolated process.")
        spec = spec_from_file_location(name, decoder / (name + ".py"))
        module = module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        loaded[name] = module
    return loaded["codec"], loaded["network"]


class LocalQwen(EngineAdapter):
    """Only explicit text turns enter the decoder. No tools, MTP, or vision."""
    preview_model = MODEL_ID

    def __init__(self, folder, codec, network, *, reuse_system=False):
        self.folder, self.codec_module, self.network = folder, codec, network
        self.reuse_system = reuse_system
        self._prefix = None
        self._worker = None
        self._closing = False
        self.busy = False
        self.model = None

    def _submit(self, fn, *args):
        # Use the same MLX stream and thread for load, evaluation and teardown.
        # The web server stays responsive during a large prompt or SSD read.
        return asyncio.get_running_loop().run_in_executor(self._worker, fn, *args)

    def _load(self):
        self.codec = self.codec_module.Codec(self.folder)
        self.model = self.network.Decoder(self.folder)

    def _unload(self):
        self._prefix = None
        if self.model is not None:
            self.model.lex.close()
            self.model = None

    async def start(self):
        if self._worker is not None:
            raise RuntimeError("Decoder already loaded")
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qwen4")
        try:
            await self._submit(self._load)
        except BaseException:
            await self.stop()
            raise

    async def stop(self):
        if self.busy or self._closing:
            raise RuntimeError("Close the stream before stopping the decoder")
        if self._worker is not None:
            self._closing = True
            closing = self._submit(self._unload)
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError:
                await asyncio.shield(closing)
                raise
            finally:
                self._worker.shutdown(wait=False)
                self._worker = None
                self._closing = False

    async def capabilities(self):
        return EngineCapabilities(
            total_slots=1, context_per_slot=CONTEXT, kv_unified=False,
            prompt_caching=False, concurrent=False, measured_speedup=1.0,
            supports_slot_pinning=False, supports_tools=False, engine_name="Eyelinux MLX",
            model_id=MODEL_ID, ple_offload=True, ple_table_gb=23.04,
        )

    def encode(self, messages):
        ids = self.codec.encode("<|im_start|>system\nReasoning effort is set to off.<|im_end|>\n")
        boundary = 0
        for i, msg in enumerate(messages):
            if msg.get("role") not in ("system", "user") or not isinstance(msg.get("content"), str):
                raise ValueError("Only plain system and user messages are supported")
            ids.extend(self.codec.encode("<|im_start|>" + msg["role"] + "\n"))
            # Role delimiters belong to the harness, never to quoted messages.
            ids.extend(self.codec._ordinary(msg["content"]))
            ids.extend(self.codec.encode("<|im_end|>\n"))
            if self.reuse_system and i == 0 and msg["role"] == "system":
                boundary = len(ids)
        ids.extend(self.codec.encode("<|im_start|>assistant\n<think></think>"))
        return ids, boundary

    def _step(self, ids, boundary):
        # Desk and Team supply their own first system message. Memory, quoted
        # replies and user text come after that boundary and never enter a snapshot.
        cached = 0
        if boundary:
            prefix = tuple(ids[:boundary])
            if self._prefix is None or self._prefix[0] != prefix:
                self._prefix = None
                self.model.forward([list(prefix)])
                self.network.mx.eval(self.model.cache)
                # Eyelinux replaces the MLX arrays at each forward, so keep the
                # evaluated leaves and copy the mutable containers on restore.
                self._prefix = prefix, self.model.cache.copy()
            else:
                cached = boundary
                self.model.history = [list(prefix)]
                self.model.cache = self._prefix[1].copy()
            ids = ids[boundary:]
        logits = self.model.forward([ids])
        return self.network.mx.argmax(logits, axis=-1).item(), cached

    async def stream(self, req):
        if self.model is None or self.busy or self._closing or req.tools:
            raise RuntimeError("One loaded decoder, one text request at a time")
        limit = min(req.max_tokens, MAX_REPLY)
        ids, boundary = self.encode(req.messages)
        if len(ids) + limit > CONTEXT:
            yield "This preview has 2,048 positions including the reply. Please shorten the task."
            return
        self.busy = True
        try:
            req.stats.update(prompt_tokens=len(ids), generated_tokens=0, cached_tokens=0)
            started = time.perf_counter()
            pending = []
            for i in range(limit):
                token, cached = await self._submit(self._step, ids, boundary if i == 0 else 0)
                if i == 0:
                    req.stats.update(cached_tokens=cached,
                                     first_token_ms=1000 * (time.perf_counter() - started))
                if token in self.codec_module.STOP_IDS:
                    break
                ids = [token]
                req.stats["generated_tokens"] += 1
                pending.append(token)
                text = self.codec.decode(pending)
                if not text.endswith("\ufffd"):
                    yield text
                    pending.clear()
            if pending:
                yield self.codec.decode(pending)
        finally:
            # Cancelling the await cannot interrupt an MLX kernel. Queue reset
            # behind it, before admitting another turn, even on cancellation.
            try:
                await asyncio.shield(self._submit(self.model.reset))
            finally:
                self.busy = False

    async def complete(self, req):
        return "".join([s async for s in self.stream(req)])

    async def stats(self):
        return GenerationStats(slots_total=1, slots_busy=int(self.busy))


def allowed(host, origin, method, port):
    if host not in (f"localhost:{port}", f"127.0.0.1:{port}"):
        return False
    if origin is None:
        return method in ("GET", "HEAD")
    return origin == "http://" + host


def preview(engine, port):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from seymour import desk, runtime
    from seymour.config import settings
    from seymour.db import init_db
    from seymour.routes import events_router, memory_router, prefs_router, status_router
    from seymour.routes.desk import router as desk_router
    from seymour.routes.team import router as team_router
    from seymour.scheduler.core import Scheduler

    @asynccontextmanager
    async def lifespan(app):
        if settings.desktop or settings.desk_cloud or runtime.engine is not None:
            raise RuntimeError("Preview requires an isolated local process")
        init_db()
        desk.startup()
        print("Loading Qwen4 35B locally. Keep this window open.", flush=True)
        await engine.start()
        try:
            runtime.engine = engine
            runtime.caps = await engine.capabilities()
            runtime.scheduler = Scheduler(engine, runtime.caps)
            print(f"Open http://127.0.0.1:{port}/#desk · Ctrl+C clears this session.", flush=True)
            yield
        finally:
            try:
                await desk.shutdown()
            finally:
                runtime.engine = runtime.caps = runtime.scheduler = None
                await engine.stop()

    # Mount only the necessary routers. No agent manager, model manager,
    # general MCP manager, workspaces, downloads, tool or raw inference
    # endpoints. Team uses a dedicated, opt-in local socket bridge.
    app = FastAPI(lifespan=lifespan, openapi_url=None)

    @app.middleware("http")
    async def guard(request, call_next):
        if not allowed(request.headers.get("host"), request.headers.get("origin"), request.method, port):
            return JSONResponse({"detail": "Local preview only"}, status_code=403)
        if request.url.path.startswith("/api/desk/") and request.url.path.endswith(("/windows", "/focus")):
            return JSONResponse({"detail": "Desktop control is disabled"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get("/api/sessions")
    async def sessions():
        return []

    @app.get("/api/agent")
    async def tasks():
        return {"tasks": []}

    app.include_router(team_router)
    for router in (desk_router, memory_router, prefs_router, status_router, events_router):
        app.include_router(router)
    app.mount("/", StaticFiles(directory=str(settings.static_dir), html=True))
    return app


def serve(decoder, model, port, state, *, reuse_system=False):
    os.chdir(state)
    os.environ.clear()
    os.environ.update(
        HOME=state, PATH="/usr/bin:/bin", TMPDIR=state, HF_HOME=state, HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1", XDG_CACHE_HOME=state, PYTHONDONTWRITEBYTECODE="1",
        HF_HUB_DISABLE_TELEMETRY="1", SEYMOUR_EMBED_MODEL_PATH=state + "/unused.gguf",
        SEYMOUR_DATA_DIR=state, SEYMOUR_MODELS_DIR=state, SEYMOUR_MODEL_PATH=str(model),
        SEYMOUR_DESKTOP="0", SEYMOUR_DESK_CLOUD="0", SEYMOUR_HOST="127.0.0.1",
        SEYMOUR_PORT=str(port), SEYMOUR_MAX_TOKENS=str(MAX_REPLY), SEYMOUR_TEMPERATURE="0",
    )
    tempfile.tempdir = state
    import uvicorn
    engine = LocalQwen(model, *load_decoder(decoder), reuse_system=reuse_system)
    uvicorn.run(preview(engine, port), host="127.0.0.1", port=port, access_log=False,
                proxy_headers=False, workers=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decoder", required=True, type=Path, help="Trusted Eyelinux qwen4 source")
    parser.add_argument("--model", required=True, type=Path, help="Verified oQ8e checkpoint directory")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--reuse-system", action="store_true",
                        help="Cache just the first system message in RAM. Splitting the prompt can change replies.")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port between 1024 and 65535")
    if not sys.flags.isolated:
        parser.error("Run with python -I -B to isolate imports")
    try:
        decoder = args.decoder.resolve(strict=True)
        model = args.model.resolve(strict=True)
        validate(decoder, model)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    previous = Path.cwd()
    (ROOT / "out").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as state:
        try:
            serve(decoder, model, args.port, state, reuse_system=args.reuse_system)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
