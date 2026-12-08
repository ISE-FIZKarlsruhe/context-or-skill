/* Query interface (docs/ui.md): sends a question to a running instance of the service (POST /ask)
   and shows the answer, the SPARQL query, its rows, the agent's episode and the retrieved context.
   The service URL is kept in this browser only (localStorage), default http://localhost:8000. */
(function () {
  "use strict";

  const DEFAULT_BASE = "http://localhost:8000";
  const ENDPOINT_UI = "https://nfdi.fiz-karlsruhe.de/matwerk/sparql";
  const STORE_KEY = "cos.serviceBase";
  const PROVIDERS = { ollama: "Ollama (local)", openai: "OpenAI", gemini: "Google Gemini",
                      anthropic: "Anthropic", huggingface: "Hugging Face" };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
                                    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function loadBase() {
    try { return localStorage.getItem(STORE_KEY) || DEFAULT_BASE; } catch (e) { return DEFAULT_BASE; }
  }
  function saveBase(v) {
    try { localStorage.setItem(STORE_KEY, v); } catch (e) { /* private mode: keep it for this visit */ }
  }
  function base() { return ($("qi-base").value || DEFAULT_BASE).trim().replace(/\/+$/, ""); }

  // An episode without a FINAL the program accepted (a result's forced_final, a record's ff): after the tenth action
  // the program asked once for FINAL and took the query of that last reply as the answer, without running it; when
  // that reply held none, the last query that returned rows, or else the last query run (app/agent.py). Either
  // argument is undefined when the episode's trace is not at hand.
  function forcedNote(wroteFinal, lastHeldQuery) {
    const s = wroteFinal === undefined ? " · no FINAL accepted"
      : (wroteFinal ? " · ended without a FINAL the program accepted" : " · ended without writing FINAL");
    if (lastHeldQuery === true) return s + ": the answer is the query of its last reply, not run";
    if (lastHeldQuery === false) return s + ": the answer is the last query that returned rows, or else the last query run";
    return s + ": the answer is the query of its last reply, not run (when that reply holds none, the last query " +
      "that returned rows, else the last query run)";
  }

  // why a fetch failed, in terms a reader can act on
  function explain(err, url) {
    const msg = String(err && err.message || err);
    if (location.protocol === "https:" && url.startsWith("http:") &&
        !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/.test(url)) {
      return "this page is served over HTTPS, so the browser only reaches a service over HTTPS or on localhost";
    }
    if (/Failed to fetch|NetworkError|Load failed/i.test(msg)) {
      return "no service answered at " + url + " (is it running? did the browser block the request?)";
    }
    return msg;
  }

  function setStatus(text, kind) {
    const el = $("qi-status");
    el.textContent = text;
    el.dataset.kind = kind || "";
  }

  // ── service: health, configurations, models ───────────────────────────────────────────────
  async function connect() {
    const url = base();
    saveBase(url);
    const h = $("qi-health");
    h.dataset.kind = "";
    h.textContent = "connecting …";
    try {
      const r = await fetch(url + "/health");
      const d = await r.json();
      const st = d.status || (r.ok ? "ok" : "error");
      h.dataset.kind = st;
      const idx = typeof d.index === "object" ? "index built" : "index " + d.index;
      h.textContent = st + " · " + (d.provider || "?") + " · " + (d.model || "?") +
                      " · default " + (d.default_config || "?") + " · " + idx;
      if (d.problems && d.problems.length) h.title = d.problems.join("\n");
      await Promise.all([loadModels(url), loadConfigs(url)]);
      return true;
    } catch (e) {
      h.dataset.kind = "error";
      h.textContent = "not reachable: " + explain(e, url);
      return false;
    }
  }

  async function loadConfigs(url) {
    try {
      const d = await (await fetch(url + "/configs")).json();
      const sel = $("qi-config");
      const keep = sel.value;
      const opt0 = sel.options[0];
      opt0.textContent = "service default (" + d.default + ")";
      // the service's own list and names; "custom" belongs to the earlier interface, not to this page
      const known = new Set(Array.from(sel.options).map((o) => o.value));
      for (const c of d.configs || []) {
        if (c.id === "custom" || known.has(c.id)) continue;
        sel.add(new Option(c.id + " · " + c.name, c.id));
      }
      sel.value = keep;
    } catch (e) { /* keep the static list */ }
  }

  async function loadModels(url) {
    const sel = $("qi-model");
    try {
      const d = await (await fetch(url + "/models")).json();
      sel.innerHTML = "";
      sel.add(new Option("service default", ""));
      const groups = {};
      for (const m of d.models || []) (groups[m.provider] = groups[m.provider] || []).push(m);
      for (const [p, list] of Object.entries(groups)) {
        const g = document.createElement("optgroup");
        g.label = PROVIDERS[p] || p;
        for (const m of list) {
          const o = new Option(m.model + (m.active ? " (active)" : "") + (m.available ? "" : " (no API key)"),
                               p + "|" + m.model);
          o.disabled = !m.available;
          g.appendChild(o);
        }
        sel.appendChild(g);
      }
    } catch (e) { /* keep "service default" */ }
  }

  // ── rendering ───────────────────────────────────────────────────────────────────────────────
  const KW = /\b(SELECT|DISTINCT|ASK|CONSTRUCT|DESCRIBE|WHERE|FROM|NAMED|OPTIONAL|FILTER|UNION|MINUS|GRAPH|SERVICE|BIND|VALUES|LIMIT|OFFSET|ORDER\s+BY|GROUP\s+BY|HAVING|PREFIX|BASE|AS|NOT\s+EXISTS|EXISTS|COUNT|SAMPLE|GROUP_CONCAT|CONTAINS|LCASE|STR|LANG|REGEX)\b/g;

  function highlight(q) {
    const keep = [];
    const stash = (cls) => (m) => { keep.push('<span class="' + cls + '">' + m + "</span>"); return "\u0000" + (keep.length - 1) + "\u0000"; };
    // only &, < and > escaped: the quotes must stay for the string pattern (the text goes into <code>)
    let s = String(q ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    s = s.replace(/&lt;[^&\s]*?&gt;/g, stash("qi-iri"))                       // IRIs first: '#' inside them
         .replace(/#[^\n]*/g, stash("qi-cmt"))
         .replace(/"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'/g, stash("qi-str"))
         .replace(/[?$][A-Za-z_]\w*/g, stash("qi-var"))
         .replace(/\b[A-Za-z][\w-]*:[A-Za-z_][\w.-]*\b/g, stash("qi-pfx"))
         .replace(KW, stash("qi-kw"));
    for (let i = 0; i < 3; i++) s = s.replace(/\u0000(\d+)\u0000/g, (_, n) => keep[+n]);
    return s;
  }

  function cell(b) {
    if (!b) return "";
    const v = esc(b.value);
    return b.type === "uri" ? '<a href="' + v + '" target="_blank" rel="noopener">' + v + "</a>" : v;
  }

  function renderResults(res, err) {
    const out = $("qi-results");
    const n = $("qi-rowcount");
    n.textContent = "";
    if (err) { out.innerHTML = '<p class="qi-note qi-note--error">The query failed: ' + esc(err) + "</p>"; return; }
    const vars = res && res.head && res.head.vars;
    const rows = res && res.results && res.results.bindings;
    if (!Array.isArray(vars) || !Array.isArray(rows)) {
      out.innerHTML = '<p class="qi-note">The query was not run.</p>';
      return;
    }
    n.textContent = rows.length + (rows.length === 1 ? " row" : " rows");
    if (!rows.length) { out.innerHTML = '<p class="qi-note">The query returned no rows.</p>'; return; }
    out.innerHTML = '<div class="qi-table"><table><thead><tr>' + vars.map((v) => "<th>" + esc(v) + "</th>").join("") +
      "</tr></thead><tbody>" + rows.map((r) => "<tr>" + vars.map((v) => "<td>" + cell(r[v]) + "</td>").join("") + "</tr>").join("") +
      "</tbody></table></div>";
  }

  function renderEpisode(agent) {
    const block = $("qi-episode-block");
    $("qi-player").textContent = "";
    $("qi-episode").hidden = false;
    if (!agent) { block.hidden = true; return; }
    block.hidden = false;
    const calls = Object.entries(agent.tool_calls || {}).map(([a, k]) => a + " " + k).join(", ");
    const trace = agent.trace || [];
    const last = trace.length ? trace[trace.length - 1] : null;
    $("qi-episode-sum").textContent = (agent.steps || 0) + " replies" + (calls ? " · " + calls : "") +
      (agent.gate_pushbacks ? " · " + agent.gate_pushbacks + " sent back" : "") +
      (agent.forced_final ? forcedNote(last ? trace.some((t) => t.action === "FINAL") : undefined,
                                       last ? !!last.query : undefined) : "");
    const list = $("qi-episode");
    if (!trace.length) {
      list.innerHTML = '<li class="qi-note">Tick "show the agent\'s episode" to see its actions.</li>';
      return;
    }
    list.innerHTML = trace.map((t) => {
      const arg = t.query ? '<pre class="qi-code qi-code--small"><code>' + highlight(t.query) + "</code></pre>"
                          : (t.arg ? ' <span class="qi-arg">' + esc(t.arg) + "</span>" : "");
      const gate = t.gate ? ' <span class="qi-gate">sent back: ' + esc(t.gate) + "</span>" : "";
      const obs = t.observation ? '<div class="qi-obs">' + esc(t.observation) + "</div>" : "";
      return '<li><span class="qi-act">' + esc(t.action || "?") + "</span>" + (t.query ? "" : arg) + gate +
             (t.query ? arg : "") + obs + "</li>";
    }).join("");
  }

  function renderContext(terms, examples) {
    $("qi-terms-n").textContent = terms.length ? "(" + terms.length + ")" : "";
    $("qi-terms").innerHTML = terms.length
      ? '<ul class="qi-terms">' + terms.map((t) => "<li><b>" + esc(t.label || t.curie || t.iri) + "</b> " +
          '<span class="qi-kind">' + esc(t.kind || "") + "</span> " + '<code>' + esc(t.curie || t.iri || "") + "</code>" +
          (t.definition ? '<div class="qi-def">' + esc(t.definition) + "</div>" : "") + "</li>").join("") + "</ul>"
      : '<p class="qi-note">None: this configuration retrieves no ontology elements.</p>';
    $("qi-ex-n").textContent = examples.length ? "(" + examples.length + ")" : "";
    $("qi-examples").innerHTML = examples.length
      ? examples.map((x) => '<div class="qi-example"><p>' + esc(x.question) + '</p><pre class="qi-code qi-code--small"><code>' +
          highlight(x.sparql || "") + "</code></pre></div>").join("")
      : '<p class="qi-note">None: this configuration retrieves no SPARQL query examples.</p>';
  }

  function renderValidation(v) {
    const el = $("qi-validation");
    if (!v || v.ok) { el.innerHTML = v ? '<p class="qi-note qi-note--ok">Read-only, parses, prefixes declared.</p>' : ""; return; }
    el.innerHTML = '<p class="qi-note qi-note--error">Not valid:</p><ul>' +
      (v.issues || []).map((i) => "<li>" + esc(i) + "</li>").join("") + "</ul>";
  }

  // ── ask ─────────────────────────────────────────────────────────────────────────────────────
  let running = false;
  async function ask(ev) {
    if (ev) ev.preventDefault();
    if (running) return;
    const question = $("qi-question").value.trim();
    if (!question) { setStatus("Enter a question first.", "error"); $("qi-question").focus(); return; }
    const url = base();
    saveBase(url);
    const payload = { question, execute: $("qi-execute").checked, include_trace: $("qi-trace").checked };
    if ($("qi-config").value) payload.config = $("qi-config").value;
    if ($("qi-model").value) payload.model = $("qi-model").value;

    running = true;
    $("qi-run").disabled = true;
    const t0 = performance.now();
    const tick = setInterval(() => setStatus("Waiting for the service … " + Math.round((performance.now() - t0) / 1000) + " s", "busy"), 500);
    try {
      const r = await fetch(url + "/ask", { method: "POST", headers: { "Content-Type": "application/json" },
                                            body: JSON.stringify(payload) });
      const text = await r.text();
      let d;
      try { d = JSON.parse(text); } catch (e) { throw new Error("HTTP " + r.status + ": " + text.slice(0, 300)); }
      if (!r.ok) throw new Error("HTTP " + r.status + ": " + (d.detail || text).toString().slice(0, 400));
      const secs = ((performance.now() - t0) / 1000).toFixed(1);

      $("qi-out").hidden = false;
      $("qi-meta").textContent = "configuration " + (d.config || "?") + " · model " + (payload.model || "service default") +
                                  " · " + secs + " s";
      $("qi-answer").innerHTML = d.answer ? esc(d.answer).replace(/\n/g, "<br>")
        : '<span class="qi-note">' + esc(d.answer_error || d.execution_error || "No answer: the query was not run.") + "</span>";
      $("qi-sparql").innerHTML = d.sparql ? highlight(d.sparql) : '<span class="qi-note">No query.</span>';
      const open = $("qi-open");
      if (d.sparql) { open.href = ENDPOINT_UI + "?query=" + encodeURIComponent(d.sparql); open.removeAttribute("aria-disabled"); }
      else { open.removeAttribute("href"); open.setAttribute("aria-disabled", "true"); }
      $("qi-copy").onclick = () => navigator.clipboard.writeText(d.sparql || "").then(
        () => { $("qi-copy").textContent = "Copied"; setTimeout(() => { $("qi-copy").textContent = "Copy"; }, 1500); },
        () => { $("qi-copy").textContent = "Copy failed"; });
      renderValidation(d.validation);
      renderResults(d.results, d.sparql ? d.execution_error : null);
      renderEpisode(d.agent);
      renderContext(d.retrieved_terms || [], d.retrieved_examples || []);
      setStatus("Answered in " + secs + " s.", "ok");
      $("qi-out").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) {
      setStatus("Failed: " + explain(e, url), "error");
    } finally {
      clearInterval(tick);
      running = false;
      $("qi-run").disabled = false;
    }
  }

  // ── replay: the evaluation's records, as scripts/build_site_explorer.py writes them ───────────────
  // (docs/assets/data/explore: index.json, records/<model>.json; the episodes are drawn by explore.js)
  const OUT_KIND = ["ok", "warn", "warn", "error"];
  const USES_EXAMPLES = new Set(["S2", "S4", "S5", "A1", "A2"]);
  const USES_TERMS = new Set(["S1", "S4", "S5", "A1", "A2"]);
  let IDX = null;
  let idxLoading = null;
  const cache = {};

  function siteRoot() {
    try {
      const c = JSON.parse(document.getElementById("__config").textContent);
      return new URL((c.base || ".") + "/", location.href);
    } catch (e) { return new URL("../", location.href); }
  }
  function data(path) {
    if (!cache[path]) {
      cache[path] = fetch(new URL("assets/data/explore/" + path, siteRoot())).then((r) => {
        if (!r.ok) throw new Error("HTTP " + r.status + " for " + path);
        return r.json();
      });
      cache[path].catch(() => { delete cache[path]; });
    }
    return cache[path];
  }
  const fmtS = (s) => (s == null ? "–" : s < 10 ? Number(s).toFixed(1) : String(Math.round(s)));
  const f1 = (x) => (x == null ? "–" : Number(x).toFixed(1));
  const cfgLabel = (c) => { const x = IDX && IDX.configs.find((k) => k.id === c); return x ? x.label : ""; };

  function loadIndex() {
    if (IDX) return Promise.resolve(IDX);
    if (idxLoading) return idxLoading;
    idxLoading = data("index.json").then((idx) => {
      IDX = idx;
      const sel = $("qr-question");
      sel.textContent = "";
      for (const cls of idx.classes) {
        const g = document.createElement("optgroup");
        g.label = cls;
        for (const q of idx.questions.filter((x) => x.cls === cls)) g.appendChild(new Option(q.q, q.id));
        sel.appendChild(g);
      }
      const ms = $("qr-model");
      ms.textContent = "";
      const groups = [["open", "open-weight models, on one GPU"], ["api", "over an API"], ["later", "added after the paper"]];
      for (const [gk, gl] of groups) {
        const list = idx.models.filter((m) => m.group === gk);
        if (!list.length) continue;
        const og = document.createElement("optgroup");
        og.label = gl;
        list.forEach((m) => og.appendChild(new Option(m.name, m.id)));
        ms.appendChild(og);
      }
      ms.value = "qwen3.5:27b";
      sel.value = idx.questions.some((q) => q.id === "cq_gq20_2") ? "cq_gq20_2" : idx.questions[0].id;
      showQInfo();
      return idx;
    }).catch((e) => {
      idxLoading = null;
      $("qr-question").innerHTML = '<option value="">the records could not be loaded</option>';
      throw e;
    });
    return idxLoading;
  }

  function showQInfo() {
    const q = IDX && IDX.questions.find((x) => x.id === $("qr-question").value);
    $("qr-qinfo").textContent = q ? q.id + " · " + q.cls + (q.hops ? " · " + q.hops + (q.hops === 1 ? " hop" : " hops") : "") +
      " · the gold answer has " + (q.grows == null ? "?" : q.grows) + (q.grows === 1 ? " row" : " rows") : "";
  }

  async function replay() {
    if (running) return;
    let idx;
    try { idx = await loadIndex(); } catch (e) { setStatus("The records could not be loaded: " + e.message, "error"); return; }
    const qid = $("qr-question").value, c = $("qr-config").value, m = $("qr-model").value;
    const model = idx.models.find((x) => x.id === m);
    const q = idx.questions.find((x) => x.id === qid);
    if (!model || !q) { setStatus("Choose a question and a model.", "error"); return; }
    setStatus("Loading the record …", "busy");
    let R;
    try { R = await data("records/" + model.slug + ".json"); } catch (e) { setStatus("Failed: " + e.message, "error"); return; }
    const rec = R.records && R.records[qid] && R.records[qid][c];
    if (!rec) { setStatus("No record of " + model.name + " for this question in " + c + ".", "error"); return; }
    const agent = c === "A1" || c === "A2";
    const later = model.group === "later";
    showQInfo();

    $("qi-out").hidden = false;
    const tok = (rec.ti || 0) + (rec.to || 0);
    $("qi-meta").textContent = "Recorded answer · " + c + " " + cfgLabel(c) + " · " + model.name +
      (later ? " (run after the paper)" : "") + " · " + fmtS(rec.s) + " s and " + tok.toLocaleString("en") + " tokens" +
      (rec.usd != null ? " (" + (100 * rec.usd).toFixed(1) + " US cents)" : "") +
      (agent && rec.n ? " · " + rec.n + (rec.n === 1 ? " reply" : " replies") : "");

    const outcome = idx.outcomes[rec.o] || "";
    $("qi-answer").innerHTML =
      '<p class="qi-q">' + esc(q.q) + "</p>" +
      '<p><span class="qi-tag" data-kind="' + OUT_KIND[rec.o] + '">' + esc(outcome) + "</span> value F1 <b>" + f1(rec.v) +
      "</b> · row F1 <b>" + f1(rec.r) + "</b></p>" +
      '<p><b>Gold answer</b> (' + (q.grows == null ? "?" : q.grows) + (q.grows === 1 ? " row" : " rows") + "): " +
      (q.gans && q.gans.length ? q.gans.map((v) => '<span class="qi-val">' + esc(v) + "</span>").join(" ") : "–") +
      (q.grows > (q.gans || []).length ? " …" : "") + "</p>" +
      '<p class="qi-note">The records keep the query and its scores against the gold answer; the answer sentence the ' +
      "service writes from the rows is not recorded.</p>";

    $("qi-sparql").innerHTML = rec.q ? highlight(rec.q) : '<span class="qi-note">No query.</span>';
    const open = $("qi-open");
    if (rec.q) { open.href = ENDPOINT_UI + "?query=" + encodeURIComponent(rec.q); open.removeAttribute("aria-disabled"); }
    else { open.removeAttribute("href"); open.setAttribute("aria-disabled", "true"); }
    $("qi-copy").onclick = () => navigator.clipboard.writeText(rec.q || "").then(
      () => { $("qi-copy").textContent = "Copied"; setTimeout(() => { $("qi-copy").textContent = "Copy"; }, 1500); },
      () => { $("qi-copy").textContent = "Copy failed"; });
    $("qi-validation").innerHTML =
      (rec.val ? '<p class="qi-note qi-note--ok">Read-only, parses, prefixes declared.</p>'
               : '<p class="qi-note qi-note--error">Not a valid read-only query.</p>') +
      (rec.unk ? '<p class="qi-note qi-note--warn">The query uses IRIs that the graph does not contain.</p>' : "") +
      (rec.err ? '<p class="qi-note qi-note--error">The endpoint answered: ' + esc(rec.err) + "</p>" : "");

    const fr = rec.fr;
    $("qi-rowcount").textContent = agent && fr && fr.rows != null
      ? "the agent's last run of it: " + fr.rows + (fr.rows === 1 ? " row" : " rows")
      : (rec.rows ? "returned rows" : "returned no rows");
    $("qi-results").innerHTML =
      '<p class="qi-note">The records do not keep the rows. <i>Run on the endpoint</i> shows what the query returns on the ' +
      "live graph today; the gold query below gave the gold answer on release v2.2.1.</p>" +
      '<details class="qi-details"><summary>The gold query</summary><pre class="qi-code qi-code--small"><code>' +
      highlight(q.gold || "") + "</code></pre></details>";

    const block = $("qi-episode-block");
    $("qi-episode").hidden = true;
    $("qi-episode").textContent = "";
    $("qi-player").textContent = "";
    if (agent) {
      block.hidden = false;
      const acts = Object.entries(rec.acts || {}).map(([a, k]) => a + " " + k).join(" · ");
      $("qi-episode-sum").textContent = (rec.n || 0) + (rec.n === 1 ? " reply" : " replies") + (acts ? " · " + acts : "") +
        (rec.ff ? forcedNote(!!(rec.acts && rec.acts.FINAL), !!rec.ffl) : "");
      const p = document.createElement("div");
      p.className = "episode-player";
      p.setAttribute("data-model", m);
      p.setAttribute("data-config", c);
      p.setAttribute("data-question", qid);
      p.textContent = "The episode needs the explorer's script.";
      $("qi-player").appendChild(p);
      document.dispatchEvent(new Event("cos:players"));
    } else {
      block.hidden = true;
    }

    $("qi-terms-n").textContent = "";
    $("qi-terms").innerHTML = USES_TERMS.has(c)
      ? '<p class="qi-note">Retrieved for this configuration, but not kept in the records.</p>'
      : '<p class="qi-note">None: this configuration retrieves no ontology elements.</p>';
    const ex = USES_EXAMPLES.has(c) ? (q.ex || []) : [];
    $("qi-ex-n").textContent = ex.length ? "(" + ex.length + ")" : "";
    $("qi-examples").innerHTML = ex.length
      ? '<p class="qi-note">Published queries ' + ex.map((x) => "<code>" + esc(x) + "</code>").join(", ") +
        (q.src ? "; the question was derived from <code>" + esc(q.src) + "</code>, which is " + (q.srcret ? "" : "not ") +
                 "among them." : ".") + "</p>"
      : '<p class="qi-note">None: this configuration retrieves no SPARQL query examples.</p>';

    setStatus("Replayed the record of " + model.name + " in " + c + ".", "ok");
    $("qi-out").scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  function mode() {
    const r = document.querySelector('input[name="qi-mode"]:checked');
    return r ? r.value : "service";
  }
  function setMode(m) {
    const r = document.querySelector('input[name="qi-mode"][value="' + m + '"]');
    if (r) r.checked = true;
    $("qi-svc-part").hidden = m !== "service";
    $("qi-rep-part").hidden = m !== "replay";
    $("qi-run").textContent = m === "replay" ? "Replay" : "Ask";
    if (m === "replay") loadIndex().catch(() => setStatus("The records could not be loaded.", "error"));
  }

  function init() {
    const form = $("qi-form");
    if (!form || form.dataset.ready) return;
    form.dataset.ready = "1";
    $("qi-base").value = loadBase();
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (mode() === "replay") replay(); else ask(e);
    });
    let connected = false;
    document.querySelectorAll('input[name="qi-mode"]').forEach((r) => r.addEventListener("change", () => {
      setStatus("", "");
      setMode(mode());
      if (mode() === "service" && !connected) connect().then((ok) => { connected = ok; });
    }));
    $("qr-question").addEventListener("change", showQInfo);
    $("qi-connect").addEventListener("click", () => connect().then((ok) => { if (ok) setMode("service"); }));
    $("qi-base").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); connect(); } });
    $("qi-question").addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") ask(e);
    });
    document.querySelectorAll(".qi-link").forEach((b) => b.addEventListener("click", () => {
      $("qi-question").value = b.dataset.q;
      $("qi-question").focus();
    }));
    // Served by a local deployment (the docs container, mkdocs serve), the page connects to the service at once.
    // On the public site it starts in replay and reaches out to a service only when the reader asks for one, so
    // that no visitor's browser probes their own computer unasked.
    const local = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
    if (local) {
      connect().then((ok) => {
        if (ok || mode() === "replay") return;
        setMode("replay");
        setStatus("No service answered at " + base() + ", so the page replays the evaluation's records. Start a " +
                  "service and choose “your service” to ask your own questions.", "");
      });
    } else {
      setMode("replay");
      setStatus("Replaying the evaluation's records. To ask your own questions, start a service, choose " +
                "“your service” and press Connect.", "");
    }
  }

  if (typeof document$ !== "undefined") document$.subscribe(init);
  else document.addEventListener("DOMContentLoaded", init);
})();
