#!/usr/bin/env python3
"""
prepare_matwerk.py — the MatWerk question sets of the evaluation
(data/crosskg/matwerk/{test,pool,dev,manifest}.json):

  test.json  the competency questions (data/benchmark/matwerk-cq-v2.2.1.json): single information
             needs reformulated from the KG maintainers' 22 published example queries
             (general_queries.md), no "list all X" questions, each with a gold query verified on the
             pinned v2.2.1 snapshot and a complexity class (scripts/crosskg/cq_complexity.py:
             one-hop, two-hop, multi-hop, aggregation)
  pool.json  the SPARQL query examples: the 22 published example queries themselves
             (data/benchmark/matwerk-published-queries-v2.2.1.json; repaired for v2.2.1 where the
             release broke them). The test questions are derived from them.
  dev.json   the 22 earlier competency questions (data/benchmark/matwerk-kg.json), used only to
             develop prompts, never to report results.

    python scripts/crosskg/prepare_matwerk.py --endpoint http://localhost:8890/sparql
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cq_complexity import complexity                                  # noqa: E402
from query_text import embedding_text, labels, structure              # noqa: E402
from app.sparql import _inject_prefixes, run_query                    # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--endpoint", default="http://localhost:8890/sparql")
    ap.add_argument("--out", type=Path, default=ROOT / "data/crosskg/matwerk")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    cqs = json.loads((ROOT / "data/benchmark/matwerk-cq-v2.2.1.json").read_text(encoding="utf-8"))
    pub = json.loads((ROOT / "data/benchmark/matwerk-published-queries-v2.2.1.json").read_text(encoding="utf-8"))
    dev = json.loads((ROOT / "data/benchmark/matwerk-kg.json").read_text(encoding="utf-8"))

    # every gold must still answer on the endpoint the runs use
    test = []
    for q in cqs:
        got, kind, msg = run_query(a.endpoint, q["gold_sparql"])
        if kind:
            sys.exit(f"{q['id']}: gold failed on {a.endpoint} ({kind}): {msg}")
        if len(got) != q["gold_rows"]:
            print(f"  note {q['id']}: {len(got)} rows here, {q['gold_rows']} when built", file=sys.stderr)
        st = structure(_inject_prefixes(q["gold_sparql"]))
        cx = complexity(_inject_prefixes(q["gold_sparql"]))
        test.append({"id": q["id"], "question": q["question"], "gold_sparql": q["gold_sparql"],
                     "category": cx["category"], "hops": cx["hops"], "hop_depth": st["depth"],
                     "n_patterns": st["patterns"], "gold_rows": len(got), "source_id": q["source_id"]})

    st_pool = {p["source_id"]: structure(_inject_prefixes(p["sparql"])) for p in pub}
    iris = sorted({i for s in st_pool.values() for i in s["classes"] + s["predicates"]})
    lab = labels(a.endpoint, iris)
    pool = [{"id": p["source_id"], "question": p["question"], "sparql": p["sparql"],
             "category": "published example", "source": p["provenance"],
             "embedding_text": embedding_text({"question": p["question"]}, st_pool[p["source_id"]], lab)}
            for p in pub]

    dev_out = [{"id": d["id"], "question": d["question"], "gold_sparql": d["gold_sparql"],
                "category": complexity(_inject_prefixes(d["gold_sparql"]))["category"],
                "hop_depth": d.get("hop_depth"),
                "gold_rows": d.get("gold_rows")} for d in dev]

    manifest = {"kg": "MatWerk KG v2.2.1 (pinned snapshot)", "endpoint": a.endpoint,
                "test": len(test), "pool": len(pool), "dev": len(dev_out),
                "test_by_category": dict(Counter(t["category"] for t in test)),
                "test_by_source": dict(Counter(t["source_id"] for t in test)),
                "pool_source": "general_queries.md of the NFDI-MatWerk KG repository (22 queries)",
                "templates": "data/patterns/matwerk_maintainer_patterns.json (docs/patterns, 24 patterns)"}
    for name, obj in (("test", test), ("pool", pool), ("dev", dev_out), ("manifest", manifest)):
        (a.out / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
