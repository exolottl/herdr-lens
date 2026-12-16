// Asking an agent in this space about the selection; it answers with `lens note`.
// Methods of the Lens view (main.js), mixed in with `mixin()`; `this` is the view.

import { View, div, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { spaces, panes, focused, agents, exec, hc, run, readTextFile, theme, settings, window, props, closeOverlay, checking, pickFolder, appHome, nextCommand, home } from "herdr";
import { LENS, DOT, fail, firstLine, still, hash, KIND_NAME, edgeId, location } from "./util.js";

export class AskMethods {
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
    if (this.level()) return this.levelTarget();
    const a = this.archView ?? this.arch, s = this.sel;
    if (!a || !s) return { id: "system", text: `the whole system of ${a?.name ?? "this repo"}`, evidence: [] };
    if (s.type === "node") {
      const n = a.nodes.find((x) => x.id === s.id);
      return n ? { id: n.id, text: `the ${KIND_NAME[n.kind] ?? n.kind} "${n.label}" (${n.sub})`, evidence: n.evidence } : null;
    }
    const e = a.edges.find((x) => edgeId(x) === s.id);
    return e ? { id: s.id, text: `the ${e.label} connection from ${e.from} to ${e.to}`, evidence: e.evidence } : null;
  }

  sendAsk(cx, question = this.ask.value().trim()) {
    if (this.busy === "Asking…") return;
    // A selection the current layout no longer has: ask about the whole view rather than drop the question.
    const agent = this.chosenAgent(), t = this.target() ?? { id: "system", text: `the whole system of ${this.arch?.name ?? "this repo"}`, evidence: [] };
    const say = (note) => { this.note = note; cx.notify(); };
    if (!question) return say("Type a question first.");
    if (!agent) return say("No agent in this space to ask.");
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
}
