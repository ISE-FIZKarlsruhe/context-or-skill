# Context or Skill? Natural-language question answering over the MatWerk Knowledge Graph

Code, benchmark, prompts and per-question records of the paper *Context or Skill? Natural-Language
Question Answering over the MatWerk Knowledge Graph* (E. Norouzi, J. Waitelonis, H. Sack; under review).

**Site:** <https://ise-fizkarlsruhe.github.io/context-or-skill/>: the results with interactive figures, every
record to browse, the action ablation, the deployment guide and the query interface.

The [MatWerk Knowledge Graph](https://nfdi.fiz-karlsruhe.de/matwerk/) indexes the people, organisations,
datasets, software, instruments and facilities of NFDI-MatWerk. Its BFO-based modelling puts names,
identifiers and contact details on nodes of their own, so a large language model (LLM) that guesses IRIs
and paths fails on it. This repository holds:

- **a natural-language interface** to the graph: a REST service (`POST /ask`) and an MCP server that answer
  a question with a SPARQL query, its result rows and a short answer, in eight configurations;
- **the `sparql-kg-qa` skill** (a written method and the `kgq` endpoint tool), for Claude and for other
  LLMs;
- **the benchmark**: 56 questions with gold queries on the pinned release v2.2.1, derived from the
  maintainers' 22 published SPARQL queries, each with a complexity class;
- **the evaluation** scripts and the **per-question records** of seven open-weight models and Claude
  Opus 5.5, from which `scripts/crosskg/matwerk_tables.py` recomputes the paper's tables.

## The eight configurations

| ID | what the LLM gets | how it answers |
|---|---|---|
| S0 | the question (zero-shot) | one call |
| S1 | 10 ontology elements (classes and properties, retrieved by similarity) | one call |
| S2 | 3 SPARQL query examples (of the maintainers' 22 published queries) | one call |
| S3 | 3 patterns (of the maintainers' ontology design patterns, 24 converted) | one call |
| S4 | S1 + S2 | one call |
| S5 | S1 + S2 + S3 | one call |
| A1 | the context of S5 and a schema overview: LLM-guided agent | the LLM chooses every action (`SEARCH`, `CLASS`, `PATHS`, `DESCRIBE`, `RUN`, `FINAL`), at most 10 replies |
| A2 | the same: skill-guided agent | the skill's method is the system prompt, and the program names the next step and checks the answer |

Value F1 (%) on the 56 questions, mean of the seven open models, and seconds per question
([all tables](results/crosskg_v2/matwerk/tables.md)):

| | S0 | S1 | S2 | S3 | S4 | S5 | A1 | A2 |
|---|---|---|---|---|---|---|---|---|
| value F1 | 0.0 | 1.0 | 25.1 | 25.6 | 18.9 | 23.4 | 44.1 | 49.6 |
| seconds | 4.3 | 6.2 | 7.0 | 6.1 | 10 | 10 | 30 | 56 |

The best open combination, Qwen3.5 27B with A1, reaches 81.4 in 28 s per question on one GPU, on par
with Claude Opus 5.5 (76.1 with A1).

## Quick start (Docker)

```bash
cp .env.example .env          # LLM provider, model, endpoint; see the comments in the file
bash run.sh                   # builds and starts the stack, pulls the model, builds the indexes, smoke test
```

or step by step:

```bash
docker compose up -d --build                               # ollama, api (port 8000), docs (port 8001), on 127.0.0.1
docker compose exec ollama ollama pull qwen3.5:27b         # the default model; it needs a GPU
docker compose exec api bash scripts/rebuild_indexes.sh    # ontology elements + SPARQL query examples
curl -s localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"question": "What is the email address of Stephan Wulfinghoff?", "config": "A1"}'
```

The service queries the live endpoint (`SPARQL_ENDPOINT` in `.env`). The Docker image runs with the
evaluated settings (`SERVICE_PROFILE=evaluated`, see `app/service_profile.py`): the prompt, the embedder,
the indexes, the patterns and the decoding of the evaluation; `GET /health` reports any deviation. To use
the GPU in the Ollama container, uncomment its `deploy` block in `docker-compose.yml`. The documentation
site is served at `http://localhost:8001/context-or-skill/` (`docs/`), with the query interface at
`http://localhost:8001/context-or-skill/ui/`. The three ports are published on 127.0.0.1 only, because the
API has no authentication ([Running it for others](https://ise-fizkarlsruhe.github.io/context-or-skill/deployment/#running-it-for-others)).

### REST API

- `POST /ask` with `question`, optional `config` (`S0`–`S5`, `A1`, `A2`; default `DEFAULT_CONFIG`, i.e.
  A1), `model` (`provider|model`, e.g. `ollama|qwen3.5:27b` or `anthropic|claude-opus-5-5`), `execute`
  and `include_trace`. The response holds the `sparql`, its `validation`, the `results`, an `answer`, the
  retrieved context and, for the agents, the episode (`agent`).
- `GET /configs`, `GET /health`, `GET /models`, `GET /examples`, `POST /index/rebuild`.

S2 is the fast mode (Qwen3.5 27B: 50.4 F1 in about 9 s).

### MCP server

`.mcp.json` registers the server for Claude Code (`docker compose exec -T api python -m app.mcp_server`;
allow long tool timeouts for the agents). Tools: `ask` and `generate_sparql` (any configuration),
`sparql_query`, `search_by_label`, `get_resource`, `list_instances`, `explore_class_hierarchy`,
`list_top_classes`, `search_ontology_terms`, `search_examples`, `list_examples`, `rebuild_index`.

## The skill, for Claude and for other LLMs

[`.claude/skills/sparql-kg-qa/`](.claude/skills/sparql-kg-qa/SKILL.md) holds the method (`SKILL.md`) and
its tool (`scripts/kgq.py`, Python 3.8+, standard library only). The tool connects to any SPARQL endpoint
and offers `connect`, `search`, `class`, `paths`, `describe` and `run`; the method grounds every term in
the endpoint, finds the path the instances actually use, and checks the result counts. Nothing in it is
specific to the MatWerk KG.

- **Claude Code** loads it when you work in a clone of this repository; to have it everywhere, copy the
  folder to `~/.claude/skills/sparql-kg-qa/`.
- **Claude apps and the Claude API**: zip the folder and add it as a custom skill (code execution must be
  enabled):
  ```bash
  cd .claude/skills && python -m zipfile -c ../../sparql-kg-qa.zip sparql-kg-qa/
  ```
- **Other agents** that read skills in this format (a folder with `SKILL.md`) use the same folder; any
  agent with a shell tool can follow `SKILL.md` as its instructions and run `kgq.py`.
- **Any LLM, without tools of its own**: the skill-guided agent A2 (`app/agent.py`) runs the skill's
  method for the model, with the same actions over a plain-text protocol, as evaluated with the open
  models. Through the service: `{"question": "...", "config": "A2", "model": "ollama|qwen3.5:27b"}`. In
  Python, for any endpoint and without the MatWerk context: in the `api` container (`docker compose exec
  api python`), or from the repository's root on the host after `pip install -r requirements.txt`, with
  Ollama's address set before the import:
  ```python
  import os
  os.environ.setdefault("OLLAMA_BASE_URL", "http://localhost:11434")  # on the host; the api container has it from .env
  from app.agent import KGAgent
  agent = KGAgent(endpoint="https://nfdi.fiz-karlsruhe.de/matwerk/sparql", lenient_skips=True)
  out = agent.answer("Which software tools are written in Fortran?",
                     provider="ollama", model="qwen3.5:27b", method="skill")
  print(out["sparql"])
  ```

## Reproducing the evaluation

The records were computed on a pinned snapshot of release v2.2.1 (Zenodo,
[doi:10.5281/zenodo.23531121](https://doi.org/10.5281/zenodo.23531121)), served by Virtuoso 7.2 with the
limits of the live store.

```bash
python3 scripts/kg_snapshot.py fetch                  # dumps + ontology graphs -> data/kg_snapshot/v2.2.1/
bash scripts/kg_snapshot_virtuoso.sh                  # Virtuoso 7.2 in Docker on :8890
bash scripts/rebuild_indexes.sh                       # ontology elements of the release
# open models (Ollama, one GPU per chain; the evaluation used two A100 80 GB)
OLLAMA_BASE_URL=http://127.0.0.1:11434 MODELS="qwen3.5:27b gpt-oss:120b" bash scripts/crosskg/run.sh
# Claude Opus 5.5 (ANTHROPIC_API_KEY in .env)
bash scripts/crosskg/run_api.sh
# score stored records again (reply extraction, queries that timed out on a busy endpoint)
python3 scripts/crosskg/rescore.py --root results/crosskg_v2 [--timeouts]
# the tables of the paper, from the records
python scripts/crosskg/matwerk_tables.py --out results/crosskg_v2/matwerk/tables.md
```

`run.sh` runs the single passes (phase 1) and then the agents (phase 2) for every model, keeps finished
records and retries failed ones when it is started again. Decoding is greedy and seeded (temperature 0,
seed 42), with a 32k context and at most 4,096 output tokens; reasoning is off where a model allows it.
`SMOKE=1` runs one question per complexity class. `scripts/crosskg/show_records.py` prints records
question by question, `scripts/crosskg/prompt_examples.py` renders the logged prompts.

**Records** (`results/crosskg_v2/matwerk/test/<model>/`): `eval_raw.json` holds one record per question
and configuration (`config` `s0`–`s5`, `a1`, `a2`): the question, the gold and the predicted query, value
F1 (`f1_values`, the paper's primary metric), row F1 (`f1`), precision, recall, the execution outcome,
seconds, tokens and, for the agents, steps; `agent_traces.jsonl` the agents' episodes; `prompt_log.jsonl`
every prompt of two example questions; `eval_summary.csv` and `eval_per_llm.csv` the means.

### What carries the agents' gain: the action ablation

`scripts/crosskg/run_action_ablation.sh` runs A1 and A2 again in full and without one action each
(SEARCH, CLASS, PATHS, DESCRIBE, RUN), without CLASS and PATHS together (either can show the
intermediate node a value sits on), and with RUN alone. Of A2's five aids, the three observation aids
(copyable triple patterns, NOTE lines, protocol feedback on an unreadable reply) are given to A1
together (`a1_obs`), so that it differs from A2 only in the written method, the next-step coach and
the final-answer checks; A2 runs without the coach (`a2_nocoach`), without the checks (`a2_nochecks`)
and without both (`a2_method`, which keeps the written method and the observation aids). No
configuration isolates one of the three observation aids. A removed action leaves the prompt's action
list, is refused when the model writes it (the reply is spent), and is never named by the program;
without RUN, no query the model wrote runs during the episode: A2's program does not run its final
query either. The full agents run again with the current endpoint tool (SEARCH corrected on
28 November 2026), so every difference is against that re-run, not against the paper's records.

```bash
OLLAMA_BASE_URL=http://127.0.0.1:11434 MODELS="qwen3.5:27b ministral-3:8b" \
  nohup bash scripts/crosskg/run_action_ablation.sh > action_gpu0.out 2>&1 &
python3 scripts/crosskg/rescore.py --root results/action_ablation --timeouts     # when it has finished
python3 scripts/crosskg/action_tables.py --root results/action_ablation
```

`action_tables.py` reports which actions the agents use per complexity class, the effect of removing
each (paired tests, Holm's correction) overall, per class, per model and per question, what A2's
observation aids (together), its written method, its coach and its checks add, where the model saw
each IRI of its final query first (provenance), and how often a model rebuilds a removed action with a
RUN query of its own. On the paper's records (`--root results/crosskg_v2`) it gives the usage tables.

The ablation's records are in `results/action_ablation/`: the seven open models in 20 configurations
(`eval_raw.json`, `agent_traces.jsonl` and the CSVs; the prompt logs are left out for their size). A cell
with fewer than 90% of the 56 questions enters no mean and no test; the site's
[action ablation](https://ise-fizkarlsruhe.github.io/context-or-skill/ablation/) page lists them.

## Data

| path | content |
|---|---|
| `data/benchmark/matwerk-cq-v2.2.1.json` | the 56 test questions with gold queries, source query, answer size and release |
| `data/benchmark/matwerk-published-queries-v2.2.1.json` | the maintainers' 22 published queries, repaired for v2.2.1 |
| `data/benchmark/matwerk-kg.json`, `matwerk-kg-examples.json` | the earlier benchmark (44 gold queries); its 22 competency questions are the development questions |
| `data/benchmark/gold_repair_v2.2.1.json`, `GOLD_REPAIR_v2.2.1.md`, `KG_ISSUES_v2.2.1.md` | what release v2.2.1 broke and how each gold query was repaired (`scripts/apply_gold_repair.py`, `scripts/check_gold.py`) |
| `data/crosskg/matwerk/` | the evaluation's inputs, built by `scripts/crosskg/prepare_matwerk.py`: test questions, example pool, development questions |
| `data/patterns/matwerk_maintainer_patterns.json` | the maintainers' patterns, converted with instance counts and attribute coverage (`scripts/build_matwerk_patterns.py`) |
| `data/ontology_snapshots/` | the ontology graphs served with release v2.2.1 |

The MatWerk KG publishes contact details of consortium members; e-mail addresses appear in gold answers and
records as they do in the graph.

## Layout

```
app/                  the service: REST API (main.py), MCP server, configurations, retrieval, agents
.claude/skills/       the sparql-kg-qa skill (SKILL.md, scripts/kgq.py)
scripts/              snapshot, indexes, patterns, gold repair, evaluator (eval_odp_ablation.py)
scripts/crosskg/      the evaluation runs, rescoring, tables (kg_env.sh, run.sh, run_api.sh, ...)
data/                 benchmark, example pool, patterns, ontology snapshot
results/crosskg_v2/   the per-question records
results/action_ablation/  the action ablation's records
results/fable52/      Claude Fable 5.2, run after the paper (in none of its means or tests)
tests/                tests of the service (pytest)
docs/                 the documentation site (MkDocs) with the query interface; scripts/build_site_*.py
                      compute its figures and data from the records
```

## Licence and citation

MIT licence ([LICENSE](LICENSE)) for code, benchmark and records. The MatWerk KG release v2.2.1 is
published under the MIT licence (as on its Zenodo record). The ontology graphs in `data/ontology_snapshots/`
keep their own licences, as each ontology's header states: BFO 2020 CC BY 4.0, MWO 3.0.2 and the NFDIcore
extension 3.0.5 CC0 1.0. Please cite the software and the MatWerk KG release ([CITATION.cff](CITATION.cff));
the paper's reference will follow once it is published.

The authors acknowledge support from the NFDI-MatWerk consortium, funded by the Deutsche
Forschungsgemeinschaft (DFG) – project number 460247524.
