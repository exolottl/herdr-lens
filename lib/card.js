// The module card (`lens card`): a module's API, imports, env var names, owners, tests and churn, in the panel.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.
//
// `lens card --fast` runs first and shows at once; the full card (tests and churn, from git log) follows in the
// same background task and overwrites the same file. Neither blocks the graph. Cards are kept per module dir in
// `this.cards` and rebuilt when their commit isn't HEAD.

import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { exec, readTextFile } from "herdr";
import { LENS, fail, firstLine, slug } from "./util.js";

const SHOW = 8;   // rows per section before "N more"

export class CardMethods {
  // Starts loading a module's card unless it is fresh or already loading. Called from event handlers only.
  loadCard(dir, service, cx, force = false) {
    if (!this.root || !dir) return;
    this.cardWant = dir;   // the card on screen; a run for any other dir stops at its next step
    const c = (this.cards[dir] ??= { data: null, busy: "", error: null });
    if (c.busy) return;
    // Mark busy before the first await, so a second selection while this one starts doesn't run the CLI again.
    c.busy = "Checking the module's card…"; c.error = null;
    const root = this.root, path = `${this.gitDir}/lens/modules/${slug(dir)}.card.json`;
    const scope = service ? ["--service", service] : [];
    let head = "";
    const moved = () => this.cardWant !== dir || root !== this.root;
    cx.spawn(async (cx) => {
      try {
        head = (await exec("git", ["rev-parse", "--short", "HEAD"], { cwd: root }).catch(fail)).stdout.trim();
        const read = async () => { const t = await readTextFile(path).catch(() => null); return t ? JSON.parse(t) : null; };
        let data = force ? null : await read();
        if (data && sameCommit(data.commit, head) && !data.fast) { c.data = data; return; }
        if (!data || !sameCommit(data.commit, head)) {
          // Stepping through modules with j/k: skip the ones passed over before running anything.
          if (moved()) return;
          c.busy = "Reading the module's card…"; cx.notify();
          const r = await exec(LENS, ["card", "--repo", root, "--path", dir, ...scope, "--fast"], { timeout: 120000 }).catch(fail);
          if (r.code !== 0) throw new Error(`lens card: ${firstLine(r)}`);
          data = await read();
          if (root !== this.root) return;
          c.data = data; cx.notify();
        } else c.data = data;
        // The full card (tests, git log) is slow: only for the card still on screen. Selecting it again finishes it.
        if (moved()) return;
        c.busy = "Reading tests and git history…"; cx.notify();
        const r = await exec(LENS, ["card", "--repo", root, "--path", dir, ...scope], { timeout: 300000 }).catch(fail);
        if (r.code !== 0) throw new Error(`lens card: ${firstLine(r)}`);
        const full = await read();
        if (root === this.root && full) { c.data = full; c.failedAt = null; }
      } catch (e) { c.error = String(e.message ?? e); c.failedAt = head; }
      finally { c.busy = ""; cx.notify(); }
    });
  }

  // The card's sections, for the panel under a module.
  cardView(t, dir) {
    const c = this.cards[dir], d = c?.data;
    if (!d) return v_flex().pt(10).child(div().text_size(11.5).text_color(c?.error ? t.blocked : t.dim).child(c?.error || c?.busy || "No card yet."));
    const link = (ev) => () => this.openFile(ev, "nvim");
    const row = (id, left, right, onClick, mono = false) => h_flex().id(id).gap(6).py(2).when(!!onClick, (e) => e.cursor_pointer().hover((st) => st.text_color(t.accent)).on_click((_e, cx) => onClick(cx)))
      .child(div().flex_1().min_w(0).truncate().text_size(12).when(mono, (e) => e.text_size(11.5)).child(left))
      .child(div().flex_none().text_size(10.5).text_color(t.dim).child(right));
    const short = (f) => f.split("/").pop();
    const list = (key, title, items, draw, empty) => {
      const open = this.cardOpen.has(`${dir}:${key}`), shown = open ? items : items.slice(0, SHOW);
      return v_flex()
        .child(this.section(t, `${title} (${items.length})`))
        .when(!items.length, (e) => e.child(div().text_size(11.5).text_color(t.dim).child(empty)))
        .children(shown.map((x, i) => draw(x, i)))
        .when(items.length > SHOW, (e) => e.child(div().id(`more-${key}`).py(2).text_size(11).text_color(t.accent).cursor_pointer()
          .on_click((_e, cx) => { const k = `${dir}:${key}`; if (open) this.cardOpen.delete(k); else this.cardOpen.add(k); cx.notify(); })
          .child(open ? "show less" : `${items.length - SHOW} more`)));
    };
    const pending = (title, text) => v_flex().child(this.section(t, title)).child(div().text_size(11.5).text_color(t.dim).child(c.busy ? text : "Not read yet."));
    const ch = d.churn;
    return v_flex()
      .child(h_flex().pt(12).gap(6).items_center().border_t(1).border_color(t.border).mt(10)
        .child(div().text_size(12.5).font_semibold().child("Card"))
        .child(div().flex_1().text_size(10.5).text_color(t.dim).child(`built at ${d.commit}${c.busy ? ` · ${c.busy.toLowerCase()}` : ""}`))
        .child(this.button(t, `card-refresh-${dir}`, "Refresh", (cx) => this.loadCard(dir, d.service, cx, true), { enabled: !c.busy })))
      .when(!!c.error, (e) => e.child(div().text_size(11).text_color(t.blocked).child(c.error)))
      .child(list("api", "API", d.api, (x, i) => row(`api-${i}`, x.name, `${x.kind === "route" ? "route · " : ""}${short(x.file)}:${x.line}`, link(x)), "Nothing exported."))
      .child(list("internal", "USES MODULES", d.imports.internal, (x, i) => row(`imi-${i}`, x.module, `${x.count}×`, null), "None."))
      .child(list("packages", "PACKAGES", d.imports.packages, (x, i) => row(`imp-${i}`, x.name, `${x.count}×`, null), "None."))
      .child(list("env", "ENV VARS", d.env, (x, i) => row(`env-${i}`, x.name, `${short(x.file)}:${x.line}`, link(x), true), "None read in code."))
      .child(list("owners", "OWNERS", d.owners, (x, i) => row(`own-${i}`, `${x.pattern}  ${x.owners.length ? x.owners.join(" ") : "(un-owned)"}`, `${short(x.file)}:${x.line}`, link(x)),
        "No CODEOWNERS rule matches."))
      .child(d.tests ? list("tests", "TESTS", d.tests, (x, i) => row(`test-${i}`, x.file, "", link({ file: x.file, line: 1 })), "No test file imports it.")
        : pending("TESTS", "Finding the tests that import it…"))
      .child(ch ? v_flex().child(this.section(t, `CHURN (${ch.days} days)`))
        .child(div().text_size(12).child(`${ch.commits} commit${ch.commits === 1 ? "" : "s"} · +${ch.add} −${ch.del}`))
        .children(ch.authors.map((a, i) => row(`auth-${i}`, a.name, `${a.commits}`, null)))
        : pending("CHURN", "Reading git history…"));
  }
}

function sameCommit(a, b) { return !!a && !!b && (a.startsWith(b) || b.startsWith(a)); }
