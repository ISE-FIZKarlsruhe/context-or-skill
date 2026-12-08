#!/usr/bin/env python3
"""
matwerk_tables.py — the result tables of the MatWerk evaluation, recomputed from the per-question
records that scripts/crosskg/run.sh (open models) and run_api.sh (API models) write:

    <root>/matwerk/test/<model>/eval_raw.json

    python scripts/crosskg/matwerk_tables.py                      # Markdown to stdout
    python scripts/crosskg/matwerk_tables.py --out results/crosskg_v2/matwerk/tables.md

Tables
  1. value F1 (%) per model and configuration (S0-S5 single pass, A1 LLM-guided agent, A2 skill-guided
     agent); the mean over the open models with its bootstrap 95% CI over questions, seconds and tokens
     per question, and the mean per complexity class of the gold query
  2. paired sign-flip permutation tests over questions (10,000 resamples, two-sided) on the per-question
     mean over the open models, for value F1 and row F1, with Holm's correction over the ten value-F1
     tests
  3. the open-model means on the questions whose own source query is, or is not, among the three SPARQL
     query examples that retrieval placed in the prompt

Rules: a record with an error is left out; a model's cell enters a mean only if it holds at least 90% of
the questions; a mean or a test covers the questions every included model has. Value F1 (`f1_values`)
compares the sets of all values a result binds, row F1 (`f1`) compares rows. A predicted query that timed
out on the endpoint is charged 120 s, the time of one try, as rescore.py --timeouts records it.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
KG = "matwerk"
CFG_ID = {"s0": "S0", "s1": "S1", "s2": "S2", "s3": "S3", "s4": "S4", "s5": "S5", "a1": "A1", "a2": "A2"}
CFGS = list(CFG_ID.values())
LABEL = {"S0": "zero-shot", "S1": "ontology elements", "S2": "SPARQL query examples", "S3": "patterns",
         "S4": "S1 + S2", "S5": "S1 + S2 + S3", "A1": "LLM-guided agent", "A2": "skill-guided agent"}
FULL = "S5"                                     # the single pass whose context the agents receive
OPEN = ["ministral-3:8b", "qwen3.5:9b", "gemma4:12b", "gpt-oss:20b", "qwen3.5:27b",
        "olmo-3.1:32b-instruct", "gpt-oss:120b"]
API = ["claude-opus-5-5"]
NAME = {"ministral-3:8b": "Ministral 3 8B", "qwen3.5:9b": "Qwen3.5 9B", "gemma4:12b": "Gemma 4 12B",
        "gpt-oss:20b": "gpt-oss 20B", "qwen3.5:27b": "Qwen3.5 27B", "olmo-3.1:32b-instruct": "OLMo 3.1 32B",
        "gpt-oss:120b": "gpt-oss 120B", "claude-opus-5-5": "Claude Opus 5.5"}
CLASSES = ["one-hop", "two-hop", "multi-hop", "aggregation"]
TESTS = [("S1", "S0", "Q1", "ontology elements"),
         ("S2", "S0", "Q1", "SPARQL query examples"),
         ("S3", "S0", "Q1", "patterns"),
         ("S3", "S2", "Q1", "patterns vs examples"),
         ("S4", "S2", "Q1", "elements added to examples"),
         ("S5", "S4", "Q1", "patterns added"),
         ("A1", FULL, "Q2", "LLM-guided agent, same context"),
         ("A2", FULL, "Q2", "skill-guided agent, same context"),
         ("A2", "S3", "Q2", "against the best single pass"),
         ("A2", "A1", "Q3", "skill- vs LLM-guided")]
MIN_SHARE = 0.9
REPS = 10_000


# ── records ─────────────────────────────────────────────────────────────────────────────────────
def load(root: Path):
    """cells[model][config][(set, question)] = record; cats[(set, question)] = complexity class."""
    cells = defaultdict(lambda: defaultdict(dict))
    cats = {}
    for p in sorted(root.glob(f"{KG}/*/*/eval_raw.json")):
        qset = p.parts[-3]
        for r in json.loads(p.read_text(encoding="utf-8")):
            if r.get("error") or r.get("config") not in CFG_ID:
                continue
            ee = str(r.get("exec_error") or "")
            ex = float(r.get("exec_seconds") or 0)
            if ee.startswith("timeout: the query did not finish within the time limit (") and ex > 120:
                r = {**r, "exec_seconds": 120.0, "total_seconds": float(r.get("total_seconds") or 0) - ex + 120.0}
            if r.get("gold_rows", 1) == 0:      # a gold query that returns nothing is not a question
                continue
            key = (qset, r["question_id"])
            cells[r["llm"].split("|", 1)[-1]][CFG_ID[r["config"]]][key] = r
            cats[key] = r.get("category") or qset
    return cells, cats


# ── statistics ──────────────────────────────────────────────────────────────────────────────────
def _mean(d: dict) -> float | None:
    return sum(d.values()) / len(d) if d else None


def boot_ci(vals, seed: int = 0):
    """Bootstrap 95% CI of the mean over questions."""
    v = np.asarray(list(vals), dtype=float)
    if len(v) < 2:
        return None, None
    idx = np.random.default_rng(seed).integers(0, len(v), size=(REPS, len(v)))
    m = v[idx].mean(axis=1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def perm_test(a: dict, b: dict, seed: int = 0):
    """Paired sign-flip permutation test on the questions both sides have: (n, mean_a, mean_b, delta, p)."""
    keys = sorted(set(a) & set(b))
    if len(keys) < 2:
        return None
    d = np.asarray([a[k] - b[k] for k in keys], dtype=float)
    obs = float(d.mean())
    if not np.any(d):
        return len(keys), _mean({k: a[k] for k in keys}), _mean({k: b[k] for k in keys}), 0.0, 1.0
    signs = np.random.default_rng(seed).choice([-1.0, 1.0], size=(REPS, len(d)))
    perm = (signs * d).mean(axis=1)
    p = (np.sum(np.abs(perm) >= abs(obs) - 1e-9) + 1) / (REPS + 1)
    return len(keys), _mean({k: a[k] for k in keys}), _mean({k: b[k] for k in keys}), obs, float(p)


class Study:
    def __init__(self, root: Path):
        self.cells, self.cats = load(root)
        self.nq = len(self.cats)

    def recs(self, m: str, c: str) -> dict:
        return self.cells.get(m, {}).get(c, {})

    def complete(self, m: str, c: str) -> bool:
        return len(self.recs(m, c)) >= MIN_SHARE * self.nq

    def cell(self, m: str, c: str) -> dict | None:
        v = list(self.recs(m, c).values())
        if not v:
            return None
        g = lambda f: float(np.mean([float(x.get(f) or 0) for x in v]))  # noqa: E731
        return {"n": len(v), "f1v": g("f1_values"), "f1": g("f1"), "secs": g("total_seconds"),
                "tok": g("total_tokens"), "usd": g("cost_usd")}

    def pq(self, models: list, c: str, field: str = "f1_values", keys=None) -> dict:
        """{question: mean of field over the models}, on the questions every model has."""
        per = [self.recs(m, c) for m in models]
        if not per or not all(per):
            return {}
        common = set.intersection(*[set(p) for p in per])
        if keys is not None:
            common &= set(keys)
        return {k: float(np.mean([float(p[k].get(field) or 0) for p in per])) for k in sorted(common)}

    def included(self, cfgs: list) -> list:
        return [m for m in OPEN if all(self.complete(m, c) for c in cfgs)]

    def mean_cell(self, c: str) -> dict | None:
        ms = self.included([c])
        d = self.pq(ms, c) if ms else {}
        if not d:
            return None
        lo, hi = boot_ci(d.values())
        return {"mean": float(np.mean(list(d.values()))), "lo": lo, "hi": hi, "n": len(d), "models": ms,
                "secs": float(np.mean(list(self.pq(ms, c, "total_seconds").values()))),
                "tok": float(np.mean(list(self.pq(ms, c, "total_tokens").values()))),
                "f1": float(np.mean(list(self.pq(ms, c, "f1").values())))}

    def test(self, a: str, b: str) -> dict | None:
        ms = self.included([a, b])
        res = perm_test(self.pq(ms, a), self.pq(ms, b)) if ms else None
        if res is None:
            return None
        n, ma, mb, d, p = res
        row = perm_test(self.pq(ms, a, "f1"), self.pq(ms, b, "f1"))
        return {"n": n, "a": ma, "b": mb, "d": d, "p": p, "models": ms,
                "rowd": row[3] if row else None, "rowp": row[4] if row else None}


# ── formatting (the rounding of the paper's tables) ─────────────────────────────────────────────
def f1(x) -> str:
    return "–" if x is None else f"{x:.1f}"


def secs(x) -> str:
    return "–" if x is None else (f"{x:.0f}" if x >= 10 else f"{x:.1f}")


def ktok(x) -> str:
    return "–" if x is None else (f"{x / 1000:.0f}k" if x >= 10000 else f"{x / 1000:.1f}k")


def delta(x) -> str:
    return "–" if x is None else (f"+{x:.1f}" if x >= 0 else f"−{abs(x):.1f}")


def pcell(p) -> str:
    return "–" if p is None else ("<0.001" if p < 0.001 else f"{p:.3f}")


def table_results(s: Study) -> list[str]:
    head = "| model | " + " | ".join(CFGS) + " |"
    out = [f"## 1. Value F1 (%) on the {s.nq} questions",
           "",
           "Per model and configuration; each model's best configuration in bold; a count in parentheses "
           "is the number of questions of an incomplete cell. Open mean: per-question mean over the seven "
           "open models on the questions all of them have, its bootstrap 95% CI, seconds and tokens per "
           "question, and the mean per complexity class (number of questions).",
           "", head, "|" + "---|" * (len(CFGS) + 1)]

    def model_row(m):
        cs = {c: s.cell(m, c) for c in CFGS}
        best = max((x["f1v"] for x in cs.values() if x), default=None)
        vals = []
        for c in CFGS:
            x = cs[c]
            if not x:
                vals.append("–")
                continue
            v = f1(x["f1v"]) + (f" ({x['n']})" if x["n"] < s.nq else "")
            vals.append(f"**{v}**" if best is not None and abs(x["f1v"] - best) < 1e-9 else v)
        return f"| {NAME[m]} | " + " | ".join(vals) + " |"

    out += [model_row(m) for m in OPEN]
    means = {c: s.mean_cell(c) for c in CFGS}
    top = max(x["mean"] for x in means.values() if x)
    out.append("| **open mean** | " + " | ".join(
        "–" if not x else (f"**{f1(x['mean'])}**" if abs(x["mean"] - top) < 1e-9 else f1(x["mean"]))
        + (f" ({x['n']})" if x and x["n"] < s.nq else "") for x in means.values()) + " |")
    out.append("| 95% CI | " + " | ".join(f"{x['lo']:.0f}–{x['hi']:.0f}" if x else "–" for x in means.values()) + " |")
    out.append("| seconds | " + " | ".join(secs(x["secs"]) if x else "–" for x in means.values()) + " |")
    out.append("| tokens | " + " | ".join(ktok(x["tok"]) if x else "–" for x in means.values()) + " |")
    out.append("| row F1 | " + " | ".join(f1(x["f1"]) if x else "–" for x in means.values()) + " |")
    groups = defaultdict(list)
    for key, cat in s.cats.items():
        groups[cat].append(key)
    for g in CLASSES:
        keys = groups.get(g, [])
        vals = []
        for c in CFGS:
            ms = s.included([c])
            d = s.pq(ms, c, keys=keys) if ms else {}
            vals.append("–" if not d else f1(float(np.mean(list(d.values())))) +
                        (f" ({len(d)})" if len(d) < len(keys) else ""))
        out.append(f"| {g} ({len(keys)}) | " + " | ".join(vals) + " |")
    out += [model_row(m) for m in API]
    absent = [f"{NAME[m]} {c}" for m in OPEN + API for c in CFGS if not s.recs(m, c)]
    if absent:
        out += ["", "Not run: " + ", ".join(absent) + "."]
    return out


def table_tests(s: Study) -> list[str]:
    res = {(a, b): s.test(a, b) for a, b, _, _ in TESTS}
    ps = sorted(((t["p"], k) for k, t in res.items() if t), key=lambda x: x[0])
    holm, run = {}, 0.0
    for i, (p, k) in enumerate(ps):                    # Holm's step-down adjustment
        run = max(run, min(1.0, (len(ps) - i) * p))
        holm[k] = run
    ns = sorted({t["n"] for t in res.values() if t})
    out = [f"## 2. Paired tests (open models, {'/'.join(map(str, ns))} questions)",
           "",
           "Sign-flip permutation test over questions on the per-question mean over the open models "
           f"(10,000 resamples, two-sided); Δ in F1 points, uncorrected p, and Holm's adjusted p over the "
           f"{len(ps)} value-F1 tests († p < 0.05 uncorrected, not significant after Holm).",
           "", "| contrast | Δ value F1 | p | Holm p | Δ row F1 | p |", "|---|---|---|---|---|---|"]
    for a, b, _, what in TESTS:
        t = res[(a, b)]
        if not t:
            continue
        mark = "†" if t["p"] < 0.05 <= holm[(a, b)] else ""
        out.append(f"| {a} vs {b}: {what} | {delta(t['d'])} | {pcell(t['p'])}{mark} | {pcell(holm[(a, b)])} "
                   f"| {delta(t['rowd'])} | {pcell(t['rowp'])} |")
    return out


def table_source(s: Study) -> list[str]:
    flag = {}
    for m in OPEN + API:
        for key, r in s.recs(m, "S2").items():
            ex = r.get("example_ids")
            if r.get("source_id") and ex is not None:
                flag.setdefault(key, r["source_id"] in ex)
    out = ["## 3. Questions whose source query is among the retrieved examples",
           "",
           f"Retrieval places a question's own source query among its three SPARQL query examples for "
           f"{sum(flag.values())} of the {len(flag)} questions; open-model means on each group.",
           "", "| group | " + " | ".join(CFGS) + " |", "|" + "---|" * (len(CFGS) + 1)]
    for val, tag in ((True, "source query retrieved"), (False, "not retrieved")):
        keys = [k for k, v in flag.items() if v == val]
        vals = []
        for c in CFGS:
            ms = s.included([c])
            d = s.pq(ms, c, keys=keys) if ms else {}
            vals.append(f1(float(np.mean(list(d.values())))) if d else "–")
        out.append(f"| {tag} ({len(keys)}) | " + " | ".join(vals) + " |")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results" / "crosskg_v2")
    ap.add_argument("--out", type=Path, default=None, help="write the Markdown here instead of stdout")
    a = ap.parse_args()
    s = Study(a.root)
    if not s.nq:
        print(f"no records under {a.root}/{KG}/*/*/eval_raw.json", file=sys.stderr)
        return 1
    if not any(s.included([c]) for c in CFGS):          # e.g. the folder of a new API model alone
        print(f"no tables for {a.root}: they are means over the open models (OPEN), and no open model has "
              f"the records of a whole configuration there (models found: {', '.join(sorted(s.cells))}). "
              "To report another model, add it to OPEN or API and to NAME, and keep its records with the "
              "open models' records.", file=sys.stderr)
        return 0
    lines = ["# MatWerk KG v2.2.1: results of the evaluation", "",
             "Configurations: " + "; ".join(f"{c} {LABEL[c]}" for c in CFGS) + ". "
             "The agents receive the retrieved context of S5.", ""]
    for part in (table_results(s), table_tests(s), table_source(s)):
        lines += part + [""]
    text = "\n".join(lines)
    if a.out:
        a.out.write_text(text, encoding="utf-8")
        print(f"wrote {a.out}")
    else:
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
