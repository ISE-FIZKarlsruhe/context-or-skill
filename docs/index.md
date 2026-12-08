---
title: Overview
---

<div class="titleblock" markdown>

<p class="kicker">Knowledge graph question answering · NFDI-MatWerk</p>

# Context or Skill?

<p class="subtitle">Natural-language question answering over the MatWerk Knowledge Graph</p>

<p class="authors">Ebrahim Norouzi · Jörg Waitelonis · Harald Sack<br>
<span>FIZ Karlsruhe – Leibniz Institute for Information Infrastructure · Karlsruhe Institute of Technology (KIT), Institute AIFB</span></p>

<p class="links" markdown>[Code and records](https://github.com/ISE-FIZKarlsruhe/context-or-skill) [Benchmark](benchmark.md) [Results](results.md) [Explore the records](explore.md) [Run the service](deployment.md) [Cite](cite.md)</p>

</div>

<p class="lead">The MatWerk Knowledge Graph indexes the people, organisations, datasets, software, instruments and
facilities of NFDI-MatWerk, the materials science and engineering consortium of Germany's National Research Data
Infrastructure. It has a public SPARQL endpoint, but no natural-language access. This site documents the
interface we built for it: a REST and MCP service that writes the SPARQL query for a question and runs it, the
skill behind its agents, and the evaluation that chose the service's defaults.</p>

The graph is modelled on the Basic Formal Ontology (BFO): names, identifiers and contact details sit on nodes of
their own. A large language model (LLM) that has not seen the graph guesses IRIs and paths that do not exist, and
its queries run but return nothing. We therefore asked which help a deployment should give the model: context
retrieved from the graph's own published artifacts in a single prompt, or tools to explore the endpoint, steered
by the model itself or by a written skill. Seven open-weight LLMs that the consortium can host itself, from 8B to
117B parameters, and Claude Opus 5.5 as a reference answered 56 questions derived from the maintainers' published
SPARQL queries in eight configurations.

<div class="facts">
<div><div class="num">0.0</div><div class="lab">value F1 of every open model without context (zero-shot, S0)</div></div>
<div class="single"><div class="num">25.6</div><div class="lab">the maintainers' patterns in one prompt (S3), the best single pass on average</div></div>
<div class="agent"><div class="num">49.6</div><div class="lab">the skill-guided agent (A2), against 23.4 for the single pass with the same context (S5)</div></div>
<div class="agent"><div class="num">81.4 <small>in 28 s</small></div><div class="lab">Qwen3.5 27B with the LLM-guided agent (A1) on one GPU; Claude Opus 5.5: 76.1</div></div>
</div>

--8<-- "docs/assets/fig/overview.html"

## Three deployment decisions

<dl class="decisions" markdown>
<dt>Which context to prepare</dt>
<dd markdown>The maintainers' 22 published SPARQL queries as examples (S2, 25.1) and their ontology design
patterns (S3, 25.6) lift the single pass from nothing. Ontology elements alone do not (S1, 1.0), and next to the
examples they lower F1 (S4, 18.9). Both catalogues already exist for human users, so keeping them current also
keeps the service's context current. [Accuracy](results.md#which-context-to-prepare)</dd>

<dt>Whether exploring the endpoint pays</dt>
<dd markdown>With the same context as S5, an agent that searches labels, profiles classes, finds paths and runs
its drafts roughly doubles the single pass (A1 44.1, A2 49.6 against 23.4), including on the questions whose own
source query is among the examples, at three to six times the time.
[Accuracy](results.md#single-pass-or-exploration) · [Time and tokens](cost.md)</dd>

<dt>Who should guide the agent</dt>
<dd markdown>Following the skill's method helps five of the seven open models and the mean by 5.5 points
(p = 0.025, not significant after Holm's correction). Qwen3.5 9B loses with it, Qwen3.5 27B steers itself as well,
and Claude Opus 5.5 does better without it: the choice is best made per model.
[Accuracy](results.md#llm-guided-or-skill-guided-agent) · [Models](models.md)</dd>
</dl>

The service follows these results: by default it runs the LLM-guided agent with Qwen3.5 27B; the same model's
single pass with examples is its fast mode (50.4 F1 in 8.7 s); and all eight configurations remain available
through the REST API and the MCP server. The skill and its tool run in Claude and in other agents that load
skills, and the skill-guided agent runs its method with any LLM the service supports.

## What the repository holds

| part | where | what it is |
|---|---|---|
| Service | `app/`, `docker-compose.yml` | REST API (`POST /ask`) and MCP server for the eight configurations; a web query interface |
| Skill | `.claude/skills/sparql-kg-qa/` | the method (`SKILL.md`) and the endpoint tool `kgq.py`, for Claude and other LLMs |
| Benchmark | `data/benchmark/`, `data/crosskg/matwerk/` | 56 questions with gold queries on release v2.2.1, 22 development questions, the example pool and the patterns |
| Records | `results/crosskg_v2/matwerk/` | one record per model, configuration and question, the agents' episodes and logged prompts |
| Evaluation | `scripts/crosskg/`, `scripts/eval_odp_ablation.py` | the runs, rescoring, and the tables of the paper (`matwerk_tables.py`) |
| This site | `docs/`, `scripts/build_site_*.py` | every figure, table and data file on these pages, computed from the records |

!!! info "How the numbers on this site are made"
    Every figure, table and data file is computed from the per-question records by the builders
    `scripts/build_site_*.py` ([Reproduce](reproduce.md)). Means, confidence intervals and tests come from
    `scripts/crosskg/matwerk_tables.py`, which reproduces the tables of the paper cell for cell. Each figure has a
    *Data* table with the numbers it shows, and every record can be opened on
    [Explore the records](explore.md).
