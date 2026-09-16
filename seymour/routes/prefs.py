"""UI look-and-feel preferences: theme, density, whatever the frontend
decides to remember — kept server-side so a chosen theme survives a
server restart AND a cleared browser.

The store is one JSON object under app_state key "ui_prefs". The server
neither knows nor cares what the keys mean — the frontend owns that
vocabulary and is rewritten far more often than this file — so this is
a bag of scalars with defensive bounds, not a schema. Scalar-only keeps
the merge a plain dict update (a nested value would raise the deep-merge
question, and nothing in a theme picker needs it); bounded so a runaway
frontend loop hits a wall instead of growing the row without limit.

No separate subsystem: the whole feature is a dict and its validation,
which is small enough to live beside the routes that use it.
"""

import json
import math
import re
from typing import Any

from fastapi import APIRouter, HTTPException

from seymour.db import get_state, set_state

router = APIRouter(prefix="/api/prefs")

# The app_state row: one key, one JSON object.
STATE_KEY = "ui_prefs"

# Defensive bounds. A one-user local app never comes near these; they
# exist so a bug in the UI cannot turn one row into a blob.
MAX_KEYS = 64
MAX_STRING_LEN = 200
# Keys: identifier-shaped and at most 64 chars, so a pref name is always
# safe to echo into a CSS class, a data-attribute or a log line.
_KEY_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def _load() -> dict[str, Any]:
    """The stored object, or {} when nothing usable is there.

    Corrupted JSON or a non-object (someone edited the row by hand, or a
    half-written value) reads as empty rather than raising: a bad row
    must never lock the UI out of its own settings, and the next PUT
    simply overwrites it with a clean object.
    """
    raw = get_state(STATE_KEY)
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _validate(update: dict[str, Any]) -> None:
    """Reject anything that isn't a bounded bag of JSON scalars, with a
    message naming the offending key — a frontend developer reading the
    422 should know what to fix without opening this file."""
    for key, value in update.items():
        if not _KEY_RE.match(key):
            raise HTTPException(422, f"pref key {key!r}: use 1-64 chars of [A-Za-z0-9_]")
        # Order matters only for the messages: strings and floats get their
        # own bound checks, everything else is a plain scalar-or-not test.
        if isinstance(value, str):
            if len(value) > MAX_STRING_LEN:
                raise HTTPException(422, f"pref {key!r}: string longer than {MAX_STRING_LEN} chars")
        elif isinstance(value, float):
            # NaN/Infinity parse as JSON on the way in but are not JSON on
            # the way out — json.dumps would write a token no browser reads.
            if not math.isfinite(value):
                raise HTTPException(422, f"pref {key!r}: number must be finite")
        elif not isinstance(value, (bool, int)):
            # None, dict, list — anything that isn't a string/number/bool.
            # (bool is spelled out for the reader; isinstance(True, int) is
            # already True in Python, so int alone would admit it.)
            raise HTTPException(422, f"pref {key!r}: value must be a string, number or boolean")


def _merge(update: dict[str, Any]) -> dict[str, Any]:
    """Validate, lay the update over what is stored, persist, return.
    The merge is what makes partial updates work: the theme picker sends
    {"theme": "dark"} and never has to know what else is saved."""
    _validate(update)
    merged = _load() | update
    if len(merged) > MAX_KEYS:
        raise HTTPException(422, f"at most {MAX_KEYS} prefs may be stored")
    set_state(STATE_KEY, json.dumps(merged))
    return merged


def _payload(prefs: dict[str, Any]) -> dict:
    # `saved` tells the frontend whether there is anything to apply, so it
    # can fall back to its own defaults without inspecting the object.
    return {"prefs": prefs, "saved": bool(prefs)}


@router.get("")
async def get_prefs():
    """What is saved; {} and saved=false when nothing is."""
    return _payload(_load())


@router.put("")
async def put_prefs(body: dict[str, Any]):
    """Merge a partial update over the stored prefs. A non-object body is
    a 422 from the type annotation; a bad key or value is a 422 from
    _validate — nothing is written unless the whole update is good."""
    return _payload(_merge(body))


@router.delete("")
async def delete_prefs():
    """Forget everything; the UI goes back to its defaults."""
    set_state(STATE_KEY, "{}")
    return _payload({})
