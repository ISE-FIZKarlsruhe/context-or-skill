#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# run_action_ablation.sh — what carries the agents' gain on the MatWerk KG: their actions, and the
# aids of the skill-guided agent. Two stages; each runs for every model of the chain before the next:
#
# core   a1 a2         the full agents, run again with the current code (the kgq SEARCH fix of
#                      2026-11-28 changed what SEARCH returns: the paper's records are no baseline)
#        a1_obs        A1 with A2's observation formatting and diagnostics (PATHS and DESCRIBE as
#                      triple patterns to copy, NOTE lines under an empty or failed RUN, the feedback on
#                      an unreadable reply): a1_obs and a2 differ in the written method, the next-step
#                      coach and the final-answer checks
#        <agent>_nosearch _noclass _nopaths _nodescribe _norun     one action removed
#        <agent>_noclasspaths   CLASS and PATHS removed together (either can show the intermediate
#                               node a value sits on: removing one alone can hide what they share)
# extra  a2_method     A2's written method and observation aids (no coach, no checks)
#        a2_nocoach    A2 without the next-step coach       a2_nochecks   A2 without the final-answer checks
#        <agent>_runonly        RUN alone (no action that explores the graph)
#        (<agent>_nostructure, without CLASS, PATHS and DESCRIBE, is defined too: add it to a VARIANTS list)
#
# A removed action leaves the prompt's action list and is refused when the model writes it (the reply
# is spent); the program never names it, and without RUN it runs no query either. Every episode
# records where the model saw each IRI of its final query first (provenance); action_tables.py also
# classifies every RUN the model wrote (an answer draft, or a query that does the work of SEARCH,
# CLASS, PATHS or DESCRIBE) from agent_traces.jsonl.
#
# Everything else is run.sh on the MatWerk KG: the 56 test questions, the pinned snapshot on :8890,
# the retrieved context of S5, greedy seeded decoding, ten replies, --lenient-skips, resume, the GPU
# check and a retry pass. One folder per model: two chains (one per GPU) never write the same file.
#
# USAGE (detached; re-running the same command resumes):
#   OLLAMA_BASE_URL=http://127.0.0.1:11434 MODELS="qwen3.5:27b ministral-3:8b" \
#     nohup bash scripts/crosskg/run_action_ablation.sh > action_gpu0.out 2>&1 &
#   SMOKE=1 MODELS=ministral-3:8b STAGES=core CORE_VARIANTS=noclass bash scripts/crosskg/run_action_ablation.sh
# Env: STAGES ("core extra"), AGENTS ("a1 a2"), CORE_COMPONENTS ("a1_obs"),
#      CORE_VARIANTS ("nosearch noclass nopaths nodescribe norun noclasspaths"),
#      EXTRA_COMPONENTS ("a2_method a2_nocoach a2_nochecks"), EXTRA_VARIANTS ("runonly"),
#      OUT_ROOT (results/action_ablation), and every setting of run.sh (MODELS, THINK, SMOKE, ...).
# Tables: python scripts/crosskg/action_tables.py --root results/action_ablation
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/../.."                       # -> repo root

STAGES="${STAGES:-core extra}"
AGENTS="${AGENTS:-a1 a2}"
CORE_COMPONENTS="${CORE_COMPONENTS-a1_obs}"
CORE_VARIANTS="${CORE_VARIANTS-nosearch noclass nopaths nodescribe norun noclasspaths}"
EXTRA_COMPONENTS="${EXTRA_COMPONENTS-a2_method a2_nocoach a2_nochecks}"
EXTRA_VARIANTS="${EXTRA_VARIANTS-runonly}"

configs() {            # $1 components, $2 variants, $3 1 = with the full agents first
  local out=""
  [[ "$3" == 1 ]] && out="$AGENTS"
  for c in $1; do out+=" $c"; done
  for v in $2; do
    for a in $AGENTS; do out+=" ${a}_$v"; done
  done
  echo $out
}

export OUT_ROOT="${OUT_ROOT:-results/action_ablation}"
export KGS=matwerk PHASES=ablation
root="$OUT_ROOT"; [[ "${SMOKE:-0}" == "1" ]] && root="${OUT_ROOT%/}_smoke"   # where run.sh writes
for stage in $STAGES; do                         # every stage name is checked before anything runs
  [[ "$stage" == core || "$stage" == extra ]] || { echo "unknown stage '$stage' (core, extra)"; exit 1; }
done
log() { echo "[$(date '+%F %T')] [action ablation] $*"; }

# Stopping the chain: `kill <pid of this script>` (or Ctrl+C) stops run.sh and the evaluation it runs
# (run.sh itself waits for its foreground child before it acts on a signal, so the child is stopped
# here first); re-running the same command resumes.
child=""
stop() {
  if [[ -n "$child" ]]; then
    pkill -TERM -P "$child" 2>/dev/null || true
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
  fi
  log "stopped: re-run the same command to resume"
  exit 130
}
trap stop INT TERM

for stage in $STAGES; do
  case "$stage" in
    core)  CONFIGS="$(configs "$CORE_COMPONENTS" "$CORE_VARIANTS" 1)" ;;
    extra) CONFIGS="$(configs "$EXTRA_COMPONENTS" "$EXTRA_VARIANTS" 0)" ;;
  esac
  [[ -n "$CONFIGS" ]] || continue
  export CONFIGS
  log "stage $stage: $CONFIGS -> $root"
  bash scripts/crosskg/run.sh &
  child=$!
  rc=0
  wait "$child" || rc=$?
  child=""
  if [[ "$rc" -ne 0 ]]; then log "stage $stage stopped (exit $rc)"; exit "$rc"; fi
done
log "done; tables: python scripts/crosskg/action_tables.py --root $root"
