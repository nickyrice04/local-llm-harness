/** session.ts — the session model on the client: ONE place that knows
 *  which conversation is open and what it is (mode, workspace root,
 *  permission level, effort, locked), so the chat, the Files panel and
 *  the Trajectory tab never disagree.
 *
 *  A session is created lazily by the first message (POST /api/chat
 *  carries the settings); until then the "draft" holds what the composer
 *  chose. The mode and the workspace are pickable only while the session
 *  is unlocked (no model output yet) — dsh's rule: the tool set is part
 *  of the log's meaning. Permission and effort change any time.
 *
 *  The draft's last choices are remembered in localStorage so a new
 *  session starts where the last one did (dsh remembers the workspace
 *  the same way).
 */

import { get, patch as patchApi } from "./api";

export interface ModeInfo {
  id: string; name: string; description: string; needs_workspace: boolean; workspace_note: string;
}
export interface Menus {
  modes: ModeInfo[];
  permissions: { id: string; name: string; description: string }[];
  efforts: string[];
  defaults: { mode: string; permission: string; effort: string };
}
export interface SessionInfo {
  id: string; title: string; kind: string; mode: string; workspace: string;
  permission: string; effort: string; locked: boolean; model_id: string; branched_from: string;
  active: boolean; goal?: string;
}

/** The composer's choices for the NEXT session (or the open one's live settings). */
export interface Draft { mode: string; workspace: string; permission: string; effort: string }

const DRAFT_KEY = "seymour-session-draft";
let menus: Menus | null = null;
let current: SessionInfo | null = null;
let draft: Draft = loadDraft();
const listeners = new Set<() => void>();

function loadDraft(): Draft {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (raw) return { mode: "standard", workspace: "", permission: "workspace_write", effort: "medium", ...JSON.parse(raw) };
  } catch { /* fresh */ }
  return { mode: "standard", workspace: "", permission: "workspace_write", effort: "medium" };
}

function notify(): void { listeners.forEach((fn) => { try { fn(); } catch (e) { console.error(e); } }); }

/** Subscribe to session/draft changes; returns the unsubscribe. */
export function onSession(fn: () => void): () => void { listeners.add(fn); return () => listeners.delete(fn); }

/** The menus (modes, permissions, efforts), fetched once. */
export async function loadMenus(): Promise<Menus> {
  if (menus) return menus;
  menus = await get<Menus>("/api/modes");
  if (!draft.mode) draft.mode = menus.defaults.mode;
  return menus;
}
export function menusNow(): Menus | null { return menus; }
export function modeInfo(id: string): ModeInfo | undefined { return menus?.modes.find((m) => m.id === id); }

/** The open session (null while drafting a new one). */
export function currentSession(): SessionInfo | null { return current; }
export function setCurrentSession(info: SessionInfo | null): void { current = info; notify(); }

/** The draft for a new session. */
export function draftNow(): Draft { return { ...draft }; }
export function setDraft(change: Partial<Draft>): void {
  draft = { ...draft, ...change };
  try { localStorage.setItem(DRAFT_KEY, JSON.stringify(draft)); } catch { /* private mode */ }
  notify();
}

/** The EFFECTIVE settings: the open session's, or the draft's. */
export function effective(): Draft {
  if (current) return { mode: current.mode, workspace: current.workspace, permission: current.permission, effort: current.effort };
  return draftNow();
}

/** The workspace root the Files panel and @ picker read ("" = none). */
export function currentWorkspace(): string { return effective().workspace; }

/** Does the effective mode have a workspace at all? */
export function hasWorkspace(): boolean {
  const mode = modeInfo(effective().mode);
  return !!(mode?.needs_workspace && effective().workspace);
}

/** Change a live session's settings on the server (permission/effort any
 *  time; mode/workspace only while unlocked — the server says so). */
export async function updateSession(change: Partial<Draft> & { title?: string }): Promise<SessionInfo> {
  if (!current) throw new Error("no session open");
  const updated = await patchApi<SessionInfo>(`/api/sessions/${current.id}`, change);
  current = { ...current, ...updated };
  notify();
  return current;
}
