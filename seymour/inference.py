"""Inference settings: how the model SAMPLES and how hard it may think.

The knobs a person tuning a local model actually reaches for — temperature,
top-p / top-k / min-p, repeat penalty, the thinking EFFORT with a token
budget, the reply cap and the history budget — live here as ONE record,
persisted in app_state (product choices belong in the database, not .env)
and applied to every run: chat turns, agent steps, research. A message
may override them for itself (the composer's pickers); the run's trace
records the EFFECTIVE values, so a comparison between two runs is never
a guess about what the sampler was doing.

Effort replaced the thinking on/off/auto tri-state on 2026-09-15 (Nick
disliked it). The vocabulary is the one Qwen3.8's chat template actually
accepts — measured: `reasoning_effort` low / medium / xhigh work, `high`
raises a Jinja TemplateError (HTTP 500), `none` turns thinking off — so
the four values are **off · low · medium · xhigh**, and `off` is sent as
`enable_thinking: false`, which every Qwen template understands. A
template that does not know `reasoning_effort` ignores it (Qwen3.6 on
llama-server), so `low`/`medium`/`xhigh` all mean "thinking on" there.

Defaults follow Qwen's own model card for Qwen3-class models: top_p 0.8,
top_k 20, min_p 0 for non-thinking use; presence penalty 0 (raise it only
when the model repeats itself); temperature 0.7.
"""

from dataclasses import asdict, dataclass, fields

from seymour import modes
from seymour.db import get_state, set_state

# Every setting: (app_state key, default, min, max). Bounds are the sane
# range, not the engine's — a typo of 70 for temperature is a mistake,
# never a request.
_SPEC: dict[str, tuple[str, float | int | str, float | int | None, float | int | None]] = {
    "temperature":      ("inference_temperature", 0.7, 0.0, 2.0),
    "top_p":            ("inference_top_p", 0.8, 0.0, 1.0),
    "top_k":            ("inference_top_k", 20, 0, 400),
    "min_p":            ("inference_min_p", 0.0, 0.0, 1.0),
    "repeat_penalty":   ("inference_repeat_penalty", 1.0, 0.8, 2.0),
    "presence_penalty": ("inference_presence_penalty", 0.0, -2.0, 2.0),
    # The thinking effort: off | low | medium | xhigh (modes.EFFORTS).
    "effort":           ("inference_effort", modes.DEFAULT_EFFORT, None, None),
    # Tokens the model may spend thinking when thinking is on; 0 = none,
    # -1 = unlimited. Only honored by engines that accept reasoning_budget.
    "reasoning_budget": ("inference_reasoning_budget", -1, -1, 65536),
    # The reply cap per model call (chat); agent steps keep their own.
    "max_tokens":       ("inference_max_tokens", 8192, 256, 32768),   # 4096 cut off ~300-line files (2026-09-02)
    # How much conversation HISTORY rides along, in tokens (estimated at
    # ~4 chars/token). Older turns fall off first; the latest turn always
    # stays. This is the per-conversation "context size" — the engine's
    # KV pool is a separate, load-time setting on the Engine card.
    "history_tokens":   ("inference_history_tokens", 24000, 2000, 200000),
}
# The pre-2026-09-15 key: an old install's saved thinking switch maps
# onto an effort once, so nobody's setting silently vanishes.
_LEGACY_THINKING = {"on": "medium", "off": "off", "auto": modes.DEFAULT_EFFORT}


@dataclass(frozen=True)
class Inference:
    """The effective inference settings for one run."""

    temperature: float
    top_p: float
    top_k: int
    min_p: float
    repeat_penalty: float
    presence_penalty: float
    effort: str
    reasoning_budget: int
    max_tokens: int
    history_tokens: int

    @property
    def thinking(self) -> str:
        """The old three-way name, for callers and traces that still read
        it: "off" or "on"."""
        return "off" if self.effort == "off" else "on"

    def enable_thinking(self, default: bool = True) -> bool:
        """Is the hidden channel open? Effort decides; `default` is kept
        for the callers that used to pass a run kind's default and is
        now ignored — effort is explicit per session."""
        del default
        return self.effort != "off"

    def request_kwargs(self, *, thinking_default: bool = True) -> dict:
        """The GenerationRequest fields these settings decide. None-valued
        sampling fields would keep the engine default; every one here is
        set on purpose so the trace can say what was used."""
        thinking = self.enable_thinking(thinking_default)
        kwargs = {
            "temperature": self.temperature,
            "top_p": self.top_p, "top_k": self.top_k, "min_p": self.min_p,
            "repeat_penalty": self.repeat_penalty,
            "presence_penalty": self.presence_penalty,
            # off → the template's own switch; a level → the effort field
            # Qwen3.8 reads (and older templates ignore).
            "template_kwargs": ({"enable_thinking": False} if not thinking
                                else {"enable_thinking": True, "reasoning_effort": self.effort}),
        }
        if thinking and self.reasoning_budget >= 0:
            kwargs["reasoning_budget"] = self.reasoning_budget
        return kwargs

    def trace(self, *, thinking_default: bool = True) -> dict:
        """What the run log records: the effective values, compactly."""
        return {**asdict(self), "thinking_effective": self.enable_thinking(thinking_default)}


def _coerce(name: str, raw, default):
    """Parse and clamp one value; anything unparseable falls back."""
    _, _, lo, hi = _SPEC[name]
    if name == "effort":
        return modes.effort(str(raw))
    if isinstance(default, str):
        return str(raw).strip().lower() or default
    try:
        value = int(raw) if isinstance(default, int) else float(raw)
    except (TypeError, ValueError):
        return default
    if lo is not None and value < lo:
        value = lo
    if hi is not None and value > hi:
        value = hi
    return value


def current(overrides: dict | None = None) -> Inference:
    """The saved settings (else defaults), with per-message overrides
    applied on top — a composer pick wins for its own message only.
    `thinking` in an override is accepted as the old name of `effort`."""
    values = {}
    for name, (key, default, _lo, _hi) in _SPEC.items():
        saved = get_state(key)
        if name == "effort" and saved is None:
            legacy = get_state("inference_thinking")
            saved = _LEGACY_THINKING.get(str(legacy).lower()) if legacy else None
        values[name] = default if saved is None else _coerce(name, saved, default)
    for name, raw in (overrides or {}).items():
        if name == "thinking" and raw is not None:
            name, raw = "effort", _LEGACY_THINKING.get(str(raw).lower(), raw)
        if name in _SPEC and raw is not None:
            values[name] = _coerce(name, raw, _SPEC[name][1])
    return Inference(**values)


def save(changes: dict) -> Inference:
    """Persist settings (validated + clamped). Takes effect on the next
    request — nothing is latched onto a conversation."""
    for name, raw in changes.items():
        if name == "thinking" and raw is not None:
            name, raw = "effort", _LEGACY_THINKING.get(str(raw).lower(), raw)
        if name not in _SPEC or raw is None:
            continue
        key, default, _lo, _hi = _SPEC[name]
        set_state(key, str(_coerce(name, raw, default)))
    return current()


def defaults() -> dict:
    """The factory defaults, for the UI's reset control."""
    return {name: spec[1] for name, spec in _SPEC.items()}


def bounds() -> dict:
    """[min, max] per numeric setting, so the UI can render honest inputs."""
    return {name: [spec[2], spec[3]] for name, spec in _SPEC.items()
            if spec[2] is not None}


def budget_history(history: list[dict], limit_tokens: int) -> list[dict]:
    """Trim a conversation's prior turns to the history budget: oldest
    first, whole messages, at ~4 characters per token. The most recent
    message is never dropped."""
    if not history:
        return history
    budget = max(0, limit_tokens) * 4
    kept: list[dict] = []
    used = 0
    for message in reversed(history):
        size = len(str(message.get("content", "")))
        if kept and used + size > budget:
            break
        kept.append(message)
        used += size
    return list(reversed(kept))


__all__ = ["Inference", "current", "save", "defaults", "bounds", "budget_history",
           "fields"]
