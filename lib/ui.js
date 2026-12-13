// Small shared UI pieces: buttons, section headings, the zoomable canvas.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.

import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";
import { LENS, DOT, fail, firstLine, still, hash, KIND_NAME, edgeId, location } from "./util.js";

export class UiMethods {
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
