/* Record explorer of the project site (docs/explore.md) and embeddable episode players.

   The explorer fills #ex (the question x configuration matrix and the record panel), #ex-compare (two
   configurations or two models, question by question) and #ex-flow (how the agents act). An element
     <div class="episode-player" data-model="qwen3.5:27b" data-config="A2" data-question="cq_gq12_2"></div>
   on any page becomes the interactive timeline of that one episode; it loads only that episode file.

   The data are docs/assets/data/explore/*.json, written by scripts/build_site_explorer.py. They are fetched
   relative to the site root that Material's <script id="__config"> names (base), so the script works at any page
   depth and with or without directory URLs. Text from the records is inserted as text (textContent), never as
   markup. On a page without these elements the script does nothing. */
(function () {
  "use strict";

  // ── site root and data files ──────────────────────────────────────────────────────────────────
  function siteRoot() {
    const node = document.getElementById("__config");
    try {
      const base = node ? JSON.parse(node.textContent).base : ".";
      return new URL(String(base || ".").replace(/\/?$/, "/"), location.href);
    } catch (e) {
      return new URL("./", location.href);
    }
  }
  const SITE = siteRoot();                       // resolved once, against the page the site was opened on
  const DATA = new URL("assets/data/explore/", SITE);
  const files = new Map();
  function load(path) {
    let p = files.get(path);
    if (!p) {
      p = fetch(new URL(path, DATA)).then((r) => {
        if (!r.ok) throw new Error("HTTP " + r.status + " for " + path);
        return r.json();
      });
      p.catch(() => files.delete(path));
      files.set(path, p);
    }
    return p;
  }
  const slug = (m) => String(m).replace(/:/g, "_");
  function explorerUrl(params) {
    const u = new URL(/\.html?$/i.test(location.pathname) ? "explore.html" : "explore/", SITE);
    if (params) u.hash = new URLSearchParams(params).toString();
    return u.href;
  }

  // ── the study's terms ─────────────────────────────────────────────────────────────────────────
  const ACTS = ["SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN", "FINAL"];
  const NONE = "none";
  const WHAT = {
    SEARCH: "finds classes, properties and entities whose label matches, with their types and instance counts",
    CLASS: "profiles a class on a sample of up to 300 of its instances: the 25 most used predicates, the type of node each reaches, literals one hop further, and incoming links",
    PATHS: "shows how instances of two classes, or a class and an entity, actually connect",
    DESCRIBE: "lists the triples around one entity, up to 60 outgoing and 60 incoming",
    RUN: "runs a draft and reports rows, distinct counts, empty columns and duplicates",
    FINAL: "ends the episode with the answer query",
    none: "the program found no action it could read in the reply; within the ten action replies it asked again"
  };
  const GATES = {
    unrun: "a final query that was never run",
    ground: "a final query given before any term was grounded",
    empty: "a final query that returned nothing"
  };
  // what A2's checks sent back: a FINAL, or (the grounding check stops it too) a RUN before any term was grounded
  const gateText = (r) => (r.a === "RUN" && r.gate === "ground" ? "a RUN given before any term was grounded" : GATES[r.gate]);
  const sentBack = (gp, gpr) => [gp - (gpr || 0) ? plural(gp - (gpr || 0), "final query", "final queries") : "",
    gpr ? plural(gpr, "RUN") + " given before any term was grounded" : ""].filter(Boolean).join(" and ");
  // an episode without a FINAL the program accepted: after the tenth action the program asked once for FINAL; it
  // took the query of that reply as the answer without running it, or, if that reply held none, the last query
  // that returned rows, or else the last query run (app/agent.py). The clause has no subject.
  function forcedText(e) {
    const s = e.acts && e.acts.FINAL ? "ended without a FINAL the program accepted" : "ended without writing FINAL";
    if (e.fin < 0) return s;
    if (e.ffl) {
      return s + "; the program took the query of reply " + e.n + " as the answer without running it" +
        (e.fr ? " (the same query ran in reply " + (e.fr.at + 1) + ")" : ", and no reply of the episode ran that query");
    }
    return s + "; the answer is the query of reply " + ((e.fr ? e.fr.at : e.fin) + 1) + ", the last query " +
      (e.fr && e.fr.rows > 0 ? "that returned rows" : "run");
  }
  const afterLimitAnswer = (r) => r.lim && r.q && r.a !== "FINAL";    // its query is the answer, not run
  const AGENT = { A1: "LLM-guided agent (A1)", A2: "skill-guided agent (A2)" };
  const OUT_ICON = ["✓", "◐", "○", "×"];
  const OUT_SHORT = ["correct", "partial", "ran, wrong or no rows", "failed"];
  const OUTCOMES = ["correct (F1 = 100)", "partial", "ran, wrong or no rows", "failed (syntax or execution error)"];
  const LATER_NOTE = "Claude Fable 5.2 was run on 1 December 2026, after the paper, on the same questions and " +
    "configurations; its records enter no number of the paper.";
  const SEARCH_NOTE = "Its agents ran with a later fix of the SEARCH action, so its episodes are not strictly " +
    "comparable with the paper's.";
  const actName = (a) => (a === NONE ? "no action" : a);

  // ── DOM and formatting helpers ────────────────────────────────────────────────────────────────
  function h(tag, attrs, kids) {
    const e = document.createElement(tag);
    if (attrs) {
      for (const k of Object.keys(attrs)) {
        const v = attrs[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === "class") e.className = v;
        else if (k === "text") e.textContent = v;
        else e.setAttribute(k, v === true ? "" : String(v));
      }
    }
    return add(e, kids);
  }
  function add(e, kids) {
    if (kids === null || kids === undefined || kids === false) return e;
    if (Array.isArray(kids)) {
      kids.forEach((k) => add(e, k));
      return e;
    }
    e.appendChild(typeof kids === "object" ? kids : document.createTextNode(String(kids)));
    return e;
  }
  let uidN = 0;
  const uid = (p) => p + "-" + (++uidN);
  const NF = new Intl.NumberFormat("en-GB");
  function fix(x, d) {                            // as Python formats ".{d}f": ties go to the even digit
    if (x === null || x === undefined || isNaN(x)) return "–";
    const k = Math.pow(10, d);
    const y = x * k;
    const fl = Math.floor(y);
    const r = y - fl === 0.5 ? (fl % 2 === 0 ? fl : fl + 1) : Math.round(y);
    return (r / k).toFixed(d);
  }
  const f1 = (x) => fix(x, 1);
  const signed = (x) => (x >= 0 ? "+" : "−") + fix(Math.abs(x), 1);
  const secs = (x) => (x === null || x === undefined ? "–" : x >= 10 ? fix(x, 0) : fix(x, 1));
  const int = (x) => NF.format(Math.round(x || 0));
  const pct = (n, d) => (d ? Math.round((100 * n) / d) + "%" : "–");
  const cents = (usd) => fix(usd * 100, 1) + " US cents";
  const plural = (n, one, many) => int(n) + " " + (n === 1 ? one : many || one + "s");
  const pval = (p) => (p < 0.001 ? "< 0.001" : "= " + fix(p, 3));
  const clip = (s, n) => (s.length > n ? s.slice(0, n).replace(/\s+\S*$/, "") + " …" : s);
  const avg = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
  const fold = (s) => String(s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  // ── colour: the value-F1 ramp of the site's figures, and text on it ─────────────────────────
  function theme() {
    return document.body && document.body.getAttribute("data-md-color-scheme") === "slate" ? "dark" : "light";
  }
  function rgb(hex) {
    const v = parseInt(hex.slice(1), 16);
    return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
  }
  function mix(ramp, t) {
    const p = Math.max(0, Math.min(1, t)) * (ramp.length - 1);
    const i = Math.min(ramp.length - 2, Math.floor(p));
    const f = p - i;
    const a = rgb(ramp[i]);
    const b = rgb(ramp[i + 1]);
    return a.map((x, k) => Math.round(x + (b[k] - x) * f));
  }
  function lum(c) {
    const l = c.map((v) => {
      v /= 255;
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2];
  }
  const ratio = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
  const INKS = { light: [rgb("#191919"), rgb("#ffffff")], dark: [rgb("#efefef"), rgb("#191919")] };
  function inkOn(c) {
    const [a, b] = INKS[theme()];
    return ratio(a, c) >= ratio(b, c) ? a : b;
  }
  const css = (c) => "rgb(" + c.join(",") + ")";
  const repaints = [];
  function watchTheme() {
    if (!document.body || watchTheme.done) return;
    watchTheme.done = true;
    new MutationObserver(() => repaints.forEach((f) => f())).observe(document.body,
      { attributes: true, attributeFilter: ["data-md-color-scheme"] });
  }

  // ── tooltip: one per host (the page, or the record panel, which may sit in the top layer) ───────
  const tips = [];
  class Tip {
    constructor(host) {
      this.el = h("div", { class: "ex-tip", role: "tooltip", id: uid("ex-tip") });
      this.el.hidden = true;
      this.target = null;
      host.appendChild(this.el);
      tips.push(this);
    }
    show(target, fill) {
      if (this.target && this.target !== target) this.target.removeAttribute("aria-describedby");
      this.el.textContent = "";
      fill(this.el);
      this.el.hidden = false;
      this.target = target;
      target.setAttribute("aria-describedby", this.el.id);
      this.place(target);
    }
    refresh(fill) {
      if (this.target) this.show(this.target, fill);
    }
    hide() {
      if (this.target) this.target.removeAttribute("aria-describedby");
      this.target = null;
      this.el.hidden = true;
    }
    place(target) {
      const r = target.getBoundingClientRect();
      const t = this.el;
      t.style.left = "0px";
      t.style.top = "0px";
      const w = t.offsetWidth;
      const ht = t.offsetHeight;
      const vw = document.documentElement.clientWidth;
      const vh = window.innerHeight;
      let x = r.left + r.width / 2 - w / 2;
      x = Math.max(8, Math.min(vw - w - 8, x));
      let y = r.bottom + 8;
      if (y + ht > vh - 8) y = r.top - ht - 8;
      if (y < 8) y = Math.max(8, Math.min(vh - ht - 8, r.bottom + 8));
      t.style.left = Math.round(x) + "px";
      t.style.top = Math.round(y) + "px";
    }
  }
  window.addEventListener("scroll", () => tips.forEach((t) => t.hide()), { passive: true });
  window.addEventListener("resize", () => tips.forEach((t) => t.hide()));
  function hover(box, selector, tip, fill) {
    let cur = null;
    const enter = (t) => {
      if (t === cur && tip.target === t) return;     // a scroll may have hidden the tip in between
      cur = t;
      tip.show(t, (el) => fill(t, el));
    };
    const leave = () => {
      cur = null;
      tip.hide();
    };
    box.addEventListener("mouseover", (e) => {
      const t = e.target.closest(selector);
      if (t && box.contains(t)) enter(t);
    });
    box.addEventListener("mouseout", (e) => {
      const t = e.target.closest(selector);
      if (t && !(e.relatedTarget && t.contains(e.relatedTarget))) leave();
    });
    box.addEventListener("focusin", (e) => {
      const t = e.target.closest(selector);
      if (t && box.contains(t)) enter(t);
    });
    box.addEventListener("focusout", (e) => {
      if (e.target.closest(selector)) leave();
    });
    box.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && cur) leave();
    });
  }
  function tipLine(box, cls, kids) {
    return add(box, h("div", { class: cls || null }, kids));
  }
  function tipValues(box, pairs) {
    tipLine(box, "ex-tip-v", pairs.map(([k, v]) => h("span", null, [h("b", { text: v }), " " + k])));
  }

  // ── SPARQL as text, with keywords, variables, prefixed names, IRIs and strings marked ──────────
  const TOK = /(<[^<>\s]*>)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(#[^\n]*)|([?$][A-Za-z_]\w*)|([A-Za-z][\w-]*:(?:\w(?:[\w.-]*[\w-])?)?)|\b(SELECT|DISTINCT|REDUCED|ASK|CONSTRUCT|DESCRIBE|WHERE|FROM|NAMED|OPTIONAL|FILTER|UNION|MINUS|GRAPH|SERVICE|BIND|VALUES|LIMIT|OFFSET|ORDER|GROUP|BY|HAVING|PREFIX|BASE|AS|NOT|EXISTS|IN|COUNT|SUM|AVG|MIN|MAX|SAMPLE|GROUP_CONCAT|SEPARATOR|CONTAINS|STRSTARTS|STRENDS|LCASE|UCASE|STR|LANG|LANGMATCHES|REGEX|IF|COALESCE|BOUND|DATATYPE|ASC|DESC)\b/gi;
  const TOK_CLASS = [null, "ex-iri", "ex-str", "ex-cmt", "ex-var", "ex-pfx", "ex-kw"];
  function code(q) {
    const c = h("code");
    const s = String(q || "");
    let last = 0;
    let m;
    TOK.lastIndex = 0;
    while ((m = TOK.exec(s))) {
      if (m.index > last) c.appendChild(document.createTextNode(s.slice(last, m.index)));
      let k = 1;
      while (k < m.length && m[k] === undefined) k++;
      c.appendChild(h("span", { class: TOK_CLASS[k], text: m[0] }));
      last = TOK.lastIndex;
    }
    if (last < s.length) c.appendChild(document.createTextNode(s.slice(last)));
    return h("pre", { class: "ex-code" }, c);
  }
  function flash(b, text) {
    const t = b.textContent;
    b.textContent = text;
    setTimeout(() => (b.textContent = t), 1500);
  }
  function copyButton(get, what) {
    const b = h("button", { type: "button", class: "ex-btn ex-btn--small", text: "Copy", "aria-label": "Copy " + what });
    b.addEventListener("click", () => {
      const text = get();
      const fallback = () => {
        const ta = h("textarea", { class: "ex-vh", "aria-hidden": "true" });
        ta.value = text;
        b.parentNode.appendChild(ta);
        ta.select();
        let ok = false;
        try {
          ok = document.execCommand("copy");
        } catch (e) { /* no clipboard */ }
        ta.remove();
        flash(b, ok ? "Copied" : "Copy failed");
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(() => flash(b, "Copied"), fallback);
      } else fallback();
    });
    return b;
  }
  function outcomeTag(o) {
    return h("span", { class: "ex-out", "data-o": o }, [
      h("span", { class: "ex-out-i", "aria-hidden": "true", text: OUT_ICON[o] }), OUTCOMES[o]]);
  }
  function actKey(a) {
    return h("span", { class: "ex-key", "data-a": a, "aria-hidden": "true" });
  }
  function actionLegend(long) {
    const ul = h("ul", { class: "ex-alegend" + (long ? " is-long" : ""), "aria-label": "Colours of the actions" });
    ACTS.concat([NONE]).forEach((a) => add(ul, h("li", { class: "ex-alegend-i", "data-a": a }, [
      actKey(a), h("span", { class: "ex-alegend-a", text: actName(a) }),
      long ? h("span", { class: "ex-alegend-w", text: " " + WHAT[a] }) : null])));
    return ul;
  }
  function legendTips(ul, tip) {
    hover(ul, ".ex-alegend-i", tip, (li, box) => {
      const a = li.getAttribute("data-a");
      tipLine(box, "ex-tip-a", [actKey(a), h("b", { text: actName(a) })]);
      tipLine(box, null, WHAT[a]);
    });
  }
  const smooth = () => (window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

  // ── one episode: summary, timeline of replies, the replies with their observations ────────────
  function nodeSub(r, i, ep) {
    if (i === ep.fin) return afterLimitAnswer(r) ? "final query, not run" : "final query";
    if (r.gate) return "sent back";
    if (r.err) return "error";
    if (r.rows !== undefined) return plural(r.rows, "row");
    if (r.a === NONE) return "unreadable";
    if ((r.a === "RUN" || r.a === "FINAL") && !r.q) return "no query";
    if (r.lim) return "after the limit";
    return "";
  }
  function runFacts(r) {
    const out = [];
    if (r.rows !== undefined) out.push(plural(r.rows, "row") + " × " + plural(r.cols, "column") + " in " + fix(r.qs, 1) + " s");
    if (r.err) out.push("endpoint error");
    if (r.warn) out.push("with a warning");
    return out.join(", ");
  }
  function actsText(acts, n) {
    const parts = ACTS.filter((a) => acts && acts[a]).map((a) => (a === "FINAL" && acts[a] === 1 ? "FINAL" : a + " " + acts[a]));
    if (acts && acts[NONE]) parts.push("no action " + acts[NONE]);
    return plural(n, "reply", "replies") + ": " + parts.join(" · ");
  }
  function episodeView(ep, opt) {
    const tip = opt.tip;
    const idp = uid(opt.idp || "ex-ep");
    const replies = ep.replies || [];
    const wrap = h("div", { class: "ex-ep" });
    const flags = [];
    if (ep.lim) flags.push("it reached the limit of ten action replies");
    if (ep.ff) flags.push("it " + forcedText(ep));
    if (ep.gp) flags.push("the program sent back " + sentBack(ep.gp, ep.gpr));
    flags.push(secs(ep.s) + " s and " + int(ep.ti + ep.to) + " tokens for the whole episode (the records keep no figures per reply)");
    add(wrap, h("p", { class: "ex-ep-sum" }, [actsText(ep.acts, ep.n), "; " + flags.join("; ") + "."]));
    const legend = add(wrap, actionLegend(false)).lastChild;
    if (tip) legendTips(legend, tip);
    const tl = h("ol", { class: "ex-tl", "aria-label": "Replies of the episode, in order" });
    const list = h("ol", { class: "ex-replies" });
    replies.forEach((r, i) => {
      const sub = nodeSub(r, i, ep);
      const cls = ["ex-node", i === ep.fin ? "is-answer" : "", r.a === NONE ? "is-none" : "", r.err ? "is-err" : "",
                   r.lim ? "is-lim" : "", r.gate ? "is-sent" : ""].filter(Boolean).join(" ");
      add(tl, h("li", { class: "ex-tl-i" }, h("button", {
        type: "button", class: cls, "data-a": r.a, "data-i": i, "aria-controls": idp + "-" + i,
        "aria-label": "Reply " + (i + 1) + ", " + actName(r.a) + (sub ? ", " + sub : "")
      }, [h("span", { class: "ex-node-n", text: String(i + 1) }), h("span", { class: "ex-node-a", text: r.a === NONE ? "none" : r.a }),
          h("span", { class: "ex-node-s", text: sub || " " })])));
      add(list, replyItem(r, i, ep, idp + "-" + i, opt.stored || 400));
    });
    add(wrap, tl);
    add(wrap, list);
    function select(i) {
      tl.querySelectorAll(".ex-node").forEach((b) => b.removeAttribute("aria-current"));
      list.querySelectorAll(".ex-reply.is-current").forEach((li) => li.classList.remove("is-current"));
      const b = tl.querySelector('.ex-node[data-i="' + i + '"]');
      const li = list.children[i];
      if (!b || !li) return;
      b.setAttribute("aria-current", "step");
      li.classList.add("is-current");
      li.querySelectorAll("details.ex-obs, details.ex-rep").forEach((d) => (d.open = true));
      li.scrollIntoView({ block: "nearest", behavior: smooth() });
    }
    tl.addEventListener("click", (e) => {
      const b = e.target.closest(".ex-node");
      if (b) select(+b.dataset.i);
    });
    if (tip) {
      hover(tl, ".ex-node", tip, (b, box) => {
        const i = +b.dataset.i;
        const r = replies[i];
        tipLine(box, "ex-tip-k", "Reply " + (i + 1) + (r.lim ? ", after the tenth action" : ""));
        // after the limit the program carries out no action: it takes the reply's query, if any, as the answer
        tipLine(box, "ex-tip-a", [actKey(r.a), h("b", { text: actName(r.a) }),
          r.lim && r.a !== "FINAL" && r.a !== NONE ? " not carried out after the limit" : " " + WHAT[r.a]]);
        if (r.arg) tipLine(box, "ex-tip-mono", clip(r.arg, 160));
        else if (r.q) tipLine(box, "ex-tip-mono", clip(r.q.replace(/^\s*PREFIX[^\n]*\n/gim, "").replace(/\s+/g, " ").trim(), 160));
        const facts = runFacts(r);
        if (facts) tipLine(box, null, facts);
        if (r.gate) tipLine(box, null, "Sent back by the program: " + gateText(r) + ".");
        if (i === ep.fin) {
          tipLine(box, "ex-tip-strong", afterLimitAnswer(r) ? "This reply holds the final query: the program took it as " +
            "the answer without running it." : "This reply holds the final query.");
        }
        if (r.obs) tipLine(box, "ex-tip-obs", clip(r.obs, 220));
        else if (r.rep) tipLine(box, "ex-tip-obs", "Reply: " + clip(r.rep, 200));
        tipLine(box, "ex-tip-hint", "Click to read the whole reply");
      });
    }
    return wrap;
  }
  function replyItem(r, i, ep, id, stored) {
    const li = h("li", { class: "ex-reply" + (i === ep.fin ? " is-answer" : ""), "data-a": r.a, id: id });
    const facts = runFacts(r);
    add(li, h("div", { class: "ex-reply-h" }, [
      h("span", { class: "ex-reply-n", text: "Reply " + (i + 1) }),
      h("span", { class: "ex-act", "data-a": r.a }, [actKey(r.a), actName(r.a)]),
      facts ? h("span", { class: "ex-reply-f", text: facts }) : null,
      i === ep.fin ? h("span", { class: "ex-tag", text: "final query" }) : null,
      r.lim ? h("span", { class: "ex-tag ex-tag--muted", text: "after the tenth action: asked for the final query" }) : null]));
    if (r.arg) add(li, h("p", { class: "ex-arg" }, [h("span", { class: "ex-vh", text: "Argument: " }), r.arg]));
    if (r.q) {
      const lines = r.q.split("\n").length;
      const d = h("details", { class: "ex-d ex-q" }, [h("summary", { text: "Query, " + plural(lines, "line") }), code(r.q)]);
      if (i === ep.fin) d.open = true;
      add(li, d);
    }
    if (afterLimitAnswer(r)) add(li, h("p", { class: "ex-limq", text: "Not run: the program took this query as the answer." }));
    if (r.gate) add(li, h("p", { class: "ex-gate", text: "Sent back by the program: " + gateText(r) + "." }));
    if (r.notes) add(li, h("ul", { class: "ex-notes" }, r.notes.map((n) => h("li", { class: "ex-notes-i", text: n }))));
    if (r.obs) {
      const long = r.obs.length >= stored;
      add(li, h("details", { class: "ex-d ex-obs" }, [
        h("summary", { text: "Observation" + (long ? " (its first " + stored + " characters, as kept)" : "") }),
        h("pre", { class: "ex-pre", text: r.obs })]));
    }
    if (r.rep) {
      add(li, h("details", { class: "ex-d ex-rep" }, [
        h("summary", { text: r.a === NONE ? "The model's reply, in which no action was found" : "The model's reply" }),
        h("pre", { class: "ex-pre", text: r.rep })]));
    }
    return li;
  }

  // ── embedded players: <div class="episode-player" data-model data-config data-question> ───────
  let pageTip = null;
  const getPageTip = () => pageTip || (pageTip = new Tip(document.body));
  function initPlayers() {
    document.querySelectorAll(".episode-player:not([data-ready])").forEach((el) => {
      el.setAttribute("data-ready", "1");
      const m = el.getAttribute("data-model") || "";
      const c = (el.getAttribute("data-config") || "").toUpperCase();
      const q = el.getAttribute("data-question") || "";
      el.textContent = "";
      if (!m || !AGENT[c] || !q) {
        add(el, h("p", { class: "ex-muted", text: "An episode player needs data-model, data-config (A1 or A2) and data-question." }));
        return;
      }
      add(el, h("p", { class: "ex-muted", text: "Loading the episode …" }));
      load("episodes/" + slug(m) + "." + c + ".json").then((E) => {
        const ep = E.episodes && E.episodes[q];
        if (!ep) throw new Error("no episode " + q + " of " + m + " in " + c);
        el.textContent = "";
        add(el, h("p", { class: "ex-pl-k" }, [h("b", { text: E.name }), " · " + (AGENT[c] || c) + " · " + q + " · " + ep.cls]));
        add(el, h("p", { class: "ex-pl-q", text: ep.qt }));
        add(el, h("p", { class: "ex-pl-s" }, [outcomeTag(ep.o), " · value F1 " + f1(ep.v) + " · row F1 " + f1(ep.r)]));
        if (E.later) add(el, h("p", { class: "ex-note", text: LATER_NOTE + " " + SEARCH_NOTE }));
        add(el, episodeView(ep, { tip: getPageTip(), idp: "ex-pl", stored: E.stored_observation }));
        add(el, h("p", { class: "ex-pl-link" }, h("a", { href: explorerUrl({ m: m, q: q, c: c }), text: "Open this record in the explorer" })));
      }).catch((e) => {
        el.textContent = "";
        add(el, h("p", { class: "ex-muted", text: "The episode could not be loaded (" + e.message + ")." }));
      });
    });
  }

  // ── the explorer ──────────────────────────────────────────────────────────────────────────────
  function explorer(root, idx) {
    const CF = idx.configs.map((c) => c.id);
    const NC = CF.length;
    const qs = idx.questions;
    const NQ = qs.length;
    const byId = new Map(idx.models.map((m) => [m.id, m]));
    const OPEN = idx.open;
    const label = (c) => idx.configs[CF.indexOf(c)].label;
    const cfgName = (c) => (AGENT[c] ? AGENT[c] : c + " · " + label(c));
    const viewName = (v) => (v === "open" ? "mean of the seven open models" : byId.get(v).name);
    const S = { view: "open", find: "", cls: "", sort: "bench" };
    const recs = new Map();
    const tip = new Tip(document.body);

    // ── cells: one model's record, or the mean over the open models ──
    function single(m, qi, ci) {
      const g = idx.grid[m];
      const k = qi * NC + ci;
      const o = g.o.charAt(k);
      return o === "-" || o === "" ? null : { v: g.v[k], r: g.r[k], o: +o };
    }
    const meanGrid = qs.map((q, qi) => CF.map((c, ci) => {
      let sv = 0;
      let sr = 0;
      let n = 0;
      const cnt = [0, 0, 0, 0];
      OPEN.forEach((m) => {
        const d = single(m, qi, ci);
        if (d) {
          sv += d.v;
          sr += d.r;
          n++;
          cnt[d.o]++;
        }
      });
      return n ? { v: sv / n, r: sr / n, n: n, cnt: cnt } : null;
    }));
    const cellOf = (v, qi, ci) => (v === "open" ? meanGrid[qi][ci] : single(v, qi, ci));
    function records(m) {
      return load("records/" + byId.get(m).slug + ".json").then((d) => {
        recs.set(m, d);
        return d;
      });
    }
    const recOf = (m, qi, ci) => {
      const d = recs.get(m);
      return d && d.records[qs[qi].id] ? d.records[qs[qi].id][CF[ci]] || null : null;
    };

    // ── toolbar ──
    root.textContent = "";
    function field(text, control, cls) {
      return h("div", { class: "ex-field" + (cls ? " " + cls : "") }, [h("label", { for: control.id, text: text }), control]);
    }
    const selModel = h("select", { id: "ex-model" });
    add(selModel, h("option", { value: "open", text: "Mean of the seven open models" }));
    [["open", "Open-weight models"], ["api", "Reference model"], ["later", "Added after the paper"]].forEach(([g, lab]) => {
      const ms = idx.models.filter((m) => m.group === g);
      if (ms.length) add(selModel, h("optgroup", { label: lab }, ms.map((m) =>
        h("option", { value: m.id, text: m.name + (g === "later" ? " (added after the paper)" : "") }))));
    });
    const inFind = h("input", { id: "ex-find", type: "search", placeholder: "words or id, e.g. email or gq06", autocomplete: "off", spellcheck: "false" });
    const selClass = h("select", { id: "ex-class" }, [h("option", { value: "", text: "all classes" })].concat(
      idx.classes.map((g) => h("option", { value: g, text: g }))));
    const selSort = h("select", { id: "ex-sort" }, [
      h("option", { value: "bench", text: "benchmark order" }),
      h("option", { value: "hard", text: "hardest first" }),
      h("option", { value: "easy", text: "easiest first" })]);
    add(root, h("div", { class: "ex-toolbar", role: "group", "aria-label": "What the matrix shows" }, [
      field("Model", selModel, "ex-field--model"), field("Find a question", inFind, "ex-field--find"),
      field("Complexity class", selClass), field("Order within a class", selSort)]));
    const status = h("p", { class: "ex-status", role: "status", "aria-live": "polite" });
    const note = h("p", { class: "ex-note" });
    note.hidden = true;
    add(root, [status, note]);

    // ── legend ──
    const legendId = uid("ex-legend");
    const legend = h("div", { class: "ex-legend", id: legendId });
    add(root, legend);
    function drawLegend() {
      legend.textContent = "";
      const ramp = idx.ramp[theme()];
      const grad = "linear-gradient(to right, " + ramp.join(", ") + ")";
      add(legend, h("span", { class: "ex-lg-i" }, [
        h("span", { class: "ex-lg-scale", "aria-hidden": "true" }, [h("span", { class: "ex-lg-ramp", style: "background-image:" + grad }),
          h("span", { class: "ex-lg-ticks" }, [h("span", { text: "0" }), h("span", { text: "50" }), h("span", { text: "100" })])]),
        S.view === "open" ? "mean value F1 of the seven open models" : "value F1"]));
      const sw = (t, cls, kid) => h("span", { class: "ex-lg-sw" + (cls ? " " + cls : ""), "aria-hidden": "true",
        style: "background-color:" + css(mix(ramp, t)) + ";color:" + css(inkOn(mix(ramp, t))) }, kid);
      if (S.view === "open") {
        add(legend, h("span", { class: "ex-lg-i" }, [sw(0.3, null, h("span", { class: "ex-fb", style: "width:calc((100% - 6px) * 3 / 7)" })),
          "a line along the foot: the share of the seven models whose query failed (here three)"]));
      } else {
        add(legend, h("span", { class: "ex-lg-i" }, [sw(0.67, null, h("span", { class: "ex-v", text: "67" })), "partial answer, its value F1"]));
        add(legend, h("span", { class: "ex-lg-i" }, [sw(0, "is-fail", h("span", { class: "ex-x", text: "×" })),
          "failed: syntax or execution error (value F1 0)"]));
      }
    }

    // ── matrix ──
    const table = h("table", { class: "ex-matrix", role: "grid", "aria-describedby": legendId });
    add(table, h("colgroup", null, [h("col", { class: "ex-col-q" })].concat(CF.map(() => h("col", { class: "ex-col-c" })))));
    const hr = h("tr", { class: "ex-hrow" });
    add(hr, h("th", { scope: "col", class: "ex-qh" }, [h("span", { class: "ex-qh-t", text: "Question" }),
      h("span", { class: "ex-qh-m", text: "mean value F1" })]));
    const headCells = CF.map((c, ci) => {
      const th = h("th", { scope: "col", class: "ex-ch " + (c[0] === "S" ? "is-single" : "is-agent"), "data-ci": ci,
        abbr: cfgName(c) }, [h("span", { class: "ex-cid", text: c }), h("span", { class: "ex-cm", text: "" })]);
      add(hr, th);
      return th;
    });
    add(table, h("thead", null, hr));
    const tbody = h("tbody");
    add(table, tbody);
    const groups = idx.classes.map((g) => {
      const members = [];
      qs.forEach((q, qi) => q.cls === g && members.push(qi));
      const tr = h("tr", { class: "ex-grow" });
      add(tr, h("th", { scope: "row", class: "ex-gh" }, [h("span", { class: "ex-gname", text: g }),
        h("span", { class: "ex-gcount", text: plural(members.length, "question") })]));
      const tds = CF.map((c, ci) => add(tr, h("td", { class: "ex-gm", "data-ci": ci, "data-g": g })) && tr.lastChild);
      return { g: g, members: members, tr: tr, tds: tds };
    });
    const rowEl = [];
    const cellEl = [];
    qs.forEach((q, qi) => {
      const tr = h("tr", { class: "ex-row", "data-qi": qi });
      add(tr, h("th", { scope: "row", class: "ex-q", "data-qi": qi }, [
        h("span", { class: "ex-qid", text: q.id.replace(/^cq_/, "") }), h("span", { class: "ex-qt", text: q.q })]));
      cellEl[qi] = CF.map((c, ci) => {
        const td = h("td", { class: "ex-c", role: "gridcell", tabindex: "-1", "data-qi": qi, "data-ci": ci });
        add(tr, td);
        return td;
      });
      rowEl[qi] = tr;
    });
    const wrapM = h("div", { class: "ex-mwrap" }, table);
    const empty = h("div", { class: "ex-empty" }, [h("p", { text: "No question matches the filter." }),
      h("button", { type: "button", class: "ex-btn", text: "Show all questions" })]);
    empty.hidden = true;
    empty.querySelector("button").addEventListener("click", () => {
      inFind.value = "";
      selClass.value = "";
      S.find = "";
      S.cls = "";
      update();
    });
    add(root, [wrapM, empty]);
    const dataBox = h("details", { class: "ex-data fig-data" });
    add(root, dataBox);

    let current = cellEl[groups[0].members[0]][0];                // the one tab stop of the grid
    current.tabIndex = 0;
    let openCell = null;

    function diffOf(qi) {
      const vals = CF.map((c, ci) => cellOf(S.view, qi, ci)).filter(Boolean).map((d) => d.v);
      return vals.length ? avg(vals) : 0;
    }
    function arrange() {
      const keyed = new Map();
      if (S.sort !== "bench") qs.forEach((q, qi) => keyed.set(qi, diffOf(qi)));
      const frag = document.createDocumentFragment();
      groups.forEach((G) => {
        const order = G.members.slice();
        if (S.sort !== "bench") {
          const sign = S.sort === "hard" ? 1 : -1;
          order.sort((a, b) => sign * (keyed.get(a) - keyed.get(b)) || a - b);
        }
        G.order = order;
        frag.appendChild(G.tr);
        order.forEach((qi) => frag.appendChild(rowEl[qi]));
      });
      tbody.appendChild(frag);
    }
    function visibleQs() {
      const out = [];
      groups.forEach((G) => G.order.forEach((qi) => !rowEl[qi].hidden && out.push(qi)));
      return out;
    }
    function allQs() {
      const out = [];
      groups.forEach((G) => G.order.forEach((qi) => out.push(qi)));
      return out;
    }
    function matches(qi) {
      const q = qs[qi];
      if (S.cls && q.cls !== S.cls) return false;
      const t = fold(S.find.trim());
      return !t || fold(q.q + " " + q.id).includes(t);
    }
    function filter() {
      let shown = 0;
      groups.forEach((G) => {
        let n = 0;
        G.members.forEach((qi) => {
          const ok = matches(qi);
          rowEl[qi].hidden = !ok;
          if (ok) n++;
        });
        G.tr.hidden = n === 0;
        shown += n;
      });
      wrapM.hidden = shown === 0;
      empty.hidden = shown !== 0;
      if (rowEl[+current.dataset.qi].hidden) {
        const v = visibleQs();
        if (v.length) setCurrent(cellEl[v[0]][+current.dataset.ci], false);
      }
      return shown;
    }
    function paint() {
      const ramp = idx.ramp[theme()];
      const mv = S.view === "open";
      for (let qi = 0; qi < NQ; qi++) {
        for (let ci = 0; ci < NC; ci++) {
          const td = cellEl[qi][ci];
          const d = cellOf(S.view, qi, ci);
          td.textContent = "";
          td.classList.remove("is-fail", "is-missing");
          if (!d) {
            td.classList.add("is-missing");
            td.style.backgroundColor = "";
            td.style.color = "";
            add(td, h("span", { class: "ex-v", text: "–" }));
            td.setAttribute("aria-label", CF[ci] + ": not run");
            continue;
          }
          const c = mix(ramp, d.v / 100);
          td.style.backgroundColor = css(c);
          td.style.color = css(inkOn(c));
          const shown = d.v > 0 && d.v < 1 ? "<1" : d.v > 99 && d.v < 100 ? ">99" : fix(d.v, 0);
          if (mv) {
            const nf = d.cnt[3];
            add(td, h("span", { class: "ex-v is-quiet", text: shown }));     // shown only when the colours are forced
            // a line along the foot of the cell: its length is the share of the models whose query failed
            if (nf) add(td, h("span", { class: "ex-fb", style: "width:calc((100% - 6px) * " + nf + " / " + d.n + ")" }));
            td.setAttribute("aria-label", CF[ci] + ": mean value F1 " + f1(d.v) + (nf ? ", failed for " + nf + " of " + d.n + " models" : ""));
          } else {
            if (d.o === 3) {
              td.classList.add("is-fail");
              add(td, h("span", { class: "ex-x", text: "×" }));
            } else {
              add(td, h("span", { class: "ex-v" + (d.v > 0 && d.v < 100 ? "" : " is-quiet"), text: shown }));
            }
            td.setAttribute("aria-label", CF[ci] + ": value F1 " + f1(d.v) + ", " + OUT_SHORT[d.o]);
          }
        }
      }
      const cells = idx.cells[S.view] || {};
      CF.forEach((c, ci) => {
        headCells[ci].querySelector(".ex-cm").textContent = cells[c] ? f1(cells[c].f1v) : "–";
      });
      groups.forEach((G) => G.tds.forEach((td, ci) => {
        const vals = G.members.map((qi) => cellOf(S.view, qi, ci)).filter(Boolean).map((d) => d.v);
        td.textContent = vals.length ? f1(avg(vals)) : "–";
      }));
      table.setAttribute("aria-label", "Value F1 per question and configuration, " + viewName(S.view));
      drawLegend();
    }
    function describe() {
      const cells = idx.cells[S.view] || {};
      const best = CF.filter((c) => cells[c]).sort((a, b) => cells[b].f1v - cells[a].f1v)[0];
      status.textContent = "";
      if (S.view === "open") {
        add(status, ["Each cell averages one question over the seven open models, as the paper's tests do (",
          plural(NQ * NC * OPEN.length, "record"), "). Best configuration: ", h("b", { text: best + " " + label(best) }),
          ", " + f1(cells[best].f1v) + " (95% CI " + fix(cells[best].lo, 0) + "–" + fix(cells[best].hi, 0) + ")."]);
      } else {
        const m = byId.get(S.view);
        add(status, [h("b", { text: m.name }), ": " + plural(NQ * NC, "record") + "; best configuration ",
          h("b", { text: best + " " + label(best) }), ", " + f1(cells[best].f1v) + ". Records in ", h("code", { text: m.src })]);
      }
      note.hidden = !(byId.get(S.view) && byId.get(S.view).group === "later");
      note.textContent = note.hidden ? "" : LATER_NOTE + " " + SEARCH_NOTE;
      drawData();
    }
    function drawData() {
      dataBox.textContent = "";
      const cells = idx.cells[S.view] || {};
      const api = CF.some((c) => cells[c] && cells[c].usd);
      const head = ["configuration", "context", "value F1"].concat(S.view === "open" ? ["95% CI"] : [])
        .concat(["row F1", "seconds", "tokens"]).concat(api ? ["US cents"] : []).concat(["questions"]);
      const t = h("table", { class: "ex-dtable" }, [h("thead", null, h("tr", null, head.map((x) => h("th", { scope: "col", text: x })))),
        h("tbody", null, CF.map((c) => {
          const x = cells[c];
          const row = [c, label(c), x ? f1(x.f1v) : "–"].concat(S.view === "open" ? [x ? fix(x.lo, 1) + "–" + fix(x.hi, 1) : "–"] : [])
            .concat([x ? f1(x.f1) : "–", x ? secs(x.secs) : "–", x ? int(x.tok) : "–"])
            .concat(api ? [x && x.usd ? fix(100 * x.usd, 1) : "–"] : []).concat([x ? String(x.n) : "–"]);
          return h("tr", null, row.map((v, i) => h(i === 0 ? "th" : "td", i === 0 ? { scope: "row", text: v } : { text: v })));
        }))]);
      add(dataBox, [h("summary", { text: "Data: the means per configuration, " + viewName(S.view) }), h("div", { class: "ex-scroll" }, t)]);
    }

    // ── tooltips of the matrix ──
    function cellTip(td, box) {
      const qi = +td.dataset.qi;
      const ci = +td.dataset.ci;
      const q = qs[qi];
      const c = CF[ci];
      tipLine(box, "ex-tip-k", q.id + " · " + q.cls);
      tipLine(box, "ex-tip-q", clip(q.q, 120));
      tipLine(box, "ex-tip-k", cfgName(c) + " · " + viewName(S.view));
      const d = cellOf(S.view, qi, ci);
      if (!d) {
        tipLine(box, null, "not run");
        return;
      }
      if (S.view === "open") {
        tipValues(box, [["mean value F1", f1(d.v)], ["mean row F1", f1(d.r)]]);
        tipLine(box, null, OUT_SHORT.map((o, k) => o + " " + d.cnt[k]).join(" · ") + ", of " + d.n);
        const ul = h("ul", { class: "ex-tip-list" });
        OPEN.forEach((m) => {
          const x = single(m, qi, ci);
          add(ul, h("li", null, [h("span", { text: byId.get(m).name }), h("span", { class: "ex-tip-num", text: x ? f1(x.v) : "–" }),
            h("span", { class: "ex-out-i", "data-o": x ? x.o : "", text: x ? OUT_ICON[x.o] : "" })]));
        });
        add(box, ul);
        tipLine(box, "ex-tip-hint", "Click or press Enter for the seven records");
        return;
      }
      tipValues(box, [["value F1", f1(d.v)], ["row F1", f1(d.r)]]);
      tipLine(box, null, outcomeTag(d.o));
      const r = recOf(S.view, qi, ci);
      if (!r) {
        tipLine(box, "ex-tip-k", "Loading the record …");
        return;
      }
      tipLine(box, null, secs(r.s) + " s · " + int(r.ti) + " input and " + int(r.to) + " output tokens" + (r.usd ? " · " + cents(r.usd) : ""));
      tipLine(box, null, rowsLine(r, q));
      if (r.n) tipLine(box, null, actsText(r.acts, r.n) + (r.lim ? " (the limit)" : ""));
      tipLine(box, "ex-tip-hint", "Click or press Enter for the record");
    }
    function rowsLine(r, q) {
      const gold = "the gold answer has " + plural(q.grows, "row");
      if (r.o === 3) return "The query failed; " + gold + ".";
      if (r.fr && r.fr.rows !== undefined) return plural(r.fr.rows, "row") + " returned when the episode ran it; " + gold + ".";
      if (r.fr && r.fr.err) return "The endpoint reported an error when the episode ran it; " + gold + ".";
      return (r.rows ? "Returned rows (the records keep no count)" : "Returned no rows") + "; " + gold + ".";
    }
    hover(tbody, "td.ex-c", tip, cellTip);
    hover(tbody, "th.ex-q", tip, (th, box) => {
      const q = qs[+th.dataset.qi];
      tipLine(box, "ex-tip-k", q.id + " · " + q.cls + " · " + plural(q.hops, "edge") + " · from published query " + q.src);
      tipLine(box, "ex-tip-q", q.q);
      tipLine(box, null, "Gold answer (" + plural(q.grows, "row") + "): " + clip(q.gans.join("; "), 160));
    });
    hover(hr, "th.ex-ch", tip, (th, box) => {
      const c = CF[+th.dataset.ci];
      const x = (idx.cells[S.view] || {})[c];
      tipLine(box, "ex-tip-k", viewName(S.view));
      tipLine(box, "ex-tip-strong", cfgName(c));
      if (!x) return;
      tipValues(box, [["value F1", f1(x.f1v)], ["row F1", f1(x.f1)]]);
      if (x.lo !== undefined) tipLine(box, null, "95% CI " + fix(x.lo, 1) + "–" + fix(x.hi, 1) + " (bootstrap over questions)");
      tipLine(box, null, secs(x.secs) + " s and " + int(x.tok) + " tokens per question" + (x.usd ? " · " + cents(x.usd) : ""));
    });
    hover(tbody, "td.ex-gm", tip, (td, box) => {
      const c = CF[+td.dataset.ci];
      const G = groups.find((x) => x.g === td.dataset.g);
      tipLine(box, "ex-tip-k", viewName(S.view) + " · " + cfgName(c));
      tipLine(box, "ex-tip-strong", "Mean value F1 of the " + plural(G.members.length, td.dataset.g + " question"));
    });
    repaints.push(() => {
      paint();
      tip.hide();
    });

    // ── keyboard: a grid with one tab stop ──
    function setCurrent(td, focus) {
      if (current) current.tabIndex = -1;
      current = td;
      td.tabIndex = 0;
      if (focus) td.focus();
    }
    tbody.addEventListener("click", (e) => {
      const td = e.target.closest("td.ex-c");
      if (td) {
        setCurrent(td, false);
        open(+td.dataset.qi, +td.dataset.ci);
      }
    });
    tbody.addEventListener("keydown", (e) => {
      const td = e.target.closest("td.ex-c");
      if (!td) return;
      const v = visibleQs();
      let r = v.indexOf(+td.dataset.qi);
      let c = +td.dataset.ci;
      switch (e.key) {
        case "ArrowRight": c = Math.min(NC - 1, c + 1); break;
        case "ArrowLeft": c = Math.max(0, c - 1); break;
        case "ArrowDown": r = Math.min(v.length - 1, r + 1); break;
        case "ArrowUp": r = Math.max(0, r - 1); break;
        case "PageDown": r = Math.min(v.length - 1, r + 10); break;
        case "PageUp": r = Math.max(0, r - 10); break;
        case "Home": if (e.ctrlKey) r = 0; c = 0; break;
        case "End": if (e.ctrlKey) r = v.length - 1; c = NC - 1; break;
        case "Enter":
        case " ":
          e.preventDefault();
          open(+td.dataset.qi, c);
          return;
        default: return;
      }
      e.preventDefault();
      setCurrent(cellEl[v[r]][c], true);
    });

    // ── the record panel ──
    const dlg = h("dialog", { class: "ex-drawer", "aria-labelledby": "ex-d-title" });
    const inner = h("div", { class: "ex-d-in md-typeset" });
    add(dlg, inner);
    document.body.appendChild(dlg);
    const dtip = new Tip(dlg);
    let D = null;
    let token = 0;
    let refocus = null;
    const narrow = () => window.matchMedia("(max-width: 59.9375em)").matches;
    const page = document.documentElement;
    let shown = false;
    function showDialog() {
      if (!dlg.open) {
        if (narrow() && dlg.showModal) dlg.showModal();
        else {
          if (dlg.show) dlg.show();
          else dlg.setAttribute("open", "");
          page.classList.add("ex-drawer-open");        // on wide screens the page makes room for the panel
        }
      }
      shown = true;
      if (openCell && !narrow()) openCell.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    function closed() {                                // at once, not at the close event, which comes a frame later
      if (!shown) return;
      shown = false;
      page.classList.remove("ex-drawer-open");
      D = null;
      ++token;
      dtip.hide();
      if (openCell) openCell.classList.remove("is-open");
      openCell = null;
      setHash();
      if (current && !rowEl[+current.dataset.qi].hidden) current.focus({ preventScroll: true });
    }
    function closeDialog() {
      if (dlg.open) {
        if (dlg.close) dlg.close();
        else dlg.removeAttribute("open");
      }
      closed();
    }
    dlg.addEventListener("close", () => {
      if (!dlg.open) closed();
    });
    dlg.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        closeDialog();
      }
    });
    dlg.addEventListener("scroll", () => dtip.hide(), { passive: true });
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg && narrow()) closeDialog();       // the backdrop of the modal panel
    });
    function markOpen(qi, ci) {
      if (openCell) openCell.classList.remove("is-open");
      openCell = cellEl[qi][ci];
      openCell.classList.add("is-open");
      setCurrent(openCell, false);
    }
    function open(qi, ci) {
      if (S.view === "open") showMean(qi, ci);
      else showRecord(S.view, qi, ci, false);
    }
    function frame(focusKey) {
      inner.textContent = "";
      const order = rowEl[D.qi].hidden ? allQs() : visibleQs();
      const pos = order.indexOf(D.qi);
      const go = (dq, dc) => {
        const qi = dq ? order[pos + dq] : D.qi;
        const ci = D.ci + dc;
        const key = (dq < 0 ? "up" : dq > 0 ? "down" : dc < 0 ? "left" : "right");
        if (D.kind === "mean") showMean(qi, ci, key);
        else showRecord(D.m, qi, ci, false, key);
      };
      const btn = (key, text, lab, fn, dis) => {
        const b = h("button", { type: "button", class: "ex-btn ex-btn--icon", "aria-label": lab, title: lab, text: text, "data-key": key });
        b.disabled = !!dis;
        b.addEventListener("click", fn);
        return b;
      };
      const link = h("button", { type: "button", class: "ex-btn", text: "Link", title: "Copy the address of this record", "data-key": "link" });
      link.addEventListener("click", () => {
        const url = location.href;
        if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(url).then(() => flash(link, "Copied"), () => flash(link, "Copy failed"));
        else flash(link, "Address in the bar");
      });
      const close = h("button", { type: "button", class: "ex-btn", text: "Close", "data-key": "close" });
      close.addEventListener("click", closeDialog);
      const nav = h("div", { class: "ex-d-nav", role: "toolbar", "aria-label": "Move through the records" }, [
        h("span", { class: "ex-d-ng" }, [btn("up", "↑", "Previous question", () => go(-1, 0), pos <= 0),
          btn("down", "↓", "Next question", () => go(1, 0), pos < 0 || pos >= order.length - 1), h("span", { class: "ex-d-nl", text: "question" })]),
        h("span", { class: "ex-d-ng" }, [btn("left", "←", "Previous configuration", () => go(0, -1), D.ci <= 0),
          btn("right", "→", "Next configuration", () => go(0, 1), D.ci >= NC - 1), h("span", { class: "ex-d-nl", text: "configuration" })]),
        h("span", { class: "ex-d-ng ex-d-ng--end" }, [D.back ? (() => {
          const b = h("button", { type: "button", class: "ex-btn", text: "Back to the mean", "data-key": "back" });
          b.addEventListener("click", () => showMean(D.qi, D.ci));
          return b;
        })() : null, link, close])]);
      add(inner, nav);
      const body = h("div", { class: "ex-d-body" });
      add(inner, body);
      refocus = focusKey || null;
      return body;
    }
    function settle(title) {
      showDialog();
      const b = refocus && inner.querySelector('[data-key="' + refocus + '"]');
      if (b && !b.disabled) b.focus();
      else title.focus();
      setHash();
    }
    function head(body, kicker, q, ci) {
      add(body, h("p", { class: "ex-d-kicker" }, kicker));
      const t = h("h2", { class: "ex-d-title", id: "ex-d-title", tabindex: "-1", text: q.q });
      add(body, t);
      add(body, h("p", { class: "ex-d-meta", text: q.id + " · " + q.cls + " · " + plural(q.hops, "edge") +
        " from the named entity to the answer · derived from published query " + q.src }));
      return t;
    }
    function goldBlock(body, q) {
      add(body, h("p", { class: "ex-d-gans" }, [h("b", { text: "Gold answer" }), " (" + plural(q.grows, "row") + "): " + q.gans.join("; ")]));
      add(body, h("details", { class: "ex-d ex-gold" }, [h("summary", { text: "Gold query" }),
        h("div", { class: "ex-d-tools" }, copyButton(() => q.gold, "the gold query")), code(q.gold)]));
    }
    function examplesLine(body, q, c) {
      if (!q.ex || ["S2", "S4", "S5", "A1", "A2"].indexOf(c) < 0) return;
      add(body, h("p", { class: "ex-d-line" }, [h("b", { text: "SPARQL query examples in the prompt: " }),
        q.ex.map((x) => x + (x === q.src ? " (the question's source query)" : "")).join(", ") + "."]));
    }
    function dl(rows) {
      return h("div", { class: "ex-d-grid" }, rows.filter(Boolean).map(([k, v]) =>
        h("div", { class: "ex-d-gi" }, [h("span", { class: "ex-d-gk", text: k }), h("span", { class: "ex-d-gv" }, v)])));
    }
    function showRecord(m, qi, ci, back, focusKey) {
      const my = ++token;
      D = { kind: "rec", m: m, qi: qi, ci: ci, back: back };
      const q = qs[qi];
      const c = CF[ci];
      const model = byId.get(m);
      const body = frame(focusKey);
      if (m === S.view) markOpen(qi, ci);
      const title = head(body, [h("b", { text: model.name }), " · " + cfgName(c)], q, ci);
      const box = h("div", { class: "ex-d-rec" }, h("p", { class: "ex-muted", text: "Loading the record …" }));
      add(body, box);
      settle(title);
      records(m).then(() => {
        if (my !== token) return;
        const r = recOf(m, qi, ci);
        box.textContent = "";
        if (!r) {
          add(box, h("p", { text: "There is no record of this question in this configuration." }));
          return;
        }
        fillRecord(box, r, m, q, c, my);
      }).catch((e) => {
        if (my === token) box.textContent = "The record could not be loaded (" + e.message + ").";
      });
    }
    function fillRecord(box, r, m, q, c, my) {
      const model = byId.get(m);
      const agent = c === "A1" || c === "A2";
      add(box, dl([
        ["value F1", h("b", { text: f1(r.v) })],
        ["row F1", h("b", { text: f1(r.r) })],
        ["outcome", outcomeTag(r.o)],
        ["seconds", secs(r.s) + " (LLM " + secs(r.gs) + ", endpoint " + secs(r.es) + ")"],
        ["tokens", int(r.ti + r.to) + " (" + int(r.ti) + " input, " + int(r.to) + " output" +
          (r.cr ? "; " + int(r.cr) + " read from the cache" : "") + ")"],
        r.usd ? ["cost", cents(r.usd)] : null,
        agent && r.n ? ["replies", plural(r.n, "reply", "replies") + (r.lim ? ", the limit" : "")] : null]));
      add(box, h("p", { class: "ex-d-line" }, [h("b", { text: "Answer size: " }), rowsLine(r, q)]));
      const notes = [];
      if (r.unk) notes.push("The query uses an IRI that occurs nowhere in the graph.");
      if (!r.val && !r.err) notes.push("The validator rejected the query as not read-only; the endpoint reported no error.");
      if (r.ff) notes.push("The episode " + forcedText(r) + ".");
      if (r.gp) notes.push("The program sent back " + sentBack(r.gp, r.gpr) + ".");
      if (r.rs) notes.push("Rescored: " + idx.rescored[r.rs] + ".");
      if (model.group === "later") notes.push(LATER_NOTE + (agent ? " " + SEARCH_NOTE : ""));
      if (notes.length) add(box, h("ul", { class: "ex-d-notes" }, notes.map((n) => h("li", { class: "ex-d-notes-i", text: n }))));
      add(box, h("h3", { class: "ex-d-h" }, ["Predicted query ", copyButton(() => r.q, "the predicted query")]));
      add(box, code(r.q));
      if (r.err) add(box, h("p", { class: "ex-d-err" }, [h("b", { text: "Endpoint error: " }), h("span", { class: "ex-mono", text: r.err })]));
      goldBlock(box, q);
      examplesLine(box, q, c);
      add(box, h("p", { class: "ex-d-src" }, ["Record: ", h("code", { text: model.src + "eval_raw.json" }),
        ", configuration " + c.toLowerCase() + ", question " + q.id + (agent ? "; episode in agent_traces.jsonl" : "") + "."]));
      if (!agent) return;
      const epBox = h("div", { class: "ex-d-ep" }, h("p", { class: "ex-muted", text: "Loading the episode …" }));
      add(box, [h("h3", { class: "ex-d-h", text: "Episode" }), epBox]);
      load("episodes/" + model.slug + "." + c + ".json").then((E) => {
        if (my !== token) return;
        const ep = E.episodes[q.id];
        epBox.textContent = "";
        add(epBox, ep ? episodeView(ep, { tip: dtip, idp: "ex-d", stored: E.stored_observation })
          : h("p", { text: "No episode is recorded for this question." }));
      }).catch((e) => {
        if (my === token) epBox.textContent = "The episode could not be loaded (" + e.message + ").";
      });
    }
    function showMean(qi, ci, focusKey) {
      ++token;
      D = { kind: "mean", qi: qi, ci: ci };
      const q = qs[qi];
      const c = CF[ci];
      const body = frame(focusKey);
      if (S.view === "open") markOpen(qi, ci);
      const title = head(body, [h("b", { text: "Mean of the seven open models" }), " · " + cfgName(c)], q, ci);
      const d = meanGrid[qi][ci];
      if (d) {
        add(body, dl([["mean value F1", h("b", { text: f1(d.v) })], ["mean row F1", h("b", { text: f1(d.r) })],
          ["outcomes", OUT_SHORT.map((o, k) => o + " " + d.cnt[k]).join(" · ")]]));
      }
      const t = h("table", { class: "ex-dtable ex-mtable" }, [h("thead", null, h("tr", null,
        ["model", "value F1", "row F1", "outcome", ""].map((x) => h("th", { scope: "col", text: x })))), h("tbody")]);
      const tb = t.querySelector("tbody");
      const row = (m, ref) => {
        const x = single(m, qi, ci);
        const b = h("button", { type: "button", class: "ex-btn ex-btn--small", text: "Open", "aria-label": "Open the record of " + byId.get(m).name });
        b.addEventListener("click", () => showRecord(m, qi, ci, true));
        add(tb, h("tr", { class: ref ? "is-ref" : null }, [h("th", { scope: "row", text: byId.get(m).name + (ref ? " (not in the mean)" : "") }),
          h("td", { text: x ? f1(x.v) : "–" }), h("td", { text: x ? f1(x.r) : "–" }),
          h("td", { class: "ex-mt-o" }, x ? outcomeTag(x.o) : "–"), h("td", null, x ? b : null)]));
      };
      OPEN.forEach((m) => row(m, false));
      idx.models.filter((m) => m.group !== "open").forEach((m) => row(m.id, true));
      add(body, h("div", { class: "ex-scroll" }, t));
      goldBlock(body, q);
      examplesLine(body, q, c);
      settle(title);
    }
    function setHash() {
      const p = new URLSearchParams();
      if (S.view !== "open") p.set("m", S.view);
      if (D) {
        p.set("q", qs[D.qi].id);
        p.set("c", CF[D.ci]);
        if (D.kind === "rec" && D.m !== S.view) p.set("r", D.m);
      }
      const s = p.toString();
      const now = location.hash.replace(/^#/, "");
      if (!s && !/[=]/.test(now)) return;        // leave an anchor of a section alone
      if (s === now) return;
      try {
        history.replaceState(history.state, "", s ? "#" + s : location.pathname + location.search);
      } catch (e) { /* a file: page */ }
    }

    // ── comparison ──
    const cmpRoot = document.getElementById("ex-compare");
    const cmp = cmpRoot ? compare(cmpRoot) : null;
    function compare(box) {
      const st = { mode: "cfg", a: "S5", b: "A2", cfg: "A1", ma: "qwen3.5:27b", mb: "claude-opus-5-5", order: "matrix" };
      if (!byId.has(st.ma)) st.ma = OPEN[0];
      if (!byId.has(st.mb)) st.mb = idx.models[idx.models.length - 1].id;
      box.textContent = "";
      const opt = (v, t) => h("option", { value: v, text: t });
      const cfgSel = (id, val) => {
        const s = h("select", { id: id }, CF.map((c) => opt(c, c + " · " + label(c))));
        s.value = val;
        return s;
      };
      const modelSel = (id, val) => {
        const s = h("select", { id: id }, [opt("open", "Mean of the seven open models")].concat(
          idx.models.map((m) => opt(m.id, m.name + (m.group === "later" ? " (added after the paper)" : "")))));
        s.value = val;
        return s;
      };
      const name = "ex-cmp-mode-" + uidN;
      const radio = (v, t) => h("label", { class: "ex-seg-i" }, [h("input", { type: "radio", name: name, value: v, checked: v === st.mode }), " " + t]);
      const modes = h("div", { class: "ex-seg", role: "radiogroup", "aria-label": "Compare" }, [radio("cfg", "two configurations"), radio("model", "two models")]);
      const sA = cfgSel("ex-cmp-a", st.a);
      const sB = cfgSel("ex-cmp-b", st.b);
      const sC = cfgSel("ex-cmp-c", st.cfg);
      const mA = modelSel("ex-cmp-ma", st.ma);
      const mB = modelSel("ex-cmp-mb", st.mb);
      const sO = h("select", { id: "ex-cmp-o" }, [opt("matrix", "as in the matrix"), opt("diff", "by the difference")]);
      const setCfg = h("div", { class: "ex-cmp-set" }, [field("A", sA), field("B", sB)]);
      const setModel = h("div", { class: "ex-cmp-set" }, [field("Configuration", sC), field("A", mA), field("B", mB)]);
      const forView = h("p", { class: "ex-cmp-for" });
      add(box, h("div", { class: "ex-toolbar ex-cmp-tools" }, [modes, setCfg, setModel, field("Rows", sO)]));
      add(box, forView);
      const sum = h("div", { class: "ex-cmp-sum", role: "status", "aria-live": "polite" });
      const list = h("div", { class: "ex-cmp-list" });
      add(box, [sum, list]);
      modes.addEventListener("change", (e) => {
        st.mode = e.target.value;
        render();
      });
      [[sA, "a"], [sB, "b"], [sC, "cfg"], [mA, "ma"], [mB, "mb"], [sO, "order"]].forEach(([s, k]) =>
        s.addEventListener("change", () => {
          st[k] = s.value;
          render();
        }));
      const ctip = tip;
      hover(list, ".ex-cmp-v", ctip, (b, el) => {
        tipLine(el, "ex-tip-k", b.dataset.who);
        tipLine(el, "ex-tip-strong", "value F1 " + b.textContent);
        tipLine(el, "ex-tip-hint", "Click to open the record");
      });
      list.addEventListener("click", (e) => {
        const b = e.target.closest(".ex-cmp-v");
        if (!b) return;
        const qi = +b.dataset.qi;
        const m = b.dataset.m;
        const ci = CF.indexOf(b.dataset.c);
        if (m === "open") showMean(qi, ci);
        else showRecord(m, qi, ci, false);
      });
      function sides() {
        if (st.mode === "cfg") {
          return [{ m: S.view, c: st.a, name: st.a, who: viewName(S.view) + ", " + cfgName(st.a) },
                  { m: S.view, c: st.b, name: st.b, who: viewName(S.view) + ", " + cfgName(st.b) }];
        }
        const nm = (m) => (m === "open" ? "open-model mean" : byId.get(m).name);
        return [{ m: st.ma, c: st.cfg, name: nm(st.ma), who: nm(st.ma) + ", " + cfgName(st.cfg) },
                { m: st.mb, c: st.cfg, name: nm(st.mb), who: nm(st.mb) + ", " + cfgName(st.cfg) }];
      }
      function render() {
        setCfg.hidden = st.mode !== "cfg";
        setModel.hidden = st.mode !== "model";
        const [A, B] = sides();
        forView.textContent = st.mode === "cfg" ? "For the " + (S.view === "open" ? viewName(S.view) : "model " + viewName(S.view)) + ", as chosen above the matrix." :
          "In " + cfgName(st.cfg) + ".";
        const later = [A.m, B.m].some((m) => byId.get(m) && byId.get(m).group === "later");
        if (later) forView.textContent += " " + LATER_NOTE;
        const ia = CF.indexOf(A.c);
        const ib = CF.indexOf(B.c);
        const rows = [];
        groups.forEach((G) => G.order.forEach((qi) => {
          if (!matches(qi)) return;
          const a = cellOf(A.m, qi, ia);
          const b = cellOf(B.m, qi, ib);
          if (a && b) rows.push({ qi: qi, g: G.g, a: a.v, b: b.v, d: b.v - a.v });
        }));
        const wins = rows.filter((r) => r.d > 1e-6).length;
        const losses = rows.filter((r) => r.d < -1e-6).length;
        const ties = rows.length - wins - losses;
        sum.textContent = "";
        const tile = (n, t) => h("div", { class: "ex-stat" }, [h("span", { class: "ex-stat-n", text: int(n) }), h("span", { class: "ex-stat-l", text: t })]);
        const same = A.m === B.m && A.c === B.c;
        add(sum, h("div", { class: "ex-stats" }, [tile(wins, B.name + " higher"), tile(ties, ties === 1 ? "tie" : "ties"), tile(losses, A.name + " higher")]));
        const ma = avg(rows.map((r) => r.a));
        const mb = avg(rows.map((r) => r.b));
        const allQ = rows.length === NQ;
        add(sum, h("p", { class: "ex-cmp-line" }, rows.length ? [
          "On " + (allQ ? "the " + NQ + " questions" : plural(rows.length, "question") + " of the filter") + ", mean value F1 " +
          A.name + " " + f1(ma) + ", " + B.name + " " + f1(mb) + ": a difference of " + signed(mb - ma) + " points" +
          (same ? " (the same record on both sides)." : ".")] : "No question matches the filter."));
        if (st.mode === "cfg" && S.view === "open" && allQ) {
          const t = idx.tests.find((x) => (x.a === B.c && x.b === A.c) || (x.a === A.c && x.b === B.c));
          if (t) {
            const sg = t.a === B.c ? 1 : -1;
            add(sum, h("p", { class: "ex-cmp-line" }, ["Paired sign-flip test of the paper, as on the Accuracy page: Δ " +
              signed(sg * t.d) + ", p " + pval(t.p) + ", Holm p " + pval(t.holm) + "; on row F1 Δ " + signed(sg * t.rowd) + ", p " + pval(t.rowp) + "."]));
          }
        }
        list.textContent = "";
        if (st.order === "diff") rows.sort((x, y) => (y.d - x.d) || (x.qi - y.qi));
        const frag = document.createDocumentFragment();
        let g = null;
        rows.forEach((r) => {
          if (st.order !== "diff" && r.g !== g) {
            g = r.g;
            const inG = rows.filter((x) => x.g === g);
            const w = inG.filter((x) => x.d > 1e-6).length;
            const l = inG.filter((x) => x.d < -1e-6).length;
            frag.appendChild(h("div", { class: "ex-cmp-g" }, [h("span", { class: "ex-gname", text: g }),
              h("span", { class: "ex-gcount", text: B.name + " higher " + w + " · tie " + (inG.length - w - l) + " · " + A.name + " higher " + l })]));
          }
          const q = qs[r.qi];
          const v = (side, x) => h("button", { type: "button", class: "ex-cmp-v ex-cmp-" + side, "data-qi": r.qi, "data-m": (side === "a" ? A : B).m,
            "data-c": (side === "a" ? A : B).c, "data-who": (side === "a" ? A : B).who, text: f1(x),
            "aria-label": (side === "a" ? A : B).who + ": value F1 " + f1(x) + ". Open the record." });
          const w = Math.min(50, Math.abs(r.d) / 2);
          const bar = h("span", { class: "ex-cmp-bar", "aria-hidden": "true" }, [h("span", { class: "ex-cmp-axis" }),
            Math.abs(r.d) > 1e-6 ? h("span", { class: "ex-cmp-d " + (r.d > 0 ? "is-b" : "is-a"), style: (r.d > 0 ? "left:50%;" : "right:50%;") + "width:" + w + "%" })
              : h("span", { class: "ex-cmp-tie" })]);
          const verdict = Math.abs(r.d) <= 1e-6 ? "tie" : (r.d > 0 ? B.name : A.name) + " higher by " + fix(Math.abs(r.d), 1);
          frag.appendChild(h("div", { class: "ex-cmp-row" }, [
            h("span", { class: "ex-cmp-q" }, [h("span", { class: "ex-qid", text: q.id.replace(/^cq_/, "") }), h("span", { class: "ex-qt", text: q.q })]),
            v("a", r.a), bar, v("b", r.b), h("span", { class: "ex-vh", text: verdict })]));
        });
        list.appendChild(frag);
        add(list, h("p", { class: "ex-cmp-key" }, [h("span", { class: "ex-cmp-kd is-a", "aria-hidden": "true" }), " " + A.name + " higher  ",
          h("span", { class: "ex-cmp-kd is-b", "aria-hidden": "true" }), " " + B.name + " higher; the bar's length is the difference in value F1, at most 100."]));
      }
      return { render: render };
    }

    // ── how the agents act ──
    const flowRoot = document.getElementById("ex-flow");
    const flow = flowRoot ? flowView(flowRoot) : null;
    function flowView(box) {
      let agent = "A2";
      box.textContent = "";
      const name = "ex-flow-agent-" + uidN;
      const radio = (v) => h("label", { class: "ex-seg-i" }, [h("input", { type: "radio", name: name, value: v, checked: v === agent }), " " + AGENT[v]]);
      const seg = h("div", { class: "ex-seg", role: "radiogroup", "aria-label": "Agent" }, [radio("A1"), radio("A2")]);
      const forView = h("p", { class: "ex-cmp-for" });
      add(box, [h("div", { class: "ex-toolbar" }, seg), forView, actionLegend(true)]);
      const stats = h("div", { class: "ex-stats" });
      const grid = h("div", { class: "ex-flow-grid" });
      const histBox = h("div", { class: "ex-panel" });
      const transBox = h("div", { class: "ex-panel" });
      const classBox = h("div", { class: "ex-panel" });
      const dataF = h("details", { class: "ex-data fig-data" });
      add(grid, [histBox, classBox]);
      add(box, [stats, grid, transBox, dataF]);
      seg.addEventListener("change", (e) => {
        agent = e.target.value;
        render();
      });
      const keys = ACTS.concat([NONE]);
      hover(box, "[data-ftip]", tip, (el, t) => {
        const lines = JSON.parse(el.getAttribute("data-ftip"));
        lines.forEach((l, i) => tipLine(t, i === 0 ? "ex-tip-k" : i === 1 ? "ex-tip-strong" : null, l));
      });
      function render() {
        const key = (S.view === "open" ? "open" : S.view) + "|" + agent;
        const f = idx.flow[key];
        const who = S.view === "open" ? "the seven open models" : byId.get(S.view).name;
        forView.textContent = (f ? plural(f.n, "episode") + " of " + who + " with the " + AGENT[agent] + "." : "") +
          (byId.get(S.view) && byId.get(S.view).group === "later" ? " " + LATER_NOTE + " " + SEARCH_NOTE : "");
        [stats, histBox, transBox, classBox, dataF].forEach((x) => (x.textContent = ""));
        if (!f || !f.n) return;
        const tile = (n, t, sub) => h("div", { class: "ex-stat" }, [h("span", { class: "ex-stat-n", text: n }),
          h("span", { class: "ex-stat-l", text: t }), sub ? h("span", { class: "ex-stat-s", text: sub }) : null]);
        const eps = (n) => (n ? plural(n, "episode") : "no episode");
        // the episodes without a FINAL the program accepted, by where their answer came from (the builder's counts)
        const ffSub = () => {
          if (!f.ff) return "no episode";
          const l = f.ffl || 0;
          const nr = f.ffn || 0;
          const out = [plural(f.ff, "episode")];
          if (l) {
            const ran = l === 1 ? (nr ? "the episode never ran it" : "it ran earlier in the episode") :
              nr === 0 ? "each of these queries ran earlier in its episode" :
                nr === l ? "none of these queries ran" : int(nr) + " of these queries never ran";
            out.push("in " + int(l) + " the answer is the query of the reply after the limit, which the program does not run (" + ran + ")");
          }
          if (f.ff > l) out.push("in " + int(f.ff - l) + " the answer is the last query that returned rows, or else the last query run");
          return out.join("; ");
        };
        add(stats, [tile(fix(f.replies, 1), "replies per episode", "the last one included"),
          tile(pct(f.lim, f.n), "reached the limit", eps(f.lim) + " used all ten action replies"),
          tile(pct(f.ff, f.n), "no FINAL accepted", ffSub()),
          tile(pct(f.norun, f.n), "the model never calls RUN", eps(f.norun) + " without a RUN call of the model's own" +
            (agent === "A2" ? "; the program's runs of an unrun final query do not count" : ""))]);
        if (agent === "A2") add(stats, tile(int(f.gp), "sent back by the checks", f.gp ? "in " + plural(f.sent, "episode") + ": " + sentBack(f.gp, f.gpr) : "no reply"));
        // episode length
        add(histBox, h("h3", { class: "ex-panel-h", text: "Length of the episodes" }));
        add(histBox, h("p", { class: "ex-panel-s", text: "Episodes by their number of replies, the last one included. Eleven replies: all ten action replies used, then the reply the program asks for after the tenth." }));
        const maxL = Math.max.apply(null, Object.values(f.len));
        const hist = h("div", { class: "ex-hist", role: "img", "aria-label": "Episodes by number of replies: " +
          Object.keys(f.len).map((k) => k + " replies " + f.len[k]).join(", ") });
        for (let k = 1; k <= 11; k++) {
          const n = f.len[k] || 0;
          add(hist, h("div", { class: "ex-hb" + (k === 11 ? " is-lim" : ""), "data-ftip": JSON.stringify([
            k === 11 ? "11 replies: the limit" : plural(k, "reply", "replies"),
            plural(n, "episode") + " (" + pct(n, f.n) + ")"]) }, [
            h("span", { class: "ex-hb-c" }, [k === 11 && n ? h("span", { class: "ex-hb-l", text: pct(n, f.n) }) : null,
              h("span", { class: "ex-hb-b", style: "height:" + (maxL ? (82 * n) / maxL : 0) + "%" })]),
            h("span", { class: "ex-hb-x", text: String(k) })]));
        }
        add(histBox, hist);
        add(histBox, h("p", { class: "ex-hist-x", text: "replies in the episode" }));
        // transitions
        add(transBox, h("h3", { class: "ex-panel-h", text: "Which action follows which" }));
        add(transBox, h("p", { class: "ex-panel-s", text: "Rows: a reply's action (or the start); columns: the next reply's. Shading: the share of the row." }));
        const ramp = idx.ramp[theme()];
        const tt = h("table", { class: "ex-trans" });
        const th = h("tr", null, [h("th", { scope: "col", class: "ex-trans-c", text: "after ↓  next →" })].concat(
          keys.concat(["end"]).map((a) => h("th", { scope: "col", "data-a": a }, a === "end" ? "end" : [actKey(a), h("span", { text: actName(a) })]))));
        add(tt, h("thead", null, th));
        const tb = h("tbody");
        const ends = {};
        keys.forEach((a) => (ends[a] = 0));
        ["start"].concat(keys).forEach((from) => {
          const row = f.trans[from] || {};
          const out = keys.reduce((s, a) => s + (row[a] || 0), 0);
          if (from !== "start") {
            const seen = keys.reduce((s, x) => s + ((f.trans[x] || {})[from] || 0), 0) + ((f.trans.start || {})[from] || 0);
            ends[from] = seen - out;
          }
          const total = out + (from === "start" ? 0 : ends[from]);
          if (!total) return;
          const tr = h("tr", null, h("th", { scope: "row" }, from === "start" ? "first reply" : [actKey(from), h("span", { text: actName(from) })]));
          keys.concat(["end"]).forEach((to) => {
            const n = to === "end" ? (from === "start" ? 0 : ends[from]) : row[to] || 0;
            const td = h("td", { text: n ? String(n) : "" });
            if (n) {
              const c = mix(ramp, n / total);
              td.style.background = css(c);
              td.style.color = css(inkOn(c));
              td.setAttribute("data-ftip", JSON.stringify([from === "start" ? "First reply" : "After " + actName(from),
                to === "end" ? "the episode ended: " + n + " of " + total + " (" + pct(n, total) + ")" :
                  actName(to) + " next: " + n + " of " + total + " (" + pct(n, total) + ")"]));
            }
            add(tr, td);
          });
          add(tb, tr);
        });
        add(tt, tb);
        add(transBox, h("div", { class: "ex-scroll" }, tt));
        // per class
        add(classBox, h("h3", { class: "ex-panel-h", text: "Replies per episode by complexity class" }));
        add(classBox, h("p", { class: "ex-panel-s", text: "Mean number of replies of each action in an episode. A RUN reply without a query, or one after the limit (the program runs neither), counts as a reply." }));
        const maxT = Math.max.apply(null, idx.classes.map((g) => (f.cls[g] ? keys.reduce((s, a) => s + f.cls[g][a], 0) : 0)));
        const stack = h("div", { class: "ex-stack" });
        idx.classes.forEach((g) => {
          const x = f.cls[g];
          if (!x) return;
          const tot = keys.reduce((s, a) => s + x[a], 0);
          const bar = h("span", { class: "ex-stack-b" });
          keys.forEach((a) => {
            if (!x[a]) return;
            add(bar, h("span", { class: "ex-stack-s", "data-a": a, style: "width:" + (100 * x[a]) / maxT + "%",
              "data-ftip": JSON.stringify([g + " (" + plural(x.n, "episode") + ")", actName(a) + ": " + fix(x[a], 2) + " per episode"]) }));
          });
          add(stack, h("div", { class: "ex-stack-r", role: "img", "aria-label": g + ": " + keys.map((a) => actName(a) + " " + fix(x[a], 1)).join(", ") }, [
            h("span", { class: "ex-stack-l" }, [h("span", { class: "ex-gname", text: g }), h("span", { class: "ex-gcount", text: plural(x.n, "episode") })]),
            bar, h("span", { class: "ex-stack-t", text: fix(tot, 1) })]));
        });
        add(classBox, stack);
        add(classBox, h("p", { class: "ex-hist-x", text: "replies per episode, by action" }));
        // data
        const head = ["class", "episodes"].concat(keys.map(actName)).concat(["replies"]);
        add(dataF, [h("summary", { text: "Data: replies per episode by class, and the length of the episodes" }), h("div", { class: "ex-scroll" }, h("table", { class: "ex-dtable" }, [
          h("thead", null, h("tr", null, head.map((x) => h("th", { scope: "col", text: x })))),
          h("tbody", null, idx.classes.filter((g) => f.cls[g]).map((g) => h("tr", null, [h("th", { scope: "row", text: g }), h("td", { text: String(f.cls[g].n) })]
            .concat(keys.map((a) => h("td", { text: fix(f.cls[g][a], 2) }))).concat([h("td", { text: fix(keys.reduce((s, a) => s + f.cls[g][a], 0), 2) })]))))])),
          h("div", { class: "ex-scroll" }, h("table", { class: "ex-dtable" }, [
            h("thead", null, h("tr", null, [h("th", { scope: "col", text: "replies" })].concat(Object.keys(f.len).map((k) => h("th", { scope: "col", text: k }))))),
            h("tbody", null, h("tr", null, [h("th", { scope: "row", text: "episodes" })].concat(Object.keys(f.len).map((k) => h("td", { text: String(f.len[k]) })))))]))]);
      }
      repaints.push(render);
      return { render: render };
    }

    // ── wiring ──
    function update() {
      arrange();
      filter();
      if (cmp) cmp.render();
    }
    function setView(v, keepDrawer) {
      S.view = byId.has(v) ? v : "open";
      selModel.value = S.view;
      if (S.view !== "open") records(S.view).then(() => {
        if (tip.target && tip.target.matches("td.ex-c")) tip.refresh((el) => cellTip(tip.target, el));
      }).catch(() => {});
      paint();
      describe();
      update();
      if (flow) flow.render();
      if (!keepDrawer && D && D.kind === "mean" && S.view !== "open") closeDialog();
      setHash();
    }
    selModel.addEventListener("change", () => setView(selModel.value));
    inFind.addEventListener("input", () => {
      S.find = inFind.value;
      filter();
      if (cmp) cmp.render();
    });
    selClass.addEventListener("change", () => {
      S.cls = selClass.value;
      filter();
      if (cmp) cmp.render();
    });
    selSort.addEventListener("change", () => {
      S.sort = selSort.value;
      update();
    });

    // the address names the view and an open record: #m=<model>&q=<question>&c=<configuration>[&r=<model>]
    const p = new URLSearchParams(location.hash.replace(/^#/, ""));
    arrange();
    setView(p.get("m") || "open", true);
    const qi0 = qs.findIndex((q) => q.id === p.get("q"));
    const ci0 = CF.indexOf((p.get("c") || "").toUpperCase());
    if (qi0 >= 0 && ci0 >= 0) {
      const r = p.get("r");
      if (r && byId.has(r)) showRecord(r, qi0, ci0, S.view === "open");
      else open(qi0, ci0);
    }
  }

  // players added after the page loaded (the query interface's replay) ask for a mount with this event
  document.addEventListener("cos:players", initPlayers);

  // ── start ─────────────────────────────────────────────────────────────────────────────────────
  function boot() {
    watchTheme();
    initPlayers();
    const root = document.getElementById("ex");
    if (!root || root.getAttribute("data-ready")) return;
    root.setAttribute("data-ready", "1");
    load("index.json").then((idx) => explorer(root, idx)).catch((e) => {
      root.textContent = "";
      add(root, h("p", { class: "ex-muted", text: "The records could not be loaded (" + e.message + "). The page has to be " +
        "served over HTTP, for example by mkdocs serve; the records themselves are in results/crosskg_v2/matwerk/test/." }));
    });
  }
  if (typeof window.document$ !== "undefined" && window.document$.subscribe) window.document$.subscribe(boot);
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
