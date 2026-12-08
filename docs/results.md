---
title: Accuracy
---

<p class="kicker">Results</p>

# Accuracy

<p class="lead">Seven open models and Claude Opus 5.5 answered the 56 test questions in all eight configurations,
once each. Without context no open model answers a single question; the maintainers' SPARQL query examples or
patterns bring the single pass to about 25 value F1; and an agent that explores the endpoint with the same context
roughly doubles that. The sections below follow the three decisions a deployment has to make.</p>

## All results

<p class="tablecap"><b>Table 1.</b> Value F1 per model and configuration on the 56 questions, each model's best
configuration in bold. For the open models: the mean with its bootstrap 95% confidence interval, and the seconds and
tokens per question.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/results.md"

</div>

--8<-- "docs/assets/fig/heatmap.html"

--8<-- "docs/assets/fig/outcomes.html"

## Which context to prepare

**Zero-shot and ontology elements.** Without context the open models answer nothing (S0: 0.0): 96% of their
queries use an IRI that occurs nowhere in the graph, such as `mwo:hasEmail`
([an example](matwerk.md#why-it-is-hard-for-a-language-model)). Claude Opus 5.5 reaches 22.2 with generic queries
that, for instance, filter any predicate for an `@`. Ten retrieved ontology elements (S1) hardly help (1.0;
p = 0.133 against S0). They name existing IRIs, and the share of queries with an unknown IRI drops to 47%, but they
do not show how the IRIs connect: Qwen3.5 27B uses the class *email address* as a property.

**SPARQL query examples and patterns.** Three retrieved examples (S2) lift the single pass from nothing to 25.1
(p < 0.001). The maintainers' patterns (S3), which hold no query for any question, match them on average (25.6
against 25.1, p = 0.906) and are directionally better on the eleven aggregation questions (38.5 against 26.8,
p = 0.307), but not for every model. They help the three open models that are weakest in a single pass (Ministral 3
8B +11.0, Qwen3.5 9B +13.8, OLMo 3.1 32B +4.6) and cost the two strongest there (gpt-oss 120B −10.0, Qwen3.5 27B
−14.2). For Claude Opus 5.5 they are level (53.2 against 54.2).

**Combining context.** Adding ontology elements to the examples lowers F1 (S4 against S2: −6.2, p = 0.002), for six
of the seven open models. Adding the patterns recovers part of the loss, directionally (S5 against S4: +4.6,
p = 0.128), but the full context is no better than examples or patterns alone (S5 against S2: −1.7, p = 0.619).
Among the single passes, only Gemma 4 12B (42.0) and Claude Opus 5.5 (58.7) do best with all three kinds of
context.

--8<-- "docs/assets/fig/classes.html"

!!! abstract "For a deployment"
    Prepare the published queries as SPARQL query examples and the published patterns: either lifts the single
    pass to about 25 value F1, and the patterns are the better of the two for the weakest models. Retrieved ontology
    elements do not pay off in a single prompt and tend to hurt next to examples.

## Single pass or exploration

**Accuracy.** With the same retrieved context, both agents beat the single pass for all seven open models and
roughly double the mean: A1 reaches 44.1 and A2 49.6 against 23.4 for S5 (+20.6 and +26.2, both p < 0.001). They
gain in every complexity class, least on the aggregation questions, and on average they also beat the best single
pass, the patterns (A1 +18.4, A2 +24.0 against S3, both p < 0.001). Claude Opus 5.5 gains too (A1 76.1 against S5
58.7, p < 0.001).

--8<-- "docs/assets/fig/strip.html"

**Where the example shows the path.** The gain holds on the 49 questions whose own source query is among the three
retrieved examples (A2 51.7 against S5 25.3). That example shows the path, but for a list of all entities; the
agents find the entity the question names with `SEARCH` and see where its values sit with `CLASS` or `DESCRIBE`
([a recorded episode](method.md#the-agents)). On the seven questions whose source query is not retrieved, the
single pass nearly fails (S5 10.2), and the agents still reach 30.2 (A1) and 34.5 (A2).

--8<-- "docs/assets/fig/source.html"

**Cost.** Exploration is paid in time and tokens: the agents take 30 and 56 seconds per question, three and six
times as long as S5, with 67k and 97k tokens instead of 4.6k ([Time, tokens and cost](cost.md)). The best open
model, Qwen3.5 27B, reaches 81.4 with A1 in 28 seconds per question on one GPU. That is on par with Claude Opus 5.5
(76.1 with A1; +5.3, p = 0.355), which takes 13 seconds and $0.078 per question, and ahead of it on row F1 (72.6
against 46.4).

!!! abstract "For a deployment"
    For the open models, exploring the endpoint is worth its cost: it roughly doubles F1 at three to six times the
    time, also where an example shows the path, and brings the best open model to the level of Claude Opus 5.5.

## LLM-guided or skill-guided agent

**The skill helps on average.** The skill-guided agent beats the LLM-guided one by 5.5 points (p = 0.025), for five
of the seven open models, most for Ministral 3 8B (+20.6), gpt-oss 20B (+11.8) and OLMo 3.1 32B (+9.5). The gain
does not survive Holm's correction over the ten tests (p = 0.099), and on row F1 it shrinks to +1.6 (p = 0.511), as
part of it consists of right values in extra columns.

--8<-- "docs/assets/fig/agents.html"

**How the agents differ.** Guided by the skill, the model searches less and runs more: an episode has 2.5 instead
of 1.3 `RUN`s and 1.2 instead of 0.4 class profiles, but 1.8 instead of 3.1 searches. The model never calls `RUN`
in 43% of the LLM-guided episodes and in 15% of the skill-guided ones, whose program sends back an answer that was
never run, with that query's rows, in 26% of the episodes.

These differences do not predict which model gains. Qwen3.5 9B never calls `RUN` in 82% of its LLM-guided and 14%
of its skill-guided episodes, but loses with the skill (−9.6), and it often ends without writing `FINAL` (43% of its
skill-guided episodes, 7% of its LLM-guided ones); the program then takes the query of its last reply as the
answer, without running it. Qwen3.5 27B, which never calls `RUN` in 41% of its LLM-guided episodes, steers itself
as well (81.4 against 80.3). Claude Opus 5.5 does better without the skill (76.1 against 69.5; p = 0.014 in a
per-model test outside the ten of Table 2). The additional runs and profiles cost time: A2 takes 56 seconds per
question, A1 30.

--8<-- "docs/assets/fig/actions.html"

!!! abstract "For a deployment"
    For the open models, the skill with its program is a reasonable default: it helps five of seven models and the
    mean by 5.5 points, at 1.9 times the time of A1, although the gain does not survive Holm's correction and shrinks
    to 1.6 points on row F1 (skill and program were not separated). It is no rule: Qwen3.5 9B loses with it, the
    best open model steers itself as well, and Claude Opus 5.5 does better without it. Choose per model, on
    development questions of the graph.

## Value F1 and row F1

Value F1 asks whether a result holds the right values; row F1 also asks whether it holds them in the requested
columns ([Scoring](method.md#scoring)). Row F1 is lower in every configuration but S0, and agrees in direction
with value F1 on every contrast with p < 0.05.

--8<-- "docs/assets/fig/value_row.html"

## The ten tests

The paired tests compare configurations on the per-question mean of the open models. Holm's correction runs over
these ten; of the contrasts that are significant uncorrected, only the skill's gain does not survive it.

--8<-- "docs/assets/fig/tests.html"

<p class="tablecap"><b>Table 2.</b> Paired sign-flip permutation tests over the 56 questions (10,000 resamples,
two-sided), on the per-question mean of the seven open models; Δ in value-F1 points. † significant uncorrected
only.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/tests.md"

</div>

## Limits of these results

Example overlap
:   The questions derive from the published queries that form the example pool, and 49 of the 56 retrieve their
    source query, so every configuration with examples (S2, S4, S5 and the agents) partly measures how a model adapts
    a related query. The seven other questions are reported separately above. The patterns hold no query, but their
    pages list generic forms of the questions they answer.

Benchmark
:   We wrote the questions and gold queries and checked them by execution, without a second annotator.

Runs and sample size
:   Each condition ran once: the open models decode greedily, and each answer of Claude Opus 5.5 is one sample.
    With 56 questions only large effects are resolvable.

Models
:   The open models run quantised through Ollama; gpt-oss cannot switch its reasoning off.

Tool
:   A bug in the agents' `SEARCH` action, fixed since, occurred in at least one in seven episodes of both agents;
    its effect on F1 was not measured.

One graph
:   The results hold for the graph the service is deployed on. Whether context and exploration rank the same on
    graphs modelled differently is open.
