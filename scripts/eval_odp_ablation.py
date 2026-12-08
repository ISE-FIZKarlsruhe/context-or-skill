#!/usr/bin/env python3
"""
eval_odp_ablation.py — Clean B2-vs-B2+ODP ablation for the SeMats paper.

Isolates the effect of injecting empirical Ontology Design Patterns (ODPs) into
the generation prompt, holding everything else fixed:

    b2      = +ontology terms +few-shot examples            (no ODP, no correction, no live-props)
    b2_odp  = b2 + ODP grounding block in the prompt        (use_odp=True only)

(Optionally also runs b0/b1 so the ablation table is self-contained on one roster.)

Runs the REAL RGVC pipeline in-process (same embedder, retriever, validator, and
SPARQL execution as the app), so the numbers are directly comparable to the other
evaluations. Works on EITHER benchmark:

    * simple-CQ benchmark : data/benchmark/matwerk-kg.json   (gold key: gold_sparql)  -- no LOO
    * hand-crafted examples: data/examples/examples.json (gold key: sparql)       -- LOO required
      (the example questions ARE the few-shot pool, so each question's own example
       is dropped from retrieval; --loo enables this.)

Self-sufficient under nohup: auto-loads API keys from .env (no `source .env`
needed) and forces native data paths + the local sentence-transformers embedder.

Usage (see scripts banner / run_odp_ablation.sh for the canonical invocations):
    python scripts/eval_odp_ablation.py --benchmark data/benchmark/matwerk-kg.json \
        --gold-key gold_sparql --out results/matwerk-kg/odp_ablation/benchmark
    python scripts/eval_odp_ablation.py --benchmark data/examples/examples.json \
        --gold-key sparql --loo --out results/matwerk-kg/odp_ablation/examples
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ── Make the script self-sufficient under nohup (no `source .env` required) ────
# Load API keys (+ non-path settings) from .env; skip Docker-style paths/provider.
_SKIP_ENV = {"INDEX_DIR", "EXAMPLES_PATH", "ONTOLOGY_TTL_PATH", "ONTOLOGY_TERMS_PATH",
             "OLLAMA_BASE_URL", "LLM_PROVIDER",
             "EMBED_PROVIDER"}   # the service's embedder: here LLM_PROVIDER=local selects it
# Evaluation default: no LIMIT instruction, and the answer rules shared with the agent
# configs (app/prompts.py ANSWER_RULES), because the repaired gold is complete and a prompted
# LIMIT 50 would cap recall. Export DEFAULT_LIMIT=50 to reproduce runs before KG v2.2.1.
os.environ.setdefault("DEFAULT_LIMIT", "0")
_envf = ROOT / ".env"
if _envf.exists():
    for _ln in _envf.read_text(encoding="utf-8").splitlines():
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1)
            if _k.strip() not in _SKIP_ENV:
                os.environ.setdefault(_k.strip(), _v.strip())

# Embedder = local sentence-transformers (matches the prebuilt FAISS index).
# FORCE native data paths so a Docker-style path in .env cannot break retrieval.
os.environ.setdefault("LLM_PROVIDER", "local")
# EVAL_INDEX_DIR / EVAL_EXAMPLES_PATH point a run at other retrieval artifacts, e.g. the
# pre-v2.2.1 index in data/index/archive_pre_v2.2.1 for the KG-drift experiment (with
# ODP_CATALOG_PATH=data/patterns/archive/odps_pre_v2.2.1.json, read by app/patterns.py).
os.environ["INDEX_DIR"] = os.getenv("EVAL_INDEX_DIR") or str(ROOT / "data" / "index")
os.environ["EXAMPLES_PATH"] = os.getenv("EVAL_EXAMPLES_PATH") or str(ROOT / "data" / "examples" / "examples.json")
os.environ["ONTOLOGY_TTL_PATH"] = str(ROOT / "data" / "ontology" / "ontology.ttl")
os.environ["ONTOLOGY_TERMS_PATH"] = str(ROOT / "data" / "ontology" / "ontology_terms.json")
os.environ.setdefault("SPARQL_ENDPOINT", "https://nfdi.fiz-karlsruhe.de/matwerk/sparql")

sys.path.insert(0, str(ROOT))
from app.config import get_settings            # noqa: E402
from app.rag import RAGPipeline                 # noqa: E402
import app.rag as rag_mod                       # noqa: E402
from app.sparql import execute_sparql, run_query  # noqa: E402
from app.validator import validate_sparql       # noqa: E402
import app.retriever as retriever_mod           # noqa: E402



# ── metrics (identical definitions to the other evaluation scripts) ───────────────
def _tokenize(text: str):
    return re.findall(r"[A-Za-z0-9_:/<>#?=&.%-]+|[{}()|.,;]", text.lower())


def _ngrams(tokens, n):
    return Counter(tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1))


def bleu_scores(hyp_s, ref_s):
    hyp, ref = _tokenize(hyp_s), _tokenize(ref_s)
    if not hyp or not ref:
        return {"bleu1": 0.0, "bleu2": 0.0, "bleu4": 0.0}
    out = {}
    for n, key in [(1, "bleu1"), (2, "bleu2"), (4, "bleu4")]:
        hn, rn = _ngrams(hyp, n), _ngrams(ref, n)
        if not hn:
            out[key] = 0.0
            continue
        clipped = sum(min(c, rn[g]) for g, c in hn.items())
        prec = clipped / max(sum(hn.values()), 1)
        bp = 1.0 if len(hyp) >= len(ref) else math.exp(1 - len(ref) / len(hyp))
        out[key] = round(bp * prec * 100, 2)
    return out


def _lcs(a, b):
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            cur[j] = prev[j - 1] + 1 if a[i - 1] == b[j - 1] else max(cur[j - 1], prev[j])
        prev = cur
    return prev[len(b)]


def rouge_scores(hyp_s, ref_s):
    hyp, ref = _tokenize(hyp_s), _tokenize(ref_s)
    if not hyp or not ref:
        return {"rouge1": 0.0, "rouge2": 0.0, "rougeL": 0.0}
    res = {}
    for n, key in [(1, "rouge1"), (2, "rouge2")]:
        hn, rn = _ngrams(hyp, n), _ngrams(ref, n)
        ov = sum(min(hn[g], rn[g]) for g in hn)
        p = ov / max(sum(hn.values()), 1)
        r = ov / max(sum(rn.values()), 1)
        res[key] = round((2 * p * r / (p + r)) * 100, 2) if (p + r) else 0.0
    lcs = _lcs(hyp, ref)
    p = lcs / max(len(hyp), 1)
    r = lcs / max(len(ref), 1)
    res["rougeL"] = round((2 * p * r / (p + r)) * 100, 2) if (p + r) else 0.0
    return res


def _toset(bindings):
    return {frozenset(str(v.get("value", "")) for v in b.values()) for b in bindings}


def answer_prf(pred, gold):
    ps, gs = _toset(pred), _toset(gold)
    if not ps or not gs:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0, "exact_match": False, "hits": False}
    tp = len(ps & gs)
    p = tp / len(ps)
    r = tp / len(gs)
    f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
    return {"precision": round(p * 100, 2), "recall": round(r * 100, 2),
            "f1": round(f1 * 100, 2), "exact_match": ps == gs, "hits": tp > 0}


def answer_containment(pred, gold):
    """DIAGNOSTIC only (the primary metric is answer_prf): a predicted row counts as matching a
    gold row when it contains all of that row's values, so extra projected columns (an entity IRI
    next to the asked-for name) are not penalised; missing columns still are."""
    ps, gs = _toset(pred), _toset(gold)
    if not ps or not gs:
        return {"precision_contain": 0.0, "recall_contain": 0.0, "f1_contain": 0.0}
    p = sum(1 for a in ps if any(g <= a for g in gs)) / len(ps)
    r = sum(1 for g in gs if any(g <= a for a in ps)) / len(gs)
    f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
    return {"precision_contain": round(p * 100, 2), "recall_contain": round(r * 100, 2),
            "f1_contain": round(f1 * 100, 2)}


def answer_values(pred, gold):
    """SECOND metric, QALD-style: the bound values of all rows as one set each, so the column
    layout does not matter (an entity's IRI next to its label, or the label alone, both find the
    label). Needed across graphs whose gold queries differ in what they project (SciQA's golds
    mostly return IRI-label pairs, the MatWerk golds mostly labels)."""
    pv = {str(v.get("value", "")) for b in pred for v in b.values()}
    gv = {str(v.get("value", "")) for b in gold for v in b.values()}
    pv.discard("")
    gv.discard("")
    if not pv or not gv:
        return {"precision_values": 0.0, "recall_values": 0.0, "f1_values": 0.0}
    tp = len(pv & gv)
    p, r = tp / len(pv), tp / len(gv)
    f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
    return {"precision_values": round(p * 100, 2), "recall_values": round(r * 100, 2),
            "f1_values": round(f1 * 100, 2)}


def hop_depth(sp: str) -> int:
    s = (sp or "").lower()
    if "ro_0000056" in s and "bfo_0000054" in s and "ro_0000052" in s:
        return 3
    if any(x in s for x in ["bfo_", "ro_", "iao_"]):
        return 2
    return 1


# ── configs ───────────────────────────────────────────────────────────────────
# Complete one-factor-at-a-time (OFAT) ablation grid: each config varies ONE
# signal while holding the others fixed, so the effect of terms / examples /
# templates — and how MANY of each — is isolated. `odp_retrieval` selects the
# pattern-selection mechanism: class-gated (legacy), semantic (question
# similarity, like examples), or hybrid (union). `top_k_odp` caps how many
# templates are injected (0 = all-of-class for class mode / default 3 for semantic).
_DEFAULT_CFG = dict(
    top_k_terms=0, top_k_examples=0, use_examples=False, use_live_props=False,
    use_odp=False, use_correction=False, odp_retrieval="class", top_k_odp=0,
)


def _cfg(**kw):
    d = dict(_DEFAULT_CFG)
    d.update(kw)
    return d


CONFIGS = {
    # ── cumulative ladder (continuity with prior results) ──────────────────────
    "b0":     _cfg(),                                                                 # zero-shot
    "b1":     _cfg(top_k_terms=10),                                                   # +terms (terms-only, k=10)
    "b2":     _cfg(top_k_terms=10, top_k_examples=3, use_examples=True),              # +examples
    "b2_odp": _cfg(top_k_terms=10, top_k_examples=3, use_examples=True, use_odp=True),# +patterns (class, all)

    # ── isolated single-signal (each alone on zero-shot) ───────────────────────
    "ex_only":      _cfg(top_k_examples=3, use_examples=True),                        # examples only
    "odp_only":     _cfg(use_odp=True),                                               # templates only (class, all)
    "odp_only_sem": _cfg(use_odp=True, odp_retrieval="semantic", top_k_odp=3),        # templates only (semantic, k=3)
    "odp_only_hyb": _cfg(use_odp=True, odp_retrieval="hybrid",   top_k_odp=3),        # templates only (hybrid, k=3)

    # ── how MANY examples (isolated) ───────────────────────────────────────────
    "ex_only_k1": _cfg(top_k_examples=1, use_examples=True),
    "ex_only_k2": _cfg(top_k_examples=2, use_examples=True),
    "ex_only_k5": _cfg(top_k_examples=5, use_examples=True),

    # ── how MANY terms (isolated; k=10 is b1) ──────────────────────────────────
    "terms_k5":  _cfg(top_k_terms=5),
    "terms_k20": _cfg(top_k_terms=20),

    # ── how MANY templates — semantic (isolated; k=3 is odp_only_sem) ──────────
    "odp_sem_k1": _cfg(use_odp=True, odp_retrieval="semantic", top_k_odp=1),
    "odp_sem_k5": _cfg(use_odp=True, odp_retrieval="semantic", top_k_odp=5),

    # ── how MANY templates — class, capped by coverage (all is odp_only) ───────
    "odp_cls_k1": _cfg(use_odp=True, odp_retrieval="class", top_k_odp=1),
    "odp_cls_k3": _cfg(use_odp=True, odp_retrieval="class", top_k_odp=3),

    # ── combining ALL signals, varying the template-retrieval mode ─────────────
    #   (b2_odp above is the class-mode 'all' variant of this)
    "full_sem": _cfg(top_k_terms=10, top_k_examples=3, use_examples=True, use_odp=True,
                     odp_retrieval="semantic", top_k_odp=3),
    "full_hyb": _cfg(top_k_terms=10, top_k_examples=3, use_examples=True, use_odp=True,
                     odp_retrieval="hybrid",   top_k_odp=3),

    # ── the cross-KG study (paper IDs; scripts/crosskg/run.sh) ──────────────────
    # Templates (S3, S5) are the KG maintainers' modelling patterns, retrieved by question
    # similarity (top 3); they exist for MatWerk only, so S3/S5 run there only.
    "s0": _cfg(),                                                                       # zero-shot
    "s1": _cfg(top_k_terms=10),                                                         # schema elements
    "s2": _cfg(top_k_examples=3, use_examples=True),                                    # demonstrations
    "s3": _cfg(use_odp=True, odp_retrieval="semantic", top_k_odp=3),                    # templates
    "s4": _cfg(top_k_terms=10, top_k_examples=3, use_examples=True),                    # S1 + S2
    "s5": _cfg(top_k_terms=10, top_k_examples=3, use_examples=True, use_odp=True,
               odp_retrieval="semantic", top_k_odp=3),                                  # S1 + S2 + S3
    # S2 and S5 with the question's source query withheld from the demonstrations: MatWerk's
    # questions are derived from the published queries that form its pool (benchmark field
    # source_id), and retrieval puts the source among the top 3 for 49 of 56 questions
    "s2x": _cfg(top_k_examples=3, use_examples=True, exclude_source=True),
    "s5x": _cfg(top_k_terms=10, top_k_examples=3, use_examples=True, use_odp=True,
                odp_retrieval="semantic", top_k_odp=3, exclude_source=True),
}

# Display order for the summary tables (only configs actually run are shown).
CONFIG_ORDER = [
    "b0", "b1", "b2", "b2_odp",
    "ex_only", "odp_only", "odp_only_sem", "odp_only_hyb",
    "ex_only_k1", "ex_only_k2", "ex_only_k5",
    "terms_k5", "terms_k20",
    "odp_sem_k1", "odp_sem_k5",
    "odp_cls_k1", "odp_cls_k3",
    "full_sem", "full_hyb",
    "s0", "s1", "s2", "s3", "s4", "s5", "s2x", "s5x",
]

# ── agentic configs: the sparql-kg-qa skill's method for ANY LLM (app/agent.py) ──
# The model works in steps against the live endpoint instead of answering in one shot.
# `tools`: "run" = execute-only (a naive agent with endpoint access, raw rows back);
# "all" = the skill's introspection toolset (overview, search, class profiles, paths,
# run with diagnostics). `context`: which RGVC context blocks are added to the task —
# the same retriever and formatting as above, at the full_hyb settings (10 terms,
# 3 examples, hybrid top-3 ODPs) — so ag_tools_* isolate each signal ON TOP of tools.
# `method`: how the skill's workflow reaches the model, with the same actions — "free"
# (ag_tools*: a condensed method, the model picks every action, kgq's output as it is),
# "skill" (an adaptation of SKILL.md as the prompt; the program names the next step and sends
# back, once each, the first RUN or FINAL before any term was grounded, a FINAL that was never
# RUN and a FINAL that returned nothing), "guided" (the program runs the workflow and asks one
# small question per step: JSON choices, then the query, then DONE, a corrected query, or one
# lookup; it DESCRIBEs the linked entity, or else the entity the question names, when no path
# reaches it or the first query returns nothing). "skill" and "guided" also show PATHS / DESCRIBE
# results as triple patterns and add
# endpoint-checked NOTE lines to a query that returned nothing or failed, and read replies that
# bend the protocol (native tool calls, actions without their colon, labelled or echoed actions,
# unfenced queries, copied notations). See app/agent.py. ag_tools_tol / ag_tools_full_tol are the
# free method with that tolerant parser alone, so the parser's share of a gain can be separated.
AGENT_CONFIGS = {
    "ag_run":         dict(tools="run", context=()),
    "ag_run_full":    dict(tools="run", context=("terms", "examples", "odps")),
    "ag_tools":       dict(tools="all", context=()),
    "ag_tools_terms": dict(tools="all", context=("terms",)),
    "ag_tools_ex":    dict(tools="all", context=("examples",)),
    "ag_tools_odp":   dict(tools="all", context=("odps",)),
    "ag_tools_full":  dict(tools="all", context=("terms", "examples", "odps")),
    "ag_tools_tol":   dict(tools="all", context=(), tolerant=True),
    "ag_tools_full_tol": dict(tools="all", context=("terms", "examples", "odps"), tolerant=True),
    "ag_skill":       dict(tools="all", context=(), method="skill"),
    "ag_skill_full":  dict(tools="all", context=("terms", "examples", "odps"), method="skill"),
    "ag_guided":      dict(tools="all", context=(), method="guided"),
    "ag_guided_full": dict(tools="all", context=("terms", "examples", "odps"), method="guided"),
    # the cross-KG study: the three agents, each with the retrieved context of the best single
    # pass (S5 on MatWerk; on ORKG/dblp the template block is empty, so it is S4's context).
    # A1 reads native tool calls and replies that bend the protocol, as A2 and A3 always did.
    "a1": dict(tools="all", context=("terms", "examples", "odps"), tolerant=True,
               retrieval=dict(odp_retrieval="semantic", top_k_odp=3)),                 # ReAct agent
    "a2": dict(tools="all", context=("terms", "examples", "odps"), method="skill",
               retrieval=dict(odp_retrieval="semantic", top_k_odp=3)),                 # skill-guided agent
    "a3": dict(tools="all", context=("terms", "examples", "odps"), method="guided",
               retrieval=dict(odp_retrieval="semantic", top_k_odp=3)),                 # fixed workflow
}
# The action ablation (scripts/crosskg/run_action_ablation.sh): A1 and A2 without one action each
# (leave one out); without CLASS and PATHS together (either can show the intermediate node a value
# sits on, so removing one alone can hide what they share); without CLASS, PATHS and DESCRIBE (all
# that show structure); and with RUN alone (no action that explores the graph). A removed action
# leaves the prompt's action list and is refused if the model writes it; the program never names it,
# and without RUN it runs no query either (app/agent.py, answer(drop=...)).
ACTION_VARIANTS = {
    "nosearch": ("SEARCH",), "noclass": ("CLASS",), "nopaths": ("PATHS",),
    "nodescribe": ("DESCRIBE",), "norun": ("RUN",),
    "noclasspaths": ("CLASS", "PATHS"),
    "nostructure": ("CLASS", "PATHS", "DESCRIBE"),
    "runonly": ("SEARCH", "CLASS", "PATHS", "DESCRIBE"),
}
for _agent in ("a1", "a2"):
    for _variant, _drop in ACTION_VARIANTS.items():
        AGENT_CONFIGS[f"{_agent}_{_variant}"] = dict(AGENT_CONFIGS[_agent], drop=_drop)
# A2's aids taken apart (app/agent.py AIDS), and A1 with A2's observations: a1_obs and A2 see the
# same observation formatting and diagnostics (copyable triple patterns, NOTE lines, the feedback on
# an unreadable reply), so they differ in the written method, the next-step coach and the
# final-answer checks; a2_method keeps the written method and those observations; a2_nocoach and
# a2_nochecks leave out one of the two program aids.
AGENT_CONFIGS["a1_obs"] = dict(AGENT_CONFIGS["a1"], aids={"triples": True, "notes": True, "protocol": True})
AGENT_CONFIGS["a2_method"] = dict(AGENT_CONFIGS["a2"], aids={"coach": False, "checks": False})
AGENT_CONFIGS["a2_nocoach"] = dict(AGENT_CONFIGS["a2"], aids={"coach": False})
AGENT_CONFIGS["a2_nochecks"] = dict(AGENT_CONFIGS["a2"], aids={"checks": False})
CONFIG_ORDER += list(AGENT_CONFIGS)

DEFAULT_LLMS = [
    "openai|gpt-4o",
    "openai|gpt-4o-mini",
    "openai|gpt-3.5-turbo",
    "gemini|gemini-2.5-flash",
    "anthropic|claude-sonnet-4-6",
]

# Approximate cloud pricing, USD per 1M tokens: (input, output[, cache read, cache write]).
# Local models = 0. Override or add with LLM_PRICES='{"provider|model": [in, out, cache_read, cache_write]}'.
# Claude Opus 5.5 from the Anthropic price list (Nov 2026); GPT-6 Sol from third-party price
# listings (Nov 2026, $2/$10, cached input $0.20) — check OpenAI's own page before reporting.
PRICING = {
    "openai|gpt-4o":               (2.50, 10.00),
    "openai|gpt-4o-mini":          (0.15,  0.60),
    "openai|gpt-3.5-turbo":        (0.50,  1.50),
    "openai|gpt-6-sol":            (2.00, 10.00, 0.20, 2.00),
    "openai|gpt-6.1-sol":          (2.00, 10.00, 0.10, 2.00),
    "gemini|gemini-2.0-flash":     (0.10,  0.40),
    "gemini|gemini-2.5-flash":     (0.30,  2.50),
    "anthropic|claude-sonnet-4-6": (3.00, 15.00),
    "anthropic|claude-haiku-4-5":  (1.00,  5.00),
    "anthropic|claude-opus-5-5":   (4.00, 20.00, 0.20, 5.00),
    "anthropic|claude-fable-5-2":  (8.00, 40.00, 0.20, 10.00),
}
try:
    PRICING.update({k: tuple(v) for k, v in json.loads(os.getenv("LLM_PRICES", "{}")).items()})
except ValueError:
    print("LLM_PRICES is not valid JSON: ignored", file=sys.stderr)


def cost_usd(llm: str, in_tok: int, out_tok: int, cache_read: int = 0, cache_write: int = 0) -> float:
    """in_tok includes the cached input tokens; they are priced at the cache rates when known."""
    p = PRICING.get(llm, (0.0, 0.0))
    pin, pout = p[0], p[1]
    cr = p[2] if len(p) > 2 else pin
    cw = p[3] if len(p) > 3 else pin
    plain = max(0, in_tok - cache_read - cache_write)
    return round((plain * pin + cache_read * cr + cache_write * cw + out_tok * pout) / 1e6, 6)


# ── leave-one-out monkey-patch (only active when --loo) ───────────────────────
CURRENT_EXCLUDE: set[str] = set()
_orig_search = retriever_mod.Retriever.search_examples


def _loo_search(self, text, k=3, exclude_ids=None):
    ex = set(CURRENT_EXCLUDE) | set(exclude_ids or [])
    docs = _orig_search(self, text, k=k + len(ex) + 1)
    return [d for d in docs if d.get("id") not in ex][:k]


def load_benchmark(path: Path, gold_key: str):
    data = json.loads(path.read_text(encoding="utf-8"))
    bench = []
    for e in data:
        gold = e.get(gold_key, "") or ""
        cat = e.get("category") or ((e.get("metadata") or {}).get("tags") or ["general"])[0]
        hop = e.get("hop_depth") or hop_depth(gold)
        bench.append({"id": e["id"], "question": e["question"], "gold": gold,
                      "category": cat, "hop": hop, "source_id": e.get("source_id")})
    return bench


def agg(recs):
    n = len(recs) or 1
    g = lambda k: round(sum(float(r.get(k, 0)) for r in recs) / n, 2)
    return {
        "n": len(recs),
        "vpr": round(sum(1 for r in recs if r.get("valid")) / n * 100, 1),
        "esr": round(sum(1 for r in recs if r.get("executed")) / n * 100, 1),
        "bleu1": g("bleu1"), "rougeL": g("rougeL"),
        "precision": g("precision"), "recall": g("recall"), "f1": g("f1"),
        "f1_contain": g("f1_contain"), "f1_values": g("f1_values"),
        "avg_gen_s": g("gen_seconds"), "avg_total_s": g("total_seconds"),
        "avg_in_tok": g("input_tokens"), "avg_out_tok": g("output_tokens"),
        "avg_total_tok": g("total_tokens"),
        "avg_cost_usd": round(sum(float(r.get("cost_usd", 0)) for r in recs) / n, 6),
        "total_cost_usd": round(sum(float(r.get("cost_usd", 0)) for r in recs), 4),
    }


def main():
    ap = argparse.ArgumentParser(description="B2-vs-B2+ODP ablation (real RGVC pipeline).")
    ap.add_argument("--benchmark", default="data/benchmark/matwerk-kg.json")
    ap.add_argument("--gold-key", default="gold_sparql")
    ap.add_argument("--loo", action="store_true",
                    help="leave-one-out: drop each question's own example from few-shot retrieval (example-set only)")
    ap.add_argument("--out", default="results/matwerk-kg/v2.2.1/odp_ablation/benchmark")
    ap.add_argument("--llms", default=" ".join(DEFAULT_LLMS),
                    help="space-separated provider|model list")
    ap.add_argument("--configs", default="b2 b2_odp",
                    help="space-separated subset of CONFIGS keys. Full OFAT grid: "
                         "b0 b1 b2 b2_odp ex_only odp_only odp_only_sem odp_only_hyb "
                         "ex_only_k1 ex_only_k2 ex_only_k5 terms_k5 terms_k20 "
                         "odp_sem_k1 odp_sem_k5 odp_cls_k1 odp_cls_k3 full_sem full_hyb")
    ap.add_argument("--lenient-skips", action="store_true",
                    help="agentic configs: accept a class profile / path search in which kgq skipped "
                         "a section after its own timeout in all three attempts, instead of discarding "
                         "the episode (the published runs did not); use it for a whole fresh run only")
    ap.add_argument("--max-steps", type=int, default=10,
                    help="agentic configs (ag_*): maximum tool actions per question")
    ap.add_argument("--limit-q", type=int, default=0, help="smoke: first N questions")
    ap.add_argument("--ids", default="", help="smoke: only these question ids (comma-separated)")
    ap.add_argument("--resume", action="store_true", help="keep successful records; retry errored")
    ap.add_argument("--rerun", default="",
                    help="with --resume: also run these stored records again (comma-separated), e.g. "
                         "ones a later parser change would have read differently: config:question_id "
                         "runs that pair again for every model of --llms, provider|model:config:question_id "
                         "one model's episode; the records of other models are kept")
    args = ap.parse_args()
    if args.rerun and not args.resume:
        sys.exit("--rerun needs --resume")

    bench_path = (ROOT / args.benchmark) if not Path(args.benchmark).is_absolute() else Path(args.benchmark)
    out = (ROOT / args.out) if not Path(args.out).is_absolute() else Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    raw_path = out / "eval_raw.json"
    log_path = out / "progress.log"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        print(line, flush=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    llms = args.llms.split()
    config_order = [c for c in args.configs.split() if c in CONFIGS or c in AGENT_CONFIGS]
    unknown = [c for c in args.configs.split() if c not in CONFIGS and c not in AGENT_CONFIGS]
    if unknown:
        sys.exit(f"unknown config(s): {' '.join(unknown)}")
    if args.loo or any((CONFIGS.get(c) or {}).get("exclude_source") for c in config_order):
        retriever_mod.Retriever.search_examples = _loo_search
    bench = load_benchmark(bench_path, args.gold_key)
    if args.ids:
        keep = {i.strip() for i in args.ids.split(",") if i.strip()}
        bench = [q for q in bench if q["id"] in keep]
    if args.limit_q:
        bench = bench[:args.limit_q]

    settings = get_settings()
    endpoint = settings.sparql_endpoint
    log(f"ODP ablation | bench={bench_path.name} ({len(bench)} Qs) | gold-key={args.gold_key} "
        f"| LOO={args.loo} | embedder={settings.llm_provider} | endpoint={endpoint}")
    log(f"LLMs={llms} | configs={config_order} | out={out}")

    # resume: keep only successful records that were scored against the CURRENT gold
    records, done = [], set()
    if args.resume and raw_path.exists():
        prev = json.loads(raw_path.read_text(encoding="utf-8"))
        gold_now = {q["id"]: q["gold"] for q in bench}
        bench_ids = {q["id"] for q in bench}
        # an errored record is dropped (and run again) only by an invocation that runs its
        # configuration, model and question; any other is kept as it is, so the folder still
        # shows it as an error to retry instead of silently losing it
        mine = lambda r: r["config"] in config_order and r["llm"] in llms and r["question_id"] in bench_ids
        # an agent episode kept by the slow-call rule of 2026-11-23 (it has slow_queries but no
        # slow_retry_seconds): its seconds include the retries and the rule was looser, so this
        # invocation runs it again like an error (greedy decoding repeats the same calls)
        stale_slow = lambda r: bool(r.get("slow_queries")) and "slow_retry_seconds" not in r
        records = [r for r in prev
                   if not (mine(r) and (r.get("error") or stale_slow(r)))
                   and gold_now.get(r["question_id"], r.get("gold_sparql")) == r.get("gold_sparql")]
        n_stale = sum(1 for r in prev if mine(r) and not r.get("error") and stale_slow(r))
        if n_stale:
            log(f"resume: {n_stale} agent episode(s) kept by the slow-call rule of 2026-11-23 will rerun")
        # (llm or None for every model of --llms, config, question_id); Ollama tags hold colons
        rerun, bad = set(), []
        for x in (x.strip() for x in args.rerun.split(",")):
            if not x:
                continue
            parts = x.rsplit(":", 2) if "|" in x else [None, *x.split(":", 1)]
            if len(parts) != 3 or not (parts[1] and parts[2]):
                sys.exit(f"--rerun entry not understood: {x} "
                         f"(config:question_id or provider|model:config:question_id)")
            m, c, qid = parts
            if c not in config_order or qid not in bench_ids or (m is not None and m not in llms):
                bad.append(x)
            rerun.add((m, c, qid))
        if bad:                               # a dropped record must be run again by this invocation
            sys.exit("--rerun names episodes this invocation would not run again (check --llms, "
                     "--configs, --ids, --limit-q): " + ", ".join(bad))
        if rerun:
            again = [r for r in records if r["llm"] in llms and (
                (None, r["config"], r["question_id"]) in rerun or (r["llm"], r["config"], r["question_id"]) in rerun)]
            records = [r for r in records if not any(r is a for a in again)]
            log(f"resume: --rerun runs {len(again)} stored records again: {dict(Counter(r['llm'] for r in again))}")
        done = {(r["llm"], r["config"], r["question_id"]) for r in records}
        log(f"resume: {len(records)} kept ({sum(1 for r in records if r.get('error'))} errored ones of other "
            f"configurations, models or questions among them), {len(prev) - len(records)} errored, scored on "
            f"another gold or named by --rerun will rerun")
        # one transport policy per folder: the agent configs of a model are compared with each other
        # (an errored episode records no policy: it is run again by its own phase)
        mixed = sorted({r["config"] for r in records if r["config"] in AGENT_CONFIGS and not r.get("error")
                        and bool(r.get("lenient_skips")) != args.lenient_skips})
        if mixed:
            sys.exit(f"--resume would mix transport policies in {out}: {', '.join(mixed)} were run "
                     f"{'without' if args.lenient_skips else 'with'} --lenient-skips. Run the same way, "
                     f"or write to a fresh --out.")

    pipe = RAGPipeline()
    from app.agent import KGAgent, kg_unknown_iris, load_kgq
    agent = None
    if any(c in AGENT_CONFIGS for c in config_order):
        agent = KGAgent(endpoint=endpoint, pipeline=pipe,    # shares the retriever/embedder
                        lenient_skips=args.lenient_skips)
        agent.overview()                                     # build the schema cache once
    kgq_mod = agent.kgq if agent else load_kgq()           # graph-grounded IRI check, every config
    answer_rules = "shared" if settings.default_limit <= 0 else f"limit{settings.default_limit}"
    trace_path = out / "agent_traces.jsonl"
    gold_cache: dict[str, list] = {}
    total = len(llms) * len(config_order) * len(bench)
    log(f"start: {len(llms)} LLMs x {len(config_order)} configs x {len(bench)} Qs = {total} calls")

    i = 0
    for llm in llms:
        provider, model = llm.split("|", 1)
        for cfg in config_order:
            c = CONFIGS.get(cfg) or AGENT_CONFIGS[cfg]
            for q in bench:
                i += 1
                if (llm, cfg, q["id"]) in done:
                    continue
                CURRENT_EXCLUDE.clear()
                rag_mod.PROMPT_CONTEXT.clear()            # for PROMPT_LOG (the paper's prompt examples)
                rag_mod.PROMPT_CONTEXT.update({"llm": llm, "config": cfg, "question_id": q["id"],
                                               "kg": os.getenv("KG_ID", ""), "question": q["question"]})
                if args.loo:
                    CURRENT_EXCLUDE.add(q["id"])
                if c.get("exclude_source"):
                    if not q.get("source_id"):
                        sys.exit(f"{cfg} withholds the question's source query, but {q['id']} has no "
                                 f"source_id in {bench_path.name}")
                    CURRENT_EXCLUDE.add(q["source_id"])
                sp, valid, hall, err, corr = "", False, False, None, 0
                extra: dict = {}
                pipe.generator.last_usage = {}
                t_gen0 = time.time()
                try:
                    if cfg in AGENT_CONFIGS:
                        resp = agent.answer(
                            question=q["question"], provider=provider, model=model,
                            tools=c["tools"], context=c["context"], max_steps=args.max_steps,
                            exclude_example_ids=[q["id"]] if args.loo else None,
                            method=c.get("method", "free"), tolerant=c.get("tolerant"),
                            drop=c.get("drop", ()), aids=c.get("aids"), **c.get("retrieval", {}),
                        )
                        usage = resp["usage"]
                        corr = resp["steps"]
                        extra = {k: resp[k] for k in ("steps", "tool_calls", "format_errors",
                                                      "forced_final", "prefixes_injected", "method",
                                                      "tolerant", "gate_pushbacks", "gates", "fallbacks",
                                                      "checks", "free_refusals", "final_override",
                                                      "partial_observations", "slow_queries",
                                                      "slow_retry_seconds", "dropped_actions",
                                                      "blocked_actions", "aids", "provenance")
                                 if k in resp}
                        if args.lenient_skips:
                            extra["lenient_skips"] = True
                        if "examples" in c["context"]:    # the demonstrations its context held
                            extra["example_ids"] = [e.get("id") for e in pipe.retriever.search_examples(
                                q["question"], k=3, exclude_ids=[q["id"]] if args.loo else None)]
                        with open(trace_path, "a", encoding="utf-8") as tf:
                            tf.write(json.dumps({"llm": llm, "config": cfg, "question_id": q["id"],
                                                 "trace": resp["trace"]}, ensure_ascii=False) + "\n")
                    else:
                        resp = pipe.answer(
                            question=q["question"], execute=False,
                            top_k_terms=c["top_k_terms"], top_k_examples=c["top_k_examples"],
                            provider=provider, model=model,
                            use_examples=c["use_examples"], use_live_props=c["use_live_props"],
                            use_odp=c["use_odp"], use_correction=c["use_correction"],
                            odp_retrieval=c.get("odp_retrieval", "class"),
                            top_k_odp=c.get("top_k_odp", 0),
                        )
                        usage = dict(getattr(pipe.generator, "last_usage", {}) or {})
                        corr = len(resp.get("correction_log") or [])
                        # the pipeline's own allow-list check, kept as a diagnostic
                        extra = {"in_context": bool(resp.get("validation", {}).get("ok")),
                                 "context_unknown_iris": len(resp.get("validation", {}).get("unknown_iris") or [])}
                        if c["use_examples"]:
                            extra["example_ids"] = [e.get("id") for e in resp.get("retrieved_examples") or []]
                    sp = resp.get("sparql", "") or ""
                except Exception as e:
                    err = str(e)[:300]
                    usage = {}
                # a slow tool call counts one try: its retries and their waits are the evaluation's
                gen_s = round(time.time() - t_gen0 - float(extra.get("slow_retry_seconds") or 0), 3)
                in_tok = int(usage.get("input_tokens", 0) or 0)
                out_tok = int(usage.get("output_tokens", 0) or 0)
                cache_r = int(usage.get("cache_read_tokens", 0) or 0)
                cache_w = int(usage.get("cache_write_tokens", 0) or 0)
                usage_extra = {k: int(usage.get(k, 0) or 0) for k in (
                    "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "refusals",
                    "unreadable_replies", "native_tool_calls") if usage.get(k)}

                # One definition for every config: valid = read-only SPARQL that the endpoint
                # executes without error; hallucinated = uses an IRI that occurs nowhere in the graph.
                pred_b, gold_b, exec_error = [], [], ""
                t_exec0 = time.time()
                if not err and sp:
                    got, kind, msg = run_query(endpoint, sp)
                    if kind == "transport":
                        err = f"prediction execution failed on transport: {msg}"[:300]
                    elif kind == "query":
                        exec_error = msg
                    pred_b = got or []
                    valid = validate_sparql(sp)["ok"] and kind is None
                    hall = bool(kg_unknown_iris(kgq_mod, endpoint, sp))
                if q["gold"] and not err:
                    if q["id"] in gold_cache:
                        gold_b = gold_cache[q["id"]]
                    else:
                        got, kind, msg = run_query(endpoint, q["gold"])
                        if kind:                  # never cache, never score against a failed gold
                            err = f"gold execution failed ({kind}): {msg}"[:300]
                        else:
                            gold_b = gold_cache[q["id"]] = got
                exec_s = round(time.time() - t_exec0, 3)

                executed = len(pred_b) > 0
                text_m = ({**bleu_scores(sp, q["gold"]), **rouge_scores(sp, q["gold"])}
                          if sp and q["gold"] else
                          {"bleu1": 0.0, "bleu2": 0.0, "bleu4": 0.0, "rouge1": 0.0, "rouge2": 0.0, "rougeL": 0.0})
                prf = {**answer_prf(pred_b, gold_b), **answer_containment(pred_b, gold_b),
                       **answer_values(pred_b, gold_b)}
                rec = {"question_id": q["id"], "question": q["question"], "llm": llm, "config": cfg,
                       "category": q["category"], "hop_depth": q["hop"], "gold_sparql": q["gold"],
                       "sparql": sp, "valid": valid, "executed": executed, "hallucinated": hall,
                       "correction_rounds": corr,
                       "gen_seconds": gen_s, "exec_seconds": exec_s,
                       "total_seconds": round(gen_s + exec_s, 3),
                       "input_tokens": in_tok, "output_tokens": out_tok,
                       "total_tokens": in_tok + out_tok,
                       "cost_usd": cost_usd(llm, in_tok, out_tok, cache_r, cache_w), **usage_extra,
                       "gold_rows": len(gold_b), "exec_error": exec_error,
                       "answer_rules": answer_rules, "endpoint": endpoint,
                       **({"source_id": q["source_id"]} if q.get("source_id") else {}),
                       **text_m, **prf, **extra}
                if err:
                    rec["error"] = err
                records.append(rec)
                log(f"[{i}/{total}] {cfg:7} {llm:30} {q['id'][:24]:24} "
                    f"v={int(valid)} x={int(executed)} f1={prf['f1']:.0f} "
                    f"{gen_s:5.1f}s {in_tok}+{out_tok}tok ${cost_usd(llm, in_tok, out_tok, cache_r, cache_w):.4f}"
                    + (" ERR" if err else ""))
                if len(records) % 10 == 0:
                    raw_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    raw_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── summaries (over everything in eval_raw.json) ──────────────────────────
    cfgs_present = [c for c in CONFIG_ORDER if any(r["config"] == c for r in records)]
    llms_present = sorted({r["llm"] for r in records})

    with open(out / "eval_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["config", "n", "vpr", "esr", "bleu1", "rougeL", "precision", "recall", "f1",
                    "avg_gen_s", "avg_total_s", "avg_in_tok", "avg_out_tok", "avg_total_tok",
                    "avg_cost_usd", "total_cost_usd"])
        for cfg in cfgs_present:
            a = agg([r for r in records if r["config"] == cfg])
            w.writerow([cfg, a["n"], a["vpr"], a["esr"], a["bleu1"], a["rougeL"], a["precision"],
                        a["recall"], a["f1"], a["avg_gen_s"], a["avg_total_s"], a["avg_in_tok"],
                        a["avg_out_tok"], a["avg_total_tok"], a["avg_cost_usd"], a["total_cost_usd"]])

    with open(out / "eval_per_llm.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["llm", "config", "n", "vpr", "esr", "bleu1", "rougeL", "precision", "recall", "f1",
                    "avg_gen_s", "avg_total_s", "avg_in_tok", "avg_out_tok", "avg_total_tok",
                    "avg_cost_usd", "total_cost_usd"])
        for llm in llms_present:
            for cfg in cfgs_present:
                recs = [r for r in records if r["llm"] == llm and r["config"] == cfg]
                if not recs:
                    continue
                a = agg(recs)
                w.writerow([llm, cfg, a["n"], a["vpr"], a["esr"], a["bleu1"], a["rougeL"], a["precision"],
                            a["recall"], a["f1"], a["avg_gen_s"], a["avg_total_s"], a["avg_in_tok"],
                            a["avg_out_tok"], a["avg_total_tok"], a["avg_cost_usd"], a["total_cost_usd"]])

    log(f"DONE: {len(records)} records -> {raw_path}")
    print("\n==== ODP ABLATION SUMMARY (macro over all records) ====")
    for cfg in cfgs_present:
        a = agg([r for r in records if r["config"] == cfg])
        print(f"  {cfg:7}: n={a['n']:3} VPR={a['vpr']:5.1f} ESR={a['esr']:5.1f} F1={a['f1']:5.1f} "
              f"| avg {a['avg_gen_s']:.1f}s, {a['avg_total_tok']:.0f} tok, ${a['avg_cost_usd']:.4f}/q")
    if "b2" in cfgs_present and "b2_odp" in cfgs_present:
        b2 = agg([r for r in records if r["config"] == "b2"])
        bo = agg([r for r in records if r["config"] == "b2_odp"])
        print("\n  ODP effect (b2_odp - b2):  "
              f"VPR {bo['vpr'] - b2['vpr']:+.1f}  ESR {bo['esr'] - b2['esr']:+.1f}  F1 {bo['f1'] - b2['f1']:+.1f}")


if __name__ == "__main__":
    main()
