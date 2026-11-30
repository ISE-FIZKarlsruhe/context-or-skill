#!/usr/bin/env python3
"""
apply_gold_repair.py — rebuild the MatWerk KG benchmark gold from the audited repair
file, so the repair is reproducible and reviewable.

Input:  data/benchmark/gold_repair_v2.2.1.json — one entry per question: the old and
        repaired gold query, row counts verified on the live endpoint, the reason for
        the change, and (for two questions) a replacement question text.
Output: data/benchmark/matwerk-kg.json           22 competency questions
        data/benchmark/matwerk-kg-examples.json  22 example questions
        data/examples/examples.json              the few-shot pool (same 22 examples;
                                                 sparql + enrichment regenerated)
Each benchmark entry gains `gold_rows` (row count when verified) and `kg_release`, so
scripts/check_gold.py can detect when a later KG release breaks a gold query again.
`hop_depth` is recomputed from the repaired query (definition in scripts/gold_hops.py).

The label "MSE-KG" / "MSE knowledge graph" in question texts becomes "MatWerk KG" /
"MatWerk knowledge graph" (as in the upstream matwerk docs/general_queries.md);
question ids are kept unchanged, as stable keys into earlier results.

Usage:  python scripts/apply_gold_repair.py [--check]   (--check: re-run every gold query)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from gold_hops import hop_depth                 # noqa: E402

REPAIR = ROOT / "data" / "benchmark" / "gold_repair_v2.2.1.json"
CQ_OUT = ROOT / "data" / "benchmark" / "matwerk-kg.json"
EX_OUT = ROOT / "data" / "benchmark" / "matwerk-kg-examples.json"
POOL = ROOT / "data" / "examples" / "examples.json"
RELEASE = "v2.2.1"


def rename(text: str) -> str:
    text = re.sub(r"\bMSE[- ]KG\b", "MatWerk KG", text)
    return re.sub(r"\bMSE knowledge graph\b", "MatWerk knowledge graph", text)


def enrich(question: str, sparql: str) -> dict:
    spec = importlib.util.spec_from_file_location("bee", ROOT / "scripts" / "build_examples_enriched.py")
    if spec is None or spec.loader is None:
        raise ImportError("scripts/build_examples_enriched.py")
    bee = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bee)
    return bee.enrich_example(question, sparql)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--check", action="store_true", help="re-run every repaired gold query first")
    args = ap.parse_args()
    repair = json.loads(REPAIR.read_text(encoding="utf-8"))
    entries = repair["questions"]

    if args.check:
        from app.sparql import execute_sparql
        bad = 0
        for e in entries:
            rows = len(execute_sparql(repair["endpoint"], e["gold_sparql"])["results"]["bindings"])
            ok = rows == e["rows"]
            bad += not ok
            print(f"{'ok ' if ok else 'BAD'} {e['id'][:50]:50} {rows:>5} rows (recorded {e['rows']})")
        if bad:
            sys.exit(f"{bad} gold queries no longer return their recorded row count")

    cq, ex = [], []
    for e in entries:
        q = {"id": e["id"], "category": e["category"], "hop_depth": hop_depth(e["gold_sparql"]),
             "question": rename(e.get("new_question") or e["question"]),
             "gold_sparql": e["gold_sparql"], "gold_rows": e["rows"], "kg_release": RELEASE}
        if e["file"] == "mse-kg-examples.json":
            q["source"] = e.get("source", "manually_crafted_examples")
            ex.append(q)
        else:
            cq.append(q)
    CQ_OUT.write_text(json.dumps(cq, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    EX_OUT.write_text(json.dumps(ex, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # few-shot pool: same ids, repaired sparql, regenerated enrichment
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in ex}
    for p in pool:
        q = by_id.get(p["id"])
        if not q:
            continue
        p["question"] = q["question"]
        p["sparql"] = q["gold_sparql"]
        # the example benchmark is also read from this pool (--gold-key sparql --loo)
        p["category"], p["hop_depth"], p["gold_rows"] = q["category"], q["hop_depth"], q["gold_rows"]
        custom = (repair.get("pool_embedding_text") or {}).get(p["id"])
        p.update(enrich(q["question"], q["gold_sparql"]))
        if custom:                      # hand-written retrieval text of the crafted examples
            p["embedding_text"] = custom
    POOL.write_text(json.dumps(pool, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {CQ_OUT.name} ({len(cq)}), {EX_OUT.name} ({len(ex)}), {POOL.name} ({len(pool)} examples)")
    print("next: bash scripts/rebuild_indexes.sh   (the example index embeds the new pool)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
