/** window.ts — Seymour's reserved area: geometry + the vitals + the queue.
 *
 * The area is a fixed column of the app (right by default, left or off
 * in Settings) that always belongs to Seymour, as three framed panels:
 *
 *   SEYMOUR.EXE     the screen (vertically resizable in place) with the
 *                   ONLINE / UNLOADING / OFFLINE reading in its title bar
 *   SYSTEM STATUS   gpu · memory · this session's context · cache hit,
 *                   then the notes that matter (battery, mtp, unloading)
 *   SLOTS           the concurrency queue: every engine slot as a row
 *                   with its occupant and live tok/s, and the waiters
 *
 * Real numbers only, same as everything else: the machine's from
 * /api/status, the session's from the chat view's stats (reported here
 * through setVitals — the panel never recomputes them).
 *
 * Geometry the user adjusts persists through theme.ts prefs: the panel's
 * width (drag the inner-edge strip) and the frame's height (native
 * vertical resize grip).
 */

import { get } from "../api";
import { on } from "../bus";
import { el } from "../dom";
import { icon } from "../icons";
import { prefs, save } from "../theme";

/** The open session's context reading, as the chat view measured it
 *  from /api/sessions/{id}/stats: tokens used of the window, and the
 *  cache-hit ratio the engine reported (null = not measured). */
export interface Vitals { used: number; window: number; cacheHit: number | null }
let vitals: Vitals | null = null;
/** The last /api/status body, so a vitals change can repaint without a fetch. */
let lastStatus: Status | null = null;
let paintMetrics: (() => void) | null = null;

/** The chat view reports the session's numbers here (null = no session). */
export function setVitals(v: Vitals | null): void {
  vitals = v;
  paintMetrics?.();
}

interface Status {
  version?: string;
  pulse?: { state: string };
  capabilities: { model_id: string; total_slots: number;
                  measured_speedup: number; engine_name?: string } | null;
  scheduler: {
    mode?: string;
    draining?: boolean;
    slots_total?: number;
    active?: { label: string; tier: string; tokens: number;
               tps: number; phase: string }[];
    queued?: { label: string; tier: string }[];
  };
  battery: { on_battery: boolean; percent: number | null };
  system: { ram_used_gb: number; ram_total_gb: number;
            ram_percent: number; gpu_percent: number | null };
  mtp?: { available: boolean; enabled: boolean; acceptance: number;
          missed: boolean; external: boolean };
}

/** Token counts the way the strip prints them: 4.2K, 128K, 812. */
function fmtTok(n: number): string {
  return n >= 10_000 ? `${(n / 1000).toFixed(0)}K` : n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(n);
}

/** One vital: icon · label · a bar (percent) or a swatch (text) · value. */
function metric(iconName: string, label: string, pct: number | null, value: string,
                title: string, options: { hot?: boolean; swatch?: boolean } = {}): HTMLElement {
  const row = el("div.metric-row", { title });
  row.append(icon(iconName), el("span.metric-label", {}, label));
  if (pct == null) {
    row.classList.add("text");
    if (options.swatch) row.append(el("span.metric-swatch"));
  } else {
    const bar = el("div.metric-bar", { className: `metric-bar${options.hot ? " hot" : ""}` });
    const fill = el("div");
    fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    bar.append(fill);
    row.append(bar);
  }
  row.append(el("span.metric-val", {}, value));
  return row;
}

/** Wire the whole panel up (called once from main.ts). */
export function initAvatarWindow(): void {
  const drag = document.getElementById("companion-drag")!;
  const frame = document.getElementById("avatar-frame")!;
  const health = document.getElementById("aw-health")!;
  const metrics = document.getElementById("aw-metrics")!;
  const online = document.getElementById("aw-online")!;
  const onlineText = online.querySelector(".aw-online-text") as HTMLElement | null;
  const version = document.getElementById("aw-version");

  // ---- Width: drag the inner-edge strip ---------------------------------
  // Pointer events so mouse, trackpad and touch share one code path.
  let dragging = false;
  drag.addEventListener("pointerdown", (event) => {
    dragging = true;
    drag.setPointerCapture(event.pointerId);
  });
  drag.addEventListener("pointermove", (event) => {
    if (!dragging || event.buttons === 0) return;
    // The panel's width is the distance from the pointer to the app's
    // matching edge — which edge depends on which side Seymour lives on.
    // The rail's width is measured live (it collapses), and the page's
    // 10 px gutter is subtracted so the column lands under the pointer.
    const left = document.body.classList.contains("avatar-left");
    const railRight = document.getElementById("sidebar")?.getBoundingClientRect().right ?? 250;
    const width = left
      ? event.clientX - railRight - 10           // panel starts after the rail + gap
      : innerWidth - event.clientX - 10;         // …or ends before the page's padding
    // save() clamps (220..440) and re-applies the CSS variable live.
    save({ avatarPanelWidth: Math.round(width) });
  });
  const endDrag = (event: PointerEvent) => {
    dragging = false;
    try { drag.releasePointerCapture(event.pointerId); } catch { /* already released */ }
  };
  drag.addEventListener("pointerup", endDrag);
  // A cancelled pointer (the browser took the gesture, the window lost
  // focus mid-drag) fires no pointerup; without this the next hover over
  // the strip would keep resizing with no button held.
  drag.addEventListener("pointercancel", endDrag);
  drag.addEventListener("lostpointercapture", () => { dragging = false; });

  // ---- Frame height: persist the native vertical resize ------------------
  // The grip changes height without JS. Only a drag of the grip may
  // persist the result: the frame ALSO changes height when the window
  // gets short (max-height: 60vh) or the column hides (0), and a resize
  // observer saved those as the user's choice — the screen ratcheted
  // down and never came back (the 2026-09-16 review). So: measure when
  // a pointer that went down on the frame comes up, and nowhere else.
  const persistHeight = () => {
    const height = Math.round(frame.getBoundingClientRect().height);
    if (height < 60) return;                                       // hidden
    if (Math.abs(height - prefs().avatarFrameHeight) < 4) return;  // unchanged
    save({ avatarFrameHeight: height });
  };
  let gripHeld = false;
  frame.addEventListener("pointerdown", () => { gripHeld = true; });
  const gripRelease = () => {
    if (!gripHeld) return;
    gripHeld = false;
    setTimeout(persistHeight, 60);       // after the browser applies the final size
  };
  document.addEventListener("pointerup", gripRelease, true);
  document.addEventListener("pointercancel", gripRelease, true);

  /** What KIND of work a stream label is: the honest operation name.
   *  Labels are minted at admission ("chat:4f2a", "research:9c01",
   *  "agent:77b2", "memory:extract", "chat:title", "verify:…"); the tier
   *  disambiguates the two agent kinds (Tier 2 = discrete task, Tier 3 =
   *  the primary seat). */
  function kindOf(label: string, tier: string): string {
    if (label.startsWith("research")) return "research";
    if (label.startsWith("agent")) {
      return tier === "background_agent" ? "primary" : "agent";
    }
    if (label === "memory:extract") return "memory";
    if (label === "chat:title") return "title";
    if (label.startsWith("verify")) return "check";
    return "chat";
  }

  /** The title bar's reading: what the engine is actually doing. */
  function setOnline(state: "on" | "off" | "busy", text: string, title = ""): void {
    online.className = `aw-online ${state}`;
    if (onlineText) onlineText.textContent = text;
    online.title = title;
  }

  // ---- SYSTEM STATUS: gpu · memory · context · cache · notes ----------
  const renderMetrics = () => {
    const status = lastStatus;
    const rows: HTMLElement[] = [];
    if (!status) {
      metrics.replaceChildren(el("div.metric-note", {}, "offline — no readings"));
      return;
    }
    // GPU: the driver's own "Device Utilization %" — the number Activity
    // Monitor's GPU history graphs. Absent off-Mac: say so, no fake zero.
    const gpu = status.system?.gpu_percent;
    rows.push(metric("chip", "GPU", gpu ?? null, gpu == null ? "no reading" : `${gpu}%`,
      "GPU busy (the driver's Device Utilization)", { hot: (gpu ?? 0) >= 90 }));
    // Memory: Activity-Monitor-style Memory Used (App + Wired +
    // Compressed) — and on this machine unified memory IS the GPU's.
    const sys = status.system;
    rows.push(metric("ram", "Memory", null,
      sys?.ram_total_gb ? `${sys.ram_used_gb}/${sys.ram_total_gb} GB (${sys.ram_percent}%)` : "no reading",
      "unified memory: the GPU and everything else share it (App + Wired + Compressed, like Activity Monitor)",
      { swatch: true }));
    // Context: this session's prompt against the model's window — the
    // chat view's reading (the ring shows the same number).
    if (vitals && vitals.window) {
      const pct = Math.min(100, Math.round(100 * vitals.used / vitals.window));
      rows.push(metric("lines", "Context", pct, `${fmtTok(vitals.used)} / ${fmtTok(vitals.window)}`,
        `${pct}% of the context window used by the open session`, { hot: pct >= 90 }));
    } else {
      rows.push(metric("lines", "Context", 0, vitals ? "no run yet" : "no session",
        "the open session's context use appears after its first reply"));
    }
    // Cache: the share of prompt tokens the engine served from its KV
    // cache in this session (null when the engine reports no counts).
    if (vitals && vitals.cacheHit != null) {
      const pct = Math.round(vitals.cacheHit * 100);
      rows.push(metric("db", "Cache", pct, `${pct}%`, "prompt-cache hit rate for the open session"));
    } else {
      rows.push(metric("db", "Cache", 0, vitals ? "not measured" : "—", "prompt-cache hit rate for the open session"));
    }
    // ---- The notes: only the states that are true right now ----------
    if (status.scheduler?.draining) {
      // An unload in progress is a real state — say it, don't hide it.
      rows.push(el("div.metric-note.warn",
        { title: "unload requested: no new work is admitted; the engine stops when running work finishes" },
        "unloading — waiting for work"));
    }
    // Power source: on battery macOS duty-cycles GPU compute (measured
    // 2026-09-03: bursts of full speed, then seconds at ~2 tok/s). A
    // reply that stutters is the machine saving power, not a bug — and
    // every number measured meanwhile is a duty-cycle average.
    if (status.battery?.on_battery) {
      rows.push(el("div.metric-note.warn",
        { title: "Measure on AC for a repeatable comparison." },
        `on battery ${status.battery.percent ?? "?"}%`));
    }
    // MTP: on = free speed on structured output; available-but-off =
    // speed sitting on the table, with the reason named.
    const mtp = status.mtp;
    if (mtp?.enabled) {
      rows.push(el("div.metric-note",
        { title: "multi-token prediction: the model's own draft head proposes tokens the full model verifies in one pass" },
        `mtp on · ${Math.round(mtp.acceptance * 100)}% accepted`
        // On MLX the drafter's server serves one batch at a time; say it
        // next to the speed it buys, so a queued chat reads as the
        // trade that was chosen and not as a stall.
        + (status.capabilities?.engine_name?.startsWith("mlx-vlm") ? " · single-stream server" : "")));
    } else if (mtp?.missed) {
      rows.push(el("div.metric-note",
        { title: mtp.external
            ? "these weights ship MTP draft heads, but this llama-server was started without --spec-type draft-mtp. Restart it with that flag (or let Seymour launch the engine) for markedly faster structured output."
            : "these weights ship MTP heads that aren't being used" },
        "mtp available (off)"));
    }
    metrics.replaceChildren(...rows);
  };
  paintMetrics = renderMetrics;

  // ---- SLOTS: the up-to-N concurrent pipelines + the wait queue -------
  const renderSlots = () => {
    const status = lastStatus;
    if (!status) {
      health.replaceChildren(el("div.slot-row.idle", {}, el("span.slot-dot"), el("span.grow", {}, "engine"), el("span", {}, "offline")));
      return;
    }
    if (!status.capabilities) {
      health.replaceChildren(el("div.slot-row.idle", {}, el("span.slot-dot"), el("span.grow", {}, "engine"), el("span", {}, "no model loaded")));
      return;
    }
    const total = status.scheduler.slots_total ?? 0;
    const active = status.scheduler.active ?? [];
    const rows: HTMLElement[] = [];
    for (let i = 0; i < total; i++) {
      const stream = active[i];
      if (stream) {
        // Kind + phase + speed: "research · decode · 41 t/s".
        const kind = kindOf(stream.label, stream.tier);
        rows.push(el("div.slot-row.busy", {},
          el("span.slot-dot"),
          el("span.grow", { title: `${stream.label} (${stream.tier})` }, kind),
          el("span.phase", {}, stream.phase),
          el("span.tps", {}, stream.phase === "decode" ? `${stream.tps} t/s` : "…")));
      } else {
        rows.push(el("div.slot-row.idle", {},
          el("span.slot-dot"), el("span.grow", {}, `slot ${i + 1}`), el("span", {}, "idle")));
      }
    }
    // The wait queue: work that can't start until a slot frees.
    const queued = status.scheduler.queued ?? [];
    if (queued.length) {
      rows.push(el("div.queue-sep", {}, "waiting"));
      for (const waiter of queued.slice(0, 6)) {
        rows.push(el("div.slot-row.queued", {},
          el("span.slot-dot"),
          el("span.grow", { title: waiter.label }, kindOf(waiter.label, waiter.tier)),
          el("span", {}, "queued")));
      }
    }
    if (status.battery.on_battery) {
      rows.push(el("div.health-note", {}, `battery ${status.battery.percent ?? "?"}% — agent pacing itself`));
    }
    health.replaceChildren(...rows);
  };

  /** One refresh: fetch the status, then repaint the title bar, the
   *  vitals, the slots and the version footer from it. */
  const refreshHealth = async () => {
    if (document.hidden || document.body.classList.contains("at-desk")) return;
    try {
      lastStatus = await get<Status>("/api/status");
    } catch {
      lastStatus = null;
    }
    const status = lastStatus;
    window.dispatchEvent(new CustomEvent("seymour:pulse", { detail: status }));
    if (!status) setOnline("off", "OFFLINE", "the server did not answer");
    else if (status.pulse?.state === "loading") setOnline("busy", "LOADING");
    else if (!status.capabilities) setOnline("off", "OFFLINE", "no model loaded");
    else if (status.scheduler?.draining) setOnline("busy", "UNLOADING", "unload requested — finishing running work");
    else setOnline("on", "ONLINE", `${status.capabilities.model_id} · ${status.capabilities.engine_name ?? "engine"}`);
    if (version && status?.version) version.textContent = `v${status.version}`;
    renderMetrics();
    renderSlots();
  };
  // Real transitions trigger it, and a clock keeps the numbers moving
  // while a stream runs (its tps changes with no event to announce it).
  on("scheduler", refreshHealth);
  on("engine", (event) => {
    // The moment a load starts, say so — status will confirm when it ends.
    if (event.type === "loading" || event.type === "starting") setOnline("busy", "LOADING", "the engine is loading a model");
    void refreshHealth();
  });
  setInterval(refreshHealth, 2000);
  void refreshHealth();
}
