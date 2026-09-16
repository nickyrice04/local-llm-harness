# Changelog

## 2026-09-15 — Overhaul 2: sessions, modes, workspaces, and the Flash-Next backend

What you will notice:

- **A new session starts with two pickers above the composer: the mode
  first, the workspace second.** Standard, PTC, Minimal and Creator (dsh's
  four, same names, same tool sets) need a folder and refuse to start
  without one — the composer says why. Two new modes need no folder at
  all: **Standard Chat** (conversation only, no file access, code is
  written into the chat) and **Research** (deep research and nothing
  else). The mode locks after the first reply; start a new session to
  change it.
- **Every tool of a session is confined to the folder you chose.** The
  picker remembers recent folders and browses for new ones. The Files
  panel (the header's ▥ button) shows that folder, not a built-in one,
  and edits and saves in it.
- **The `+` button is gone.** Type `/` for the commands (`/compact`,
  `/goal`, `/clear-goal`, `/effort`, `/permission`, `/help`, `/new`,
  `/export`, `/feedback`) and `@` for files, folders and sessions; in the
  `@` picker, arrows move, **Tab enters a folder, Left goes up**, Enter
  inserts.
- **Three permission levels — Read, Workspace Write, Full Access** — on the
  composer's shield, enforced in the tool layer and the sandbox, not
  merely displayed. Full Access writes anywhere in your home folder
  (secrets excluded), allows the network, and asks nothing.
- **Effort replaces thinking on/off/auto: off · low · medium · xhigh**, on
  the composer next to the model's name — the vocabulary the model's own
  template accepts.
- **Under the composer, a live strip: turns · steps · tok/s and tokens ·
  cache hit.** Click either half for Session statistics (LLM time, tool
  time, TTFT, TPS) or Token usage (cache hit, uncached and cached input,
  output). The ring next to Send shows how much of the context is used;
  click it for the breakdown (system prompt, tool definitions, messages,
  what compaction removed). All of it comes from the run logs.
- **Under each reply: copy, 👍, 👎, branch, usage, duration, time.** A
  thumbs-down (or any rating with a note) distils one short lesson into
  Memory (category "lesson", capped at 20, at most two ride in a prompt);
  you can see and delete them in the Memory tab.
- **The Runs tab became Trajectory:** every step of a session in order —
  system prompt, your turns, the runtime context Seymour injects, model
  rounds with TTFT and cache hit, each tool call with arguments → result,
  a run_code program's nested calls, ratings — with Input / Model / Tools
  lanes showing where the time went, a search box, Duration / Turns /
  Calls views, and the JSONL export.
- **Deep research is now also a tool** (`deep_research`) in Standard, PTC
  and Creator, so an agent can research and then write the report into
  the workspace; the report itself is unchanged.
- **Creator mode** adds `inspect_runtime` and `write_addon`; add-ons live
  one folder each under `~/.seymour/addons/`, every write takes a
  snapshot, and Settings → Add-ons (or `python -m seymour.revert`) brings
  back any snapshot or base Seymour.
- **An agent may no longer summon other agents.** The `task` / `tasks`
  tools are gone from every mode; you fill the other serving slots.
- **Qwen3.8-Flash-Next loads with its 30 GB n-gram table on SSD**, never
  in memory (74 GB resident instead of 106), and the two models can never
  be loaded together: the Models tab refuses a load that would not fit
  even alone. See NOTES.md for the measured numbers and the one open
  problem with upstream's model code.
- **Comparisons with dsh run against one shared backend**, and every
  result row records which one; a row that hit a different backend is
  marked unusable.
