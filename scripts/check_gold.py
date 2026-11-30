#!/usr/bin/env python3
"""
check_gold.py — detect KG drift: re-run every gold query and compare its row count with
the `gold_rows` recorded when the gold was last verified.

Run it after every MatWerk KG release, BEFORE evaluating anything. Release v2.2.1 broke
15 of 44 gold queries silently (empty results scored as F1 = 0 for every model) and
left others wrong; this turns that into a failing check.

Exit status: 0 if every query reproduces its recorded count, 1 otherwise.

Usage:
    python scripts/check_gold.py                       # both MatWerk KG benchmarks
    python scripts/check_gold.py data/benchmark/matwerk-kg.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.sparql import execute_sparql            # noqa: E402

DEFAULT = ["data/benchmark/matwerk-kg.json", "data/benchmark/matwerk-kg-examples.json"]
ENDPOINT = os.getenv("SPARQL_ENDPOINT", "https://nfdi.fiz-karlsruhe.de/matwerk/sparql")


def main() -> int:
    bad = 0
    for rel in sys.argv[1:] or DEFAULT:
        path = Path(rel) if Path(rel).is_absolute() else ROOT / rel
        for q in json.loads(path.read_text(encoding="utf-8")):
            try:
                rows = len(execute_sparql(ENDPOINT, q["gold_sparql"])["results"]["bindings"])
                note = ""
            except Exception as e:                 # noqa: BLE001
                rows, note = -1, f"  ERROR {str(e)[:80]}"
            want = q.get("gold_rows")
            status = "ok " if rows == want else ("EMPTY" if rows == 0 else "DIFF")
            bad += status != "ok "
            print(f"{status:5} {path.stem[:18]:18} {q['id'][:44]:44} {rows:>6} rows (recorded {want}){note}")
    print(f"\n{bad} gold queries changed since they were verified" if bad else "\nall gold queries reproduce")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
