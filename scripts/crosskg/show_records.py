#!/usr/bin/env python3
"""
show_records.py — read the evaluation's records question by question: the question, the gold
query, the predicted query, the scores and the execution outcome, and for agent configurations the
steps the agent took. For checking a run by eye (why did this cell score 0?).

    python scripts/crosskg/show_records.py --model qwen3.5:27b --config s5 --zero
    python scripts/crosskg/show_records.py --model ministral --config a2 --qid cq_gq06 --trace
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def clip(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if n <= 0 or len(s) <= n else s[:n] + f" …[+{len(s) - n} chars]"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results" / "crosskg_v2")
    ap.add_argument("--kg", default=None, help="graph folder (matwerk)")
    ap.add_argument("--config", default=None, help="code name: s0-s5, a1 or a2")
    ap.add_argument("--model", default=None, help="substring of the model name")
    ap.add_argument("--qid", default=None, help="substring of the question id")
    ap.add_argument("--zero", action="store_true", help="only records with F1 = 0")
    ap.add_argument("--trace", action="store_true", help="also print the agent's steps")
    ap.add_argument("--width", type=int, default=1500, help="clip queries to this many characters (0 = all)")
    args = ap.parse_args()

    n = 0
    for p in sorted(args.root.glob("*/*/*/eval_raw.json")):
        kg = p.parts[-4]
        if args.kg and kg != args.kg:
            continue
        traces = {}
        tp = p.parent / "agent_traces.jsonl"
        if args.trace and tp.exists():
            for line in tp.read_text(encoding="utf-8").splitlines():
                t = json.loads(line)
                traces[(t["llm"], t["config"], t["question_id"])] = t["trace"]
        for r in json.loads(p.read_text(encoding="utf-8")):
            if args.config and r["config"] != args.config:
                continue
            if args.model and args.model not in r["llm"]:
                continue
            if args.qid and args.qid not in r["question_id"]:
                continue
            if args.zero and float(r.get("f1") or 0) > 0:
                continue
            n += 1
            print("=" * 100)
            print(f"{kg} | {r['config']} | {r['llm'].split('|', 1)[-1]} | {r['question_id']} | "
                  f"category {r.get('category')}")
            print(f"F1 {r.get('f1')}  F1_values {r.get('f1_values')}  P {r.get('precision')}  "
                  f"R {r.get('recall')}  contain {r.get('f1_contain')}")
            print(f"executed(rows>0) {r.get('executed')}  valid {r.get('valid')}  hallucinated "
                  f"{r.get('hallucinated')}  gold_rows {r.get('gold_rows')}  gen {r.get('gen_seconds')}s  "
                  f"exec {r.get('exec_seconds')}s  tokens {r.get('input_tokens')}+{r.get('output_tokens')}"
                  + (f"  steps {r.get('steps')}" if "steps" in r else ""))
            if r.get("exec_error"):
                print(f"exec_error: {clip(r['exec_error'], 400)}")
            if r.get("error"):
                print(f"ERROR: {clip(r['error'], 400)}")
            print(f"Q: {r['question']}")
            print(f"--- gold\n{clip(r.get('gold_sparql'), args.width)}")
            print(f"--- predicted\n{clip(r.get('sparql'), args.width) or '(none)'}")
            tr = traces.get((r["llm"], r["config"], r["question_id"]))
            if tr:
                print("--- agent steps")
                for s in tr:
                    line = f"  [{s.get('step')}] {s.get('action')} {clip(str(s.get('arg', '')), 120)}"
                    if s.get("query"):
                        line += f"\n      query: {clip(s['query'].replace(chr(10), ' '), 300)}"
                    if s.get("observation"):
                        line += f"\n      obs:   {clip(s['observation'].replace(chr(10), ' '), 300)}"
                    if s.get("reply") and not s.get("action"):
                        line += f"\n      reply: {clip(s['reply'].replace(chr(10), ' '), 300)}"
                    print(line)
    print("=" * 100)
    print(f"{n} records")


if __name__ == "__main__":
    main()
