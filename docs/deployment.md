---
title: Deployment
---

<p class="kicker">Use it</p>

# Deployment

<p class="lead">The service answers a question about the MatWerk KG with a SPARQL query, the query's rows and a
short answer, in any of the eight evaluated configurations. It runs as three Docker containers on one machine;
with the default model, that machine needs a GPU.</p>

<div class="arch" role="img" aria-label="Architecture: clients send a question to the service; the service retrieves context, asks the LLM, runs SPARQL on the MatWerk endpoint and returns the query, its rows and an answer.">
<div class="arch-box">
<b>Clients</b>
<span>the query interface on this site</span>
<span>scripts and notebooks: <code>POST /ask</code></span>
<span>Claude and other MCP clients</span>
</div>
<div class="arch-arrow"><span class="fwd">question</span><span class="back">query, rows, answer</span></div>
<div class="arch-box arch-main">
<b>Service</b> <small>container <code>api</code>, port 8000</small>
<span>retrieval of ontology elements, SPARQL query examples and patterns</span>
<span>single pass S0–S5, or an agent (A1, A2) that explores the endpoint with the <code>kgq</code> tool</span>
<span>validation and execution of the final query</span>
</div>
<div class="arch-arrow"><span class="fwd">SPARQL</span><span class="back">rows</span></div>
<div class="arch-box">
<b>MatWerk KG</b>
<span>public SPARQL endpoint, read only</span>
</div>
<div class="arch-down"><span class="fwd">prompt</span><span class="back">reply</span></div>
<div class="arch-box arch-llm">
<b>LLM</b> <small>container <code>ollama</code>, port 11434</small>
<span>an open model on your GPU, or an API: Anthropic, OpenAI, Google Gemini, Hugging Face</span>
</div>
</div>

| container | port | what it does |
|---|---|---|
| `api` | 8000 | the REST API (`POST /ask`) and the MCP server; retrieval indexes in `data/service/index` |
| `ollama` | 11434 | serves the open model; its models persist in the volume `ollama_data` |
| `docs` | 8001 | this documentation, served by MkDocs from `docs/` |

Compose publishes the three ports on `127.0.0.1`, so they answer only on this machine
([Running it for others](#running-it-for-others)).

## Requirements

- Docker with Compose v2.
- For the default model, Qwen3.5 27B, a GPU with the NVIDIA Container Toolkit. With the 32k context of the
  evaluation it took about 19 GB of GPU memory in our runs on an A100.
- Without a GPU, use a smaller open model or an API provider. A single pass then still answers in seconds, but an
  agent on a CPU takes several minutes per question.
- Network access to the MatWerk endpoint (`https://nfdi.fiz-karlsruhe.de/matwerk/sparql`), to the Ollama model
  registry and, for the first index build, to Hugging Face for the embedder (`all-mpnet-base-v2`, stored in the
  volume `hf_cache`).

## Start the service

```bash
git clone https://github.com/ISE-FIZKarlsruhe/context-or-skill
cd context-or-skill
cp .env.example .env     # provider, model and endpoint (see the comments)
bash run.sh              # start the stack, pull the model, build the indexes, test
```

or step by step:

```bash
# ollama, api (port 8000) and docs (port 8001), on 127.0.0.1
docker compose up -d --build
# the default model
docker compose exec ollama ollama pull qwen3.5:27b
# the retrieval indexes: ontology elements and SPARQL query examples
docker compose exec api bash scripts/rebuild_indexes.sh
curl -s localhost:8000/health
```

To give the Ollama container the GPU, uncomment the `deploy` block of the `ollama` service in
`docker-compose.yml` and start the stack again. `docker compose exec ollama ollama ps` then lists the loaded model
with `100% GPU`.

`GET /health` reports the status (`ok`, `degraded` or `error`), the provider, model and default configuration,
the index, and every setting that deviates from the evaluated ones. The image sets `SERVICE_PROFILE=evaluated`, so
an unset variable takes the value the evaluation used:

| setting | evaluated value | meaning |
|---|---|---|
| `DEFAULT_CONFIG` | `A1` | the configuration of a request that names none |
| `PROMPT_STYLE`, `DEFAULT_LIMIT` | `v2`, `0` | the evaluation's prompt, without an instruction to add a `LIMIT` |
| `EMBED_PROVIDER` | `local` | sentence-transformers `all-mpnet-base-v2` for retrieval |
| `OLLAMA_NUM_CTX`, `OLLAMA_NUM_PREDICT` | `32768`, `4096` | context window and output tokens |
| `OLLAMA_TEMPERATURE`, `OLLAMA_SEED` | `0`, `42` | greedy, seeded decoding |
| `OLLAMA_THINK` | `false` | reasoning off where the model allows it (gpt-oss: its lowest effort) |

A value set in `.env` wins; `SERVICE_PROFILE=off` keeps the library defaults instead.

## Ask a question

```bash
curl -s localhost:8000/ask -H 'Content-Type: application/json' -d '{
  "question": "Which software tools are written in Fortran?",
  "config": "A1",
  "include_trace": true
}'
```

| field | default | meaning |
|---|---|---|
| `question` | | the question in natural language |
| `config` | `DEFAULT_CONFIG` | `S0`–`S5` or `A1`, `A2` |
| `model` | the model in `.env` | `provider|model`, e.g. `ollama|qwen3.5:27b` or `anthropic|claude-opus-5-5` |
| `execute` | `true` | run the final query and summarise its rows |
| `include_trace` | `false` | agents only: return the episode, every action with its observation |

The response holds the `sparql`, its `validation`, the `results`, the `answer`, the retrieved context and, for
the agents, the episode. `GET /configs` lists the configurations, `GET /models` the models the service can reach,
`GET /examples` the SPARQL query examples; `POST /index/rebuild` rebuilds the indexes.

The [query interface](ui.md) on this site sends the same request from your browser and shows the query, its rows
and the agent's episode. It connects to `http://localhost:8000`; for a service on a remote machine, forward the
port first:

```bash
ssh -N -L 8000:localhost:8000 user@gpu-server
```

## Choose a configuration

Each configuration's value F1 on the 56 test questions and seconds per question. Qwen3.5 27B is the service's
default model and the best open model of the evaluation; the open models' mean is over all seven.

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/deploy_configs.md"

</div>

- **A1, the default.** Qwen3.5 27B with the LLM-guided agent gives the best answers of any open model and
  configuration (81.4 in 28 seconds).
- **S2, the fast mode.** One call with three SPARQL query examples: 50.4 in about 9 seconds with Qwen3.5 27B.
- **A2 for models that follow a method better than they plan.** The skill-guided agent raises the open models' mean
  from 44.1 (A1) to 49.6 (not significant after Holm's correction) and helps five of the seven, most of all
  Ministral 3 8B (+20.6), gpt-oss 20B (+11.8) and OLMo 3.1 32B (+9.5). It lowers Qwen3.5 9B (−9.6) and Claude
  Opus 5.5 (−6.6) and leaves Qwen3.5 27B about level (−1.1) ([Models](models.md)).
- **S0 and S1** answer almost nothing with an open model: the graph's IRIs and paths cannot be guessed.

## Models and providers

| provider | `.env` | `model` in a request | evaluated |
|---|---|---|---|
| Ollama, on your machine | `LLM_PROVIDER=ollama`, `GEN_MODEL`, `OLLAMA_BASE_URL` | `ollama|qwen3.5:27b` | seven open models, 8B to 117B ([Models](models.md)) |
| Anthropic | `ANTHROPIC_API_KEY`, `ANTHROPIC_GEN_MODEL` | `anthropic|claude-opus-5-5` | Claude Opus 5.5; Claude Fable 5.2, run after the paper ([Models](models.md#claude-fable-52-added-after-the-paper)) |
| OpenAI | `OPENAI_API_KEY`, `OPENAI_GEN_MODEL` | `openai|<model>` | no |
| Google Gemini | `GEMINI_API_KEY`, `GEMINI_GEN_MODEL` | `gemini|<model>` | no |
| Hugging Face Inference | `HF_API_KEY`, `HF_GEN_MODEL` | `huggingface|<model>` | no |

`LLM_PROVIDER` and the provider's model in `.env` set the default; a request's `model` field overrides both, and
`GET /models` lists the pulled Ollama models and, per cloud provider, whether a key is set. Any model Ollama serves
can be pulled and named; the evaluation shows that size is not decisive, and that whether a model should follow
the skill is best decided per model. With an API provider, every question and the retrieved context leave your
infrastructure.

To measure a model on the benchmark before you deploy it, run the evaluation for it
([Reproduce](reproduce.md#evaluate-another-model)).

## MCP server

`.mcp.json` registers the server for Claude Code; it runs inside the `api` container over stdio:

```json
{"mcpServers": {"matwerk-kg": {"type": "stdio", "command": "docker",
  "args": ["compose", "exec", "-T", "api", "python", "-m", "app.mcp_server"], "cwd": "."}}}
```

| tool | what it does |
|---|---|
| `ask`, `generate_sparql` | answer a question in any configuration; or only write its query |
| `sparql_query` | run a SPARQL query on the endpoint |
| `search_by_label`, `get_resource` | find nodes by label; describe one node |
| `list_instances`, `explore_class_hierarchy`, `list_top_classes` | browse classes and their instances |
| `search_ontology_terms`, `search_examples`, `list_examples` | the retrieval behind S1 and S2 |
| `rebuild_index` | rebuild the retrieval indexes |

An agent takes up to a few minutes on a slow machine: raise the client's tool timeout (in Claude Code, for example,
`MCP_TOOL_TIMEOUT=600000`).

## The skill for Claude and other LLMs

[`.claude/skills/sparql-kg-qa/`](https://github.com/ISE-FIZKarlsruhe/context-or-skill/tree/main/.claude/skills/sparql-kg-qa)
holds the method (`SKILL.md`) and its tool (`scripts/kgq.py`, Python 3.8 or later, standard library only). The tool
connects to any SPARQL endpoint and offers `connect`, `search`, `class`, `paths`, `describe` and `run`; the method
grounds every term in the endpoint, finds the path the instances actually use, and checks the result counts.
Nothing in it is specific to the MatWerk KG.

=== "Claude Code"

    Loaded when you work in a clone of the repository. To have it in every project, copy the folder to
    `~/.claude/skills/sparql-kg-qa/`:

    ```bash
    mkdir -p ~/.claude/skills && cp -r .claude/skills/sparql-kg-qa ~/.claude/skills/
    ```

=== "Claude apps and API"

    Zip the folder and add it as a custom skill; code execution must be enabled:

    ```bash
    cd .claude/skills && python -m zipfile -c ../../sparql-kg-qa.zip sparql-kg-qa/
    ```

=== "Other agents"

    Agents that read skills in this format (a folder with `SKILL.md`) use the same folder. Any agent with a shell
    tool can follow `SKILL.md` as its instructions and run `kgq.py`.

=== "Any LLM, without tools"

    The skill-guided agent A2 runs the skill's method for the model, with the same actions over a plain-text
    protocol, as evaluated with the open models. Through the service:
    `{"question": "...", "config": "A2", "model": "ollama|qwen3.5:27b"}`. In Python, for any endpoint: in the `api`
    container (`docker compose exec api python`), or from the repository's root on the host after
    `pip install -r requirements.txt`, with Ollama's address set before the import:

    ```python
    import os
    os.environ.setdefault("OLLAMA_BASE_URL", "http://localhost:11434")  # on the host; the api container has it from .env
    from app.agent import KGAgent
    agent = KGAgent(endpoint="https://nfdi.fiz-karlsruhe.de/matwerk/sparql", lenient_skips=True)
    out = agent.answer("Which software tools are written in Fortran?",
                       provider="ollama", model="qwen3.5:27b", method="skill")
    print(out["sparql"])
    ```

## Running it for others

!!! warning "The service has no authentication"
    The API accepts requests from any origin and has no login; `POST /index/rebuild` rebuilds the indexes, and
    Ollama's API pulls, deletes and runs models. `docker-compose.yml` therefore publishes the three ports (8000,
    8001 and 11434) on `127.0.0.1` only: they answer on this machine, and the containers reach one another over the
    Compose network. From another machine, use an SSH tunnel ([Ask a question](#ask-a-question)). To serve others,
    put port 8000 behind a reverse proxy with HTTPS and authentication on the same host. To publish a port on the
    network deliberately, remove `127.0.0.1:` from its line in `docker-compose.yml` (for example `"8000:8000"`) and
    run `docker compose up -d` again; anyone who can reach the machine can then use that port.

A shared deployment needs a host with a GPU (or an API key), a reverse proxy in front of port 8000, and the
query interface pointed at the proxy's address. The answers come from the live graph, which changes with each
release; the evaluation ran on a pinned snapshot of release v2.2.1, so the live graph can answer some questions
differently from the records on this site.

To read this documentation from your own deployment, `docker compose up -d docs` serves it at
`http://localhost:8001/context-or-skill/`; without Docker, run `pip install "mkdocs-material>=9.5,<10"` and
`mkdocs serve -a localhost:8001` in the repository's root, and open the same address.

## When something fails

| symptom | cause | remedy |
|---|---|---|
| `/health` is `error`: the embedder is not installed | the image was built before the embedder was added | `docker compose up -d --build` |
| `/health` is `error`: the index was built with another embedder | `EMBED_PROVIDER` changed after the index build | rebuild the indexes, or set `EMBED_PROVIDER` back |
| `/health` is `degraded` | an index or data file is missing, so retrieval returns nothing | `docker compose exec api bash scripts/rebuild_indexes.sh` |
| an agent takes minutes per question | the model runs on the CPU | enable the GPU (`deploy` block); `ollama ps` shows where the model runs |
| `/ask` returns 503 | the SPARQL endpoint failed during an agent's episode | check that the endpoint answers, then ask again |
| `/ask` returns 500 with a provider error | the LLM cannot be reached, or its API key is missing | check `GET /models`, `docker compose ps` and the key in `.env` |
| `/ask` with an `anthropic|…` model returns 500: `No module named 'anthropic'` | the image was built before the Anthropic SDK was added to `requirements.txt` | `docker compose up -d --build` |
| a query runs but returns no rows | the question needs a path the model did not find | try an agent (A1 or A2) and read its episode |
