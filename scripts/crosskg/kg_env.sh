# ---------------------------------------------------------------------------
# kg_env.sh — sourced by scripts/crosskg/run.sh and run_api.sh: the settings of the MatWerk KG
# evaluation. `kg_env matwerk` exports what the evaluation reads (endpoint, ontology-element and
# example index, pattern catalogue) and sets
#   KG_PORT KG_CONTAINER KG_DATA        (endpoint + inputs)
#   PASSES  "name|benchmark file|gold key|loo"   (the question set)
#   CONFIGS_SP  the single-pass configurations S0-S5
#   KG_TERMS    the ontology-element file the term index is built from
#
# The graph is a pinned snapshot of MatWerk KG release v2.2.1 (Zenodo, doi:10.5281/zenodo.23531121)
# in a local Virtuoso 7.2 on :8890 (python3 scripts/kg_snapshot.py fetch;
# bash scripts/kg_snapshot_virtuoso.sh), with 56 test questions derived from the maintainers'
# published SPARQL queries.
# ---------------------------------------------------------------------------
CROSSKG_KGS=(matwerk)

kg_env() {
  unset KG_SCHEMA_NAME KG_NAME
  export KG_ID="$1"
  KG_GRAPH="" KG_SNAPSHOT=""
  case "$1" in
    matwerk)
      # test: the competency questions reformulated from the maintainers' published queries;
      # SPARQL query examples: those 22 published queries; patterns: the maintainers' catalogue
      KG_PORT=8890 KG_CONTAINER=matwerk-kg-snapshot KG_DATA=data/crosskg/matwerk
      export SPARQL_ENDPOINT="${MATWERK_ENDPOINT:-http://localhost:8890/sparql}"
      export EVAL_INDEX_DIR=$KG_DATA/index EVAL_EXAMPLES_PATH=$KG_DATA/pool.json
      export ODP_CATALOG_PATH=data/patterns/matwerk_maintainer_patterns.json
      KG_TERMS=data/ontology/ontology_terms.json
      # the system prompt keeps its MatWerk wording (app/prompts.py default)
      PASSES=("test|$KG_DATA/test.json|gold_sparql|")
      CONFIGS_SP="s0 s1 s2 s3 s4 s5"
      ;;
    *)
      echo "unknown graph '$1': this repository holds the MatWerk KG evaluation (matwerk)"; return 1 ;;
  esac
}

# answers an ASK on the endpoint?
kg_up() {
  "${PY:-python3}" - "$1" <<'PYCHECK'
import sys, urllib.parse, urllib.request
url = sys.argv[1] + "?" + urllib.parse.urlencode({"query": "ASK { ?s ?p ?o }"})
req = urllib.request.Request(url, headers={"Accept": "application/sparql-results+json"})
try:
    sys.exit(0 if b"true" in urllib.request.urlopen(req, timeout=30).read() else 1)
except Exception:
    sys.exit(1)
PYCHECK
}
