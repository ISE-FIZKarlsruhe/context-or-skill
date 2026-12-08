/* Method page (docs/method.md): the prompt explorer, the sortable tables, the aids of the skill-guided agent as
   tabs, the skill's "Open all steps" button and the parameter filter.

   The prompt explorer fills <div class="prompt-explorer"> from docs/assets/data/method/prompts.json, written by
   scripts/build_site_method.py. The file is fetched relative to the site root that Material's
   <script id="__config"> names (base), so the page works at any depth and with or without directory URLs. Text
   from the records is inserted as text (textContent), never as markup. On a page without these elements the
   script does nothing. */
(function () {
  "use strict";

  // ── site root, DOM and numbers ────────────────────────────────────────────────────────────────
  function siteRoot() {
    const node = document.getElementById("__config");
    try {
      const base = node ? JSON.parse(node.textContent).base : ".";
      return new URL(String(base || ".").replace(/\/?$/, "/"), location.href);
    } catch (e) {
      return new URL("./", location.href);
    }
  }

  function h(tag, attrs, kids) {
    const el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v === null || v === undefined || v === false) return;
        if (k === "text") el.textContent = String(v);
        else if (k === "class") el.className = v;
        else el.setAttribute(k, v === true ? "" : String(v));
      });
    }
    if (kids !== null && kids !== undefined) {
      (Array.isArray(kids) ? kids : [kids]).forEach((c) => {
        if (c === null || c === undefined || c === false) return;
        el.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
      });
    }
    return el;
  }

  const NF = new Intl.NumberFormat("en-GB");
  const int = (x) => NF.format(Math.round(x));
  const pct = (x) => (x > 0 && x < 0.005 ? "<1" : String(Math.round(100 * x))) + "%";
  const reduced = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ── one tooltip for the page ──────────────────────────────────────────────────────────────────
  let tipEl = null;
  function tip() {
    if (!tipEl) {
      tipEl = h("div", { class: "mt-tip", role: "tooltip", id: "mt-tip" });
      tipEl.hidden = true;
      document.body.appendChild(tipEl);
      document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideTip(); });
      window.addEventListener("scroll", hideTip, { passive: true });
    }
    return tipEl;
  }
  function showTip(target, lines, ev) {
    const t = tip();
    t.textContent = "";
    lines.forEach((ln, i) => { if (ln) t.appendChild(h(i ? "div" : "b", { text: ln })); });
    t.hidden = false;
    const r = target.getBoundingClientRect();
    const vw = document.documentElement.clientWidth;
    const x = ev && typeof ev.clientX === "number" ? ev.clientX : r.left + r.width / 2;
    const left = Math.max(8, Math.min(x - t.offsetWidth / 2, vw - t.offsetWidth - 8));
    let top = r.top - t.offsetHeight - 10;
    if (top < 8) top = r.bottom + 10;
    t.style.left = Math.round(left + window.scrollX) + "px";
    t.style.top = Math.round(top + window.scrollY) + "px";
  }
  function hideTip() { if (tipEl) tipEl.hidden = true; }
  function tipOn(el, lines) {
    el.addEventListener("pointerenter", (ev) => showTip(el, lines(), ev));
    el.addEventListener("pointermove", (ev) => { if (ev.pointerType === "mouse") showTip(el, lines(), ev); });
    el.addEventListener("pointerleave", hideTip);
    el.addEventListener("focus", () => showTip(el, lines()));
    el.addEventListener("blur", hideTip);
  }

  // ── the prompt explorer ───────────────────────────────────────────────────────────────────────
  const WHERE = {
    system: "system prompt",
    user: "user message",
    observation: "first observation"
  };
  const WHERE_NOTE = {
    system: "The rules the model gets with every call.",
    user: "The task of the first call.",
    observation: "What the program sent back after the first reply: the new message of the second call, which " +
      "re-sends everything above."
  };
  const PRESETS = [["S2", "S5"], ["S4", "S5"], ["S5", "A1"], ["A1", "A2"]];

  function explorer(root, D) {
    const T = D.texts;
    const PART = new Map(D.parts.map((p) => [p.id, p]));
    const MODEL = new Map(D.models.map((m) => [m.id, m]));
    const CFG = new Map(D.configs.map((c) => [c.id, c]));
    // a model's name wherever the explorer offers it: "Claude Opus 5.5 (API)", "Claude Fable 5.2 (run after the paper)"
    const mName = (m) => m.name + (m.note === "open" ? "" : " (" + m.note + ")");
    const st = { q: D.default.question, m: D.default.model, c: D.default.config, cmp: "" };
    const key = (c) => st.m + "|" + c + "|" + st.q;

    root.textContent = "";
    root.setAttribute("data-mt-ready", "1");

    // controls
    const qSel = h("select", { id: "mt-pe-q" }, D.questions.map((q) =>
      h("option", { value: q.id, text: q.text + " (" + q.category + ")" })));
    const mSel = h("select", { id: "mt-pe-m" }, D.models.map((m) =>
      h("option", { value: m.id, text: mName(m) })));
    const cfgBox = h("div", { class: "mt-pe-cfg", role: "group", "aria-label": "Configuration" });
    const cfgBtn = new Map();
    D.configs.forEach((c) => {
      const b = h("button", { type: "button", class: "mt-cfg-btn", "aria-pressed": "false", "data-c": c.id,
        title: c.id + ": " + c.label, text: c.id });
      b.addEventListener("click", () => { st.c = c.id; if (st.cmp === st.c) st.cmp = ""; render(); });
      cfgBtn.set(c.id, b);
      cfgBox.appendChild(b);
    });
    const cmpSel = h("select", { id: "mt-pe-cmp" }, [h("option", { value: "", text: "nothing: one prompt" })]
      .concat(D.configs.map((c) => h("option", { value: c.id, text: c.id + ": " + c.label }))));
    const presetBox = h("div", { class: "mt-pe-presets", role: "group", "aria-label": "Pairs to compare" },
      [h("span", { class: "mt-k", text: "pairs" })]);
    PRESETS.forEach(([a, b]) => {
      const btn = h("button", { type: "button", class: "mt-chip", "aria-pressed": "false", "data-a": a, "data-b": b,
        text: a + " → " + b, title: "Compare " + a + " (" + CFG.get(a).label + ") with " + b + " (" + CFG.get(b).label + ")" });
      btn.addEventListener("click", () => { st.c = a; st.cmp = b; render(); });
      presetBox.appendChild(btn);
    });
    qSel.value = st.q;
    mSel.value = st.m;
    qSel.addEventListener("change", () => { st.q = qSel.value; render(); });
    mSel.addEventListener("change", () => { st.m = mSel.value; render(); });
    cmpSel.addEventListener("change", () => { st.cmp = cmpSel.value === st.c ? "" : cmpSel.value; render(); });

    const openAll = h("button", { type: "button", class: "mt-btn", text: "Open all parts" });
    const closeAll = h("button", { type: "button", class: "mt-btn", text: "Close all parts" });
    openAll.addEventListener("click", () => root.querySelectorAll("details.mt-block").forEach((d) => { d.open = true; }));
    closeAll.addEventListener("click", () => root.querySelectorAll("details.mt-block").forEach((d) => { d.open = false; }));

    root.appendChild(h("div", { class: "mt-pe-controls" }, [
      h("div", { class: "mt-pe-row" }, [
        h("label", { class: "mt-field", for: "mt-pe-q" }, [h("span", { class: "mt-k", text: "question" }), qSel]),
        h("label", { class: "mt-field", for: "mt-pe-m" }, [h("span", { class: "mt-k", text: "model" }), mSel])
      ]),
      h("div", { class: "mt-pe-row" }, [
        h("div", { class: "mt-field" }, [h("span", { class: "mt-k", text: "configuration" }), cfgBox]),
        h("label", { class: "mt-field", for: "mt-pe-cmp" }, [h("span", { class: "mt-k", text: "compare with" }), cmpSel])
      ]),
      h("div", { class: "mt-pe-row mt-pe-row-end" }, [presetBox, h("div", { class: "mt-pe-tools" }, [openAll, closeAll])])
    ]));
    const live = h("p", { class: "mt-pe-status", "aria-live": "polite" });
    const out = h("div", { class: "mt-pe-out" });
    root.appendChild(live);
    root.appendChild(out);

    function segments(e) {
      const list = [];
      e.s.forEach((x) => list.push({ p: x[0], lab: x[1], ti: x[2], where: "system" }));
      e.u.forEach((x) => list.push({ p: x[0], lab: x[1], ti: x[2], where: "user" }));
      if (typeof e.o === "number") list.push({ p: "observation", lab: "first observation", ti: e.o, where: "observation" });
      return list;
    }
    const tok = (e, n) => (e.k ? " ≈ " + int(n * e.k) + " tokens" : "");

    function bar(e, list, idp) {
      const wrap = h("div", { class: "mt-bar", role: "list", "aria-label": "The parts of the prompt, by characters" });
      ["system", "user", "observation"].forEach((w) => {
        const items = list.filter((s) => s.where === w);
        if (!items.length) return;
        const n = items.reduce((a, s) => a + T[s.ti].length, 0);
        const grp = h("div", { class: "mt-bar-grp mt-bar-" + w });
        grp.style.flexGrow = String(n);
        const row = h("div", { class: "mt-bar-row" });
        items.forEach((s) => {
          const len = T[s.ti].length;
          const part = PART.get(s.p);
          const name = part.label + (s.lab && s.lab !== part.label ? ": " + s.lab : "");
          const seg = h("span", { class: "mt-bar-seg", role: "listitem", tabindex: "0", "data-p": s.p,
            "aria-label": name + ", " + int(len) + " characters" + tok(e, len) + ". Enter opens the text." });
          seg.style.flexGrow = String(len);
          seg.style.background = "var(--cos-p-" + s.p + ")";
          tipOn(seg, () => [name, int(len) + " characters" + tok(e, len),
            w === "observation" ? "sent with the second call" : pct(len / e.c) + " of the first call's characters",
            part.desc]);
          const go = () => openBlock(idp, s);
          seg.addEventListener("click", go);
          seg.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); go(); } });
          row.appendChild(seg);
        });
        grp.appendChild(row);
        grp.appendChild(h("div", { class: "mt-bar-lab", text: WHERE[w] + " · " + int(n) }));
        wrap.appendChild(grp);
      });
      return wrap;
    }

    function legend(e, list, idp) {
      const sums = new Map();
      list.forEach((s) => {
        const r = sums.get(s.p) || { n: 0, first: s };
        r.n += T[s.ti].length;
        sums.set(s.p, r);
      });
      const rows = [];
      D.parts.forEach((p) => {
        const r = sums.get(p.id);
        if (!r) return;
        const btn = h("button", { type: "button", class: "mt-link-btn", text: p.label });
        btn.addEventListener("click", () => openBlock(idp, r.first));
        tipOn(btn, () => [p.label, p.desc]);
        rows.push(h("tr", null, [
          h("td", null, h("span", { class: "mt-partname" }, [
            h("span", { class: "mt-sw", "aria-hidden": "true", style: "background:var(--cos-p-" + p.id + ")" }), btn])),
          h("td", { class: "num", text: int(r.n) }),
          h("td", { class: "num", text: e.k ? "≈ " + int(r.n * e.k) : "–" }),
          h("td", { class: "num mt-c-share", text: p.id === "observation" ? "2nd call" : pct(r.n / e.c) })
        ]));
      });
      rows.push(h("tr", { class: "mt-total" }, [
        h("td", null, ["first call", h("span", { class: "mt-total-more", text: ": system prompt and user message" })]),
        h("td", { class: "num", text: int(e.c) }),
        h("td", { class: "num", text: e.k ? "≈ " + int(e.c * e.k) : "–" }),
        h("td", { class: "num mt-c-share", text: "100%" })
      ]));
      return h("div", { class: "mt-table mt-legend" }, h("table", null, [
        h("thead", null, h("tr", null, [h("th", { text: "part" }), h("th", { class: "num", text: "characters" }),
          h("th", { class: "num", text: "tokens" }), h("th", { class: "num mt-c-share", text: "share" })])),
        h("tbody", null, rows)
      ]));
    }

    function recorded(e, c) {
      const agent = c.charAt(0) === "A";
      const bits = [];
      if (typeof e.it === "number") {
        let s = agent
          ? "Recorded for the whole episode, " + e.n + " calls (each call re-sends the conversation so far): " +
            int(e.it) + " input tokens"
          : "Recorded for this call: " + int(e.it) + " input tokens";
        if (e.cr || e.cw) s += " (" + int(e.cr || 0) + " read from the prompt cache, " + int(e.cw || 0) + " written to it)";
        s += ", " + int(e.ot) + " output tokens" + (e.rt ? " (" + int(e.rt) + " of them reasoning)" : "") + ".";
        bits.push(s);
        bits.push("Value F1 " + Number(e.f1v).toFixed(1) + ", row F1 " + Number(e.f1).toFixed(1) + ".");
      } else {
        bits.push("This model's record of the question holds no token counts.");
      }
      if (e.k) {
        bits.push(e.kf === "call"
          ? "Tokens per part: characters × " + e.k.toFixed(3) + ", this call's recorded input tokens over its characters."
          : "Tokens per part: characters × " + e.k.toFixed(3) + ", the ratio of this model's S5 call on the same " +
            "question (the first call of an episode has no count of its own).");
      }
      return h("p", { class: "mt-rec", text: bits.join(" ") });
    }

    function textBlock(text, obs) {
      const pre = h("pre", { class: "mt-text" + (obs ? " mt-obs" : "") });
      const code = h("code");
      if (!obs) {
        code.textContent = text;
      } else {
        // the observation: kgq's output, then (A2) NOTE lines and the coach's sentence after a blank line
        const cut = text.lastIndexOf("\n\n");
        const tail = cut >= 0 ? text.slice(cut + 2) : "";
        const coach = /^(Next \(|Not yet \()/.test(tail) ? tail : "";
        const body = coach ? text.slice(0, cut) : text;
        body.split("\n").forEach((ln, i) => {
          if (i) code.appendChild(document.createTextNode("\n"));
          const cls = /^NOTE: /.test(ln) ? "mt-l-note" : /^\s*WARNING/.test(ln) ? "mt-l-warn" : "";
          code.appendChild(cls ? h("span", { class: cls, text: ln }) : document.createTextNode(ln));
        });
        if (coach) {
          code.appendChild(document.createTextNode("\n\n"));
          code.appendChild(h("span", { class: "mt-l-coach", title: "The coach of the skill-guided agent (A2)", text: coach }));
        }
      }
      pre.appendChild(code);
      return pre;
    }

    function openBlock(idp, s) {
      const d = document.getElementById(idp + "-" + s.where + "-" + s.i);
      if (!d) return;
      d.open = true;
      d.scrollIntoView({ block: "nearest", behavior: reduced() ? "auto" : "smooth" });
      const sum = d.querySelector("summary");
      if (sum) sum.focus({ preventScroll: true });
    }

    function blocks(e, list, idp, other) {
      const wrap = h("div", { class: "mt-blocks" });
      let cur = "";
      list.forEach((s) => {
        if (s.where !== cur) {
          cur = s.where;
          wrap.appendChild(h("p", { class: "mt-blocks-h" }, [h("b", { text: WHERE[cur] }), " " + WHERE_NOTE[cur]]));
        }
        const text = T[s.ti];
        const part = PART.get(s.p);
        const same = other ? other.has(s.ti) : false;
        const d = h("details", { class: "mt-block" + (same ? " mt-same-block" : ""), id: idp + "-" + s.where + "-" + s.i });
        d.style.setProperty("--mt-c", "var(--cos-p-" + s.p + ")");
        if (!same && text.length <= 1200) d.open = true;
        d.appendChild(h("summary", null, [
          h("span", { class: "mt-sw", "aria-hidden": "true", style: "background:var(--cos-p-" + s.p + ")" }),
          h("span", { class: "mt-block-name", text: part.label }),
          s.lab && s.lab !== part.label ? h("span", { class: "mt-block-sub", text: s.lab }) : null,
          h("span", { class: "mt-block-n", text: int(text.length) + " characters" + tok(e, text.length) }),
          same ? h("span", { class: "mt-same", text: "same text in both" }) : null
        ]));
        d.appendChild(textBlock(text, s.p === "observation"));
        wrap.appendChild(d);
      });
      const agent = typeof e.a === "string";
      const reply = h("details", { class: "mt-block mt-reply", id: idp + "-reply" });
      reply.appendChild(h("summary", null, [
        h("span", { class: "mt-block-name", text: agent ? "first reply" : "reply" }),
        h("span", { class: "mt-block-sub", text: agent ? "read as " + e.a : "the model's query" }),
        h("span", { class: "mt-block-n", text: int(T[e.r].length) + " characters" })
      ]));
      reply.appendChild(textBlock(T[e.r], false));
      wrap.appendChild(h("p", { class: "mt-blocks-h" }, [h("b", { text: agent ? "the model's first reply" : "the model's reply" }),
        agent ? " The episode took " + e.n + " replies; the explorer shows the first call." : " One call, one reply."]));
      wrap.appendChild(reply);
      return wrap;
    }

    function view(c, other, idp) {
      const e = D.calls[key(c)];
      const cfg = CFG.get(c);
      const box = h("section", { class: "mt-view", "aria-label": c + ": " + cfg.label });
      box.appendChild(h("p", { class: "mt-view-h" }, [h("b", { text: c }), " " + cfg.label + " · " + cfg.kind]));
      if (!e) {
        box.appendChild(h("p", { class: "mt-muted", text: "No prompt of this model, configuration and question was logged." }));
        return box;
      }
      const list = segments(e);
      list.forEach((s) => { s.i = list.filter((x) => x.where === s.where).indexOf(s); });
      box.appendChild(bar(e, list, idp));
      box.appendChild(legend(e, list, idp));
      box.appendChild(recorded(e, c));
      box.appendChild(blocks(e, list, idp, other));
      return box;
    }

    function diff(a, b) {
      const ea = D.calls[key(a)], eb = D.calls[key(b)];
      if (!ea || !eb) return null;
      const sum = (e) => {
        const m = new Map();
        segments(e).forEach((s) => { if (s.where !== "observation") m.set(s.p, (m.get(s.p) || 0) + T[s.ti].length); });
        return m;
      };
      const sa = sum(ea), sb = sum(eb);
      const rows = [];
      D.parts.forEach((p) => {
        const x = sa.get(p.id) || 0, y = sb.get(p.id) || 0;
        if (!x && !y) return;
        const d = y - x;
        rows.push(h("tr", null, [
          h("td", null, [h("span", { class: "mt-sw", "aria-hidden": "true", style: "background:var(--cos-p-" + p.id + ")" }), p.label]),
          h("td", { class: "num", text: x ? int(x) : "–" }),
          h("td", { class: "num", text: y ? int(y) : "–" }),
          h("td", { class: "num", text: d === 0 ? "same" : (d > 0 ? "+" : "−") + int(Math.abs(d)) })
        ]));
      });
      rows.push(h("tr", { class: "mt-total" }, [h("td", { text: "first call" }), h("td", { class: "num", text: int(ea.c) }),
        h("td", { class: "num", text: int(eb.c) }),
        h("td", { class: "num", text: (eb.c >= ea.c ? "+" : "−") + int(Math.abs(eb.c - ea.c)) })]));
      return h("div", { class: "mt-table mt-diff" }, h("table", null, [
        h("caption", { text: "Characters per part, " + a + " against " + b }),
        h("thead", null, h("tr", null, [h("th", { text: "part" }), h("th", { class: "num", text: a }),
          h("th", { class: "num", text: b }), h("th", { class: "num", text: "change" })])),
        h("tbody", null, rows)
      ]));
    }

    function render() {
      hideTip();
      qSel.value = st.q;
      mSel.value = st.m;
      cmpSel.value = st.cmp;
      cfgBtn.forEach((b, c) => b.setAttribute("aria-pressed", String(c === st.c)));
      presetBox.querySelectorAll("button").forEach((b) =>
        b.setAttribute("aria-pressed", String(b.getAttribute("data-a") === st.c && b.getAttribute("data-b") === st.cmp)));
      out.textContent = "";
      const m = MODEL.get(st.m);
      const qt = D.questions.find((q) => q.id === st.q);
      if (!st.cmp) {
        out.classList.remove("mt-two-up");
        out.appendChild(view(st.c, null, "mt-pe-v0"));
        live.textContent = mName(m) + ", " + st.c + " (" + CFG.get(st.c).label + "), on: " + qt.text;
        return;
      }
      const ea = D.calls[key(st.c)], eb = D.calls[key(st.cmp)];
      const ta = new Set(ea ? segments(ea).map((s) => s.ti) : []);
      const tb = new Set(eb ? segments(eb).map((s) => s.ti) : []);
      const d = diff(st.c, st.cmp);
      if (d) out.appendChild(d);
      const two = h("div", { class: "mt-two-up" }, [view(st.c, tb, "mt-pe-v0"), view(st.cmp, ta, "mt-pe-v1")]);
      out.appendChild(two);
      live.textContent = mName(m) + ", " + st.c + " against " + st.cmp + ", on: " + qt.text;
    }
    render();
  }

  function initExplorers(SITE) {
    const roots = document.querySelectorAll(".prompt-explorer:not([data-mt-ready])");
    if (!roots.length) return;
    const url = new URL("assets/data/method/prompts.json", SITE);
    fetch(url).then((r) => {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then((D) => {
      roots.forEach((root) => explorer(root, D));
    }).catch((e) => {
      roots.forEach((root) => {
        root.setAttribute("data-mt-ready", "1");
        root.textContent = "";
        root.appendChild(h("p", { class: "mt-muted", text: "The logged prompts could not be loaded (" + e.message +
          "). The S5 prompt of Qwen3.5 27B is shown as text below." }));
      });
    });
  }

  // ── sortable tables ───────────────────────────────────────────────────────────────────────────
  function initSortable() {
    document.querySelectorAll(".mt-sortable table:not([data-mt-ready])").forEach((table) => {
      table.setAttribute("data-mt-ready", "1");
      const ths = Array.from(table.querySelectorAll("thead th"));
      const body = table.tBodies[0];
      if (!body) return;
      ths.forEach((th, col) => {
        const label = th.textContent;
        th.textContent = "";
        const btn = h("button", { type: "button", class: "mt-sort", title: "Sort by " + label }, [label,
          h("span", { class: "mt-sort-ic", "aria-hidden": "true", text: "↕" })]);
        th.appendChild(btn);
        btn.addEventListener("click", () => {
          const dir = th.getAttribute("aria-sort") === "descending" ? "ascending" : "descending";
          ths.forEach((x) => x.removeAttribute("aria-sort"));
          th.setAttribute("aria-sort", dir);
          const rows = Array.from(body.rows);
          const val = (tr) => {
            const td = tr.cells[col];
            const v = td ? (td.getAttribute("data-v") !== null ? td.getAttribute("data-v") : td.textContent) : "";
            const n = Number(v);
            return v !== "" && !Number.isNaN(n) ? n : String(v).toLowerCase();
          };
          rows.sort((a, b) => {
            const x = val(a), y = val(b);
            const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
            return dir === "ascending" ? c : -c;
          });
          rows.forEach((tr) => body.appendChild(tr));
        });
      });
    });
  }

  // ── the aids of A2 as tabs ────────────────────────────────────────────────────────────────────
  function initAids() {
    document.querySelectorAll(".mt-aids:not([data-mt-ready])").forEach((root, n) => {
      root.setAttribute("data-mt-ready", "1");
      const secs = Array.from(root.querySelectorAll(":scope > section.mt-aid"));
      if (secs.length < 2) return;
      const list = h("div", { class: "mt-tabs", role: "tablist", "aria-label": "The aids of the skill-guided agent" });
      const tabs = secs.map((sec, i) => {
        const name = sec.querySelector(".mt-aid-name");
        const label = name ? name.firstChild.textContent.trim() : sec.getAttribute("data-aid");
        const id = "mt-aid-tab-" + n + "-" + i;
        const t = h("button", { type: "button", role: "tab", id: id, "aria-controls": sec.id, text: label });
        sec.setAttribute("role", "tabpanel");
        sec.setAttribute("aria-labelledby", id);
        sec.setAttribute("tabindex", "0");
        t.addEventListener("click", () => pick(i, false));
        t.addEventListener("keydown", (e) => {
          const k = e.key;
          if (k === "ArrowRight" || k === "ArrowLeft" || k === "Home" || k === "End") {
            e.preventDefault();
            const j = k === "Home" ? 0 : k === "End" ? secs.length - 1 :
              (i + (k === "ArrowRight" ? 1 : -1) + secs.length) % secs.length;
            pick(j, true);
          }
        });
        list.appendChild(t);
        return t;
      });
      function pick(i, focus) {
        tabs.forEach((t, j) => {
          t.setAttribute("aria-selected", String(i === j));
          t.setAttribute("tabindex", i === j ? "0" : "-1");
          secs[j].hidden = i !== j;
        });
        if (focus) tabs[i].focus();
      }
      root.insertBefore(list, secs[0]);
      root.classList.add("mt-tabbed");
      pick(0, false);
    });
  }

  // ── tables that stack on narrow screens: each cell carries its column's name (method.css) ──────
  function initStack() {
    document.querySelectorAll(".mt-stack table:not([data-mt-ready])").forEach((t) => {
      t.setAttribute("data-mt-ready", "1");
      const heads = Array.from(t.querySelectorAll("thead th")).map((th) => th.textContent.trim());
      t.querySelectorAll("tbody tr").forEach((tr) => {
        Array.from(tr.children).forEach((cell, i) => {
          if (heads[i]) cell.setAttribute("data-label", heads[i]);
        });
      });
    });
  }

  // ── "Open all steps" ──────────────────────────────────────────────────────────────────────────
  function initExpand() {
    document.querySelectorAll("button[data-mt-expand]:not([data-mt-ready])").forEach((btn) => {
      btn.setAttribute("data-mt-ready", "1");
      const target = document.getElementById(btn.getAttribute("data-mt-expand"));
      if (!target) return;
      const all = () => Array.from(target.querySelectorAll("details.mt-step"));
      const label = () => { btn.textContent = all().every((d) => d.open) ? "Close all steps" : "Open all steps"; };
      btn.hidden = false;
      btn.addEventListener("click", () => {
        const open = !all().every((d) => d.open);
        all().forEach((d) => { d.open = open; });
        label();
      });
      all().forEach((d) => d.addEventListener("toggle", label));
      label();
    });
  }

  // ── the parameter filter ──────────────────────────────────────────────────────────────────────
  function initParams() {
    document.querySelectorAll(".mt-params:not([data-mt-ready])").forEach((root) => {
      root.setAttribute("data-mt-ready", "1");
      const box = root.querySelector(".mt-filter");
      const input = root.querySelector("input[type=search]");
      const count = root.querySelector(".mt-count");
      if (!box || !input) return;
      box.hidden = false;
      const rows = Array.from(root.querySelectorAll("tbody tr"));
      const items = rows.filter((r) => !r.classList.contains("mt-group"));
      const apply = () => {
        const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
        let shown = 0;
        let group = null, groupShown = 0;
        const close = () => { if (group) group.hidden = groupShown === 0; };
        rows.forEach((r) => {
          if (r.classList.contains("mt-group")) {
            close();
            group = r;
            groupShown = 0;
            return;
          }
          const text = (r.textContent + " " + (r.getAttribute("data-group") || "")).toLowerCase();
          const ok = words.every((w) => text.indexOf(w) >= 0);
          r.hidden = !ok;
          if (ok) { shown += 1; groupShown += 1; }
        });
        close();
        if (count) count.textContent = words.length ? shown + " of " + items.length + " parameters" : items.length + " parameters";
      };
      input.addEventListener("input", apply);
      apply();
    });
  }

  // ── start ─────────────────────────────────────────────────────────────────────────────────────
  function init() {
    const any = document.querySelector(".prompt-explorer, .mt-sortable, .mt-aids, .mt-params, .mt-stack, " +
      "button[data-mt-expand]");
    if (!any) return;
    initExplorers(siteRoot());
    initSortable();
    initAids();
    initStack();
    initExpand();
    initParams();
  }
  if (window.document$ && typeof window.document$.subscribe === "function") window.document$.subscribe(init);
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
