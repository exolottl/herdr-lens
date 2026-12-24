// The TABLES section of the Map panel: which tables a database holds, and which service reads or writes each.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.

import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";

const MAX_USAGES = 30;

export class TableMethods {
  // Tables of a store, of a service, or of a service in a store (an edge). Click one for its model and usages.
  tableList(t, { store, service }) {
    const rows = (this.arch?.tables ?? []).filter((x) => !store || x.store === store)
      .map((x) => ({ ...x, usages: x.usages.filter((u) => !service || u.service === service) }))
      .filter((x) => !service || x.usages.length);
    if (!rows.length) return [];
    const label = (id) => this.arch.nodes.find((n) => n.id === id)?.label ?? id;
    const ops = (us) => ["read", "write"].filter((op) => us.some((u) => u.op === op)).map((op) => op[0].toUpperCase()).join("/");
    return [this.section(t, `TABLES (${rows.length})`), ...rows.map((x) => {
      const open = this.openTable === x.name, services = [...new Set(x.usages.map((u) => u.service))];
      const who = service ? ops(x.usages) : services.map((s) => `${label(s)} ${ops(x.usages.filter((u) => u.service === s))}`).join(" · ");
      return v_flex().id(`table-${x.name}`)
        .child(h_flex().id("row").gap(6).py(2).items_center().cursor_pointer().hover((st) => st.text_color(t.accent))
          .on_click((_e, cx) => { this.openTable = open ? null : x.name; cx.notify(); })
          .child(div().w(10).text_size(10).text_color(t.dim).child(open ? "▾" : "▸"))
          .child(div().text_size(12).child(x.name))
          .when(x.shared, (e) => e.child(div().px(4).rounded(3).bg(t.ansi3 + "33").text_size(10).text_color(t.ansi3)
            .child(x.confidence === "low" ? "shared?" : "shared")))
          .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(t.dim).child(who || "not used")))
        .when(open, (e) => e.child(v_flex().pl(16).pb(6).gap(4)
          .when(x.models.length > 0, (m) => m.child(div().text_size(10.5).text_color(t.dim).child("Model")).child(this.evidenceList(t, x.models)))
          .children(services.map((s) => {
            const us = x.usages.filter((u) => u.service === s);
            return v_flex().id(`use-${s}`).gap(4)
              .child(div().text_size(10.5).text_color(t.dim).child(`${label(s)} · ${us.length} use${us.length > 1 ? "s" : ""}`))
              .child(this.evidenceList(t, us.slice(0, MAX_USAGES).map((u) => ({ ...u, text: `${u.op}: ${u.text}` }))))
              .when(us.length > MAX_USAGES, (m) => m.child(div().text_size(10.5).text_color(t.dim).child(`${us.length - MAX_USAGES} more not shown`)));
          }))));
    })];
  }
}
