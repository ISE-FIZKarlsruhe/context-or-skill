#!/usr/bin/env python3
"""
build_site_explorer.py — the data of the site's record explorer (docs/explore.md, docs/javascripts/explore.js):
every record of the study as compact JSON, read from the records themselves.

    python scripts/build_site_explorer.py            # writes docs/assets/data/explore/
    python scripts/build_site_explorer.py --check    # also prints the numbers the page shows, for comparison

Files (docs/assets/data/explore/)
  index.json                      the models, configurations, actions and the 56 questions (text, class, gold
                                  query, gold answer); value F1, row F1 and outcome of every record (the matrix);
                                  the means per model and configuration and the open-model means
                                  (matwerk_tables.Study), the paper's ten paired tests, and the agents' call-flow
                                  summaries per model and agent
  records/<model>.json            one model's 448 records: scores, outcome, seconds, tokens, US$, the predicted
                                  query, the endpoint's error, and for the agents the actions of the replies
  episodes/<model>.<A1|A2>.json   one model's 56 episodes of one agent, reply by reply (loaded on demand)

<model> is the model id with ":" replaced by "_", as in the results folders (qwen3.5:27b -> qwen3.5_27b); a
question is keyed by its benchmark id (cq_gq12_2).

The paper's records come from results/crosskg_v2 through matwerk_tables.Study, so every mean on the page is a
number of the paper's tables (a timed-out query is charged 120 s, as there). Claude Fable 5.2, run on 2026-12-01
after the paper, comes from results/fable52. Every text the page shows passes build_site_figures.mask(): e-mail
addresses keep only their domain, and an address that a stored clip cut before its domain loses its local part.
The records do not hold the rows a predicted query returned, only whether it returned any (`executed`); for an
agent, the row count of its final query is taken from the reply that ran that query, where one did: a RUN of the
model, or A2's run of a final query the model had not run (two queries are the same when action_tables.query_key
says so). The reply after the limit is never run: the program takes its query as the answer.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "crosskg"))
from matwerk_tables import API, CFGS, CLASSES, KG, LABEL, NAME, OPEN, TESTS, Study  # noqa: E402
from action_tables import own_calls, query_key, written_runs  # noqa: E402
from build_site_figures import OUTCOMES, THEMES, leak, mask, outcome, strings  # noqa: E402

OUT = ROOT / "docs" / "assets" / "data" / "explore"
PAPER = ROOT / "results" / "crosskg_v2"
LATER = ROOT / "results" / "fable52"
BENCH = ROOT / "data" / "benchmark" / "matwerk-cq-v2.2.1.json"

FABLE = "claude-fable-5-2"
NAMES = {**NAME, FABLE: "Claude Fable 5.2"}
AGENTS = ["A1", "A2"]
ACTIONS = ["SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN", "FINAL"]
NONE = "none"                       # a reply in which the program found no action it could read
FAMILY = {c: ("single pass" if c.startswith("S") else "agent") for c in CFGS}
WITH_EXAMPLES = {"S2", "S4", "S5", "A1", "A2"}
WHAT = {                            # the actions as docs/method.md describes them
    "SEARCH": "finds classes, properties and entities whose label matches, with their types and instance counts",
    "CLASS": "profiles a class on a sample of up to 300 of its instances: the 25 most used predicates, the type of "
             "node each reaches, literals one hop further, and incoming links",
    "PATHS": "shows how instances of two classes, or a class and an entity, actually connect",
    "DESCRIBE": "lists the triples around one entity, up to 60 outgoing and 60 incoming",
    "RUN": "runs a draft and reports rows, distinct counts, empty columns and duplicates",
    "FINAL": "ends the episode with the answer query",
}
GATES = {"unrun": "a final query that was never run", "ground": "a final query given before any term was grounded",
         "empty": "a final query that returned nothing"}
RESCORED = {"fence": "scored again after a fix of the query extraction (a closing ``` fence had stayed in the query)",
            "timeout": "the timed-out query was run once more on the idle endpoint and scored with that result"}

OBS_CLIP, ARG_CLIP, REPLY_CLIP, NOTE_CLIP, SPARQL_CLIP, ERR_CLIP = 1500, 300, 600, 400, 12000, 600
STORED_OBS = 400                    # the agent loop stores the first 400 characters of each observation
MAX_FILE, MAX_TOTAL = 2_000_000, 12_000_000

ROWS = re.compile(r"(\d+) rows? x (\d+) columns?\s*\((\d+(?:\.\d+)?)s\)")
ERROR = re.compile(r"^ERROR\b", re.M)


# ── helpers ─────────────────────────────────────────────────────────────────────────────────────
def text(s, n: int | None = None) -> str:
    """A text the page shows: e-mail addresses masked, then clipped to n characters. The clip can end a word right
    after an "@"; masking again turns that into "[...]@…", as mask() does for the records' own cuts."""
    t = mask(str(s or ""))
    if n is not None and len(t) > n:
        t = mask(t[:n].rstrip() + f" [... {len(t) - n} more characters]")
    return t


def num(x, d: int = 2):
    if x is None:
        return None
    x = round(float(x), d) + 0.0
    return int(x) if d == 0 else x


def slug(m: str) -> str:
    return m.replace(":", "_")


def dump(path: Path, obj) -> int:
    for s in strings(obj):                                   # nothing the page shows keeps an e-mail address
        left = leak(s)
        if left:
            raise SystemExit(f"build_site_explorer: an e-mail address survived in {path.name}: {left!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    path.write_text(data, encoding="utf-8", newline="\n")
    return len(data.encode("utf-8"))


def traces(folder: Path) -> dict:
    """{(config, question): trace} of one model folder; a later line replaces an earlier one (a re-run)."""
    out = {}
    p = folder / "agent_traces.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                t = json.loads(line)
                out[(t["config"].upper(), t["question_id"])] = t.get("trace") or []
    return out


def folders(root: Path) -> dict:
    """{model id: folder} of the records under root."""
    out = {}
    for p in sorted(root.glob(f"{KG}/*/*/eval_raw.json")):
        recs = json.loads(p.read_text(encoding="utf-8"))
        if recs:
            out[recs[0]["llm"].split("|", 1)[-1]] = p.parent
    return out


# ── one reply, one episode ──────────────────────────────────────────────────────────────────────
def reply(st: dict, i: int, n: int) -> dict:
    obs_raw = st.get("observation") or ""
    r = {"a": st.get("action") or NONE}
    arg = text(st.get("arg"), ARG_CLIP).strip()
    if arg:
        r["arg"] = arg
    q = text(st.get("query")).strip()
    if q:
        r["q"] = q
    obs = text(obs_raw, OBS_CLIP).strip()
    if obs:
        r["obs"] = obs
    if st.get("reply"):
        r["rep"] = text(st["reply"], REPLY_CLIP).strip()
    if st.get("notes"):
        r["notes"] = [text(x, NOTE_CLIP) for x in st["notes"]]
    if st.get("gate"):
        r["gate"] = st["gate"]
    m = ROWS.search(obs_raw)
    if m:
        r["rows"], r["cols"], r["qs"] = int(m[1]), int(m[2]), float(m[3])
    if ERROR.search(obs_raw):
        r["err"] = 1
    if "WARNING" in obs_raw:
        r["warn"] = 1
    if n > 10 and i == 10:              # the eleventh reply: asked for the final query after ten actions
        r["lim"] = 1
    return r


def ran_steps(trace: list) -> set[int]:
    """The replies whose query ran: a RUN the program carried out for the model (action_tables.written_runs) or
    A2's run of a final query the model had not run (gate "unrun"). The reply after the limit is never run: the
    program takes its query as the answer."""
    return {i for i, st in enumerate(trace) if written_runs({"_trace": [st]}) or st.get("gate") == "unrun"}


def episode_facts(rec: dict, trace: list) -> dict:
    """What the record and its episode say about the replies: action counts, the reply that holds the answer
    query (fin), the rows that query returned in the last reply that ran it (fr; absent when the episode never
    ran it), whether the answer is the query of the reply after the limit (ffl: no FINAL was accepted, and the
    program took that query without running it) and the replies A2's checks sent back (gp; gpr of them RUNs)."""
    acts = Counter(st.get("action") or NONE for st in trace)
    fq = query_key(rec.get("sparql"))
    ran = ran_steps(trace)
    fin, fr = -1, None
    for i, st in enumerate(trace):
        if fq and query_key(st.get("query")) == fq:
            fin = i
            if i in ran:
                obs = st.get("observation") or ""
                m = ROWS.search(obs)
                fr = ({"at": i, "rows": int(m[1]), "cols": int(m[2])} if m
                      else {"at": i, "err": 1} if ERROR.search(obs) else {"at": i})
    ff, lim = bool(rec.get("forced_final")), len(trace) > 10
    out = {"n": len(trace), "acts": {a: k for a, k in sorted(acts.items())}, "fin": fin, "ff": int(ff),
           "lim": int(lim)}
    if ff and lim and (trace[10].get("query") or "").strip():
        out["ffl"] = 1
    if fr:
        out["fr"] = fr
    if rec.get("gate_pushbacks"):
        out["gp"] = int(rec["gate_pushbacks"])
        gpr = sum(st.get("action") == "RUN" for st in trace if st.get("gate"))
        if gpr:                          # a RUN given before any term was grounded (the check also stops one)
            out["gpr"] = gpr
    return out


def record(r: dict, facts: dict | None) -> dict:
    out = {"v": num(r.get("f1_values")), "r": num(r.get("f1")), "o": OUTCOMES.index(outcome(r)),
           "s": num(r.get("total_seconds"), 1), "gs": num(r.get("gen_seconds"), 1), "es": num(r.get("exec_seconds"), 1),
           "ti": int(r.get("input_tokens") or 0), "to": int(r.get("output_tokens") or 0),
           "q": text(r.get("sparql"), SPARQL_CLIP), "val": int(bool(r.get("valid"))),
           "rows": int(bool(r.get("executed"))), "unk": int(bool(r.get("hallucinated")))}
    if r.get("exec_error"):
        out["err"] = text(r["exec_error"], ERR_CLIP)
    if float(r.get("cost_usd") or 0) > 0:
        out["usd"] = num(r["cost_usd"], 6)
    for k, short in (("cache_read_tokens", "cr"), ("cache_write_tokens", "cw")):
        if r.get(k):
            out[short] = int(r[k])
    if r.get("rescored") in RESCORED:
        out["rs"] = r["rescored"]
    if facts:
        out.update(facts)
    return out


# ── summaries ───────────────────────────────────────────────────────────────────────────────────
def flow(eps: list[tuple[str, dict, list]]) -> dict:
    """Call-flow summary of a set of episodes [(class, record, trace)]: which action follows which, the
    actions per episode by complexity class, the length of the episodes, how often they hit the limit, how the
    episodes without an accepted FINAL got their answer, and how many never call RUN. Every reply counts, the
    one after the limit as well."""
    keys = ACTIONS + [NONE]
    trans = {f: Counter() for f in ["start"] + keys}
    per = {c: Counter() for c in CLASSES}
    ncls = Counter()
    total = Counter()
    length = Counter()
    lim = ff = ffl = ffn = norun = gp = gpr = sent = 0
    for cls, rec, trace in eps:
        acts = [st.get("action") or NONE for st in trace]
        prev = "start"
        for a in acts:
            trans[prev][a] += 1
            prev = a
        ncls[cls] += 1
        per[cls].update(acts)
        total.update(acts)
        length[len(trace)] += 1
        lim += len(trace) > 10
        facts = episode_facts(rec, trace)
        ff += facts["ff"]                       # no FINAL accepted
        if facts.get("ffl"):                    # ... and the answer is the query of the reply after the limit,
            ffl += 1                            # which the program does not run
            ffn += "fr" not in facts            # ... and which no reply of the episode ran
        # the model never calls RUN, as the Accuracy page counts it (action_tables.own_calls): A2's program runs
        # of an unrun final query are not the model's calls
        norun += own_calls(rec, "RUN") == 0
        gp += facts.get("gp", 0)
        gpr += facts.get("gpr", 0)
        sent += any(st.get("gate") for st in trace)
    n = len(eps)
    return {
        "n": n, "lim": lim, "ff": ff, "ffl": ffl, "ffn": ffn, "norun": norun, "gp": gp, "gpr": gpr, "sent": sent,
        "replies": num(sum(length[k] * k for k in length) / n if n else 0, 3),
        "len": {str(k): length[k] for k in sorted(length)},
        "mean": {a: num(total[a] / n, 3) for a in keys if n},
        "trans": {f: {a: c[a] for a in keys if c[a]} for f, c in trans.items() if sum(c.values())},
        "cls": {c: {"n": ncls[c], **{a: num(per[c][a] / ncls[c], 3) for a in keys}} for c in CLASSES if ncls[c]},
    }


def tests(s: Study) -> list[dict]:
    res = {(a, b): s.test(a, b) for a, b, _, _ in TESTS}
    ps = sorted(((t["p"], k) for k, t in res.items() if t), key=lambda x: x[0])
    holm, run = {}, 0.0
    for i, (p, k) in enumerate(ps):                 # Holm's step-down adjustment, as in the paper's Table 2
        run = max(run, min(1.0, (len(ps) - i) * p))
        holm[k] = run
    out = []
    for a, b, _, what in TESTS:
        t = res[(a, b)]
        if t:
            out.append({"a": a, "b": b, "what": what, "n": t["n"], "d": num(t["d"], 3), "p": num(t["p"], 5),
                        "holm": num(holm[(a, b)], 5), "rowd": num(t["rowd"], 3), "rowp": num(t["rowp"], 5)})
    return out


def cell_json(x: dict | None) -> dict | None:
    if not x:
        return None
    return {"n": x["n"], "f1v": num(x["f1v"], 3), "f1": num(x["f1"], 3), "secs": num(x["secs"], 2),
            "tok": num(x["tok"], 0), "usd": num(x["usd"], 5)}


# ── main ────────────────────────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="print the numbers the page shows")
    a = ap.parse_args()

    s = Study(PAPER)
    fab = Study(LATER) if (LATER / KG).is_dir() else None
    studies = {m: s for m in OPEN + API}
    dirs = folders(PAPER)
    if fab is not None and fab.recs(FABLE, "A1"):
        studies[FABLE] = fab
        dirs.update(folders(LATER))
    models = list(studies)

    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    qids = [q["id"] for q in bench]
    keys = {qid: ("test", qid) for qid in qids}
    missing = [qid for qid in qids if keys[qid] not in s.cats]
    if missing:
        print(f"questions without records: {missing}", file=sys.stderr)
        return 1

    # the three SPARQL query examples retrieval chose (the same for every model and configuration that has them)
    examples = {}
    for m in models:
        for c in WITH_EXAMPLES:
            for k, r in studies[m].recs(m, c).items():
                if r.get("example_ids") is not None:
                    examples.setdefault(k[1], list(r["example_ids"]))

    questions = []
    for q in bench:
        ex = examples.get(q["id"])
        questions.append({
            "id": q["id"], "q": text(q["question"]), "cls": s.cats[keys[q["id"]]], "hops": q.get("hops"),
            "src": q.get("source_id"), "gold": text(q.get("gold_sparql")), "grows": q.get("gold_rows"),
            "gans": [text(v, 300) for v in (q.get("answers_preview") or [])],
            **({"ex": ex, "srcret": int(q.get("source_id") in ex)} if ex is not None else {}),
        })

    grid, cells, flows, sizes = {}, {}, {}, {}
    qby = {q["id"]: q for q in questions}
    pooled = {c: [] for c in AGENTS}
    unmatched = Counter()
    for m in models:
        st = studies[m]
        tr = traces(dirs[m])
        recs_out: dict = {}
        v, rv, oc = [], [], []
        eps_m = {c: [] for c in AGENTS}
        episodes_out = {c: {} for c in AGENTS}
        for qid in qids:
            for c in CFGS:
                r = st.recs(m, c).get(keys[qid])
                if r is None:
                    v.append(None)
                    rv.append(None)
                    oc.append("-")
                    continue
                trace = tr.get((c, qid)) if c in AGENTS else None
                if c in AGENTS and trace is None:
                    unmatched[(m, c)] += 1
                facts = episode_facts(r, trace) if trace is not None else None
                if facts and facts["n"] != int(r.get("steps") or 0):
                    unmatched[(m, c, "steps")] += 1
                rec = record(r, facts)
                recs_out.setdefault(qid, {})[c] = rec
                if trace is not None:
                    cls = s.cats[keys[qid]]
                    eps_m[c].append((cls, r, trace))
                    if m in OPEN:
                        pooled[c].append((cls, r, trace))
                    ep = {k: x for k, x in rec.items()
                          if k in ("v", "r", "o", "s", "ti", "to", "usd", "n", "ff", "ffl", "fin", "fr", "gp", "gpr",
                                   "lim", "acts")}
                    ep.update({"qt": qby[qid]["q"], "cls": cls, "grows": qby[qid]["grows"], "gans": qby[qid]["gans"],
                               "replies": [reply(x, i, len(trace)) for i, x in enumerate(trace)]})
                    episodes_out[c][qid] = ep
                v.append(rec["v"])
                rv.append(rec["r"])
                oc.append(str(rec["o"]))
        grid[m] = {"v": v, "r": rv, "o": "".join(oc)}
        cells[m] = {c: cell_json(st.cell(m, c)) for c in CFGS}
        for c in AGENTS:
            flows[f"{m}|{c}"] = flow(eps_m[c])
            sizes[f"episodes/{slug(m)}.{c}.json"] = dump(
                OUT / "episodes" / f"{slug(m)}.{c}.json",
                {"model": m, "name": NAMES[m], "config": c, "label": LABEL[c], "later": int(m == FABLE),
                 "src": dirs[m].relative_to(ROOT).as_posix() + "/", "stored_observation": STORED_OBS,
                 "episodes": episodes_out[c]})
        sizes[f"records/{slug(m)}.json"] = dump(
            OUT / "records" / f"{slug(m)}.json",
            {"model": m, "name": NAMES[m], "later": int(m == FABLE), "records": recs_out})
    for c in AGENTS:
        flows[f"open|{c}"] = flow(pooled[c])

    means = {c: s.mean_cell(c) for c in CFGS}
    cells["open"] = {c: ({"n": x["n"], "f1v": num(x["mean"], 3), "lo": num(x["lo"], 3), "hi": num(x["hi"], 3),
                          "f1": num(x["f1"], 3), "secs": num(x["secs"], 2), "tok": num(x["tok"], 0),
                          "models": x["models"]} if x else None) for c, x in means.items()}

    def src_path(m: str) -> str:
        return dirs[m].relative_to(ROOT).as_posix() + "/"

    index = {
        "version": 1,
        "configs": [{"id": c, "label": LABEL[c], "family": FAMILY[c]} for c in CFGS],
        "classes": CLASSES,
        "outcomes": OUTCOMES,
        "actions": [{"id": x, "what": WHAT[x]} for x in ACTIONS],
        "gates": GATES,
        "rescored": RESCORED,
        "models": [{"id": m, "name": NAMES[m], "slug": slug(m), "src": src_path(m),
                    "group": "open" if m in OPEN else ("later" if m == FABLE else "api")} for m in models],
        "open": OPEN,
        "questions": questions,
        "grid": grid,
        "cells": cells,
        "tests": tests(s),
        "flow": flows,
        "ramp": {"light": THEMES["light"]["ramp"], "dark": THEMES["dark"]["ramp"]},
        "clip": {"observation": OBS_CLIP, "stored_observation": STORED_OBS, "argument": ARG_CLIP, "reply": REPLY_CLIP},
    }
    sizes["index.json"] = dump(OUT / "index.json", index)

    # ── report ──
    if unmatched:
        print(f"records without a matching episode: {dict(unmatched)}", file=sys.stderr)
    total = sum(sizes.values())
    big = [k for k, b in sizes.items() if b > MAX_FILE]
    width = max(len(k) for k in sizes)
    for k in sorted(sizes):
        print(f"  {k:<{width}}  {sizes[k] / 1000:8.1f} kB")
    print(f"wrote {len(sizes)} files, {total / 1e6:.2f} MB, to {OUT.relative_to(ROOT).as_posix()}")
    if big or total > MAX_TOTAL:
        print(f"over the size budget: {big or ''} total {total / 1e6:.2f} MB", file=sys.stderr)
        return 1

    if a.check:
        check(index)
    return 0


def check(index: dict) -> None:
    """The numbers the page shows, next to matwerk_tables, to compare by eye."""
    cells = index["cells"]
    print("\nvalue F1 per model and configuration (index.cells; the page's column means):")
    for m in [x["id"] for x in index["models"]] + ["open"]:
        row = cells[m]
        print(f"  {NAMES.get(m, 'open mean'):<17}" + " ".join(f"{c}:{row[c]['f1v']:5.1f}" for c in CFGS))
    qids = [q["id"] for q in index["questions"]]
    cls = {q["id"]: q["cls"] for q in index["questions"]}
    print("\nopen-model mean per class from the grid (Figure 3 on the Accuracy page):")
    for g in CLASSES:
        vals = []
        for ci, c in enumerate(CFGS):
            per_q = [np.mean([index["grid"][m]["v"][qi * len(CFGS) + ci] for m in OPEN])
                     for qi, q in enumerate(qids) if cls[q] == g]
            vals.append(f"{c}:{np.mean(per_q):5.1f}")
        print(f"  {g:<12}" + " ".join(vals))
    for k in ("open|A1", "open|A2"):
        f = index["flow"][k]
        print(f"\n{k}: {f['n']} episodes, {f['replies']:.2f} replies, per episode "
              + ", ".join(f"{a} {f['mean'][a]:.2f}" for a in ACTIONS + [NONE])
              + f" (every reply, the one after the limit too); the model never calls RUN in "
                f"{100 * f['norun'] / f['n']:.0f}%, limit {100 * f['lim'] / f['n']:.0f}%, no FINAL accepted "
                f"{100 * f['ff'] / f['n']:.0f}% ({f['ff']}: {f['ffl']} take the query of the reply after the limit, "
                f"unrun, {f['ffn']} of these never ran; {f['ff'] - f['ffl']} the last query that returned rows or "
                f"the last run)")
    # the final query never ran (no reply of the episode ran it; action_tables.query_key, the reply after the limit
    # never counts): the ablation page's statistic, recounted from the records files
    never = Counter()
    for m in OPEN:
        recs = json.loads((OUT / "records" / f"{slug(m)}.json").read_text(encoding="utf-8"))["records"]
        for per_q in recs.values():
            for c in AGENTS:
                if c in per_q:
                    never[c, "n"] += 1
                    never[c, "never"] += "fr" not in per_q[c]
    print("\nfinal query never ran in the episode (open models): " + ", ".join(
        f"{c} {never[c, 'never']} of {never[c, 'n']} ({100 * never[c, 'never'] / never[c, 'n']:.0f}%)" for c in AGENTS))
    t = next(x for x in index["tests"] if (x["a"], x["b"]) == ("A2", "A1"))
    print(f"\nA2 vs A1: d {t['d']:+.1f}, p {t['p']:.3f}, Holm {t['holm']:.3f}")
    # example episodes for an embedded player: Qwen3.5 27B, correct, several different actions
    for c in AGENTS:
        ep = json.loads((OUT / "episodes" / f"qwen3.5_27b.{c}.json").read_text(encoding="utf-8"))["episodes"]
        good = sorted(((len({r["a"] for r in e["replies"]} - {NONE}), -len(e["replies"]), q) for q, e in ep.items()
                       if e["o"] == 0 and not e.get("ff") and len(e["replies"]) <= 9), reverse=True)[:5]
        print(f"Qwen3.5 27B {c}, correct, most distinct actions: "
              + "; ".join(f"{q} ({k} actions, {-n} replies: "
                          + " ".join(r["a"] for r in ep[q]["replies"]) + ")" for k, n, q in good))


if __name__ == "__main__":
    sys.exit(main())
