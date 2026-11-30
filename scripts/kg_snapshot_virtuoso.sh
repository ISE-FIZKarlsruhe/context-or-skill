#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# kg_snapshot_virtuoso.sh — serve a pinned MatWerk KG snapshot from a local
# Virtuoso 7 container: the same engine (and default limits: 10,000-row cap,
# 400 s cost estimate, 60 s execution) as the live store, but with fixed data,
# no outages and no shared load. Evaluations against it are reproducible.
#
# Input: a directory of Turtle files, one per named graph; the graph IRI of
# <file>.ttl is read from <file>.ttl.graph (created here for the release dumps
# fetched by `python scripts/kg_snapshot.py fetch`, whose names map to
# https://nfdi.fiz-karlsruhe.de/matwerk/<graph_name>). The default graph of a
# query is the union of all graphs, as on the live store.
#
# Another graph: GRAPH=<iri> loads every file matching GLOB into that one graph, with the same
# engine and limits.
#
# USAGE:
#   bash scripts/kg_snapshot_virtuoso.sh [DIR]          # default DIR=data/kg_snapshot/v2.2.1
#   MODELS=qwen3.5:27b bash scripts/crosskg/run.sh          # the evaluation, on :8890
#   docker rm -f matwerk-kg-snapshot                    # when done
#   GRAPH=https://example.org/g GLOB='*.nt.gz' PORT=8892 NAME=my-kg DBDIR=data/virtuoso/my-kg \
#     BUFFERS=2720000 LOADERS=8 bash scripts/kg_snapshot_virtuoso.sh data/kg_snapshot/my-kg
# Env: PORT (8890), NAME (matwerk-kg-snapshot), IMAGE (docker.io/openlink/virtuoso-opensource-7:7.2),
#      DOCKER (docker) — the container CLI, e.g. DOCKER="sudo docker" when your user may not use
#      the Docker socket, or DOCKER=podman for rootless Podman
#      GRAPH   one graph IRI for every file (default: the MatWerk release's .graph names)
#      GLOB    files to load with GRAPH (*.ttl; also *.nt, *.nt.gz)
#      BUFFERS Virtuoso NumberOfBuffers, 8 KB pages (image default ~80 MB; 340000 ~ 4 GB,
#              2720000 ~ 32 GB of RAM); MaxDirtyBuffers is set to 3/4 of it
#      LOADERS parallel bulk loaders (1; only helps with several files)
#      DBDIR   host directory for the database: the store survives a container restart, and a
#              graph already loaded there is not loaded again
#      EXTRA_GLOB / EXTRA_GRAPH  also load these files of DIR into a second graph (with GRAPH),
#              e.g. the schema a graph is described by: EXTRA_GLOB='*.rdf' EXTRA_GRAPH=<iri>
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/.."                          # -> repo root

DIR="${1:-data/kg_snapshot/v2.2.1}"
PORT="${PORT:-8890}"
NAME="${NAME:-matwerk-kg-snapshot}"
IMAGE="${IMAGE:-docker.io/openlink/virtuoso-opensource-7:7.2}"
BASE="https://nfdi.fiz-karlsruhe.de/matwerk/"
GRAPH="${GRAPH:-}"
GLOB="${GLOB:-*.ttl}"
BUFFERS="${BUFFERS:-}"
LOADERS="${LOADERS:-1}"
DBDIR="${DBDIR:-}"
EXTRA_GLOB="${EXTRA_GLOB:-}"
EXTRA_GRAPH="${EXTRA_GRAPH:-}"
read -r -a DK <<< "${DOCKER:-docker}"

if ! "${DK[@]}" info >/dev/null 2>&1; then
  cat <<EOF
cannot use '${DK[*]}' (Docker daemon not reachable, or no permission for its socket). Options:
  - ask an admin to add you to the docker group (sudo usermod -aG docker \$USER), then log in again
  - with sudo rights:            DOCKER="sudo docker" bash scripts/kg_snapshot_virtuoso.sh
  - with rootless Podman:        DOCKER=podman bash scripts/kg_snapshot_virtuoso.sh
EOF
  exit 1
fi

[[ -d "$DIR" ]] || { echo "no snapshot dir $DIR (run: python scripts/kg_snapshot.py fetch)"; exit 1; }
n=0
LOADDIR="$DIR"
if [[ -n "$GRAPH" ]]; then
  # one graph for every file matching GLOB (N-Triples or Turtle, gzipped or not)
  for f in "$DIR"/$GLOB; do
    [[ -e "$f" ]] || continue
    n=$((n + 1))
  done
  [[ $n -gt 0 ]] || { echo "no $GLOB files in $DIR"; exit 1; }
  echo "  $n file(s) $GLOB -> <$GRAPH>"
else
  for f in "$DIR"/*.ttl; do
    [[ "$f" == *_metadata.ttl ]] && continue
    n=$((n + 1))
    if [[ ! -f "$f.graph" ]]; then
      stem="$(basename "$f" .ttl)"
      printf '%s%s\n' "$BASE" "${stem%_v[0-9]*}" > "$f.graph"     # spreadsheets_validated_v2.2.1 -> .../spreadsheets_validated
    fi
    echo "  $(basename "$f") -> <$(cat "$f.graph")>"
  done
  [[ $n -gt 0 ]] || { echo "no .ttl files in $DIR"; exit 1; }
  # metadata files are not part of the graph content: keep them out of the bulk loader
  if compgen -G "$DIR/*_metadata.ttl" >/dev/null; then
    LOADDIR="$DIR/.load"
    mkdir -p "$LOADDIR"
    for f in "$DIR"/*.ttl; do [[ "$f" == *_metadata.ttl ]] || cp -f "$f" "$f.graph" "$LOADDIR/"; done
  fi
fi

hostpath() { if command -v cygpath >/dev/null; then cygpath -w "$(cd "$1" && pwd)"; else (cd "$1" && pwd); fi; }
HOSTDIR="$(hostpath "$LOADDIR")"
EXTRA=()
if [[ -n "$BUFFERS" ]]; then
  EXTRA+=(-e "VIRT_Parameters_NumberOfBuffers=$BUFFERS" -e "VIRT_Parameters_MaxDirtyBuffers=$((BUFFERS * 3 / 4))")
fi
if [[ -n "$DBDIR" ]]; then
  mkdir -p "$DBDIR"
  EXTRA+=(-v "$(hostpath "$DBDIR"):/database")
fi
"${DK[@]}" rm -f "$NAME" >/dev/null 2>&1 || true
echo "[run] $IMAGE as $NAME on :$PORT, data from $HOSTDIR (via ${DK[*]})${BUFFERS:+, NumberOfBuffers=$BUFFERS}${DBDIR:+, database in $DBDIR}"
MSYS_NO_PATHCONV=1 "${DK[@]}" run -d --name "$NAME" -p "$PORT:8890" \
  -e DBA_PASSWORD=dba -e "VIRT_Parameters_DirsAllowed=., ../vad, /import" \
  ${EXTRA[@]+"${EXTRA[@]}"} -v "$HOSTDIR:/import:ro" "$IMAGE" >/dev/null

isql() { MSYS_NO_PATHCONV=1 "${DK[@]}" exec "$NAME" isql 1111 dba dba "$@"; }
echo -n "[wait] Virtuoso starting"
up=0
for _ in $(seq 1 180); do
  if isql exec="status();" >/dev/null 2>&1; then echo " ok"; up=1; break; fi
  echo -n "."; sleep 2
done
[[ $up == 1 ]] || { echo " Virtuoso did not start: ${DK[*]} logs $NAME"; exit 1; }

if [[ -z "$GRAPH" ]]; then
  echo "[load] bulk loading $n graphs"
  isql exec="ld_dir('/import', '*.ttl', NULL); rdf_loader_run(); checkpoint; SELECT ll_file, ll_state, ll_error FROM DB.DBA.load_list;"
  echo "[done] SPARQL endpoint: http://localhost:$PORT/sparql  (stop it with: ${DK[*]} rm -f $NAME)"
  exit 0
fi

# single-graph KG: load once; with DBDIR a restart finds the graph already there
loaded="$(isql exec="SELECT COUNT(*) FROM DB.DBA.load_list WHERE ll_graph = '$GRAPH' AND ll_state = 2 AND ll_error IS NULL;" \
          2>/dev/null | grep -Eo '^[[:space:]]*[0-9]+[[:space:]]*$' | tr -d '[:space:]' | head -1 || true)"
if [[ "${loaded:-0}" -gt 0 ]]; then
  echo "[load] <$GRAPH> already loaded in this database ($loaded file(s)): skipped"
else
  echo "[load] bulk loading $n file(s) into <$GRAPH> with $LOADERS loader(s) — large dumps take a while"
  isql exec="ld_dir('/import', '$GLOB', '$GRAPH');"
  if [[ -n "$EXTRA_GLOB" && -n "$EXTRA_GRAPH" ]]; then
    echo "[load] also $EXTRA_GLOB -> <$EXTRA_GRAPH>"
    isql exec="ld_dir('/import', '$EXTRA_GLOB', '$EXTRA_GRAPH');"
  fi
  pids=()
  for _ in $(seq 1 "$LOADERS"); do isql exec="rdf_loader_run();" >/dev/null & pids+=($!); done
  for p in "${pids[@]}"; do wait "$p"; done
  isql exec="checkpoint;"
  bad="$(isql exec="SELECT ll_file, ll_error FROM DB.DBA.load_list WHERE ll_graph = '$GRAPH' AND ll_error IS NOT NULL;" | grep -c '/import' || true)"
  if [[ "${bad:-0}" -gt 0 ]]; then
    isql exec="SELECT ll_file, ll_error FROM DB.DBA.load_list WHERE ll_graph = '$GRAPH' AND ll_error IS NOT NULL;"
    echo "[load] $bad file(s) failed to load (above)"; exit 1
  fi
fi
isql exec="SPARQL SELECT COUNT(*) FROM <$GRAPH> WHERE { ?s ?p ?o };" | sed -n '/^[[:space:]]*[0-9]/p' | head -1 | \
  xargs -I{} echo "[done] <$GRAPH>: {} triples"
echo "[done] SPARQL endpoint: http://localhost:$PORT/sparql  (stop it with: ${DK[*]} rm -f $NAME)"
