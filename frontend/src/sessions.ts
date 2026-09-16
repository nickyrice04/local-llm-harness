/** sessions.ts — the conversation rail: EVERY conversation, on every view.
 *
 * One list under the "New conversation" button: plain chats, agent tasks,
 * research runs — because "deep research is a chat, just a special kind
 * of chat" (the OOP framing: one base class, many subclasses). Each row
 * reads  [title] … [cycle while live] [kind symbol] — the symbol sits at
 * the row's far edge (the mockup), and the cycle only exists while
 * something the conversation started actually holds an engine slot (the
 * scheduler's real ledger, never a timer).
 *
 * Mounted ONCE at boot (main.ts) and never destroyed: unlike views, the
 * rail is on every screen, so its bus subscriptions live for the app's
 * lifetime — which is also why starting new work or opening history is
 * possible from ANY tab, not just Chat. When the rail is collapsed to
 * an icon strip (theme.ts), CSS hides the rows and keeps the "+".
 */

import { del, get } from "./api";
import { on } from "./bus";
import { el, mount } from "./dom";
import { icon } from "./icons";
import { activeView, show as showView } from "./main";
import { currentSessionId, presetNew, presetSession } from "./views/chat";

/** The rail's container (#sessions), remembered at init. */
let box: HTMLElement | null = null;

/** Wire the rail up (called once from main.ts). */
export function initSessionsRail(container: HTMLElement): void {
  box = container;
  // Live title updates (the backend names new conversations async).
  on("chat", (event) => {
    if (event.type === "title") refreshSessions();
  });
  // The cycle animations follow the scheduler's real ledger: refresh when
  // slots are granted/released (debounced — grants can burst).
  let timer: number | undefined;
  on("scheduler", (event) => {
    if (!["granted", "released", "abandoned"].includes(event.type)) return;
    clearTimeout(timer);
    timer = setTimeout(refreshSessions, 400) as unknown as number;
  });
  refreshSessions();
}

/** Redraw the whole rail (cheap: one bounded GET, tiny DOM). */
export async function refreshSessions(): Promise<void> {
  if (!box) return;
  const sessions = await get<{
    id: string; title: string; kind: string; active: boolean; mode?: string; workspace?: string;
  }[]>("/api/sessions");
  const current = currentSessionId();

  // "New conversation": a framed button with rivets; in the collapsed
  // rail only its "+" shows, so the title carries the words.
  const newButton = el("button.new-chat.riveted", {
    type: "button",
    title: "New conversation",
    onclick: () => { presetNew(); showView("chat"); },
  });
  newButton.append(icon("plus"), el("span.new-chat-label", {}, "New conversation"));

  const items = sessions.map((s) => {
    const item = el("div.session-item", {
      className: `session-item${s.id === current ? " active" : ""}`,
      // The whole row opens the conversation (jumping to Chat if the
      // user clicked from an organizer tab).
      onclick: () => { presetSession(s.id); showView("chat"); },
    });
    // [title] — ellipsized; when nothing is running it simply gets more
    // of the row (the cycle's spot only exists while it's true).
    const folder = (s.workspace ?? "").split("/").filter(Boolean).pop();
    item.append(el("span.sess-title", { title: `${s.title}\n${s.mode ?? "standard"} mode${folder ? " · " + folder : ""}` }, s.title));
    // [cycle] — only while live in a slot (stepped rotation keeps the
    // pixel look; see .live-cycle in styles.css).
    if (s.active) {
      const live = el("span.live-cycle", { title: "running right now" });
      live.append(icon("cycle"));
      item.append(live);
    }
    // [kind symbol] — the same pixel icon as the matching tab.
    const kindIcon = icon(
      s.kind === "research" ? "research"
        : s.kind === "agent" ? "agent"
        : s.kind === "primary" ? "primary" : "chat");
    kindIcon.classList.add("kind-icon");
    item.append(kindIcon);
    item.append(el("button.del", {
      type: "button",
      title: "delete this conversation",
      onclick: async (event: Event) => {
        event.stopPropagation();       // deleting must not also OPEN it
        try {
          // The backend cancels the conversation's running work FIRST,
          // awaited — and refuses the delete if that fails (4.1). A
          // refusal surfaces; it never silently half-deletes.
          await del(`/api/sessions/${s.id}`);
        } catch (error: any) {
          alert(error?.message ?? "could not delete the conversation");
          return;
        }
        if (currentSessionId() === s.id) {
          presetNew();
          // Only remount chat if the user is LOOKING at chat — deleting
          // from another tab must not yank them away from it.
          if (activeView() === "chat") showView("chat");
        }
        refreshSessions();
      },
    }, "×"));
    return item;
  });
  mount(box, newButton, ...items);
}
