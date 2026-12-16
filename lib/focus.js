// Focus mode: one box and its 1–3 hop neighbours; everything else folds into a single "rest" box.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.
//
// Works at every level: the Map (`this.mapFocus`) and each drill-down level (`level.focus`), as { id, hops }.
// The focused graph is derived from the level's data before layout: kept nodes, a rest node, kept edges, and
// one edge per kept node to or from the rest, counting (and keeping the evidence of) the edges it stands for.
// The deepest focus is saved per repo in localStorage, with the drill path to it, and restored on open.

import { div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { still } from "./util.js";

export const REST = "__rest__";

// Nodes within `hops` steps of `id`, following edges both ways.
export function reach(edges, id, hops) {
  const adj = new Map(), add = (a, b) => { if (!adj.has(a)) adj.set(a, []); adj.get(a).push(b); };
  for (const e of edges) { add(e.from, e.to); add(e.to, e.from); }
  const seen = new Set([id]);
  let ring = [id];
  for (let h = 0; h < hops && ring.length; h++) {
    const next = [];
    for (const n of ring) for (const m of adj.get(n) ?? []) if (!seen.has(m)) { seen.add(m); next.push(m); }
    ring = next;
  }
  return seen;
}

// The focused graph. `rest(hidden)` makes the rest node; `restEdge(from, to, collapsed)` the edge standing for
// `collapsed` edges between a kept node and the rest.
export function collapse(nodes, edges, id, hops, rest, restEdge) {
  const keep = reach(edges, id, hops);
  const hidden = nodes.filter((n) => !keep.has(n.id));
  if (!hidden.length) return { nodes, edges, hidden: 0 };
  const kept = [], groups = new Map();
  for (const e of edges) {
    const a = keep.has(e.from), b = keep.has(e.to);
    if (a && b) kept.push(e);
    else if (a || b) {
      const from = a ? e.from : REST, to = a ? REST : e.to, k = `${from}->${to}`;
      if (!groups.has(k)) groups.set(k, { from, to, list: [] });
      groups.get(k).list.push(e);
    }
  }
  return { nodes: [...nodes.filter((n) => keep.has(n.id)), rest(hidden)], edges: [...kept, ...[...groups.values()].map((g) => restEdge(g.from, g.to, g.list))], hidden: hidden.length };
}

const evidenceOf = (list, max) => list.flatMap((e) => e.evidence ?? []).slice(0, max);

export class FocusMethods {
  // The focus of the level on screen, or null.
  focusOf() {
    if (this.view !== "map") return null;
    const lv = this.level();
    return lv ? lv.focus : this.mapFocus;
  }

  // `lens.focus`: focus the selected box, or leave focus.
  toggleFocus(cx) {
    if (this.view !== "map") return;
    if (this.focusOf()) { this.setFocus(null, cx); return; }
    const lv = this.level();
    const id = !lv ? (this.sel?.type === "node" ? this.sel.id : null) : lv.kind === "module" ? lv.sel : lv.sel?.type === "node" ? lv.sel.id : null;
    if (!id || id === REST) { this.note = "Select a box to focus on."; cx.notify(); return; }
    this.setFocus({ id, hops: this.focusHops ?? 1 }, cx);
  }

  focusOn(id, cx) { if (id && id !== REST) this.setFocus({ id, hops: this.focusHops ?? 1 }, cx); }

  setHops(hops, cx) {
    const f = this.focusOf();
    this.focusHops = hops;
    if (f) this.setFocus({ ...f, hops }, cx);
  }

  setFocus(f, cx) {
    const lv = this.level();
    if (lv) lv.focus = f; else this.mapFocus = f;
    if (this.note.startsWith("Select a box")) this.note = "";
    this.saveFocus();
    cx.spawn(async (cx) => {
      try { if (lv) await this.layoutLevel(lv); else await this.relayout(); }
      catch (e) { if (lv) lv.error = String(e.message ?? e); else this.error = String(e.message ?? e); }
      cx.notify();
    });
    cx.notify();
  }

  // ---- the focused graphs, one per kind of level ----

  mapView() {
    const a = this.arch, f = this.mapFocus;
    if (!a || !f) return a;
    if (!a.nodes.some((n) => n.id === f.id)) { this.mapFocus = null; this.saveFocus(); return a; }
    const g = collapse(a.nodes, a.edges, f.id, f.hops,
      (hidden) => ({ id: REST, label: "rest of system", kind: "rest", sub: `${hidden.length} part${hidden.length > 1 ? "s" : ""} hidden`, evidence: [], hidden: hidden.map((n) => n.id) }),
      (from, to, list) => ({ from, to, label: list.length > 1 ? `${list.length} links` : list[0].label, kind: "rest", count: list.length, evidence: evidenceOf(list, 6) }));
    return { ...a, nodes: g.nodes, edges: g.edges };
  }

  levelView(lv) {
    const d = lv.data, f = lv.focus;
    if (!d || !f) return d;
    if (lv.kind === "service") {
      if (!d.modules.some((m) => m.id === f.id)) { lv.focus = null; this.saveFocus(); return d; }
      const sum = (hidden, k) => hidden.reduce((s, m) => s + (m[k] ?? 0), 0);
      const g = collapse(d.modules, d.edges, f.id, f.hops,
        (hidden) => ({ id: REST, label: "rest of service", dir: d.dir, rest: hidden.length, files: sum(hidden, "files"), functions: sum(hidden, "functions"), classes: sum(hidden, "classes"), loc: sum(hidden, "loc") }),
        (from, to, list) => ({ from, to, kind: "import", count: list.reduce((s, e) => s + e.count, 0), evidence: evidenceOf(list, 3) }));
      return { ...d, modules: g.nodes, edges: g.edges };
    }
    if (!d.nodes.some((n) => n.id === f.id)) { lv.focus = null; this.saveFocus(); return d; }
    const g = collapse(d.nodes, d.edges, f.id, f.hops,
      (hidden) => ({ id: REST, name: "rest", qual: "rest of module", kind: "rest", file: d.path, line: 1, end: 1, rest: hidden.length }),
      (from, to, list) => ({ from, to, kind: "call", count: list.length }));
    return { ...d, nodes: g.nodes, edges: g.edges };
  }

  // ---- saved per repo ----

  saveFocus() {
    if (!this.root) return;
    const key = `lens.focus:${this.root}`, chain = [{ focus: this.mapFocus }, ...this.levels];
    let deepest = -1;
    chain.forEach((l, i) => { if (l.focus) deepest = i; });
    if (deepest < 0) { localStorage.removeItem(key); return; }
    const levels = this.levels.slice(0, deepest).map(({ kind, key: k, label, arg, service, file }) => ({ kind, key: k, label, arg, service, file }));
    localStorage.setItem(key, JSON.stringify({ levels, ...chain[deepest].focus }));
  }

  // Called once per repo, before the Map's first layout.
  restoreFocus(cx) {
    if (this.restoredFor === this.root) return;
    this.restoredFor = this.root;
    let s = null;
    try { s = JSON.parse(localStorage.getItem(`lens.focus:${this.root}`) ?? "null"); } catch { s = null; }
    if (!s?.id) return;
    // A saved path through a service the map no longer has would rebuild levels only to drop them.
    const svc = s.levels?.[0];
    if (svc && !this.arch?.nodes.some((n) => n.id === svc.arg)) { localStorage.removeItem(`lens.focus:${this.root}`); return; }
    const hops = Math.max(1, Math.min(3, s.hops ?? 1));
    this.focusHops = hops;
    if (!s.levels?.length) { this.mapFocus = { id: s.id, hops }; return; }
    s.levels.forEach((l, i) => this.pushLevel(l, cx, i === s.levels.length - 1 ? { id: s.id, hops } : null));
  }

  // ---- drawing ----

  focusLabel(id) {
    const lv = this.level();
    if (!lv) return this.arch?.nodes.find((n) => n.id === id)?.label ?? id;
    if (lv.kind === "service") return lv.data?.modules.find((m) => m.id === id)?.label ?? id;
    return lv.data?.nodes.find((n) => n.id === id)?.qual ?? id;
  }

  // Over the canvas while focused: what is focused, the hop count, and the way out.
  focusBar(t) {
    const f = this.focusOf();
    return still(h_flex().absolute().left(16).top(12).gap(6).p(3).pl(10).rounded(7).bg(t.popover).border_1().border_color(t.accent).items_center().text_size(11.5)
      .child(div().text_color(t.dim).child("Focus"))
      .child(div().font_semibold().child(this.focusLabel(f.id)))
      .child(div().pl(6).text_color(t.dim).child("hops"))
      .children([1, 2, 3].map((h) => div().id(`hops-${h}`).w(22).h(22).flex().items_center().justify_center().rounded(5).cursor_pointer()
        .when(f.hops === h, (e) => e.bg(t.selected).font_semibold()).when(f.hops !== h, (e) => e.text_color(t.muted).hover((st) => st.bg(t.hover)))
        .on_click((_e, cx) => this.setHops(h, cx)).child(String(h))))
      .child(this.button(t, "focus-leave", "Leave · Esc", (cx) => this.setFocus(null, cx))));
  }
}
