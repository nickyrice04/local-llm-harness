# Overhaul 2 — UI review draft (Job 2)

Reviewed 2026-09-16 at http://localhost:8765 (1024x768 pane, dark theme, model Qwen3.8-Flash-Next-4bit) while four
eval runs were executing; nothing was sent to the model. Reference: dsh screenshots 01–09 in research/overhaul2-images.
Session used for numbers: "Create Quarterly Deck from CSV and Brief" (id fb7dfc02-8e09-4b28-9738-04f1a66e20bd).

## 1. Surface-by-surface

| dsh | Seymour equivalent | Verdict | Evidence |
|---|---|---|---|
| 01 composer | pickers row (mode FIRST, workspace SECOND), textarea, 📎, 🛡 Workspace Write, model+effort, context ring, ↑ | matches intent | DOM order: `Creator mode ▾`, `📁 seymour-guide ▾`, textarea, attach (title "Attach files (pdf, docx, csv, md, images…)"), `🛡 Workspace Write ▾` (title explains the level), `Qwen3.8-Flash-Next-4bit Medium ▾`, ring ("context: no run yet"), ↑ "Send (Enter)". No `+`. BUT the red ■ Stop is rendered beside ↑ on every session (see fix 1). |
| 02 mode menu | `.menu-wrap` with six `button.menu-item` rows | matches intent | Standard, PTC, Minimal, Creator ✓, Standard Chat, Research; descriptions; "Needs no workspace." note on the last two. "X mode needs a workspace folder — pick one above" reason lives under the composer (chat.ts:471), not observed (workspace was set). No role/aria on the menu. |
| 03 `@` menu | `.input-menu` "Files & folders" | matches intent | ArrowDown moved the highlight; Tab entered `.dsh-web/` (head "Files & folders · .dsh-web/", value `@.dsh-web/`); Left went back up (value `@`); Enter (dispatched) inserted `@.claude ` and closed. Highlighted row shows "Browse folder Tab · Enter". 💬 session rows follow the files with no "Sessions" divider; "← up a level" hint shown even at the root. |
| 04 session view | title · "Standard mode · pptx" · Chat/Trajectory · … · ▥; message action bar | matches intent | Bar: `copy` (title "copy the reply as Markdown"), 👍, 👎 (title says a lesson may be distilled), `branch`, `usage 107K tok`, `ran for 3m48s`, `03:47 AM`. Mode and workspace pickers disabled with 🔒 after the first reply; mode title says "locked after the first reply — start a new session"; workspace title is only the path. |
| 05 Session statistics | strip button "1 turn 12 steps · 35.9 tok/s" → popover | matches | LLM time 3m44s = llm_s 224.11; Tool time 4.0s = tool_s 3.97; TTFT 8.6s = ttft_s 8.62 (ttft_sum/ttft_rounds); TPS 35.9 = tps; plus a Model row. |
| 06 Token usage | strip button "107K tok · Cache hit 0%" → popover | matches | 106,929 / 0% / 102,598 / 0 / 4,331 = tokens.{total,cache_hit,uncached_input,cached_input,output}; "12 round(s) reported by the engine" = measured_rounds. |
| 07 Files panel | ▥ opens a 474px code pane on the right | partial | Tab read "▤ seymour-guide" on first open inside the pptx session; after clicking it: "▤ pptx", title = pptx path, rows brief.txt, quarterly.csv — but the tree stayed hidden (`.code-tree-list` not visible) behind "Open a file from the workspace, or watch Live…". With the pane open at 1024px the document scrollWidth is 1036 (horizontal overflow) and the composer/strip wrap onto 2–3 lines. |
| 08 Trajectory | tab with Duration/Turns/Calls, run selector, search, Open chat, Export .jsonl; Input/Model/Tools lanes; rows | matches intent (richer) | Lanes: Input 1 seg, Model 12, Tools 8, "228.1s of wall-clock across 1 run(s)"; 53 rows: SYSTEM (~4008 + ~2923 tool tokens), TURN 1, USER, CONTEXT, MODEL "round 1 · 5 messages · max 8192 tokens · thinking off", ASSISTANT "(tool call) · 5.84s · TTFT 4.84s", TOOL args → result, NOTE, CHECK. At 375px rows ellipsize, no horizontal scroll. |
| 09 context ring | ring button → popover | matches (honest) | "4% of context used ~11K / 250K; System prompt ~4.0K (est.); Tool definitions ~2.9K; Messages ~4.1K; no compaction yet" = context.{used 11027, window 250000, system 4008 with system_measured=false → "(est.)", tools 2923, messages 4096}. |

Every number on the strip, the three popovers and the message bar traced to `GET /api/sessions/<id>/stats`; none was invented.
Dark contrast: body text rgb(224,231,218) on rgb(23,26,20) ≈ 15:1; `.muted` rgb(140,152,129) ≈ 5.8:1 (AA pass at 11–14px).
Focus order (main): Chat, Trajectory, …, ▥, mode, workspace, textarea, 📎, 🛡, model/effort, ring, ↑, ■ — sensible; `/` and `@` menus keep focus in the textarea.

## 2. Fixes, ranked by value (no source edited)

1. **Stop ■ and Send ↑ are both always visible** — `hidden` is set in chat.ts:449/603/686 but `.send-btn { display:inline-flex }` (static/styles.css:1499) overrides the UA `[hidden]` rule; `getComputedStyle` shows `flex`, opacity 1 on a finished session. Add `.send-btn[hidden] { display:none }`. Honesty-of-state bug and a mis-click hazard while another session is running.
2. **Phone width with the code pane open is broken** — at 375px the sidebar became a full-height column, `main` shrank to 91px (textarea 63px), pickers/tabs extend to x=458 (clipped, not scrollable). `@media (max-width: 900px)` (styles.css:1074) does not cover the grid used when `#code-pane` is open; stack or auto-hide the pane below 900px (styles.css, code.ts applyTree/saveLayout).
3. **Files panel shows a placeholder instead of the tree** and its label is stale until clicked ("seymour-guide" inside the pptx session) — render the tree by default in the narrow pane and re-run `renderTabs()` on session switch (frontend/src/code.ts:313–352); also remove the 12px horizontal overflow at 1024px (styles.css @media 1100 / #code-pane width).
4. **No ARIA at all** — 0 `aria-*`/`role` attributes in chat.ts, trajectory.ts, static/index.html. Pickers need `aria-expanded`, menus `role="menu"/"listbox"` with `aria-selected` on the highlighted `@` row, icon buttons (📎, ▥, …, ring, ■) need `aria-label` (📎 has empty text, title only), the status strip `aria-live="polite"`.
5. **`@` menu polish** — add a "Sessions" head before the 💬 rows and cap/dedupe them (20+ rows, many identical titles); hide "← up a level" at the root (chat.ts:513–522); give Enter/Tab hints on non-highlighted rows the same muted `.key-hint` style so the selected row does not jump in width.
6. **Composer/strip wrapping at < ~780px content width** — with the pane open the model button wraps to 3 lines and each strip part to 2. Let `.model-effort .model-name` truncate (max-width + ellipsis, title keeps the full id) and `.status-strip { flex-wrap: wrap }` (styles.css:1490–1504).
7. **Locked workspace picker has no reason** — title is the path; mirror the mode picker's "locked after the first reply" text and keep the path on a second line (chat.ts:375).
8. **Mobile nav eats a third of the screen** — 9 nav buttons wrap into a 271px-tall header at 375px (styles.css:1074–1090 `#nav { flex-wrap: wrap }`); one scrollable row or a menu button.
9. **Sidebar session list** — 150+ rows with many duplicate titles, no search/grouping (accessibility read truncated at 27K chars); add a filter box and group by day or workspace (frontend/src/sessions.ts).
10. **Session not reflected in the URL** — `location.href` stays `/` after opening a session, so no deep link or share; push `#/session/<id>` (frontend/src/main.ts, session.ts).
11. **Theme follows the OS but not a live change** — emulating `prefers-color-scheme: light` left `data-theme="dark"` (theme.ts:114/140 has a change listener; a saved preference may win). Verify the listener path and expose the current source ("System") in Settings.
12. **Default mode is the last-used one (Creator)** — dsh opens on Standard; either persist visibly ("last used") or reset to Standard for a new session (chat.ts pickers row).

## 3. Not verified, and why

- Real Return/Backspace from the automation never reached the page (Return with the `@` menu open left the value `@`); Enter and Escape were verified by dispatching `KeyboardEvent`s (Enter inserted `@.claude `, Escape closed the `/`, `@` and stats popovers). Native key behaviour of the mode/workspace/permission menus (arrow keys inside them) untested.
- Disabled-state reasons in the mode menu with no workspace chosen: a workspace was always set; the reason string exists in chat.ts:471 but was not seen rendered.
- Light theme contrast: color-scheme emulation did not flip the theme (see fix 11); only dark was measured.
- `/help`, 👍/👎 feedback, branch, rename, export: not clicked, to avoid adding sessions/log rows during the eval runs; `/` menu contents were read (compact, goal, clear-goal, effort, permission, help, new, export, feedback).
- Live-run surfaces (approval card, streaming, Stop) — no model traffic allowed; the Stop finding is from CSS/computed style, not from a run.
- Phone width of the chat WITHOUT the code pane: the mobile resize reloaded the page into a new session with the pane still open; only the Trajectory view was measured clean at 375px.
- Files tree contents beyond two rows and the Live/preview tabs of the code pane; Settings and Memory pages (skipped for budget).
