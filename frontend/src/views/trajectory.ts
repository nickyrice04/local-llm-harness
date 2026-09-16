/** trajectory.ts — every step of a session, in order, with where the
 *  wall-clock went. Replaces the Runs tab (2026-09-15): traceability is
 *  Seymour's headline feature, and one excellent view beats two partial
 *  ones. The append-only run log stays the source of truth; this reads
 *  /api/sessions/{id}/trajectory and renders it — nothing is recomputed
 *  into vagueness.
 *
 *  Layout (dsh's trajectory, in Seymour's language):
 *    toolbar   Duration | Turns | Calls view switches, a search box, the
 *              session selector, export
 *    timeline  three lanes — Input, Model, Tools — one bar per event
 *              span, so "where did the time go" reads at a glance
 *    rows      SYSTEM (the system prompt), then per turn: USER, CONTEXT
 *              (the runtime injections: date, workspace, goal, memory,
 *              lessons, mentions), ASSISTANT, TOOL (arguments → result on
 *              one line), NESTED (a run_code program's own calls),
 *              CONTEXT economy decisions, FEEDBACK (a rating), the run's
 *              end. A truncated cell expands on hover (title) and on click.
 */

import { get } from "../api";
import { on } from "../bus";
import { el, mount } from "../dom";
import { icon } from "../icons";
import type { ViewHandle } from "../main";
import { show as showView } from "../main";
import { currentSessionId, presetSession } from "./chat";

interface Ev { seq: number; type: string; at: string; data: Record<string, any> }
interface Run { id: string; status: string; created_at: string; finished_at: string | null; stats: Record<string, any>; events: Ev[] }
interface Traj { session_id: string; title: string; mode: string; runs: Run[] }

let view: "duration" | "turns" | "calls" = "duration";
let query = "";
let chosen: string | null = null;              // the session shown (null = the chat's)

function short(text: unknown, n = 160): string {
  const s = typeof text === "string" ? text : JSON.stringify(text ?? "");
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

export function show(container: HTMLElement): ViewHandle {
  const subs: (() => void)[] = [];
  let seq = 0;

  function cell(kind: string, text: string, full?: string, cls = ""): HTMLElement {
    const c = el("div.tj-row", { className: `tj-row ${cls}` },
      el("span.tj-kind", { className: `tj-kind k-${kind.toLowerCase()}` }, kind),
      el("span.tj-text", { title: full && full !== text ? full.slice(0, 2000) : "" }, text));
    if (full && full !== text) {
      const detail = el("pre.tj-detail", { hidden: true }, full);
      c.onclick = () => { detail.hidden = !detail.hidden; };
      c.style.cursor = "pointer";
      return el("div", {}, c, detail);
    }
    return c;
  }

  /** The three-lane timeline: input (user → model call), model (call → result), tools (call → result). */
  function timeline(runs: Run[]): HTMLElement {
    const spans: { lane: "input" | "model" | "tools"; t0: number; t1: number; label: string }[] = [];
    let first = Infinity, last = 0;
    for (const run of runs) {
      let start: number | null = null; let modelAt: number | null = null; let toolAt: number | null = null;
      for (const e of run.events) {
        const t = Date.parse(e.at); first = Math.min(first, t); last = Math.max(last, t);
        if (e.type === "run_start") start = t;
        else if (e.type === "model_call") { if (start !== null) { spans.push({ lane: "input", t0: start, t1: t, label: "assembling the prompt" }); start = null; } modelAt = t; }
        else if (e.type === "model_result" && modelAt !== null) { spans.push({ lane: "model", t0: modelAt, t1: t, label: `model round ${e.data.round} · ${e.data.seconds}s` }); modelAt = null; }
        else if (e.type === "tool_call") toolAt = t;
        else if (e.type === "tool_result" && toolAt !== null) { spans.push({ lane: "tools", t0: toolAt, t1: t, label: `${e.data.tool} · ${e.data.seconds}s` }); toolAt = null; }
      }
    }
    const total = Math.max(last - first, 1);
    const lanes = el("div.tj-timeline");
    for (const lane of ["input", "model", "tools"] as const) {
      const track = el("div.tj-track");
      for (const s of spans.filter((x) => x.lane === lane)) {
        const bar = el("div", { className: `tj-bar ${lane}`, title: s.label });
        bar.style.left = `${100 * (s.t0 - first) / total}%`;
        bar.style.width = `${Math.max(0.4, 100 * (s.t1 - s.t0) / total)}%`;
        track.append(bar);
      }
      lanes.append(el("div.tj-lane", {}, el("span.tj-lane-name", {}, lane.charAt(0).toUpperCase() + lane.slice(1)), track));
    }
    lanes.append(el("div.muted.tj-total", {}, `${((last - first) / 1000).toFixed(1)}s of wall-clock across ${runs.length} run(s)`));
    return lanes;
  }

  function rowsFor(traj: Traj, messages: { role: string; content: string }[]): HTMLElement[] {
    const out: HTMLElement[] = [];
    let turn = 0;
    let userIdx = 0;
    const users = messages.filter((m) => m.role === "user").map((m) => m.content);
    traj.runs.forEach((run, ri) => {
      turn += 1;
      if (ri === 0) {
        const start = run.events.find((e) => e.type === "run_start")?.data ?? {};
        out.push(cell("SYSTEM", `Initial system prompt · ${start.mode ?? "?"} mode · ${start.permission ?? ""} · ~${start.system_tokens ?? "?"} tokens + ~${start.tools_tokens ?? "?"} of tool definitions`,
          JSON.stringify(start, null, 1)));
      }
      out.push(el("div.tj-turn", {}, `Turn ${turn}`));
      const start = run.events.find((e) => e.type === "run_start")?.data ?? {};
      out.push(cell("USER", short(start.message ?? users[userIdx] ?? "", 200), String(start.message ?? users[userIdx] ?? "")));
      userIdx += 1;
      const ctx = [`date · workspace ${start.workspace ?? "none"}`, start.goal ? `goal: ${start.goal}` : "", `effort ${start.effort ?? ""} · model ${start.model_id ?? ""}`].filter(Boolean).join(" · ");
      out.push(cell("CONTEXT", `Runtime context: ${ctx}`, undefined, "ctx"));
      let modelCalls = 0;
      for (const e of run.events) {
        const d = e.data;
        if (view === "calls" && !["tool_call", "tool_result", "nested", "feedback", "run_end"].includes(e.type)) continue;
        if (view === "turns" && ["model_call", "context"].includes(e.type)) continue;
        switch (e.type) {
          case "model_call": modelCalls += 1; if (view === "duration") out.push(cell("MODEL", `round ${d.round} · ${d.messages} messages · max ${d.max_tokens} tokens · thinking ${d.thinking ? "on" : "off"}`)); break;
          case "model_result": {
            const s = d.stats ?? {};
            const text = d.withheld ? `(tool call) · ${d.seconds}s · TTFT ${d.ttft_s ?? "?"}s` : `${d.visible_chars} visible chars · ${d.seconds}s · TTFT ${d.ttft_s ?? "?"}s` + (s.decode_tps ? ` · ${s.decode_tps} tok/s` : "") + (s.cache_hit != null ? ` · cache ${Math.round(s.cache_hit * 100)}%` : "");
            out.push(cell("ASSISTANT", text, undefined, d.withheld ? "muted" : "")); break;
          }
          case "tool_call": out.push(cell("TOOL", `${d.tool} ${short(JSON.stringify(d.args ?? {}), 120)}`, JSON.stringify(d.args ?? {}, null, 1), "tool")); break;
          case "tool_result": out.push(cell("→", `${short(d.result ?? "", 200)}${d.is_error ? "  (error)" : ""} · ${d.seconds}s`, String(d.result ?? ""), d.is_error ? "err" : "res")); break;
          case "nested": out.push(cell("NESTED", `${d.count} call(s) inside ${d.tool}: ${(d.calls ?? []).map((c: any) => c.tool).join(", ")}`, JSON.stringify(d.calls ?? [], null, 1), "tool")); break;
          case "auto_check": out.push(cell("CHECK", `${d.kind} on ${d.path}: ${d.verdict}`, undefined, d.verdict === "FIX NEEDED" ? "err" : "res")); break;
          case "context": out.push(cell("CONTEXT", d.what === "spill" ? `spill · ${d.tool} · ${d.chars} chars → ${d.path}` : d.what === "prune" ? `prune · ${d.count} result(s) · ~${d.before_tokens} → ~${d.after_tokens} tokens` : d.what === "compact" ? `compact (${d.method}) · ${d.replaced_messages} messages → summary · ~${d.before_tokens} → ~${d.after_tokens}` : `${d.what}${d.reason ? ": " + d.reason : ""}`, d.summary, "ctx")); break;
          case "repair": out.push(cell("REPAIR", `invalid call "${short(d.got, 60)}" → ${d.truncated ? "cut off" : "malformed"}`, d.failed_call, "err")); break;
          case "note": out.push(cell("NOTE", `${d.what}${d.detail ? ": " + short(d.detail, 120) : ""}`, d.detail)); break;
          case "feedback": out.push(cell("FEEDBACK", `${d.rating === "positive" ? "👍" : "👎"}${d.note ? " " + short(d.note, 120) : ""}`, d.note, "fb")); break;
          case "error": out.push(cell("ERROR", `${d.kind}: ${short(d.message, 160)}`, d.traceback, "err")); break;
          case "run_end": out.push(cell("END", `${d.status} · ${d.tool_calls} tools · ${d.rounds} rounds · ${d.seconds}s` + (d.tokens_prompt != null ? ` · in ${d.tokens_prompt} + cached ${d.tokens_cached} · out ${d.tokens_generated}` : "") + (d.cache_hit_mean != null ? ` · cache mean ${Math.round(d.cache_hit_mean * 100)}%` : ""), undefined, d.status === "done" ? "res" : "err")); break;
          default: break;
        }
      }
      void modelCalls;
    });
    return out;
  }

  async function refresh(): Promise<void> {
    const my = ++seq;
    const sessions = await get<{ id: string; title: string; mode: string }[]>("/api/sessions");
    const sid = chosen ?? currentSessionId() ?? sessions[0]?.id ?? null;
    let traj: Traj | null = null; let messages: any[] = [];
    if (sid) {
      try {
        traj = await get<Traj>(`/api/sessions/${sid}/trajectory`);
        messages = (await get<{ messages: any[] }>(`/api/sessions/${sid}`)).messages;
      } catch { traj = null; }
    }
    if (my !== seq) return;
    const picker = el("select.tj-select") as HTMLSelectElement;
    for (const s of sessions) picker.append(el("option", { value: s.id, selected: s.id === sid } as any, `${s.title} · ${s.mode}`));
    picker.onchange = () => { chosen = picker.value; refresh(); };
    const search = el("input", { placeholder: "search events (tool, text…)", value: query }) as HTMLInputElement;
    search.oninput = () => { query = search.value; refresh(); };
    const switches = (["duration", "turns", "calls"] as const).map((v) => el("button", { className: `choice mode-pill${view === v ? " active" : ""}`, onclick: () => { view = v; refresh(); } }, v.charAt(0).toUpperCase() + v.slice(1)));
    const toolbar = el("div.row.tj-toolbar", {}, icon("agent"), ...switches, search, el("span.grow"), picker,
      sid ? el("button", { onclick: () => { presetSession(sid); showView("chat"); } }, "Open chat") : null,
      sid ? el("button", { onclick: () => { window.location.href = `/api/sessions/${sid}/export`; } }, "Export .jsonl") : null);
    let rows = traj ? rowsFor(traj, messages) : [el("p.muted", {}, "No session yet — send a message in Chat.")];
    if (query.trim()) {
      const q = query.toLowerCase();
      rows = rows.filter((r) => r.textContent?.toLowerCase().includes(q));
    }
    mount(container,
      el("h2", {}, "Trajectory"),
      el("p.muted", {}, "Every step of the session in order — the system prompt, your turns, the runtime context Seymour injects, each model round, each tool call with its arguments and result — read straight from the run's append-only log. The lanes show where the wall-clock went."),
      toolbar,
      traj && traj.runs.length ? timeline(traj.runs) : null,
      el("div.tj-rows", {}, ...rows));
  }

  subs.push(on("run", (e) => { if (e.type === "end" || e.type === "feedback") refresh(); }));
  refresh();
  return { destroy: () => subs.forEach((u) => u()) };
}
