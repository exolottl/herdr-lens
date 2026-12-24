// The Map view: load and lay out arch.json, draw boxes and edges, the evidence/notes panel.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.

import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";
import { LENS, DOT, fail, firstLine, still, hash, KIND_NAME, edgeId, location } from "./util.js";

export class MapMethods {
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

  async readNotes() {
    const t = await readTextFile(`${this.gitDir}/lens/notes.json`).catch(() => null);
    if (t !== this.notesText) { this.notesText = t; try { this.notes = t ? JSON.parse(t) : []; } catch { this.notes = []; } return true; }
    return false;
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
        .children(this.tableList(t, n.kind === "store" ? { store: n.id } : { service: n.id }))
        .when(n.evidence.length > 0, (e) => e.child(this.section(t, "EVIDENCE")).child(this.evidenceList(t, n.evidence)));
    } else {
      const e = a.edges.find((x) => edgeId(x) === s.id);
      const name = (id) => a.nodes.find((m) => m.id === id)?.label ?? id;
      body = e ? v_flex()
        .child(div().text_size(15).font_semibold().child(`${name(e.from)} → ${name(e.to)}`))
        .child(div().text_size(11.5).text_color(t.dim).child(`${e.label} · ${e.kind === "import" ? "package import" : e.kind === "external" ? "SDK in code" : "found in config and code"}`))
        .children(this.tableList(t, { store: e.to, service: e.from }))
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
}
