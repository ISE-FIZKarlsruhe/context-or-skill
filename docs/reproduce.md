---
title: Reproduce the evaluation
---

<p class="kicker">Use it</p>

# Reproduce the evaluation

<p class="lead">Every number on this site is computed from the per-question records in <code>results/</code>. This
page shows how to produce them again: the pinned snapshot of the graph, the runs of the open and the API models,
rescoring, the tables of the paper, the action ablation, and the figures of this site.</p>

## What you need

- Python 3.12 with `pip install -r requirements.txt` (the evaluation's scripts; the service itself runs in Docker).
- Docker, for Virtuoso 7.2 serving the snapshot of release v2.2.1 on port 8890.
- For the open models, Ollama and a GPU. The evaluation ran two chains of models in parallel, one per 80 GB A100.
- For Claude, `ANTHROPIC_API_KEY` in `.env`. The 448 records of one model (56 questions × 8 configurations) cost
  US$ 17.43 with Claude Opus 5.5 and, in a run after the paper, US$ 35.81 with Claude Fable 5.2
  ([Time and cost](cost.md)).

## From the snapshot to the tables

<ol class="steps" markdown>
<li markdown>**The graph.** Fetch the dumps and ontology graphs of release v2.2.1
([doi:10.5281/zenodo.23531121](https://doi.org/10.5281/zenodo.23531121)) and serve them with the limits of the
live store:

```bash
python3 scripts/kg_snapshot.py fetch          # -> data/kg_snapshot/v2.2.1/
bash scripts/kg_snapshot_virtuoso.sh          # Virtuoso 7.2 in Docker on :8890
bash scripts/rebuild_indexes.sh               # the ontology elements of v2.2.1
```
</li>
<li markdown>**The open models.** `run.sh` runs the single passes (phase 1) and then the agents (phase 2) for every
model, keeps finished records and retries failed ones when started again. `SMOKE=1` runs one question per
complexity class first.

```bash
OLLAMA_BASE_URL=http://127.0.0.1:11434 MODELS="qwen3.5:27b gpt-oss:120b" \
  bash scripts/crosskg/run.sh
```

On a server with two GPUs, start one Ollama server per GPU and one chain per server, detached:

```bash
export OLLAMA_VULKAN=0 GGML_VK_VISIBLE_DEVICES=-1
CUDA_VISIBLE_DEVICES=0 OLLAMA_HOST=127.0.0.1:11434 \
  nohup ollama serve > ollama0.log 2>&1 &
CUDA_VISIBLE_DEVICES=1 OLLAMA_HOST=127.0.0.1:11435 \
  nohup ollama serve > ollama1.log 2>&1 &
OLLAMA_BASE_URL=http://127.0.0.1:11434 \
  MODELS="qwen3.5:27b gemma4:12b gpt-oss:20b qwen3.5:9b" \
  nohup bash scripts/crosskg/run.sh > gpu0.out 2>&1 &
OLLAMA_BASE_URL=http://127.0.0.1:11435 \
  MODELS="ministral-3:8b gpt-oss:120b olmo-3.1:32b-instruct" \
  nohup bash scripts/crosskg/run.sh > gpu1.out 2>&1 &
```

The two Vulkan variables keep each server on its own CUDA device; without them, a recent Ollama also finds the
other GPU through Vulkan. Each model writes to its own folder, so two chains never write the same file, and a
lock stops a second run in the same folder.
</li>
<li markdown>**Claude.** The same configurations, prompts and records, with the API key from `.env`; the effort is
`medium`, and no fallback model answers on a refusal:

```bash
bash scripts/crosskg/run_api.sh
```
</li>
<li markdown>**Rescoring.** Score the stored records again, for example after a change to reply extraction, or to
decide queries that timed out on a busy endpoint by running them once more on the idle one:

```bash
python3 scripts/crosskg/rescore.py --root results/crosskg_v2 --timeouts
```
</li>
<li markdown>**The tables of the paper.**

```bash
python scripts/crosskg/matwerk_tables.py --out results/crosskg_v2/matwerk/tables.md
```
</li>
<li markdown>**This site.** The builders read the records and write the figures, tables and data files under
`docs/assets/`; MkDocs builds the pages:

```bash
python scripts/build_site_figures.py       # figures and tables of every page
python scripts/build_site_explorer.py      # the data of Explore the records
python scripts/build_site_method.py        # prompts, actions and parameters on Method
python scripts/build_site_ablation.py      # the action ablation, from results/action_ablation
pip install "mkdocs-material>=9.5,<10" && mkdocs build --strict
```

A push to `main` that changes `docs/` or `mkdocs.yml` publishes the site through the workflow
`.github/workflows/pages.yml`.
</li>
</ol>

## Settings of the runs

| setting | value | where |
|---|---|---|
| decoding | greedy and seeded: temperature 0, seed 42 | `scripts/crosskg/run.sh` |
| context and output | 32,768 tokens of context, at most 4,096 output tokens | `OLLAMA_NUM_CTX`, `OLLAMA_NUM_PREDICT` |
| reasoning | off where the model allows it; gpt-oss at its lowest effort (`THINK=auto`) | `scripts/crosskg/run.sh` |
| Claude | effort `medium`, one sample per answer, no fallback model | `scripts/crosskg/run_api.sh` |
| agents | at most 10 replies, then one request for the final query | `MAX_STEPS` in `scripts/crosskg/run.sh` |
| endpoint | the pinned snapshot of release v2.2.1 on `:8890` | `scripts/crosskg/kg_env.sh` |

The [Method](method.md) page lists every parameter of retrieval, prompts, agents and statistics.

## The records

`results/crosskg_v2/matwerk/test/<model>/` holds, per model:

| file | content |
|---|---|
| `eval_raw.json` | one record per question and configuration (`config` `s0`–`s5`, `a1`, `a2`): the question, gold and predicted query, value F1 (`f1_values`), row F1 (`f1`), precision, recall, execution outcome, seconds, tokens and, for the agents, replies |
| `agent_traces.jsonl` | the agents' episodes: every reply, its action and the observation |
| `prompt_log.jsonl` | every prompt of two example questions |
| `eval_summary.csv`, `eval_per_llm.csv` | the means |

To read them question by question:

```bash
# the A1 records of the Qwen3.5 models with row F1 = 0 (their value F1 can be higher), with their episodes
python scripts/crosskg/show_records.py --model qwen3.5 --config a1 --zero --trace
# the logged prompts of Qwen3.5 27B (two example questions),
# written to results/crosskg_v2/prompt_examples_qwen3.5_27b.md
python scripts/crosskg/prompt_examples.py --model qwen3.5:27b
```

or browse them on [Explore the records](explore.md).

## Evaluate another model

**An open model.** Pull it with Ollama and name it in `MODELS`; try one question per class first:

```bash
# one question per complexity class, written to results/crosskg_v2_smoke/
SMOKE=1 MODELS="<model:tag>" bash scripts/crosskg/run.sh
# all 56 questions in all eight configurations
MODELS="<model:tag>" bash scripts/crosskg/run.sh
```

The records land in `results/crosskg_v2/matwerk/test/<model_tag>/` (a colon becomes an underscore). To report the
model in the tables, add it to `OPEN` and `NAME` in `scripts/crosskg/matwerk_tables.py`.

**An API model.** `LLMS` takes `provider|model` pairs. Claude Fable 5.2 was evaluated this way after the paper,
with its records kept in a folder of their own so that the paper's tables stay as published
([Models](models.md#claude-fable-52-added-after-the-paper)):

```bash
LLMS="anthropic|claude-fable-5-2" OUT_ROOT=results/fable52 \
  bash scripts/crosskg/run_api.sh
```

To report an API model in the tables, add it to `API` and `NAME` in `scripts/crosskg/matwerk_tables.py`. The
tables are means over the open models, so the script computes them only for a folder with open models' records;
for a folder of its own, such as `results/fable52/`, it says so and writes none.

Both scripts use the same questions, prompts, retrieval and scoring as the paper, so a new model's single-pass
records (S0–S5) compare question by question with those of the paper's eight models. Its agents (A1, A2) run
with the endpoint tool as corrected on 28 November 2026, after the paper's runs, when `SEARCH` stopped listing an
entity that is the only match for a text as a class with 0 instances
([Limits of these results](results.md#limits-of-these-results)); their episodes are therefore not strictly
comparable with the paper's.

## The action ablation

Which of the agents' actions carries their gain is measured by removing each action in turn, CLASS and PATHS
together, and every action but RUN. Of the skill-guided agent's five aids, the three observation aids (triple
patterns, NOTE lines, protocol feedback) are given to A1 together (`a1_obs`), and the coach and the checks are
removed from A2 one at a time (`a2_nocoach`, `a2_nochecks`) and together (`a2_method`, which keeps the written
method and the observation aids); no configuration isolates one observation aid ([Action ablation](ablation.md)):

```bash
OLLAMA_BASE_URL=http://127.0.0.1:11434 MODELS="qwen3.5:27b ministral-3:8b" \
  nohup bash scripts/crosskg/run_action_ablation.sh > action_gpu0.out 2>&1 &
# when it has finished
python3 scripts/crosskg/rescore.py --root results/action_ablation --timeouts
python3 scripts/crosskg/action_tables.py --root results/action_ablation
```

## Tests

```bash
pip install pytest        # not in requirements.txt, which the Docker image installs
python -m pytest tests/
```

The tests cover the service, its concurrency, the endpoint tool's search, and the action ablation (with a scripted
model, so they need no LLM).
