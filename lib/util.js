// Shared constants and helpers for the Lens mod.

import { View, div, image } from "gpui-kit";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";

export const LENS = `${home()}/.local/bin/lens`;
export const DOT = "/opt/homebrew/bin/dot";
export const fail = (e) => ({ code: 1, stdout: "", stderr: String(e) });
export const firstLine = (r) => (r.stderr || r.stdout || "").trim().split("\n").filter(Boolean).pop() || `exit ${r.code}`;
export const still = (el) => el.on_mouse_down("left", (_e, cx) => cx.stop_propagation());
export const hash = (s) => { let h = 5381; for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0; return (h >>> 0).toString(36); };
export const KIND_NAME = { app: "service", lib: "library", store: "database", cache: "cache", queue: "queue", storage: "object storage", external: "external API" };
export const edgeId = (e) => `${e.from}->${e.to}`;

// The repo of the focused pane, else a folder picked for this space, else the space's folder.
export function location() {
  const space = spaces().find((s) => s.active), f = focused();
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  const on = space?.machine ?? null;
  const picked = space ? localStorage.getItem(`lens.folder:${space.id}`) : null;
  const tries = [...new Set([picked, pane?.cwd || f?.cwd, space?.folder].filter(Boolean))];
  return { tries, on, space: space?.id ?? null };
}
