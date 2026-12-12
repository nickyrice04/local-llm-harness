"""Offline scheduler check for M5 Desk. No HTTP, private prompts or model download."""

import argparse
import asyncio
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def power():
    if sys.platform != "darwin":
        return None
    def pmset(*args):
        return subprocess.check_output(["pmset", "-g", *args], text=True).splitlines()
    return dict(source=pmset("batt")[0], mode=[line.strip() for line in pmset() if "powermode" in line])


def report(**fields):
    print(json.dumps(fields), flush=True)


def cases():
    yield "sum", "What is 17 + 25? Reply with just the digits.", 12
    yield "copy", "Copy exactly the word indigo. No other text.", 12
    yield "sequence", "Count from 100 to 199 with one number per line.", 64
    rows = [f"Item {i:03d} belongs to team {i%7} and has value {i+300}." for i in range(64)]
    yield "lookup", "\n".join([*rows, "What is the value of item 023? Reply with just the digits."]), 12


async def trial(scheduler, question, limit):
    from seymour.engine.adapter import GenerationRequest
    from seymour.persona.soul import DEFAULT_SOUL
    from seymour.scheduler.tiers import Tier

    req = GenerationRequest([{"role": "system", "content": DEFAULT_SOUL},
                             {"role": "user", "content": question}], limit, temperature=0)
    loop = asyncio.get_running_loop()
    start = perf_counter()
    ticks = [start]

    def pulse():
        nonlocal handle
        ticks.append(perf_counter())
        handle = loop.call_later(.005, pulse)

    handle = loop.call_later(.005, pulse)
    chunks = []
    try:
        async for chunk in scheduler.stream(Tier.LIVE_CHAT, req):
            if not chunks:
                first = perf_counter()
            chunks.append(chunk)
        end = perf_counter()
    finally:
        handle.cancel()
    if not chunks:
        raise ValueError("Empty reply")
    ticks.append(end)
    return dict(prompt_tokens=req.stats["prompt_tokens"], generated=req.stats["generated_tokens"],
                cached=req.stats.get("cached_tokens", 0), first_text_ms=round(1000*(first-start), 2),
                complete_ms=round(1000*(end-start), 2),
                max_loop_gap_ms=round(1000*max(b-a for a,b in zip(ticks,ticks[1:])), 2),
                answer_sha256=sha256("".join(chunks).encode()).hexdigest())


async def run(args):
    from scripts.check_desk_qwen4 import LocalQwen, load_decoder, validate
    from seymour.scheduler.core import Scheduler
    validate(args.decoder, args.model)
    engine = LocalQwen(args.model, *load_decoder(args.decoder))
    report(bench="desk-qwen4", python=platform.python_version(), mlx=version("mlx"),
           mlx_lm=version("mlx-lm"), os=platform.mac_ver()[0] or platform.release(), power=power())
    await engine.start()
    try:
        scheduler = Scheduler(engine, await engine.capabilities())
        fixture = list(cases())
        # All routes warmed. Rotate which mode runs first, and include the
        # initial prefix build in every four-question group.
        for _, question, limit in fixture:
            await trial(scheduler, question, limit)
        reference = {}
        modes = ["whole", "split", "reuse"] if args.compare else ["whole"]
        for rep in range(args.reps):
            for mode in modes:
                if args.compare:
                    engine.reuse_system = mode != "whole"
                    engine._prefix = None
                for case, question, limit in fixture:
                    if mode == "split":
                        engine._prefix = None
                    data = await trial(scheduler, question, limit)
                    key = (mode == "whole", case)
                    answer = (data["answer_sha256"], data["generated"])
                    if reference.setdefault(key, answer) != answer:
                        raise ValueError(f"Response changed at fixed prompt partition for {case}")
                    if bool(data["cached"]) != (mode == "reuse" and case != fixture[0][0]):
                        raise ValueError("Unexpected instruction cache hit or miss")
                    report(rep=rep, mode=mode, case=case, same_as_whole=answer == reference[True,case], **data)
            modes = modes[1:] + modes[:1]
    finally:
        await engine.stop()
    report(finished=True, power=power())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--decoder", required=True, type=Path)
    parser.add_argument("--reps", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--compare", action="store_true", help="Also test fixed-split and system reuse")
    args = parser.parse_args()
    if not sys.flags.isolated:
        parser.error("Use python -I -B")
    args.decoder = args.decoder.resolve(strict=True)
    args.model = args.model.resolve(strict=True)
    sys.path.insert(0, str(ROOT))
    (ROOT / "out").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "out") as state:
        os.environ.clear()
        os.environ.update(PATH="/usr/bin:/bin", HOME=state, TMPDIR=state, XDG_CACHE_HOME=state,
                          SEYMOUR_DATA_DIR=state, HF_HOME=state, HF_HUB_OFFLINE="1",
                          TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        tempfile.tempdir = state
        os.chdir(state)
        asyncio.run(run(args))
