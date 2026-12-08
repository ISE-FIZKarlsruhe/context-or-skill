---
title: Method
---

<p class="kicker">Study</p>

# Method

<p class="lead">The interface writes one SPARQL query per question, either in a single call with retrieved context
or as an agent that explores the endpoint with the same context, and runs it. Eight configurations combine three
kinds of context with these two ways of answering.</p>

<figure class="fig" id="fig-pipeline">
<svg class="diagram" viewBox="0 0 860 300" role="img" aria-labelledby="pipe-title pipe-desc" xmlns="http://www.w3.org/2000/svg">
<title id="pipe-title">How the interface answers a question</title>
<desc id="pipe-desc">A question goes to a retriever with three indexes: ontology elements, SPARQL query examples
and patterns. The retrieved context goes either to a single LLM call (S0 to S5) or to an agent (A1, A2) that
explores the endpoint with actions. Both produce a SPARQL query, which the endpoint runs; the rows are summarised
as the answer.</desc>
<defs>
<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M0,0 L10,5 L0,10 z" class="d-arrowhead"/></marker>
</defs>
<rect x="10" y="118" width="110" height="56" rx="6" class="d-box"/>
<text x="65" y="142" class="d-t" text-anchor="middle">question</text>
<text x="65" y="160" class="d-s" text-anchor="middle">natural language</text>
<rect x="160" y="40" width="200" height="212" rx="6" class="d-box"/>
<text x="260" y="64" class="d-t" text-anchor="middle">retriever</text>
<text x="260" y="81" class="d-s" text-anchor="middle">all-mpnet-base-v2 · FAISS</text>
<rect x="178" y="98" width="164" height="38" rx="5" class="d-chip"/>
<text x="260" y="114" class="d-c" text-anchor="middle">ontology elements</text>
<text x="260" y="129" class="d-s" text-anchor="middle">10 classes, properties · S1</text>
<rect x="178" y="144" width="164" height="38" rx="5" class="d-chip"/>
<text x="260" y="160" class="d-c" text-anchor="middle">SPARQL query examples</text>
<text x="260" y="175" class="d-s" text-anchor="middle">3 of 22 published · S2</text>
<rect x="178" y="190" width="164" height="38" rx="5" class="d-chip"/>
<text x="260" y="206" class="d-c" text-anchor="middle">patterns</text>
<text x="260" y="221" class="d-s" text-anchor="middle">3 of 24 converted · S3</text>
<line x1="120" y1="146" x2="156" y2="146" class="d-line" marker-end="url(#arr)"/>
<rect x="410" y="40" width="190" height="78" rx="6" class="d-box d-single"/>
<text x="505" y="66" class="d-t" text-anchor="middle">single pass</text>
<text x="505" y="84" class="d-s" text-anchor="middle">one LLM call · S0–S5</text>
<text x="505" y="101" class="d-s" text-anchor="middle">rules + context in the prompt</text>
<rect x="410" y="160" width="190" height="104" rx="6" class="d-box d-agent"/>
<text x="505" y="184" class="d-t" text-anchor="middle">agent · A1, A2</text>
<text x="505" y="202" class="d-s" text-anchor="middle">context of S5 + schema overview</text>
<text x="505" y="219" class="d-s" text-anchor="middle">SEARCH · CLASS · PATHS</text>
<text x="505" y="235" class="d-s" text-anchor="middle">DESCRIBE · RUN → FINAL</text>
<text x="505" y="251" class="d-s" text-anchor="middle">at most 10 replies</text>
<line x1="360" y1="110" x2="406" y2="84" class="d-line" marker-end="url(#arr)"/>
<line x1="360" y1="186" x2="406" y2="208" class="d-line" marker-end="url(#arr)"/>
<rect x="650" y="40" width="200" height="78" rx="6" class="d-box"/>
<text x="750" y="66" class="d-t" text-anchor="middle">SPARQL query</text>
<text x="750" y="84" class="d-s" text-anchor="middle">read-only SELECT</text>
<text x="750" y="101" class="d-s" text-anchor="middle">validated, prefixes declared</text>
<line x1="600" y1="79" x2="646" y2="79" class="d-line" marker-end="url(#arr)"/>
<line x1="600" y1="196" x2="680" y2="122" class="d-line" marker-end="url(#arr)"/>
<rect x="650" y="160" width="200" height="104" rx="6" class="d-box"/>
<text x="750" y="184" class="d-t" text-anchor="middle">MatWerk KG endpoint</text>
<text x="750" y="202" class="d-s" text-anchor="middle">runs the query</text>
<text x="750" y="219" class="d-s" text-anchor="middle">rows → short answer</text>
<line x1="750" y1="118" x2="750" y2="156" class="d-line" marker-end="url(#arr)"/>
<path d="M650,236 C626,236 626,236 604,236" class="d-line d-dash" marker-end="url(#arr)"/>
<text x="627" y="256" class="d-s" text-anchor="middle">observations</text>
</svg>
<figcaption>How the interface answers a question. A single pass gets the retrieved context in
one prompt; an agent gets the same context and explores the endpoint before it answers. Every configuration ends
in one SPARQL query that the endpoint runs.</figcaption>
</figure>

## The eight configurations

| ID | what the LLM gets | how it answers |
|---|---|---|
| S0 | the question only (zero-shot) | one call |
| S1 | 10 **ontology elements**: classes and properties with IRI, label and definition | one call |
| S2 | 3 **SPARQL query examples**: question–query pairs from the maintainers' 22 published queries | one call |
| S3 | 3 **patterns**: the maintainers' ontology design patterns, one triple pattern per attribute with its coverage | one call |
| S4 | S1 + S2 | one call |
| S5 | S1 + S2 + S3 | one call |
| A1 | the context of S5 and an overview of the endpoint's schema; **LLM-guided** | the model chooses every action |
| A2 | the same; **skill-guided** | the skill's method is the system prompt; the program names the next step and checks the answer |

The three kinds of context come from the graph's own artifacts: the ontology graphs the endpoint serves, the
maintainers' [published queries](https://nfdi.fiz-karlsruhe.de/matwerk/general_queries/) and their
[pattern catalogue](https://nfdi.fiz-karlsruhe.de/matwerk/patterns/). Each is retrieved by the similarity of the
question to the item's text, both embedded with `all-mpnet-base-v2` as unit vectors, so that the inner product is
the cosine. An ontology element is embedded by its label, kind and CURIE, with its definition, alternative labels,
superclasses or superproperties, domains and ranges where the ontology gives them; a SPARQL query example by its
question, the labels of the classes and properties its query uses, and its variables; a pattern by its name, its
class, the competency questions and column names of its page, and its description. The ontology elements (659)
and the examples (22) sit in exact FAISS inner-product indexes; the 24 patterns are compared with the question one
by one. They come from 24 of the maintainers' 25 pattern pages: `scripts/build_matwerk_patterns.py` skips the
metadata page, whose class (`nfdi:NFDI_0001054`) has no instances on the pinned snapshot. The
[parameters](#parameters) list every setting. `scripts/rebuild_indexes.sh` rebuilds all indexes from a new release
in one run.

## The prompt

The system prompt asks for one read-only `SELECT` query and says how to use each kind of context. It tells the
model to find a named entity by a case-insensitive filter on its label, never by a guessed IRI, and lists syntax
rules and three answer rules:

- only the requested variables, and one `COUNT(DISTINCT …)` for *how many*;
- `DISTINCT` and no `LIMIT` when all are asked for;
- declared prefixes.

The syntax rules come from the errors of an earlier run on other questions. They name SPARQL constructs, never a
term of the graph. The query is executed as written: missing prefixes from a fixed list are declared, and there is
no correction round.

The explorer shows the first call of every logged episode: the two questions whose prompts were logged, *What is
the email address of Stephan Wulfinghoff?* (two hops) and *Who is the contact person for the Atomistica data
portal?* (multi-hop), in each of the eight configurations, for the eight models of the study and for Claude Fable
5.2, run after the paper: 144 prompts in all. Each part of a prompt has its colour: the bar shows the parts by
length, a pointer or the keyboard focus on a part gives its size, and a click or Enter opens its text. Compare two
configurations to see what one adds to the other; text that both prompts share is marked *same text in both*. The
token count of a part is an estimate, its characters times the call's ratio of recorded input tokens to
characters. The block names in the logged prompts are the code's names: *Schema elements* and *Ontology terms* for
ontology elements, *Graph patterns* for patterns, *Example queries* and *Example questions* for SPARQL query
examples. E-mail addresses keep only their domain.

<div class="prompt-explorer" id="prompt-explorer">
<p class="mt-noscript">The prompt explorer needs JavaScript. The S5 prompt of Qwen3.5 27B for the first question
is below as text.</p>
</div>

??? note "The prompt Qwen3.5 27B received in S5 for *What is the email address of Stephan Wulfinghoff?*, as logged"

    --8<-- "docs/assets/tab/prompt_s5.md"

## The agents

Both agents receive the context of S5, an overview of the endpoint's schema, the same syntax rules and the same
actions, which call the skill's tool `kgq.py` on the endpoint:

| action | what the program does |
|---|---|
| `SEARCH: text` | finds classes, properties and entities whose label matches, with their types and instance counts |
| `CLASS: class` | profiles a class on a sample of up to 300 of its instances: the 25 most used predicates, the type of node each reaches, literals one hop further, and incoming links |
| `PATHS: A ; B` | shows how instances of two classes, or a class and an entity, actually connect |
| `DESCRIBE: IRI` | lists the triples around one entity, up to 60 outgoing and 60 incoming |
| `RUN:` query | runs a draft and reports rows, distinct counts, empty columns and duplicates |
| `FINAL:` query | ends the episode with the answer query |

**A1, LLM-guided.** The model chooses every action. An episode has at most ten replies, one action each; after
the tenth the model is asked once for its final query, and the query of that reply is the answer, without being
run. If that reply holds none, the answer is the last query that returned rows, or else the last query run.

**A2, skill-guided.** The skill's method is the system prompt. After each observation, the program names the next
step of the method, and it sends back, once each:

- a query run or given as final before any term was grounded;
- a final query that was never run;
- a final query that returned nothing.

### The actions one by one

Each card gives the action's syntax as the agents' system prompts write it, the `kgq.py` command the program runs
with its arguments, what comes back and its limits, one recorded step of Qwen3.5 27B, and how often the agents use
the action. The bars show the mean over the seven open models' 392 episodes per agent; *Per model* gives each model,
sortable by any column.

--8<-- "docs/assets/fig/method_action_cards.html"

Guided by the skill, the open models profile a class in 95% of the episodes, against 38% when they choose freely,
and call `RUN` themselves in 85% of the episodes, against 57%. With A1 they search more (3.1 searches per episode,
against 1.8) and describe single entities more often.

--8<-- "docs/assets/fig/method_actions.html"

### A1 and A2 side by side

The two agents differ in the system prompt and in five aids of the program, which A2 has and A1 has not. Each aid
below gives the exact wording `app/agent.py` writes, the situation that triggers it and how often it fired in the
open models' 392 episodes with A2.

--8<-- "docs/assets/fig/method_aids.html"

### A recorded episode

<div class="episode-player" data-model="qwen3.5:27b" data-config="A2" data-question="cq_gq12_2"></div>

--8<-- "docs/assets/fig/method_trace.html"

## The skill

The agents' method is the `sparql-kg-qa` skill (`.claude/skills/sparql-kg-qa/`):

- **Connect.** Read the graph's classes, properties and prefixes.
- **Search.** Map every concept and named entity of the question to the graph.
- **Profile.** Profile the anchor class.
- **Find the path.** Find the path the instances actually use.
- **Run.** Run the query and read its warnings: an empty result is never an answer, and a row count far above the
  instance count of the profiled class shows that the joins multiply rows (12 projects should not give 900 rows).
- **Describe.** Describe an entity when a join or filter misbehaves.
- **Final query.** Select only what was asked, use `DISTINCT`, and declare prefixes.

The skill runs as is in assistants that load skills, such as Claude, and the skill-guided agent applies it to any
LLM ([Deployment](deployment.md#the-skill-for-claude-and-other-llms)). Each step below quotes `SKILL.md`, then A2's
wording of the same step, the action that carries it out with the arguments the program passes to `kgq.py`, and
the coach's sentences for that step.

--8<-- "docs/assets/fig/method_skill.html"

## Scoring

Each final query and its gold query run on the pinned snapshot, and their results are compared. The primary
metric is **value-set F1** (value F1), as in QALD: it compares the set \(V_p\) of all values the predicted result
binds with the set \(V_g\) of the gold result,

<div class="mt-math" markdown>

\[
P = \frac{|V_p \cap V_g|}{|V_p|}, \qquad R = \frac{|V_p \cap V_g|}{|V_g|}, \qquad F_1 = \frac{2PR}{P + R}.
\]

</div>

Column order and layout do not matter, and a label counts as found whether it comes alone or next to its IRI, but
extra values lower precision. **Row F1** compares rows as sets of their values instead, and so penalises every extra
or missing column. A query that does not parse, fails or is cut off scores 0. A query whose execution times out is
run once more on the idle endpoint and scores 0 if it times out again.

For row F1, let \(\mathcal{R}_p\) and \(\mathcal{R}_g\) be the sets of predicted and gold rows, each row taken as
the set of the values it binds:

<div class="mt-math" markdown>

\[
P_{\text{row}} = \frac{|\mathcal{R}_p \cap \mathcal{R}_g|}{|\mathcal{R}_p|}, \qquad
R_{\text{row}} = \frac{|\mathcal{R}_p \cap \mathcal{R}_g|}{|\mathcal{R}_g|}, \qquad
F_{1,\text{row}} = \frac{2 P_{\text{row}} R_{\text{row}}}{P_{\text{row}} + R_{\text{row}}}.
\]

</div>

As the scoring code computes them (`answer_values` and `answer_prf` in `scripts/eval_odp_ablation.py`), values
are compared as strings, without datatype or language tag; value F1 ignores empty strings; a duplicate row counts
once; precision, recall and F1 are 0 when either set is empty or nothing matches, and all three are kept on a
scale of 0 to 100. Each record holds the precision and recall behind both scores (`precision_values`,
`recall_values`, `precision`, `recall`); the results report the two F1 scores.

Cost is the time per question and the input and output tokens. The time includes LLM calls, tool calls and the
scorer's queries. For Claude, the cost of a question follows from the tokens of all its calls and the prices that
`cost_usd` in `scripts/eval_odp_ablation.py` applies:

<div class="mt-math" markdown>

\[
\text{cost} = \frac{\max(0,\, T_{\text{in}} - T_{\text{read}} - T_{\text{write}})\,\pi_{\text{in}}
+ T_{\text{read}}\,\pi_{\text{read}} + T_{\text{write}}\,\pi_{\text{write}} + T_{\text{out}}\,\pi_{\text{out}}}{10^{6}},
\]

</div>

where \(T_{\text{in}}\) counts every input token, those read from or written to the prompt cache included,
\(T_{\text{read}}\) and \(T_{\text{write}}\) count the cached ones, and the prices \(\pi\) are in US dollars per
million tokens:

| model | \(\pi_{\text{in}}\) | \(\pi_{\text{out}}\) | \(\pi_{\text{read}}\) | \(\pi_{\text{write}}\) |
|---|---:|---:|---:|---:|
| Claude Opus 5.5 | 4.00 | 20.00 | 0.20 | 5.00 |
| Claude Fable 5.2 (after the paper) | 8.00 | 40.00 | 0.20 | 10.00 |

The formula reproduces the recorded cost of every one of the 448 records of each of the two models. Only the turns
of an agent episode are cached; a single-pass prompt is sent once. The open models run locally and are priced at 0.

## Statistics

For the open models, each question's F1 is averaged over the seven models. Configurations are compared by a paired
sign-flip permutation test over questions (10,000 resamples, two-sided), and means carry a bootstrap 95%
confidence interval over questions. Holm's correction runs over the ten tests the results report. A model's cell
enters a mean only if it holds at least 90% of the questions; in the final records every cell holds all 56. As in
the paper, a difference shown beside two means, or derivable from them, is the difference of the displayed
one-decimal means (gpt-oss 20B: A2 44.2 − A1 32.4 = +11.8), while the Δ of a paired test, given with its
confidence interval or p-value, is the exact mean of the per-question differences, so the two can differ in the
last digit.

Each condition ran once: the open models decode greedily (temperature 0, seed 42), and each answer of Claude Opus
5.5 is one sample.

The formulas below are those of `scripts/crosskg/matwerk_tables.py`. For configuration \(c\), the score of
question \(q\) is the mean over the included open models \(M\), on the \(n\) questions every one of them has:

<div class="mt-math" markdown>

\[
\bar F_q(c) = \frac{1}{|M|} \sum_{m \in M} F_{m,q}(c), \qquad \bar F(c) = \frac{1}{n} \sum_{q=1}^{n} \bar F_q(c).
\]

</div>

**Paired permutation test.** For two configurations \(c\) and \(c'\), let \(d_q = \bar F_q(c) - \bar F_q(c')\) and
\(\delta = \frac{1}{n} \sum_q d_q\). With \(K = 10{,}000\) vectors of signs \(s_{kq} \in \{-1, +1\}\), drawn
uniformly (seed 0),

<div class="mt-math" markdown>

\[
\delta_k = \frac{1}{n} \sum_{q=1}^{n} s_{kq}\, d_q, \qquad
p = \frac{1 + \#\{\, k \le K : |\delta_k| \ge |\delta| - 10^{-9} \,\}}{K + 1}.
\]

</div>

The 1 added above and below counts the observed signs as one of the assignments, so \(p\) is at least
\(1/10{,}001\); when every \(d_q\) is 0, \(p = 1\). The ten contrasts are S1, S2 and S3 against S0; S3 against S2;
S4 against S2; S5 against S4; A1 and A2 against S5; A2 against S3; and A2 against A1.

**Bootstrap interval.** \(K = 10{,}000\) samples of \(n\) questions are drawn with replacement (seed 0). The 95%
interval runs from the 2.5th to the 97.5th percentile of their means:

<div class="mt-math" markdown>

\[
\bar F^{*}_k = \frac{1}{n} \sum_{i=1}^{n} \bar F_{q_{ki}}(c), \quad q_{ki} \sim \mathcal{U}\{1, \dots, n\}, \qquad
\text{CI}_{95} = \big[\, Q_{0.025}(\bar F^{*}),\; Q_{0.975}(\bar F^{*}) \,\big].
\]

</div>

**Holm's correction.** With the \(m = 10\) p-values of value F1 in ascending order,
\(p_{(1)} \le \dots \le p_{(m)}\),

<div class="mt-math" markdown>

\[
\tilde p_{(i)} = \max_{j \le i} \, \min\{1,\; (m - j + 1)\, p_{(j)}\},
\]

</div>

and a contrast counts as significant when \(\tilde p < 0.05\).

## Parameters

Every parameter of the study, with the file that sets it. `scripts/build_site_method.py` reads each value from
that file when it builds this page and stops when one is not found; type in the box to filter the table.

--8<-- "docs/assets/fig/method_params.html"
