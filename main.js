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

const LENS = `${home()}/.local/bin/lens`;
const DOT = "/opt/homebrew/bin/dot";
const fail = (e) => ({ code: 1, stdout: "", stderr: String(e) });
const firstLine = (r) => (r.stderr || r.stdout || "").trim().split("\n").filter(Boolean).pop() || `exit ${r.code}`;
const still = (el) => el.on_mouse_down("left", (_e, cx) => cx.stop_propagation());
const hash = (s) => { let h = 5381; for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0; return (h >>> 0).toString(36); };
const KIND_NAME = { app: "service", lib: "library", store: "database", cache: "cache", queue: "queue", storage: "object storage", external: "external API" };
const edgeId = (e) => `${e.from}->${e.to}`;

// The repo of the focused pane, else a folder picked for this space, else the space's folder.
function location() {
  const space = spaces().find((s) => s.active), f = focused();
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  const on = space?.machine ?? null;
  const picked = space ? localStorage.getItem(`lens.folder:${space.id}`) : null;
  const tries = [...new Set([picked, pane?.cwd || f?.cwd, space?.folder].filter(Boolean))];
  return { tries, on, space: space?.id ?? null };
}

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

  // ---- data ----

  load(cx, rebuild = false) {
    const loc = location();
    this.busy = rebuild ? "Building map…" : "Loading…"; this.error = null;
    cx.spawn(async (cx) => {
      try {
        let top = null;
        for (const cwd of loc.tries) {
          top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd, on: loc.on }).catch(fail);
          if (top.code === 0) break;
        }
        if (top?.code !== 0) { this.root = null; this.arch = null; this.error = `No git repo in ${loc.tries.join(" or ")}. Pick a folder.`; return; }
        const root = top.stdout.trim();
        if (root !== this.root) { this.sel = null; this.layout = null; this.arch = null; }
        this.root = root;
        this.gitDir = (await exec("git", ["rev-parse", "--absolute-git-dir"], { cwd: root }).catch(fail)).stdout.trim();
        this.head = (await exec("git", ["rev-parse", "--short", "HEAD"], { cwd: root }).catch(fail)).stdout.trim();
        this.branch = (await exec("git", ["branch", "--show-current"], { cwd: root }).catch(fail)).stdout.trim() || "HEAD";
        let text = rebuild ? null : await readTextFile(`${this.gitDir}/lens/arch.json`).catch(() => null);
        if (!text) {
          this.busy = "Building map (reading the repo, ~15 s)…"; cx.notify();
          const r = await exec(LENS, ["map", "--repo", root], { timeout: 300000 }).catch(fail);
          if (r.code !== 0) throw new Error(`lens map: ${firstLine(r)}`);
          text = await readTextFile(`${this.gitDir}/lens/arch.json`);
        }
        this.archText = text;
        this.arch = JSON.parse(text);
        await this.readNotes();
        await this.relayout();
      } catch (e) { this.error = String(e.message ?? e); }
      finally { this.busy = ""; cx.notify(); if (this.root) this.loadDiff(cx); }
    });
    cx.notify();
  }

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
    const d = this.diff, t = theme();
    if (!d) return;
    const color = (c) => (c ?? "#888888").slice(0, 7), q = (x) => JSON.stringify(x);
    const sel = this.dsel;
    const lines = [
      "digraph G {",
      `graph [rankdir=LR, pad=0, nodesep=0.25, ranksep=0.7, bgcolor="transparent", fontname="Helvetica", newrank=true];`,
      `node [shape=box, fixedsize=true, label="", style=invis];`,
      `edge [color="${color(t.muted)}", arrowsize=0.6, penwidth=1.1];`,
    ];
    const bySvc = {};
    for (const n of d.nodes) (bySvc[n.service] ??= []).push(n);
    Object.keys(bySvc).sort().forEach((svc, i) => {
      lines.push(`subgraph "cluster_${i}" { label=${q(svc)}; labeljust=l; fontsize=12; fontcolor="${color(t.muted)}"; color="${color(t.border)}"; style=rounded; margin=16;`);
      for (const n of bySvc[svc]) {
        const big = n.role === "changed";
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
      if (hot) attrs.push(`color="${color(t.accent)}"`, "penwidth=2");
      else if (broken) attrs.push(`color="${color(t.ansi1)}"`, "style=dashed");
      lines.push(`${q(e.from)} -> ${q(e.to)}${attrs.length ? ` [${attrs.join(", ")}]` : ""};`);
    }
    lines.push("}");
    const dot = lines.join("\n");
    const r = await exec("/bin/sh", ["-c", `printf '%s' "$1" | ${DOT} -Tjson0 && printf '\\n@@SVG@@\\n' && printf '%s' "$1" | ${DOT} -Tsvg`, "sh", dot]).catch(fail);
    if (r.code !== 0) throw new Error(`dot: ${firstLine(r)}`);
    const [json, svg] = r.stdout.split("\n@@SVG@@\n");
    const g = JSON.parse(json), [, , W, H] = g.bb.split(",").map(Number);
    const nodes = {};
    for (const o of g.objects ?? []) {
      if (!o.pos || o.nodes) continue;
      const [x, y] = o.pos.split(",").map(Number);
      nodes[o.name] = { x, y: H - y, w: Number(o.width) * 72, h: Number(o.height) * 72 };
    }
    const rel = `data/lens/diff-${hash(svg)}.svg`, abs = `${appHome()}/${rel}`;
    const w = await exec("/bin/sh", ["-c", 'mkdir -p "$(dirname "$1")" && [ -f "$1" ] || printf "%s" "$2" > "$1"', "sh", abs, svg]).catch(fail);
    if (w.code !== 0) throw new Error(`writing the diagram: ${firstLine(w)}`);
    this.dlayout = { W, H, nodes, svg: rel };
  }

  selectDiff(id, cx) {
    this.dsel = this.dsel === id ? null : id;
    cx.spawn(async (cx) => { try { await this.relayoutDiff(); } catch (e) { this.diffError = String(e.message ?? e); } cx.notify(); });
    cx.notify();
  }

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

  statusColor(t, st) { return { added: t.ansi2, modified: t.ansi3, deleted: t.ansi1 }[st] ?? t.dim; }

  zoomArea(t, id, L, s, children) {
    return div().id(id).flex_1().min_w(0).h_full().relative()
      .on_size_change((size, cx) => { const w = size.width / (settings().zoom || 1); if (Math.abs(w - this.canvasW) > 8) { this.canvasW = w; cx.notify(); } })
      .on_pinch((e, cx) => this.zoomBy(1 + e.delta, cx))
      .on_scroll_wheel((e, cx) => { if (e.modifiers.platform || e.modifiers.control) { cx.stop_propagation(); this.zoomBy(e.delta.y > 0 ? 1.1 : 1 / 1.1, cx); } })
      .child(div().id(`${id}-scroll`).absolute().inset_0().overflow_scroll().p(24)
        .child(div().relative().w(L.W * s).h(L.H * s).flex_none()
          .child(image(L.svg).absolute().left(0).top(0).w(L.W * s).h(L.H * s))
          .children(children)))
      .child(h_flex().absolute().right(16).top(12).gap(4).p(3).rounded(7).bg(t.popover).border_1().border_color(t.border)
        .child(this.button(t, `${id}-zout`, "−", (cx) => this.zoomBy(1 / 1.25, cx)))
        .child(div().w(46).text_center().text_size(11.5).text_color(t.muted).child(`${Math.round(s * 100)}%`))
        .child(this.button(t, `${id}-zin`, "+", (cx) => this.zoomBy(1.25, cx)))
        .child(this.button(t, `${id}-zfit`, "Fit", (cx) => { this.zoom = 1; cx.notify(); })));
  }

  diffCanvas(t) {
    const L = this.dlayout, d = this.diff;
    if (!d || !L) return div().flex_1().p(20).text_color(t.dim).child(this.diffBusy ? "Reading the branch's changes (parsing functions, finding callers)…" : this.diffError ?? "No diff yet");
    if (!d.nodes.length) return v_flex().flex_1().p(20).gap(6).text_color(t.dim)
      .child(div().child(d.files.length ? `${d.files.length} files changed on ${d.branch}, but no functions in TypeScript, JavaScript or Python.` : `No changes on ${d.branch} vs ${d.base}.`));
    const fit = Math.min(1.25, (this.canvasW - 48) / L.W), s = Math.max(0.3, Math.min(4, fit * this.zoom));
    const ts = Math.max(10.5, Math.min(13, 12.5 * s));
    const nbr = this.dsel ? new Set(d.edges.flatMap((e) => (e.from === this.dsel ? [e.to] : e.to === this.dsel ? [e.from] : []))) : null;
    const boxes = d.nodes.map((n) => {
      const p = L.nodes[n.id];
      if (!p) return null;
      const c = this.statusColor(t, n.status), on = this.dsel === n.id, changed = n.role === "changed";
      return v_flex().id(`d-${n.id}`).absolute().left((p.x - p.w / 2) * s).top((p.y - p.h / 2) * s).w(p.w * s).h(p.h * s)
        .rounded(6).border_1().justify_center().px(6).cursor_pointer()
        .border_color(on ? t.accent : changed ? c : nbr?.has(n.id) ? t.muted : t.border)
        .bg(on ? t.accent + "26" : changed ? c + "1f" : t.background)
        .when(n.status === "deleted", (e) => e.border_dashed())
        .when(!!nbr && !on && !nbr.has(n.id), (e) => e.opacity(0.45))
        .hover((st) => st.border_color(t.accent))
        .on_click((_e, cx) => this.selectDiff(n.id, cx))
        .child(div().truncate().text_size(changed ? ts : ts - 1).when(changed, (e) => e.font_semibold()).text_color(changed ? t.foreground : t.muted).child(n.qual))
        .when(changed, (e) => e.child(div().truncate().text_size(ts - 2.5).text_color(t.dim).child(`${n.status} · ${n.file.split("/").pop()}:${n.line}`)));
    }).filter(Boolean);
    return this.zoomArea(t, "lens-diff", L, s, boxes)
      .child(h_flex().absolute().left(16).bottom(12).gap(12).px(10).py(5).rounded(6).bg(t.popover).border_1().border_color(t.border).text_size(11).text_color(t.dim)
        .children(["added", "modified", "deleted"].map((k) => h_flex().gap(5).items_center().child(div().w(7).h(7).rounded(4).bg(this.statusColor(t, k))).child(k)))
        .child(div().child("· grey = callers and callees, unchanged · red dashed arrow = calls a removed function")));
  }

  codeLines(t, lines) {
    const mono = settings().font_family ?? "JetBrains Mono";
    return v_flex().rounded(6).border_1().border_color(t.border).bg(t.background).py(4).font_family(mono).text_size(11)
      .children(lines.slice(0, 300).map((l, i) => div().id(`cl-${i}`).px(8).whitespace_normal()
        .when(l.startsWith("@@"), (e) => e.text_color(t.dim).bg(t.raised))
        .when(l.startsWith("+"), (e) => e.text_color(t.foreground).bg(t.ansi2 + "1c"))
        .when(l.startsWith("-"), (e) => e.text_color(t.muted).bg(t.ansi1 + "1c"))
        .when(l.startsWith(" "), (e) => e.text_color(t.muted))
        .child(l.replace(/\t/g, "    ") || " ")));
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

  async readNotes() {
    const t = await readTextFile(`${this.gitDir}/lens/notes.json`).catch(() => null);
    if (t !== this.notesText) { this.notesText = t; try { this.notes = t ? JSON.parse(t) : []; } catch { this.notes = []; } return true; }
    return false;
  }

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

  nodeSize(n) {
    const w = Math.max(1.35, n.label.length * 0.105 + 0.55, (n.sub ?? "").length * 0.078 + 0.45);
    return { w, h: 0.66 };
  }

  // Graphviz places the boxes (json0) and draws the edges (svg); boxes are drawn natively over the svg.
  async relayout() {
    const a = this.arch, t = theme();
    if (!a) return;
    const sel = this.sel, touches = (e) => sel && (sel.type === "edge" ? edgeId(e) === sel.id : e.from === sel.id || e.to === sel.id);
    const color = (c) => (c ?? "#888888").slice(0, 7);
    const lines = [
      "digraph G {",
      `graph [rankdir=TB, pad=0, nodesep=0.4, ranksep=0.85, bgcolor="transparent", fontname="Helvetica", newrank=true];`,
      `node [shape=box, fixedsize=true, label="", style=invis];`,
      `edge [color="${color(t.muted)}", fontcolor="${color(t.muted)}", fontsize=10, fontname="Helvetica", arrowsize=0.6, penwidth=1.1];`,
    ];
    for (const n of a.nodes) { const { w, h } = this.nodeSize(n); lines.push(`"${n.id}" [width=${w.toFixed(2)}, height=${h}];`); }
    const ids = (kinds) => a.nodes.filter((n) => kinds.includes(n.kind)).map((n) => `"${n.id}"`);
    const infra = ids(["store", "cache", "queue", "storage"]), ext = ids(["external"]);
    if (infra.length) lines.push(`{ rank=same; ${infra.join(" ")} }`);
    // External APIs go in rows of 5 under the infrastructure, so a long list doesn't stretch the map sideways.
    let above = infra[0] ?? null;
    for (let i = 0; i < ext.length; i += 5) {
      const row = ext.slice(i, i + 5);
      lines.push(`{ rank=same; ${row.join(" ")} }`);
      if (above) lines.push(`${above} -> ${row[0]} [style=invis, weight=0];`);
      above = row[0];
    }
    const hidden = new Set();
    for (const e of a.edges) {
      const hot = touches(e);
      // SDK links to external APIs show only for the selected box: drawn always, they bury the service graph.
      if (e.kind === "external" && !hot) { hidden.add(edgeId(e)); lines.push(`"${e.from}" -> "${e.to}" [style=invis];`); continue; }
      const style = e.kind === "import" ? "dotted" : e.kind === "external" ? "dashed" : "solid";
      const attrs = [`label=" ${e.label} "`, `style=${style}`];
      if (hot) attrs.push(`color="${color(t.accent)}"`, `fontcolor="${color(t.accent)}"`, "penwidth=2");
      else if (e.kind === "import" || e.kind === "external") attrs.push(`color="${color(t.dim)}"`, `fontcolor="${color(t.dim)}"`);
      lines.push(`"${e.from}" -> "${e.to}" [${attrs.join(", ")}];`);
    }
    lines.push("}");
    const dot = lines.join("\n");
    const r = await exec("/bin/sh", ["-c", `printf '%s' "$1" | ${DOT} -Tjson0 && printf '\\n@@SVG@@\\n' && printf '%s' "$1" | ${DOT} -Tsvg`, "sh", dot]).catch(fail);
    if (r.code !== 0) throw new Error(`dot: ${firstLine(r)}`);
    const [json, svg] = r.stdout.split("\n@@SVG@@\n");
    const g = JSON.parse(json), [, , W, H] = g.bb.split(",").map(Number);
    const nodes = {};
    for (const o of g.objects ?? []) {
      if (!o.pos || o.nodes) continue;
      const [x, y] = o.pos.split(",").map(Number);
      nodes[o.name] = { x, y: H - y, w: Number(o.width) * 72, h: Number(o.height) * 72 };
    }
    const names = (g.objects ?? []).map((o) => o.name);
    const labels = (g.edges ?? []).filter((e) => e.lp).map((e) => {
      const [x, y] = e.lp.split(",").map(Number);
      return { id: `${names.at(e.tail)}->${names.at(e.head)}`, x, y: H - y };
    }).filter((l) => !hidden.has(l.id));
    const rel = `data/lens/map-${hash(svg)}.svg`, abs = `${appHome()}/${rel}`;
    const w = await exec("/bin/sh", ["-c", 'mkdir -p "$(dirname "$1")" && [ -f "$1" ] || printf "%s" "$2" > "$1"', "sh", abs, svg]).catch(fail);
    if (w.code !== 0) throw new Error(`writing the map: ${firstLine(w)}`);
    this.layout = { W, H, nodes, labels, svg: rel };
  }

  select(sel, cx) {
    const same = sel && this.sel && sel.type === this.sel.type && sel.id === this.sel.id;
    this.sel = same ? null : sel;
    cx.spawn(async (cx) => { try { await this.relayout(); } catch (e) { this.error = String(e.message ?? e); } cx.notify(); });
    cx.notify();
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

  // ---- agents ----

  agentsHere() {
    const space = location().space, all = agents();
    const here = all.filter((a) => a.space === space);
    return here.length ? here : all;
  }
  chosenAgent() { const l = this.agentsHere(); return l.find((a) => a.address === this.agent) ?? l.find((a) => a.focused) ?? l[0] ?? null; }
  agentName(a) { return a.pane_name || (a.tab_name && !/^\d+$/.test(a.tab_name) ? a.tab_name : null) || a.program?.name || a.app || "agent"; }

  target() {
    if (this.view === "changes") {
      const d = this.diff, n = d && this.dsel && d.nodes.find((x) => x.id === this.dsel);
      if (n) return { id: n.id, text: `the function ${n.qual} at ${n.file}:${n.line} (${n.status === "context" ? "unchanged, next to the change" : n.status} on branch ${d.branch})`, evidence: [{ file: n.file, line: n.line }] };
      return { id: "branch", text: `the changes on branch ${d?.branch ?? "?"} vs ${d?.base ?? "base"}`, evidence: [] };
    }
    const a = this.arch, s = this.sel;
    if (!a || !s) return { id: "system", text: `the whole system of ${a?.name ?? "this repo"}`, evidence: [] };
    if (s.type === "node") {
      const n = a.nodes.find((x) => x.id === s.id);
      return n ? { id: n.id, text: `the ${KIND_NAME[n.kind] ?? n.kind} "${n.label}" (${n.sub})`, evidence: n.evidence } : null;
    }
    const e = a.edges.find((x) => edgeId(x) === s.id);
    return e ? { id: s.id, text: `the ${e.label} connection from ${e.from} to ${e.to}`, evidence: e.evidence } : null;
  }

  sendAsk(cx, question = this.ask.value().trim()) {
    const agent = this.chosenAgent(), t = this.target();
    if (!question || !t) return;
    if (!agent) { this.note = "No agent in this space to ask."; cx.notify(); return; }
    const ev = t.evidence.slice(0, 6).map((x) => `${x.file}:${x.line}`).join(", ");
    const msg = `Lens question about ${t.text} in ${this.root}${ev ? ` (evidence: ${ev})` : ""}: ${question}\n` +
      `Read the code you need. Do not edit any files. Answer in at most 3 short lines that cite file:line, then pin the answer by running exactly:\n` +
      `${LENS} note --repo ${this.root} '${t.id}' "<your answer>"\nAfter pinning, reply only "pinned".`;
    this.busy = "Asking…";
    cx.spawn(async (cx) => {
      const r = await hc(["send", agent.address, msg]).catch(fail);
      this.busy = "";
      if (r.code !== 0) this.note = `Send failed: ${firstLine(r)}`;
      else { this.note = `Asked ${this.agentName(agent)} (${agent.address}). The answer appears here as a note.`; this.ask.set_value(""); }
      cx.notify();
    });
    cx.notify();
  }

  explainAll(cx) {
    this.sendAsk(cx, `For every node in ${this.gitDir}/lens/arch.json that has no note yet, pin a one-line purpose: run the lens note command once per node id, ` +
      `each answer one line citing file:line. Use the node id as the target instead of 'system'.`);
  }

  // ---- drawing ----

  button(t, id, text, onClick, { solid = false, enabled = true } = {}) {
    return still(h_flex().id(id).h(26).px(10).rounded(6).border_1().flex_none().items_center().text_size(12)
      .border_color(solid && enabled ? t.solid : t.border).bg(solid && enabled ? t.solid : t.background)
      .text_color(!enabled ? t.dim : solid ? t.solid_foreground : t.foreground)
      .when(enabled, (e) => e.cursor_pointer().hover((s) => s.opacity(0.85)).on_click((_e, cx) => { cx.stop_propagation(); onClick(cx); }))
      .child(text));
  }

  kindColor(t, kind) {
    return { app: t.accent, lib: t.muted, store: t.ansi4, cache: t.ansi1, queue: t.ansi3, storage: t.ansi6, external: t.dim }[kind] ?? t.border;
  }

  canvas(t) {
    const L = this.layout;
    if (!L) return div().flex_1().p(20).text_color(t.dim).child(this.busy || this.error || "No map yet");
    // Zoom multiplies the fit-to-width scale: pinch, cmd-scroll, the +/- buttons, or + - 0 keys.
    const fit = Math.min(1.25, (this.canvasW - 48) / L.W), s = Math.max(0.3, Math.min(4, fit * this.zoom));
    const ts = Math.max(10.5, Math.min(13, 12.5 * s));
    const noted = new Set(this.notes.map((n) => n.target));
    const boxes = this.arch.nodes.map((n) => {
      const p = L.nodes[n.id];
      if (!p) return null;
      const c = this.kindColor(t, n.kind), on = this.sel?.type === "node" && this.sel.id === n.id;
      const linked = this.sel && this.sel.type === "node" && this.arch.edges.some((e) => (e.from === this.sel.id && e.to === n.id) || (e.to === this.sel.id && e.from === n.id));
      return v_flex().id(`n-${n.id}`).absolute().left((p.x - p.w / 2) * s).top((p.y - p.h / 2) * s).w(p.w * s).h(p.h * s)
        .rounded(7).border_1().justify_center().items_center().cursor_pointer().gap(1)
        .border_color(on ? t.accent : linked ? c : c + "99").bg(on ? t.accent + "26" : t.background)
        .when(n.kind === "external", (e) => e.border_dashed())
        .hover((st) => st.border_color(t.accent))
        .on_click((_e, cx) => this.select({ type: "node", id: n.id }, cx))
        .child(h_flex().gap(4).items_center()
          .child(div().w(6).h(6).rounded(3).bg(c))
          .child(div().text_size(ts).font_semibold().text_color(t.foreground).child(n.label))
          .when(noted.has(n.id), (e) => e.child(div().text_size(ts - 2).text_color(t.accent).child("●")))
          .when(!!this.diff?.services?.includes(n.id), (e) => e.child(div().px(4).rounded(3).bg(t.ansi3 + "33").text_size(ts - 3).text_color(t.ansi3).child("changed"))))
        .child(div().text_size(ts - 2).text_color(t.dim).child(n.sub ?? ""));
    }).filter(Boolean);
    const labels = L.labels.map((l) => div().id(`l-${l.id}`).absolute().left(l.x * s - 26).top(l.y * s - 9).w(52).h(18).rounded(4).cursor_pointer()
      .when(this.sel?.type === "edge" && this.sel.id === l.id, (e) => e.border_1().border_color(t.accent))
      .hover((st) => st.bg(t.hover + "88"))
      .on_click((_e, cx) => this.select({ type: "edge", id: l.id }, cx)));
    return this.zoomArea(t, "lens-canvas", L, s, [...labels, ...boxes])
      .child(h_flex().absolute().left(16).bottom(12).gap(12).px(10).py(5).rounded(6).bg(t.popover).border_1().border_color(t.border).text_size(11).text_color(t.dim)
        .children(["app", "lib", "store", "cache", "queue", "storage", "external"].filter((k) => this.arch.nodes.some((n) => n.kind === k))
          .map((k) => h_flex().gap(5).items_center().child(div().w(7).h(7).rounded(4).bg(this.kindColor(t, k))).child(KIND_NAME[k])))
        .child(div().child("· dotted = import · select a box to see its external APIs")));
  }

  evidenceList(t, evidence) {
    const mono = settings().font_family ?? "JetBrains Mono";
    return v_flex().gap(4).children(evidence.map((ev, i) => v_flex().id(`ev-${i}-${ev.file}-${ev.line}`).p(6).gap(2).rounded(6).border_1().border_color(t.border)
      .bg(t.background).cursor_pointer().hover((s) => s.border_color(t.accent))
      .on_click((_e, _cx) => this.openFile(ev, "nvim"))
      .child(h_flex().gap(6).items_center()
        .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(t.accent).child(`${ev.file}:${ev.line}`))
        .child(div().id(`zed-${i}-${ev.file}`).text_size(10.5).text_color(t.dim).hover((s) => s.text_color(t.foreground))
          .on_click((_e, cx) => { cx.stop_propagation(); this.openFile(ev, "zed"); }).child("zed")))
      .child(div().font_family(mono).text_size(10.5).text_color(t.muted).truncate().child(ev.text))));
  }

  section(t, title) { return div().pt(10).pb(4).text_size(10.5).font_semibold().text_color(t.muted).child(title); }

  panel(t) {
    const a = this.arch, s = this.sel, tg = this.target();
    const notes = this.notes.filter((n) => n.target === (tg?.id ?? "system"));
    let body;
    if (this.view === "changes") body = this.diffBody(t);
    else if (!a) body = v_flex().child(div().text_color(t.dim).child(this.error ?? "Build the map to begin."));
    else if (!s) {
      const k = {}; for (const n of a.nodes) k[n.kind] = (k[n.kind] ?? 0) + 1;
      body = v_flex()
        .child(div().text_size(14).font_semibold().child(a.name))
        .child(div().text_size(11.5).text_color(t.dim).child(`${a.nodes.length} parts · ${a.edges.length} connections · built ${a.built.replace("T", " ")} at ${a.commit}`))
        .child(this.section(t, "PARTS"))
        .child(div().text_size(12).text_color(t.muted).child(Object.entries(k).map(([kk, v]) => `${v} ${KIND_NAME[kk] ?? kk}${v > 1 ? "s" : ""}`).join(" · ")))
        .child(this.section(t, "BUILT FROM"))
        .child(div().text_size(11.5).text_color(t.muted).child([...(a.sources ?? []), "workspace manifests", "config and code (hosts, ports, SDK imports)"].join(" · ")))
        .child(div().pt(10).text_size(11.5).text_color(t.dim).child("Click a box or an edge label to see the code behind it."));
    } else if (s.type === "node") {
      const n = a.nodes.find((x) => x.id === s.id);
      const out = a.edges.filter((e) => e.from === s.id), inn = a.edges.filter((e) => e.to === s.id);
      const link = (e, other) => h_flex().id(`cn-${edgeId(e)}`).gap(6).py(2).cursor_pointer().hover((st) => st.text_color(t.accent))
        .on_click((_e, cx) => this.select({ type: "edge", id: edgeId(e) }, cx))
        .child(div().w(52).text_size(11).text_color(t.dim).child(e.label)).child(div().text_size(12).child(other));
      body = v_flex()
        .child(h_flex().gap(8).items_center().child(div().w(9).h(9).rounded(5).bg(this.kindColor(t, n.kind))).child(div().text_size(15).font_semibold().child(n.label)))
        .child(div().text_size(11.5).text_color(t.dim).child(`${KIND_NAME[n.kind] ?? n.kind} · ${n.sub}${n.dir ? ` · ${n.dir}/` : ""}`))
        .when(out.length > 0, (e) => e.child(this.section(t, `CALLS (${out.length})`)).children(out.map((x) => link(x, `→ ${a.nodes.find((m) => m.id === x.to)?.label ?? x.to}`))))
        .when(inn.length > 0, (e) => e.child(this.section(t, `CALLED BY (${inn.length})`)).children(inn.map((x) => link(x, `← ${a.nodes.find((m) => m.id === x.from)?.label ?? x.from}`))))
        .when(n.evidence.length > 0, (e) => e.child(this.section(t, "EVIDENCE")).child(this.evidenceList(t, n.evidence)));
    } else {
      const e = a.edges.find((x) => edgeId(x) === s.id);
      const name = (id) => a.nodes.find((m) => m.id === id)?.label ?? id;
      body = e ? v_flex()
        .child(div().text_size(15).font_semibold().child(`${name(e.from)} → ${name(e.to)}`))
        .child(div().text_size(11.5).text_color(t.dim).child(`${e.label} · ${e.kind === "import" ? "package import" : e.kind === "external" ? "SDK in code" : "found in config and code"}`))
        .child(this.section(t, "EVIDENCE")).child(this.evidenceList(t, e.evidence)) : div();
    }
    const list = this.agentsHere(), chosen = this.chosenAgent();
    return still(v_flex().w(380).flex_none().h_full().border_l(1).border_color(t.border)
      .child(v_flex().id("lens-panel").flex_1().min_h(0).overflow_y_scrollbar().p(14).gap(2)
        .child(body)
        .when(notes.length > 0, (e) => e.child(this.section(t, `NOTES (${notes.length})`))
          .children(notes.slice().reverse().map((n, i) => v_flex().id(`note-${i}`).p(8).gap(3).rounded(6).bg(t.raised)
            .child(div().text_size(12.5).child(n.text))
            .child(div().text_size(10.5).text_color(t.dim).child(`${n.by ? n.by + " · " : ""}${n.at.replace("T", " ")}`))))))
      .child(v_flex().flex_none().p(12).gap(8).border_t(1).border_color(t.border)
        .child(div().text_size(11).text_color(t.dim).truncate().child(`Ask about ${tg?.text ?? "the system"}`))
        .child(still(div().id("lens-ask").h(30).px(10).flex().items_center().rounded(7).border_1()
          .border_color(this.typing ? t.accent : t.input).bg(t.background).cursor_text().child(Input.new(this.ask).h_full().text_size(12.5).text_color(t.foreground))))
        .child(h_flex().gap(6).flex_wrap()
          .children(list.map((ag) => h_flex().id(`ag-${ag.address}`).px(8).py(2).gap(5).rounded(10).border_1().cursor_pointer().items_center().text_size(11.5)
            .border_color(chosen?.address === ag.address ? t.accent : t.border).text_color(chosen?.address === ag.address ? t.foreground : t.muted)
            .on_click((_e, cx) => { this.agent = ag.address; cx.notify(); })
            .child(div().w(6).h(6).rounded(3).bg(t[ag.status] ?? t.unknown)).child(`${this.agentName(ag)} · ${ag.address}`)))
          .when(!list.length, (e) => e.child(div().text_size(11.5).text_color(t.dim).child("No agents running"))))
        .when(!!this.note, (e) => e.child(div().text_size(11).text_color(/fail|No agent/.test(this.note) ? t.blocked : t.dim).child(this.note)))));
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
