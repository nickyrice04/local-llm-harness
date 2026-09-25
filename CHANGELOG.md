# Changelog

## 2026-09-24 — a second Seymour beside the first

- **A second instance adopting the first one's MLX engine no longer dies
  on its first handshake probe.** The adopted server is asked what it
  serves (`/v1/models`) and which program it is (`/v1/cache/stats` exists
  only on mlx-vlm), so the requests carry the exact model path the server
  requires instead of a guess.
- The `seymour-full` and `seymour-ui` launch configurations take whatever
  port the desktop app assigns when 8000 is busy (Docker holds it here);
  the isolated twin reads `PORT`.


## 2026-09-16 — the UI overhaul (Nick's mockup, drawn in grape)

- **A new shell.** Three framed columns on a dot-grid page: every panel is
  a `.frame` with a rivet in each corner (two pseudo-elements paint all
  four), one monospace face throughout (the 9 px pixel headline font is
  gone), and the accent hue still drives every color — the mockup was
  drawn in grape, and the six other accents get the same shapes.
- **The rail collapses.** Click the eye (or Settings → Rail) and the left
  column folds to a 62 px icon strip — the nav icons stay, the labels and
  the conversation list go — so the conversation gets the width. The
  choice is a preference like the rest.
- **The look survives a restart.** Preferences now persist on the server
  too (`PUT /api/prefs`, app_state key `ui_prefs`) as well as in the
  browser; the two are reconciled by a timestamp at boot, newer wins.
  Settings shows where the look is saved.
- **Seymour's column is three panels.** SEYMOUR.EXE (the screen, with an
  ONLINE / UNLOADING / OFFLINE reading from `/api/status`), SYSTEM STATUS
  (gpu, memory, this session's context and cache hit — the same numbers
  the ring and the strip show, reported by the chat view, never
  recomputed) and SLOTS, with the package version in the footer.
- **The session surface, restyled.** Tabs left, title and mode centered,
  icon buttons right; both parties get an avatar box; copy / 👍 / 👎 /
  branch are framed buttons with pixel glyphs; the composer's controls
  read clip · workspace · model · ring · send; the strip ends in the
  signal bars (lit while a model is loaded).
- **The icon set is redrawn in outline** (thin one-cell strokes) and grows
  the glyphs the new surface needs: folder, user, chip, ram, lines,
  signal, copy, thumbs, files, more, stop.
- **Fixed on the way (a three-lens review, 17 findings):** the avatar
  frame's height is persisted only from a drag of its grip — a short
  window or a hidden column used to overwrite it; the companion's
  width-drag strip is inside the column's padding (its scroll box had
  clipped it to 2 px); the phone layout flattens every grid variant
  (avatar off, Code pane open); composer and pickers menus open upward
  instead of into the scroll box; the header menu hangs under its own
  row; the prefs push sends only changed keys and reconciles against the
  boot-time stamp, so two browsers merge instead of overwriting; a stats
  reply that lands after the view moved on paints nothing; the Code
  pane re-fits when the rail or the column changes; the session header's
  tabs no longer overflow into the title.
- `scripts/dev_isolated_mode.py` runs a second Seymour beside a live one
  (own data dir, no model, port 8000) — the shared database made the
  setup-mode launcher adopt the running engine and die on its handshake.

## 2026-09-16 — three fixes the eval suite forced, before it graded anything

- **A reply that starts with a sentence and ends with a tool call now runs
  the call**, in Qwen3.8's XML dialect too. Before, "I'll start by
  reading the file…" followed by an XML call ended the run with the raw
  call in the chat and nothing done.
- **A tool argument that looks like JSON (a todo list, a JSON file's
  content) no longer confuses the call parser** when the call is in the
  XML dialect.
- **Effort works on MLX-served models.** The profile now sees the model's
  reasoning channel (it never had on mlx-lm / mlx-vlm), so "low / medium /
  xhigh" turn thinking on instead of silently running with it off. On
  mlx-vlm the three levels are the same level — the server does not pass
  the effort to the template; NOTES.md has the measurement.
- **A tool call that starts after a sentence is a tool call.** The chat
  shows a card for it instead of the raw call text, and a call the reply
  cap cut off gets the "write it in parts" retry instead of ending the
  run with nothing written.
- **check_page works in a session workspace again.** The hidden probe
  loaded the page from the default folder, so every check of a page in a
  chosen workspace "never reported"; the probe now names the session's
  folder.
- **tok/s on the status strip is the engine's measured decode rate**,
  weighted by tokens; the old estimate read hundreds of tok/s on runs that
  thought for minutes before their first visible token.
- **A model that is thinking is no longer killed as "stalled".** The
  watchdog now counts hidden reasoning as activity, and while the model
  thinks the reply placeholder shows how much ("thinking… 4,120
  characters · 38 s"); every round's trace records the reasoning size.
- Stored model profiles re-measure once after this update (the probe
  changed); add-on snapshots taken in the same millisecond no longer
  overwrite each other.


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
