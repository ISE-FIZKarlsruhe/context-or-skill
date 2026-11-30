#!/usr/bin/env python3
"""
rescore.py — score stored records again without asking any model again: the stored query is run
on the record's endpoint and scored exactly as scripts/eval_odp_ablation.py scores a new record
(valid, executed, unknown IRIs, row F1, value F1, containment, BLEU/ROUGE). Generation time and
tokens stay as recorded; the record gets "rescored": "<reason>", and the folder's
eval_summary.csv / eval_per_llm.csv are written again from its records.

Two selections:

  (default)    records whose query the current extraction (app.rag.strip_sparql_fences) reads
               differently. First use (2026-11-23): a reply that began with the query and ended
               with a closing ``` fence it never opened kept the fence in the query; 50
               single-pass records (48 ministral-3:8b, 2 gemma4:12b), 40 of which had failed
               with "syntax error at '`'".
  --timeouts   predicted queries that timed out: records with the error "prediction execution
               failed on transport: ReadTimeout ..." (the evaluation never blames a busy endpoint
               on the model), and records the scorer of 2026-11-23 settled as "timeout: ..." after
               its first timeouts. Each query is run once more on the now idle endpoint: if it
               finishes, it is scored with its rows; if it times out again while the endpoint
               answers ASK {}, it is a failed query (not valid, F1 0) charged one try (120 s);
               if the endpoint does not answer, the record is left as it is. Queries it decided
               itself are not run again (--redo does).

A query of either selection that times out on the idle, answering endpoint is a failed query.
Only the evaluation's graph folder (matwerk) is touched, each record on the endpoint it names (never
a default endpoint), so a second run changes nothing. Run it when no evaluation writes the folders
(on Linux it refuses to while one runs; elsewhere, make sure yourself), on a machine where the
pinned snapshot answers:

    python3 scripts/crosskg/rescore.py --root results/crosskg_v2 [--timeouts [--redo]] [--model ministral] [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import eval_odp_ablation as ev                                   # noqa: E402  (metrics, run_query)
from app.agent import kg_unknown_iris, load_kgq                   # noqa: E402
from app.rag import strip_sparql_fences                           # noqa: E402
from app.sparql import endpoint_up                                # noqa: E402

LIMIT_S = 120.0          # the scorer's client timeout (app/sparql.py execute_sparql): one try

# the columns eval_odp_ablation.main writes into eval_summary.csv / eval_per_llm.csv
COLS = ["n", "vpr", "esr", "bleu1", "rougeL", "precision", "recall", "f1", "avg_gen_s", "avg_total_s",
        "avg_in_tok", "avg_out_tok", "avg_total_tok", "avg_cost_usd", "total_cost_usd"]


def write_summaries(out: Path, records: list) -> None:
    """The folder's two summary CSVs, as eval_odp_ablation.main writes them."""
    cfgs = [c for c in ev.CONFIG_ORDER if any(r["config"] == c for r in records)]
    with open(out / "eval_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["config"] + COLS)
        for c in cfgs:
            a = ev.agg([r for r in records if r["config"] == c])
            w.writerow([c] + [a[k] for k in COLS])
    with open(out / "eval_per_llm.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["llm", "config"] + COLS)
        for llm in sorted({r["llm"] for r in records}):
            for c in cfgs:
                rs = [r for r in records if r["llm"] == llm and r["config"] == c]
                if rs:
                    a = ev.agg(rs)
                    w.writerow([llm, c] + [a[k] for k in COLS])


def evaluation_running() -> bool | None:
    """True if an eval_odp_ablation.py process runs (Linux /proc); None where that cannot be seen."""
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    for d in proc.iterdir():
        if d.name.isdigit():
            try:
                if b"eval_odp_ablation.py" in (d / "cmdline").read_bytes():
                    return True
            except OSError:
                continue
    return False


def score(r: dict, query: str, pred: list, kind: str | None, msg: str, gold: list, exec_s: float,
          kgq, endpoint: str, reason: str) -> None:
    """Fill the record's scoring fields as the evaluation does for a new record."""
    r.pop("error", None)
    r.update({
        "sparql": query,
        "valid": ev.validate_sparql(query)["ok"] and kind is None,
        "executed": len(pred) > 0,
        "hallucinated": bool(kg_unknown_iris(kgq, endpoint, query)),
        "exec_error": msg if kind else "",
        "gold_rows": len(gold),
        "exec_seconds": round(exec_s, 3),
        "total_seconds": round(float(r.get("gen_seconds") or 0) + exec_s, 3),
        **ev.bleu_scores(query, r["gold_sparql"]), **ev.rouge_scores(query, r["gold_sparql"]),
        **ev.answer_prf(pred, gold), **ev.answer_containment(pred, gold), **ev.answer_values(pred, gold),
        "rescored": reason,
    })


KGS = ("matwerk",)                  # the evaluation's graph: other folders are never touched


def timed_out(r: dict, redo: bool) -> bool:
    """A predicted query that timed out and is not decided yet (or, with redo, decided here)."""
    err = r.get("error") or ""
    if "prediction execution failed on transport" in err and "Timeout" in err:
        return True
    return str(r.get("exec_error") or "").startswith("timeout:") and (redo or r.get("rescored") != "timeout")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results/crosskg_v2")
    ap.add_argument("--timeouts", action="store_true", help="decide timed-out predicted queries (see above)")
    ap.add_argument("--kg", default=None, help="only this graph (matwerk)")
    ap.add_argument("--model", default=None, help="only folders whose name contains this")
    ap.add_argument("--dry-run", action="store_true", help="list the records that would change")
    ap.add_argument("--force", action="store_true", help="run although an evaluation process runs")
    ap.add_argument("--redo", action="store_true", help="--timeouts: decide again the queries it already decided")
    a = ap.parse_args()

    files = sorted(p for p in a.root.glob("*/*/*/eval_raw.json") if p.parts[-4] in KGS)
    if not files:
        sys.exit(f"no {'|'.join(KGS)}/<set>/<model>/eval_raw.json under {a.root} "
                 "(give the study root, e.g. results/crosskg_v2; narrow with --kg/--model)")
    if not a.dry_run and not a.force and evaluation_running():
        sys.exit("an evaluation (eval_odp_ablation.py) is running: run rescore.py after the chains, "
                 "including their retry pass (or pass --force)")

    kgq = load_kgq()
    gold_cache: dict[tuple, list] = {}
    up: dict[str, bool] = {}
    total = changed = skipped = 0
    for p in files:
        kg, model = p.parts[-4], p.parts[-2]
        if (a.kg and kg != a.kg) or (a.model and a.model not in model):
            continue
        stat0 = p.stat()
        recs = json.loads(p.read_text(encoding="utf-8"))
        n_file = 0
        for r in recs:
            if a.timeouts:
                if not timed_out(r, a.redo) or not r.get("sparql"):
                    continue
                query = r["sparql"]
            else:
                if r.get("error") or not r.get("sparql"):
                    continue
                query = strip_sparql_fences(r["sparql"])
                if query == r["sparql"]:
                    continue
            total += 1
            where = f"{kg}/{model} {r['config']} {r['question_id']}"
            if a.dry_run:
                print(f"  {where}" + ("" if a.timeouts else f": {len(r['sparql']) - len(query)} characters cut"))
                continue
            endpoint = r.get("endpoint")           # never a default: it may be another release
            if not endpoint:
                skipped += 1
                print(f"  record has no endpoint, left as it is: {where}")
                continue
            if endpoint not in up:
                up[endpoint] = endpoint_up(endpoint)
            if not up[endpoint]:
                skipped += 1
                print(f"  endpoint {endpoint} does not answer, left as it is: {where}")
                continue
            gkey = (endpoint, r["gold_sparql"])
            if gkey not in gold_cache:
                gold, gkind, gmsg = ev.run_query(endpoint, r["gold_sparql"])
                if gkind:
                    skipped += 1
                    print(f"  gold failed on {endpoint} ({gkind}: {gmsg[:120]}), left as it is: {where}")
                    continue
                gold_cache[gkey] = gold
            gold = gold_cache[gkey]
            t0 = time.time()
            got, kind, msg = ev.run_query(endpoint, query, tries=1 if a.timeouts else 3)
            exec_s = time.time() - t0
            if kind == "transport":
                # a query that times out on the idle, answering endpoint is a failed query, in both
                # modes (a fence-stripped query may be slow too)
                if "ReadTimeout" in msg and endpoint_up(endpoint):
                    score(r, query, [], "query", f"timeout: the query did not finish within {LIMIT_S:.0f} s "
                          f"on an idle endpoint ({msg[:120]})", gold, LIMIT_S, kgq, endpoint, "timeout")
                    n_file += 1
                    print(f"  failed query (times out on the idle endpoint): {where}")
                else:
                    skipped += 1
                    print(f"  endpoint failed ({msg[:120]}), left as it is: {where}")
                continue
            score(r, query, got or [], kind, msg if kind else "", gold, exec_s, kgq, endpoint,
                  "timeout" if a.timeouts else "fence")
            n_file += 1
            if a.timeouts:
                print(f"  {'answers now' if kind is None else 'rejected: ' + msg[:80]}: {where}")
        if n_file:
            st = p.stat()
            if (st.st_mtime_ns, st.st_size) != (stat0.st_mtime_ns, stat0.st_size):
                skipped += n_file
                print(f"  {kg}/{model}: eval_raw.json changed while this ran (an evaluation wrote it): "
                      "left as it is; run rescore.py again when no chain runs")
                continue
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(recs, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, p)
            write_summaries(p.parent, recs)
            changed += n_file
            print(f"  {kg}/{model}: {n_file} record(s) scored again")
    what = "timed-out" if a.timeouts else "read differently"
    if a.dry_run:
        print(f"{total} record(s) {what}; dry run, nothing written")
    else:
        print(f"{total} record(s) {what}; {changed} scored again" + (f", {skipped} left" if skipped else ""))


if __name__ == "__main__":
    main()
