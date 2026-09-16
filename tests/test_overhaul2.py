"""Overhaul 2 (2026-09-15): modes, permissions, workspace roots, effort,
commands and mentions, session statistics, lessons, add-ons + revert,
PTC's run_code, and the n-gram SSD offload — all model-free."""

import asyncio
import json
import struct
import uuid

import numpy as np
import pytest

from seymour import modes, session_stats, tools
from seymour.config import settings
from seymour.tools import context, files, paths


@pytest.fixture(autouse=True)
def clean_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(settings.__class__, "workspace_dir", property(lambda self: tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    files._seen.clear()
    yield


# ---- modes and permissions ---------------------------------------------------------

def test_six_modes_with_the_right_tool_sets_and_workspace_rules():
    assert [m["id"] for m in modes.listing()] == ["standard", "ptc", "minimal", "creator", "chat", "research"]
    assert modes.get("chat").needs_workspace is False and modes.get("research").needs_workspace is False
    assert all(modes.get(m).needs_workspace for m in ("standard", "ptc", "minimal", "creator"))
    assert modes.get("minimal").tools == {"shell"} and modes.get("minimal").compaction is False
    assert modes.get("ptc").tools == {"run_code", "todo_write", "ask_user_question", "use_skill"}
    # Standard Chat never touches the filesystem; Research is research only.
    assert not (modes.get("chat").tools & {"read_file", "write_file", "run_command", "shell"})
    assert modes.get("research").tools == {"web_search", "fetch_page", "deep_research", "remember_fact"}
    # Creator = standard + inspection + authoring; deep research is a tool in every file mode.
    assert modes.get("creator").tools - modes.get("standard").tools == {"inspect_runtime", "write_addon"}
    assert "deep_research" in modes.get("standard").tools
    assert modes.get("nonsense").id == "standard"


def test_permission_levels_filter_the_catalog_and_refuse_in_the_tool_layer():
    names = set(modes.get("standard").tools)
    read_only = tools.catalog("full", names, "read")
    assert "read_file" in read_only and "write_file" not in read_only and "run_command" not in read_only
    full = tools.catalog("full", names, "full")
    assert "write_file" in full
    token = context.permission.set("read")
    try:
        result = asyncio.run(tools.execute("write_file", {"path": "a.txt", "content": "x"}))
        assert result.startswith("Refused:") and "Read" in result
        assert not (paths.workspace() / "a.txt").exists()
    finally:
        context.permission.reset(token)
    assert modes.effort("high") == "medium" and modes.effort("none") == "off" and modes.effort("xhigh") == "xhigh"
    assert modes.permission("bogus") == "workspace_write"


def test_the_catalog_text_is_stable_per_mode_and_permission():
    a = tools.render_catalog("full", names=modes.get("standard").tools, permission="workspace_write")
    b = tools.render_catalog("full", names=modes.get("standard").tools, permission="workspace_write")
    c = tools.render_catalog("full", names=modes.get("standard").tools, permission="read")
    assert a == b and "- write_file(" in a and "- write_file(" not in c   # the tool's own line (a skill may name it)


# ---- workspace roots -----------------------------------------------------------------

def test_workspace_roots_are_validated_and_scoped_per_run(tmp_path):
    from seymour.db import init_db
    init_db()
    project = tmp_path / "project"; project.mkdir()
    (project / "hello.txt").write_text("hi\n")
    with pytest.raises(ValueError):
        paths.validate_root("relative/path")
    with pytest.raises(ValueError):
        paths.validate_root(str(tmp_path / "missing"))
    root = paths.validate_root(str(project))
    paths.remember_root(root)
    assert paths.recent_roots()[0]["path"] == str(root) and paths.recent_roots()[0]["exists"]
    token = paths.set_root(root)
    try:
        assert paths.workspace() == root.resolve()
        assert asyncio.run(tools.execute("read_file", {"path": "hello.txt"})).startswith("[hello.txt#")
        with pytest.raises(ValueError):
            paths.resolve("../outside.txt")
    finally:
        paths.reset_root(token)
    assert paths.workspace() == paths.default_root()
    paths.forget_root(str(root))
    assert all(r["path"] != str(root) for r in paths.recent_roots())


# ---- the executor's policy ----------------------------------------------------------------

def test_policy_for_a_session_carries_mode_permission_effort_and_root():
    from seymour.run_executor import catalog_for, policy_for

    class Row:
        mode = "chat"; permission = "read"; effort = "xhigh"; workspace = ""
    policy = policy_for(Row(), goal="finish the report")
    assert policy.mode == "chat" and policy.permission == "read" and policy.effort == "xhigh" and policy.goal == "finish the report"
    assert set(catalog_for(policy)) <= modes.get("chat").tools and "write_file" not in catalog_for(policy)

    class Minimal:
        mode = "minimal"; permission = "workspace_write"; effort = "off"; workspace = "/tmp"
    p2 = policy_for(Minimal())
    assert p2.compaction is False and set(catalog_for(p2)) == {"shell"}


# ---- commands and mentions ------------------------------------------------------------------

def test_slash_commands_and_at_mentions(tmp_path):
    from seymour.routes.chat import parse_command, resolve_mentions
    assert parse_command("/compact fix the test") == ("compact", "fix the test")
    assert parse_command("/goal ship it") == ("goal", "ship it")
    assert parse_command("/Users/x/file") == (None, "/Users/x/file")     # a path is not a command
    assert parse_command("hello /compact") == (None, "hello /compact")
    ws = tmp_path / "proj"; ws.mkdir(); (ws / "notes.md").write_text("# notes\nremember the cat\n")
    (ws / "sub dir").mkdir(); (ws / "sub dir" / "a.py").write_text("print(1)\n")
    (ws / ".env").write_text("SECRET=1")
    out = resolve_mentions('look at @notes.md and @"sub dir/a.py" and the folder @"sub dir" and @.env', str(ws))
    texts = "\n".join(m["content"] for m in out)
    assert "remember the cat" in texts and "print(1)" in texts and "a.py" in texts
    assert "SECRET=1" not in texts                       # secrets never resolve
    assert len(out) == 3                                 # .env refused, nothing invented
    assert resolve_mentions("@notes.md", "") == []       # no workspace: plain text


# ---- session statistics --------------------------------------------------------------------------

def test_session_stats_fold_llm_tool_ttft_tps_and_tokens():
    events = [
        {"type": "run_start", "at": "t", "data": {"mode": "standard", "context_window": 32768, "system_tokens": 1700,
                                                   "tools_tokens": 6800, "model_id": "m"}},
        {"type": "model_call", "at": "t", "data": {"round": 1}},
        {"type": "model_result", "at": "t", "data": {"round": 1, "seconds": 10.0, "ttft_s": 2.0, "messages_tokens_est": 9600,
                                                     "stats": {"prompt_tokens": 1000, "cached_tokens": 9000, "generated_tokens": 400}}},
        {"type": "tool_call", "at": "t", "data": {"tool": "read_file"}},
        {"type": "tool_result", "at": "t", "data": {"tool": "read_file", "seconds": 0.3}},
        {"type": "model_call", "at": "t", "data": {"round": 2}},
        {"type": "model_result", "at": "t", "data": {"round": 2, "seconds": 6.0, "ttft_s": 1.0, "messages_tokens_est": 9900,
                                                     "stats": {"prompt_tokens": 100, "cached_tokens": 10500, "generated_tokens": 200}}},
        {"type": "context", "at": "t", "data": {"what": "compact", "before_tokens": 9900, "after_tokens": 4000}},
        {"type": "run_end", "at": "t", "data": {"status": "done"}},
    ]
    s = session_stats.fold([events])
    assert s["turns"] == 1 and s["steps"] == 2 and s["llm_s"] == 16.0 and s["tool_s"] == 0.3
    assert s["ttft_s"] == 1.5 and s["tps"] == round(600 / 13.0, 1)
    t = s["tokens"]
    assert t["uncached_input"] == 1100 and t["cached_input"] == 19500 and t["output"] == 600 and t["total"] == 21200
    assert t["cache_hit"] == round(19500 / 20600, 3)
    c = s["context"]
    assert c["window"] == 32768 and c["system"] == 1700 and c["tools"] == 6800 and c["messages"] == 9900 - 8500
    assert c["compacted_away"] == 5900
    empty = session_stats.fold([])
    assert empty["tps"] is None and empty["tokens"]["cache_hit"] is None


# ---- lessons ---------------------------------------------------------------------------------------

def test_lessons_are_capped_and_ratings_are_run_events():
    from seymour.db import Run, RunEvent, SessionLocal, init_db
    from seymour.memory import lessons
    from seymour.memory.store import add_memory, delete_memory, list_memories
    init_db()
    run_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Run(id=run_id, session_id="s", preset="chat", status="done")); db.commit()
    assert lessons.record_event(run_id, "negative", "too long", 3) is True
    assert lessons.record_event("nope", "negative", "", 0) is False
    with SessionLocal() as db:
        event = db.query(RunEvent).filter_by(run_id=run_id).one()
        assert event.type == "feedback" and json.loads(event.data)["rating"] == "negative"
    made = []
    for i in range(lessons.MAX_LESSONS + 3):
        made.append(asyncio.run(add_memory(f"When asked for thing {i}, do it the {i} way", kind="lesson", source="feedback"))["id"])
    assert lessons._enforce_cap() == 3
    rows = [m for m in list_memories() if m.get("kind") == "lesson"]
    assert len(rows) == lessons.MAX_LESSONS
    assert lessons.format_for_prompt([{"content": "When a, do b"}, {"content": "When c, do d"}, {"content": "When e, do f"}]).count("\n- ") == lessons.MAX_INJECTED
    for row in rows:
        delete_memory(row["id"])


# ---- add-ons + revert ---------------------------------------------------------------------------------

def test_addons_snapshot_and_revert_round_trip(tmp_path, monkeypatch):
    from seymour import addons
    from seymour.db import init_db, set_state
    init_db()
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")     # a field, not a property
    (tmp_path / "data").mkdir()
    (addons.root() / "my-addon" / "skills" / "greet").mkdir(parents=True)
    (addons.root() / "my-addon" / "addon.json").write_text(json.dumps({"description": "says hi"}))
    (addons.root() / "my-addon" / "skills" / "greet" / "SKILL.md").write_text("---\nname: greet\ndescription: greet\n---\nSay hi.\n")
    (addons.root() / "my-addon" / "mcp.json").write_text(json.dumps({"mcpServers": {"hello": {"command": "echo", "args": ["hi"]}}}))
    listing = addons.listing()
    assert listing[0]["name"] == "my-addon" and listing[0]["skills"] == ["greet"] and listing[0]["mcp_servers"] == ["hello"]
    from seymour import skills
    assert any(s.name == "greet" and s.source == "addon" for s in skills.all_skills())
    from seymour.mcp import load_configs
    assert any(c.name == "hello" and c.source == "addon:my-addon" for c in load_configs())
    set_state("inference_effort", "xhigh")
    snap = addons.snapshot(reason="test")
    assert snap["files"] == 3
    # Change things, then revert to the snapshot: files and settings come back.
    set_state("inference_effort", "low")
    assert addons.delete("my-addon") is True and addons.listing() == []
    result = addons.revert(snap["id"])
    assert result["files"] == 3 and addons.listing()[0]["name"] == "my-addon"
    from seymour.db import get_state
    assert get_state("inference_effort") == "xhigh"
    # Base: no add-ons, factory settings; and the revert itself is undoable.
    base = addons.revert(base=True)
    assert addons.listing() == [] and get_state("inference_effort") is None and base["undo_snapshot"]
    addons.set_enabled("nothing", False)


# ---- PTC run_code -----------------------------------------------------------------------------------------

def test_run_code_drives_the_sdk_and_logs_nested_calls():
    tokens = [context.run_id.set("run-ptc"), context.mode.set("ptc"), context.permission.set("workspace_write")]
    try:
        program = """
sdk.write_file("hello.txt", "one\\ntwo\\n")
out = sdk.read_file("hello.txt")
print("lines:", out.count("\\n"))
print(sdk.list_files("."))
"""
        async def run_and_take():
            # The executor reads the nested calls in the SAME task right after
            # the call (asyncio.run would copy the context and lose them).
            out = await tools.execute("run_code", {"code": program})
            return out, context.take_calls()
        result, nested = asyncio.run(run_and_take())
        assert result.startswith("[run_code: 3 tool call(s)") and "lines:" in result and "hello.txt" in result
        assert (paths.workspace() / "hello.txt").read_text() == "one\ntwo\n"
        assert [c["tool"] for c in nested] == ["write_file", "read_file", "list_files"] and all(c["ok"] for c in nested)
        # A refused tier inside the program is a refusal text, never a crash.
        context.permission.set("read")
        refused = asyncio.run(tools.execute("run_code", {"code": "print(sdk.write_file('x.txt', 'y'))"}))
        assert "Refused:" in refused or "Refused" in refused
        # An error in the program is reported with its traceback.
        context.permission.set("workspace_write")
        bad = asyncio.run(tools.execute("run_code", {"code": "sdk.no_such_tool()"}))
        assert bad.startswith("Error:") and "no tool named" in bad
        from seymour.tools import ptc
        assert "sdk.read_file(path, offset=None, limit=None)" in ptc.render_sdk("read")
        assert "sdk.write_file" not in ptc.render_sdk("read") and "sdk.write_file" in ptc.render_sdk("full")
    finally:
        for token in reversed(tokens):
            token.var.reset(token)


# ---- no agent summons agents ----------------------------------------------------------------------

def test_the_spawn_path_is_gone():
    assert "task" not in tools.TOOLS and "tasks" not in tools.TOOLS


# ---- the n-gram SSD offload -----------------------------------------------------------------------------

def _write_safetensors(path, tensors: dict) -> None:
    """A minimal safetensors writer (header + raw bytes) for a fake shard."""
    header = {}
    blobs = []
    offset = 0
    for name, (dtype, array) in tensors.items():
        raw = array.tobytes()
        header[name] = {"dtype": dtype, "shape": list(array.shape), "data_offsets": [offset, offset + len(raw)]}
        blobs.append(raw)
        offset += len(raw)
    encoded = json.dumps(header).encode()
    with open(path, "wb") as fh:
        fh.write(struct.pack("<Q", len(encoded))); fh.write(encoded)
        for blob in blobs:
            fh.write(blob)


def test_ple_ssd_gathers_the_same_rows_the_checkpoint_holds(tmp_path):
    mx = pytest.importorskip("mlx.core")
    from seymour.engine import ple_ssd
    rows, dims, group, bits, shards = 40, 32, 32, 4, 2      # 40 rows in 2 shards of 20
    prefix = "language_model.model.layers.1.ple.ple_embedding"
    rng = np.random.default_rng(1)
    weight_map = {}
    truth = {}
    for i in range(shards):
        n = rows // shards
        w = rng.integers(0, 2 ** 32, size=(n, dims * bits // 32), dtype=np.uint32)
        s = rng.random((n, dims // group)).astype(np.float32).astype(np.float16).view(np.uint16)   # F16 bits
        b = rng.random((n, dims // group)).astype(np.float32).astype(np.float16).view(np.uint16)
        file = tmp_path / f"model-0000{i + 1}-of-00002.safetensors"
        names = {f"{prefix}.ngram_embedding.shard_{i}.weight": ("U32", w),
                 f"{prefix}.ngram_embedding.shard_{i}.scales": ("F16", s),
                 f"{prefix}.ngram_embedding.shard_{i}.biases": ("F16", b)}
        _write_safetensors(file, names)
        for name in names:
            weight_map[name] = file.name
        truth[i] = (w, s, b)
    (tmp_path / "model.safetensors.index.json").write_text(json.dumps({"weight_map": weight_map}))
    (tmp_path / "config.json").write_text(json.dumps({"text_config": {"ple_layer_ids": [2]}}))
    emb = ple_ssd.SsdNGramEmbedding(rows, dims, shards, tmp_path, prefix)
    assert emb.bits == bits and emb.group_size == group
    ids = mx.array(np.array([0, 19, 20, 39, 5, 25], dtype=np.int64))
    got = emb(ids)
    mx.eval(got)
    # The reference: the same rows through mx.dequantize on the shard's own arrays.
    for k, global_id in enumerate([0, 19, 20, 39, 5, 25]):
        shard, local = (0, global_id) if global_id < 20 else (1, global_id - 20)
        w, s, b = truth[shard]
        ref = mx.dequantize(mx.array(w[local:local + 1]), mx.array(s[local:local + 1]).view(mx.float16),
                            mx.array(b[local:local + 1]).view(mx.float16), group_size=group, bits=bits)
        assert float(mx.abs(ref.astype(mx.float32)[0] - got[k].astype(mx.float32)).max()) == 0.0
    assert emb.stats.calls == 1 and emb.stats.rows == 6
    assert ple_ssd.table_bytes(tmp_path) == sum(t[0].nbytes + t[1].nbytes + t[2].nbytes for t in truth.values())
    assert ple_ssd.offloaded_bytes(tmp_path)["ngram"] == ple_ssd.table_bytes(tmp_path)
    assert ple_ssd.is_native_mtp_key("language_model.mtp.fc_hidden.weight") and not ple_ssd.is_native_mtp_key(prefix)


def test_registry_refuses_a_model_that_cannot_fit_even_alone(monkeypatch):
    from seymour.models_manager import registry
    monkeypatch.setattr(registry, "list_local_models", lambda: [{"path": "/x/huge", "backend": "gguf",
                                                                  "fit": {"level": "too_big", "required_gb": 300, "budget_gb": 100}}])
    with pytest.raises(ValueError, match="refusing to load"):
        asyncio.run(registry.activate_model("/x/huge"))



# ---- Qwen3.8's XML tool-call dialect -------------------------------------------------------------

def test_parse_call_accepts_the_xml_function_form():
    text = "<tool_call>\n<function=read_file>\n<parameter=path>\nhello_world.py\n</parameter>\n</function>\n</tool_call>"
    assert tools.parse_call(text) == {"tool": "read_file", "args": {"path": "hello_world.py"}}
    assert tools.looks_like_call(text) and tools.peek_call(text)["name"] == "read_file"
    multi = ("<tool_call>\n<function=edit_lines>\n<parameter=path>\na.py\n</parameter>\n<parameter=tag>\nAB12\n</parameter>\n"
             "<parameter=start>\n3\n</parameter>\n<parameter=end>\n3\n</parameter>\n<parameter=text>\nprint('x')\n</parameter>\n</function>\n</tool_call>")
    call = tools.parse_call(multi)
    assert call["tool"] == "edit_lines" and call["args"]["text"] == "print('x')" and call["args"]["start"] == "3"
    # The JSON forms still parse first.
    assert tools.parse_call('{"tool": "grep", "args": {"pattern": "x"}}') == {"tool": "grep", "args": {"pattern": "x"}}


def test_the_printed_code_nudge_needs_write_intent():
    from seymour.run_executor import _printed_code_not_written
    reply = "It prints:\n```\nHello, World!\n```"
    assert _printed_code_not_written(reply, "read hello_world.py and tell me what it prints") is False
    assert _printed_code_not_written(reply, "write hello_world.py that prints hello") is True


# ---- What the first Overhaul-2 eval run exposed (2026-09-16) ------------------------------------

def test_the_xml_call_wins_over_a_json_looking_parameter_value():
    """A todo list inside an XML parameter is a VALUE, not the call:
    parse_call must not dig the inner {"content": …} out as the object."""
    text = ('<tool_call>\n<function=todo_write>\n<parameter=todos>\n'
            '[{"content": "Write make_deck.py", "status": "in_progress"}, {"content": "Run it", "status": "pending"}]\n'
            '</parameter>\n</function>\n</tool_call>')
    call = tools.parse_call(text)
    assert call["tool"] == "todo_write"
    assert call["args"]["todos"].startswith('[{"content": "Write make_deck.py"')
    # A JSON call that merely MENTIONS the XML form inside a string still parses as JSON.
    json_call = '{"tool": "write_file", "args": {"path": "a.md", "content": "use <function=x> syntax"}}'
    assert tools.parse_call(json_call)["tool"] == "write_file"


def test_a_trailing_xml_call_after_prose_is_the_call():
    """"I'll start by …" then an XML call: the call, not a quotation."""
    from seymour.run_executor import _CALL_OPENS, _looks_truncated, _trailing_call
    catalog = {"use_skill": object(), "list_files": object(), "run_command": object()}
    reply = ("I'll start by loading the xlsx skill and inspecting the dirty CSV.\n\n"
             "<tool_call>\n<function=use_skill>\n<parameter=name>\nxlsx-openpyxl\n</parameter>\n</function>\n</tool_call>\n"
             "<tool_call>\n<function=list_files>\n<parameter=path>\n.\n</parameter>\n</function>\n</tool_call>")
    opens = _CALL_OPENS.search(reply)
    call = _trailing_call(reply[opens.start():], catalog)
    assert call == {"tool": "use_skill", "args": {"name": "xlsx-openpyxl"}}      # the first of two; the model re-issues the second
    # Prose AFTER the call means the model was quoting its protocol.
    quoted = reply + "\n\nThat is the shape of a call I would make."
    assert _trailing_call(quoted[opens.start():], catalog) is None
    # The bare block (no <tool_call> wrapper) still opens a call, and a closed block is not truncated.
    bare = "Running it now.\n<function=run_command>\n<parameter=command>\nls\n</parameter>\n</function>"
    assert _CALL_OPENS.search(bare) and _trailing_call(bare[_CALL_OPENS.search(bare).start():], catalog)["tool"] == "run_command"
    assert not _looks_truncated(bare) and _looks_truncated(bare[:-12])


def test_the_watchdog_treats_reasoning_as_activity_and_heartbeats():
    """A silent stream while reasoning_chars/last_activity advance is a
    thinking model (heartbeats, no stall); a silent stream with no
    activity past the gap is a stall."""
    import time as _time
    from seymour.engine.adapter import GenerationRequest
    from seymour.run_executor import CHAT_POLICY, _StallError, _watched
    from dataclasses import replace
    policy = replace(CHAT_POLICY, first_token_gap_s=1.5, token_gap_s=1.5)

    async def thinking_then_text(req):
        yield "a"
        for _ in range(6):                                  # 2.4 s of silence, reasoning flowing
            await asyncio.sleep(0.4)
            req.stats["reasoning_chars"] = req.stats.get("reasoning_chars", 0) + 50
            req.stats["last_activity"] = _time.monotonic()
        yield "b"

    async def collect(stream, req):
        return [t async for t in _watched(stream, policy, req)]

    req = GenerationRequest(messages=[], max_tokens=5)
    out = asyncio.run(collect(thinking_then_text(req), req))
    assert out[0] == "a" and out[-1] == "b" and "" in out          # heartbeats in between, no stall

    async def silent(req):
        yield "a"
        await asyncio.sleep(3.0)
        yield "b"

    req = GenerationRequest(messages=[], max_tokens=5)
    with pytest.raises(_StallError):
        asyncio.run(collect(silent(req), req))


def test_a_hybrid_wrapper_around_a_valid_call_is_the_call_and_wreckage_gets_a_repair():
    from seymour.run_executor import _CALL_OPENS, _call_at_end_unparsed, _trailing_call
    catalog = {"list_files": object(), "read_file": object()}
    # Measured 2026-09-16: XML opener, JSON object, alien closers — the object is the call.
    hybrid = ('I\'ll start by looking at the dirty export.\n\n<tool_call>\n<function=tool>\n'
              '{"tool": "list_files", "args": {"path": ""}}\n</parameter>\n</invoke>')
    at = _CALL_OPENS.search(hybrid).start()
    assert _trailing_call(hybrid[at:], catalog) == {"tool": "list_files", "args": {"path": ""}}
    assert _call_at_end_unparsed(hybrid[at:], catalog) is None
    # No object at all inside the wreckage: one repair round, with the reason.
    wreck = "Let me look.\n<tool_call>\n<function=list_files>\n<parameter=path>\n.\n</invoke>"
    at = _CALL_OPENS.search(wreck).start()
    assert _trailing_call(wreck[at:], catalog) is None
    assert _call_at_end_unparsed(wreck[at:], catalog) == "it could not be parsed"
    # An unknown tool names itself in the reason; a quotation (prose after it) is left alone.
    unknown = 'Here:\n{"tool": "fly", "args": {}}'
    assert "fly" in _call_at_end_unparsed(unknown[_CALL_OPENS.search(unknown).start():], catalog)
    quoted = 'The shape is {"tool": "read_file", "args": {"path": "x"}} — as you can see.'
    assert _call_at_end_unparsed(quoted[_CALL_OPENS.search(quoted).start():], catalog) is None


def test_the_json_envelope_wrapped_in_xml_parameters_is_the_call():
    """<function=tool> with name/args parameters (measured 2026-09-16)."""
    wrapped = ('<tool_call>\n<function=tool>\n<parameter=name>\nlist_files\n</parameter>\n'
               '<parameter=args>\n{"path": ""}\n</parameter>\n</function>\n</tool_call>')
    assert tools.parse_call(wrapped) == {"tool": "list_files", "args": {"path": ""}}
    # A tool that is literally named by <function=…> keeps its own parameters.
    plain = "<function=read_file>\n<parameter=path>\na.py\n</parameter>\n</function>"
    assert tools.parse_call(plain) == {"tool": "read_file", "args": {"path": "a.py"}}
    # Bad JSON in args does not lose the call: the text rides as `input`.
    broken = "<function=tool>\n<parameter=name>\ngrep\n</parameter>\n<parameter=args>\nnot json\n</parameter>\n</function>"
    assert tools.parse_call(broken) == {"tool": "grep", "args": {"input": "not json"}}


def test_session_stats_prefer_the_engines_decode_rate_when_thinking_dominates():
    """A round that thought for 230 s before its first visible token: the
    wall-after-first-token estimate says 600+ tok/s; the engine says 36."""
    events = [
        {"type": "run_start", "data": {"mode": "standard", "context_window": 250000}},
        {"type": "model_call", "data": {"round": 1}},
        {"type": "model_result", "data": {"round": 1, "seconds": 235.9, "ttft_s": 233.4, "reasoning_chars": 26021,
                                          "stats": {"generated_tokens": 8192, "decode_tps": 36.2, "prompt_tokens": 9000, "cached_tokens": 0}}},
        {"type": "model_call", "data": {"round": 2}},
        {"type": "model_result", "data": {"round": 2, "seconds": 8.0, "ttft_s": 4.0,
                                          "stats": {"generated_tokens": 120, "decode_tps": 40.0, "prompt_tokens": 9200, "cached_tokens": 0}}},
        {"type": "run_end", "data": {"status": "done", "tool_calls": 1, "rounds": 2}},
    ]
    stats = session_stats.finish(session_stats.fold_events(events))
    assert stats["tps"] == 36.3                                   # (36.2·8192 + 40·120) / 8312, not 8312 / 6.5 s
    assert stats["output_tokens"] == 8312 and stats["ttft_rounds"] == 2
    # Without an engine rate the fallback still answers.
    for e in events:
        (e["data"].get("stats") or {}).pop("decode_tps", None)
    assert session_stats.finish(session_stats.fold_events(events))["tps"] == round(8312 / 6.5, 1)


def test_a_json_object_wrapped_in_function_tool_call_is_the_call():
    """Measured 2026-09-16 (three rounds, run abandoned): no <parameter> tags, just the object."""
    wrapped = '<tool_call>\n<function=tool_call>\n{"tool": "list_files", "args": {"path": "."}}\n</function>\n</tool_call>'
    assert tools.parse_call(wrapped) == {"tool": "list_files", "args": {"path": "."}}
    assert tools.looks_like_call(wrapped)
    flat = '<function=invoke>\n{"name": "read_file", "path": "a.py"}\n</function>'
    assert tools.parse_call(flat) == {"tool": "read_file", "args": {"path": "a.py"}}


def test_the_page_probe_names_the_session_workspace_root(tmp_path):
    """check_page's iframe URL must resolve against the SESSION's folder,
    not the default one (the 2026-09-16 three.js verify loop)."""
    from seymour.tools import paths, probe
    from urllib.parse import quote
    ws = tmp_path / "session-root"; ws.mkdir()
    assert "root=" not in probe.probe_url("planet.html", "abc")            # default root: no parameter
    token = paths.set_root(str(ws))
    try:
        url = probe.probe_url("planet.html", "abc")
    finally:
        paths.reset_root(token)
    assert url == "/api/workspace/file?path=planet.html&probe=abc&root=" + quote(str(ws), safe="")
