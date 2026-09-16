"""Feedback → lessons: the thumbs feed the LOCAL system.

In dsh, thumbs up / down go back to DeepSeek. In Seymour they must make
THIS harness better over time, under Nick's constraints: no weight
changes, no fine-tuning; the prompt must not balloon; manual and
optional. The mechanism, in three bounded steps:

1. A rating is a first-class RunEvent ("feedback": rating, note, which
   message) on the run that produced the reply — so every lesson is
   traceable to the exchange it came from, and the Trajectory shows it.

2. A DOWN-vote (or any vote with a note) is distilled, quietly at Tier 3,
   into ONE short lesson: "When asked to <situation>, <do/avoid>." The
   model sees the request, the reply's head and the person's note, and
   answers with the lesson or NONE. An UP-vote without a note reinforces
   nothing new — it marks the run as good in the log, which the eval
   tooling can read.

3. The lesson lands in the existing Memory store (kind="lesson",
   source="feedback"): visible in the Memory tab, deletable, pinnable,
   searchable. It is CAPPED at MAX_LESSONS; past the cap the oldest
   unpinned lesson is deleted. Lessons reach a prompt only through the
   store's retrieval — the same hybrid vector + keyword gate every
   memory passes — and at most MAX_INJECTED lessons ride in one prompt,
   in the changing tail under their own heading, so a rating can never
   silently grow the prompt: the ceiling is two short lines.

How a person inspects and deletes what it learned: Memory tab → the
"lesson" chips (or GET /api/memories); delete like any memory. How they
turn it off: never rate. Nothing else reads the ratings.
"""

import json
import logging

from seymour import runtime
from seymour.db import MemoryEntry, Run, RunEvent, SessionLocal
from seymour.engine.adapter import GenerationRequest
from seymour.events import bus
from seymour.memory.store import add_memory
from seymour.prompts import load
from seymour.scheduler.tiers import PreemptedError, Tier

logger = logging.getLogger(__name__)

MAX_LESSONS = 20          # the store's cap on kind="lesson" rows
MAX_INJECTED = 2          # the prompt's cap per turn
MAX_NOTE_CHARS = 1000
RATINGS = ("positive", "negative")


def record_event(run_id: str, rating: str, note: str, message_index: int) -> bool:
    """Append the feedback event to the run's log; False if no such run."""
    with SessionLocal() as db:
        run = db.get(Run, run_id)
        if run is None:
            return False
        seq = (db.query(RunEvent).filter_by(run_id=run_id).count()) + 1
        db.add(RunEvent(run_id=run_id, seq=seq, type="feedback",
                        data=json.dumps({"rating": rating, "note": note[:MAX_NOTE_CHARS],
                                         "message_index": message_index}, ensure_ascii=False)))
        db.commit()
    bus.publish("run", "feedback", run_id=run_id, rating=rating)
    return True


def _enforce_cap() -> int:
    """Delete the oldest unpinned lessons past the cap; returns how many."""
    with SessionLocal() as db:
        rows = (db.query(MemoryEntry).filter_by(kind="lesson")
                .order_by(MemoryEntry.created_at.asc()).all())
        extra = len(rows) - MAX_LESSONS
        removed = 0
        for row in rows:
            if extra <= 0:
                break
            if row.pinned:
                continue
            db.delete(row)
            removed += 1
            extra -= 1
        db.commit()
    return removed


async def distill(request_text: str, reply_text: str, rating: str, note: str) -> dict | None:
    """Ask the model for ONE lesson (or none). Returns the stored memory
    row's summary, or None when nothing was worth keeping."""
    if runtime.scheduler is None:
        return None
    prompt = load("lesson_distill", request=request_text[:1500], reply=reply_text[:1500],
                  rating=rating, note=(note or "(no note)")[:MAX_NOTE_CHARS])
    request = GenerationRequest(messages=[{"role": "user", "content": prompt}],
                                max_tokens=400, temperature=0.2,
                                template_kwargs={"enable_thinking": False})
    try:
        text = await runtime.scheduler.complete(Tier.BACKGROUND_AGENT, request, label="memory:lesson")
    except PreemptedError:
        return None
    except Exception:
        logger.exception("lesson distillation failed")
        return None
    lesson = text.strip().splitlines()[0].strip() if text.strip() else ""
    lesson = lesson.strip("-• ").strip()
    if not lesson or lesson.upper().startswith("NONE") or len(lesson) < 12:
        return None
    if not lesson.lower().startswith("when "):
        lesson = "When " + lesson[0].lower() + lesson[1:]
    result = await add_memory(lesson[:300], kind="lesson", source="feedback")
    _enforce_cap()
    return {"id": result.get("id"), "lesson": lesson[:300], "duplicate": bool(result.get("duplicate"))}


def format_for_prompt(lessons: list[dict]) -> str:
    """The changing-tail block: at most MAX_INJECTED one-line lessons."""
    kept = lessons[:MAX_INJECTED]
    if not kept:
        return ""
    return "Lessons from your person's ratings of earlier replies:\n" + "\n".join(
        f"- {m['content']}" for m in kept)
