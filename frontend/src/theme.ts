/** theme.ts — the user's look-and-feel, in one place.
 *
 * The preferences: dark/light, an accent color, Seymour's own color, the
 * bezel, the rail (collapsed or not), the reserved area, reduced motion.
 * They apply instantly as CSS custom properties / body classes, and
 * anything that paints outside CSS (the avatar canvas) subscribes for
 * changes.
 *
 * WHERE THEY LIVE (2026-09-16): in TWO places on purpose.
 *   - localStorage, so the saved look paints before the first network
 *     round trip (no flash of the default theme), and
 *   - the server (PUT /api/prefs → app_state in ~/.seymour), so the look
 *     survives a server restart, a cleared browser profile and a second
 *     browser. The two are reconciled by a timestamp: whichever copy
 *     changed LAST wins, and the other side is brought up to date — so a
 *     change made while the server was down is not silently undone at
 *     the next boot.
 */

import { get, put } from "./api";

/** Everything the user can choose about the app's appearance. */
export interface Prefs {
  theme: "dark" | "light" | "system";       // color scheme
  accent: string;                           // a named entry of ACCENTS
  avatarHue: number;                        // Seymour's body color (0–360)
  bezel: string;                            // the avatar frame's color
  motion: "full" | "reduced";               // animation intensity
  // The left rail: the full list (icons + labels + conversations), or
  // collapsed to an icon strip so the conversation gets the width. The
  // eye in the brand block toggles it.
  railCollapsed: boolean;
  // Seymour's reserved area: which side it lives on, or "off" to give
  // the whole width to the work area.
  avatarSide: "right" | "left" | "off";
  // Seymour's screen look: tint from the app theme, or the classic
  // Game Boy four-green LCD (a pure canvas-palette choice — no CSS).
  avatarScreen: "theme" | "gameboy";
  avatarPanelWidth: number;                 // the reserved column's width, px
  avatarFrameHeight: number;                // the frame's height inside it, px
  // When these prefs last changed (ms since the epoch) — the tie-breaker
  // between the browser's copy and the server's.
  updatedAt: number;
}

/** The accent palette: name → hue (saturation/lightness live in CSS so
 *  dark and light themes can shade the same hue differently). */
export const ACCENTS: Record<string, number> = {
  "tokyo night": 220,
  gameboy: 90,      // the classic olive-green LCD
  sky: 205,         // calm blue
  mint: 160,        // fresh green-teal
  amber: 40,        // warm CRT amber
  berry: 340,       // pink-red
  violet: 265,      // purple
  grape: 275,       // the deeper purple the 2026-09-16 redesign was drawn in
};

/** A few good starting colors for Seymour himself (hue values). */
export const AVATAR_HUES: Record<string, number> = {
  "classic blue": 215,
  "swamp green": 110,
  "toasty orange": 30,
  "bubblegum": 330,
  "grape": 270,
  "gameboy olive": 80,
};

/** Frame colors for the avatar window's bezel (name → hue). The classic
 *  console blue is the reference art's frame. */
export const BEZELS: Record<string, number> = {
  "console blue": 215,
  slate: 210,           // desaturated via CSS (see --bezel-s below)
  crimson: 355,
  sand: 40,
  evergreen: 150,
  grape: 270,
};

/** The defaults a fresh install wakes up with. */
const DEFAULTS: Prefs = {
  theme: "dark",
  accent: "tokyo night",
  avatarHue: 215,          // the classic blue monster from the reference art
  bezel: "console blue",   // the frame from the reference art
  motion: "full",
  railCollapsed: false,    // the full rail, until the eye is clicked
  avatarSide: "off",       // Settings can reserve a persistent left or right monitor
  avatarScreen: "theme",   // match the app's colors by default
  avatarPanelWidth: 290,
  avatarFrameHeight: 190,
  updatedAt: 0,
};

/** The localStorage key all of this lives under. */
const STORE_KEY = "seymour-prefs";

/** Subscribers told whenever prefs change (the avatar repaints itself). */
const listeners = new Set<(p: Prefs) => void>();

/** The live preferences (loaded once, mutated through save()). */
let current: Prefs = load();
/** The browser copy's age at boot — the honest side of the newer-wins
 *  comparison (a change made DURING the boot GET must not make the whole
 *  stale copy look newer than the server's). */
const bootUpdatedAt = current.updatedAt;
/** Keys changed in this tab and not yet accepted by the server. The push
 *  sends only these, so two browsers (or two tabs) merge on the server
 *  instead of overwriting each other's untouched keys. */
let pending: Partial<Prefs> = {};

/** Read prefs from localStorage, filling gaps with defaults. */
function load(): Prefs {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    // Spread over defaults: unknown/missing keys degrade gracefully.
    return raw ? { ...DEFAULTS, ...JSON.parse(raw) } : { ...DEFAULTS };
  } catch {
    return { ...DEFAULTS };            // corrupted storage → defaults
  }
}

/** The current preferences (read-only copy). */
export function prefs(): Prefs {
  return { ...current };
}

/** Merge a partial change, persist it (browser + server), apply it, and
 *  notify listeners. */
export function save(change: Partial<Prefs>): void {
  current = { ...current, ...change, updatedAt: Date.now() };
  pending = { ...pending, ...change };
  try { localStorage.setItem(STORE_KEY, JSON.stringify(current)); } catch { /* private mode */ }
  apply();
  listeners.forEach((fn) => fn(current));
  schedulePush();
}

/** Write the current copy to the browser and tell everyone. */
function commitLocal(): void {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(current)); } catch { /* private mode */ }
  apply();
  listeners.forEach((fn) => fn(current));
}

/** Flip the rail between the full list and the icon strip. */
export function toggleRail(): void {
  save({ railCollapsed: !current.railCollapsed });
}

/** Subscribe to preference changes; returns the unsubscribe function. */
export function onPrefs(fn: (p: Prefs) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Resolve the "system" theme choice against what the OS says. */
export function resolvedTheme(): "dark" | "light" {
  if (current.theme !== "system") return current.theme;
  return matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

/** Push the current preferences into the DOM: one data attribute for the
 *  scheme, CSS variables for the hues and panel sizes, and body classes
 *  for the rail state and which side Seymour's reserved area lives on. */
export function apply(): void {
  const root = document.documentElement;
  root.dataset.theme = resolvedTheme();
  root.style.setProperty("--accent-h", String(ACCENTS[current.accent] ?? 90));
  root.style.setProperty("--avatar-h", String(current.avatarHue));
  root.style.setProperty("--bezel-h", String(BEZELS[current.bezel] ?? 215));
  // The reserved area's geometry (clamped so it can't eat the app).
  root.style.setProperty("--companion-w",
    `${Math.min(440, Math.max(220, current.avatarPanelWidth))}px`);
  root.style.setProperty("--frame-h",
    `${Math.min(400, Math.max(120, current.avatarFrameHeight))}px`);
  document.body.classList.toggle("rail-collapsed", current.railCollapsed);
  document.body.classList.toggle("avatar-left", current.avatarSide === "left");
  document.body.classList.toggle("avatar-off", current.avatarSide === "off");
  document.body.classList.toggle("reduced-motion", current.motion === "reduced");
}

// ---- The server copy ----------------------------------------------------------
/** What the Settings page shows about persistence: "saved" once the
 *  server has the current prefs, "local" when it could not be reached
 *  (the browser still has them), "saving" in between. */
export type SyncState = "saving" | "saved" | "local";
let sync: SyncState = "local";
const syncListeners = new Set<(s: SyncState) => void>();
export function syncState(): SyncState { return sync; }
export function onSync(fn: (s: SyncState) => void): () => void {
  syncListeners.add(fn);
  return () => syncListeners.delete(fn);
}
function setSync(s: SyncState): void {
  sync = s;
  syncListeners.forEach((fn) => fn(s));
}

/** Writes are debounced: a drag on the panel's edge saves dozens of
 *  times a second, and the server needs only the last one. */
let pushTimer: number | undefined;
function schedulePush(): void {
  setSync("saving");
  clearTimeout(pushTimer);
  pushTimer = setTimeout(() => void push(), 350) as unknown as number;
}
async function push(): Promise<void> {
  // Only the changed keys travel (the route merges); the stamp rides
  // along so the next boot's comparison sees when the server last moved.
  const body = { ...pending, updatedAt: current.updatedAt };
  try {
    await put("/api/prefs", body);
    pending = {};
    setSync("saved");
  } catch {
    setSync("local");                  // server down: the browser keeps them, pending stays queued
  }
}

/** Reconcile with the server's copy at boot. Newer wins; the loser is
 *  updated so both sides agree afterwards. */
async function pullFromServer(): Promise<void> {
  let body: { prefs: Partial<Prefs>; saved: boolean };
  try {
    body = await get<{ prefs: Partial<Prefs>; saved: boolean }>("/api/prefs");
  } catch {
    setSync("local");
    return;
  }
  const remote = body.saved ? body.prefs : null;
  const remoteAt = Number(remote?.updatedAt ?? 0);
  if (remote && remoteAt >= bootUpdatedAt) {
    // The server's copy is the newer (or the only) one: adopt it — under
    // whatever this tab changed while the GET was in flight (`pending`),
    // which is then pushed on top of it.
    current = { ...DEFAULTS, ...current, ...remote, ...pending,
                updatedAt: Math.max(remoteAt, current.updatedAt) };
    commitLocal();
    if (Object.keys(pending).length) await push(); else setSync("saved");
  } else {
    // The browser changed more recently (or the server has nothing yet):
    // bring the server up to date with the whole copy.
    pending = { ...current };
    await push();
  }
}

/** Boot-time hookup: apply now, reconcile with the server, and re-apply
 *  when the OS scheme changes (the only external input "system" depends
 *  on). */
export function initTheme(): void {
  apply();
  void pullFromServer();
  // A sibling tab saved: take its copy instead of overwriting it later
  // (the storage event fires only in OTHER tabs of the same origin).
  addEventListener("storage", (event) => {
    if (event.key !== STORE_KEY) return;
    current = load();
    apply();
    listeners.forEach((fn) => fn(current));
  });
  matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => {
    apply();
    listeners.forEach((fn) => fn(current));   // avatar re-derives its palette
  });
}
