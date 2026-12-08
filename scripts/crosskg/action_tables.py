#!/usr/bin/env python3
"""
action_tables.py — what carries the agents' gain on the MatWerk KG: which actions A1 and A2 use, which
ones their answers depend on, what A2's aids add, and where the terms of the final queries come from.
From the records and episodes of

    <root>/matwerk/test/<model>/eval_raw.json, agent_traces.jsonl

    python scripts/crosskg/action_tables.py --root results/action_ablation   # the ablation
    python scripts/crosskg/action_tables.py --root results/crosskg_v2        # the paper's runs (1, 2, 9)

Tables
  1. usage: the model's own calls per episode of each action and the share of episodes that use it,
     per complexity class (A2's program runs of a final query the model never ran are not counted)
  2. value F1 of the episodes that use an action and of those that do not, per class: an
     association, not an effect (a question that is hard for a model also draws more actions)
  3. A2's aids taken apart: A1, A1 with A2's observations (same formatting and diagnostics as A2),
     A2's written method only, without the coach, without the checks, A2; paired contrasts
  4. the effect of removing actions (each alone, CLASS and PATHS together, all but RUN): each variant
     against the full agent of the same run
  5. the differences per complexity class        6. per model
  7. per question: the variant that costs most, and the questions that depend on each action
  8. provenance: where the model saw each IRI of its final query first (the retrieved context, the
     schema overview, the observation of an action, or nowhere)
  9. hand-written substitutes: what the RUN queries the model wrote explore (app.agent.run_probe_kinds:
     an answer draft, or a query that does the work of SEARCH, CLASS, PATHS or DESCRIBE), and how often
     a variant rebuilds a removed action with its own RUN

Statistics as in matwerk_tables.py: means on the per-question mean over the open models, on the
questions all included models have; paired sign-flip permutation tests over questions (10,000
resamples, two-sided); bootstrap 95% CI of a difference; Holm's correction within each family of tests
(table 3, table 4). A record with an error is left out; a model enters a comparison only if each cell
it needs holds at least 90% of the questions. Claude Opus 5.5 (API) is shown per model only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from matwerk_tables import (API, CLASSES, MIN_SHARE, NAME, OPEN, boot_ci, delta, f1,  # noqa: E402
                            ktok, pcell, perm_test, secs)

ROOT = Path(__file__).resolve().parents[2]
KG = "matwerk"
ACTIONS = ["SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN"]
AGENTS = {"a1": "A1 LLM-guided", "a2": "A2 skill-guided"}
VARIANTS = {"nosearch": "without SEARCH", "noclass": "without CLASS", "nopaths": "without PATHS",
            "nodescribe": "without DESCRIBE", "norun": "without RUN",
            "noclasspaths": "without CLASS and PATHS", "nostructure": "without CLASS, PATHS and DESCRIBE",
            "runonly": "RUN alone"}
REMOVED = {"nosearch": {"SEARCH"}, "noclass": {"CLASS"}, "nopaths": {"PATHS"}, "nodescribe": {"DESCRIBE"},
           "norun": {"RUN"}, "noclasspaths": {"CLASS", "PATHS"}, "nostructure": {"CLASS", "PATHS", "DESCRIBE"},
           "runonly": {"SEARCH", "CLASS", "PATHS", "DESCRIBE"}}
COMPONENTS = {"a1_obs": "A1 with A2's observations", "a2_method": "A2, written method and observations",
              "a2_nocoach": "A2 without the coach", "a2_nochecks": "A2 without the checks"}
LADDER = ["a1", "a1_obs", "a2_method", "a2_nocoach", "a2_nochecks", "a2"]
CONTRASTS = [("a1_obs", "a1", "A2's observations and diagnostics given to A1 (triple patterns, NOTE lines, "
                              "feedback on unreadable replies)"),
             ("a2_method", "a1_obs", "the written method (prompt), same observations"),
             ("a2_nochecks", "a2_method", "the next-step coach"),
             ("a2_nocoach", "a2_method", "the final-answer checks (they carry their own step instructions)"),
             ("a2", "a2_nochecks", "the checks, with the coach"),
             ("a2", "a2_nocoach", "the coach, with the checks"),
             ("a2", "a1_obs", "method, coach and checks, same observations"),
             ("a2", "a1", "A2 against A1: everything A2 adds")]
SOURCES = ["overview", "context", "both", "SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN", "unseen"]
SOURCE_LABEL = {"both": "overview and context"}
PROBES = ["search", "class", "paths", "describe", "schema", "unread"]
# the per-question matrix: the variants that remove one kind of exploration, CLASS and PATHS
# together, and RUN (RUN alone and without structure are in tables 4-6)
MATRIX = ["nosearch", "noclass", "nopaths", "nodescribe", "noclasspaths", "norun"]
SUBSTITUTE = {"SEARCH": "search", "CLASS": "class", "PATHS": "paths", "DESCRIBE": "describe"}
DEPENDS = 20.0                       # a question depends on an action if removing it costs this much
SNAPSHOT = "http://localhost:8890/sparql"


def label(c: str) -> str:
    if c in COMPONENTS:
        return COMPONENTS[c]
    a, _, v = c.partition("_")
    return AGENTS.get(a, a).split()[0] + (f" {VARIANTS.get(v, v)}" if v else "")


# ── records and episodes ────────────────────────────────────────────────────────────────────────
def _probe_kinds():
    """app.agent.run_probe_kinds with the prefixes the agents saw (kgq's and the snapshot's)."""
    sys.path.insert(0, str(ROOT))
    try:
        from app.agent import load_kgq, run_probe_kinds
    except Exception as e:                                  # noqa: BLE001
        print(f"(table 9 skipped: app.agent cannot be imported: {e})", file=sys.stderr)
        return None
    try:
        kgq = load_kgq()
        prefixes = {**kgq.WELL_KNOWN, **kgq.KG(SNAPSHOT).prefixes}
    except Exception:                                       # noqa: BLE001
        prefixes = {}
    return lambda q: run_probe_kinds(q, prefixes)


def load(root: Path):
    """cells[model][config][(set, question)] = record for A1, A2 and their variants, with the episode's
    trace (agent_traces.jsonl) as `_trace`: of the lines a model, configuration and question have (a
    re-run appends one), the last whose length matches the record's replies, else the last one."""
    cells = defaultdict(lambda: defaultdict(dict))
    cats = {}
    for p in sorted(root.glob(f"{KG}/*/*/eval_raw.json")):
        qset = p.parts[-3]
        lines = defaultdict(list)
        tp = p.with_name("agent_traces.jsonl")
        if tp.exists():
            for line in tp.read_text(encoding="utf-8").splitlines():
                try:
                    t = json.loads(line)
                except ValueError:
                    continue
                lines[(t.get("llm"), t.get("config"), t.get("question_id"))].append(t.get("trace") or [])
        traces = {}
        for r in json.loads(p.read_text(encoding="utf-8")):
            key = (r.get("llm"), r.get("config"), r.get("question_id"))
            if lines.get(key):
                fits = [t for t in lines[key] if len(t) == int(r.get("steps") or -1)]
                traces[key] = (fits or lines[key])[-1]
        for r in json.loads(p.read_text(encoding="utf-8")):
            c = str(r.get("config") or "")
            if r.get("error") or c.split("_")[0] not in AGENTS or r.get("gold_rows", 1) == 0:
                continue
            ee, ex = str(r.get("exec_error") or ""), float(r.get("exec_seconds") or 0)
            if ee.startswith("timeout: the query did not finish within the time limit (") and ex > 120:
                r = {**r, "exec_seconds": 120.0, "total_seconds": float(r.get("total_seconds") or 0) - ex + 120.0}
            tr = traces.get((r["llm"], c, r["question_id"]))
            if tr is not None:
                r = {**r, "_trace": tr}
            key = (qset, r["question_id"])
            cells[r["llm"].split("|", 1)[-1]][c][key] = r
            cats[key] = r.get("category") or qset
    return cells, cats


def own_calls(r: dict, action: str) -> int:
    """The model's own calls of an action (A2's program runs of an unrun FINAL taken out)."""
    n = int((r.get("tool_calls") or {}).get(action, 0) or 0)
    if action == "RUN":
        n -= (r.get("gates") or []).count("unrun")
    return max(0, n)


def written_runs(r: dict) -> list[str]:
    """The RUN queries the model wrote that ran: not refused (a removed RUN), not sent back by A2's
    grounding check, and not the reply after the last-action notice (taken as the answer unrun)."""
    return [s.get("query") or "" for s in r.get("_trace") or []
            if s.get("action") == "RUN" and (s.get("query") or "").strip() and "observation" in s
            and not s.get("gate") and not str(s.get("observation") or "").startswith("Not available in this task")]


_PREFIX_DECL = re.compile(r"(?i)\bPREFIX\s+[\w.-]*:\s*<[^>\s]*>")
_WS = re.compile(r"\s+")


def _without_comments(q: str) -> str:
    """The query without its # comments. A # inside an IRI (<...#label>) or a string literal stays: an IRI
    is a <...> without white space (otherwise the < is a comparison), a literal runs to its closing quote."""
    out, i, n = [], 0, len(q)
    while i < n:
        c = q[i]
        if c == "<":
            j = q.find(">", i + 1)
            if j != -1 and not _WS.search(q[i + 1:j]):
                out.append(q[i:j + 1])
                i = j + 1
                continue
        elif c in "\"'":
            delim = c * 3 if q.startswith(c * 3, i) else c
            j = i + len(delim)
            while j < n and not q.startswith(delim, j):
                if q[j] == "\\":
                    j += 1
                elif len(delim) == 1 and q[j] == "\n":   # an unclosed short literal ends with its line
                    break
                j += 1
            j = min(n, j + len(delim)) if q.startswith(delim, j) else j
            out.append(q[i:j])
            i = j
            continue
        elif c == "#":
            j = q.find("\n", i)
            i = n if j == -1 else j
            continue
        out.append(c)
        i += 1
    return "".join(out)


def query_key(q: str | None) -> str:
    """What makes two queries the same query when a page asks whether a query ran: the text without its
    # comments, its PREFIX declarations (on a line of their own or inline) and white-space differences.
    Every builder that compares a final query with the queries an episode ran uses this one definition."""
    q = _PREFIX_DECL.sub(" ", _without_comments(q or ""))
    return _WS.sub(" ", q).strip()


class Runs:
    def __init__(self, root: Path):
        self.cells, self.cats = load(root)
        self.nq = len(self.cats)
        # the open-model means cover the study's seven models; any other model (a test tag, another
        # quantisation) and the API model are shown per model only
        self.open = [m for m in OPEN if m in self.cells]
        self.other = sorted(m for m in self.cells if m not in OPEN and m not in API)
        self.models = self.open + self.other + [m for m in API if m in self.cells]
        self.configs = {c for m in self.cells for c in self.cells[m]}
        self.groups = defaultdict(list)
        for key, cat in self.cats.items():
            self.groups[cat].append(key)

    def recs(self, m: str, c: str) -> dict:
        return self.cells.get(m, {}).get(c, {})

    def complete(self, m: str, c: str) -> bool:
        return len(self.recs(m, c)) >= MIN_SHARE * self.nq

    def included(self, cfgs) -> list:
        return [m for m in self.open if all(self.complete(m, c) for c in cfgs)]

    def pq(self, models, c: str, field: str | Callable[[dict], float] = "f1_values", keys=None) -> dict:
        """{question: mean over the models}, on the questions every model has; `field` is a record
        field or a function of the record."""
        per = [self.recs(m, c) for m in models]
        if not per or not all(per):
            return {}
        common = set.intersection(*[set(p) for p in per])
        if keys is not None:
            common &= set(keys)
        get: Callable[[dict], float] = field if callable(field) else (lambda r: float(r.get(field) or 0))
        return {k: float(np.mean([get(p[k]) for p in per])) for k in sorted(common)}

    def mean(self, models, c: str, field: str | Callable[[dict], float] = "f1_values", keys=None) -> float | None:
        d = self.pq(models, c, field, keys)
        return float(np.mean(list(d.values()))) if d else None

    def episodes(self, c: str, keys=None, models=None) -> list:
        """The records of the included models for one configuration, on their common questions."""
        ms = models if models is not None else self.included([c])
        if not ms or not all(self.recs(m, c) for m in ms):
            return []
        common = set.intersection(*[set(self.recs(m, c)) for m in ms])
        if keys is not None:
            common &= set(keys)
        return [self.recs(m, c)[k] for m in ms for k in sorted(common)]

    def contrast(self, x: str, y: str, models=None) -> dict | None:
        """x against y on the models complete in both (or on `models`, the same set for a whole family):
        means, Δ with its bootstrap CI, p, row F1."""
        ms = models if models is not None else self.included([x, y])
        if not ms:
            return None
        vx, vy = self.pq(ms, x), self.pq(ms, y)
        t = perm_test(vx, vy)
        if t is None:
            return None
        n, mx, my, d, p = t
        keys = sorted(set(vx) & set(vy))
        lo, hi = boot_ci([vx[k] - vy[k] for k in keys])
        row = perm_test(self.pq(ms, x, "f1"), self.pq(ms, y, "f1"))
        return {"n": n, "models": ms, "x": mx, "y": my, "d": d, "p": p, "lo": lo, "hi": hi,
                "rowd": row[3] if row else None, "rowp": row[4] if row else None, "diff": {k: vx[k] - vy[k] for k in keys}}


def holm(tests: dict) -> None:
    """Holm's step-down adjustment over the tests of one family (in place, as t['holm'])."""
    ps = sorted((t["p"], k) for k, t in tests.items())
    run = 0.0
    for i, (p, k) in enumerate(ps):
        run = max(run, min(1.0, (len(ps) - i) * p))
        tests[k]["holm"] = run


def cost_cells(s: Runs, ms, c: str) -> str:
    sec, tok, rep = s.mean(ms, c, "total_seconds"), s.mean(ms, c, "total_tokens"), s.mean(ms, c, "steps")
    return f"{secs(sec)} | {ktok(tok)} | {'–' if rep is None else f'{rep:.1f}'}"


# ── 1-2: usage and association (full agents) ───────────────────────────────────────────────────
def table_usage(s: Runs) -> list[str]:
    out = ["## 1. Which actions the agents use",
           "",
           "The model's own calls per episode of each action, and in parentheses the share of episodes "
           "that use it at least once (A2's program runs of a final query the model never ran are not "
           "counted); replies per episode, the final one included. Open models, full agents.",
           "", "| agent | class (questions) | " + " | ".join(ACTIONS) + " | replies |",
           "|---|---|" + "---|" * (len(ACTIONS) + 1)]
    for a in AGENTS:
        if a not in s.configs:
            continue
        for g in CLASSES + ["all"]:
            keys = list(s.cats) if g == "all" else s.groups.get(g, [])
            eps = s.episodes(a, keys)
            if not eps:
                continue
            cells = [f"{np.mean([own_calls(r, x) for r in eps]):.1f} "
                     f"({100 * np.mean([own_calls(r, x) > 0 for r in eps]):.0f}%)" for x in ACTIONS]
            out.append(f"| {AGENTS[a]} | {g} ({len(keys)}) | " + " | ".join(cells)
                       + f" | {np.mean([float(r.get('steps') or 0) for r in eps]):.1f} |")
    return out


def table_association(s: Runs) -> list[str]:
    out = ["## 2. Value F1 of the episodes that use an action, and of those that do not",
           "",
           "Mean value F1 (%) of the full agents' episodes (open models) that call an action at least "
           "once / that do not, per class; '–' where one side has fewer than five episodes. An "
           "association, not an effect: a question that is hard for a model also draws more actions "
           "(the ablation measures the effect).",
           "", "| agent | action | " + " | ".join(f"{g} ({len(s.groups.get(g, []))})" for g in CLASSES) + " | all |",
           "|---|---|" + "---|" * (len(CLASSES) + 1)]
    for a in AGENTS:
        if a not in s.configs:
            continue
        for x in ACTIONS:
            vals = []
            for g in CLASSES + ["all"]:
                eps = s.episodes(a, list(s.cats) if g == "all" else s.groups.get(g, []))
                used = [float(r.get("f1_values") or 0) for r in eps if own_calls(r, x) > 0]
                not_used = [float(r.get("f1_values") or 0) for r in eps if own_calls(r, x) == 0]
                vals.append("–" if len(used) < 5 or len(not_used) < 5 else
                            f"{np.mean(used):.0f} / {np.mean(not_used):.0f}")
            out.append(f"| {AGENTS[a]} | {x} | " + " | ".join(vals) + " |")
    return out


# ── 3: A2's aids taken apart ───────────────────────────────────────────────────────────────────
def table_aids(s: Runs) -> list[str]:
    present = [c for c in LADDER if c in s.configs]
    if not any(c in COMPONENTS for c in present):
        return []
    out = ["## 3. What A2's aids add",
           "",
           "A1 with A2's observations sees what A2 sees (PATHS and DESCRIBE written as triple patterns to "
           "copy, NOTE lines under an empty or failed RUN, the feedback on a reply the parser cannot read), so "
           "it differs from A2 in the written method (the system prompt), the next-step coach (with the "
           "opening line that names the first step) and the final-answer checks, whose messages carry their "
           "own step instructions. Value F1 (%) on the per-question mean over the open models complete in all "
           "of these configurations; the contrasts use the same models and questions. Unreadable: replies "
           "per episode the parser could not read.",
           "", "| configuration | method | observations and diagnostics | coach | checks | value F1 | row F1 | seconds | tokens | replies | unreadable |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    aids = {"a1": ("free", "–", "–", "–"), "a1_obs": ("free", "yes", "–", "–"),
            "a2_method": ("skill", "yes", "–", "–"), "a2_nocoach": ("skill", "yes", "–", "yes"),
            "a2_nochecks": ("skill", "yes", "yes", "–"), "a2": ("skill", "yes", "yes", "yes")}
    ms = s.included(present)
    if not ms:
        return out + ["", "No open model is complete in all of these configurations yet."]
    for c in present:
        unread = s.mean(ms, c, "format_errors")
        out.append(f"| {label(c)} | " + " | ".join(aids[c]) + f" | {f1(s.mean(ms, c))} | {f1(s.mean(ms, c, 'f1'))} | "
                   + cost_cells(s, ms, c) + f" | {'–' if unread is None else f'{unread:.2f}'} |")
    tests = {(x, y): t for x, y, _ in CONTRASTS if x in present and y in present
             for t in [s.contrast(x, y, ms)] if t}
    if not tests:
        return out
    holm(tests)
    out += ["", f"Contrasts (Δ = first − second; paired tests on the {len(ms)} models above, Holm's correction "
            f"over these {len(tests)}):",
            "", "| contrast | what it isolates | models | questions | Δ value F1 | 95% CI | p | Holm p | Δ row F1 |",
            "|---|---|---|---|---|---|---|---|---|"]
    for x, y, what in CONTRASTS:
        t = tests.get((x, y))
        if t:
            out.append(f"| {label(x)} − {label(y)} | {what} | {len(t['models'])} | {t['n']} | **{delta(t['d'])}** | "
                       f"{delta(t['lo'])} to {delta(t['hi'])} | {pcell(t['p'])} | {pcell(t['holm'])} | {delta(t['rowd'])} |")
    return out


# ── 4-7: removing actions ───────────────────────────────────────────────────────────────────────
def variant_tests(s: Runs) -> dict:
    res = {(a, v): t for a in AGENTS for v in VARIANTS
           if a in s.configs and f"{a}_{v}" in s.configs
           for t in [s.contrast(f"{a}_{v}", a)] if t}
    if res:
        holm(res)
    return res


def table_effect(s: Runs, res: dict) -> list[str]:
    out = ["## 4. The effect of removing actions",
           "",
           "Value F1 (%) of each variant and of the full agent of the same run, on the per-question mean over "
           "the open models complete in both; Δ = variant − full agent with its bootstrap 95% CI; paired "
           f"tests, Holm's correction over the {len(res)} variant tests. Seconds, tokens and replies per "
           "question; refused: attempts per episode to use a removed action.",
           "", "| agent | variant | models | questions | value F1 | full | Δ | 95% CI | p | Holm p | Δ row F1 | seconds | tokens | replies | refused |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for a in AGENTS:
        for v in VARIANTS:
            t = res.get((a, v))
            if not t:
                continue
            c, ms = f"{a}_{v}", t["models"]
            ref = s.mean(ms, c, lambda r: float(sum((r.get("blocked_actions") or {}).values())))
            out.append(f"| {AGENTS[a]} | {VARIANTS[v]} | {len(ms)} | {t['n']} | {f1(t['x'])} | {f1(t['y'])} | "
                       f"**{delta(t['d'])}** | {delta(t['lo'])} to {delta(t['hi'])} | {pcell(t['p'])} | "
                       f"{pcell(t['holm'])} | {delta(t['rowd'])} | {cost_cells(s, ms, c)} | "
                       f"{'–' if ref is None else f'{ref:.2f}'} |")
    return out


def table_effect_by_class(s: Runs, res: dict) -> list[str]:
    out = ["## 5. The effect by complexity class",
           "",
           "Δ value F1 (variant − full agent) on the per-question mean over the open models, per complexity "
           "class (questions); first the full agent's own value F1 on the models of its first test (each test "
           "uses the models complete in both of its cells). With 4 one-hop questions, only large differences "
           "there mean anything.",
           "", "| agent | variant | " + " | ".join(f"{g} ({len(s.groups.get(g, []))})" for g in CLASSES) + " |",
           "|---|---|" + "---|" * len(CLASSES)]
    for a in AGENTS:
        tests = [(v, res[(a, v)]) for v in VARIANTS if (a, v) in res]
        if not tests:
            continue
        ms = tests[0][1]["models"]
        out.append(f"| {AGENTS[a]} | full agent (value F1) | " + " | ".join(
            f1(s.mean(ms, a, keys=s.groups.get(g, []))) for g in CLASSES) + " |")
        for v, t in tests:
            vals = []
            for g in CLASSES:
                ks = [k for k in t["diff"] if k in set(s.groups.get(g, []))]
                vals.append(delta(float(np.mean([t["diff"][k] for k in ks]))) if ks else "–")
            out.append(f"| {AGENTS[a]} | {VARIANTS[v]} | " + " | ".join(vals) + " |")
    return out


def table_effect_by_model(s: Runs, res: dict) -> list[str]:
    cfgs = [c for c in s.configs if c not in AGENTS]
    models = [m for m in s.models if any(c in s.cells.get(m, {}) for c in cfgs)]
    out = ["## 6. Per model",
           "",
           "Δ value F1 (configuration − full agent) of each model on the questions both cells have; the full "
           "agent's value F1 first ('–': a cell holds less than 90% of the questions).",
           "", "| agent | configuration | " + " | ".join(NAME.get(m, m) for m in models) + " |",
           "|---|---|" + "---|" * len(models)]

    def d(m, c, base):
        ra, rb = s.recs(m, c), s.recs(m, base)
        ks = sorted(set(ra) & set(rb))
        if not (s.complete(m, c) and s.complete(m, base) and ks):
            return "–"
        return delta(float(np.mean([float(ra[k].get("f1_values") or 0) - float(rb[k].get("f1_values") or 0) for k in ks])))
    for a in AGENTS:
        rows = [c for c in [f"{a}_{v}" for v in VARIANTS] + [c for c in COMPONENTS if c.startswith(a)] if c in s.configs]
        if not rows:
            continue
        out.append(f"| {AGENTS[a]} | full agent (value F1) | " + " | ".join(
            f1(float(np.mean([float(r.get("f1_values") or 0) for r in s.recs(m, a).values()]))) if s.complete(m, a) else "–"
            for m in models) + " |")
        for c in rows:
            out.append(f"| {AGENTS[a]} | {label(c)} | " + " | ".join(d(m, c, a) for m in models) + " |")
    return out


def table_questions(s: Runs, res: dict) -> list[str]:
    out = ["## 7. Which questions depend on which action",
           "",
           f"A question depends on an action when removing it costs at least {DEPENDS:.0f} points of value F1 on "
           "the open-model mean. Counts per class; then, per agent, every question with the full agent's value "
           "F1 and the difference each variant makes (variant − full agent, open-model mean on the models "
           "complete in the full agent and every variant shown).",
           "", "| agent | variant | " + " | ".join(f"{g} ({len(s.groups.get(g, []))})" for g in CLASSES) + " | all |",
           "|---|---|" + "---|" * (len(CLASSES) + 1)]
    for a in AGENTS:
        for v in VARIANTS:
            t = res.get((a, v))
            if not t:
                continue
            counts = [sum(1 for k in s.groups.get(g, []) if t["diff"].get(k, 0) <= -DEPENDS) for g in CLASSES]
            out.append(f"| {AGENTS[a]} | {VARIANTS[v]} | " + " | ".join(map(str, counts)) + f" | {sum(counts)} |")
    for a in AGENTS:
        vs = [v for v in MATRIX if (a, v) in res]
        ms = s.included([a] + [f"{a}_{v}" for v in vs]) if vs else []
        if not ms:
            continue
        full = s.pq(ms, a)
        var = {v: s.pq(ms, f"{a}_{v}") for v in vs}
        out += ["", f"{AGENTS[a]}, {len(ms)} models:", "",
                "| question | class | full | " + " | ".join(VARIANTS[v] for v in vs) + " |",
                "|---|---|---|" + "---|" * len(vs)]
        for g in CLASSES:
            for key in sorted(k for k in s.groups.get(g, []) if k in full):
                cells = [delta(var[v][key] - full[key]) if key in var[v] else "–" for v in vs]
                cells = [f"**{c}**" if key in var[v] and var[v][key] - full[key] <= -DEPENDS else c
                         for c, v in zip(cells, vs)]
                out.append(f"| {key[1]} | {g} | {f1(full[key])} | " + " | ".join(cells) + " |")
    return out


# ── 8: provenance ──────────────────────────────────────────────────────────────────────────────
def table_provenance(s: Runs) -> list[str]:
    head = "## 8. Where the terms of the final queries come from"
    cfgs = [c for c in [*LADDER, *[f"{a}_{v}" for a in AGENTS for v in VARIANTS]] if c in s.configs
            and any("provenance" in r for m in s.cells for r in s.recs(m, c).values())]
    if not cfgs:
        return [head, "", "No record holds a provenance (it is recorded since the action ablation)."]
    out = [head,
           "",
           "For each IRI of a final query, the first place the model saw it: the task (the schema overview, the "
           "retrieved context of ontology elements, SPARQL query examples and patterns, or both), else the "
           "observation of an action, else nowhere (from memory or invented). Share of all IRIs of the open "
           "models' final queries; then value F1 of the episodes whose final query names a term that only an "
           "action showed, and of the others.",
           "", "| configuration | IRIs | " + " | ".join(SOURCE_LABEL.get(x, x) for x in SOURCES)
           + " | F1 with an action's term | F1 without |",
           "|---|---|" + "---|" * (len(SOURCES) + 2)]

    def row(name, eps):
        tot = Counter()
        for r in eps:
            tot.update({k: v for k, v in (r.get("provenance") or {}).items() if k != "iris"})
        n = sum(int((r.get("provenance") or {}).get("iris", 0)) for r in eps)
        if not n:
            return None
        acted = [any((r.get("provenance") or {}).get(x) for x in ACTIONS) for r in eps]
        with_a = [float(r.get("f1_values") or 0) for r, a in zip(eps, acted) if a]
        without = [float(r.get("f1_values") or 0) for r, a in zip(eps, acted) if not a]
        fw = f"{np.mean(with_a):.0f} ({len(with_a)})" if with_a else "–"
        fo = f"{np.mean(without):.0f} ({len(without)})" if without else "–"
        return f"| {name} | {n} | " + " | ".join(f"{100 * tot.get(x, 0) / n:.0f}%" for x in SOURCES) + f" | {fw} | {fo} |"
    for c in cfgs:
        r = row(label(c), [e for e in s.episodes(c) if "provenance" in e])
        if r:
            out.append(r)
    for a in AGENTS:
        if a in cfgs:
            for g in CLASSES:
                r = row(f"{label(a)}, {g}", [e for e in s.episodes(a, s.groups.get(g, [])) if "provenance" in e])
                if r:
                    out.append(r)
    return out


# ── 9: hand-written substitutes ────────────────────────────────────────────────────────────────
def table_probes(s: Runs, kinds_of) -> list[str]:
    head = "## 9. What the model's own RUN queries explore"
    if kinds_of is None:
        return [head, "", "Skipped: app.agent cannot be imported here."]
    cfgs = [c for c in [*LADDER, *[f"{a}_{v}" for a in AGENTS for v in VARIANTS]] if c in s.configs
            and any("_trace" in r for m in s.cells for r in s.recs(m, c).values())]
    if not cfgs:
        return [head, "", "No episodes (agent_traces.jsonl) next to the records."]
    memo: dict[str, list[str]] = {}

    def probes(r):
        cnt = Counter()
        for q in written_runs(r):
            if q not in memo:
                memo[q] = kinds_of(q)
            ks = memo[q]
            cnt.update(ks or ["draft"])
        return cnt
    out = [head,
           "",
           "Every RUN the model wrote that ran, classified by what its query explores (app.agent.run_probe_kinds): "
           "an answer draft, or a query that does the work of SEARCH (a label test), CLASS (a variable predicate on "
           "a typed node), PATHS (variable predicates joining two anchored nodes), DESCRIBE (a variable predicate "
           "next to a fixed IRI) or a look at the schema; unread: rdflib cannot read it (the endpoint may still have "
           "run it). Per episode, open models. For a variant: the share of its episodes with at least one RUN that "
           "does the work of a removed action, the same share in the full agent on the same models and questions, "
           "and value F1 of the variant's episodes with and without such a RUN. An unreadable RUN counts as no "
           "rebuild, so the shares are lower bounds.",
           "", "| configuration | RUNs | drafts | " + " | ".join(PROBES)
           + " | rebuilds a removed action | full agent | F1 with / without |",
           "|---|---|---|" + "---|" * len(PROBES) + "---|---|---|"]
    for c in cfgs:
        a, _, v = c.partition("_")
        sub = {SUBSTITUTE[x] for x in REMOVED.get(v, set()) if x in SUBSTITUTE} if v in REMOVED else set()
        if v == "runonly":
            sub |= {"schema"}
        paired = bool(sub) and a in s.configs
        ms = s.included([a, c]) if paired else None
        if paired and not ms:
            continue
        keys = (set.intersection(*[set(s.recs(m, c)) & set(s.recs(m, a)) for m in ms]) if paired else None)
        eps = [e for e in s.episodes(c, keys, ms) if "_trace" in e]
        if not eps:
            continue
        cnts = [probes(r) for r in eps]
        runs = np.mean([len(written_runs(r)) for r in eps])
        cells = [f"{np.mean([x.get(k, 0) for x in cnts]):.2f}" for k in ["draft"] + PROBES]
        if sub:
            rebuilt = [bool(sub & set(x)) for x in cnts]
            base_eps = [e for e in s.episodes(a, keys, ms) if "_trace" in e] if paired else []
            base = [bool(sub & set(probes(r))) for r in base_eps]
            w = [float(r.get("f1_values") or 0) for r, b in zip(eps, rebuilt) if b]
            wo = [float(r.get("f1_values") or 0) for r, b in zip(eps, rebuilt) if not b]
            extra = (f"{100 * np.mean(rebuilt):.0f}% | {100 * np.mean(base):.0f}% | "
                     f"{(f'{np.mean(w):.0f}' if w else '–')} / {(f'{np.mean(wo):.0f}' if wo else '–')}" if base else
                     f"{100 * np.mean(rebuilt):.0f}% | – | –")
        else:
            extra = "– | – | –"
        out.append(f"| {label(c)} | {runs:.2f} | " + " | ".join(cells) + f" | {extra} |")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results" / "action_ablation")
    ap.add_argument("--out", type=Path, default=None, help="write the Markdown here instead of stdout")
    a = ap.parse_args()
    s = Runs(a.root)
    if not s.nq:
        print(f"no A1/A2 records under {a.root}/{KG}/*/*/eval_raw.json", file=sys.stderr)
        return 1
    res = variant_tests(s)
    lines = ["# What carries the agents' gain on the MatWerk KG", "",
             f"Records: {a.root}. Open models: {', '.join(NAME.get(m, m) for m in s.open)}"
             + (f"; shown per model only: {', '.join(NAME.get(m, m) for m in s.other + [m for m in API if m in s.cells])}"
                if s.other or any(m in s.cells for m in API) else "") + ". Configurations: "
             + ", ".join(label(c) for c in sorted(s.configs, key=lambda c: (c.split('_')[0], c != c.split('_')[0], c)))
             + ".", ""]
    parts = [table_usage(s), table_association(s), table_aids(s)]
    if res:
        parts += [table_effect(s, res), table_effect_by_class(s, res), table_effect_by_model(s, res),
                  table_questions(s, res)]
    else:
        variants = sorted(c for c in s.configs if c.partition("_")[2] in VARIANTS)
        counts = "; ".join(f"{NAME.get(m, m)} {c} {len(s.recs(m, c))}" for m in s.models for c in variants if s.recs(m, c))
        parts.append(["## 4-7. The effect of removing actions", "",
                      ("No variant cell holds 90% of the questions yet next to its full agent; questions so far: "
                       + counts + ".") if variants else "No variant records (run scripts/crosskg/run_action_ablation.sh)."])
    parts += [table_provenance(s), table_probes(s, _probe_kinds())]
    for part in parts:
        if part:
            lines += part + [""]
    text = "\n".join(lines)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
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
