const API_BASE = "http://localhost:8000";
const SPARQL_UI_BASE = "https://nfdi.fiz-karlsruhe.de/matwerk/sparql";

let isRunning = false;

// ── Provider metadata ──────────────────────────────────────────
const PROVIDER_META = {
  ollama:      { emoji: "🦙", label: "Ollama (local)",    color: "#059669", hint: "Local — no API key needed" },
  openai:      { emoji: "🤖", label: "OpenAI",            color: "#2563eb", hint: "Requires OPENAI_API_KEY in .env" },
  gemini:      { emoji: "✨", label: "Google Gemini",     color: "#7c3aed", hint: "Requires GEMINI_API_KEY in .env" },
  anthropic:   { emoji: "🧠", label: "Anthropic Claude",  color: "#d97706", hint: "Requires ANTHROPIC_API_KEY in .env" },
  huggingface: { emoji: "🤗", label: "HuggingFace",       color: "#e11d48", hint: "Requires HF_API_KEY in .env" },
};

// ── Utilities ──────────────────────────────────────────────────
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// ── Status bar ─────────────────────────────────────────────────
function setStatus(message, kind = "idle") {
  const el  = document.getElementById("statusText");
  const dot = document.getElementById("statusDot");
  if (!el) return;
  el.textContent  = message;
  el.dataset.kind = kind;
  if (dot) {
    dot.style.background =
      kind === "success" ? "var(--qa-success)" :
      kind === "error"   ? "var(--qa-error)"   :
      kind === "info"    ? "var(--qa-info)"     : "var(--qa-text-muted)";
    dot.classList.toggle("qa-status-dot--pulse", kind === "info");
  }
}

// ── SPARQL syntax highlighter ──────────────────────────────────
const KW_RE = /\b(SELECT|DISTINCT|REDUCED|ASK|CONSTRUCT|DESCRIBE|WHERE|FROM|NAMED|OPTIONAL|FILTER|UNION|MINUS|GRAPH|SERVICE|BIND|VALUES|LIMIT|OFFSET|ORDER\s+BY|GROUP\s+BY|HAVING|PREFIX|BASE|AS|NOT\s+EXISTS|EXISTS|a)\b/gi;

function highlightSparql(raw) {
  const safe = raw.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  // Stash IRI references <...> before any other replacement so the # inside
  // namespace URIs (e.g. rdf-schema#) is never mistaken for a comment marker.
  const iris = [];
  let s = safe.replace(/(&lt;[^&\n]+?&gt;)/g, (m) => {
    iris.push(m);
    return `\x00IRI${iris.length - 1}\x00`;
  });

  s = s
    .replace(/(#[^\n]*)/g,                                  '<span class="qa-cmt">$1</span>')
    .replace(/("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')/g,     '<span class="qa-str">$1</span>')
    .replace(/\b([A-Za-z_][\w-]*:[A-Za-z_][\w.-]*)\b/g,    '<span class="qa-pfx">$&</span>')
    .replace(/([?$][A-Za-z_]\w*)/g,                         '<span class="qa-var">$1</span>')
    .replace(KW_RE,                                         '<span class="qa-kw">$&</span>');

  // Restore IRI references as highlighted spans
  return s.replace(/\x00IRI(\d+)\x00/g, (_, i) =>
    `<span class="qa-pfx">${iris[+i]}</span>`
  );
}

// ── Render: Answer ─────────────────────────────────────────────
function renderAnswer(answer, provider) {
  const card   = document.getElementById("answerCard");
  const el     = document.getElementById("answer");
  const badge  = document.getElementById("answerBadge");
  if (!card || !el) return;

  if (!answer) {
    card.style.display = "none";
    return;
  }

  card.style.display = "";
  el.textContent = answer;

  if (badge && provider) {
    const meta = PROVIDER_META[provider] || { emoji: "⚙", label: provider, color: "#64748b" };
    badge.textContent  = `${meta.emoji} ${meta.label}`;
    badge.style.setProperty("--badge-color", meta.color);
    badge.className = "qa-provider-badge";
  }
}

// ── Render: SPARQL ─────────────────────────────────────────────
function renderSparql(sparql) {
  const codeEl  = document.getElementById("sparql");
  const copyBtn = document.getElementById("copyBtn");
  const openBtn = document.getElementById("openSparqlBtn");

  if (codeEl) {
    codeEl.innerHTML = sparql
      ? highlightSparql(sparql)
      : '<span style="color:var(--qa-text-muted)">No SPARQL generated.</span>';
  }

  if (copyBtn) {
    copyBtn.onclick = () => {
      navigator.clipboard.writeText(sparql).then(() => {
        copyBtn.textContent = "✔ Copied!";
        setTimeout(() => { copyBtn.textContent = "📋 Copy"; }, 1800);
      }).catch(() => { copyBtn.textContent = "Copy failed"; });
    };
  }

  if (openBtn) {
    const hasQuery = sparql && sparql.trim();
    openBtn.disabled = !hasQuery;
    openBtn.onclick = hasQuery
      ? () => window.open(`${SPARQL_UI_BASE}?query=${encodeURIComponent(sparql)}`, "_blank", "noopener,noreferrer")
      : null;
  }
}

// ── Render: Validation ─────────────────────────────────────────
function renderValidation(validation) {
  const badge = document.getElementById("validationBadge");
  const body  = document.getElementById("validation");
  if (!badge || !body) return;

  const ok     = !!validation?.ok;
  const issues = validation?.issues ?? [];
  badge.className   = ok ? "qa-badge--valid" : "qa-badge--invalid";
  badge.textContent = ok ? "✔ Valid" : "✘ Invalid";

  if (ok) {
    body.innerHTML = '<p class="qa-valid-msg">All checks passed.</p>';
  } else if (issues.length) {
    body.innerHTML = `<ul class="qa-issues-list">${
      issues.map(i => `<li><span>⚠</span> ${escapeHtml(i)}</li>`).join("")
    }</ul>`;
  } else {
    body.innerHTML = '<p class="qa-empty-msg">No specific issues reported.</p>';
  }
}

// ── Render: Ontology terms ─────────────────────────────────────
function renderTerms(terms) {
  const el    = document.getElementById("terms");
  const badge = document.getElementById("termsBadge");
  if (!el) return;
  if (badge) badge.textContent = terms.length;
  if (!terms.length) {
    el.innerHTML = '<p class="qa-empty-msg">No ontology terms retrieved.</p>';
    return;
  }
  el.innerHTML = `<div class="qa-terms-grid">${
    terms.map(t => {
      const title = escapeHtml(t.definition || t.iri || "");
      const kind  = escapeHtml(t.kind || "term");
      const label = escapeHtml(t.label || t.curie || t.iri || "?");
      const score = t.score != null ? `<span class="qa-term-chip__score">${Number(t.score).toFixed(2)}</span>` : "";
      return `<span class="qa-term-chip" title="${title}">
        <span class="qa-term-chip__kind">${kind}</span>${label}${score}
      </span>`;
    }).join("")
  }</div>`;
}

// ── Render: Retrieved examples ─────────────────────────────────
function renderExamples(examples) {
  const el    = document.getElementById("examples");
  const badge = document.getElementById("examplesBadge");
  if (!el) return;
  if (badge) badge.textContent = examples.length;
  if (!examples.length) {
    el.innerHTML = '<p class="qa-empty-msg">No examples retrieved.</p>';
    return;
  }
  el.innerHTML = `<div class="qa-examples-list">${
    examples.map(ex => {
      const meta = ex.score != null
        ? `<div class="qa-example-card__meta">Similarity: ${Number(ex.score).toFixed(3)}</div>` : "";
      return `<div class="qa-example-card">
        <div class="qa-example-card__question">💬 ${escapeHtml(ex.question || "")}</div>
        <pre class="qa-example-card__sparql">${escapeHtml(ex.sparql || "")}</pre>
        ${meta}
      </div>`;
    }).join("")
  }</div>`;
}

// ── Render: Results ────────────────────────────────────────────
function renderResults(results) {
  const el    = document.getElementById("results");
  const badge = document.getElementById("resultsBadge");
  if (!el) return;

  const isEmpty = !results ||
    (typeof results === "object" && !Array.isArray(results) && !Object.keys(results).length);

  if (isEmpty) {
    el.innerHTML = '<p class="qa-empty-msg">No results — query was not executed or returned no data.</p>';
    if (badge) badge.textContent = "0";
    return;
  }

  const bindings = results?.results?.bindings;
  const vars     = results?.head?.vars;

  if (Array.isArray(bindings) && Array.isArray(vars)) {
    if (badge) badge.textContent = bindings.length;
    if (!bindings.length) {
      el.innerHTML = '<p class="qa-empty-msg">Query returned 0 rows.</p>';
      return;
    }
    const ths = vars.map(v => `<th>${escapeHtml(v)}</th>`).join("");
    const trs = bindings.map(row =>
      `<tr>${vars.map(v => `<td>${escapeHtml(row[v]?.value ?? "")}</td>`).join("")}</tr>`
    ).join("");
    el.innerHTML = `<div class="qa-results-wrap">
      <table class="qa-results-table">
        <thead><tr>${ths}</tr></thead>
        <tbody>${trs}</tbody>
      </table>
    </div>`;
    return;
  }

  if (badge) badge.textContent = "";
  el.innerHTML = `<pre class="qa-code" style="margin:0">${escapeHtml(JSON.stringify(results, null, 2))}</pre>`;
}

// ── Clear outputs ──────────────────────────────────────────────
function clearOutputs() {
  const section = document.getElementById("outputSection");
  if (section) section.style.display = "none";
  const answerCard = document.getElementById("answerCard");
  if (answerCard) answerCard.style.display = "none";
  ["sparql", "validation", "terms", "examples", "results", "answer"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = "";
  });
  const openBtn = document.getElementById("openSparqlBtn");
  if (openBtn) { openBtn.disabled = true; openBtn.onclick = null; }
}

// ── Load models ────────────────────────────────────────────────
async function loadModels() {
  const sel  = document.getElementById("model");
  const hint = document.getElementById("modelHint");
  if (!sel) return;
  sel.innerHTML = '<option value="">⏳ Loading…</option>';
  sel.disabled  = true;
  try {
    const res = await fetch(`${API_BASE}/models`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    sel.innerHTML = "";
    sel.disabled  = false;

    // Group by provider
    const groups = {};
    for (const m of (data.models || [])) {
      if (!groups[m.provider]) groups[m.provider] = [];
      groups[m.provider].push(m);
    }

    for (const [provider, entries] of Object.entries(groups)) {
      const meta = PROVIDER_META[provider] || { emoji: "⚙", label: provider };
      const grp  = document.createElement("optgroup");
      grp.label  = `${meta.emoji} ${meta.label}`;

      for (const m of entries) {
        const opt     = document.createElement("option");
        // value = "provider|modelname" — parsed by the backend
        opt.value     = `${m.provider}|${m.model}`;
        opt.textContent = m.model + (m.active ? "  ★ active" : "") + (!m.available ? "  🔒" : "");
        if (!m.available) opt.disabled = true;
        if (m.active)     opt.selected = true;
        grp.appendChild(opt);
      }
      sel.appendChild(grp);
    }

    if (!sel.options.length) {
      const opt = document.createElement("option");
      opt.value = ""; opt.textContent = "default model";
      sel.appendChild(opt);
    }

    updateModelHint(sel);
    sel.addEventListener("change", () => updateModelHint(sel));
    setStatus("Ready.", "success");
  } catch (err) {
    sel.innerHTML = '<option value="">default model</option>';
    sel.disabled  = false;
    setStatus(`Could not load models: ${err.message}`, "error");
  }
}

// ── Model hint ─────────────────────────────────────────────────
function updateModelHint(sel) {
  const existing = document.getElementById("modelHint");
  if (existing) existing.remove();
  const val = sel.value;
  if (!val || !val.includes("|")) return;
  const provider = val.split("|")[0];
  const meta     = PROVIDER_META[provider];
  if (!meta) return;
  const hint = document.createElement("div");
  hint.id = "modelHint";
  hint.className = "qa-model-hint";
  hint.style.setProperty("--badge-color", meta.color);
  hint.textContent = meta.hint;
  sel.parentNode.appendChild(hint);
}

// ── Run query ──────────────────────────────────────────────────
async function runQuery() {
  if (isRunning) return;

  const runBtn   = document.getElementById("runBtn");
  const question = document.getElementById("question")?.value?.trim() || "";

  if (!question) {
    setStatus("Please enter a question first.", "error");
    return;
  }

  const modelVal   = document.getElementById("model")?.value || "";
  const provider   = modelVal.includes("|") ? modelVal.split("|")[0] : null;

  // S0-S5, A1, A2 or "custom" (app/configs.py); empty = the service default (DEFAULT_CONFIG)
  const config = document.getElementById("config")?.value || undefined;
  const payload = {
    question,
    config,
    execute:        document.getElementById("execute").value === "true",
    // the k values belong to "custom": the named configurations fix their own retrieval, and a
    // request with k values but no config runs "custom" (the earlier interface)
    ...(config === "custom" ? {
      top_k_terms:    Number(document.getElementById("top_k_terms").value),
      top_k_examples: Number(document.getElementById("top_k_examples").value),
    } : {}),
    model:          modelVal || undefined,
  };

  try {
    isRunning = true;
    if (runBtn) { runBtn.disabled = true; runBtn.classList.add("qa-run-btn--loading"); }
    setStatus("Sending request…", "info");
    clearOutputs();

    const res = await fetch(`${API_BASE}/ask`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(payload),
    });

    if (!res.ok) {
      const text = await res.text();
      throw new Error(`HTTP ${res.status}: ${text}`);
    }

    const data = await res.json();
    setStatus("Rendering results…", "info");

    const section = document.getElementById("outputSection");
    if (section) section.style.display = "";

    renderAnswer(data.answer || null, provider);
    renderSparql(data.sparql || "");
    renderValidation(data.validation || {});
    renderTerms(data.retrieved_terms || []);
    renderExamples(data.retrieved_examples || []);
    renderResults(data.results || null);

    setStatus("Done.", "success");
  } catch (err) {
    console.error("Run failed:", err);
    setStatus(`Error: ${err.message}`, "error");
  } finally {
    isRunning = false;
    if (runBtn) { runBtn.disabled = false; runBtn.classList.remove("qa-run-btn--loading"); }
  }
}

// ── Init ───────────────────────────────────────────────────────
function initUiPage() {
  const runBtn = document.getElementById("runBtn");
  if (!runBtn) return;

  setStatus("Loading…", "info");
  loadModels();

  runBtn.addEventListener("click", runQuery);

  // Ctrl+Enter / Cmd+Enter to submit
  document.getElementById("question")?.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); runQuery(); }
  });
}

if (typeof document$ !== "undefined") {
  document$.subscribe(() => initUiPage());
} else {
  document.addEventListener("DOMContentLoaded", initUiPage);
}
