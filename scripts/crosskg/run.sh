#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# run.sh — the MatWerk KG evaluation of the open-weight models: the eight configurations on the
# 56 test questions, for a list of models served by ONE Ollama server (one GPU). Run one chain per
# GPU, each with its own OLLAMA_BASE_URL and MODELS.
#
# Configurations (ID = code name), run in phases; a phase is complete for every model before the
# next one starts:
#   phase 1  single pass: S0 zero-shot (s0) · S1 ontology elements (s1) · S2 SPARQL query examples
#            (s2) · S3 patterns (s3) · S4 = S1 + S2 (s4) · S5 = S1 + S2 + S3 (s5). The patterns are
#            the KG maintainers' published ontology design patterns.
#   phase 2  A1 LLM-guided agent (a1) · A2 skill-guided agent (a2), both with the retrieved context
#            of S5. Prompts: PROMPT_STYLE=v2 (app/prompts.py; its SPARQL rules go to the agents too).
#
# Records: $OUT_ROOT/matwerk/test/<model>/eval_raw.json (results/crosskg_v2), one folder per model,
# so two chains never write the same file. Restartable: re-running keeps finished records and
# retries failed ones (--resume); a retry pass at the end does this once by itself. Reasoning:
# THINK=auto turns it off where a model allows it and sets gpt-oss to its lowest effort ("low").
#
# USAGE (detached, survives logout), with the pinned snapshot running on :8890
# (python3 scripts/kg_snapshot.py fetch; bash scripts/kg_snapshot_virtuoso.sh):
#   OLLAMA_BASE_URL=http://127.0.0.1:11434 MODELS="gpt-oss:120b qwen3.5:27b" \
#     nohup bash scripts/crosskg/run.sh > run_gpu0.out 2>&1 &
#   SMOKE=1 MODELS=qwen3.5:9b bash scripts/crosskg/run.sh   # every configuration on one question per
#                                                           # complexity class
# Env: MODELS, KGS ("matwerk"), PHASES ("1 2"), CONFIGS (overrides the phases),
#      THINK (auto | none | false | low | medium | high | true), OUT_ROOT (results/crosskg_v2),
#      MAX_STEPS (10), OLLAMA_NUM_CTX (32768), OLLAMA_NUM_PREDICT (4096), ALLOW_CPU (0), SMOKE (0),
#      TEMPERATURE (0 = greedy; "default" = each model's own sampling), SEED (42),
#      WAIT_GPU (0; 1 = wait until the chain's GPU has less than WAIT_MIB (12000) MiB in use),
#      GPU (from the port: 11435 -> 1), DOCKER (the container CLI that restarts an endpoint; unset:
#      docker or podman, whichever holds the endpoint's container, else docker),
#      PROMPT_LOG_IDS (the questions whose every prompt is logged in prompt_log.jsonl)
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/../.."                       # -> repo root

export OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-http://127.0.0.1:11434}"
export LLM_TIMEOUT="${LLM_TIMEOUT:-none}"
export OLLAMA_NUM_THREAD="${OLLAMA_NUM_THREAD:-8}"
export OLLAMA_NUM_CTX="${OLLAMA_NUM_CTX:-32768}"
export OLLAMA_NUM_PREDICT="${OLLAMA_NUM_PREDICT:-4096}"
export PROMPT_STYLE=v2
# decoding: greedy and seeded, so a record does not depend on the run it came from (one sample
# per question); TEMPERATURE=default keeps each model's own sampling settings
TEMPERATURE="${TEMPERATURE:-0}"
if [[ "$TEMPERATURE" == default ]]; then unset OLLAMA_TEMPERATURE; else export OLLAMA_TEMPERATURE="$TEMPERATURE"; fi
export OLLAMA_SEED="${SEED:-42}"
PY="${PYTHON:-python3}"
export PY
source scripts/crosskg/kg_env.sh

KGS="${KGS:-matwerk}"
THINK="${THINK:-auto}"
MAX_STEPS="${MAX_STEPS:-10}"
SMOKE="${SMOKE:-0}"
OUT_ROOT="${OUT_ROOT:-results/crosskg_v2}"
PHASES="${PHASES:-1 2}"
# the questions whose every prompt is logged (examples of the prompts): a two-hop and a
# multi-hop question
export PROMPT_LOG_IDS="${PROMPT_LOG_IDS:-cq_gq06_1,cq_gq12_2}"
if [[ "$SMOKE" == "1" ]]; then OUT_ROOT="${OUT_ROOT%/}_smoke"; fi
if [[ -z "${MODELS:-}" ]]; then echo "set MODELS (space-separated Ollama tags)"; exit 1; fi
read -r -a MODELS <<< "$MODELS"

log() { echo "[$(date '+%F %T')] $*"; }
slug() { echo "$1" | tr ':/' '__'; }
# Ctrl+C or kill stops the whole chain (not only the cell in progress); re-running resumes it
trap 'log "[stop] interrupted: re-run the same command to resume"; exit 130' INT TERM

configs_for() {        # $1 = phase; the graph's single-pass list comes from kg_env (CONFIGS_SP)
  if [[ -n "${CONFIGS:-}" ]]; then echo "$CONFIGS"; return; fi
  case "$1" in
    1) echo "$CONFIGS_SP" ;;
    2) echo "a1 a2" ;;
    *) echo "" ;;
  esac
}

# reasoning mode per model: OLLAMA_THINK for app/rag.py (empty = the server's default)
think_for() {
  local m="$1"
  [[ "$THINK" == "none" ]] && { echo ""; return; }
  [[ "$THINK" != "auto" ]] && { echo "$THINK"; return; }
  local caps
  caps="$(curl -s "$OLLAMA_BASE_URL/api/show" -d "{\"model\": \"$m\"}" | \
          $PY -c "import json,sys; print(' '.join(json.load(sys.stdin).get('capabilities') or []))" 2>/dev/null || true)"
  if [[ " $caps " == *" thinking "* ]]; then
    if [[ "$m" == gpt-oss* ]]; then echo low; else echo false; fi
  else
    echo ""
  fi
}

# unload every model this server holds, so a fit check measures the model alone
unload_all() {
  local names
  names="$(curl -s "$OLLAMA_BASE_URL/api/ps" | $PY -c "import json,sys; print(' '.join(m['name'] for m in json.load(sys.stdin).get('models', [])))" 2>/dev/null || true)"
  for n in $names; do
    curl -s "$OLLAMA_BASE_URL/api/generate" -d "{\"model\": \"$n\", \"keep_alive\": 0}" >/dev/null || true
  done
  [[ -n "$names" ]] && sleep 5 || true
}

# the model loaded mostly on the GPU, checked right before it runs (ALLOW_CPU=1 skips the check)
on_gpu() {
  local m="$1" share resp try
  [[ "${ALLOW_CPU:-0}" == "1" ]] && return 0
  for try in 1 2; do
    unload_all
    resp="$(curl -s "$OLLAMA_BASE_URL/api/generate" -d "{\"model\": \"$m\", \"prompt\": \"ok\", \"stream\": false, \"options\": {\"num_predict\": 1, \"num_ctx\": $OLLAMA_NUM_CTX}}" || true)"
    share="$(curl -s "$OLLAMA_BASE_URL/api/ps" | M="$m" $PY -c "import json, os, sys; m = os.environ['M']; ms = [x for x in json.load(sys.stdin).get('models', []) if m in (x.get('name'), x.get('model')) and x.get('size')]; print(round(100 * ms[0].get('size_vram', 0) / ms[0]['size']) if ms else -1)" 2>/dev/null || echo -1)"
    [[ "$share" != "-1" ]] && break
    # not loaded at all (a failed load, not a lack of GPU memory): Ollama's reply says why
    log "[gpu] $m did not load (try $try of 2): ${resp:0:400}"
    [[ "$try" == 1 ]] && sleep 30
  done
  log "[gpu] $m: ${share}% in GPU memory at num_ctx=$OLLAMA_NUM_CTX"
  if [[ "${share:--1}" -lt 90 ]]; then
    log "      GPU memory now (used, total; the server's GPU is in its CUDA_VISIBLE_DEVICES):"
    nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader 2>/dev/null | sed 's/^/        /' || true
    nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader 2>/dev/null | sed 's/^/        /' || true
    return 1
  fi
}

# the container CLI that restarts the endpoint: DOCKER if set (e.g. DOCKER="sudo docker"), else the
# one that holds the endpoint's container (docker, then podman), else docker
container_cli() {
  if [[ -n "${DOCKER:-}" ]]; then echo "$DOCKER"; return; fi
  local c
  for c in docker podman; do
    if command -v "$c" >/dev/null 2>&1 && "$c" container inspect "$KG_CONTAINER" >/dev/null 2>&1; then
      echo "$c"; return
    fi
  done
  echo docker
}

# the graph's endpoint answers; if not, its container is started again and awaited (10 min)
ensure_endpoint() {
  kg_up "$SPARQL_ENDPOINT" && return 0
  local cli
  cli="$(container_cli)"
  log "[endpoint] $KG_ID: $SPARQL_ENDPOINT does not answer: starting container $KG_CONTAINER ($cli)"
  $cli start "$KG_CONTAINER" >/dev/null 2>&1 || true
  for i in $(seq 1 60); do
    sleep 10
    if kg_up "$SPARQL_ENDPOINT"; then log "[endpoint] $KG_ID answers again after $((i * 10)) s"; return 0; fi
  done
  log "[endpoint] $KG_ID still down: its cells are skipped (re-run the chain to resume them)"
  return 1
}

# ── preflight: endpoints, question files, indexes ────────────────────────────
log "[cfg] OLLAMA_BASE_URL=$OLLAMA_BASE_URL NUM_CTX=$OLLAMA_NUM_CTX NUM_PREDICT=$OLLAMA_NUM_PREDICT THINK=$THINK TEMPERATURE=$TEMPERATURE SEED=$OLLAMA_SEED PROMPT_STYLE=$PROMPT_STYLE"
log "[cfg] MODELS=${MODELS[*]}  KGS=$KGS  PHASES=$PHASES  OUT_ROOT=$OUT_ROOT  SMOKE=$SMOKE"
for kg in $KGS; do
  kg_env "$kg"
  ensure_endpoint || { log "[endpoint] $kg: cannot start (python3 scripts/kg_snapshot.py fetch && bash scripts/kg_snapshot_virtuoso.sh)"; exit 1; }
  for p in "${PASSES[@]}"; do
    IFS='|' read -r _ bench _ _ <<< "$p"
    [[ -s "$bench" ]] || { log "[data] $kg: $bench missing (MatWerk: python3 scripts/crosskg/prepare_matwerk.py)"; exit 1; }
  done
  # two chains start together: the first builds a missing index, the other waits for it (flock)
  mkdir -p "$EVAL_INDEX_DIR"
  exec 9>"$EVAL_INDEX_DIR/.build.lock"
  command -v flock >/dev/null && flock 9
  if [[ ! -s "$EVAL_INDEX_DIR/examples.faiss" || "$EVAL_EXAMPLES_PATH" -nt "$EVAL_INDEX_DIR/examples.faiss" ]]; then
    [[ -s "$KG_TERMS" ]] || { log "[data] $kg: $KG_TERMS missing (MatWerk: bash scripts/rebuild_indexes.sh)"; exit 1; }
    log "[index] $kg: building $EVAL_INDEX_DIR from $EVAL_EXAMPLES_PATH and $KG_TERMS"
    INDEX_DIR="$EVAL_INDEX_DIR" EXAMPLES_PATH="$EVAL_EXAMPLES_PATH" ONTOLOGY_TERMS_PATH="$KG_TERMS" \
    ONTOLOGY_TTL_PATH="$KG_DATA/none.ttl" ALLOW_REMOTE_TTL=false LLM_PROVIDER=local EMBED_PROVIDER=local \
      $PY -c "from app.ontology_index import build_index_files as b; print('  built:', b())"
  fi
  exec 9>&-
  log "[endpoint] $kg: $SPARQL_ENDPOINT ok; configurations: ${CONFIGS:-$CONFIGS_SP | a1 a2}"
done

# the Ollama server of this chain must answer before anything else
ver="$(curl -s --max-time 10 "$OLLAMA_BASE_URL/api/version" || true)"
if [[ "$ver" != *version* ]]; then
  port="${OLLAMA_BASE_URL##*:}"; gpu=0; [[ "$port" == 11435 ]] && gpu=1
  log "[ollama] no Ollama server answers at $OLLAMA_BASE_URL. Start it (one per GPU), e.g.:"
  log "         CUDA_VISIBLE_DEVICES=$gpu OLLAMA_HOST=127.0.0.1:$port nohup ollama serve > ollama$gpu.log 2>&1 &"
  exit 1
fi
log "[ollama] $OLLAMA_BASE_URL answers: $ver"

# WAIT_GPU=1: start only once the chain's GPU is free of other jobs (timings need a GPU of our own)
if [[ "${WAIT_GPU:-0}" == 1 ]]; then
  gpu="${GPU:-$([[ "${OLLAMA_BASE_URL##*:}" == 11435 ]] && echo 1 || echo 0)}"
  while :; do
    unload_all
    used="$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -i "$gpu" 2>/dev/null | tr -d ' ' || true)"
    [[ -n "$used" && "$used" -lt "${WAIT_MIB:-12000}" ]] && break
    log "[gpu] waiting: GPU $gpu has ${used:-?} MiB in use (start below ${WAIT_MIB:-12000}); next check in 10 min"
    nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader 2>/dev/null | sed 's/^/        /' || true
    sleep 600
  done
  log "[gpu] GPU $gpu is free (${used} MiB in use)"
fi

# pull through the server's API (no dependence on the ollama CLI or PATH); Ollama's error is shown
pull() {
  local m="$1" res
  res="$(curl -s "$OLLAMA_BASE_URL/api/pull" -d "{\"model\": \"$m\", \"stream\": false}" || echo '{"error": "request failed"}')"
  if [[ "$res" == *'"status":"success"'* || "$res" == *'"status": "success"'* ]]; then return 0; fi
  log "[pull] FAILED for $m: ${res:0:300}"
  [[ "$res" == *newer* || "$res" == *version* ]] && log "       -> this Ollama ($ver) is too old for $m: update it"
  return 1
}
READY=()
for m in "${MODELS[@]}"; do
  log "[pull] $m"
  pull "$m" && READY+=("$m")
done
[[ ${#READY[@]} -gt 0 ]] || { log "no model could be pulled"; exit 1; }
log "[run] models: ${READY[*]} (each is checked for GPU fit right before it runs)"

# ── one cell = one model x one graph x one question set x the phase's configurations ──────
run_cell() {         # $1 model, $2 phase
  local m="$1" phase="$2" cfgs pname bench gkey loo out extra lim
  cfgs="$(configs_for "$phase")"
  [[ -n "$cfgs" ]] || return 0
  for p in "${PASSES[@]}"; do
    IFS='|' read -r pname bench gkey loo <<< "$p"
    out="$OUT_ROOT/$KG_ID/$pname/$(slug "$m")"
    extra=(); lim=()
    [[ "$loo" == loo ]] && extra=(--loo)
    if [[ "$SMOKE" == "1" ]]; then      # smoke: the first question of each stratum
      lim=(--ids "$($PY -c "import json, sys; s = {}; [s.setdefault(q.get('category'), q['id']) for q in json.load(open(sys.argv[1], encoding='utf-8'))]; print(','.join(s.values()))" "$bench")")
    fi
    log "[phase $phase] $m | $KG_ID/$pname | think=${OLLAMA_THINK:-default} | $cfgs -> $out"
    mkdir -p "$out"
    # one writer per records folder: a second chain started on the same model waits for nothing,
    # it skips the cell (the folder's own chain, or the retry pass, finishes it)
    exec 8>"$out/.lock"
    if command -v flock >/dev/null && ! flock -n 8; then
      log "[lock] $out is being written by another chain: skipped here"
      exec 8>&-
      FAILED=$((FAILED + 1))
      continue
    fi
    # full output in <out>/run.log (and per question in <out>/progress.log); prompts of the
    # PROMPT_LOG_IDS questions in <out>/prompt_log.jsonl
    if PROMPT_LOG="$out/prompt_log.jsonl" $PY scripts/eval_odp_ablation.py \
         --benchmark "$bench" --gold-key "$gkey" ${extra[@]+"${extra[@]}"} \
         --configs "$cfgs" --llms "ollama|$m" \
         --max-steps "$MAX_STEPS" --lenient-skips ${lim[@]+"${lim[@]}"} \
         --out "$out" --resume >> "$out/run.log" 2>&1; then
      tac "$out/run.log" | sed '/==== ODP ABLATION SUMMARY/q' | tac | grep ': n=' | sed 's/^/    /' || true
      local n_err
      n_err="$($PY -c "import json; print(sum(1 for r in json.load(open('$out/eval_raw.json')) if r.get('error')))" 2>/dev/null || echo 0)"
      # an if, not "[[ ... ]] && log": as the function's last command a false test would return
      # 1, and set -e would end the whole chain after every cell without errors
      if [[ "${n_err:-0}" -gt 0 ]]; then log "    $n_err record(s) with an error: the retry pass re-runs them"; fi
    else
      # a crash (out of memory, a killed process) leaves no error records: count it for the retry pass
      FAILED=$((FAILED + 1))
      log "[warn] $m | $KG_ID/$pname exited with an error (see $out/run.log); the retry pass runs it again"
    fi
    exec 8>&-
  done
  return 0
}

SKIPPED=0           # model x phase skipped by the GPU check (the retry pass tries them again)
FAILED=0            # cells whose evaluation exited with an error or was locked by another chain
run_all() {          # $1 = label for the log
  for phase in $PHASES; do
    for m in "${READY[@]}"; do
      if ! on_gpu "$m"; then
        log "[gpu] $m is not (mostly) on the GPU at num_ctx=$OLLAMA_NUM_CTX: skipped in phase $phase (ALLOW_CPU=1 runs it anyway)"
        SKIPPED=$((SKIPPED + 1))
        continue
      fi
      export OLLAMA_THINK="$(think_for "$m")"
      # reasoning tokens count towards num_predict: give short replies room for them
      if [[ -n "$OLLAMA_THINK" && "$OLLAMA_THINK" != "false" ]]; then export OLLAMA_JSON_NUM_PREDICT="${JSON_PREDICT_THINK:-2048}"
      else export OLLAMA_JSON_NUM_PREDICT="${JSON_PREDICT:-512}"; fi
      for kg in $KGS; do
        kg_env "$kg"
        ensure_endpoint || continue
        run_cell "$m" "$phase"
      done
    done
  done
  log "[$1] done"
}

run_all "main pass"
if [[ "$SMOKE" != "1" ]]; then
  # errors in this chain's own model folders only (the other chain retries its own)
  n_err="$($PY - "$OUT_ROOT" $(for m in "${READY[@]}"; do slug "$m"; done) <<'PYERR' 2>/dev/null || echo 0
import glob, json, sys
root, slugs = sys.argv[1], sys.argv[2:]
print(sum(sum(1 for r in json.load(open(p, encoding="utf-8")) if r.get("error"))
          for s in slugs for p in glob.glob(f"{root}/*/*/{s}/eval_raw.json")))
PYERR
)"
  if [[ "${n_err:-0}" -gt 0 || "$SKIPPED" -gt 0 || "$FAILED" -gt 0 ]]; then
    log "[retry] $n_err record(s) with an error in this chain's folders, $SKIPPED model phase(s) skipped by the GPU check, $FAILED cell(s) that exited with an error or were locked: one more pass"
    SKIPPED=0
    FAILED=0
    run_all "retry pass"
  fi
fi
log "[done] records in $OUT_ROOT/<kg>/<set>/<model>/; tables: $PY scripts/crosskg/matwerk_tables.py --root $OUT_ROOT"
