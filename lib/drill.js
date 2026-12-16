// Drill-down: a service's modules (`lens modules`), then a module's classes and functions (`lens module`).
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.
//
// The Map is level 0. `this.levels` holds the levels opened below it, each { kind: "service" | "module", key,
// label, arg, file, data, layout, sel, busy, error }. A level's file lives under <lens_dir>/modules/ and is rebuilt
// when its commit is not HEAD. Zoom is shared by every level; each level keeps its own pan (a ScrollHandle).

import { div } from "gpui-kit";
import { v_flex, h_flex, ScrollHandle } from "gpui-base";
import { exec, readTextFile, theme, settings } from "herdr";
import { LENS, fail, firstLine, still, edgeId, slug } from "./util.js";
import { REST } from "./focus.js";

const DRILLABLE = new Set(["app", "lib"]);
const CODE_MAX = 150;   // lines of a function shown in the panel before "open in nvim"

export class DrillMethods {
  level() { return this.view === "map" ? this.levels.at(-1) ?? null : null; }

  canDrill(n) { return !!n && n.dir != null && DRILLABLE.has(n.kind); }

  // Handles are made in init (the Map) and pushLevel, never in render, which may not create state.
  scrollFor(key) { return this.scrolls[key] ?? null; }

  // ---- moving between levels ----

  openService(n, cx) {
    if (!this.canDrill(n)) return;
    this.pushLevel({ kind: "service", key: `s:${n.id}`, label: n.label, arg: n.id, file: `modules/${slug(n.id)}.json` }, cx);
  }

  openModule(m, cx) {
    if (!m) return;
    const service = this.levels.findLast((l) => l.kind === "service")?.arg ?? null;
    this.pushLevel({ kind: "module", key: `m:${m.dir}`, label: m.label, arg: m.dir, service, file: `modules/${slug(m.dir)}.module.json` }, cx);
  }

  pushLevel(lv, cx, focus = null) {
    this.scrolls[lv.key] ??= ScrollHandle.new();
    this.levels.push({ ...lv, data: null, view: null, layout: null, sel: null, focus, busy: "", error: null });
    this.loadLevel(this.levels.at(-1), cx);
  }

  // Back to level i: 0 is the Map.
  goLevel(i, cx) { if (i < this.levels.length) { this.levels.length = i; this.saveFocus(); cx.notify(); } }

  up(cx) { if (this.view === "map" && this.levels.length) this.goLevel(this.levels.length - 1, cx); }

  // `lens.drill`: open the selected box at the current level.
  drill(cx) {
    if (this.view !== "map") return;
    const lv = this.level();
    if (!lv) { if (this.sel?.type === "node") this.openService(this.arch?.nodes.find((n) => n.id === this.sel.id), cx); }
    else if (lv.kind === "service" && lv.sel?.type === "node" && lv.sel.id !== REST) this.openModule(lv.data?.modules.find((m) => m.id === lv.sel.id), cx);
  }

  // From a function's "calls outside", open the other module of the same service in place of this one.
  jumpModule(id, cx) {
    const parent = this.levels.at(-2), m = parent?.data?.modules.find((x) => x.id === id);
    if (!m) return;
    this.levels.length -= 1;
    this.openModule(m, cx);
  }

  // ---- data ----

  loadLevel(lv, cx, force = false) {
    if (!this.root || lv.busy) return;
    const root = this.root, path = `${this.gitDir}/lens/${lv.file}`;
    lv.busy = lv.kind === "service" ? `Reading ${lv.label}'s modules and imports…` : `Reading ${lv.label}'s functions and calls…`; lv.error = null;
    let head = "";
    cx.spawn(async (cx) => {
      try {
        head = (await exec("git", ["rev-parse", "--short", "HEAD"], { cwd: root }).catch(fail)).stdout.trim();
        let text = force ? null : await readTextFile(path).catch(() => null);
        let data = text ? JSON.parse(text) : null;
        if (!data || !sameCommit(data.commit, head)) {
          cx.notify();
          const args = lv.kind === "service" ? ["modules", "--repo", root, "--service", lv.arg] : ["module", "--repo", root, "--path", lv.arg, ...(lv.service ? ["--service", lv.service] : [])];
          const r = await exec(LENS, args, { timeout: 300000 }).catch(fail);
          if (r.code !== 0) throw new Error(`lens ${args[0]}: ${firstLine(r)}`);
          text = await readTextFile(path);
          if (!text) throw new Error(`${lv.file} is too large to read (over 1 MiB)`);
          data = JSON.parse(text);
        }
        if (root !== this.root || !this.levels.includes(lv)) return;
        lv.data = data; lv.failedAt = null;
        if (lv.kind === "module") { this.code = {}; this.codeError = {}; }   // the files may have changed with the commit
        if (lv.sel && !this.levelHas(lv, lv.sel)) lv.sel = null;
        await this.layoutLevel(lv);
        if (lv.kind === "module") {
          this.loadCard(lv.arg, lv.service, cx);
          const fn = lv.sel && lv.data.nodes.find((x) => x.id === lv.sel);
          if (fn) this.loadCode(fn.file, cx);
        }
      } catch (e) { lv.error = String(e.message ?? e); lv.failedAt = head; }
      finally { lv.busy = ""; cx.notify(); }
    });
    cx.notify();
  }

  levelHas(lv, sel) {
    if (lv.kind === "module") return lv.data.nodes.some((n) => n.id === sel);
    return sel.type === "node" ? lv.data.modules.some((m) => m.id === sel.id) : lv.data.edges.some((e) => edgeId(e) === sel.id);
  }

  // A level built at an older commit is rebuilt when it is shown; checked every few seconds while open.
  // A rebuild that failed at this HEAD isn't retried until HEAD moves or Rebuild is clicked.
  pollLevel(cx) {
    const lv = this.level();
    if (!lv?.data || lv.busy || !this.root) return;
    cx.spawn(async (cx) => {
      const head = (await exec("git", ["rev-parse", "--short", "HEAD"], { cwd: this.root }).catch(fail)).stdout.trim();
      if (!head || this.level() !== lv) return;
      if (!sameCommit(lv.data.commit, head) && lv.failedAt !== head) this.loadLevel(lv, cx);
      // The card on screen follows HEAD too (the module level's card reloads with the level).
      const m = lv.kind === "service" && lv.sel?.type === "node" ? lv.data.modules.find((x) => x.id === lv.sel.id) : null;
      const c = m && this.cards[m.dir];
      if (c?.data && !c.busy && !sameCommit(c.data.commit, head) && c.failedAt !== head) this.loadCard(m.dir, lv.arg, cx);
    });
  }

  // Lays out the level as shown: its focused graph when focused (lib/focus.js), else all of it.
  // Sets lv.view and lv.layout together; of overlapping layouts only the newest lands.
  async layoutLevel(lv) {
    const v = this.levelView(lv), gen = (lv.gen = (lv.gen ?? 0) + 1);
    const L = await (lv.kind === "module" ? this.layoutFunctions(v, lv.sel, "module") : this.layoutModules(v, lv.sel));
    if (gen !== lv.gen) return;
    lv.view = v; lv.layout = L;
    // Focus can hide the selection: drop it rather than point at a box that isn't drawn.
    if (lv.sel && !this.levelHas({ ...lv, data: v }, lv.sel)) lv.sel = null;
  }

  async layoutModules(d, sel) {
    const t = theme(), q = (x) => JSON.stringify(x), color = (c) => (c ?? "#888888").slice(0, 7);
    const touches = (e) => sel && (sel.type === "edge" ? edgeId(e) === sel.id : e.from === sel.id || e.to === sel.id);
    const lines = [
      "digraph G {",
      `graph [rankdir=TB, pad=0, nodesep=0.4, ranksep=0.75, bgcolor="transparent", fontname="Helvetica", newrank=true];`,
      `node [shape=box, fixedsize=true, label="", style=invis];`,
      `edge [color="${color(t.muted)}", fontcolor="${color(t.dim)}", fontsize=10, fontname="Helvetica", arrowsize=0.6, penwidth=1.1];`,
    ];
    for (const m of d.modules) {
      const w = Math.max(1.35, m.label.length * 0.1 + 0.55, this.moduleSub(m).length * 0.075 + 0.45);
      lines.push(`${q(m.id)} [width=${w.toFixed(2)}, height=0.66];`);
    }
    for (const e of d.edges) {
      const attrs = [`label=" ${e.count} "`, `penwidth=${Math.min(3.5, 1 + Math.log2(e.count) * 0.5).toFixed(2)}`];
      if (touches(e)) attrs.push(`color="${color(t.accent)}"`, `fontcolor="${color(t.accent)}"`);
      lines.push(`${q(e.from)} -> ${q(e.to)} [${attrs.join(", ")}];`);
    }
    lines.push("}");
    return this.dotLayout(lines.join("\n"), "modules");
  }

  moduleSub(m) {
    if (m.rest) return `${plural(m.rest, "module")} hidden · ${m.functions} fn`; return `${plural(m.files, "file")} · ${m.functions} fn${m.classes ? ` · ${plural(m.classes, "class", "classes")}` : ""}`;
  }

  selectLevel(sel, cx) {
    const lv = this.level();
    if (!lv) return;
    const same = sel && lv.sel && (lv.kind === "module" ? sel === lv.sel : sel.type === lv.sel.type && sel.id === lv.sel.id);
    lv.sel = same ? null : sel;
    const fn = lv.kind === "module" && lv.sel && lv.sel !== REST && lv.data?.nodes.find((x) => x.id === lv.sel);
    if (fn) this.loadCode(fn.file, cx);
    const m = lv.kind === "service" && lv.sel?.type === "node" && lv.sel.id !== REST && lv.data?.modules.find((x) => x.id === lv.sel.id);
    if (m) this.loadCard(m.dir, lv.arg, cx);
    cx.spawn(async (cx) => { try { await this.layoutLevel(lv); } catch (e) { lv.error = String(e.message ?? e); } cx.notify(); });
    cx.notify();
  }

  stepLevel(by, cx) {
    const lv = this.level();
    const v = lv?.view ?? lv?.data;
    const ids = v ? (lv.kind === "module" ? v.nodes : v.modules).map((n) => n.id) : [];
    if (!ids.length) return;
    const cur = lv.kind === "module" ? ids.indexOf(lv.sel) : lv.sel?.type === "node" ? ids.indexOf(lv.sel.id) : -1;
    const next = ids[(cur < 0 ? (by > 0 ? 0 : ids.length - 1) : (cur + by + ids.length) % ids.length)];
    lv.sel = null;
    this.selectLevel(lv.kind === "module" ? next : { type: "node", id: next }, cx);
  }

  // For asking an agent about the selection (see ask.js).
  levelTarget() {
    const lv = this.level(), d = lv?.view ?? lv?.data;
    if (!d) return { id: lv?.arg ?? "system", text: `the ${lv?.kind} ${lv?.label}`, evidence: [] };
    if (lv.kind === "module") {
      const n = lv.sel && d.nodes.find((x) => x.id === lv.sel);
      return n ? { id: n.id, text: `the ${n.kind} ${n.qual} at ${n.file}:${n.line} in module ${d.path}`, evidence: [{ file: n.file, line: n.line }] }
        : { id: d.path, text: `the module ${d.path} (its classes and functions)`, evidence: [] };
    }
    if (!lv.sel) return { id: lv.arg, text: `the service ${lv.label} (${d.dir === "." ? "the repo root" : `${d.dir}/`}) and its modules`, evidence: [] };
    if (lv.sel.type === "node") {
      const m = d.modules.find((x) => x.id === lv.sel.id);
      return m ? { id: m.id, text: `the module ${m.dir} of service ${lv.label}`, evidence: [] } : null;
    }
    const e = d.edges.find((x) => edgeId(x) === lv.sel.id);
    return e ? { id: lv.sel.id, text: `the imports from module ${e.from} to module ${e.to}`, evidence: e.evidence } : null;
  }

  // ---- drawing ----

  crumbs(t) {
    const names = [this.arch?.name ?? this.root?.split("/").pop() ?? "system", ...this.levels.map((l) => l.label)];
    return h_flex().h(30).flex_none().px(16).gap(6).items_center().border_b(1).border_color(t.border).text_size(12)
      .children(names.flatMap((name, i) => {
        const last = i === names.length - 1;
        const crumb = still(div().id(`crumb-${i}`).px(6).py(1).rounded(4).child(name)
          .when(last, (e) => e.font_semibold())
          .when(!last, (e) => e.text_color(t.muted).cursor_pointer().hover((st) => st.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.goLevel(i, cx))));
        return i ? [div().text_color(t.dim).child("›"), crumb] : [crumb];
      }))
      .child(div().flex_1())
      .child(div().text_size(11).text_color(t.dim).child("Esc goes up a level"));
  }

  levelCanvas(t) {
    const lv = this.level(), L = lv.layout, d = lv.view ?? lv.data;
    if (!d || !L) return div().flex_1().p(20).text_color(lv.error ? t.blocked : t.dim).child(lv.error || lv.busy || "Loading…");
    const s = this.scale(L), scroll = this.scrollFor(lv.key);
    if (lv.kind === "module") {
      if (!d.nodes.length) return div().flex_1().p(20).text_color(t.dim).child(`No functions or classes in ${d.path}.`);
      return this.zoomArea(t, "lens-module", L, s, this.functionBoxes(t, d, L, s, lv.sel, (id, cx) => this.selectLevel(id, cx)), scroll)
        .child(this.legend(t, "boxes grouped by file · arrow = calls · double-click opens the code"));
    }
    if (!d.modules.length) return div().flex_1().p(20).text_color(t.dim).child(`No code modules in ${d.dir}/.`);
    const ts = Math.max(10.5, Math.min(13, 12.5 * s)), sel = lv.sel;
    const linked = sel?.type === "node" ? new Set(d.edges.flatMap((e) => (e.from === sel.id ? [e.to] : e.to === sel.id ? [e.from] : []))) : null;
    const boxes = d.modules.map((m) => {
      const p = L.nodes[m.id];
      if (!p) return null;
      const on = sel?.type === "node" && sel.id === m.id;
      return v_flex().id(`m-${m.id}`).absolute().left((p.x - p.w / 2) * s).top((p.y - p.h / 2) * s).w(p.w * s).h(p.h * s)
        .rounded(7).border_1().justify_center().items_center().cursor_pointer().gap(1)
        .border_color(on ? t.accent : linked?.has(m.id) ? t.muted : t.border).bg(on ? t.accent + "26" : t.background)
        .when(!!linked && !on && !linked.has(m.id), (e) => e.opacity(0.5))
        .hover((st) => st.border_color(t.accent))
        .when(!!m.rest, (e) => e.border_dashed())
        .when(lv.focus?.id === m.id, (e) => e.border_2().border_color(t.accent))
        // A double-click takes the same path as lens.drill (openModule); on the rest box it leaves focus.
        .on_click((e, cx) => (e.click_count === 2 ? (m.rest ? this.setFocus(null, cx) : this.openModule(m, cx)) : this.selectLevel({ type: "node", id: m.id }, cx)))
        .child(div().text_size(ts).font_semibold().text_color(t.foreground).child(m.label))
        .child(div().text_size(ts - 2).text_color(t.dim).child(this.moduleSub(m)));
    }).filter(Boolean);
    const labels = L.labels.map((l) => div().id(`ml-${l.id}`).absolute().left(l.x * s - 16).top(l.y * s - 9).w(32).h(18).rounded(4).cursor_pointer()
      .when(sel?.type === "edge" && sel.id === l.id, (e) => e.border_1().border_color(t.accent))
      .hover((st) => st.bg(t.hover + "88"))
      .on_click((_e, cx) => this.selectLevel({ type: "edge", id: l.id }, cx)));
    return this.zoomArea(t, "lens-modules", L, s, [...labels, ...boxes], scroll)
      .child(this.legend(t, "arrow = imports, labelled with the number of import lines · double-click a module to open it"));
  }

  legend(t, text) {
    return h_flex().absolute().left(16).bottom(12).px(10).py(5).rounded(6).bg(t.popover).border_1().border_color(t.border).text_size(11).text_color(t.dim).child(text);
  }

  levelBody(t) {
    const lv = this.level(), d = lv.view ?? lv.data;
    if (!d) return v_flex().child(div().text_color(lv.error ? t.blocked : t.dim).child(lv.error || lv.busy || "Loading…"));
    const warn = (e) => e.child(div().pt(4).text_size(11).text_color(t.blocked).child("Large: this level is cut short (truncated)."));
    const row = (id, left, right, onClick) => h_flex().id(id).gap(6).py(2).cursor_pointer().hover((st) => st.text_color(t.accent)).on_click((_e, cx) => onClick(cx))
      .child(div().flex_1().min_w(0).truncate().text_size(12).child(left)).child(div().text_size(10.5).text_color(t.dim).child(right));
    if (lv.kind === "module") return this.moduleBody(t, lv, d, row, warn);
    const label = (id) => d.modules.find((m) => m.id === id)?.label ?? id;
    if (!lv.sel) {
      const all = lv.data;   // the overview counts the whole service, not just what focus shows
      return v_flex()
        .child(div().text_size(14).font_semibold().child(lv.label))
        .child(div().text_size(11.5).text_color(t.dim).child(`${all.dir === "." ? "repo root" : `${all.dir}/`} · ${all.modules.length} modules · ${all.edges.length} import links · built at ${all.commit}`))
        .when(!!d.truncated, warn)
        .child(this.section(t, "MODULES (by size)"))
        .children(all.modules.slice().sort((a, b) => b.loc - a.loc).map((m) => row(`mm-${m.id}`, m.label, `${m.loc} loc · ${m.functions} fn`, (cx) => (d.modules.some((x) => x.id === m.id) ? this.selectLevel({ type: "node", id: m.id }, cx) : this.focusOn(m.id, cx)))))
        .child(div().pt(10).text_size(11.5).text_color(t.dim).child("Click a module or an import count; double-click a module to open it."));
    }
    if (lv.sel.type === "node") {
      const m = d.modules.find((x) => x.id === lv.sel.id);
      if (!m) return v_flex();
      if (m.rest) return this.restBody(t, `${plural(m.rest, "module")} of ${lv.label} folded away by focus.`);
      const out = d.edges.filter((e) => e.from === m.id), inn = d.edges.filter((e) => e.to === m.id);
      const link = (e, arrow, other) => row(`me-${arrow}-${edgeId(e)}`, `${arrow} ${label(other)}`, `${e.count} import${e.count > 1 ? "s" : ""}`, (cx) => this.selectLevel({ type: "edge", id: edgeId(e) }, cx));
      return v_flex()
        .child(div().text_size(15).font_semibold().child(m.label))
        .child(div().text_size(11.5).text_color(t.dim).child(`${m.dir}/ · ${plural(m.files, "file")} · ${plural(m.functions, "function")} · ${plural(m.classes, "class", "classes")} · ${m.loc} loc`))
        .child(h_flex().pt(8).gap(6).child(this.button(t, "open-module", "Open module", (cx) => this.openModule(m, cx), { solid: true }))
          .child(this.button(t, "focus-module", "Focus", (cx) => this.focusOn(m.id, cx))))
        .when(out.length > 0, (e) => e.child(this.section(t, `IMPORTS (${out.length})`)).children(out.map((x) => link(x, "→", x.to))))
        .when(inn.length > 0, (e) => e.child(this.section(t, `IMPORTED BY (${inn.length})`)).children(inn.map((x) => link(x, "←", x.from))))
        .child(this.cardView(t, m.dir));
    }
    const e = d.edges.find((x) => edgeId(x) === lv.sel.id);
    return e ? v_flex()
      .child(div().text_size(15).font_semibold().child(`${label(e.from)} → ${label(e.to)}`))
      .child(div().text_size(11.5).text_color(t.dim).child(`${e.count} import line${e.count > 1 ? "s" : ""}${e.evidence.length < e.count ? `, first ${e.evidence.length} shown` : ""}`))
      .child(this.section(t, "EVIDENCE")).child(this.evidenceList(t, e.evidence)) : v_flex();
  }

  // The selected function's or class's source, lines line..end, read once per file (loadCode) and capped.
  codeSection(t, n) {
    const text = this.code[n.file];
    const head = this.section(t, "CODE");
    if (text == null) return v_flex().child(head).child(div().text_size(11.5).text_color(t.dim).child(this.codeError[n.file] ?? "Reading the file…"));
    const all = text.split("\n").slice(n.line - 1, n.end), shown = all.slice(0, CODE_MAX), w = String(n.line + shown.length - 1).length;
    return v_flex().child(head)
      .child(this.codeLines(t, shown.map((l, i) => ` ${String(n.line + i).padStart(w)}  ${l}`), { wrap: false, id: `code-${n.id}` }))
      .when(all.length > CODE_MAX, (e) => e.child(div().id("code-more").pt(4).text_size(11).text_color(t.accent).cursor_pointer()
        .on_click((_e, _cx) => this.openFile({ file: n.file, line: n.line + CODE_MAX }, "nvim")).child(`${all.length - CODE_MAX} more lines: open in nvim`)));
  }

  // Reads a file of the analysed repo for the CODE section. Called from event handlers; read-only.
  loadCode(file, cx) {
    if (!this.root || !file || this.code[file] != null || this.codeBusy.has(file)) return;
    this.codeBusy.add(file);
    const root = this.root;
    cx.spawn(async (cx) => {
      const text = await readTextFile(`${root}/${file}`).catch(() => null);
      this.codeBusy.delete(file);
      if (root !== this.root) return;
      if (text == null) this.codeError[file] = "Couldn't read the file (missing, or over 1 MiB).";
      else this.code[file] = text;
      cx.notify();
    });
  }

  restBody(t, text) {
    return v_flex()
      .child(div().text_size(15).font_semibold().child("Rest (outside the focus)"))
      .child(div().pt(4).text_size(12).text_color(t.muted).child(text))
      .child(div().pt(4).text_size(11.5).text_color(t.dim).child("The arrows to and from it count the links they stand for. Raise hops or press Esc to see more."));
  }

  moduleBody(t, lv, d, row, warn) {
    const byId = Object.fromEntries(d.nodes.map((n) => [n.id, n]));
    const n = lv.sel && byId[lv.sel];
    if (n?.kind === "rest") return this.restBody(t, `${plural(n.rest, "function")} of ${d.path} folded away by focus.`);
    if (!n) {
      d = lv.data;   // the overview counts the whole module, not just what focus shows
      const files = {}; for (const x of d.nodes) files[x.file] = (files[x.file] ?? 0) + 1;
      return v_flex()
        .child(div().text_size(14).font_semibold().child(d.path))
        .child(div().text_size(11.5).text_color(t.dim).child(`${d.nodes.length} functions and classes · ${d.edges.length} calls · ${d.outside.length} calls to other modules · built at ${d.commit}`))
        .when(!!d.truncated, warn)
        .child(this.section(t, `FILES (${Object.keys(files).length})`))
        .children(Object.entries(files).sort().map(([f, k]) => row(`mf-${f}`, f.startsWith(`${d.path}/`) ? f.slice(d.path.length + 1) : f, `${k}`, () => this.openFile({ file: f, line: 1 }, "nvim"))))
        .child(div().pt(10).text_size(11.5).text_color(t.dim).child("Click a box to see its callers and callees; double-click to open the code."))
        .child(this.cardView(t, d.path));
    }
    const callers = d.edges.filter((e) => e.to === n.id && byId[e.from]).map((e) => [byId[e.from], e]);
    const callees = d.edges.filter((e) => e.from === n.id && byId[e.to]).map((e) => [byId[e.to], e]);
    const outside = d.outside.filter((o) => o.from === n.id);
    const mono = settings().font_family ?? "JetBrains Mono";
    // Under each call row, the first call site (edge evidence); click it to open that line.
    const site = (id, ev) => !ev ? null : div().id(id).pl(14).pb(2).truncate().font_family(mono).text_size(10.5).text_color(t.dim).cursor_pointer()
      .hover((st) => st.text_color(t.accent)).on_click((_e, _cx) => this.openFile(ev, "nvim")).child(`${ev.file.split("/").pop()}:${ev.line}  ${ev.text.trim()}`);
    const link = ([x, e], arrow) => v_flex().child(row(`ml-${arrow}-${x.id}`, `${arrow} ${x.qual}`, x.file.split("/").pop(), (cx) => this.selectLevel(x.id, cx)))
      .when(!!e.evidence?.[0], (el) => el.child(site(`mls-${arrow}-${x.id}`, e.evidence[0])));
    return v_flex()
      .child(div().text_size(15).font_semibold().truncate().child(n.qual))
      .child(h_flex().id("mopen").gap(6).cursor_pointer().on_click((_e, _cx) => this.openFile({ file: n.file, line: n.line }, "nvim"))
        .child(div().text_size(11.5).text_color(t.accent).child(`${n.file}:${n.line}`))
        .child(div().text_size(11.5).text_color(t.dim).child(`· ${n.kind}${n.exported ? " · exported" : ""} · ${n.end - n.line + 1} lines`)))
      .child(h_flex().pt(8).child(this.button(t, "focus-fn", "Focus", (cx) => this.focusOn(n.id, cx))))
      .child(this.codeSection(t, n))
      .when(callers.length > 0, (e) => e.child(this.section(t, `CALLED BY (${callers.length})`)).children(callers.map((x) => link(x, "←"))))
      .when(callees.length > 0, (e) => e.child(this.section(t, `CALLS (${callees.length})`)).children(callees.map((x) => link(x, "→"))))
      .when(outside.length > 0, (e) => e.child(this.section(t, `CALLS IN OTHER MODULES (${outside.length})`))
        .children(outside.map((o, i) => v_flex().child(row(`mo-${i}`, `→ ${o.name}`, `${o.module}${o.count > 1 ? ` ×${o.count}` : ""}`, (cx) => this.jumpModule(o.module, cx)))
          .when(!!o.evidence?.[0], (el) => el.child(site(`mos-${i}`, o.evidence[0]))))))
      .when(!callers.length && !callees.length && !outside.length, (e) => e.child(div().pt(8).text_size(11.5).text_color(t.dim).child("No calls to or from it found inside this module.")));
  }
}

function plural(n, one, many = `${one}s`) { return `${n} ${n === 1 ? one : many}`; }

// Short shas from different git calls can differ in length; one prefixing the other is the same commit.
function sameCommit(a, b) { return !!a && !!b && (a.startsWith(b) || b.startsWith(a)); }
