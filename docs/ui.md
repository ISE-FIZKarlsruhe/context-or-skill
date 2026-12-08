---
title: Query interface
---

<p class="kicker">Use it</p>

# Query interface

<p class="lead">Ask the MatWerk KG a question through a running instance of the service, or replay any answer the
evaluation recorded. Either way the page shows the SPARQL query, how it fared, and, for the agents, every action
of the episode.</p>

Two sources of answers:

- **Your service.** The page sends the question to the service's REST API (`POST /ask`), which writes a SPARQL
  query, runs it on the live endpoint and returns the query, its rows and a short answer. Started with Docker
  Compose, the service listens on `http://localhost:8000` ([Deployment](deployment.md)); for a service on another
  machine, forward its port first (`ssh -N -L 8000:localhost:8000 user@host`). On the public site your browser may
  ask whether the page may reach a service on your own computer. A single pass answers in seconds; an agent takes
  about half a minute on a GPU.
- **The evaluation's records.** Without a service, the page replays what a model answered to one of the 56 test
  questions in one of the eight configurations: its query, value F1 and row F1 against the gold answer, time and
  tokens, and the agent's episode reply by reply. The answers come from the records of the
  [evaluation](results.md), so they are as the models gave them on release v2.2.1.

<div class="qi" id="qi">
<form id="qi-form" autocomplete="off">

<fieldset class="qi-mode" id="qi-mode">
<legend class="qi-label">Answers from</legend>
<label><input type="radio" name="qi-mode" value="service" checked> your service</label>
<label><input type="radio" name="qi-mode" value="replay"> the evaluation's records</label>
</fieldset>

<div id="qi-svc-part">

<div class="qi-service">
<label for="qi-base">Service</label>
<input id="qi-base" type="url" value="http://localhost:8000" spellcheck="false" aria-describedby="qi-health">
<button type="button" id="qi-connect" class="qi-btn">Connect</button>
<span id="qi-health" class="qi-health" role="status" aria-live="polite">not connected</span>
</div>

<label for="qi-question" class="qi-label">Question</label>
<textarea id="qi-question" rows="3" placeholder="What is the email address of Stephan Wulfinghoff?"></textarea>
<p class="qi-try">Examples from the test questions:
<button type="button" class="qi-link" data-q="What is the email address of Stephan Wulfinghoff?">e-mail address</button> ·
<button type="button" class="qi-link" data-q="Which software tools in the MatWerk KG are written in Fortran?">software in Fortran</button> ·
<button type="button" class="qi-link" data-q="Who is the contact person for the Atomistica data portal?">contact person</button> ·
<button type="button" class="qi-link" data-q="Which organisation provides the most services?">aggregation</button></p>

<div class="qi-grid">
<div>
<label for="qi-config" class="qi-label">Configuration</label>
<select id="qi-config">
<option value="">service default</option>
<option value="A1">A1 · LLM-guided agent</option>
<option value="A2">A2 · skill-guided agent</option>
<option value="S2">S2 · SPARQL query examples (fast)</option>
<option value="S3">S3 · patterns</option>
<option value="S5">S5 · elements, examples and patterns</option>
<option value="S4">S4 · elements and examples</option>
<option value="S1">S1 · ontology elements</option>
<option value="S0">S0 · zero-shot</option>
</select>
</div>
<div>
<label for="qi-model" class="qi-label">Model</label>
<select id="qi-model"><option value="">service default</option></select>
</div>
</div>

<div class="qi-opts">
<label><input type="checkbox" id="qi-execute" checked> run the query and summarise its rows</label>
<label><input type="checkbox" id="qi-trace" checked> show the agent's episode</label>
</div>

</div>

<div id="qi-rep-part" hidden>

<label for="qr-question" class="qi-label">Test question</label>
<select id="qr-question"><option value="">loading the questions …</option></select>
<p class="qi-try" id="qr-qinfo"></p>

<div class="qi-grid">
<div>
<label for="qr-config" class="qi-label">Configuration</label>
<select id="qr-config">
<option value="A1">A1 · LLM-guided agent</option>
<option value="A2">A2 · skill-guided agent</option>
<option value="S0">S0 · zero-shot</option>
<option value="S1">S1 · ontology elements</option>
<option value="S2">S2 · SPARQL query examples</option>
<option value="S3">S3 · patterns</option>
<option value="S4">S4 · elements and examples</option>
<option value="S5">S5 · elements, examples and patterns</option>
</select>
</div>
<div>
<label for="qr-model" class="qi-label">Model</label>
<select id="qr-model"><option value="qwen3.5:27b">Qwen3.5 27B</option></select>
</div>
</div>

</div>

<div class="qi-actions">
<button type="submit" id="qi-run" class="qi-btn qi-btn--primary">Ask</button>
<span id="qi-status" class="qi-status" role="status" aria-live="polite"></span>
</div>

</form>

<section id="qi-out" class="qi-out" hidden>
<div class="qi-block">
<h2 class="qi-h">Answer</h2>
<p id="qi-meta" class="qi-meta"></p>
<div id="qi-answer" class="qi-answer"></div>
</div>
<div class="qi-block">
<h2 class="qi-h">SPARQL query <span class="qi-tools"><button type="button" id="qi-copy" class="qi-btn qi-btn--small">Copy</button> <a id="qi-open" class="qi-btn qi-btn--small" target="_blank" rel="noopener">Run on the endpoint</a></span></h2>
<pre class="qi-code"><code id="qi-sparql"></code></pre>
<div id="qi-validation" class="qi-validation"></div>
</div>
<div class="qi-block">
<h2 class="qi-h">Rows <span id="qi-rowcount" class="qi-count"></span></h2>
<div id="qi-results" class="qi-results"></div>
</div>
<div class="qi-block" id="qi-episode-block" hidden>
<h2 class="qi-h">The agent's episode <span id="qi-episode-sum" class="qi-count"></span></h2>
<ol id="qi-episode" class="qi-episode"></ol>
<div id="qi-player"></div>
</div>
<div class="qi-block" id="qi-context-block">
<h2 class="qi-h">Retrieved context</h2>
<details class="qi-details"><summary>Ontology elements <span id="qi-terms-n" class="qi-count"></span></summary><div id="qi-terms"></div></details>
<details class="qi-details"><summary>SPARQL query examples <span id="qi-ex-n" class="qi-count"></span></summary><div id="qi-examples"></div></details>
</div>
</section>
</div>

The replayed records hold the query, its scores, time and tokens, and the episode; they do not hold the rows the
query returned or the answer sentence. *Run on the endpoint* opens the query on the live endpoint, where the graph
may have changed since release v2.2.1. Every record can also be compared with the others on
[Explore the records](explore.md).
