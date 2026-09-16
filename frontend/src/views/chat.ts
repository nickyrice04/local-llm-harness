/** chat.ts — the command center: one composer, six modes, one executor.
 *
 * The 2026-09-15 surface (dsh-informed, in Seymour's own language):
 *
 *   NEW SESSION   mode picker FIRST (it decides what the rest means),
 *                 workspace picker SECOND (the biggest gap closed: the
 *                 agent now knows where to read, write and edit), then
 *                 one composer card: paperclip, permission (shield),
 *                 model + effort, send. No `+` button: `/` in the
 *                 composer opens the commands, `@` the files/folders/
 *                 sessions picker (Tab enters a folder, Left goes up).
 *   IN SESSION    header with title, mode, Chat | Trajectory tabs, the
 *                 `…` menu (download the log) and the Files-panel toggle;
 *                 the same composer; under it the live status strip
 *                 (turns · steps · tok/s — tokens · cache hit) whose
 *                 halves open Session statistics and Token usage; the
 *                 context ring opens the breakdown. Every number comes
 *                 from the run logs (/api/sessions/{id}/stats), never
 *                 from the UI's own guesses.
 *   MESSAGES      under each reply: copy, thumbs up / down (feeds the
 *                 local lessons store, see memory/lessons.py), branch,
 *                 usage, duration, time.
 *   LOCK          once the model has produced anything the mode and the
 *                 workspace are locked (the pickers say so); permission
 *                 and effort still change. Switching = a new session.
 *
 * Streaming rules kept from the walking skeleton: model output renders
 * via md.ts's sanitizing gate; SSE frames are reassembled with proper
 * buffering (api.readSSE); Stop is an explicit cancel route; runs are
 * detached server-side and re-attach on reopen.
 */

import { get, post, readSSE } from "../api";
import { on } from "../bus";
import { el, mount } from "../dom";
import { icon } from "../icons";
import { renderMarkdown } from "../md";
import type { ViewHandle } from "../main";
import { show as showView } from "../main";
import { drawScene } from "../avatar/scene";
import { openDocument } from "../docviewer";
import { isVisible as filesVisible, openFile as openInCode, show as showFiles } from "../code";
import { cardProgress, cardSettle, codeCard } from "../codecard";
import { todoPanel, todoUpdate, toolCard, toolCardSettle, type ToolResult } from "../toolcards";
import { refreshSessions } from "../sessions";
import * as session from "../session";
import { ACCENTS, prefs, resolvedTheme } from "../theme";
import { setVitals } from "../avatar/window";

/** The active conversation id — module-level so it survives view switches. */
let sessionId: string | null = null;
let sessionKind: string | null = null;        // legacy: "research"/"agent" conversations keep their feed

/** Called by other views: preselect a mode for the next session. */
export function presetMode(m: string): void {
  session.setDraft({ mode: m === "agent" ? "standard" : m });
}
export function presetSession(id: string): void { sessionId = id; sessionKind = null; }
export function presetNew(): void { sessionId = null; sessionKind = null; session.setCurrentSession(null); setVitals(null); }
export function currentSessionId(): string | null { return sessionId; }

interface Attachment { id: string; name: string; kind: string; }
const KIND_LABEL: Record<string, string> = { chat: "regular chat", agent: "agent task", research: "deep research" };
const RESEARCH_PHASES: Record<string, string> = {
  planning: "breaking the question into sub-questions", searching: "deciding what to search",
  reading: "reading pages", writing: "updating the draft report",
  deciding: "deciding whether to keep going", finalizing: "polishing the final report",
};
const EFFORT_LABEL: Record<string, string> = { off: "Off", low: "Low", medium: "Medium", xhigh: "X-High" };

function fmtTok(n: number | null | undefined): string {
  if (n == null) return "—";
  return n >= 10_000 ? `${(n / 1000).toFixed(0)}K` : n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(n);
}
function fmtDur(s: number | null | undefined): string {
  if (s == null) return "—";
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)}s`;
  const m = Math.floor(s / 60); return `${m}m${String(Math.round(s - m * 60)).padStart(2, "0")}s`;
}

export function show(container: HTMLElement): ViewHandle {
  const subs: (() => void)[] = [];
  let aborter: AbortController | null = null;
  let attachments: Attachment[] = [];
  let reloadTimer: number | null = null;
  let pendingReload = false;
  let destroyed = false;
  let openMenu: HTMLElement | null = null;      // whichever floating menu/popover is open
  let stats: any = null;                        // the session's folded statistics (server)
  let runStats: Record<string, any> = {};       // run id → the run's own end stats (usage lines)
  let modelName = "";                           // the loaded model (status)
  let engineName = "";                          // the serving program (status) — the effort note reads it

  // ---- The message column -------------------------------------------------
  const log = el("div.chat-log");
  let heroTicker: number | null = null;

  function renderHero(): void {
    const hour = new Date().getHours();
    const hello = hour < 5 ? "Up late? Me too." : hour < 12 ? "Good morning!" : hour < 18 ? "Good afternoon!" : "Good evening!";
    const canvas = el("canvas.hero-canvas") as unknown as HTMLCanvasElement;
    canvas.width = 256; canvas.height = 140;
    let frame = 0;
    const paint = () => drawScene(canvas.getContext("2d")!, {
      state: "play", frame, blink: frame === 1 && Math.random() < 0.3, onBattery: false, theme: resolvedTheme(),
      avatarHue: prefs().avatarHue, screen: prefs().avatarScreen, accentHue: ACCENTS[prefs().accent] ?? 90,
    });
    if (heroTicker !== null) clearInterval(heroTicker);
    heroTicker = setInterval(() => { frame = 1 - frame; paint(); }, 600) as unknown as number;
    paint();
    mount(log, el("div.hero", {}, canvas, el("h2", {}, hello),
      el("p.muted", {}, "Pick a mode and a workspace, then ask. / for commands, @ for files.")));
  }
  function clearHero(): void {
    if (heroTicker !== null) { clearInterval(heroTicker); heroTicker = null; }
    log.querySelector(".hero")?.remove();
  }

  /** Append one message row; returns the body element. */
  function row(role: "user" | "assistant", text: string, index = -1, runId = ""): HTMLElement {
    clearHero();
    const body = el("div.msg-body", {});
    if (role === "assistant") { if (text) renderMarkdown(body, text); }
    else body.textContent = text;
    const rowEl = role === "assistant"
      ? el("div.msg-row.assistant", {}, el("div.msg-avatar", { title: "Seymour" }, icon("eye")), body)
      : el("div.msg-row.user", {}, el("div.msg-avatar.user", { title: "you" }, icon("user")), body);
    rowEl.dataset.index = String(index);
    if (runId) rowEl.dataset.run = runId;
    log.append(rowEl);
    if (role === "assistant" && index >= 0) rowEl.after(actionsBar(index, runId, text));
    rowEl.scrollIntoView({ block: "end" });
    return body;
  }

  /** The actions under a reply: copy · 👍 · 👎 · branch · usage · duration · time. */
  function actionsBar(index: number, runId: string, raw: string, live?: Record<string, any>): HTMLElement {
    const bar = el("div.msg-actions");
    const copyLabel = el("span", {}, "copy");
    const copy = el("button.act", { type: "button", title: "copy the reply as Markdown", onclick: () => { void navigator.clipboard?.writeText(raw); copyLabel.textContent = "copied"; setTimeout(() => (copyLabel.textContent = "copy"), 1200); } }, icon("copy"), copyLabel);
    const up = el("button.act", { type: "button", title: "good reply — recorded on this run's log", "aria-label": "good reply", onclick: () => { up.classList.add("rated"); down.classList.remove("rated"); rate(index, "positive", bar); } }, icon("thumbup"));
    const down = el("button.act", { type: "button", title: "poor reply — recorded, and a lesson may be distilled (Memory → lesson)", "aria-label": "poor reply", onclick: () => { down.classList.add("rated"); up.classList.remove("rated"); rate(index, "negative", bar); } }, icon("thumbdown"));
    const branch = el("button.act", { type: "button", title: "branch a new session from this point", onclick: () => void branchAt(index) }, icon("branch"), "branch");
    bar.append(copy, up, down, branch);
    const r = live ?? runStats[runId] ?? null;
    if (r) {
      const used = (r.tokens_prompt ?? 0) + (r.tokens_cached ?? 0) + (r.tokens_generated ?? r.generated_tokens ?? 0);
      if (used) bar.append(el("span.act-meta", { title: `prompt ${fmtTok(r.tokens_prompt)} · cached ${fmtTok(r.tokens_cached)} · output ${fmtTok(r.tokens_generated ?? r.generated_tokens)}` }, `usage ${fmtTok(used)} tok`));
      if (r.seconds ?? r.elapsed_s) bar.append(el("span.act-meta", {}, `ran for ${fmtDur(r.seconds ?? r.elapsed_s)}`));
      if (r.decode_tps) bar.append(el("span.act-meta", {}, `${Number(r.decode_tps).toFixed(0)} tok/s`));
    }
    if (live?.at || r?.created_at) {
      const when = new Date(live?.at ?? r.created_at);
      bar.append(el("span.act-meta", {}, when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })));
    }
    return bar;
  }

  async function rate(index: number, rating: "positive" | "negative", bar: HTMLElement): Promise<void> {
    if (!sessionId) return;
    bar.querySelector(".rate-note")?.remove();
    const note = el("input.rate-note", { placeholder: rating === "negative" ? "what should it have done? (optional)" : "note (optional)", autocomplete: "off" }) as HTMLInputElement;
    const send = async () => {
      note.disabled = true;
      try {
        const result = await post<{ recorded: boolean; learned: { lesson: string } | null }>(`/api/sessions/${sessionId}/rate`, { message_index: index, rating, note: note.value.trim() });
        note.replaceWith(el("span.act-meta", {}, result.learned ? `learned: ${result.learned.lesson}` : (result.recorded ? "recorded" : "no run to record on")));
      } catch (error: any) { note.replaceWith(el("span.act-meta", {}, error?.message ?? "failed")); }
    };
    note.onkeydown = (ev) => { if (ev.key === "Enter") void send(); if (ev.key === "Escape") note.remove(); };
    bar.append(note); note.focus();
    if (rating === "positive") { void send(); }          // an up-vote records at once; a note is optional afterwards
  }

  async function branchAt(index: number): Promise<void> {
    if (!sessionId) return;
    try {
      const made = await post<{ session_id: string }>(`/api/sessions/${sessionId}/branch`, { up_to: index });
      presetSession(made.session_id);
      refreshSessions();
      void openSession(made.session_id);
    } catch (error: any) { sysNote(error?.message ?? "could not branch"); }
  }

  let approvalCard: HTMLElement | null = null;
  function askApproval(ask: { run_id: string; summary: string }): void {
    clearHero(); approvalCard?.remove();
    const answer = async (allow: boolean) => {
      approvalCard?.remove(); approvalCard = null;
      try { await post(`/api/runs/${ask.run_id}/approve`, { allow }); } catch { /* moved on */ }
    };
    const card = el("div.sys-note.approval", {}, el("div", {}, `Seymour wants to ${ask.summary}.`),
      el("div.approval-actions", {},
        el("button.primary", { type: "button", onclick: () => answer(true) }, "Allow for this task"),
        el("button", { type: "button", onclick: () => answer(false) }, "Not this time")));
    approvalCard = card; log.append(card); card.scrollIntoView({ block: "end" });
  }
  let questionCard: HTMLElement | null = null;
  function askQuestion(q: { run_id: string; question: string; options?: string[] }): void {
    clearHero(); questionCard?.remove();
    const reply = async (text: string) => {
      questionCard?.remove(); questionCard = null; row("user", text || "(skipped)");
      try { await post(`/api/runs/${q.run_id}/answer`, { answer: text }); } catch { /* moved on */ }
    };
    const free = el("input", { placeholder: "your answer…", autocomplete: "off" }) as HTMLInputElement;
    free.style.flex = "1";
    const form = el("form.row", { onsubmit: (ev: Event) => { ev.preventDefault(); void reply(free.value.trim()); } },
      free, el("button.primary", {}, "Answer"), el("button", { type: "button", onclick: () => void reply("") }, "Skip"));
    const card = el("div.sys-note.approval", {}, el("div", {}, `Seymour asks: ${q.question}`),
      (q.options ?? []).length ? el("div.approval-actions", {}, ...(q.options ?? []).map((o) => el("button", { type: "button", onclick: () => void reply(o) }, o))) : null,
      form);
    questionCard = card; log.append(card); card.scrollIntoView({ block: "end" }); free.focus();
  }
  function resolveApproval(allowed: boolean): void {
    approvalCard?.remove(); approvalCard = null;
    if (!allowed) sysNote("Declined — Seymour left your files alone.");
  }
  function sysNote(text: string): void {
    clearHero(); const note = el("div.sys-note", {}, text); log.append(note); note.scrollIntoView({ block: "end" });
  }

  // ---- The legacy live job feed (research/agent conversations from before) ----
  let liveJobId: string | null = null;
  let liveKind: "agent" | "research" = "agent";
  let feedCard: HTMLElement | null = null;
  let feedBody: HTMLElement | null = null;
  function ensureFeed(kind: "agent" | "research"): HTMLElement {
    if (feedBody) return feedBody;
    clearHero(); liveKind = kind;
    const head = el("div.feed-head", {});
    head.append(icon(kind), document.createTextNode(`${KIND_LABEL[kind]} — live`));
    head.append(el("button.feed-cancel", { type: "button", title: "stop this run", onclick: async () => {
      if (!liveJobId) return;
      try { await post(liveKind === "research" ? `/api/research/${liveJobId}/cancel` : `/api/tasks/${liveJobId}/cancel`); } catch { /* done */ }
    } }, "Cancel"));
    feedBody = el("div.job-feed");
    feedCard = el("div.msg-row.assistant", {}, el("div.msg-avatar", {}, icon(kind)), el("div.msg-body.job-live", {}, head, feedBody));
    log.append(feedCard); feedCard.scrollIntoView({ block: "end" });
    return feedBody;
  }
  function feedLine(text: string): void {
    const body = ensureFeed(liveKind); body.append(el("div.feed-line", {}, text));
    while (body.children.length > 200) body.firstChild?.remove();
    body.scrollTop = body.scrollHeight;
  }
  function finishFeed(text: string): void {
    feedLine(text); feedCard?.classList.add("done"); liveJobId = null;
    if (reloadTimer !== null) clearTimeout(reloadTimer);
    reloadTimer = setTimeout(() => { if (aborter) { pendingReload = true; return; } if (sessionId) openSession(sessionId); refreshSessions(); }, 400) as unknown as number;
  }
  function clearFeed(): void { feedCard?.remove(); feedCard = null; feedBody = null; }

  // ---- Statistics: the strip, the popovers, the ring ---------------------------
  async function refreshStats(): Promise<void> {
    if (!sessionId) { stats = null; runStats = {}; setVitals(null); renderStrip(); return; }
    const id = sessionId;
    let fetched: any = null;
    try {
      fetched = await get<any>(`/api/sessions/${sessionId}/stats`);
    } catch { fetched = null; }
    // The view may have moved on while the request was out (a click on
    // another conversation, a destroy): a late reply must paint nothing.
    if (destroyed || sessionId !== id) return;
    stats = fetched;
    runStats = {};
    for (const r of stats?.runs ?? []) runStats[r.id] = { ...(r.stats ?? {}), created_at: r.created_at };
    // The companion's SYSTEM STATUS shows the same reading as the ring —
    // reported, never recomputed (window.ts only paints it). A failed
    // fetch reads "no run yet", not "no session": the session is open.
    const ctx = stats?.context;
    setVitals(ctx ? { used: ctx.used ?? 0, window: ctx.window ?? 0, cacheHit: stats.tokens?.cache_hit ?? null }
                  : { used: 0, window: 0, cacheHit: null });
    renderStrip();
  }

  const strip = el("div.status-strip");
  const signal = el("span.strip-signal", { title: "the engine link: lit while a model is loaded" }, icon("signal"));
  const ring = el("button.ctx-ring", { type: "button", title: "context used — click for the breakdown", "aria-label": "context used" });
  function renderRing(): void {
    const c = stats?.context;
    const window_ = c?.window || 0;
    const pct = window_ ? Math.min(100, Math.round(100 * (c.used || 0) / window_)) : 0;
    const r = 8, circ = 2 * Math.PI * r;
    ring.innerHTML = "";                                        // our own SVG, no model text
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 22 22"); svg.setAttribute("width", "22"); svg.setAttribute("height", "22");
    const back = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    back.setAttribute("cx", "11"); back.setAttribute("cy", "11"); back.setAttribute("r", String(r)); back.setAttribute("class", "ring-back");
    const fill = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    fill.setAttribute("cx", "11"); fill.setAttribute("cy", "11"); fill.setAttribute("r", String(r)); fill.setAttribute("class", "ring-fill");
    fill.setAttribute("stroke-dasharray", `${(circ * pct) / 100} ${circ}`); fill.setAttribute("transform", "rotate(-90 11 11)");
    svg.append(back, fill); ring.append(svg);
    ring.title = window_ ? `${pct}% of context used · ~${fmtTok(c.used)} / ${fmtTok(window_)} — click for the breakdown` : "context: no run yet";
    ring.onclick = (ev) => { ev.stopPropagation(); openPopover(ring, contextPopover(), true); };
  }
  function renderStrip(): void {
    renderRing();
    signal.classList.toggle("on", !!modelName);
    if (!sessionId || !stats) { mount(strip, signal); return; }
    const t = stats.tokens ?? {};
    const left = el("button.strip-part", { type: "button", title: "session statistics" },
      icon("bolt"), ` ${stats.turns} turn${stats.turns === 1 ? "" : "s"} ${stats.steps} step${stats.steps === 1 ? "" : "s"} · ${stats.tps != null ? stats.tps + " tok/s" : "tok/s not measured"}`);
    left.onclick = (ev) => { ev.stopPropagation(); openPopover(left, statsPopover(), true); };
    const right = el("button.strip-part", { type: "button", title: "token usage" },
      `${fmtTok(t.total)} tok · Cache hit ${t.cache_hit != null ? Math.round(t.cache_hit * 100) + "%" : "not measured"}`);
    right.onclick = (ev) => { ev.stopPropagation(); openPopover(right, tokensPopover(), true); };
    mount(strip, left, el("span.strip-sep", {}, "•"), right, signal);
  }
  function kv(label: string, value: string): HTMLElement { return el("div.pop-row", {}, el("span.muted", {}, label), el("span.pop-val", {}, value)); }
  function statsPopover(): HTMLElement {
    return el("div.popover", {}, el("div.pop-title", {}, icon("bolt"), " Session statistics"),
      kv("LLM time", fmtDur(stats.llm_s)), kv("Tool time", fmtDur(stats.tool_s)),
      kv("Avg time to first token (TTFT)", stats.ttft_s != null ? fmtDur(stats.ttft_s) : "not measured"),
      kv("Tokens per second (TPS)", stats.tps != null ? `${stats.tps} tok/s` : "not measured"),
      kv("Model", stats.context?.model_id || modelName || "—"));
  }
  function tokensPopover(): HTMLElement {
    const t = stats.tokens ?? {};
    return el("div.popover", {}, el("div.pop-title", {}, "Token usage", el("span.grow"), el("span.pop-val", {}, `${(t.total ?? 0).toLocaleString()} tok`)),
      kv("Cache hit", t.cache_hit != null ? `${Math.round(t.cache_hit * 100)}%` : "not measured"),
      kv("Uncached input", `${(t.uncached_input ?? 0).toLocaleString()} tok`),
      kv("Cached input", `${(t.cached_input ?? 0).toLocaleString()} tok`),
      kv("Output", `${(t.output ?? 0).toLocaleString()} tok`),
      el("p.muted.pop-note", {}, t.measured_rounds ? `${t.measured_rounds} round(s) reported by the engine` : "the engine reported no per-request counts"));
  }
  function contextPopover(): HTMLElement {
    const c = stats?.context;
    if (!c) return el("div.popover", {}, el("p.muted", {}, "No run yet — the breakdown appears after the first reply."));
    const pct = c.window ? Math.min(100, Math.round(100 * c.used / c.window)) : 0;
    const bar = el("div.ctx-bar");
    for (const [key, cls] of [["system", "sys"], ["tools", "tools"], ["messages", "msgs"]] as const) {
      const seg = el("div", { className: `ctx-seg ${cls}` }); seg.style.width = c.window ? `${100 * c[key] / c.window}%` : "0";
      bar.append(seg);
    }
    return el("div.popover", {}, el("div.pop-title", {}, el("strong", {}, `${pct}%`), " of context used", el("span.grow"), el("span.pop-val", {}, `~${fmtTok(c.used)} / ${fmtTok(c.window)}`)), bar,
      el("div.pop-row", {}, el("span.ctx-dot.sys"), el("span.muted", {}, "System prompt"), el("span.pop-val", {}, `~${fmtTok(c.system)}${c.system_measured ? "" : " (est.)"}`)),
      el("div.pop-row", {}, el("span.ctx-dot.tools"), el("span.muted", {}, "Tool definitions"), el("span.pop-val", {}, `~${fmtTok(c.tools)}`)),
      el("div.pop-row", {}, el("span.ctx-dot.msgs"), el("span.muted", {}, "Messages"), el("span.pop-val", {}, `~${fmtTok(c.messages)}`)),
      c.compacted_away ? el("p.muted.pop-note", {}, `compaction has removed ~${fmtTok(c.compacted_away)} tokens from the live prompt; what the cache reuses is the cached-input line in Token usage`) : el("p.muted.pop-note", {}, "no compaction yet in this session"));
  }

  // ---- Floating menus --------------------------------------------------------------
  function closeMenu(): void { openMenu?.remove(); openMenu = null; }
  function openPopover(anchor: HTMLElement, content: HTMLElement, up = false): void {
    closeMenu();
    // `up`: the anchor sits at the bottom of the column (the ring, the
    // strip, and every picker in the composer or the pickers row), so the
    // popover opens above it instead of below the fold — where #view's
    // scroll box would clip it (the 2026-09-16 review).
    const openUp = up || anchor.closest(".composer-bottom, .sess-pickers") !== null;
    const wrap = el("div.menu-wrap", { className: `menu-wrap${openUp ? " up" : ""}` }, content);
    anchor.after(wrap);
    openMenu = wrap;
  }
  document.addEventListener("click", closeMenu);
  subs.push(() => document.removeEventListener("click", closeMenu));

  /** A menu of rows: {title, description?, checked?, disabled?, onpick}. */
  interface MenuRow { title: string; description?: string; note?: string; checked?: boolean; disabled?: boolean; onpick: () => void }
  function menu(rows: MenuRow[]): HTMLElement {
    const list = el("div.popover.menu", { role: "menu" });
    for (const r of rows) {
      const item = el("button.menu-item", { type: "button", role: "menuitemradio", "aria-checked": r.checked ? "true" : "false", disabled: !!r.disabled, onclick: (ev: Event) => { ev.stopPropagation(); closeMenu(); r.onpick(); } },
        el("div.menu-title", {}, r.title, r.checked ? el("span.menu-check", {}, "✓") : null),
        r.description ? el("div.menu-desc", {}, r.description) : null,
        r.note ? el("div.menu-note", {}, r.note) : null);
      list.append(item);
    }
    return list;
  }

  // ---- The pickers row (mode first, workspace second) ------------------------------
  const pickers = el("div.sess-pickers");
  function locked(): boolean { return !!session.currentSession()?.locked; }
  async function applySetting(change: Partial<session.Draft>): Promise<void> {
    if (session.currentSession()) {
      try { await session.updateSession(change); } catch (error: any) { sysNote(error?.message ?? "could not change the setting"); }
    } else session.setDraft(change);
    renderPickers(); renderComposerState(); refreshSessions();
  }
  function renderPickers(): void {
    const menus = session.menusNow();
    const eff = session.effective();
    const mode = session.modeInfo(eff.mode);
    const isLocked = locked();
    const modeBtn = el("button.picker", { type: "button", disabled: isLocked,
      title: isLocked ? "the mode is locked after the first reply — start a new session to change it" : "which tools this session has" },
      icon("agent"), ` ${mode?.name ?? eff.mode} mode`, el("span.caret", {}, isLocked ? " 🔒" : " ▾"));
    modeBtn.onclick = (ev) => { ev.stopPropagation(); openPopover(modeBtn, menu((menus?.modes ?? []).map((m) => ({
      title: `${m.name} mode`, description: m.description, note: m.workspace_note || undefined, checked: m.id === eff.mode,
      onpick: () => void applySetting({ mode: m.id }) })))); };
    pickers.replaceChildren(modeBtn);
    if (mode?.needs_workspace) {
      const wsName = eff.workspace ? eff.workspace.split("/").filter(Boolean).pop() : "choose a workspace";
      // The locked picker says WHY it is locked, like the mode picker does.
      const wsBtn = el("button.picker", { type: "button", disabled: isLocked, "aria-haspopup": "menu",
        title: isLocked ? `${eff.workspace}\nlocked after the first reply — start a new session to change the folder` : (eff.workspace || "the folder this session's tools are confined to") },
        icon("folder"), wsName ?? "", el("span.caret", {}, isLocked ? " 🔒" : " ▾"));
      wsBtn.onclick = (ev) => { ev.stopPropagation(); void openWorkspaceMenu(wsBtn); };
      pickers.append(wsBtn);
    } else if (mode) {
      pickers.append(el("span.muted.picker-note", {}, mode.workspace_note || "no workspace"));
    }
  }
  async function openWorkspaceMenu(anchor: HTMLElement): Promise<void> {
    const roots = await get<{ recent: { path: string; name: string; exists: boolean }[]; default: string; home: string }>("/api/workspace/roots");
    const eff = session.effective();
    const rows: MenuRow[] = roots.recent.map((r) => ({ title: r.name, description: r.path, checked: r.path === eff.workspace, disabled: !r.exists,
      note: r.exists ? undefined : "folder is gone", onpick: () => void applySetting({ workspace: r.path }) }));
    rows.push({ title: "Add a folder…", description: "browse your home folder", checked: false, disabled: false, onpick: () => void browseFor(roots.home) });
    openPopover(anchor, menu(rows));
  }
  async function browseFor(start: string): Promise<void> {
    const scrim = el("div.dialog-scrim", { onclick: (ev: Event) => { if (ev.target === scrim) scrim.remove(); } });
    const list = el("div.browse-list");
    const pathLine = el("div.muted.browse-path");
    const typed = el("input", { placeholder: "or type an absolute path", autocomplete: "off" }) as HTMLInputElement;
    let here = start;
    const load = async (p: string) => {
      const body = await get<{ path: string; parent: string; folders: { name: string; path: string }[] }>(`/api/workspace/browse?path=${encodeURIComponent(p)}`);
      here = body.path; pathLine.textContent = here; typed.value = here;
      mount(list,
        body.parent ? el("button.browse-row", { type: "button", onclick: () => void load(body.parent) }, "↑ ..") : null,
        ...body.folders.map((f) => el("button.browse-row", { type: "button", onclick: () => void load(f.path), title: f.path }, "📁 " + f.name)));
    };
    const choose = async () => {
      const target = typed.value.trim() || here;
      try {
        const made = await post<{ path: string }>("/api/workspace/roots", { path: target });
        scrim.remove(); await applySetting({ workspace: made.path });
      } catch (error: any) { pathLine.textContent = error?.message ?? "not a usable folder"; }
    };
    scrim.append(el("div.card.dialog", {}, el("h3", {}, "Choose a workspace folder"),
      el("p.muted", {}, "Every tool of this session reads, writes and runs inside it."), pathLine, list, typed,
      el("div.dialog-actions", {}, el("button.primary", { type: "button", onclick: () => void choose() }, "Use this folder"),
        el("button", { type: "button", onclick: () => scrim.remove() }, "Cancel"))));
    document.body.append(scrim);
    await load(start);
  }

  // ---- The composer card ------------------------------------------------------------------
  const input = el("textarea.chat-input", { placeholder: "Message Seymour… write commands, @ files, or run tasks" }) as HTMLTextAreaElement;
  input.rows = 1;
  const autosize = () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 200)}px`; };
  input.addEventListener("input", () => { autosize(); void triggerMenus(); });
  const reason = el("div.composer-reason.muted");
  const chipsRow = el("div.chips-row");
  function renderChips(): void {
    mount(chipsRow, ...attachments.map((a) => el("span.chip", {}, a.kind === "image" ? "🖼 " : "📄 ", a.name,
      el("button.del", { onclick: () => { attachments = attachments.filter((x) => x.id !== a.id); renderChips(); } }, "×"))));
  }
  const fileInput = el("input", { autocomplete: "off" }) as HTMLInputElement;
  fileInput.type = "file"; fileInput.multiple = true; fileInput.hidden = true;
  fileInput.onchange = async () => {
    for (const file of Array.from(fileInput.files ?? [])) {
      const form = new FormData(); form.append("file", file);
      try {
        const response = await fetch("/api/upload", { method: "POST", body: form });
        if (!response.ok) throw new Error((await response.json()).detail);
        const uploaded = await response.json();
        attachments.push({ id: uploaded.id, name: uploaded.name, kind: uploaded.kind });
      } catch (error: any) { alert(`Upload failed: ${error?.message ?? "unknown error"}`); }
    }
    fileInput.value = ""; renderChips();
  };
  const attach = el("button.icon-btn", { type: "button", title: "Attach files (pdf, docx, csv, md, images…)", "aria-label": "attach files" });
  attach.append(icon("clip")); attach.onclick = () => fileInput.click();
  const permBtn = el("button.picker.small", { type: "button" });
  const effortBtn = el("button.picker.small.model-effort", { type: "button" });
  const send = el("button.send-btn", { type: "button", title: "Send (Enter)", "aria-label": "send" }, "↑") as HTMLButtonElement;
  const stop = el("button.send-btn.stop", { type: "button", hidden: true, title: "Stop this run", "aria-label": "stop this run" }, "■") as HTMLButtonElement;
  function renderBottom(): void {
    const menus = session.menusNow(); const eff = session.effective();
    const perm = menus?.permissions.find((p) => p.id === eff.permission);
    permBtn.replaceChildren(icon("folder"), document.createTextNode(perm?.name ?? eff.permission), el("span.caret", {}, "▾"));
    permBtn.title = perm?.description ?? "permission level";
    permBtn.onclick = (ev) => { ev.stopPropagation(); openPopover(permBtn, menu((menus?.permissions ?? []).map((p) => ({
      title: p.name, description: p.description, checked: p.id === eff.permission, onpick: () => void applySetting({ permission: p.id }) })))); };
    effortBtn.replaceChildren(icon("cube"), el("span.model-name", {}, modelName || "no model loaded"), el("span.muted", {}, `${EFFORT_LABEL[eff.effort] ?? eff.effort}`), el("span.caret", {}, "▾"));
    effortBtn.title = "the loaded model (Models tab) and this session's thinking effort";
    effortBtn.onclick = (ev) => { ev.stopPropagation(); openPopover(effortBtn, menu([
      // Honest on mlx-vlm: its server forwards only thinking on/off to the
      // template, so the three "on" levels are one level there (measured
      // 2026-09-16, NOTES.md; ROADMAP #10).
      ...(menus?.efforts ?? []).map((e) => ({ title: `${EFFORT_LABEL[e] ?? e} effort`,
        description: e === "off" ? "no hidden thinking — fastest" : e === "xhigh" ? "the deepest thinking the model offers" : e === "low" ? "brief thinking" : "the default",
        note: e !== "off" && /mlx-vlm/i.test(engineName) ? "on this server (mlx-vlm) low, medium and xhigh are the same level: thinking on" : undefined,
        checked: e === eff.effort, onpick: () => void applySetting({ effort: e }) })),
      { title: "Change the model…", description: "in the Models tab (one model is loaded at a time)", onpick: () => showView("models") },
    ])); };
  }
  const bottom = el("div.composer-bottom", {}, attach, permBtn, effortBtn, el("span.grow"), ring, el("span.composer-sep"), send, stop);
  const card = el("div.composer-card", {}, input, chipsRow, bottom);

  function renderComposerState(): void {
    const eff = session.effective(); const mode = session.modeInfo(eff.mode);
    const needs = !!mode?.needs_workspace && !eff.workspace;
    input.disabled = needs; send.disabled = needs;
    reason.textContent = needs ? `${mode?.name} mode needs a workspace folder — pick one above to start.` : "";
    reason.hidden = !needs;
    renderBottom();
    filesToggle.hidden = !session.hasWorkspace();
    if (!session.hasWorkspace() && filesVisible()) showFiles(false);
  }

  // ---- `/` and `@` menus with the keyboard contract ---------------------------------------
  let commands: { name: string; usage: string; description: string; where: string }[] | null = null;
  let atState: { start: number; dir: string; query: string; entries: any[]; sessions: any[]; index: number } | null = null;
  let slashState: { index: number; rows: any[] } | null = null;
  const inputMenu = el("div.input-menu", { hidden: true, role: "listbox", "aria-label": "commands, files and sessions" });

  async function triggerMenus(): Promise<void> {
    const value = input.value; const pos = input.selectionStart ?? value.length;
    // `/` at the very start opens the commands.
    if (/^\/[a-z-]*$/.test(value.slice(0, pos)) && pos === value.length) {
      if (!commands) commands = (await get<{ commands: any[] }>("/api/commands")).commands;
      const q = value.slice(1, pos).toLowerCase();
      const rows = commands.filter((c) => c.name.startsWith(q));
      slashState = rows.length ? { index: 0, rows } : null; atState = null; renderInputMenu(); return;
    }
    // `@` anywhere before the caret, with no whitespace between: the picker.
    const before = value.slice(0, pos);
    const at = before.lastIndexOf("@");
    if (at >= 0 && (at === 0 || /\s/.test(before.charAt(at - 1))) && !/[\s]/.test(before.slice(at + 1)) && before.slice(at + 1).indexOf('"') !== 0) {
      const query = before.slice(at + 1);
      const dir = atState?.dir ?? "";
      await loadAt(at, dir, query.includes("/") ? query.slice(0, query.lastIndexOf("/")) : dir, query.includes("/") ? query.slice(query.lastIndexOf("/") + 1) : query);
      return;
    }
    slashState = null; atState = null; renderInputMenu();
  }
  async function loadAt(start: number, _oldDir: string, dir: string, q: string): Promise<void> {
    const root = session.currentWorkspace();
    const body = await get<{ entries: any[]; sessions: any[]; dir: string }>(`/api/workspace/mentions?root=${encodeURIComponent(root)}&dir=${encodeURIComponent(dir)}&q=${encodeURIComponent(q)}`);
    atState = { start, dir: body.dir, query: q, entries: body.entries, sessions: body.sessions, index: 0 };
    slashState = null; renderInputMenu();
  }
  function renderInputMenu(): void {
    inputMenu.replaceChildren(); inputMenu.hidden = !(slashState || atState);
    if (slashState) {
      inputMenu.append(el("div.input-menu-head", {}, "Commands"));
      slashState.rows.forEach((c, i) => inputMenu.append(el("button.input-menu-row", { type: "button", className: `input-menu-row${i === slashState!.index ? " active" : ""}`,
        onclick: () => pickSlash(c) }, el("span.mono", {}, c.usage), el("span.muted", {}, ` — ${c.description}`), i === slashState!.index ? el("span.key-hint", {}, "Enter") : null)));
    }
    if (atState) {
      const rows: { label: string; kind: string; value: string; insert: string }[] = [];
      for (const e of atState.entries) rows.push({ label: e.name + (e.kind === "folder" ? "/" : ""), kind: e.kind, value: e.path, insert: /\s/.test(e.path) ? `@"${e.path}"` : `@${e.path}` });
      // Sessions: at most eight, one per title (the list is long and
      // repetitive), under their own head so they read as a second group.
      const seenTitles = new Set<string>();
      const sessionRows = atState.sessions.filter((s) => !seenTitles.has(s.title) && seenTitles.add(s.title)).slice(0, 8);
      for (const s of sessionRows) rows.push({ label: s.title, kind: "session", value: s.id, insert: `@session:${s.id}` });
      const head = atState.dir ? `Files & folders · ${atState.dir}/` : "Files & folders";
      // "← up a level" only where there is a level to go up to.
      inputMenu.append(el("div.input-menu-head", {}, session.currentWorkspace() ? head : "Sessions (no workspace in this mode)", el("span.grow"), atState.dir ? el("span.key-hint", {}, "← up a level") : null));
      if (!rows.length) inputMenu.append(el("div.muted.input-menu-row", {}, "nothing matches"));
      const firstSession = rows.findIndex((r) => r.kind === "session");
      rows.forEach((r, i) => {
        if (i === firstSession && i > 0) inputMenu.append(el("div.input-menu-head", {}, "Sessions"));
        const active = i === atState!.index;
        inputMenu.append(el("button.input-menu-row", { type: "button", role: "option", "aria-selected": active ? "true" : "false", className: `input-menu-row${active ? " active" : ""}`, onclick: () => pickAt(r) },
          el("span", {}, r.kind === "folder" ? "📁 " : r.kind === "session" ? "💬 " : "📄 ", r.label), el("span.grow"),
          active && r.kind === "folder" ? el("span.muted", {}, "Browse folder ", el("span.key-hint", {}, "Tab")) : null,
          active ? el("span.key-hint", {}, "Enter") : null, r.kind !== "session" ? el("span.muted", {}, " ›") : null));
      });
      (atState as any).rows = rows;
    }
  }
  function pickSlash(c: any): void {
    input.value = `/${c.name} `; slashState = null; renderInputMenu(); input.focus(); autosize();
  }
  function pickAt(r: { insert: string; kind: string; value: string }): void {
    if (!atState) return;
    const pos = input.selectionStart ?? input.value.length;
    input.value = input.value.slice(0, atState.start) + r.insert + " " + input.value.slice(pos);
    atState = null; renderInputMenu(); input.focus(); autosize();
  }
  function atEnter(r: { kind: string; value: string }): void {
    if (!atState) return;
    void loadAt(atState.start, atState.dir, r.value, "");
    const pos = input.selectionStart ?? input.value.length;
    input.value = input.value.slice(0, atState.start) + "@" + r.value + "/" + input.value.slice(pos);
    input.selectionStart = input.selectionEnd = atState.start + 1 + r.value.length + 1;
  }
  input.addEventListener("keydown", (event) => {
    const state = slashState ?? atState;
    if (state) {
      const rows: any[] = slashState ? slashState.rows : ((atState as any).rows ?? []);
      if (event.key === "ArrowDown") { event.preventDefault(); state.index = Math.min(rows.length - 1, state.index + 1); renderInputMenu(); return; }
      if (event.key === "ArrowUp") { event.preventDefault(); state.index = Math.max(0, state.index - 1); renderInputMenu(); return; }
      if (event.key === "Escape") { event.preventDefault(); slashState = null; atState = null; renderInputMenu(); return; }
      if (event.key === "Enter" && rows.length) { event.preventDefault(); slashState ? pickSlash(rows[state.index]) : pickAt(rows[state.index]); return; }
      if (event.key === "Tab" && atState && rows[state.index]?.kind === "folder") { event.preventDefault(); atEnter(rows[state.index]); return; }
      if (event.key === "ArrowLeft" && atState && !atState.query) {
        event.preventDefault();
        const up = atState.dir.includes("/") ? atState.dir.slice(0, atState.dir.lastIndexOf("/")) : "";
        const pos = input.selectionStart ?? input.value.length;
        input.value = input.value.slice(0, atState.start) + "@" + (up ? up + "/" : "") + input.value.slice(pos);
        input.selectionStart = input.selectionEnd = atState.start + 1 + (up ? up.length + 1 : 0);
        void loadAt(atState.start, atState.dir, up, ""); return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void submit(); }
  });

  // ---- Sending, consuming, re-attaching --------------------------------------------------------
  let currentRunId: string | null = null;
  async function submit(): Promise<void> {
    const message = input.value.trim();
    if (!message || aborter || input.disabled) return;
    // Client-side commands.
    const cmd = message.match(/^\/(new|export|feedback)\b(.*)$/);
    if (cmd) {
      input.value = ""; autosize();
      if (cmd[1] === "new") { presetNew(); showView("chat"); return; }
      if (cmd[1] === "export") { if (sessionId) window.location.href = `/api/sessions/${sessionId}/export`; else sysNote("nothing to export yet"); return; }
      if (cmd[1] === "feedback") {
        const last = [...log.querySelectorAll<HTMLElement>(".msg-row.assistant")].pop();
        const bar = last?.nextElementSibling as HTMLElement | null;
        if (last && bar?.classList.contains("msg-actions")) { void rate(Number(last.dataset.index), "negative", bar); const note = bar.querySelector("input") as HTMLInputElement | null; if (note && (cmd[2] ?? "").trim()) { note.value = (cmd[2] ?? "").trim(); } }
        else sysNote("no reply to rate yet");
        return;
      }
    }
    input.value = ""; autosize(); slashState = null; atState = null; renderInputMenu();
    const sentAttachments = attachments.map((a) => a.id); attachments = []; renderChips();
    void dispatch(message, sentAttachments);
  }

  async function dispatch(message: string, sentAttachments: string[]): Promise<void> {
    row("user", message + (sentAttachments.length ? `  (${sentAttachments.length} attached)` : ""));
    const eff = session.effective();
    const body = JSON.stringify({
      session_id: sessionId, message, attachments: sentAttachments,
      mode: eff.mode, workspace: eff.workspace || null, permission: eff.permission, effort: eff.effort,
    });
    const consumer = makeConsumer();
    send.hidden = true; stop.hidden = false;
    aborter = new AbortController();
    try {
      const response = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body, signal: aborter.signal });
      if (!response.ok) { consumer.lost((await response.json().catch(() => ({}))).detail ?? `${response.status}`); return; }
      await consumeRun(response, consumer);
    } finally { finishRun(); }
  }

  interface Consumer { handle(frame: any): void; finish(): void; lost(text: string): void }
  function makeConsumer(): Consumer {
    const reply = row("assistant", "");
    const cards = el("div.cards"); reply.parentElement!.after(cards);
    const htmlOutputs: string[] = [];
    reply.classList.add("thinking"); reply.textContent = "…";
    let raw = ""; let liveEl: HTMLElement | null = null; let pendingTool: HTMLElement | null = null;
    let todo: HTMLElement | null = null; let paintTimer: number | null = null; let runId = "";
    const startedAt = Date.now();
    const paint = (final = false) => { if (paintTimer !== null) { clearTimeout(paintTimer); paintTimer = null; } renderMarkdown(reply, raw, !final); reply.scrollIntoView({ block: "end" }); };
    const queuePaint = () => { if (paintTimer !== null) return; paintTimer = setTimeout(() => { paintTimer = null; paint(); }, 120) as unknown as number; };
    const wake = () => { if (reply.classList.contains("thinking")) { reply.classList.remove("thinking"); reply.textContent = ""; } };
    return {
      handle(frame: any) {
        if (frame.run_id) { currentRunId = frame.run_id; runId = frame.run_id; }
        if (frame.session_id) {
          const isNew = sessionId !== frame.session_id; sessionId = frame.session_id;
          if (isNew) { sessionKind = "chat"; refreshSessions(); void loadSessionInfo(); }
        }
        if (frame.notice) sysNote(frame.notice);
        if (frame.economy) {
          const e = frame.economy;
          sysNote(e.what === "compacted" ? `compacted ${e.messages} earlier messages into a summary · ~${e.tokens} → ~${e.now_tokens} tokens`
            : e.what === "thinking_off" ? `the model spent its whole reply budget (${e.tokens} tokens) thinking — retrying with thinking off`
            : `pruned ${e.results} older result(s) (${Number(e.chars).toLocaleString()} chars) · ~${e.now_tokens} tokens`);
        }
        if (frame.approval) askApproval(frame.approval);
        if (frame.approved !== undefined) resolveApproval(frame.approved);
        if (frame.question) askQuestion(frame.question);
        if (frame.answered) { questionCard?.remove(); questionCard = null; }
        // The model is reasoning (hidden channel): show the count, not a bare "…".
        if (frame.thinking && reply.classList.contains("thinking")) reply.textContent = `thinking… ${Number(frame.thinking.chars).toLocaleString()} characters · ${frame.thinking.seconds} s`;
        if (frame.replace !== undefined) { reply.classList.remove("thinking"); raw = frame.replace; paint(); }
        if (frame.todos) { wake(); if (!todo) { todo = todoPanel(); cards.prepend(todo); } todoUpdate(todo, frame.todos); }
        if (frame.tool_progress) { const p = frame.tool_progress; wake(); if (!liveEl) { liveEl = codeCard(p.path ?? null, p.name); cards.append(liveEl); } cardProgress(liveEl, p); }
        if (frame.tool) {
          const name: string = frame.tool.name; const path = String(frame.tool.args?.path ?? "");
          wake(); paint();
          if (name === "write_file" || name === "append_file") { if (/\.html?$/i.test(path) && !htmlOutputs.includes(path)) htmlOutputs.push(path); }
          else { liveEl?.remove(); liveEl = null; pendingTool = toolCard(name, frame.tool.args ?? {}, frame.tool.summary ?? `running ${name}`); cards.append(pendingTool); pendingTool.scrollIntoView({ block: "end" }); }
        }
        if (frame.tool_result) {
          const r = frame.tool_result as ToolResult;
          if (pendingTool) { toolCardSettle(pendingTool, r, (p) => void openInCode(p)); pendingTool = null; }
          else if (r.path && (r.name === "write_file" || r.name === "append_file")) { const c = liveEl ?? codeCard(r.path, r.name); if (!c.isConnected) cards.append(c); void cardSettle(c, r); liveEl = null; }
          else { liveEl?.remove(); liveEl = null; }
        }
        if (frame.delta) { wake(); liveEl = null; raw += frame.delta; queuePaint(); }
        if (frame.stats) {
          const s = frame.stats;
          if (!s.local) {
            const live = { tokens_prompt: s.prompt_tokens, tokens_cached: s.cached_tokens, tokens_generated: s.generated_tokens, seconds: s.elapsed_s, decode_tps: s.decode_tps, at: startedAt };
            const index = log.querySelectorAll(".msg-row").length - 1;
            reply.parentElement!.dataset.index = String(index);
            reply.parentElement!.after(actionsBar(index, runId, raw, live));
            if (htmlOutputs.length) reply.parentElement!.nextElementSibling!.after(el("div.chips-row", {}, ...htmlOutputs.flatMap((path) => [
              el("button.chip", { onclick: () => openDocument({ title: path, fileUrl: `/api/workspace/file?path=${encodeURIComponent(path)}&root=${encodeURIComponent(session.currentWorkspace())}`, meta: "produced by this run · runs sandboxed" }) }, `▶ open ${path}`),
              el("button.chip", { onclick: () => void openInCode(path) }, `✎ edit ${path}`)])));
          }
          void refreshStats(); void loadSessionInfo();
        }
        if (frame.error) { wake(); raw += frame.error === "stopped" ? "\n[stopped]" : `\n[${frame.error}]`; paint(); }
      },
      finish() { paint(true); },
      lost(text: string) { liveEl?.remove(); liveEl = null; wake(); raw += `\n[${text}]`; paint(true); },
    };
  }
  async function consumeRun(response: Response, consumer: Consumer): Promise<void> {
    try {
      await readSSE(response, (payload) => { if (payload === "[DONE]") return; consumer.handle(JSON.parse(payload)); });
      consumer.finish();
    } catch (error: any) {
      if (error?.name !== "AbortError") consumer.lost(`${error?.message ?? "connection lost"} — the run continues on the server; reopen this conversation to re-attach`);
    }
  }
  function finishRun(): void {
    aborter = null; currentRunId = null; send.hidden = false; stop.hidden = true;
    if (pendingReload && !destroyed) { pendingReload = false; if (sessionId) void openSession(sessionId); refreshSessions(); }
    input.focus();
  }
  async function reattach(runId: string): Promise<void> {
    const consumer = makeConsumer(); currentRunId = runId; send.hidden = true; stop.hidden = false; aborter = new AbortController();
    try {
      const response = await fetch(`/api/runs/${runId}/live`, { signal: aborter.signal });
      if (response.status === 404) { consumer.lost("that run has finished — reloading"); if (sessionId) void openSession(sessionId); return; }
      await consumeRun(response, consumer);
    } finally { finishRun(); }
  }
  stop.onclick = () => { if (currentRunId) void post(`/api/runs/${currentRunId}/cancel`).catch(() => { /* over */ }); else aborter?.abort(); };
  send.onclick = () => void submit();

  // ---- The session header ------------------------------------------------------------------
  const titleEl = el("span.sess-title-text", {}, "New session");
  const modeChip = el("span.sess-mode.muted");
  const tabs = el("div.sess-tabs", {},
    el("button.sess-tab.active", { type: "button" }, "Chat"),
    el("button.sess-tab", { type: "button", onclick: () => showView("trajectory") }, "Trajectory"));
  const moreBtn = el("button.icon-btn", { type: "button", title: "more", "aria-label": "more actions", "aria-haspopup": "menu" }, icon("more"));
  moreBtn.onclick = (ev) => { ev.stopPropagation(); openPopover(moreBtn, menu([
    { title: "Download the session log", description: "every message and every run event, as JSONL", disabled: !sessionId, onpick: () => { if (sessionId) window.location.href = `/api/sessions/${sessionId}/export`; } },
    { title: "Rename", disabled: !sessionId, onpick: () => { const t = prompt("Session title", titleEl.textContent ?? ""); if (t && sessionId) void session.updateSession({ title: t }).then(() => { titleEl.textContent = t; refreshSessions(); }); } },
    { title: "New session", description: "the pickers keep their last choices", onpick: () => { presetNew(); showView("chat"); } },
  ])); };
  const filesToggle = el("button.icon-btn", { type: "button", title: "Files panel: browse and edit the session's workspace", "aria-label": "files panel", onclick: () => showFiles(!filesVisible()) }, icon("files"));
  const header = el("div.sess-header", {},
    el("div.sess-head-left", {}, tabs),
    el("div.sess-head-center", {}, titleEl, modeChip),
    el("div.sess-head-right", {}, moreBtn, filesToggle));

  async function loadSessionInfo(): Promise<void> {
    if (!sessionId) { session.setCurrentSession(null); titleEl.textContent = "New session"; modeChip.textContent = ""; renderPickers(); renderComposerState(); return; }
    try {
      const info = await get<session.SessionInfo & { messages: any[] }>(`/api/sessions/${sessionId}`);
      const { messages, ...rest } = info; void messages;
      session.setCurrentSession(rest);
      titleEl.textContent = info.title;
      modeChip.textContent = `${session.modeInfo(info.mode)?.name ?? info.mode} mode` + (info.workspace ? ` · ${info.workspace.split("/").filter(Boolean).pop()}` : "");
    } catch { /* gone */ }
    renderPickers(); renderComposerState();
  }

  async function openSession(id: string): Promise<void> {
    type Detail = session.SessionInfo & { job_id: string; live_run_id?: string; messages: { role: string; content: string; run_id: string; at: string }[] };
    let detail: Detail;
    try { detail = await get<Detail>(`/api/sessions/${id}`); }
    catch {
      if (destroyed || sessionId !== id) return;
      presetNew(); liveJobId = null; clearFeed(); log.replaceChildren();
      sysNote("That conversation no longer exists — it may have been deleted. Start a new one whenever you're ready.");
      refreshSessions(); return;
    }
    if (destroyed || sessionId !== id) return;
    sessionId = detail.id; sessionKind = detail.kind || "chat"; liveJobId = null; clearFeed(); log.replaceChildren();
    const { messages, job_id, live_run_id, ...rest } = detail; void job_id; void live_run_id;
    session.setCurrentSession(rest);
    await refreshStats();
    detail.messages.forEach((m, i) => { if (m.role === "user" || m.role === "assistant") row(m.role as "user" | "assistant", m.content, i, m.run_id); });
    titleEl.textContent = detail.title;
    modeChip.textContent = `${session.modeInfo(detail.mode)?.name ?? detail.mode} mode` + (detail.workspace ? ` · ${detail.workspace.split("/").filter(Boolean).pop()}` : "");
    if (detail.live_run_id && !aborter) void reattach(detail.live_run_id);
    if (detail.active && detail.job_id && (sessionKind === "agent" || sessionKind === "research")) { liveJobId = detail.job_id; ensureFeed(sessionKind as "agent" | "research"); feedLine("re-attached — live progress appears here"); }
    renderPickers(); renderComposerState(); refreshSessions();
  }

  // ---- Mount ------------------------------------------------------------------------------------
  mount(container, header, log, el("div.composer-block", {}, pickers, reason, el("div.composer-wrap", {}, card, inputMenu), fileInput, strip));
  renderChips();
  void (async () => {
    await session.loadMenus();
    try { const status = await get<any>("/api/status"); modelName = status.capabilities?.model_id ?? ""; engineName = status.capabilities?.engine_name ?? ""; } catch { /* setup mode */ }
    if (sessionId) await openSession(sessionId); else { renderHero(); await loadSessionInfo(); }
    renderPickers(); renderComposerState(); renderStrip();
  })();
  input.focus();
  subs.push(session.onSession(() => { if (!destroyed) { renderPickers(); renderComposerState(); } }));
  subs.push(on("engine", (e) => { if (e.type === "swapped" || e.type === "ready") { modelName = e.data.model ?? modelName; renderBottom(); } }));
  subs.push(on("research", (e) => {
    if (!liveJobId || e.data.job_id !== liveJobId) return;
    if (e.type === "phase") feedLine(e.data.round ? `round ${e.data.round} — ${RESEARCH_PHASES[e.data.phase] ?? e.data.phase}…` : `${RESEARCH_PHASES[e.data.phase] ?? e.data.phase}…`);
    else if (e.type === "query") feedLine(`searching: “${e.data.query}”`);
    else if (e.type === "read") feedLine(`reading ${e.data.url}`);
    else if (e.type === "read_failed") feedLine(`couldn't read ${e.data.url} — skipping`);
    else if (e.type === "round_read") feedLine(`round ${e.data.round}: ${e.data.useful} useful page(s) of ${e.data.pages}`);
    else if (e.type === "finished") finishFeed(`finished (${e.data.status})`);
  }));
  subs.push(on("tasks", (e) => {
    if (!liveJobId || e.data.task_id !== liveJobId) return;
    if (e.type === "blocked") finishFeed(`needs your input: ${e.data.question ?? ""}`);
    else if (e.type === "done") finishFeed("task complete");
    else if (e.type === "paused") finishFeed("paused");
    else if (e.type === "cancelled") finishFeed("cancelled");
  }));
  subs.push(on("agent", (e) => {
    if (!liveJobId || e.type !== "step" || e.data.task_id !== liveJobId) return;
    const content = String(e.data.content ?? "");
    feedLine(`[${e.data.kind}] ` + (content.length > 220 ? content.slice(0, 220) + "…" : content));
  }));

  return {
    destroy() {
      destroyed = true; aborter?.abort();
      if (heroTicker !== null) clearInterval(heroTicker);
      if (reloadTimer !== null) clearTimeout(reloadTimer);
      closeMenu(); subs.forEach((u) => u());
    },
  };
}
