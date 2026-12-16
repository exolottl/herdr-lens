// Small shared UI pieces: buttons, section headings, the zoomable canvas.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.

import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";
import { LENS, DOT, fail, firstLine, still, hash, KIND_NAME, edgeId, location } from "./util.js";

export class UiMethods {
  // Zoom multiplies the fit-to-width scale: pinch, cmd-scroll, the +/- buttons, or + - 0 keys.
  scale(L) { const fit = Math.min(1.25, (this.canvasW - 48) / L.W); return Math.max(0.3, Math.min(4, fit * this.zoom)); }

  // Graphviz places the boxes (json0) and draws the edges (svg) once; the svg is cached under data/lens/.
  // Edge label positions come back keyed "from->to" so labels can be clicked.
  async dotLayout(dot, prefix) {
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
    });
    const rel = `data/lens/${prefix}-${hash(svg)}.svg`, abs = `${appHome()}/${rel}`;
    const w = await exec("/bin/sh", ["-c", 'mkdir -p "$(dirname "$1")" && [ -f "$1" ] || printf "%s" "$2" > "$1"', "sh", abs, svg]).catch(fail);
    if (w.code !== 0) throw new Error(`writing the diagram: ${firstLine(w)}`);
    return { W, H, nodes, labels, svg: rel };
  }

  // `scroll` (a ScrollHandle) keeps a level's pan while another level is shown.
  zoomArea(t, id, L, s, children, scroll = null) {
    return div().id(id).flex_1().min_w(0).h_full().relative()
      .on_size_change((size, cx) => { const w = size.width / (settings().zoom || 1); if (Math.abs(w - this.canvasW) > 8) { this.canvasW = w; cx.notify(); } })
      .on_pinch((e, cx) => this.zoomBy(1 + e.delta, cx))
      .on_scroll_wheel((e, cx) => { if (e.modifiers.platform || e.modifiers.control) { cx.stop_propagation(); this.zoomBy(e.delta.y > 0 ? 1.1 : 1 / 1.1, cx); } })
      // Bottom padding keeps the last row clear of the legend; top padding clears the focus bar.
      .child(div().id(`${id}-scroll`).absolute().inset_0().overflow_scroll().p(24).pb(56).when(!!this.focusOf(), (e) => e.pt(56)).when(!!scroll, (e) => e.track_scroll(scroll))
        .child(div().relative().w(L.W * s).h(L.H * s).flex_none()
          .child(image(L.svg).absolute().left(0).top(0).w(L.W * s).h(L.H * s))
          .children(children)))
      .child(h_flex().absolute().right(16).top(12).gap(4).p(3).rounded(7).bg(t.popover).border_1().border_color(t.border)
        .child(this.button(t, `${id}-zout`, "−", (cx) => this.zoomBy(1 / 1.25, cx)))
        .child(div().w(46).text_center().text_size(11.5).text_color(t.muted).child(`${Math.round(s * 100)}%`))
        .child(this.button(t, `${id}-zin`, "+", (cx) => this.zoomBy(1.25, cx)))
        .child(this.button(t, `${id}-zfit`, "Fit", (cx) => { this.zoom = 1; cx.notify(); })))
      .when(!!this.focusOf(), (e) => e.child(this.focusBar(t)));
  }

  // ---- drawing ----

  button(t, id, text, onClick, { solid = false, enabled = true } = {}) {
    return still(h_flex().id(id).h(26).px(10).rounded(6).border_1().flex_none().items_center().text_size(12)
      .border_color(solid && enabled ? t.solid : t.border).bg(solid && enabled ? t.solid : t.background)
      .text_color(!enabled ? t.dim : solid ? t.solid_foreground : t.foreground)
      .when(enabled, (e) => e.cursor_pointer().hover((s) => s.opacity(0.85)).on_click((_e, cx) => { cx.stop_propagation(); onClick(cx); }))
      .child(text));
  }

  section(t, title) { return div().pt(10).pb(4).text_size(10.5).font_semibold().text_color(t.muted).child(title); }
}
