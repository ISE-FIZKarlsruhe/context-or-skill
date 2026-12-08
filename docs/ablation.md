---
title: Action ablation
---

<p class="kicker">Results</p>

# Action ablation

<p class="lead" markdown>Both agents explore the endpoint with five actions before they answer: SEARCH, CLASS, PATHS,
DESCRIBE and RUN. The action ablation removes one of them, or several, from an agent that is otherwise unchanged,
and compares its [value F1](method.md#scoring) with the full agent's, question by question. A second set of
configurations takes the skill-guided agent's aids apart, from the full skill-guided agent down to the LLM-guided
agent. This page describes the design, the statistics and the results; the note below says which records they
rest on.</p>

!!! note "Records this page is built from"

    --8<-- "docs/assets/tab/abl_status.md"

## The questions

The agents roughly double the value F1 of a single pass with the same context
([Accuracy](results.md#single-pass-or-exploration)); the skill-guided agent (A2) scores 5.5 points above the
LLM-guided agent (A1), a lead that does not survive Holm's correction
([Accuracy](results.md#llm-guided-or-skill-guided-agent)). Every action costs a reply, time and tokens, and a
deployment has to decide which actions to offer, which to speed up and which to improve. The paper's records show
which actions the agents call, but not which ones their answers depend on: a question that is hard for a model draws
more actions and scores lower, whatever the actions contribute. Removing an action and measuring the loss answers
that directly. The ablation asks:

1. Which actions do the answers depend on, for each agent, and on which questions and
   [complexity classes](benchmark.md#complexity-classes)?
2. Can one action stand in for another? CLASS and PATHS can both show the intermediate node a value sits on, so
   removing one alone may cost little while removing both costs a lot.
3. Where do the terms of the final query come from: the task, an action, or nowhere?
4. When an action is missing, does the model rebuild it with a query of its own?
5. What do A2's observations (given together), its written method, the coach and the checks each add?

## The agents, the actions and the skill

Both agents receive the context of S5 (ontology elements, SPARQL query examples and patterns), an overview of the
endpoint's schema and the same syntax rules, and they reply with one action at a time
([Method](method.md#the-agents)). The actions call the skill's tool `kgq.py` on the endpoint:

| action | what the program returns |
|---|---|
| `SEARCH: text` | classes, properties and entities whose label contains the text, with their types and instance counts |
| `CLASS: class` | how instances of a class are described, on a sample of up to 300 of them: the 25 most used predicates, the type of node each reaches, literal values one hop further, and incoming links |
| `PATHS: A ; B` | how instances of class A connect to B, a class or one entity, in one or two hops (three with `; 3`) |
| `DESCRIBE: IRI` | the triples around one entity, up to 60 outgoing and 60 incoming |
| `RUN:` query | the row count, the distinct values per column, warnings and the first rows of a draft |
| `FINAL:` query | nothing, unless one of A2's checks sends it back: it ends the episode with the answer query, and is never removed |

An episode, one agent's work on one question, has at most ten replies with an action; after the tenth, the model is
asked once for its final query.

**A1, LLM-guided.** The prompt lists the actions and the rules, and the model chooses every action. It sees kgq's
output as it is.

**A2, skill-guided.** The method of the `sparql-kg-qa` skill is the system prompt
([The skill](method.md#the-skill)): connect, search, profile the anchor class, find the path, run, describe an
entity when a join or filter misbehaves, write the final query. The program adds five aids. The first three are
observations and diagnostics, which A1 can receive too; the ablation gives them to A1 together (`a1_obs`), never one
at a time. The coach and the checks follow the method's steps; the ablation removes each from A2 alone
(`a2_nocoach`, `a2_nochecks`) and both together (`a2_method`).

| aid | what the model gets | kind |
|---|---|---|
| triple patterns | PATHS and DESCRIBE observations written as triple patterns to copy | observation |
| NOTE lines | under a RUN that returned nothing or failed: what in the query cannot match, each point checked on the endpoint | observation |
| protocol feedback | longer feedback on a reply the parser cannot read | observation |
| coach | after every observation, the next step of the method; the opening line names the first step | method |
| checks | a RUN or final query given before any SEARCH, CLASS, PATHS or DESCRIBE has found something, a final query never run (the program runs it and shows its rows) and one that returned nothing are sent back, each at most once per episode | method |

## How the full agents use the actions

In the paper's records (seven open models, 56 questions, one episode each), A1 searches in almost every episode,
often several times in a row, and calls `RUN` itself in little more than half of them. A2 searches and profiles a
class in nearly every episode, and the model calls `RUN` itself in most of its episodes.

--8<-- "docs/assets/fig/abl_usage.html"

Episodes that use an action do not simply score higher. A1's episodes with SEARCH, DESCRIBE or RUN score above those
without, its episodes with CLASS or PATHS below; A2's episodes with RUN score above those without, those with PATHS
or DESCRIBE below. These are associations; the ablation below measures the effect.

--8<-- "docs/assets/fig/abl_assoc.html"

A model rarely writes a RUN that explores the graph. Almost every RUN it writes that can be parsed is a draft of the
answer; `app.agent.run_probe_kinds` reads each RUN that ran and classifies it as a draft or as a query that does the
work of an action: a label test (SEARCH), a variable predicate on a typed node (CLASS), variable predicates between
two anchored nodes (PATHS), a variable predicate next to a fixed IRI (DESCRIBE) or a look at the schema. These are
the queries to watch when an action is removed.

<p class="tablecap"><b>Table 1.</b> What the RUN queries the model wrote explore, per episode of the full agents
(open models, the paper's records): the RUN queries that ran (a RUN reply without a query is a call in Figure 1 but
runs nothing), answer drafts and the five kinds of probe; unread: rdflib cannot read the query (the endpoint may
still have run it).</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_probes.md"

</div>

## Design

### The variants

Each variant exists for both agents (`a1_…`, `a2_…`). The full agents are run again alongside the variants, with the
same code, and every variant is compared with them.

<p class="tablecap"><b>Table 2.</b> The variants of the action ablation, with the stage of
<code>scripts/crosskg/run_action_ablation.sh</code> that runs them by default: <i>core</i> first, for every model,
then <i>extra</i>.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_variants.md"

</div>

Removing an action changes four things, and nothing else:

- **It leaves the prompt.** Its entry leaves the list of actions, and one line follows the list:
  `Not available in this task: CLASS. Skip what these instructions say about it.` The method's text is unchanged.
- **It is refused.** If the model writes it anyway, the program runs nothing. The reply is spent: it counts against
  the ten, and the record counts it in `blocked_actions` (not in `tool_calls`). The observation says which actions
  are left.
- **The program never names it.** The coach, the checks, the NOTE lines, kgq's warnings and the schema overview's
  last line name only the actions that are left.
- **Without RUN, no query runs.** The program runs neither the model's drafts nor, in A2, a final query the model
  never ran; the model writes its final query without seeing a result.

`a1_noclasspaths` and `a2_noclasspaths` remove CLASS and PATHS together, because either can show the intermediate
node a value sits on. `a1_runonly` and `a2_runonly` keep RUN as the only action besides FINAL: the model can only
write and run queries.

### What the model sees

Select a variant to see what changes for the model: the action list of the system prompt (A1, then A2), the task's
last line, the observation when the model writes a removed action anyway, and what kgq and the NOTE lines no longer
say. The texts are produced by `app/agent.py` itself, in scripted episodes without a model or an endpoint.

--8<-- "docs/assets/tab/abl_design.md"

### A2's aids, taken apart

Four more configurations sit between A1 and A2. `a1_obs` is the bridge: A1's prompt with A2's observations, so A1
and `a1_obs` differ only in the observations, and `a1_obs` and A2 only in the written method, the coach and the
checks. From there, `a2_method` adds the written method, and `a2_nocoach` and `a2_nochecks` each leave one of the two
program aids out. The checks' messages name the method's steps too, so `a2_nocoach` still gets step instructions
whenever a check fires.

<p class="tablecap"><b>Table 3.</b> The configurations between A1 and A2. A2's observations are the triple
patterns, the NOTE lines and the protocol feedback.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_components.md"

</div>

Select a configuration to see what the model is sent, as `app/agent.py` writes it.

--8<-- "docs/assets/tab/abl_aids.md"

### The baseline

The paper's runs of the full agents cannot serve as the baseline. On 2026-11-28 kgq's SEARCH was fixed: with a
single IRI in `VALUES`, Virtuoso answers a grouped count with one row of count 0 instead of no row, and SEARCH used
to read that row as "has instances", so an entity that was the only match for a text was listed as a class with 0
instances ([Limits of the results](results.md#limits-of-these-results)). The ablation therefore runs `a1` and `a2`
again with the current code, first in its core stage, and every test on this page compares configurations of this
run, not the paper's records. Everything else is the paper's protocol: its seven open models, the 56 test
questions, the pinned snapshot of the MatWerk KG, the retrieved context of S5, greedy decoding with a fixed seed,
ten replies.

## Results

### Which actions the answers depend on

--8<-- "docs/assets/fig/abl_forest.html"

<p class="tablecap"><b>Table 4.</b> The variant tests. Value F1 of each variant and of its full agent on the
per-question mean of the open models complete in both; Δ with its bootstrap 95% CI (in bold if Holm's adjusted p
is below 0.05), the permutation test's p and Holm's adjusted p; Δ row F1; seconds, tokens (in thousands) and
replies per question; refused: replies per episode spent on a removed action.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_effects.md"

</div>

### By complexity class

--8<-- "docs/assets/fig/abl_class.html"

### By model

--8<-- "docs/assets/fig/abl_model.html"

### Which questions depend on which action

**How to read Figure 6.** Each row is a question, each column a variant of one agent; the colour is how much the
question's open-model value F1 changes when the action is removed, and a dot marks a loss of 20 points or more. A
column with many dots is an action many questions need; a row with dots in several columns is a question that needs
several actions, and a row with a dot only under CLASS + PATHS needs either of the two.

--8<-- "docs/assets/fig/abl_matrix.html"

<p class="tablecap"><b>Table 5.</b> Questions that depend on each action (removing it costs at least 20 points of
value F1 on the open-model mean), per complexity class; each variant on the models of its own test.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_matrix_counts.md"

</div>

### Where the terms of the final queries come from

**How to read Figure 7.** Each bar splits the IRIs of one configuration's final queries by where the model saw each
first: in the task (the schema overview, the retrieved context, or both), in the observation of an action, or
nowhere. Compare a variant's bar with its full agent's: when the share from actions shrinks and the share from
nowhere grows, the model writes terms it could no longer look up. The RDF, RDFS, OWL and XSD vocabulary is not
counted, and an observation never counts for an IRI its own request named.

--8<-- "docs/assets/fig/abl_provenance.html"

### A removed action, rebuilt by hand

--8<-- "docs/assets/fig/abl_rebuild.html"

### What A2's aids add

--8<-- "docs/assets/fig/abl_ladder.html"

<p class="tablecap"><b>Table 6.</b> The contrasts of A2's aids (Δ = first − second), on the open models complete in
every configuration of Figure 9; Holm's correction over these contrasts; Δ in bold if Holm's adjusted p is below
0.05.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_contrasts.md"

</div>

## Statistics

Every test on this page pairs two configurations question by question, on the same models; the code is
`scripts/crosskg/action_tables.py`, with the test and the interval of `scripts/crosskg/matwerk_tables.py`.

**Which models and questions.** Let \(N\) be the number of questions in the records (56). A model enters the
comparison of two configurations if each of its two cells (its records in one configuration) holds at least
\(0.9\,N\) questions, after error records and questions whose gold query returns nothing are left out. Only the
seven open models enter means and tests; Claude Opus 5.5 and any other model are shown per model. \(M\) is the set
of models that enter, and \(Q\) the questions every model in \(M\) has in both cells, with \(n = |Q|\).

**The difference.** With \(F_{m,x}(q)\) the value F1 (0 to 100) of model \(m\) in configuration \(x\) on question
\(q\), the per-question mean over the models, the per-question difference between a variant \(x\) and its full agent
\(y\), and their mean are

\[
\bar F_x(q) = \frac{1}{|M|} \sum_{m \in M} F_{m,x}(q), \qquad
d_q = \bar F_x(q) - \bar F_y(q), \qquad
\Delta = \frac{1}{n} \sum_{q \in Q} d_q .
\]

\(\Delta < 0\): the agent loses without the action.

**The test.** A paired sign-flip permutation test: if the variant and the full agent were exchangeable on each
question, the sign of each \(d_q\) would be arbitrary. The test draws \(K\) vectors of independent signs
\(s^{(r)}_q \in \{-1, +1\}\), each with probability 1/2, and counts how often the mean of the signed differences is
at least as far from zero as the observed one:

\[
\Delta^{(r)} = \frac{1}{n} \sum_{q \in Q} s^{(r)}_q \, d_q, \qquad
p = \frac{1 + \#\{\, r \le K : |\Delta^{(r)}| \ge |\Delta| - 10^{-9} \,\}}{K + 1} .
\]

The test is two-sided. The 1 added above and below counts the observed signs as one of the assignments, so \(p\) is
never below \(1/(K+1)\); the \(10^{-9}\) absorbs rounding. If every \(d_q\) is 0, \(p = 1\).

**The interval.** A percentile bootstrap over questions: \(K\) resamples of \(n\) questions drawn with replacement,

\[
\Delta^{*(b)} = \frac{1}{n} \sum_{i=1}^{n} d_{q_i^{(b)}}, \qquad
\mathrm{CI}_{95\%} = \left[\, Q_{0.025}\big(\Delta^{*}\big),\ Q_{0.975}\big(\Delta^{*}\big) \,\right],
\]

where \(Q_{\alpha}\) is the \(\alpha\)-quantile of the \(K\) resampled means. For the value F1 of one configuration
(Figure 9), the same bootstrap runs on \(\bar F_x(q)\) instead of \(d_q\).

**Holm's correction.** The \(T\) tests of a family, ordered by their p values \(p_{(1)} \le \dots \le p_{(T)}\),
get the adjusted values

\[
\tilde p_{(i)} = \max_{j \le i} \, \min\big\{ 1,\ (T - j + 1)\, p_{(j)} \big\},
\]

and a difference is significant if \(\tilde p_{(i)} < 0.05\). There are two families: all variant tests of both
agents together (Figure 3 and Table 4), and the contrasts of A2's aids (Table 6). Within a family, the chance of any
false positive is at most 0.05.

**What else is computed from the same differences.** Per complexity class, the mean of \(d_q\) over the class's
questions (Figure 4), without a test of its own. Per model, the same difference for one model on the questions both
its cells have, if both are complete (Figure 5). Per question, \(d_q\) on the models complete in the full agent and
every variant shown (Figure 6), or on the models of each variant's own test (Table 5); a question depends on an
action if \(d_q \le -20\). Every test also runs on [row F1](method.md#scoring), which the tables report as Δ row
F1. A difference shown beside its two means is their difference as displayed, to one decimal; a test's Δ is the
exact mean of \(d_q\) ([Method](method.md#statistics)).

<p class="tablecap"><b>Table 7.</b> The parameters, as the code sets them.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_params.md"

</div>

## What to build next

The paper's records also show where the actions fall short. Table 8 recomputes, from those records, the numbers the
proposals below rest on; the column on the right says how. They come from runs with the old SEARCH, and they are
associations between episodes, so each proposal needs a test of its own.

<p class="tablecap"><b>Table 8.</b> The reply budget, the final answers and two groups of hard questions in the
paper's records: the full agents, seven open models, 392 episodes each.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/abl_budget.md"

</div>

**The reply budget.** 44% of A1's and 55% of A2's episodes reach the reply limit, and they score far lower than the
episodes that finish earlier. A new action should save replies, not cost them. The cheapest change: charge no reply
for a reply the parser cannot read, and answer an identical repeat of an action with its cached observation, also
without charge.

**LINK: linking names and values.** SEARCH tests whether a label contains the text, on label properties only. A
ranked, normalised lookup over every literal and identifier (ignoring accents, plurals, quotes and brackets, and
showing the predicate the text sits on and the entity it belongs to) would serve as SEARCH's fallback when no label
contains the text. A1 follows a SEARCH with another SEARCH 1.56 times per episode.

**SHAPE, a check of the answer's shape.** 15% of A1's and 21% of A2's episodes over-answer: every gold value, and
more. Answering exactly would add at most 9.2 and 11.0 points to the open-model mean. A check at FINAL could list
each selected column's kind and number of distinct values and ask for the columns the question names, using the
question and the result only.

**Running and showing the final query, for A1.** In 69% of A1's episodes the final query is not one that ran, and
those episodes score 32.1 against 70.8; in A2, whose check runs such a query once and shows its rows, the share is
34%. A1 has no such check, and the ablation does not test one: `a2_nochecks` removes all three of A2's checks at
once, inside A2.

**DESCRIBE with two hops.** `DESCRIBE: IRI ; 2` would add, for each linked node, its type, its literals and its
next links, as triple patterns. On the 8 questions whose gold query walks four or more edges, both agents score
about 35, against 44.1 (A1) and 49.6 (A2) over all questions, and A1 follows a DESCRIBE with another 0.31 times per
episode.

**Richer NOTE lines.** For a FILTER that removes every row, the stored values closest to the tested text; for an IRI
that does not exist, the nearest existing term; for a deprecated term, its replacement.

**SPARQL query examples on demand.** For 7 questions, the question's own source query is not among the three
retrieved examples, and both agents score lower there. An action that retrieves further examples and patterns, each
triple pattern checked on the endpoint, would let the model ask for more; it has to be evaluated with the question's
own source left out of the pool.

A proposal would be tested in steps: replay the action arguments stored in the paper's episodes through the new
action, without a model; develop it on the 22 development questions
([Benchmark](benchmark.md#development-questions)) with three open models; then run the 56 test questions with all
seven, the full agents run again alongside, with Holm's correction within each agent's family of added actions.
With the new action switched off, both agents must send the model byte-identical prompts and observations.

## Limits of these results

One run per condition
:   The open models decode greedily, and each configuration ran once. The intervals cover the sampling of questions,
    not the variation between runs.

Different models per test
:   Each test uses the open models complete in both of its cells, so two tests can rest on different models. The
    tables count them, and the tooltips and data tables of the figures name them.

A removed action stays in the method's text
:   The written method still describes every step; one line says which actions are not available. A variant
    therefore differs from its full agent in its actions, in that line and in the program's texts that no longer
    name the action ([What the model sees](#what-the-model-sees)).

Descriptive breakdowns
:   The differences per class, per model and per question have no test of their own. With four one-hop questions,
    only large differences in that class mean anything.

Rebuilds are lower bounds
:   A RUN that rdflib cannot read counts as no rebuild, and the classifier recognises only the five kinds of probe.

Numbers from the paper's runs
:   Figures 1 and 2 and Tables 1 and 8 come from the paper's runs, with the old SEARCH, and their comparisons are
    associations.

## Rebuild this page

The page is generated from the records:

```bash
PYTHONIOENCODING=utf-8 python scripts/build_site_ablation.py   # --root results/action_ablation --paper results/crosskg_v2
```

When `scripts/crosskg/run_action_ablation.sh` has finished, copy its `results/action_ablation/matwerk/test/<model>/`
folders (both `eval_raw.json` and `agent_traces.jsonl`) into the same place here, rescore them on a machine where
the pinned snapshot answers, and build again:

```bash
python scripts/crosskg/rescore.py --root results/action_ablation --timeouts
PYTHONIOENCODING=utf-8 python scripts/build_site_ablation.py
python scripts/crosskg/action_tables.py --root results/action_ablation    # the same numbers as Markdown tables
```
