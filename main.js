// Lens: the architecture map of the focused pane's repo (cmd-shift-g, or "Lens: architecture map" in the palette).
//
// The map comes from `lens map` (~/.local/bin/lens): services, data stores, queues and external APIs parsed from
// workspaces, compose files, config and SDK imports, each with the file and line that proves it, saved in
// <git-dir>/lens/arch.json. Graphviz (`dot`) lays it out; edges are drawn as an SVG, boxes as native elements so
// they can be clicked. Click a box or an edge label: the right panel shows its evidence (click a line to open it in
// Neovim in a new tab, or Zed), its connections and its notes. Ask a question about the selection (or the whole
// system): it goes to an agent in this space, which answers by pinning a note with `lens note`, never in chat.
//
// Read-only on the repo. Writes only <git-dir>/lens/ (through `lens`) and its rendered SVGs under data/lens/.


import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";
import { LENS, DOT, fail, firstLine, still, hash, KIND_NAME, edgeId, location } from "./lib/util.js";
import { MapMethods } from "./lib/map.js";
import { ChangesMethods } from "./lib/changes.js";
import { AskMethods } from "./lib/ask.js";
import { UiMethods } from "./lib/ui.js";
import { TableMethods } from "./lib/tables.js";

export default class Lens extends View {
  init(_props, cx) {
    this.handle = cx.focus_handle();
    this.root = null; this.gitDir = null; this.arch = null; this.layout = null; this.notes = [];
    this.sel = null;               // { type: "node" | "edge", id }
    this.agent = null; this.note = ""; this.error = null; this.busy = ""; this.typing = false; this.canvasW = 900; this.zoom = 1;
    this.view = localStorage.getItem("lens.view") === "changes" ? "changes" : "map";
    this.diff = null; this.dlayout = null; this.dsel = null; this.diffBusy = false; this.diffError = null; this.tick = 0;
    this.ask = InputState.new({ placeholder: "Ask about the selection, or the whole system…  Enter sends to the agent" });
    this.ask.on("submit", (_e, cx) => this.sendAsk(cx));
    this.ask.on("focus", (_e, cx) => { this.typing = true; cx.notify(); });
    this.ask.on("blur", (_e, cx) => { this.typing = false; cx.notify(); });
    if (checking()) return;
    // "lens.map" / "lens.changes" (palette, keys) switch the view of an open Lens.
    cx.spawn(async (cx) => { for (;;) { const c = await nextCommand(); this.command(c, cx); cx.notify(); } });
    this.load(cx);
    // Notes arrive from agents through `lens note`; the map changes when rebuilt elsewhere.
    cx.timer.every(3000, (cx) => { if (window()?.visible !== false && this.gitDir) this.poll(cx); });
  }

  close() { this.ask?.release(); }

  hide() { const id = props()?.overlay; if (id) closeOverlay(id); }

  // Commands from keys.json, the palette or `herdr-app do lens.<name>`.
  command(c, cx) {
    if (c === "map" || c === "changes") this.setView(c, cx);
    else if (c === "zoom-in") this.zoomBy(1.25, cx);
    else if (c === "zoom-out") this.zoomBy(1 / 1.25, cx);
    else if (c === "fit") { this.zoom = 1; cx.notify(); }
    else if (c === "next" || c === "prev") this.step(c === "next" ? 1 : -1, cx);
    else if (c === "clear") { if (this.dsel) this.selectDiff(this.dsel, cx); if (this.sel) this.select(null, cx); }
  }

  // Move the selection to the next or previous function (Changes) or box (Map).
  step(by, cx) {
    if (this.view === "changes") {
      const ids = (this.diff?.nodes ?? []).filter((n) => n.role === "changed").map((n) => n.id);
      if (!ids.length) return;
      const i = ids.indexOf(this.dsel), next = ids[(i < 0 ? (by > 0 ? 0 : ids.length - 1) : (i + by + ids.length) % ids.length)];
      this.dsel = null; this.selectDiff(next, cx);
    } else {
      const ids = (this.arch?.nodes ?? []).map((n) => n.id);
      if (!ids.length) return;
      const cur = this.sel?.type === "node" ? ids.indexOf(this.sel.id) : -1;
      const next = ids[(cur < 0 ? (by > 0 ? 0 : ids.length - 1) : (cur + by + ids.length) % ids.length)];
      this.sel = null; this.select({ type: "node", id: next }, cx);
    }
  }

  setView(v, cx) { this.view = v; localStorage.setItem("lens.view", v); cx.notify(); }

  poll(cx) {
    if (++this.tick % 2 === 0 && this.view === "changes" && !this.diffBusy && this.root) {
      cx.spawn(async (cx) => { const sig = await this.diffSignature(); if (sig !== this.diffSig && !this.diffBusy) this.loadDiff(cx); });
    }
    cx.spawn(async (cx) => {
      const changedNotes = await this.readNotes();
      const t = await readTextFile(`${this.gitDir}/lens/arch.json`).catch(() => null);
      if (t && t !== this.archText) { this.archText = t; this.arch = JSON.parse(t); await this.relayout(); cx.notify(); }
      else if (changedNotes) cx.notify();
    });
  }

  rebuild(cx) { this.load(cx, true); }

  zoomBy(f, cx) { this.zoom = Math.max(0.25, Math.min(6, this.zoom * f)); cx.notify(); }

  pickRepo(cx) {
    const space = location().space;
    cx.spawn(async (cx) => {
      const dir = await pickFolder({ prompt: "Repo to map" }).catch(() => null);
      if (!dir || !space) return;
      localStorage.setItem(`lens.folder:${space}`, dir);
      this.load(cx);
    });
  }

  openFile(ev, editor) {
    const path = `${this.root}/${ev.file}`;
    if (editor === "zed") exec("zed", [`${path}:${ev.line}`]).catch(() => null);
    else run("tab.new", { name: ev.file.split("/").pop(), folder: this.root, argv: ["nvim", `+${ev.line}`, path] });
  }

  render(cx) {
    const t = theme(), a = this.arch;
    const stale = a && this.head && a.commit !== this.head;
    const bar = h_flex().h(42).flex_none().px(16).items_center().gap(10).border_b(1).border_color(t.border).cursor_move()
      .child(div().text_size(14).font_semibold().child("Lens"))
      .children(["map", "changes"].map((v) => still(div().id(`view-${v}`).px(8).py(2).rounded(5).text_size(12).cursor_pointer()
        .when(this.view === v, (e) => e.bg(t.selected)).when(this.view !== v, (e) => e.text_color(t.muted).hover((st) => st.bg(t.hover)))
        .on_click((_e, cx) => this.setView(v, cx)).child(v === "map" ? "Map" : `Changes${this.diff ? ` · ${this.diff.nodes.filter((n) => n.role === "changed").length}` : ""}`))))
      .when(this.view === "changes" && this.diffBusy, (e) => e.child(div().text_size(11.5).text_color(t.dim).child("reading changes…")))
      .when(!!this.root, (e) => e.child(div().text_color(t.muted).child(`${this.root.split("/").pop()} · ${this.branch}`)))
      .when(!!stale, (e) => e.child(div().text_size(11.5).text_color(t.blocked).child(`map from ${a.commit}, HEAD is ${this.head}`)))
      .when(!!this.busy, (e) => e.child(div().text_size(11.5).text_color(t.dim).child(this.busy)))
      .child(div().flex_1())
      .when(!!a && this.view === "map", (e) => e.child(this.button(t, "explain", "Explain all", (cx) => this.explainAll(cx), { enabled: !!this.chosenAgent() })))
      .child(this.button(t, "folder", "Folder…", (cx) => this.pickRepo(cx)))
      .child(this.view === "map" ? this.button(t, "rebuild", "Rebuild", (cx) => this.rebuild(cx), { enabled: !this.busy && !!this.root })
        : this.button(t, "rediff", "Refresh", (cx) => this.loadDiff(cx, true), { enabled: !this.diffBusy && !!this.root }))
      .child(this.button(t, "hide", "×", () => this.hide()));
    return v_flex().id("lens-root").size_full().bg(t.popover).text_color(t.foreground).text_size(12.5)
      .track_focus(this.handle).on_key_down((e, cx) => {
        if (!this.typing && (e.key === "=" || e.key === "+")) { this.zoomBy(1.25, cx); return; }
        if (!this.typing && e.key === "-") { this.zoomBy(1 / 1.25, cx); return; }
        if (!this.typing && e.key === "0") { this.zoom = 1; cx.notify(); return; }
        if (!this.typing && (e.key === "j" || e.key === "k")) { this.step(e.key === "j" ? 1 : -1, cx); return; }
        if (e.key !== "escape") return;
        cx.stop_propagation();
        if (this.typing) { this.ask.blur(); this.typing = false; cx.notify(); }
        else if (this.view === "changes" && this.dsel) this.selectDiff(this.dsel, cx);
        else if (this.view === "map" && this.sel) this.select(null, cx);
        else this.hide();
      })
      .child(bar)
      .when(!!this.error && !!a, (e) => e.child(div().px(16).py(4).text_size(11.5).text_color(t.blocked).child(this.error)))
      .child(h_flex().flex_1().min_h(0).child(still(this.view === "changes" ? this.diffCanvas(t) : this.canvas(t))).child(this.panel(t)));
  }
}

// The view's methods are grouped by feature in lib/*.js and copied onto the class here.
function mixin(target, ...sources) {
  for (const s of sources) for (const k of Object.getOwnPropertyNames(s.prototype)) if (k !== "constructor") target.prototype[k] = s.prototype[k];
}
mixin(Lens, MapMethods, ChangesMethods, AskMethods, UiMethods, TableMethods);
