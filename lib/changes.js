// The Changes view: run `lens diff`, lay out diff.json as a function graph by service, the code panel.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.

import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";
import { LENS, DOT, fail, firstLine, still, hash, KIND_NAME, edgeId, location } from "./util.js";

export class ChangesMethods {
  // ---- the branch's change as a function graph (`lens diff`: parsed, no tokens) ----

  async diffSignature() {
    const git = (args) => exec("git", ["--no-optional-locks", ...args], { cwd: this.root }).catch(fail);
    const [head, st, num] = await Promise.all([git(["rev-parse", "HEAD"]), git(["status", "--porcelain=v1"]), git(["diff", "--numstat", "HEAD"])]);
    return hash(head.stdout + st.stdout + num.stdout);
  }

  loadDiff(cx, force = false) {
    if (!this.root || this.diffBusy) return;
    this.diffBusy = true; this.diffError = null;
    const root = this.root;
    cx.spawn(async (cx) => {
      try {
        const sig = await this.diffSignature();
        const key = `lens.diffsig:${root}`;
        let text = force ? null : await readTextFile(`${this.gitDir}/lens/diff.json`).catch(() => null);
        if (!text || localStorage.getItem(key) !== sig) {
          cx.notify();
          const r = await exec(LENS, ["diff", "--repo", root], { timeout: 300000 }).catch(fail);
          if (r.code !== 0) throw new Error(`lens diff: ${firstLine(r)}`);
          text = await readTextFile(`${this.gitDir}/lens/diff.json`);
          if (!text) throw new Error("diff.json is too large to read (over 1 MiB): the branch changes too much to draw");
          localStorage.setItem(key, sig);
        }
        if (root !== this.root) return;
        this.diff = JSON.parse(text); this.diffSig = sig;
        if (this.dsel && !this.diff.nodes.some((n) => n.id === this.dsel)) this.dsel = null;
        await this.relayoutDiff();
      } catch (e) { this.diffError = String(e.message ?? e); }
      finally { this.diffBusy = false; cx.notify(); }
    });
    cx.notify();
  }

  async relayoutDiff() {
    if (!this.diff) return;
    const gen = (this.diffGen = (this.diffGen ?? 0) + 1), L = await this.layoutFunctions(this.diff, this.dsel, "diff");
    if (gen === this.diffGen) this.dlayout = L;
  }

  // The function graph as Graphviz lays it out: one cluster per group (a service in Changes, a file in a module),
  // changed functions bigger. Shared by Changes and the drill-down's module level.
  async layoutFunctions(d, sel, prefix) {
    const t = theme();
    const color = (c) => (c ?? "#888888").slice(0, 7), q = (x) => JSON.stringify(x);
    const lines = [
      "digraph G {",
      `graph [rankdir=LR, pad=0, nodesep=0.25, ranksep=0.7, bgcolor="transparent", fontname="Helvetica", newrank=true];`,
      `node [shape=box, fixedsize=true, label="", style=invis];`,
      `edge [color="${color(t.muted)}", arrowsize=0.6, penwidth=1.1];`,
    ];
    const byGroup = {};
    for (const n of d.nodes) if (n.kind !== "rest") (byGroup[n.group ?? n.service] ??= []).push(n);
    // Focus mode's rest box stands outside every file cluster.
    for (const n of d.nodes) if (n.kind === "rest") lines.push(`${q(n.id)} [width=${Math.max(1.7, n.qual.length * 0.088 + 0.45).toFixed(2)}, height=0.56];`);
    Object.keys(byGroup).sort().forEach((g, i) => {
      const label = d.path && g.startsWith(`${d.path}/`) ? g.slice(d.path.length + 1) : g;
      lines.push(`subgraph "cluster_${i}" { label=${q(label)}; labeljust=l; fontsize=12; fontcolor="${color(t.muted)}"; color="${color(t.border)}"; style=rounded; margin=16;`);
      for (const n of byGroup[g]) {
        const big = n.role === "changed" || n.kind === "class" || n.kind === "rest";
        const w = Math.max(big ? 1.7 : 1.35, n.qual.length * (big ? 0.088 : 0.078) + 0.45);
        lines.push(`${q(n.id)} [width=${w.toFixed(2)}, height=${big ? 0.56 : 0.44}];`);
      }
      lines.push("}");
    });
    const status = Object.fromEntries(d.nodes.map((n) => [n.id, n.status]));
    for (const e of d.edges) {
      const hot = sel && (e.from === sel || e.to === sel);
      const broken = status[e.to] === "deleted";
      const attrs = [];
      if (e.count > 1) attrs.push(`label=" ${e.count} "`, "fontsize=10", `fontcolor="${color(hot ? t.accent : t.dim)}"`, `fontname="Helvetica"`);
      if (hot) attrs.push(`color="${color(t.accent)}"`, "penwidth=2");
      else if (broken) attrs.push(`color="${color(t.ansi1)}"`, "style=dashed");
      lines.push(`${q(e.from)} -> ${q(e.to)}${attrs.length ? ` [${attrs.join(", ")}]` : ""};`);
    }
    lines.push("}");
    return this.dotLayout(lines.join("\n"), prefix);
  }

  selectDiff(id, cx) {
    this.dsel = this.dsel === id ? null : id;
    cx.spawn(async (cx) => { try { await this.relayoutDiff(); } catch (e) { this.diffError = String(e.message ?? e); } cx.notify(); });
    cx.notify();
  }

  statusColor(t, st) { return { added: t.ansi2, modified: t.ansi3, deleted: t.ansi1 }[st] ?? t.dim; }

  diffCanvas(t) {
    const L = this.dlayout, d = this.diff;
    if (!d || !L) return div().flex_1().p(20).text_color(t.dim).child(this.diffBusy ? "Reading the branch's changes (parsing functions, finding callers)…" : this.diffError ?? "No diff yet");
    if (!d.nodes.length) return v_flex().flex_1().p(20).gap(6).text_color(t.dim)
      .child(div().child(d.files.length ? `${d.files.length} files changed on ${d.branch}, but no functions in TypeScript, JavaScript or Python.` : `No changes on ${d.branch} vs ${d.base}.`));
    const s = this.scale(L);
    const boxes = this.functionBoxes(t, d, L, s, this.dsel, (id, cx) => this.selectDiff(id, cx));
    return this.zoomArea(t, "lens-diff", L, s, boxes)
      .child(h_flex().absolute().left(16).bottom(12).gap(12).px(10).py(5).rounded(6).bg(t.popover).border_1().border_color(t.border).text_size(11).text_color(t.dim)
        .children(["added", "modified", "deleted"].map((k) => h_flex().gap(5).items_center().child(div().w(7).h(7).rounded(4).bg(this.statusColor(t, k))).child(k)))
        .child(div().child("· grey = callers and callees, unchanged · red dashed arrow = calls a removed function")));
  }

  // Function boxes over a laid-out graph. A double-click opens the function in Neovim.
  functionBoxes(t, d, L, s, sel, onSelect) {
    const ts = Math.max(10.5, Math.min(13, 12.5 * s));
    const nbr = sel ? new Set(d.edges.flatMap((e) => (e.from === sel ? [e.to] : e.to === sel ? [e.from] : []))) : null;
    return d.nodes.map((n) => {
      const p = L.nodes[n.id];
      if (!p) return null;
      const on = sel === n.id, changed = n.role === "changed", big = changed || n.kind === "class";
      const c = n.status ? this.statusColor(t, n.status) : t.accent;
      if (n.kind === "rest") return v_flex().id(`d-${n.id}`).absolute().left((p.x - p.w / 2) * s).top((p.y - p.h / 2) * s).w(p.w * s).h(p.h * s)
        .rounded(6).border_1().border_dashed().justify_center().px(6).cursor_pointer().border_color(on ? t.accent : t.muted).bg(on ? t.accent + "26" : t.background)
        .hover((st) => st.border_color(t.accent))
        .on_click((e, cx) => (e.click_count === 2 ? this.setFocus(null, cx) : onSelect(n.id, cx)))
        .child(div().truncate().text_size(ts).text_color(t.muted).child(n.qual))
        .child(div().truncate().text_size(ts - 2.5).text_color(t.dim).child(`${n.rest} hidden`));
      const sub = changed ? `${n.status} · ${n.file.split("/").pop()}:${n.line}` : n.kind === "class" ? `class · ${n.file.split("/").pop()}:${n.line}` : null;
      return v_flex().id(`d-${n.id}`).absolute().left((p.x - p.w / 2) * s).top((p.y - p.h / 2) * s).w(p.w * s).h(p.h * s)
        .rounded(6).border_1().justify_center().px(6).cursor_pointer()
        .border_color(on ? t.accent : changed ? c : nbr?.has(n.id) ? t.muted : t.border)
        .bg(on ? t.accent + "26" : changed ? c + "1f" : t.background)
        .when(n.status === "deleted", (e) => e.border_dashed())
        .when(this.focusOf()?.id === n.id, (e) => e.border_2().border_color(t.accent))
        .when(!!nbr && !on && !nbr.has(n.id), (e) => e.opacity(0.45))
        .hover((st) => st.border_color(t.accent))
        .on_click((e, cx) => { if (e.click_count === 2) { if (n.status !== "deleted") this.openFile({ file: n.file, line: n.line }, "nvim"); } else onSelect(n.id, cx); })
        .child(div().truncate().text_size(big ? ts : ts - 1).when(big, (e) => e.font_semibold()).text_color(big || !n.role ? t.foreground : t.muted).child(n.qual))
        .when(!!sub, (e) => e.child(div().truncate().text_size(ts - 2.5).text_color(t.dim).child(sub)));
    }).filter(Boolean);
  }

  // wrap: false keeps each line on one row and scrolls sideways, so a long line's tail can't pass for a new line.
  codeLines(t, lines, { wrap = true, id = "code" } = {}) {
    const mono = settings().font_family ?? "JetBrains Mono";
    const rows = lines.slice(0, 300).map((l, i) => div().id(`cl-${i}`).px(8).when(wrap, (e) => e.whitespace_normal()).when(!wrap, (e) => e.whitespace_nowrap())
        .when(l.startsWith("@@"), (e) => e.text_color(t.dim).bg(t.raised))
        .when(l.startsWith("+"), (e) => e.text_color(t.foreground).bg(t.ansi2 + "1c"))
        .when(l.startsWith("-"), (e) => e.text_color(t.muted).bg(t.ansi1 + "1c"))
        .when(l.startsWith(" "), (e) => e.text_color(t.muted))
        .child(l.replace(/\t/g, "    ") || " "));
    const box = v_flex().rounded(6).border_1().border_color(t.border).bg(t.background).py(4).font_family(mono).text_size(11);
    if (wrap) return box.children(rows);
    return box.id(id).overflow_x_scroll().child(v_flex().flex_none().min_w_full().children(rows));
  }

  diffBody(t) {
    const d = this.diff;
    if (!d) return v_flex().child(div().text_color(t.dim).child(this.diffError ?? (this.diffBusy ? "Reading changes…" : "No diff yet.")));
    const n = this.dsel && d.nodes.find((x) => x.id === this.dsel);
    const name = (id) => d.nodes.find((x) => x.id === id);
    if (!n) {
      const k = {}; for (const x of d.nodes) if (x.role === "changed") k[x.status] = (k[x.status] ?? 0) + 1;
      return v_flex()
        .child(div().text_size(14).font_semibold().child(`${d.branch} vs ${d.base}`))
        .child(div().text_size(11.5).text_color(t.dim).child(`${d.files.length} files · ${Object.entries(k).map(([a, b]) => `${b} ${a}`).join(" · ") || "no functions changed"} · built ${d.built.replace("T", " ")}`))
        .when(!!d.truncated, (e) => e.child(div().pt(4).text_size(11).text_color(t.blocked).child("Large change: callers and callees are partial.")))
        .child(this.section(t, `SERVICES TOUCHED (${d.services.length})`))
        .child(div().text_size(12).child(d.services.join(" · ") || "none"))
        .child(this.section(t, "FILES"))
        .children(d.files.map((f, i) => h_flex().id(`df-${i}`).gap(6).py(2).cursor_pointer().hover((st) => st.text_color(t.accent))
          .on_click((_e, cx) => { const first = d.nodes.find((x) => x.file === f.path && x.role === "changed"); if (first) this.selectDiff(first.id, cx); else this.openFile({ file: f.path, line: 1 }, "nvim"); })
          .child(div().w(12).text_size(11).text_color(f.status === "A" ? t.ansi2 : f.status === "D" ? t.ansi1 : t.ansi3).child(f.status))
          .child(div().flex_1().min_w(0).truncate().text_size(12).text_color(f.code ? t.foreground : t.muted).child(f.path))
          .child(div().text_size(10.5).text_color(t.ansi2).child(f.add ? `+${f.add}` : ""))
          .child(div().text_size(10.5).text_color(t.ansi1).child(f.del ? `−${f.del}` : ""))));
    }
    const callers = d.edges.filter((e) => e.to === n.id).map((e) => name(e.from)).filter(Boolean);
    const callees = d.edges.filter((e) => e.from === n.id).map((e) => name(e.to)).filter(Boolean);
    const link = (x, arrow) => h_flex().id(`dl-${arrow}-${x.id}`).gap(6).py(2).cursor_pointer().hover((st) => st.text_color(t.accent))
      .on_click((_e, cx) => this.selectDiff(x.id, cx))
      .child(div().w(7).h(7).rounded(4).bg(this.statusColor(t, x.status)))
      .child(div().flex_1().min_w(0).truncate().text_size(12).child(`${arrow} ${x.qual}`))
      .child(div().text_size(10.5).text_color(t.dim).child(x.service));
    return v_flex()
      .child(h_flex().gap(8).items_center().child(div().w(9).h(9).rounded(5).bg(this.statusColor(t, n.status))).child(div().flex_1().min_w(0).truncate().text_size(15).font_semibold().child(n.qual)))
      .child(h_flex().id("dopen").gap(6).cursor_pointer().on_click((_e, _cx) => this.openFile({ file: n.file, line: n.line }, "nvim"))
        .child(div().text_size(11.5).text_color(t.accent).child(`${n.file}:${n.line}`))
        .child(div().text_size(11.5).text_color(t.dim).child(`· ${n.status === "context" ? "unchanged" : n.status} · ${n.service}`)))
      .when(callers.length > 0, (e) => e.child(this.section(t, `CALLED BY (${callers.length})${n.status === "deleted" ? " · these now call a removed function" : ""}`)).children(callers.map((x) => link(x, "←"))))
      .when(callees.length > 0, (e) => e.child(this.section(t, `CALLS (${callees.length})`)).children(callees.map((x) => link(x, "→"))))
      .when(n.code.length > 0, (e) => e.child(this.section(t, "CHANGE")).child(this.codeLines(t, n.code)))
      .when(!n.code.length, (e) => e.child(div().pt(8).text_size(11.5).text_color(t.dim).child("Not changed on this branch: shown because a changed function calls it or is called by it.")));
  }
}
