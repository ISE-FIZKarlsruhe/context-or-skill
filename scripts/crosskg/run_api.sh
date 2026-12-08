#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# run_api.sh — the API models on the MatWerk KG, on this PC: the pinned v2.2.1 snapshot in a local
# Docker Virtuoso, API keys from .env. The same configurations, prompts and records as
# scripts/crosskg/run.sh, written to the same folders ($OUT_ROOT/matwerk/test/<model>), so
# scripts/crosskg/matwerk_tables.py reports them side by side with the open models (a new model needs
# an entry in its API and NAME; a folder without the open models' records gets no tables).
#
#   phase 1  S0-S5 single pass   phase 2  A1 LLM-guided agent, A2 skill-guided agent
#
# USAGE (Git Bash on Windows, or any bash):
#   bash scripts/crosskg/run_api.sh
#   LLMS="anthropic|claude-opus-5-5" PHASES=1 bash scripts/crosskg/run_api.sh   # one model, single pass
#   SMOKE=1 bash scripts/crosskg/run_api.sh                                    # one CQ per class first
# Env: LLMS ("anthropic|claude-opus-5-5"), PHASES ("1 2"), OUT_ROOT
#      (results/crosskg_v2), MAX_STEPS (10), SMOKE (0), ANTHROPIC_EFFORT (medium),
#      OPENAI_REASONING_EFFORT (medium), PYTHON (python), DOCKER (docker)
# Claude Opus 5.5 accepts no temperature: each answer is one sample at the stated effort.
# No fallback model is used on a refusal (the record counts it), so every answer is the named model's.
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/../.."                       # -> repo root

PY="${PYTHON:-python}"
command -v "$PY" >/dev/null 2>&1 || PY=python3
export PY
# the project's packages must be importable. On Windows the tested setup is Git Bash with the
# Windows Python; WSL is a separate Linux with its own Python (pip install -r requirements.txt)
if ! $PY -c "import faiss, httpx, numpy, rdflib, sentence_transformers" >/dev/null 2>&1; then
  echo "run_api.sh: '$PY' cannot import the project's packages (faiss, httpx, numpy, rdflib, sentence_transformers)." >&2
  if grep -qi microsoft /proc/version 2>/dev/null; then
    echo "  This shell is WSL. Run the script from Git Bash (cd /c/Users/...), or install requirements.txt here." >&2
  fi
  exit 1
fi
if ! command -v docker >/dev/null 2>&1 && [[ -x "/c/Program Files/Docker/Docker/resources/bin/docker.exe" ]]; then
  export PATH="/c/Program Files/Docker/Docker/resources/bin:$PATH"
fi
DOCKER="${DOCKER:-docker}"
source scripts/crosskg/kg_env.sh
kg_env matwerk

export PROMPT_STYLE=v2
export LLM_TIMEOUT="${LLM_TIMEOUT:-900}"
export ANTHROPIC_EFFORT="${ANTHROPIC_EFFORT:-medium}"
export ANTHROPIC_MAX_TOKENS="${ANTHROPIC_MAX_TOKENS:-16000}"
# cache only the turns of an agent episode (A1, A2): single-pass prompts are sent once, and
# writing them to the cache would cost 1.25x their input price for nothing
export ANTHROPIC_CACHE=conversation
export OPENAI_REASONING_EFFORT="${OPENAI_REASONING_EFFORT:-medium}"
export OPENAI_MAX_COMPLETION_TOKENS="${OPENAI_MAX_COMPLETION_TOKENS:-16000}"
export PROMPT_LOG_IDS="${PROMPT_LOG_IDS:-cq_gq06_1,cq_gq12_2}"
LLMS="${LLMS:-anthropic|claude-opus-5-5}"
read -r -a LLMS <<< "$LLMS"
PHASES="${PHASES:-1 2}"
MAX_STEPS="${MAX_STEPS:-10}"
SMOKE="${SMOKE:-0}"
OUT_ROOT="${OUT_ROOT:-results/crosskg_v2}"
[[ "$SMOKE" == "1" ]] && OUT_ROOT="${OUT_ROOT%/}_smoke"

log() { echo "[$(date '+%F %T')] $*"; }
trap 'log "[stop] interrupted: re-run the same command to resume"; exit 130' INT TERM

configs_for() {
  case "$1" in 1) echo "$CONFIGS_SP" ;; 2) echo "a1 a2" ;; *) echo "" ;; esac
}

log "[cfg] LLMS=${LLMS[*]} PHASES=$PHASES OUT_ROOT=$OUT_ROOT ANTHROPIC_EFFORT=$ANTHROPIC_EFFORT OPENAI_REASONING_EFFORT=$OPENAI_REASONING_EFFORT"

# 1. the pinned MatWerk snapshot on :8890 (Docker Virtuoso)
if ! kg_up "$SPARQL_ENDPOINT"; then
  if $DOCKER ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "$KG_CONTAINER"; then
    log "[endpoint] starting the existing container $KG_CONTAINER"
    $DOCKER start "$KG_CONTAINER" >/dev/null
  else
    log "[endpoint] loading the pinned v2.2.1 snapshot into a new container (a few minutes)"
    DOCKER="$DOCKER" bash scripts/kg_snapshot_virtuoso.sh
  fi
  for i in $(seq 1 60); do kg_up "$SPARQL_ENDPOINT" && break; sleep 5; done
fi
kg_up "$SPARQL_ENDPOINT" || { log "[endpoint] $SPARQL_ENDPOINT does not answer"; exit 1; }
log "[endpoint] $SPARQL_ENDPOINT ok"

# 2. question files and the index of the SPARQL query examples
[[ -s "$KG_DATA/test.json" ]] || $PY scripts/crosskg/prepare_matwerk.py --endpoint "$SPARQL_ENDPOINT"
if [[ ! -s "$EVAL_INDEX_DIR/examples.faiss" || "$EVAL_EXAMPLES_PATH" -nt "$EVAL_INDEX_DIR/examples.faiss" ]]; then
  [[ -s "$KG_TERMS" ]] || bash scripts/rebuild_indexes.sh
  INDEX_DIR="$EVAL_INDEX_DIR" EXAMPLES_PATH="$EVAL_EXAMPLES_PATH" ONTOLOGY_TERMS_PATH="$KG_TERMS" \
  ONTOLOGY_TTL_PATH="$KG_DATA/none.ttl" ALLOW_REMOTE_TTL=false LLM_PROVIDER=local EMBED_PROVIDER=local \
    $PY -c "from app.ontology_index import build_index_files as b; print('  built:', b())"
fi

# 3. the agents' class profiles of this endpoint (cached; only missing ones are built)
$PY scripts/warm_kgq_profiles.py --endpoint "$SPARQL_ENDPOINT" --sample 300 --workers 4 | tail -2

# 4. one tiny request per model: key, model id and parameters work before anything is spent
# the official SDK, recent enough for output_config (effort) and automatic prompt caching
if ! $PY -c "import sys, anthropic; sys.exit(tuple(map(int, anthropic.__version__.split('.')[:2])) < (0, 120))" 2>/dev/null; then
  log "[preflight] installing anthropic>=0.120,<1 (as in requirements.txt) for $PY"
  $PY -m pip install -q --upgrade "anthropic>=0.120,<1"
fi
for llm in "${LLMS[@]}"; do
  log "[preflight] $llm"
  $PY - "$llm" <<'PYCHECK'
import json, sys
sys.path.insert(0, ".")
from scripts.eval_odp_ablation import cost_usd   # loads .env as the runs do
from app.rag import Generator
prov, model = sys.argv[1].split("|", 1)
g = Generator()
reply = g.chat("Answer with one word.", "Reply with the word ready.", provider=prov, model=model)
u = g.last_usage
print(f"  reply: {reply!r}  usage: {json.dumps(u)}  cost: ${cost_usd(sys.argv[1], u.get('input_tokens', 0), u.get('output_tokens', 0)):.5f}")
if not reply:
    sys.exit("  empty reply: check the model id and the account")
PYCHECK
done

# 5. the configurations, phase by phase; records resume, errors are retried once at the end
run_all() {
  for phase in $PHASES; do
    cfgs="$(configs_for "$phase")"
    for llm in "${LLMS[@]}"; do
      model="${llm#*|}"
      out="$OUT_ROOT/matwerk/test/$(echo "$model" | tr ':/' '__')"
      mkdir -p "$out"
      lim=()
      if [[ "$SMOKE" == "1" ]]; then
        lim=(--ids "$($PY -c "import json, sys; s = {}; [s.setdefault(q.get('category'), q['id']) for q in json.load(open(sys.argv[1], encoding='utf-8'))]; print(','.join(s.values()))" "$KG_DATA/test.json")")
      fi
      log "[phase $phase] $llm | $cfgs -> $out"
      if PROMPT_LOG="$out/prompt_log.jsonl" $PY scripts/eval_odp_ablation.py \
           --benchmark "$KG_DATA/test.json" --gold-key gold_sparql \
           --configs "$cfgs" --llms "$llm" --max-steps "$MAX_STEPS" --lenient-skips \
           ${lim[@]+"${lim[@]}"} --out "$out" --resume >> "$out/run.log" 2>&1; then
        tac "$out/run.log" | sed '/==== ODP ABLATION SUMMARY/q' | tac | grep ': n=' | sed 's/^/    /' || true
      else
        log "[warn] $llm exited with an error (see $out/run.log)"
      fi
    done
  done
}
run_all
n_err="$($PY -c "
import json, glob
print(sum(sum(1 for r in json.load(open(p, encoding='utf-8')) if r.get('error'))
          for p in glob.glob('$OUT_ROOT/matwerk/test/*/eval_raw.json')))" 2>/dev/null || echo 0)"
if [[ "${n_err:-0}" -gt 0 && "$SMOKE" != "1" ]]; then
  log "[retry] $n_err record(s) with an error: one more pass"
  run_all
fi
$PY scripts/crosskg/matwerk_tables.py --root "$OUT_ROOT" --out "$OUT_ROOT/matwerk/tables.md"
for llm in "${LLMS[@]}"; do
  $PY scripts/crosskg/prompt_examples.py --root "$OUT_ROOT" --model "${llm#*|}" || true
done
log "[done] records in $OUT_ROOT/matwerk/test/<model>/; logged prompts: $OUT_ROOT/prompt_examples_<model>.md"
# matwerk_tables.py writes no tables for a folder without the open models' records (e.g. results/fable52)
if [[ -s "$OUT_ROOT/matwerk/tables.md" ]]; then log "       tables: $OUT_ROOT/matwerk/tables.md"; fi
