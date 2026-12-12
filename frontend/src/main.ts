/** main.ts — boot: theme, bus, avatar, and the view LIFECYCLE.
 *
 * There is no framework and no router — a click swaps which view owns
 * #view. The one rule every view must follow (learned the hard way from
 * review findings): a view that is not showing must not touch the DOM.
 * That is enforced structurally: show() DESTROYS the outgoing view —
 * views return a handle whose destroy() unsubscribes their bus handlers
 * and aborts their in-flight streams — so a background event can never
 * hijack the screen from a view that isn't there anymore.
 */

import { connectProbe } from "./probe";
import { initCodePane, toggle as toggleCode } from "./code";
import { connect } from "./bus";
import { Avatar } from "./avatar/avatar";
import { initAvatarWindow } from "./avatar/window";
import { initTheme, onPrefs, prefs, toggleRail } from "./theme";
import { icon } from "./icons";
import { maybeShowTour } from "./onboarding";
import { initSessionsRail } from "./sessions";
import * as chat from "./views/chat";
import * as desk from "./views/desk";
import * as agent from "./views/agent";
import * as primary from "./views/primary";
import * as research from "./views/research";
import * as models from "./views/models";
import * as trajectory from "./views/trajectory";
import * as memory from "./views/memory";
import * as gallery from "./views/gallery";
import * as soul from "./views/soul";
import * as settings from "./views/settings";

/** What every view hands back: how to tear it down. */
export interface ViewHandle {
  destroy(): void;
}

// ---- The always-on pieces --------------------------------------------------
// The user's saved look, applied before anything renders (no flash).
initTheme();
// The event stream (reconnects itself forever).
connect();
connectProbe();                 // check_page's browser end (probe.ts)
// The brand mark: the PIXEL eye, so every piece of chrome speaks the same
// visual language. The whole brand block is the rail's collapse toggle
// (2026-09-16): click the eye, the rail folds to an icon strip and the
// conversation gets the width; click again, it unfolds.
document.getElementById("brand-eye")?.append(icon("eye"));
const brand = document.getElementById("brand") as HTMLButtonElement | null;
if (brand) {
  const relabel = () => {
    const collapsed = prefs().railCollapsed;
    brand.title = collapsed ? "Expand the rail" : "Collapse the rail (click the eye)";
    brand.setAttribute("aria-expanded", collapsed ? "false" : "true");
  };
  brand.onclick = () => toggleRail();
  // The label follows the PREF, not the click: Settings' Rail pills and
  // the server copy adopted at boot change it too.
  onPrefs(relabel);
  relabel();
}
// Seymour's reserved column: drag, resize, remember, health vitals.
initAvatarWindow();
// Seymour himself, listening to the same events as everything else.
new Avatar(
  document.getElementById("avatar") as HTMLCanvasElement,
  document.getElementById("avatar-state")!,
  document.getElementById("avatar-quip")!,
);

// ---- Navigation ------------------------------------------------------------
const viewRoot = document.getElementById("view")!;
const sessionsBox = document.getElementById("sessions")!;

/** view name → its factory. Each returns a handle for teardown. */
const VIEWS: Record<string, () => ViewHandle> = {
  chat: () => chat.show(viewRoot),
  desk: () => desk.show(viewRoot, show),
  // The Trajectory tab (2026-09-15: the Runs trace and the session's
  // story merged into one view — every step, in order, with a timeline).
  trajectory: () => trajectory.show(viewRoot),
  agent: () => agent.show(viewRoot),
  primary: () => primary.show(viewRoot),
  research: () => research.show(viewRoot),
  models: () => models.show(viewRoot),
  memory: () => memory.show(viewRoot),
  gallery: () => gallery.show(viewRoot),
  soul: () => soul.show(viewRoot),
  settings: () => settings.show(viewRoot),
};

/** The live view's teardown handle (null before the first show). */
let current: ViewHandle | null = null;

/** The live view's NAME (the sessions rail asks, so deleting the open
 *  conversation from another tab doesn't yank the user to Chat). */
let currentName = "";

export function activeView(): string {
  return currentName;
}

/** Activate a view: destroy the old one FIRST, then render the new.
 *  The sessions rail stays put on EVERY view — new conversations and
 *  history are reachable from any tab (it lives outside the view root). */
export function show(name: string): void {
  current?.destroy();
  if (name === "desk" || currentName === "desk") {
    history.replaceState(null, "", location.pathname + location.search + (name === "desk" ? "#desk" : ""));
  }
  currentName = name in VIEWS ? name : "chat";
  current = (VIEWS[name] ?? VIEWS.chat!)();
  document.querySelectorAll<HTMLButtonElement>(".nav-btn").forEach((button) => {
    const active = button.dataset.view === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
  });
}

// Build the nav buttons: a pixel icon + a label each (the icon set lives
// in icons.ts; emoji would fight the retro look). The order tells the
// product story: talk → discrete work → runs → the continuous seat →
// everything that supports them. The label is its own span so the
// collapsed rail can hide it and keep the icon; the title carries the
// name for the tooltip that then stands in for it.
const NAV: [string, string][] = [
  ["chat", "Chat"], ["desk", "Desk"], ["trajectory", "Trajectory"], ["research", "Research"],
  ["primary", "Primary"], ["models", "Models"], ["memory", "Memory"],
  ["gallery", "Gallery"], ["soul", "Soul"], ["settings", "Settings"],
];
const navBox = document.getElementById("nav")!;
for (const [name, label] of NAV) {
  const button = document.createElement("button");
  button.className = "nav-btn";
  button.type = "button";
  button.dataset.view = name;
  button.title = label;
  button.setAttribute("role", "tab");
  const text = document.createElement("span");
  text.className = "nav-label";
  text.textContent = label;
  button.append(icon(name), text);
  button.onclick = () => show(name);
  navBox.append(button);
}
// The Files panel (code.ts) is a PANE beside the view, toggled from the
// session header — it follows the session's workspace, so it has no nav
// button of its own any more (2026-09-15).
initCodePane(document.getElementById("code-pane")!);
void toggleCode;

// The conversation rail: every conversation, on every view (it mounts
// once and lives for the app's lifetime — see sessions.ts).
initSessionsRail(sessionsBox);

// Land on chat, and offer the tour on a first launch.
const atDesk = location.hash === "#desk";
show(atDesk ? "desk" : "chat");
if (!atDesk) maybeShowTour(document.getElementById("overlay-root")!);
window.addEventListener("hashchange", () => { if (location.hash === "#desk") show("desk"); });
