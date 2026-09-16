"""Inference settings: clamped, resolvable, budgeted, and honest in the
trace. Model-free. Since 2026-09-15 the thinking switch is an EFFORT
(off | low | medium | xhigh — the Qwen vocabulary); the old `thinking`
name still resolves as an alias so nothing saved is lost."""

from seymour import inference
from seymour.db import init_db


def setup_module():
    init_db()


def test_defaults_follow_the_model_card():
    inference.save(inference.defaults())
    cur = inference.current()
    assert (cur.temperature, cur.top_p, cur.top_k, cur.min_p) == (0.7, 0.8, 20, 0.0)
    assert cur.effort == "medium" and cur.thinking == "on"


def test_values_are_clamped_and_garbage_falls_back():
    cur = inference.save({"temperature": 70, "top_k": -5, "effort": "sometimes",
                          "max_tokens": "lots"})
    assert cur.temperature == 2.0 and cur.top_k == 0
    assert cur.effort == "medium" and cur.max_tokens == 8192
    # `high` is not a Qwen effort (a Jinja TemplateError, measured) — it
    # lands on the default instead of reaching the template.
    assert inference.save({"effort": "high"}).effort == "medium"
    inference.save(inference.defaults())


def test_overrides_apply_to_one_call_only():
    base = inference.current()
    over = inference.current({"effort": "xhigh", "temperature": 0.1})
    assert over.effort == "xhigh" and over.temperature == 0.1
    assert inference.current().effort == base.effort       # nothing persisted
    # The old name is an alias: on → medium, off → off.
    assert inference.current({"thinking": "off"}).effort == "off"
    assert inference.current({"thinking": "on"}).effort == "medium"


def test_effort_decides_the_template_kwargs():
    inference.save({"effort": "low", "reasoning_budget": 512})
    cur = inference.current()
    assert cur.enable_thinking() is True
    on = cur.request_kwargs()
    assert on["template_kwargs"] == {"enable_thinking": True, "reasoning_effort": "low"}
    assert on["reasoning_budget"] == 512
    off = inference.current({"effort": "off"})
    assert off.enable_thinking() is False
    kwargs = off.request_kwargs()
    assert kwargs["template_kwargs"] == {"enable_thinking": False} and "reasoning_budget" not in kwargs
    inference.save(inference.defaults())


def test_history_budget_drops_oldest_keeps_latest():
    history = [{"role": "user", "content": "x" * 4000}] * 5 + [{"role": "user", "content": "latest"}]
    kept = inference.budget_history(history, limit_tokens=2100)   # ~8400 chars
    assert kept[-1]["content"] == "latest" and len(kept) == 3
    assert inference.budget_history(history, limit_tokens=1)[-1]["content"] == "latest"


def test_trace_names_the_effective_thinking():
    inference.save({"effort": "xhigh"})
    assert inference.current().trace()["thinking_effective"] is True
    assert inference.current().trace()["effort"] == "xhigh"
    inference.save(inference.defaults())
