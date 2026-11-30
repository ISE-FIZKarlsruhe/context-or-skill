#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# rebuild_indexes.sh — refresh everything retrieval depends on for the CURRENT
# MatWerk KG release, so the single-pass configurations and the agents see the
# deployed vocabulary (v2.2.1: MWO 3.0.2 + nfdicore-extension 3.0.5):
#
#   1. dump the ontology graphs the endpoint serves  -> data/ontology/ontology.ttl
#      (falls back to the tracked data/ontology_snapshots/ dump if the endpoint fails)
#   2. parse ontology terms                          -> data/ontology/ontology_terms.json
#   3. embed terms + the few-shot example pool       -> data/index/{ontology,examples}.faiss
#   4. the service's index: the terms + the 22 published queries (data/crosskg/matwerk/pool.json)
#      -> data/service/index, which the REST/MCP service searches (app/service_profile.py). It is
#      built as the evaluation's data/crosskg/matwerk/index was (scripts/crosskg/run.sh),
#      which this script never writes.
#   5. the agents' schema cache of the endpoint (kgq: overview, class profiles, labels) is dropped,
#      so the agents rebuild it from the current release; the pinned snapshot's is kept.
#   Indexes 3 and 4 are embedded with all-mpnet-base-v2 (EMBED_PROVIDER=local; for the service
#   index, an EMBED_PROVIDER set by the caller wins, so that it matches the service's embedder),
#   and each records its embedder in index_meta.json. Do not run this while an evaluation reads
#   the indexes.
#
# data/ontology/, data/index/ and data/service/ are git-ignored, so run this once on every machine
# (laptop and server) after pulling, and again whenever the KG release or
# data/examples/examples.json changes. Takes a few minutes on CPU.
#
# USAGE:
#   bash scripts/rebuild_indexes.sh
#   nohup bash scripts/rebuild_indexes.sh > rebuild_indexes.out 2>&1 &
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/.."                          # -> repo root

PY="${PYTHON:-python3}"
# Default: the pinned v2.2.1 snapshot (scripts/kg_snapshot.py; scripts/kg_snapshot_virtuoso.sh); if it
# is not running, step 1
# falls back to the tracked dump of the same ontology graphs. For a NEW release, pass the live store.
SNAPSHOT_ENDPOINT="http://localhost:8890/sparql"
export SPARQL_ENDPOINT="${SPARQL_ENDPOINT:-$SNAPSHOT_ENDPOINT}"
SERVICE_EMBED_PROVIDER="${EMBED_PROVIDER:-local}" # the service's embedder (step 4)
export LLM_PROVIDER="local"                      # embedder: local sentence-transformers (as in the evals)
export EMBED_PROVIDER="local"                    # (the setting that selects it; LLM_PROVIDER for older code)
export INDEX_DIR="data/index"
export EXAMPLES_PATH="data/examples/examples.json"
export ONTOLOGY_TTL_PATH="data/ontology/ontology.ttl"
export ONTOLOGY_TERMS_PATH="data/ontology/ontology_terms.json"
mkdir -p data/ontology data/index

echo "[1/5] ontology graphs from $SPARQL_ENDPOINT"
# Without the endpoint (outage, no network) the tracked dump of the graphs served with the
# release is used instead; set ONTOLOGY_SNAPSHOT for another release.
ONTOLOGY_SNAPSHOT="${ONTOLOGY_SNAPSHOT:-data/ontology_snapshots/matwerk-kg-v2.2.1_ontologies.ttl}"
if ! $PY scripts/fetch_ontology_graphs.py --endpoint "$SPARQL_ENDPOINT" --out "$ONTOLOGY_TTL_PATH"; then
  [[ -f "$ONTOLOGY_SNAPSHOT" ]] || { echo "  no ontology graphs and no $ONTOLOGY_SNAPSHOT"; exit 1; }
  echo "  endpoint did not serve the ontology graphs: using the tracked dump $ONTOLOGY_SNAPSHOT"
  cp "$ONTOLOGY_SNAPSHOT" "$ONTOLOGY_TTL_PATH"
fi

echo "[2/5] ontology terms"
$PY scripts/build_ontology_index.py --ttl "$ONTOLOGY_TTL_PATH" --output "$ONTOLOGY_TERMS_PATH"

echo "[3/5] FAISS indexes (terms + examples)"
$PY -c "from app.ontology_index import build_index_files as b; print('  built:', b())"

SERVICE_INDEX_DIR="${SERVICE_INDEX_DIR:-data/service/index}"
SERVICE_EXAMPLES="${SERVICE_EXAMPLES:-data/crosskg/matwerk/pool.json}"
case "$SERVICE_INDEX_DIR" in
  *crosskg*) echo "  refusing to write the evaluation's index $SERVICE_INDEX_DIR"; exit 1 ;;
esac
echo "[4/5] service index $SERVICE_INDEX_DIR (terms + $SERVICE_EXAMPLES, embedder $SERVICE_EMBED_PROVIDER)"
mkdir -p "$SERVICE_INDEX_DIR"
exec 9>"$SERVICE_INDEX_DIR/.build.lock"          # two rebuilds at once wait for each other
command -v flock >/dev/null && flock 9
INDEX_DIR="$SERVICE_INDEX_DIR" EXAMPLES_PATH="$SERVICE_EXAMPLES" ONTOLOGY_TERMS_PATH="$ONTOLOGY_TERMS_PATH" \
ONTOLOGY_TTL_PATH="$SERVICE_INDEX_DIR/none.ttl" ALLOW_REMOTE_TTL=false EMBED_PROVIDER="$SERVICE_EMBED_PROVIDER" \
  $PY -c "from app.ontology_index import build_index_files as b; print('  built:', b())"
exec 9>&-

# kgq caches what the agents see of the schema per endpoint (sha1 of the URL): after a release it
# describes the previous one. The pinned snapshot does not change, and the evaluation's re-runs
# reuse its cache, so that one is kept.
KGQ_CACHE="${KGQ_CACHE_DIR:-data/kgq_cache}"
if [[ "$SPARQL_ENDPOINT" != "$SNAPSHOT_ENDPOINT" ]]; then
  key="$($PY -c 'import hashlib, sys; print(hashlib.sha1(sys.argv[1].encode("utf-8")).hexdigest()[:12])' "$SPARQL_ENDPOINT")"
  echo "[5/5] dropping the agents' schema cache of $SPARQL_ENDPOINT ($KGQ_CACHE/$key*.json)"
  rm -f "$KGQ_CACHE/$key.json" "$KGQ_CACHE/$key"_*.json
else
  echo "[5/5] keeping the agents' schema cache of the pinned snapshot"
fi

echo "[done] $ONTOLOGY_TERMS_PATH, $INDEX_DIR/{ontology,examples}.faiss, $SERVICE_INDEX_DIR/{ontology,examples}.faiss"
