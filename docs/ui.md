# MatWerk Knowledge Graph — Query Interface

<div class="query-app">

  <div class="qa-card">
    <div class="qa-card__header">
      <div class="qa-card__icon">⚡</div>
      <div class="qa-card__title-group">
        <div class="qa-card__title">Ask a Question</div>
        <div class="qa-card__subtitle">Translate natural language into SPARQL using the MatWerk Ontology (MWO)</div>
      </div>
    </div>

    <div class="qa-card__body">

      <div class="qa-field">
        <label class="qa-label" for="question">Your question</label>
        <textarea id="question" class="qa-textarea" rows="4"
          placeholder="Which organizations are in the graph and what are their ROR IDs?"></textarea>
      </div>

      <div class="qa-row qa-row--3">
        <div class="qa-field">
          <label class="qa-label" for="config">Configuration</label>
          <select id="config" class="qa-select">
            <option value="" selected>service default</option>
            <option value="A1">A1 · LLM-guided agent</option>
            <option value="A2">A2 · skill-guided agent</option>
            <option value="S2">S2 · SPARQL query examples (fast)</option>
            <option value="S3">S3 · patterns</option>
            <option value="S5">S5 · elements + examples + patterns</option>
            <option value="S4">S4 · elements + examples</option>
            <option value="S1">S1 · ontology elements</option>
            <option value="S0">S0 · zero-shot</option>
            <option value="custom">custom · the k values below</option>
          </select>
        </div>
        <div class="qa-field">
          <label class="qa-label" for="top_k_terms">Ontology terms (k, custom)</label>
          <input id="top_k_terms" class="qa-input" type="number" value="10" min="1" max="50">
        </div>
        <div class="qa-field">
          <label class="qa-label" for="top_k_examples">Examples (k, custom)</label>
          <input id="top_k_examples" class="qa-input" type="number" value="3" min="1" max="20">
        </div>
      </div>

      <div class="qa-row qa-row--2">
        <div class="qa-field">
          <label class="qa-label" for="model">Model</label>
          <select id="model" class="qa-select"></select>
        </div>
        <div class="qa-field">
          <label class="qa-label" for="execute">Execute query</label>
          <select id="execute" class="qa-select">
            <option value="false">No — generate only</option>
            <option value="true" selected>Yes — run &amp; answer</option>
          </select>
        </div>
      </div>

      <div class="qa-status-bar">
        <span class="qa-status-dot" id="statusDot"></span>
        <span id="statusText">Ready</span>
      </div>

      <button id="runBtn" class="qa-run-btn" type="button">
        <span class="qa-btn-text">Generate SPARQL</span>
        <span class="qa-btn-spinner"></span>
      </button>

    </div>
  </div>

  <div id="outputSection" style="display:none">

    <div id="answerCard" class="qa-card qa-card--answer" style="display:none">
      <div class="qa-card__header">
        <div class="qa-card__icon">💬</div>
        <div class="qa-card__title">Answer</div>
        <span id="answerBadge" class="qa-provider-badge"></span>
      </div>
      <div class="qa-card__body">
        <div id="answer" class="qa-answer-text"></div>
      </div>
    </div>

    <div class="qa-card qa-card--code">
      <div class="qa-card__header">
        <div class="qa-card__icon">🔎</div>
        <div class="qa-card__title">Generated SPARQL</div>
        <div class="qa-card__actions">
          <button id="copyBtn" class="qa-pill-btn" type="button">📋 Copy</button>
          <button id="openSparqlBtn" class="qa-pill-btn qa-pill-btn--accent" type="button" disabled>Open in endpoint ↗</button>
        </div>
      </div>
      <div class="qa-card__body">
        <pre id="sparql" class="qa-code"></pre>
      </div>
    </div>

    <div class="qa-card">
      <div class="qa-card__header">
        <div class="qa-card__icon">✔</div>
        <div class="qa-card__title">Validation</div>
        <span id="validationBadge"></span>
      </div>
      <div class="qa-card__body">
        <div id="validation"></div>
      </div>
    </div>

    <details class="qa-card qa-expandable">
      <summary class="qa-card__header">
        <div class="qa-card__icon">🏷</div>
        <div class="qa-card__title">Retrieved Ontology Terms</div>
        <span id="termsBadge" class="qa-count-badge"></span>
        <span class="qa-chevron">▾</span>
      </summary>
      <div class="qa-card__body">
        <div id="terms"></div>
      </div>
    </details>

    <details class="qa-card qa-expandable">
      <summary class="qa-card__header">
        <div class="qa-card__icon">📚</div>
        <div class="qa-card__title">Retrieved Examples</div>
        <span id="examplesBadge" class="qa-count-badge"></span>
        <span class="qa-chevron">▾</span>
      </summary>
      <div class="qa-card__body">
        <div id="examples"></div>
      </div>
    </details>

    <div class="qa-card">
      <div class="qa-card__header">
        <div class="qa-card__icon">📊</div>
        <div class="qa-card__title">Results</div>
        <span id="resultsBadge" class="qa-count-badge"></span>
      </div>
      <div class="qa-card__body">
        <div id="results"></div>
      </div>
    </div>

  </div>

</div>
