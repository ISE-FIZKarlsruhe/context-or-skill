#!/usr/bin/env python3
"""
build_site_method.py — the interactive parts of the Method page (docs/method.md), built from the code
and the records:

    python scripts/build_site_method.py            # writes the files below
    python scripts/build_site_method.py --check    # also prints the numbers the page quotes

    docs/assets/data/method/prompts.json       the logged prompts of the two example questions, per
                                               model and configuration, cut into their parts
    docs/assets/data/method/actions.json       how often A1 and A2 use each action, per model
    docs/assets/data/method/params.json        the parameters of the study, each with the file that sets it
    docs/assets/fig/method_actions.html        figure: endpoint actions per episode, per model
    docs/assets/fig/method_action_cards.html   one card per action: syntax, what the program runs and
                                               returns, a recorded observation, use per model
    docs/assets/fig/method_aids.html           A1 against A2, and each aid of A2: when it fires, its
                                               exact wording, how often it fired
    docs/assets/fig/method_skill.html          the skill's steps, kgq's commands and A2's actions
    docs/assets/fig/method_params.html         the parameter table

Every wording the page shows is taken from app/agent.py, app/prompts.py, SKILL.md or kgq.py when the
script runs: functions are called, or the text is checked against the source. Every parameter is read
from the file that sets it, and the script stops when one is not found. E-mail addresses keep only their
domain (build_site_figures.mask), also where a recorded text was cut inside one.
"""
from __future__ import annotations

import argparse
import html
import inspect
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.environ["PROMPT_STYLE"] = "v2"            # the study's prompts (scripts/crosskg/run.sh, run_api.sh)
for _p in (ROOT, ROOT / "scripts", ROOT / "scripts" / "crosskg"):
    sys.path.insert(0, str(_p))

import build_site_figures as bsf  # noqa: E402  (imported only: write_fig, mask, agent_scale)
import matwerk_tables as mt  # noqa: E402
from matwerk_tables import API, CFG_ID, LABEL, NAME, OPEN, Study  # noqa: E402
from app import agent as A  # noqa: E402
from app import configs as C  # noqa: E402
from app import prompts as P  # noqa: E402
from app import sparql as SQ  # noqa: E402

RES = ROOT / "results" / "crosskg_v2"
FAB = ROOT / "results" / "fable52"
DATA = ROOT / "docs" / "assets" / "data" / "method"
FIG = ROOT / "docs" / "assets" / "fig"
SKILL_DIR = ROOT / ".claude" / "skills" / "sparql-kg-qa"
FABLE = "claude-fable-5-2"
FABLE_NAME = "Claude Fable 5.2"
MODELS = OPEN + API + [FABLE]
CFGS = list(CFG_ID.values())
ACTIONS = list(A.ACTIONS)                        # SEARCH CLASS PATHS DESCRIBE RUN
WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}
A1N, A2N = "A1 LLM-guided", "A2 skill-guided"    # the names of build_site_figures.agent_scale
SHOW = "qwen3.5:27b"                             # the model whose episodes the page quotes


# ── helpers ─────────────────────────────────────────────────────────────────────────────────────
def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def need(text: str, pattern: str, what: str, group=1, flags=0):
    """A value read from source code; the build stops when it is not there."""
    m = re.search(pattern, text, flags)
    if not m:
        raise SystemExit(f"build_site_method: {what} not found (pattern {pattern!r})")
    if group is None:
        return m
    return m.group(group if m.re.groups >= group else 0)


def has(text: str, *pieces: str, what: str = "") -> None:
    for p in pieces:
        if p not in text:
            raise SystemExit(f"build_site_method: {what or 'text'} not in the source: {p!r}")


def safe(text: str) -> str:
    """bsf.mask: an address keeps only its domain; one that a recorded text was cut inside keeps nothing."""
    return bsf.mask(text or "")


def clip(text: str, n: int) -> str:
    text = (text or "").rstrip()
    return text if len(text) <= n else text[:n].rstrip() + f"\n[... {len(text) - n:,} more characters]"


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


_CMD = re.compile(r"(kgq [a-z]+(?: --[\w-]+(?: \d+)?)*|--[\w-]+(?: \d+)?)")


def _nowrap_opts(text: str) -> str:
    """An option and its value are never broken across lines (escaped text in, markup out)."""
    return re.sub(r"(--[\w-]+(?: \d+)?)", r'<span class="mt-nw">\1</span>', text)


def cmd_html(text) -> str:
    """Escaped text with kgq's commands and their options set as code."""
    return _CMD.sub(lambda m: f"<code>{_nowrap_opts(m.group(1))}</code>", esc(text))


_TICK = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")     # a Markdown code span; a run of backticks (```sparql) is none


def code_html(text: str) -> str:
    """Escaped text with its Markdown `code` spans set as <code> (an option and its value kept on one line)."""
    return _TICK.sub(lambda m: f"<code>{_nowrap_opts(m.group(1))}</code>", esc(text))


def quote_html(text: str) -> str:
    """A text quoted from SKILL.md or from A2's system prompt, as markup: the lines before the first "- " item run on
    as one text, each "- " item (with its wrapped lines) becomes a list item, and `code` is set as code. The text is
    masked (bsf.mask) and escaped first, so nothing in it is read as markup."""
    lead, items = [], []
    for line in safe(text).splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("- "):
            items.append(s[2:])
        elif items:
            items[-1] += " " + s
        else:
            lead.append(s)
    out = code_html(" ".join(lead))
    if items:
        out += '<ul class="mt-quote-list">' + "".join(f"<li>{code_html(x)}</li>" for x in items) + "</ul>"
    return out


def where_html(text: str) -> str:
    """The 'set in' cell: one code span per place, with break points after the slashes of a path."""
    return "<br>".join(f"<code>{_nowrap_opts(esc(p).replace('/', '/<wbr>'))}</code>" for p in text.split("; "))


def fragment(name: str, text: str) -> None:
    """docs/assets/fig/<name>.html. A table loses its class to a wrapper, so that it takes the site's table
    style (site.css styles table:not([class])) and scrolls on a narrow screen."""
    text = re.sub(r'<table class="([\w -]+)">(.*?)</table>', r'<div class="mt-table \1"><table>\2</table></div>',
                  text, flags=re.S)
    (FIG / f"{name}.html").write_text(text, encoding="utf-8")


NOTICE = "That was your last action. Reply now with FINAL: and the ```sparql block of your best query."
COACH_SET = set(A._coach_texts())          # every sentence the coach can write, normalised


def split_obs(obs: str) -> tuple[str, str, str]:
    """An observation as (kgq's output with any NOTE lines, the coach's sentence, the last-action notice);
    the program appends the coach and the notice, each after a blank line (app/agent.py _answer_react)."""
    notice = ""
    if obs.rstrip().endswith(NOTICE):
        obs, notice = obs.rstrip()[: -len(NOTICE)].rstrip(), NOTICE
    head, sep, tail = obs.rpartition("\n\n")
    if sep and A._norm_text(tail) in COACH_SET:
        return head, tail, notice
    return obs, "", notice


def folder(m: str) -> Path:
    return (FAB if m == FABLE else RES) / "matwerk" / "test" / m.replace(":", "_").replace("/", "_")


def model_name(m: str) -> str:
    return FABLE_NAME if m == FABLE else NAME[m]


def num(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}"


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


# ── records ─────────────────────────────────────────────────────────────────────────────────────
def episodes(m: str) -> dict:
    """{(config, question): [logged calls]}; an episode logged again from call 0 (a re-run) replaces
    the earlier one, so the calls are those of the kept record."""
    out: dict = {}
    for line in (folder(m) / "prompt_log.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        key = (CFG_ID[r["config"]], r["question_id"])
        if r["call"] == 0 or key not in out:
            out[key] = []
        out[key].append(r)
    return out


def records(m: str) -> dict:
    out = {}
    for r in json.loads((folder(m) / "eval_raw.json").read_text(encoding="utf-8")):
        if not r.get("error") and r.get("config") in CFG_ID:
            out[(CFG_ID[r["config"]], r["question_id"])] = r
    return out


def traces(m: str) -> dict:
    """{(config, question): trace} — the last episode recorded, the one the record holds."""
    out = {}
    p = folder(m) / "agent_traces.jsonl"
    for line in p.read_text(encoding="utf-8").splitlines() if p.exists() else []:
        if line.strip():
            t = json.loads(line)
            if t["config"] in CFG_ID:
                out[(CFG_ID[t["config"]], t["question_id"])] = t["trace"]
    return out


# ── the code's own texts ────────────────────────────────────────────────────────────────────────
SYS_SINGLE = P.system_prompt(0)
SYS_A1 = A.SYSTEM_ALL.format(rules=A._RULES, max_steps=10)
SYS_A2 = A.SYSTEM_SKILL.format(rules=A._RULES, max_steps=10)
REACT = inspect.getsource(A.KGAgent._answer_react)
ACT = inspect.getsource(A.KGAgent.act)
KGQ = (SKILL_DIR / "scripts" / "kgq.py").read_text(encoding="utf-8")
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
RUN_SH, RUN_API = read("scripts/crosskg/run.sh"), read("scripts/crosskg/run_api.sh")
EVAL = read("scripts/eval_odp_ablation.py")


# ── prompt parts ────────────────────────────────────────────────────────────────────────────────
PARTS = [
    ("rules", "system rules", "The single pass's own instructions: its task, how to use each kind of context, "
     "how to find a named entity, and the output format."),
    ("agent", "action protocol and method", "The agents' instructions: the reply format, the actions, the step "
     "limit and the method (A1: one paragraph; A2: the skill's steps, entity matching and common mistakes)."),
    ("syntax", "syntax rules", "SPARQL constructs a strict parser accepts (SPARQL_RULES in app/prompts.py); the "
     "same text in all eight configurations."),
    ("answer", "answer rules", "What the final query selects, and DISTINCT, LIMIT and prefixes (ANSWER_RULES in "
     "app/prompts.py); the same text in all eight configurations."),
    ("question", "question", "The question, and the closing request (single pass) or the endpoint (agents)."),
    ("overview", "schema overview", "The endpoint's named graphs, most-used classes and properties with their "
     "counts, and its prefixes, as kgq.py prints them (agents only)."),
    ("elements", "ontology elements", "Classes and properties retrieved for the question (code names: "
     "Schema elements, Ontology terms)."),
    ("patterns", "patterns", "The maintainers' patterns retrieved for the question (code name: Graph patterns)."),
    ("examples", "SPARQL query examples", "Published question-query pairs retrieved for the question (code "
     "names: Example queries, Example questions)."),
    ("observation", "first observation", "What the program sent back after the model's first action: the input "
     "of the second call, which repeats everything above (agents only)."),
]

# markers: (text the segment starts with, part, label, required)
M_SINGLE_SYS = [("You write one SPARQL query", "rules", "task and use of the context", True),
                ("Find an entity the question names by its label", "rules", "finding a named entity", True),
                ("Write SPARQL 1.1 that a strict parser accepts:", "syntax", "syntax rules", True),
                ("The final query must:", "answer", "answer rules", True),
                ("Return the query only: no explanation", "rules", "output format", True)]
M_SINGLE_USER = [("Question:\n", "question", "question", True),
                 ("Schema elements (classes and properties", "elements", "logged as Schema elements", False),
                 ("Properties found in the live graph", "elements", "properties of the live graph", False),
                 ("Graph patterns of the knowledge graph's maintainers", "patterns", "logged as Graph patterns", False),
                 ("Example queries for other questions", "examples", "logged as Example queries", False),
                 ("Write one SPARQL query that answers the question.", "question", "closing request", True)]
M_A1_SYS = [("You answer a question over a knowledge graph", "agent", "reply format", True),
            ("Actions:\n", "agent", "actions", True),
            ("Method: the live graph", "agent", "method, one paragraph", True),
            ("Write SPARQL 1.1 that a strict parser accepts:", "syntax", "syntax rules", True),
            ("The final query must:", "answer", "answer rules", True),
            ("You have at most", "agent", "step limit", True)]
M_A2_SYS = [("You answer a question over a knowledge graph", "agent", "reply format", True),
            ("The live graph, not your memory", "agent", "the skill's principle", True),
            ("Actions:\n", "agent", "actions", True),
            ("Method:\n", "agent", "method, seven steps", True),
            ("Write SPARQL 1.1 that a strict parser accepts:", "syntax", "syntax rules", True),
            ("The final query must:", "answer", "answer rules", True),
            ("Match a named entity case-insensitively", "agent", "finding a named entity", True),
            ("Common mistakes:", "agent", "common mistakes", True),
            ("You have at most", "agent", "step limit", True)]
M_AGENT_USER = [("Question: ", "question", "question", True),
                ("SPARQL endpoint: ", "question", "endpoint URL", True),
                ("Schema overview of the endpoint:", "overview", "schema overview", True),
                ("Retrieved context:\n", "elements", "logged as Ontology terms", True),
                ("Graph patterns of the knowledge graph's maintainers", "patterns", "logged as Graph patterns", True),
                ("Example questions with their SPARQL:", "examples", "logged as Example questions", True),
                ("Begin with ", "agent", "first step", True)]


def cut(text: str, marks: list, what: str) -> list[tuple[str, str, str]]:
    """[(part, label, piece)]: the text cut where each marker starts, in order; the pieces join to the text."""
    found, pos = [], 0
    for needle, part, label, required in marks:
        i = text.find(needle, pos)
        if i < 0:
            if required:
                raise SystemExit(f"build_site_method: {what}: {needle!r} not found")
            continue
        found.append((i, part, label))
        pos = i + len(needle)
    if not found or found[0][0] != 0:
        raise SystemExit(f"build_site_method: {what} does not begin with its first part")
    out = [(part, label, text[i:(found[k + 1][0] if k + 1 < len(found) else len(text))])
           for k, (i, part, label) in enumerate(found)]
    assert "".join(p for _, _, p in out) == text
    return out


def prompts_data(check: bool) -> tuple[dict, dict]:
    """The prompt explorer's data, and the logged agent steps of SHOW (for the action cards)."""
    texts, index = [], {}

    def t(s: str) -> int:
        s = safe(s)
        if s not in index:
            index[s] = len(texts)
            texts.append(s)
        return index[s]

    bench = {q["id"]: q for q in json.loads(read("data/crosskg/matwerk/test.json"))}
    qids = need(RUN_SH, r'PROMPT_LOG_IDS:-([\w,]+)\}', "PROMPT_LOG_IDS").split(",")
    calls, missing, steps = {}, [], {}
    same = {"single": SYS_SINGLE, "A1": SYS_A1, "A2": SYS_A2}
    for m in MODELS:
        eps, recs, trs = episodes(m), records(m), traces(m)
        for c in CFGS:
            for q in qids:
                ep = eps.get((c, q))
                if not ep:
                    missing.append(f"{m} {c} {q}")
                    continue
                first = ep[0]
                if len(first["messages"]) != 1 or first["messages"][0]["role"] != "user":
                    raise SystemExit(f"build_site_method: {m} {c} {q}: the first call is not one user message")
                system, user = first["system"], first["messages"][0]["content"]
                if system != same["single" if c.startswith("S") else c]:
                    print(f"  note: the logged system prompt of {m} {c} differs from the code's", file=sys.stderr)
                if c.startswith("S"):
                    ms, mu = M_SINGLE_SYS, M_SINGLE_USER
                else:
                    ms, mu = (M_A1_SYS if c == "A1" else M_A2_SYS), M_AGENT_USER
                where = f"{m} {c} {q}"
                e = {"s": [[p, lab, t(x)] for p, lab, x in cut(system, ms, where + " system")],
                     "u": [[p, lab, t(x)] for p, lab, x in cut(user, mu, where + " user")],
                     "r": t(first["reply"]), "n": len(ep), "c": len(system) + len(user)}
                if c in ("A1", "A2"):
                    for seg in e["u"]:
                        if seg[0] == "agent":
                            seg[1] = "first step (coach)" if texts[seg[2]].startswith("Begin with step") else "first step"
                    tr = trs.get((c, q)) or []
                    act = (tr[0].get("action") if tr else None) or A.parse_action(first["reply"], True)[0]
                    e["a"] = act or "no action"
                    if len(ep) > 1:
                        obs = ep[1]["messages"][-1]["content"]
                        if not obs.startswith("OBSERVATION:\n"):
                            raise SystemExit(f"build_site_method: {where}: the second call does not end with an observation")
                        e["o"] = t(obs)
                    if m == SHOW:          # every logged step of this model, for the action cards
                        for k, call in enumerate(ep):
                            st = tr[k] if k < len(tr) else {}
                            nxt = ep[k + 1]["messages"][-1]["content"] if k + 1 < len(ep) else ""
                            steps[(c, q, k + 1)] = {
                                "action": st.get("action") or A.parse_action(call["reply"], True)[0],
                                "arg": st.get("arg") or "", "query": st.get("query") or "", "gate": st.get("gate"),
                                "reply": call["reply"], "obs": nxt[len("OBSERVATION:\n"):] if nxt.startswith("OBSERVATION:\n") else ""}
                r = recs.get((c, q))
                if r:
                    e.update({"it": int(r.get("input_tokens") or 0), "ot": int(r.get("output_tokens") or 0),
                              "f1v": round(float(r.get("f1_values") or 0), 1), "f1": round(float(r.get("f1") or 0), 1)})
                    for k in ("cache_read_tokens", "cache_write_tokens", "reasoning_tokens"):
                        if r.get(k):
                            e[{"cache_read_tokens": "cr", "cache_write_tokens": "cw", "reasoning_tokens": "rt"}[k]] = int(r[k])
                    if c.startswith("A"):
                        e["steps"] = int(r.get("steps") or 0)
                calls[f"{m}|{c}|{q}"] = e
    # tokens per character: the call's recorded input tokens over its characters (single pass); an agent's
    # first call has no record of its own, so it takes the ratio of the same model's S5 call
    for key, e in calls.items():
        m, c, q = key.split("|")
        if c.startswith("S") and e.get("it"):
            e["k"], e["kf"] = round(e["it"] / e["c"], 4), "call"
    for key, e in calls.items():
        m, c, q = key.split("|")
        if c.startswith("A"):
            s5 = calls.get(f"{m}|S5|{q}")
            if s5 and s5.get("k"):
                e["k"], e["kf"] = s5["k"], "S5"
    data = {
        "parts": [{"id": i, "label": lab, "desc": d} for i, lab, d in PARTS],
        "models": [{"id": m, "name": model_name(m), "note": "run after the paper" if m == FABLE else
                    ("API" if m in API else "open")} for m in MODELS],
        "configs": [{"id": c, "label": LABEL[c], "kind": "single pass: one call" if c.startswith("S") else "episode: its first call"} for c in CFGS],
        "questions": [{"id": q, "text": safe(bench[q]["question"]), "category": bench[q]["category"],
                       "gold_rows": bench[q]["gold_rows"]} for q in qids],
        "default": {"model": SHOW, "config": "S5", "question": qids[0]},
        "texts": texts, "calls": calls,
    }
    if missing:
        print("  logged prompts missing: " + ", ".join(missing), file=sys.stderr)
    if check:
        print(f"prompts: {len(calls)} calls, {len(texts)} distinct texts, "
              f"{sum(len(x) for x in texts):,} characters")
    return data, steps


# ── the actions ─────────────────────────────────────────────────────────────────────────────────
def action_entries(system: str) -> dict:
    """{action: (syntax, description)} of a system prompt's action list, as written."""
    lines = system.split("\n")
    out, cur = {}, None
    for line in lines[lines.index("Actions:") + 1:]:
        m = re.match(r"  ([A-Z]+):(.*)$", line)
        if m:
            cur = m.group(1)
            head = re.match(r"(.*?)\s{2,}(\S.*)$", (m.group(1) + ":" + m.group(2)).rstrip())
            out[cur] = [head.group(1) if head else m.group(1) + ":", head.group(2) if head else ""]
        elif cur and line.startswith("    "):
            out[cur][1] = (out[cur][1] + " " + line.strip()).strip()
        else:
            break
    return {k: (v[0], v[1]) for k, v in out.items()}


def program_calls() -> dict:
    """What the program runs for each action: kgq's function with the agent's arguments (KGAgent.act),
    and kgq's own command-line defaults for comparison."""
    s_n, s_lim = need(ACT, r"text=texts\[:(\d+)\], limit=(\d+)", "SEARCH arguments", None).groups()
    c_s, c_t, c_i = need(ACT, r"cls=arg, sample=(\d+), top=(\d+), top_in=(\d+)", "CLASS arguments", None).groups()
    p_top = need(ACT, r"hops=hops, top=(\d+)", "PATHS arguments")
    d_lim = need(ACT, r"iri=arg, limit=(\d+)", "DESCRIBE arguments")
    r_rows, r_to = need(ACT, r"max_rows=(\d+),\s*timeout=(\d+)", "RUN arguments", None).groups()
    hops3 = need(ACT, r'hops = (\d) if len\(parts\) > 2 and parts\[2\] == "\d" else (\d)', "PATHS hops", None).groups()
    ov_top = need(inspect.getsource(A.KGAgent.overview), r"top=(\d+)", "overview top")
    kd = {k: need(KGQ, pat, f"kgq default {k}") for k, pat in {
        "search_limit": r'"text", nargs="\+".*?\n\s*p\.add_argument\("--limit", type=int, default=(\d+)\)',
        "class_sample": r'p\.add_argument\("--sample", type=int, default=(\d+)\)',
        "describe_limit": r'p\.add_argument\("iri"\)\s*\n\s*p\.add_argument\("--limit", type=int, default=(\d+)\)',
        "overview_top": r'p\.add_argument\("url"\)\s*\n\s*p\.add_argument\("--refresh", action="store_true"\)\s*\n\s*'
                        r'p\.add_argument\("--top", type=int, default=(\d+)\)',
        "run_rows": r'"--max-rows", type=int, default=(\d+)', "run_timeout": r'"--timeout", type=int, default=(\d+)',
    }.items()}
    s_mult = need(KGQ, r"args\.limit \* (\d+)\)", "kgq search over-fetch")
    s_to = need(KGQ, r"bs = select\(kg\.ep, q, (\d+)\)\[1\]", "kgq search timeout")
    lab = need(KGQ, r'label\[x\]\[:(\d+)\], flag', "kgq label clip")
    lit = need(KGQ, r"s\[:(\d+)\] \+ \(\"\.\.\.\"", "kgq literal clip")
    c_lim = need(KGQ, r"FILTER\(\?p != <%s>\) \} LIMIT (\d+)\"", "kgq class row cap")
    c_to = need(KGQ, r"LIMIT \d+\"\s*\n\s*% \(S, RDF_TYPE\), (\d+)\)", "kgq class timeout")
    p_samp = need(KGQ, r'SA, SA3 = _bind\("a", A, ak, (\d+)\), _bind\("a", A, ak, (\d+)\)', "kgq paths sample", None).groups()
    d_to = need(KGQ, r'SELECT DISTINCT \?p \?o WHERE \{ <%s> \?p \?o \} LIMIT %d" % \(iri, args\.limit\), (\d+)\)',
                "kgq describe timeout")
    paths_src = need(KGQ, r"\ndef cmd_paths\(args\):\n(.*?)\ndef ", "kgq paths", 1, re.S)
    p_to1 = need(paths_src, r"hop1 = \[\].*?for b in run\(q, (\d+)\)\[1\]:", "kgq 1-hop timeout", 1, re.S)
    p_to2 = need(paths_src, r"for hops, pats in .*?for b in run\(q, (\d+)\)\[1\]:", "kgq longer-path timeout", 1, re.S)
    return {
        "SEARCH": {"call": f"kgq search --limit {s_lim}: one label search per text; the action's texts are split at "
                           f"semicolons (at most {s_n})",
                   "returns": "per text: the number of labels that contain it, then up to "
                              f"{s_lim} CLASSES with their distinct instances, {s_lim} PROPERTIES with their triples "
                              f"and {s_lim} ENTITIES with their type and one incoming link; classes flagged "
                              "!obsolete; a text no label contains is reported with the advice to try a synonym",
                   "limits": [f"at most {s_n} texts per action", f"{int(s_lim) * int(s_mult)} labels fetched per text "
                              f"(--limit × {s_mult}), {s_to} s per label query", f"labels cut at {lab} characters",
                              f"kgq's own default is --limit {kd['search_limit']}"]},
        "CLASS": {"call": f"kgq class --sample {c_s} --top {c_t} --top-in {c_i}",
                  "returns": "the class's number of instances; for a sample of them the most used outgoing "
                             "predicates, each with the share of instances that have it, the type of node it "
                             "reaches and the literal values one hop further (names, URLs and e-mails often sit on "
                             "an intermediate node); "
                             "the incoming links by subject type; a term without instances is reported as such",
                  "limits": [f"profile of at most {c_s} instances", f"the {c_t} most used predicates, {c_i} kinds "
                             f"of incoming link", f"{int(c_lim):,} rows per profile query, {c_to} s each",
                             f"literal examples cut at {lit} characters", "profiles are cached per endpoint"]},
        "PATHS": {"call": f"kgq paths --hops {hops3[1]} --top {p_top} (--hops {hops3[0]} when the action adds '; 3')",
                  "returns": "the triple patterns that connect instances of class A to B (a class or one entity) in "
                             f"1 and 2 hops (or 3), with the number of distinct starting instances and an example "
                             "type of the intermediate node, or 'no connection within 2 hops - try --hops 3'",
                  "limits": [f"a sample of {p_samp[0]} instances of A ({p_samp[1]} for 3 hops)",
                             f"the {p_top} most frequent paths per length",
                             f"{p_to1} s per 1-hop and {p_to2} s per longer query"]},
        "DESCRIBE": {"call": f"kgq describe --limit {d_lim}",
                     "returns": "the triples around one entity: its outgoing predicates and objects (with labels), "
                                "then its incoming links, and a note when the list was cut",
                     "limits": [f"{d_lim} outgoing and {d_lim} incoming triples", f"{d_to} s per query",
                                f"kgq's own default is --limit {kd['describe_limit']}"]},
        "RUN": {"call": f"kgq run --max-rows {r_rows} --timeout {r_to}",
                "returns": "rows x columns and the time; distinct values per column; WARNING lines for an empty "
                           "result, duplicate rows, a LIMIT or server cap reached, rows far above every column's "
                           "distinct count, a column never bound and COUNT without DISTINCT; then the first rows. "
                           "The overview's prefixes are declared when the query uses them undeclared",
                "limits": [f"the first {r_rows} rows shown", f"{r_to} s per query", f"literals cut at {lit} characters"]},
        "FINAL": {"call": "no tool: the episode ends with this query",
                  "returns": "nothing for A1; A2's checks can send it back once each (see the aids below). The "
                             "overview's prefixes the query uses are declared before it is scored",
                  "limits": ["after the 10th reply the model is asked once for its final query",
                             "an episode that ends without writing FINAL takes the query of its last reply as the "
                             "answer, without running it; when that reply holds none, the last query that returned "
                             "rows, else the last query run"]},
        "_overview": {"top": ov_top, "kgq_top": kd["overview_top"]},
    }


def usage(s: Study) -> dict:
    """Per action, agent and model: calls per episode and the share of episodes with at least one, from the
    records (tool_calls, the actions the program ran); the open-model mean over the included models."""
    out = {}
    for c in ("A1", "A2"):
        inc = s.included([c])
        for m in OPEN + API:
            eps = list(s.recs(m, c).values())
            if not eps:
                continue
            row = {"n": len(eps)}
            for a in ACTIONS:
                v = [float((r.get("tool_calls") or {}).get(a, 0)) for r in eps]
                row[a] = (float(np.mean(v)), float(np.mean([x > 0 for x in v])))
            gate_runs = [float((r.get("gates") or []).count("unrun")) for r in eps]
            row["own_run"] = float(np.mean([(r.get("tool_calls") or {}).get("RUN", 0) - g for r, g in zip(eps, gate_runs)]))
            row["final"] = float(np.mean([not r.get("forced_final") for r in eps]))
            out[(c, m)] = row
        pooled = [r for m in inc for r in s.recs(m, c).values()]
        row = {"n": len(pooled), "models": len(inc)}
        for a in ACTIONS:
            v = [float((r.get("tool_calls") or {}).get(a, 0)) for r in pooled]
            row[a] = (float(np.mean(v)), float(np.mean([x > 0 for x in v])))
        own = [(r.get("tool_calls") or {}).get("RUN", 0) - (r.get("gates") or []).count("unrun") for r in pooled]
        row["own_run"] = float(np.mean(own))
        row["own_run_share"] = float(np.mean([x > 0 for x in own]))
        row["final"] = float(np.mean([not r.get("forced_final") for r in pooled]))
        out[(c, "open")] = row
    return out


def pick_steps(steps: dict) -> dict:
    """For each action, one logged step of SHOW: A1 first (kgq's output as it is), then A2."""
    order = [(c, q) for c in ("A1", "A2") for q in ("cq_gq12_2", "cq_gq06_1")]
    want = {"SEARCH": lambda o: "matching labels" in o, "CLASS": lambda o: bool(A._CLASS_OK.search(o)),
            "PATHS": lambda o: " hop" in o, "DESCRIBE": lambda o: o.startswith("ENTITY "),
            "RUN": lambda o: "WARNING" in o, "FINAL": lambda o: True}
    out = {}
    for a in ACTIONS + ["FINAL"]:
        for loose in (False, True):
            for (c, q) in order:
                for (cc, qq, k), st in sorted(steps.items()):
                    if (cc, qq) == (c, q) and st["action"] == a and (loose or want[a](st["obs"])):
                        out.setdefault(a, (c, q, k, st))
            if a in out:
                break
    return out


def action_cards(s: Study, steps: dict, check: bool) -> dict:
    e1, e2 = action_entries(SYS_A1), action_entries(SYS_A2)
    runs = program_calls()
    use = usage(s)
    bench = {q["id"]: q for q in json.loads(read("data/crosskg/matwerk/test.json"))}
    picked = pick_steps(steps)
    skill_step = {"SEARCH": 2, "CLASS": 3, "PATHS": 4, "DESCRIBE": 6, "RUN": 5, "FINAL": 7}
    kgq_cmd = {"SEARCH": "search", "CLASS": "class", "PATHS": "paths", "DESCRIBE": "describe", "RUN": "run", "FINAL": "run --final"}
    top = max(use[(c, "open")][a][0] for c in ("A1", "A2") for a in ACTIONS)
    top = max(top, max(v[a][0] for k, v in use.items() for a in ACTIONS if k[1] != "open"))
    cards, data = [], {"actions": [], "models": [{"id": m, "name": NAME[m]} for m in OPEN + API]}
    for a in ACTIONS + ["FINAL"]:
        syn1, d1 = e1[a]
        syn2, d2 = e2[a]
        run = runs[a]
        item = {"id": a, "syntax": syn1, "a1": d1, "a2": d2, "call": run["call"], "returns": run["returns"],
                "limits": run["limits"], "skill_step": skill_step[a], "kgq": kgq_cmd[a], "use": {}}
        for c in ("A1", "A2"):
            o = use[(c, "open")]
            item["use"][c] = {"open": {"mean": round(o[a][0], 2), "share": round(o[a][1], 3)} if a != "FINAL" else
                              {"share": round(o["final"], 3)},
                              "models": {m: ({"mean": round(use[(c, m)][a][0], 2), "share": round(use[(c, m)][a][1], 3)}
                                             if a != "FINAL" else {"share": round(use[(c, m)]["final"], 3)})
                                         for m in OPEN + API if (c, m) in use}}
            if a == "RUN" and c == "A2":
                item["use"][c]["open"]["own"] = round(o["own_run"], 2)
                item["use"][c]["open"]["own_share"] = round(o["own_run_share"], 3)
        data["actions"].append(item)
        # ── the card ──
        h = [f'<article class="mt-card" id="action-{a.lower()}" data-action="{a}">',
             f'<header class="mt-card-head"><code class="mt-syntax">{esc(syn1)}</code>'
             f'<span class="mt-card-tags"><span>skill step {skill_step[a]}</span>'
             f'<span><code>kgq.py {esc(kgq_cmd[a])}</code></span></span></header>']
        h.append(f'<p class="mt-card-desc">{esc(d1[0].upper() + d1[1:])}.</p>' if d1 else "")
        if d2 and d2 != d1:
            h.append(f'<p class="mt-card-alt"><span class="mt-k">A2&#8217;s prompt</span> {esc(d2)}</p>')
        h.append('<dl class="mt-dl">')
        h.append(f'<dt>runs</dt><dd>{cmd_html(run["call"])}</dd>')
        h.append(f'<dt>returns</dt><dd>{cmd_html(run["returns"])}.</dd>')
        h.append('<dt>limits</dt><dd><ul>' + "".join(f"<li>{cmd_html(x)}</li>" for x in run["limits"]) + "</ul></dd>")
        h.append("</dl>")
        # use: two bars (open-model means), then a sortable per-model table; the text from the unrounded values
        h.append('<div class="mt-use" role="group" aria-label="Use by the open models">')
        for c, nm in (("A1", "A1"), ("A2", "A2")):
            o = use[(c, "open")]
            if a == "FINAL":
                txt = f"{pct(o['final'])} of episodes end with a FINAL the program accepted"
                w = o["final"]
            else:
                txt = f"{num(o[a][0], 2)} per episode, in {pct(o[a][1])} of episodes"
                if a == "RUN" and c == "A2":
                    txt += (f"; without the program's runs of final queries the model had not run, "
                            f"{num(o['own_run'], 2)} per episode, in {pct(o['own_run_share'])}")
                w = o[a][0] / top
            h.append(f'<div class="mt-use-row mt-{c.lower()}"><span class="mt-use-lab">{nm}</span>'
                     f'<span class="mt-use-track"><span class="mt-use-bar" style="width:{100 * w:.1f}%"></span></span>'
                     f'<span class="mt-use-num">{esc(txt)}</span></div>')
        h.append("</div>")
        if a == "FINAL":
            cols = [("model", "model"), ("A1 share", "A1: ended by FINAL"), ("A2 share", "A2: ended by FINAL")]
        else:
            cols = [("model", "model"), ("A1 mean", "A1 per episode"), ("A1 share", "A1 episodes"),
                    ("A2 mean", "A2 per episode"), ("A2 share", "A2 episodes")]
        rows = []
        for m in OPEN + API:
            r = {"model": NAME[m] + (" (API)" if m in API else "")}
            for c in ("A1", "A2"):
                u = use.get((c, m))
                if u:
                    if a == "FINAL":
                        r[f"{c} share"] = u["final"]
                    else:
                        r[f"{c} mean"], r[f"{c} share"] = u[a]
            rows.append(r)
        body = []
        for r in rows:
            tds = []
            for k, _ in cols:
                v = r.get(k)
                if k == "model":
                    tds.append(f'<td data-v="{esc(v)}">{esc(v)}</td>')
                elif v is None:
                    tds.append('<td data-v="-1">–</td>')
                elif "share" in k:
                    tds.append(f'<td data-v="{v:.4f}">{pct(v)}</td>')
                else:
                    tds.append(f'<td data-v="{v:.4f}">{num(v, 2)}</td>')
            body.append("<tr>" + "".join(tds) + "</tr>")
        h.append('<details class="mt-more"><summary>Per model</summary>'
                 '<table class="mt-sortable"><thead><tr>' + "".join(f"<th>{esc(t)}</th>" for _, t in cols) +
                 "</tr></thead><tbody>" + "".join(body) + "</tbody></table>"
                 '<p class="mt-note">Episodes of the 56 questions per model, from the records (<code>tool_calls</code>). '
                 "Open-model means above: the seven open models' 392 episodes per agent.</p></details>")
        # a recorded step
        if a in picked:
            c, q, k, st = picked[a]
            what = (f"{model_name(SHOW)}, {c}, reply {k} on <i>{esc(safe(bench[q]['question']))}</i>")
            arg = safe(st["arg"]).strip()
            parts = []
            if a in ("RUN", "FINAL") and st["query"]:
                parts.append(f'<div class="mt-lab">{a} with</div><pre class="mt-pre"><code>'
                             f'{esc(clip(safe(st["query"]), 1600))}</code></pre>')
            elif arg:
                parts.append(f'<div class="mt-lab">argument</div><pre class="mt-pre"><code>{esc(a + ": " + arg)}</code></pre>')
            if a == "FINAL":
                if c == "A1":
                    note = "A1 accepts every FINAL: the episode ended with this query."
                elif not st.get("gate"):
                    note = "None of A2&#8217;s checks applied: the episode ended with this query."
                else:
                    note = f"Sent back by the check &#8220;{esc(st['gate'])}&#8221;."
                parts.append(f'<p class="mt-note">{note}</p>')
            else:
                body, coach, notice = split_obs(safe(st["obs"]))
                parts.append(f'<div class="mt-lab">observation{" (kgq&#8217;s output, as A2 sees it)" if c == "A2" else ""}'
                             f'</div><pre class="mt-pre mt-obs"><code>{esc(clip(body, 1800))}</code></pre>')
                if coach:
                    parts.append(f'<div class="mt-lab">then the coach (A2)</div><pre class="mt-pre mt-coach"><code>'
                                 f'{esc(coach)}</code></pre>')
                if notice:
                    parts.append(f'<div class="mt-lab">then the last-action notice</div><pre class="mt-pre"><code>'
                                 f'{esc(notice)}</code></pre>')
                if c == "A1":
                    parts.append('<p class="mt-note">kgq&#8217;s output as A1 sees it.</p>')
                elif a in ("PATHS", "DESCRIBE"):
                    parts.append('<p class="mt-note">A2 sees PATHS and DESCRIBE as triple patterns, with an entity '
                                 'written in place of its variable (the triple-pattern aid).</p>')
            h.append(f'<details class="mt-more"><summary>Recorded: {what}</summary>{"".join(parts)}</details>')
        h.append("</article>")
        cards.append("\n".join(x for x in h if x))
    head = ('<div class="mt-cards" id="action-cards">\n' + "\n".join(cards) + "\n</div>\n")
    fragment("method_action_cards", head)
    data["overview"] = runs["_overview"]
    if check:
        for c in ("A1", "A2"):
            o = use[(c, "open")]
            print(c, "open", {a: (round(o[a][0], 2), round(o[a][1], 2)) for a in ACTIONS},
                  "own RUN", round(o["own_run"], 2), "own FINAL", round(o["final"], 3), "n", o["n"])
    fig_actions(use, s.nq)
    return data


def fig_actions(use: dict, nq: int) -> None:
    rows, table = [], []
    for c, nm in (("A1", A1N), ("A2", A2N)):
        o = use[(c, "open")]
        for a in ACTIONS:
            vals = []
            for m in OPEN:
                u = use.get((c, m))
                if not u:
                    continue
                rows.append({"action": a, "agent": nm, "model": NAME[m], "kind": "model",
                             "mean": round(u[a][0], 2), "share": round(u[a][1], 3)})
                vals.append((u[a][0], NAME[m]))
            rows.append({"action": a, "agent": nm, "model": "mean of the open models", "kind": "mean",
                         "mean": round(o[a][0], 2), "share": round(o[a][1], 3)})
            lo, hi = min(vals), max(vals)
            table.append({"action": a, "agent": c, "mean": f"{o[a][0]:.2f}", "share": pct(o[a][1]),
                          "low": f"{lo[0]:.2f} ({lo[1]})", "high": f"{hi[0]:.2f} ({hi[1]})"})

    def build(T):
        y = {"field": "action", "type": "nominal", "sort": ACTIONS, "title": None,
             "axis": {"labelFontWeight": 600, "labelPadding": 8}}
        yo = {"field": "agent", "sort": [A1N, A2N]}
        x = {"field": "mean", "type": "quantitative", "title": "calls per episode",
             "scale": {"domainMin": 0, "nice": True}}
        tip = [{"field": "model"}, {"field": "agent"}, {"field": "action"},
               {"field": "mean", "title": "per episode", "format": ".2f"},
               {"field": "share", "title": "episodes with the action", "format": ".0%"}]
        return {"width": "container", "height": 330, "data": {"values": rows}, "layer": [
            {"transform": [{"filter": "datum.kind == 'model'"}],
             "mark": {"type": "point", "filled": True, "size": 70, "opacity": 0.9, "stroke": T["surface"], "strokeWidth": 1.5},
             "encoding": {"y": y, "yOffset": yo, "x": x,
                          "color": {"field": "agent", "type": "nominal", "scale": bsf.agent_scale(T), "title": None},
                          "shape": {"field": "agent", "type": "nominal", "title": None,
                                    "scale": {"domain": [A1N, A2N], "range": ["circle", "square"]}},
                          "tooltip": tip}},
            {"transform": [{"filter": "datum.kind == 'mean'"}],
             "mark": {"type": "tick", "thickness": 3, "size": 15, "color": T["ink"]},
             "encoding": {"y": y, "yOffset": yo, "x": x, "tooltip": tip}},
        ]}
    o1, o2 = use[("A1", "open")], use[("A2", "open")]
    if o1["models"] != len(OPEN) or o2["models"] != len(OPEN):
        raise SystemExit("build_site_method: the figure of the actions expects every open model in both agents")
    if o1["n"] != nq * len(OPEN) or o2["n"] != nq * len(OPEN):
        raise SystemExit("build_site_method: the figure of the actions expects every question in every cell")
    bsf.write_fig("method_actions", build,
                  f"Endpoint actions per episode of the two agents on the {nq} questions: one mark per open model (A1 "
                  f"circles in the upper row of each action, A2 squares in the lower), a tick for the mean of the "
                  f"{WORDS.get(o1['models'], o1['models'])}. With the skill's method (A2), the models profile a class "
                  f"in {pct(o2['CLASS'][1])} of the episodes, against {pct(o1['CLASS'][1])} for A1, and search less "
                  f"({num(o2['SEARCH'][0])} searches per episode, against {num(o1['SEARCH'][0])}). A2's RUN counts "
                  f"include the program's runs of final queries the model had not run; without them, the models call "
                  f"RUN themselves in {pct(o2['own_run_share'])} of the episodes, against {pct(o1['own_run_share'])} "
                  f"with A1.",
                  table, [("action", "action"), ("agent", "agent"), ("mean", "mean per episode"),
                          ("share", "episodes with it"), ("low", "lowest model"), ("high", "highest model")], 360)


# ── A1 against A2, and A2's aids ────────────────────────────────────────────────────────────────
COACH_CASES = [   # (situation, ok, action, observation): _next_step gives the sentence
    ("a SEARCH text matched no label", {}, "SEARCH", '"x": no labels contain this text - try a synonym'),
    ("no SEARCH has found anything yet", {}, "DESCRIBE", "ENTITY x\n  a -> b"),
    ("a SEARCH found labels, no CLASS yet", {"SEARCH": 1}, "SEARCH", '"x": 3 matching labels'),
    ("CLASS failed before any SEARCH found something", {}, "CLASS", "ERROR: cannot resolve"),
    ("CLASS named a term without instances", {"SEARCH": 1}, "CLASS", "x has no instances. Use `search`"),
    ("CLASS did not resolve", {"SEARCH": 1}, "CLASS", "ERROR: cannot resolve"),
    ("SEARCH and CLASS succeeded, no PATHS and no RUN yet", {"SEARCH": 1, "CLASS": 1}, "CLASS", "CLASS x: 3 instances"),
    ("PATHS was given one end", {"SEARCH": 1, "CLASS": 1}, "PATHS", "PATHS needs two arguments separated by ';'."),
    ("PATHS found no path within 2 hops", {"SEARCH": 1, "CLASS": 1}, "PATHS", "PATHS from a\n  no connection within 2 hops"),
    ("PATHS found no path within 3 hops", {"SEARCH": 1, "CLASS": 1}, "PATHS", "PATHS from a\n  no connection within 3 hops"),
    ("PATHS found a path, no RUN yet", {"SEARCH": 1, "CLASS": 1, "PATHS": 1}, "PATHS", "PATHS from a\n 1 hop:\n  [3] ?a p ?b"),
    ("RUN without a query", {"SEARCH": 1, "CLASS": 1}, "RUN", "RUN needs the query in a ```sparql block under the RUN: line."),
    ("a RUN failed (an error)", {"SEARCH": 1, "CLASS": 1}, "RUN", "ERROR: syntax error"),
    ("a RUN returned nothing and the program added NOTE lines", {"SEARCH": 1, "CLASS": 1, "RUN": 1}, "RUN",
     "0 rows x 1 columns\nNOTE: x"),
    ("a RUN returned nothing", {"SEARCH": 1, "CLASS": 1, "RUN": 1}, "RUN", "0 rows x 1 columns"),
    ("a RUN returned rows with WARNING lines", {"SEARCH": 1, "CLASS": 1, "RUN": 1}, "RUN", "3 rows x 1 columns\nWARNING: x"),
    ("a RUN returned rows", {"SEARCH": 1, "CLASS": 1, "RUN": 1}, "RUN", "3 rows x 1 columns"),
    ("any other action after a successful RUN", {"SEARCH": 1, "CLASS": 1, "RUN": 1}, "DESCRIBE", "ENTITY x\n  a -> b"),
]

NOTE_KINDS = [   # (kind, fragment of the note as app/agent.py writes it, when it is added, template)
    ("parse", "The endpoint stopped reading your query at line", "the query did not parse",
     "The endpoint stopped reading your query at line ‹k›: ‹that line› (the mistake may be just before it, e.g. a "
     "missing '.' at the end of the line above)."),
    ("filter", "appears only in a FILTER: no triple pattern binds it", "a FILTER tests a variable no triple pattern binds",
     "?‹v› appears only in a FILTER: no triple pattern binds it[, so the FILTER removes every row]."),
    ("node", "is a node (the subject of a triple), so a text test on it reads its",
     "a text test on a variable that is the subject of a triple",
     "?‹v› is a node (the subject of a triple), so a text test on it reads its IRI, not its name: bind its label "
     "(?‹v› rdfs:label ?name) and test ?name, or write the entity's IRI instead."),
    ("unused", "is never used as a property in this graph", "a predicate no triple of the data uses",
     "‹prefix:local› <‹IRI›> is never used as a property in this graph: ‹it is a class: write ?x a … | it is a "
     "property the ontology declares, but no triple of the data uses it … | it is a class with no instances … | "
     "it is an entity … | it does not occur in the graph …›."),
    ("noinst", "has no instances in this graph", "a class without instances after `a`",
     "‹class› has no instances in this graph: no node is a ‹class› (SEARCH or CLASS shows the classes the data uses)."),
    ("pattern", "matches nothing in this graph: check its", "one triple pattern matches nothing on its own",
     "The triple pattern ‹pattern› matches nothing in this graph: check its property, edge direction and class "
     "against the evidence."),
    ("join", "These triple patterns match together:", "the patterns match one by one, but one of them leaves no rows "
     "when added to the others", "These triple patterns match together: ‹patterns›; adding ‹pattern› leaves no rows: "
     "check how that pattern joins the others (its variables and edge direction) against the evidence."),
    ("filterall", "Its triple patterns match together, so the FILTER removes every row",
     "the patterns match together and the FILTER removes every row",
     "Its triple patterns match together, so the FILTER removes every row: check the text or value it tests against "
     "the evidence."),
]


def coach_sentences() -> list[dict]:
    """Every sentence of the coach (_next_step), each with the situations that give it; the build stops when
    the cases miss a sentence the agent can write (app/agent.py _coach_texts lists them all)."""
    out, seen = [], {}
    for what, ok, act, obs in COACH_CASES:
        text = A._next_step(Counter(ok), act, obs)
        if text in seen:
            out[seen[text]]["when"].append(what)
            continue
        seen[text] = len(out)
        out.append({"when": [what], "text": text})
    got = {A._norm_text(c["text"]) for c in out}
    if got != COACH_SET:
        raise SystemExit("build_site_method: the coach cases miss sentences of app/agent.py: "
                         + "; ".join(sorted(COACH_SET - got)))
    return out


def gate_texts() -> list[dict]:
    """The three final-answer checks, by calling KGAgent's own methods with a stand-in for the endpoint."""
    q = "SELECT ?x WHERE { ?x a <http://example.org/C> }"
    obs_rows = "‹the observation of RUN on the final query›"
    holder = {"obs": obs_rows, "notes": []}
    fake = SimpleNamespace(act=lambda *a, **k: holder["obs"], _notes=lambda kg, query, obs: holder["notes"],
                           _ground_gate=A.KGAgent._ground_gate)
    kg = SimpleNamespace(prefixes={})
    ground = A.KGAgent._ground_gate(Counter(), [])
    unrun = A.KGAgent._skill_gate(fake, q, Counter(SEARCH=1), {}, [], "all", kg)
    holder["obs"], holder["notes"] = "0 rows x 1 columns", ["‹what cannot match›"]
    unrun_notes = A.KGAgent._skill_gate(fake, q, Counter(SEARCH=1), {}, [], "all", kg)
    empty = A.KGAgent._skill_gate(fake, q, Counter(SEARCH=1, RUN=1), {A._query_key(q, {}): 0}, ["unrun"], "all", kg)
    assert ground[0] == "ground" and unrun[0] == "unrun" and unrun_notes[0] == "unrun" and empty[0] == "empty"
    tail = unrun[1].split(obs_rows, 1)[1].strip()
    tail_notes = unrun_notes[1].split("\nNOTE: ‹what cannot match›", 1)[1].strip()
    return [
        {"kind": "ground", "when": "the first RUN or FINAL before any SEARCH, CLASS, PATHS or DESCRIBE has succeeded; "
                                   "the reply is spent and its query is not run", "text": ground[1]},
        {"kind": "unrun", "when": "a FINAL whose query the model never ran: the program runs it, shows the "
                                  "observation and asks again", "text": "‹the observation of RUN on the final query›\n\n" + tail,
         "text2": "‹the observation›\nNOTE: ‹what cannot match›\n\n" + tail_notes,
         "when2": "the same, when the query returned nothing or failed and the program found NOTE lines"},
        {"kind": "empty", "when": "a FINAL whose query returned no rows or failed when it was run", "text": empty[1]},
    ]


def protocol_texts() -> list[dict]:
    pieces = {"none": ["No action found. Reply with one line of reasoning and exactly one action from ",
                       "the list, or FINAL: followed by a ```sparql block."],
              "plain": [" Write the action as a plain line, for example {example}, not as a ", "function call."],
              "final": ["FINAL needs its query: write FINAL:, then the ```sparql block of ",
                        "the query you RAN", "then one sentence."],
              "last": ["That was your last action. Reply now with FINAL: and the ```sparql block ", "of your best query."]}
    for k, ps in pieces.items():
        has(REACT, *ps, what=f"protocol text {k}")
    if "".join(pieces["last"]) != NOTICE:
        raise SystemExit("build_site_method: the last-action notice differs from app/agent.py")
    first = A._SYNTAX[ACTIONS[0]]
    nxt = "‹the coach’s next step›"
    none = "".join(pieces["none"])
    return [
        {"when": "a reply in which the parser finds no action", "a1": none,
         "a2": none + f" Write the action as a plain line, for example {first}, not as a function call.\n\n{nxt}"},
        {"when": "FINAL without its query", "a1": none,
         "a2": "FINAL needs its query: write FINAL:, then the ```sparql block of the query you RAN, then one "
               f"sentence.\n\n{nxt}"},
    ]


def aids(s: Study, steps: dict, check: bool) -> None:
    coach = coach_sentences()
    gates = gate_texts()
    proto = protocol_texts()
    qa = inspect.getsource(A.KGAgent._query_notes)
    for kind, frag, _, _ in NOTE_KINDS:
        has(qa, frag, what=f"NOTE line {kind}")
    begin = ("Begin with step 2 of the method: SEARCH.", "Begin with your first action.")
    has(REACT, *begin, what="first-step line")
    announce = "the system answers with an OBSERVATION and names the next step."
    has(SYS_A2, announce, what="coach announcement")
    # how often each aid fired, open models and Opus, from the records and the traces
    fired = defaultdict(dict)
    notes_ex: dict = {}
    for m in OPEN + API:
        r1, r2 = s.recs(m, "A1"), s.recs(m, "A2")
        g = Counter(x for r in r2.values() for x in (r.get("gates") or []))
        nk, nsteps = Counter(), 0
        kept = {key[1] for key in r2}         # Study keys records by (question set, question id)
        for (c, q), tr in traces(m).items():
            if c != "A2" or q not in kept:
                continue
            for st in tr:
                if st.get("notes"):
                    nsteps += 1
                    for n in st["notes"]:
                        k = next((kind for kind, frag, _, _ in NOTE_KINDS if frag in n), "other")
                        nk[k] += 1
                        n = safe(n)       # the shortest recorded note of each kind, the quoted model's first
                        cand = (len(n) > 420, m != SHOW, len(n))
                        if m in OPEN and (k not in notes_ex or cand < notes_ex[k][3]):
                            notes_ex[k] = (m, q, n, cand)
        own = sum(sum((r.get("tool_calls") or {}).values()) for r in r2.values()) - g.get("unrun", 0)
        fired[m] = {"gates": dict(g), "gate_eps": sum(1 for r in r2.values() if r.get("gates")),
                    "fmt1": sum(int(r.get("format_errors") or 0) for r in r1.values()),
                    "fmt2": sum(int(r.get("format_errors") or 0) for r in r2.values()),
                    "replies1": sum(int(r.get("steps") or 0) for r in r1.values()),
                    "replies2": sum(int(r.get("steps") or 0) for r in r2.values()),
                    "notes": dict(nk), "note_steps": nsteps, "own2": own,
                    "bound": sum((r.get("tool_calls") or {}).get(a, 0) for r in r2.values() for a in ("PATHS", "DESCRIBE")),
                    "n1": len(r1), "n2": len(r2)}
    opn = {k: sum(fired[m][k] for m in OPEN) for k in ("gate_eps", "fmt1", "fmt2", "replies1", "replies2",
                                                        "note_steps", "bound", "n1", "n2", "own2")}
    g_open = Counter()
    n_open = Counter()
    for m in OPEN:
        g_open.update(fired[m]["gates"])
        n_open.update(fired[m]["notes"])
    # the triples aid on a recorded A1 observation: kgq's DESCRIBE as A1 saw it, and as A2 would see it
    bench = {q["id"]: q for q in json.loads(read("data/crosskg/matwerk/test.json"))}
    raw_q, raw = next(((q, st["obs"]) for (c, q, k), st in sorted(steps.items())
                       if c == "A1" and st["action"] == "DESCRIBE" and st["obs"].startswith("ENTITY ")), ("", ""))
    if not raw:
        raise SystemExit(f"build_site_method: no recorded A1 DESCRIBE of {SHOW} for the triple-pattern aid")
    bound = A._bind_obs("DESCRIBE", raw)
    show = lambda t: clip(safe("\n".join(t.splitlines()[:14])), 1400)  # noqa: E731
    mistakes = len(re.findall(r"^- ", SYS_A2.split("Common mistakes:\n", 1)[1].split("\n\n", 1)[0], re.M))
    steps7 = len(re.findall(r"^\d\. ", need(SYS_A2, r"Method:\n(.*?)\n\n", "A2 method", 1, re.S), re.M))
    # ── comparison table ──
    rows = [
        ("system prompt", f"SYSTEM_ALL: the actions described in full, then one paragraph of method; the model "
                          f"chooses every action ({len(SYS_A1):,} characters)",
         f"SYSTEM_SKILL: the skill&#8217;s method in {steps7} numbered steps, entity matching and {mistakes} common "
         f"mistakes ({len(SYS_A2):,} characters)"),
        ("task", "the question, the endpoint, the schema overview and the context of S5 (10 ontology elements, "
                 f"3 patterns, 3 SPARQL query examples), then: &#8220;{esc(begin[1])}&#8221;",
         f"the same, then: &#8220;{esc(begin[0])}&#8221;"),
        ("actions and rules", "SEARCH, CLASS, PATHS, DESCRIBE, RUN, FINAL; the same syntax and answer rules",
         "the same"),
        ("replies", "at most 10 with an action; the tenth observation ends with &#8220;" + esc(NOTICE) +
         "&#8221;, and the 11th reply gives the final query", "the same"),
        ("observations", "kgq&#8217;s output as it is", "PATHS and DESCRIBE as triple patterns to copy; NOTE lines "
                                                         "under a RUN that returned nothing or failed"),
        ("after each observation", "nothing", "the next step of the method (coach)"),
        ("FINAL", "accepted at once", "checked: before grounding, never run, or empty; each check once"),
        ("unreadable reply", "&#8220;No action found &#8230;&#8221;", "the same, with a plain-line example and the "
                                                                   "next step"),
        ("parser", "tolerant: also reads native tool calls, actions without a colon or after a label, and unfenced "
                   "queries", "the same"),
    ]
    tab = ('<div class="wide-table"><table class="mt-compare mt-stack"><thead><tr><th></th><th>A1 LLM-guided</th>'
           '<th>A2 skill-guided</th></tr></thead><tbody>' +
           "".join(f"<tr><th scope=\"row\">{esc(a)}</th><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows) +
           "</tbody></table></div>")

    def model_rows(fn, head):
        return ('<details class="mt-more"><summary>Per model</summary><table class="mt-sortable"><thead><tr>' +
                "".join(f"<th>{esc(x)}</th>" for x in head) + "</tr></thead><tbody>" +
                "".join("<tr>" + "".join(f'<td data-v="{esc(v[1])}">{esc(v[0])}</td>' for v in fn(m)) + "</tr>"
                        for m in OPEN + API) + "</tbody></table></details>")

    secs = []
    # coach
    li = "".join(f"<tr><td>{esc('; '.join(c['when']))}</td><td><code class=\"mt-say\">{esc(c['text'])}</code></td></tr>"
                 for c in coach)
    secs.append(("coach", "Next-step coach", "After every observation, the program names the step of the method "
                 "that comes next, from what has succeeded so far and from what the last action returned. The "
                 f"system prompt announces it (“{announce}”), and the task’s last line names the first step.",
                 "after every observation of an action, and after an unreadable reply",
                 '<table class="mt-wording mt-stack"><thead><tr><th>situation</th><th>the program writes</th></tr></thead><tbody>'
                 + li + "</tbody></table>",
                 f"{opn['own2'] + opn['fmt2']:,} times in the open models’ {opn['n2']} A2 episodes: after "
                 f"{opn['own2']:,} actions and {opn['fmt2']} unreadable replies.", ""))
    # checks
    li = "".join(f"<tr><td>{esc(g['when'])}</td><td><code class=\"mt-say\">{esc(g['text'])}</code></td></tr>" +
                 (f"<tr><td>{esc(g['when2'])}</td><td><code class=\"mt-say\">{esc(g['text2'])}</code></td></tr>"
                  if g.get("text2") else "") for g in gates)
    gk = ", ".join(f"{k} {g_open.get(k, 0)}" for k in ("ground", "unrun", "empty"))
    secs.append(("checks", "Final-answer checks", "A2’s FINAL is checked against the method before it is accepted. "
                 "Each check fires at most once per episode, so a model that insists is always heard; the first one "
                 "also stops a RUN before anything was grounded.", "on FINAL (and the first RUN), once each per episode",
                 '<table class="mt-wording mt-stack"><thead><tr><th>check</th><th>the program writes</th></tr></thead><tbody>'
                 + li + "</tbody></table>",
                 f"In {opn['gate_eps']} of the open models’ {opn['n2']} A2 episodes ({gk}).",
                 model_rows(lambda m: [(NAME[m], NAME[m])] + [(str(fired[m]["gates"].get(k, 0)), fired[m]["gates"].get(k, 0))
                                                              for k in ("ground", "unrun", "empty")] +
                            [(str(fired[m]["gate_eps"]), fired[m]["gate_eps"])],
                            ["model", "ground", "unrun", "empty", "episodes"])))
    # triples
    secs.append(("triples", "Triple patterns", "PATHS and DESCRIBE observations are rewritten as triple patterns "
                 "the model can copy: in a path, an entity end is written in place of its variable; every link of a "
                 "described entity to another node becomes subject, predicate and object, with the labels after #. "
                 "Literal values stay as they are. Small models otherwise paste a shown label into a triple.",
                 "on every PATHS observation with an entity end, and on every DESCRIBE observation",
                 '<div class="mt-two"><div><div class="mt-lab">kgq&#8217;s DESCRIBE, as A1 saw it</div>'
                 f'<pre class="mt-pre"><code>{esc(show(raw))}</code></pre></div><div><div class="mt-lab">'
                 f'the same observation as A2 sees it (<code>_bind_obs</code>)</div><pre class="mt-pre"><code>'
                 f'{esc(show(bound))}</code></pre></div></div><p class="mt-note">Recorded in {esc(model_name(SHOW))}&#8217;s '
                 f"A1 episode on <i>{esc(safe(bench[raw_q]['question']))}</i>; the right side is the program&#8217;s "
                 "rewriting of the same text. First 14 lines.</p>",
                 f"{opn['bound']:,} PATHS and DESCRIBE observations in the open models’ A2 episodes.", ""))
    # notes
    li = "".join(f"<tr><td>{esc(when)}</td><td><code class=\"mt-say\">{esc(tpl)}</code>" +
                 (f'<div class="mt-ex">recorded ({esc(model_name(notes_ex[k][0]))}): <code>{esc(clip(notes_ex[k][2], 420))}</code></div>'
                  if k in notes_ex else "") + f"</td><td data-v=\"{n_open.get(k, 0)}\">{n_open.get(k, 0)}</td></tr>"
                 for k, _, when, tpl in NOTE_KINDS)
    secs.append(("notes", "NOTE lines", "Under a RUN that returned nothing or failed, the program adds what in the "
                 "query cannot match. Each note is a fact checked against the endpoint with ASK queries, never a "
                 "guess; a check that gets no answer adds no note.", "under a RUN, or a final query the program ran, "
                 "that returned no rows or failed",
                 '<table class="mt-wording mt-stack"><thead><tr><th>finding</th><th>the program writes</th><th>open models</th>'
                 "</tr></thead><tbody>" + li + "</tbody></table>",
                 f"{sum(n_open.values())} notes on {opn['note_steps']} observations of the open models’ A2 episodes.", ""))
    # protocol
    li = "".join(f"<tr><td>{esc(p['when'])}</td><td><code class=\"mt-say\">{esc(p['a1'])}</code></td>"
                 f"<td><code class=\"mt-say\">{esc(p['a2'])}</code></td></tr>" for p in proto)
    secs.append(("protocol", "Protocol feedback", "Both agents answer a reply in which the parser finds no action, "
                 "and the reply counts. With the aid, the message adds a plain-line example and the next step, and a "
                 "FINAL without its query gets a message of its own.", "after a reply the parser cannot read",
                 '<table class="mt-wording mt-stack"><thead><tr><th>situation</th><th>A1 gets</th><th>A2 gets</th></tr></thead>'
                 "<tbody>" + li + "</tbody></table>",
                 f"Unreadable replies of the open models: {opn['fmt1']} of {opn['replies1']:,} with A1, "
                 f"{opn['fmt2']} of {opn['replies2']:,} with A2.",
                 model_rows(lambda m: [(NAME[m], NAME[m]), (str(fired[m]["fmt1"]), fired[m]["fmt1"]),
                                       (str(fired[m]["fmt2"]), fired[m]["fmt2"])],
                            ["model", "A1 unreadable replies", "A2 unreadable replies"])))
    out = ['<div class="mt-aids" id="agent-aids">', tab,
           f'<p class="mt-aids-lead">A2 has the {WORDS.get(len(A.AIDS), len(A.AIDS))} aids that '
           "<code>app/agent.py</code> lists in <code>AIDS</code>. A1 has none of them. Choose one to see when it fires "
           "and its exact wording; texts in ‹ › stand for what the episode fills in.</p>"]
    for key, name, what, when, body, often, extra in secs:
        out.append(f'<section class="mt-aid" id="aid-{key}" data-aid="{key}" aria-label="{esc(name)}">'
                   f'<h4 class="mt-aid-name">{esc(name)} <span class="mt-onoff">A1 off · A2 on</span></h4>'
                   f'<p>{esc(what)}</p><p class="mt-when"><span class="mt-k">fires</span> {esc(when)}</p>{body}'
                   f'<p class="mt-often"><span class="mt-k">how often</span> {esc(often)}</p>{extra}</section>')
    out.append("</div>")
    fragment("method_aids", "\n".join(out) + "\n")
    if check:
        print("aids: gates open", dict(g_open), "episodes", opn["gate_eps"], "/", opn["n2"], "| notes", dict(n_open),
              "steps", opn["note_steps"], "| fmt", opn["fmt1"], opn["replies1"], opn["fmt2"], opn["replies2"],
              "| bound", opn["bound"])


# ── the skill ───────────────────────────────────────────────────────────────────────────────────
def skill(runs_overview: dict) -> None:
    wf = need(SKILL, r"## Workflow\n(.*?)\n## ", "SKILL.md workflow", 1, re.S)
    steps = re.findall(r"^(\d+)\. (.*?)(?=^\d+\. |\Z)", wf, re.M | re.S)
    final = need(SKILL, r"## The final query\n(.*?)\n## ", "SKILL.md final query", 1, re.S)
    mistakes = re.findall(r"^\| (?!Mistake|---)(.+?) \| (.+?) \|$", SKILL, re.M)
    method = need(SYS_A2, r"Method:\n(.*?)\n\n", "A2 method", 1, re.S)
    a2 = dict(re.findall(r"^(\d)\. (.*?)(?=^\d\. |\Z)", method + "\n", re.M | re.S))
    coach = coach_sentences()
    act = {1: None, 2: "SEARCH", 3: "CLASS", 4: "PATHS", 5: "RUN", 6: "DESCRIBE"}
    a2step = {1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6"}
    runs = program_calls()
    names = {1: "Connect", 2: "Search", 3: "Profile the anchor class", 4: "Find the path", 5: "Run and read the warnings",
             6: "Describe an entity"}
    items = []
    for n, text in steps:
        k = int(n)
        cmd = need(text, r"`kgq\.py ([a-z]+)", f"kgq command of step {k}")
        a = act[k]
        said = [c["text"] for c in coach if re.search(r"\(steps? [^)]*\b%d\b" % k, c["text"])] if a else []
        prog = (runs[a]["call"] if a else f"the program runs kgq overview --top {runs_overview['top']} once and puts "
                f"it in the task (kgq's own default: --top {runs_overview['kgq_top']})")
        body = [f'<div class="mt-lab">SKILL.md</div><blockquote class="mt-quote">{quote_html(text)}</blockquote>',
                f'<div class="mt-lab">A2&#8217;s system prompt, step {a2step[k]}</div><blockquote class="mt-quote">'
                f'{quote_html(a2.get(a2step[k], ""))}</blockquote>',
                f'<div class="mt-lab">{"A2&#8217;s action" if a else "in A2"}</div><p>' +
                (f"<code>{esc(a)}</code>: " if a else "") + f"{cmd_html(prog)}</p>"]
        if said:
            body.append('<div class="mt-lab">what the coach says for this step</div><ul class="mt-says">' +
                        "".join(f"<li><code class=\"mt-say\">{esc(x)}</code></li>" for x in said) + "</ul>")
        items.append(f'<li><details class="mt-step"><summary><span class="mt-step-n">{k}</span> {esc(names[k])} '
                     f'<code>kgq.py {esc(cmd)}</code>' + (f' <span class="mt-arrow">→</span> <code>{esc(a)}</code>' if a else
                                                         ' <span class="mt-arrow">→</span> <span class="mt-k">in the task</span>')
                     + f'</summary>{"".join(body)}</details></li>')
    said7 = [c["text"] for c in coach if re.search(r"\(steps? [^)]*\b7\b", c["text"])]
    items.append('<li><details class="mt-step"><summary><span class="mt-step-n">7</span> The final query '
                 '<code>kgq.py run --final</code> <span class="mt-arrow">→</span> <code>FINAL</code></summary>'
                 f'<div class="mt-lab">SKILL.md</div><blockquote class="mt-quote">{quote_html(final)}</blockquote>'
                 f'<div class="mt-lab">A2&#8217;s system prompt, step 7</div><blockquote class="mt-quote">'
                 f'{quote_html(a2.get("7", ""))}</blockquote>'
                 '<div class="mt-lab">in A2</div><p>The answer rules are in the system prompt; the program declares '
                 'the prefixes a final query uses (<code>run --final</code> is not needed), and the checks may send a '
                 'FINAL back once each.</p>' +
                 ('<div class="mt-lab">what the coach says for this step</div><ul class="mt-says">' +
                  "".join(f"<li><code class=\"mt-say\">{esc(x)}</code></li>" for x in said7) + "</ul>" if said7 else "") +
                 "</details></li>")
    mist = ('<details class="mt-more"><summary>Common mistakes, as SKILL.md lists them</summary>'
            '<table class="mt-sortable"><thead><tr><th>mistake</th><th>fix</th></tr></thead><tbody>' +
            "".join(f"<tr><td>{code_html(safe(a))}</td><td>{code_html(safe(b))}</td></tr>" for a, b in mistakes) +
            "</tbody></table></details>")
    html_out = ('<div class="mt-skill" id="skill-steps"><div class="mt-skill-bar">'
                '<button type="button" class="mt-btn" data-mt-expand="skill-steps" hidden>Open all steps</button></div>'
                '<ol class="mt-steps">' + "".join(items) + "</ol>" + mist + "</div>\n")
    fragment("method_skill", html_out)


# ── the recorded episode, static (the episode player's fallback) ────────────────────────────────
def code_block(text: str, lang: str) -> str:
    """A highlighted code block in the markup pymdownx.highlight writes (Pygments escapes the text)."""
    from pygments import highlight
    from pygments.formatters import HtmlFormatter
    from pygments.lexers import get_lexer_by_name
    body = highlight(text, get_lexer_by_name(lang), HtmlFormatter(nowrap=True))
    return f'<div class="language-{lang} highlight"><pre><span></span><code>{body}</code></pre></div>'


def trace_html() -> None:
    """SHOW's A2 episode on the Atomistica question as agent_traces.jsonl keeps it (observations cut at 400
    characters by the agent, then at 900 here). Every text goes through safe(), which also hides an address the
    records cut after its @."""
    q = "cq_gq12_2"
    tr = traces(SHOW).get(("A2", q))
    if not tr:
        raise SystemExit(f"build_site_method: no A2 trace of {SHOW} on {q}")
    bench = {x["id"]: x for x in json.loads(read("data/crosskg/matwerk/test.json"))}
    out = [f'<details class="info" id="trace-a2"><summary>A recorded A2 episode: {esc(model_name(SHOW))} on '
           f'<em>{esc(safe(bench[q]["question"]))}</em></summary>']
    for st in tr:
        act = st.get("action") or "(no action)"
        arg = safe(str(st.get("arg") or "")).strip()
        qry = safe(st.get("query") or "").strip()
        obs = clip(safe(st.get("observation") or "").strip(), 900)
        out.append(f'<p><strong>Step {esc(st.get("step"))} · {esc(act)}</strong>' +
                   (f" <code>{esc(arg[:160])}</code>" if arg and act not in ("RUN", "FINAL") else "") + "</p>")
        if qry:
            out.append(code_block(qry, "sparql"))
        if obs:
            out.append(code_block(obs, "text"))
    out.append("</details>")
    fragment("method_trace", "\n".join(out) + "\n")


def check_no_mail(paths: list[Path]) -> None:
    """No e-mail address, whole or cut after its @, in anything the page shows: bsf.leak() finds nothing in any
    string of the JSON files or in any text between the tags of the fragments ("[...]@domain" is the mask)."""
    for p in paths:
        raw = p.read_text(encoding="utf-8")
        texts = (bsf.strings(json.loads(raw)) if p.suffix == ".json"
                 else (html.unescape(t) for t in re.split(r"<[^>]*>", raw)))
        for t in texts:
            left = bsf.leak(t)
            if left:
                raise SystemExit(f"build_site_method: an e-mail address survived in {p.name}: {left!r}")


# ── parameters ──────────────────────────────────────────────────────────────────────────────────
def as_published(pool: list[dict]) -> set[str]:
    """The ids of the pool's queries whose text is the maintainers' published one (general_queries.md), white space
    aside. The published texts are not in this repository, so the repair record decides (data/benchmark/
    gold_repair_v2.2.1.json, which GOLD_REPAIR_v2.2.1.md summarises): a query the repair adopted verbatim or kept
    unchanged, and a query it did not touch because it runs unchanged on v2.2.1 (as its source in pool.json says).
    The other source labels of pool.json ("repaired for v2.2.1 (...)") name the file a query was taken from, not
    whether its text differs from the published one."""
    ws = lambda t: " ".join((t or "").split())  # noqa: E731
    rep = [q for q in json.loads(read("data/benchmark/gold_repair_v2.2.1.json"))["questions"]
           if q["file"].endswith("examples.json")]
    out = set()
    for p in pool:
        hit = [q for q in rep if ws(q["gold_sparql"]) == ws(p["sparql"])]
        if len(hit) > 1:
            raise SystemExit(f"build_site_method: pool query {p['id']} matches {len(hit)} entries of the repair record")
        if hit:
            if re.match(r"Kept upstream \(= old\) unchanged|Adopted upstream verbatim", hit[0]["changes"]):
                out.add(p["id"])
        elif "runs unchanged" in p.get("source", ""):
            out.add(p["id"])
        else:
            raise SystemExit(f"build_site_method: pool query {p['id']} is neither in the repair record nor marked "
                             "as running unchanged")
    return out


def params(s: Study) -> list[dict]:
    rows = []

    def add(group, name, value, where, note=""):
        rows.append({"group": group, "name": name, "value": str(value), "where": where, "note": note})

    sp = C.SINGLE_PASS
    s5 = need(EVAL, r'"s5": _cfg\(top_k_terms=(\d+), top_k_examples=(\d+), use_examples=True, use_odp=True,\s*'
                    r'odp_retrieval="(\w+)", top_k_odp=(\d+)\)', "s5 config", None).groups()
    if (int(s5[0]), int(s5[1]), s5[2], int(s5[3])) != (sp["S5"]["top_k_terms"], sp["S5"]["top_k_examples"],
                                                         sp["S5"]["odp_retrieval"], sp["S5"]["top_k_odp"]):
        raise SystemExit("build_site_method: app/configs.py S5 differs from scripts/eval_odp_ablation.py s5")
    need(EVAL, r'"a1": dict\(tools="all", context=\("terms", "examples", "odps"\), tolerant=True,\s*'
               r'retrieval=dict\(odp_retrieval="semantic", top_k_odp=3\)\)', "a1 config")
    need(EVAL, r'"a2": dict\(tools="all", context=\("terms", "examples", "odps"\), method="skill",\s*'
               r'retrieval=dict\(odp_retrieval="semantic", top_k_odp=3\)\)', "a2 config")
    sig = inspect.signature(A.KGAgent.context).parameters
    oi = read("app/ontology_index.py")
    terms = json.loads(read("data/ontology/ontology_terms.json"))
    pool = json.loads(read("data/crosskg/matwerk/pool.json"))
    pats = json.loads(read("data/patterns/matwerk_maintainer_patterns.json"))
    g = "retrieval"
    add(g, "ontology elements per question", sp["S1"]["top_k_terms"], "app/configs.py SINGLE_PASS; scripts/eval_odp_ablation.py s1, s4, s5",
        "S1, S4, S5; the agents the same (KGAgent.context, top_k_terms=%d)" % sig["top_k_terms"].default)
    add(g, "SPARQL query examples per question", sp["S2"]["top_k_examples"], "app/configs.py; scripts/eval_odp_ablation.py s2, s4, s5",
        "S2, S4, S5; the agents the same (top_k_examples=%d)" % sig["top_k_examples"].default)
    add(g, "patterns per question", f'{sp["S3"]["top_k_odp"]}, by similarity ({sp["S3"]["odp_retrieval"]})',
        "app/configs.py _PATTERNS; scripts/eval_odp_ablation.py s3, s5, a1, a2", "S3, S5 and both agents")
    add(g, "pool of ontology elements", f"{len(terms):,} classes and properties", "data/ontology/ontology_terms.json",
        "KG_TERMS in scripts/crosskg/kg_env.sh")
    pub = as_published(pool)
    add(g, "pool of SPARQL query examples", f"{len(pool)} published example queries of the MatWerk KG",
        "data/crosskg/matwerk/pool.json; data/benchmark/gold_repair_v2.2.1.json",
        f"in the form we repaired for release v2.2.1: {len(pool) - len(pub)} differ from the published text, "
        f"{len(pub)} are as published")
    add(g, "pool of patterns", f"{len(pats)} patterns", "data/patterns/matwerk_maintainer_patterns.json",
        "ODP_CATALOG_PATH in scripts/crosskg/kg_env.sh")
    emb = need(oi, r'MODEL = "([^"]+)"\s+#\s*(\d+)-dim', "embedder", None).groups()
    has(oi, "normalize_embeddings=True", what="normalised embeddings")
    need(EVAL, r'os\.environ\.setdefault\("LLM_PROVIDER", "local"\)', "local embedder")
    add(g, "embedder", f"{emb[0]} ({emb[1]} dimensions, unit length)", "app/ontology_index.py LocalEmbedder",
        "LLM_PROVIDER=local in scripts/eval_odp_ablation.py")
    idx = need(oi, r"term_index = faiss\.(Index\w+)\(", "FAISS index")
    need(oi, r"ex_index = faiss\.(Index\w+)\(", "FAISS example index")
    add(g, "index", f"FAISS {idx}: exact inner product, which is cosine similarity on unit vectors",
        "app/ontology_index.py build_index_files", "ontology elements and examples")
    has(read("app/retriever.py"), "mat = mat / norms", "sims = (self._pattern_mat @ q.T).ravel()", what="pattern similarity")
    add(g, "pattern similarity", "cosine over the embedded catalogue, the top 3", "app/retriever.py search_patterns")
    fields = Counter(m.group(1) for t in terms for m in re.finditer(r"^(\w+): ", t["embedding_text"], re.M))
    always = {"label", "kind", "curie"}
    often = {"definition", "alt_labels", "subclass_of", "subproperty_of", "domains", "ranges"}
    if {k for k, n in fields.items() if n == len(terms)} != always or not set(fields) - always <= often | {"Example"}:
        raise SystemExit(f"build_site_method: the fields of the ontology elements' embedded text changed: {dict(fields)}")
    add(g, "text embedded per ontology element", "its label, kind and CURIE, with its definition, alternative labels, "
        "superclasses or superproperties, domains and ranges where the ontology gives them",
        "embedding_text in data/ontology/ontology_terms.json", f"{fields['definition']} of the {len(terms)} have a definition")
    has(read("scripts/crosskg/query_text.py"), 'f"question: {rec[\'question\']}"', '"classes: "', '"properties: "',
        '"variables: "', what="example embedding text")
    add(g, "text embedded per SPARQL query example", "its question, the labels of the classes and properties its "
        "query uses, and its variables", "scripts/crosskg/query_text.py embedding_text")
    import app.patterns as AP
    has(inspect.getsource(AP.pattern_retrieval_text), '"pattern_name"', '"class_label"', '"nl_synonyms"', '"description"',
        what="pattern retrieval text")
    add(g, "text embedded per pattern", "its name, its class, the competency questions and column names of its page "
        "(nl_synonyms), and its description", "app/patterns.py pattern_retrieval_text")
    dcut = need(read("app/prompts.py"), r"t\['definition'\]\[:(\d+)\]", "definition clip")
    add(g, "definition of an ontology element in the prompt", f"cut at {dcut} characters", "app/prompts.py _term_block")
    g = "prompt"
    add(g, "prompt style", need(RUN_SH, r"export PROMPT_STYLE=(\w+)", "PROMPT_STYLE"), "scripts/crosskg/run.sh, run_api.sh",
        "SYSTEM_PROMPT_V2 and SPARQL_RULES in app/prompts.py, for the agents too")
    need(RUN_API, r"export PROMPT_STYLE=v2", "PROMPT_STYLE api")
    add(g, "LIMIT instruction", "none (DEFAULT_LIMIT=%s); the answer rules instead" %
        need(EVAL, r'os\.environ\.setdefault\("DEFAULT_LIMIT", "(\d+)"\)', "DEFAULT_LIMIT"), "scripts/eval_odp_ablation.py")
    add(g, "properties read from the live graph, correction round", "off, off" if not sp["S5"]["use_live_props"]
        and not sp["S5"]["use_correction"] else "on", "app/configs.py _COMMON", "every single pass is one LLM call")
    add(g, "questions whose prompts are logged", need(RUN_SH, r'PROMPT_LOG_IDS:-([\w,]+)\}', "PROMPT_LOG_IDS").replace(",", ", "),
        "PROMPT_LOG_IDS in scripts/crosskg/run.sh, run_api.sh", "prompt_log.jsonl per model")
    g = "decoding, open models"
    add(g, "temperature", need(RUN_SH, r'TEMPERATURE="\$\{TEMPERATURE:-(\w+)\}"', "temperature"),
        "scripts/crosskg/run.sh (OLLAMA_TEMPERATURE)", "greedy")
    add(g, "seed", need(RUN_SH, r'OLLAMA_SEED="\$\{SEED:-(\d+)\}"', "seed"), "scripts/crosskg/run.sh (OLLAMA_SEED)")
    ctx = int(need(RUN_SH, r"OLLAMA_NUM_CTX:-(\d+)", "num_ctx"))
    predict = int(need(RUN_SH, r"OLLAMA_NUM_PREDICT:-(\d+)", "num_predict"))
    add(g, "context window", f"{ctx:,} tokens", "scripts/crosskg/run.sh (OLLAMA_NUM_CTX)")
    add(g, "output tokens per reply", f"at most {predict:,}",
        "scripts/crosskg/run.sh (OLLAMA_NUM_PREDICT)", "reasoning tokens count towards it")
    lo, off = need(RUN_SH, r'if \[\[ "\$m" == gpt-oss\* \]\]; then echo (\w+); else echo (\w+); fi', "think_for", None).groups()
    has(RUN_SH, '== *" thinking "*', what="thinking capability test")
    add(g, "reasoning", f'off ("{off}") for a model whose Ollama capabilities include thinking; gpt-oss at its '
        f'lowest effort ("{lo}"), as its reasoning cannot be switched off; no setting for a model without thinking',
        "think_for in scripts/crosskg/run.sh (THINK=auto)", "sent as Ollama's think option (app/rag.py, OLLAMA_THINK)")
    add(g, "time limit per LLM call", need(RUN_SH, r'LLM_TIMEOUT="\$\{LLM_TIMEOUT:-(\w+)\}"', "LLM_TIMEOUT"),
        "scripts/crosskg/run.sh (LLM_TIMEOUT)")
    has(RUN_SH, "Run one chain per\n# GPU", what="one chain per GPU")
    add(g, "server", "Ollama; one server, on one GPU, per chain of models", "scripts/crosskg/run.sh")
    g = "decoding, Claude"
    add(g, "effort", need(RUN_API, r'ANTHROPIC_EFFORT="\$\{ANTHROPIC_EFFORT:-(\w+)\}"', "effort"),
        "scripts/crosskg/run_api.sh (ANTHROPIC_EFFORT)", "adaptive thinking; no sampling parameters are sent")
    max_tok = int(need(RUN_API, r"ANTHROPIC_MAX_TOKENS:-(\d+)", "max_tokens"))
    api_to = need(RUN_API, r"LLM_TIMEOUT:-(\d+)", "api timeout")
    add(g, "output tokens per reply", f"at most {max_tok:,}",
        "scripts/crosskg/run_api.sh (ANTHROPIC_MAX_TOKENS)", "thinking counts towards it")
    add(g, "prompt caching", need(RUN_API, r"export ANTHROPIC_CACHE=(\w+)", "cache") + ": the turns of an agent episode",
        "scripts/crosskg/run_api.sh; app/rag.py _chat_anthropic", "a single-pass prompt is sent once and not cached")
    has(read("app/rag.py"), "no fallback model is used", what="no fallback model")
    add(g, "replies per call", "one; no fallback model, so every answer is Claude's own", "app/rag.py _chat_anthropic")
    add(g, "time limit per LLM call", f"{api_to} s", "scripts/crosskg/run_api.sh")
    g = "agents"
    maxs = need(RUN_SH, r'MAX_STEPS="\$\{MAX_STEPS:-(\d+)\}"', "MAX_STEPS")
    has(REACT, "for step in range(1, max_steps + 2):", what="final request")
    add(g, "replies per episode", f"at most {maxs} with an action, then one request for the final query",
        "MAX_STEPS in scripts/crosskg/run.sh; app/agent.py _answer_react")
    has(REACT, 'if query and (action == "FINAL" or step > max_steps):', "final = final or last_rows_run or last_run",
        what="the answer of an episode that ends without writing FINAL")
    add(g, "answer of an episode that ends without writing FINAL", "the query of its last reply, not run; when that "
        "reply holds none, the last query that returned rows, else the last query run", "app/agent.py _answer_react")
    add(g, "observation length", f"cut at {A.MAX_OBS_CHARS:,} characters", "app/agent.py MAX_OBS_CHARS")
    rc = program_calls()
    for a in ACTIONS:
        add(g, f"{a}", rc[a]["call"], "app/agent.py KGAgent.act; kgq.py", "; ".join(rc[a]["limits"]))
    add(g, "schema overview", f"kgq overview --top {rc['_overview']['top']}", "app/agent.py KGAgent.overview")
    tries = need(inspect.getsource(A.KGAgent._kgq), r"for attempt in range\((\d+)\)", "tool tries")
    wait = need(inspect.getsource(A.KGAgent._kgq), r"time\.sleep\((\d+) \* \(attempt \+ 1\)\)", "tool wait")
    add(g, "tool call lost to the endpoint", f"{tries} tries, {wait} and {2 * int(wait)} s apart; then the episode is "
        "discarded and run again", "app/agent.py KGAgent._kgq")
    has(RUN_SH, "--lenient-skips", what="lenient skips")
    has(EVAL, "accept a class profile / path search in which kgq skipped", what="lenient skips help")
    add(g, "a profile or path search with a section kgq skipped after its own timeout in all three attempts",
        "accepted as it is; without the flag the episode is discarded and run again",
        "--lenient-skips in scripts/crosskg/run.sh; scripts/eval_odp_ablation.py")
    add(g, "parser", "tolerant in both agents: native tool calls, actions without a colon, unfenced queries",
        "a1 tolerant=True in scripts/eval_odp_ablation.py; method skill in app/agent.py")
    add(g, "A2's aids", ", ".join(A.AIDS), "app/agent.py AIDS", "all on in A2, all off in A1")
    clips = need(REACT, r'"arg": arg\[:(\d+)\], "query": query\[:(\d+)\]', "trace clip", None).groups()
    ob = need(REACT, r'trace\[-1\]\["observation"\] = obs\[:(\d+)\]', "trace observation clip")
    add(g, "what the records keep of a step", f"argument {clips[0]}, query {int(clips[1]):,}, observation {ob} characters",
        "app/agent.py _answer_react (agent_traces.jsonl)", "prompt_log.jsonl keeps the full texts")
    g = "execution and scoring"
    ex = inspect.getsource(SQ.execute_sparql)
    rq = inspect.getsource(SQ.run_query)
    q_to = float(need(ex, r"httpx\.Client\(timeout=([\d.]+)", "query timeout"))
    q_tries = need(rq, r"tries: int = (\d+)", "tries")
    q_wait = int(need(rq, r"time\.sleep\((\d+) \* \(attempt \+ 1\)\)", "wait"))
    rs = read("scripts/crosskg/rescore.py")
    limit_s = float(need(rs, r"LIMIT_S = ([\d.]+)", "LIMIT_S"))
    get_max = need(ex, r"len\(query\) > (\d+)", "GET limit")
    add(g, "time limit per query", f"{q_to:.0f} s", "app/sparql.py execute_sparql", "predicted and gold queries")
    add(g, "query lost to the endpoint", f"{q_tries} tries, {q_wait} and {2 * q_wait} s apart; then the record is an "
        "error and runs again", "app/sparql.py run_query")
    add(g, "a query that timed out", "run once more on the idle endpoint; if it times out again it scores 0 and is "
        f"charged {limit_s:.0f} s", "scripts/crosskg/rescore.py --timeouts")
    shown = [x for x in ("rdf", "rdfs", "owl", "xsd", "obo", "nfdi", "mwo") if x in SQ._STANDARD_PREFIXES]
    add(g, "prefixes added when undeclared", f"{len(SQ._STANDARD_PREFIXES)} fixed prefixes ({', '.join(shown)}, …)",
        "app/sparql.py _STANDARD_PREFIXES", "the agents' final query also gets the overview's prefixes")
    add(g, "GET or POST", f"GET up to {int(get_max):,} characters, then POST", "app/sparql.py execute_sparql")
    has(inspect.getsource(mt.load), 'r.get("gold_rows", 1) == 0', what="empty gold rule")
    empty_gold = sum(1 for q in json.loads(read("data/crosskg/matwerk/test.json")) if q.get("gold_rows", 1) == 0)
    add(g, "a gold query that returns nothing", "not a question: left out", "scripts/crosskg/matwerk_tables.py load",
        f"{empty_gold} of the {s.nq} questions" if empty_gold else f"none of the {s.nq} questions")
    has(inspect.getsource(mt.load), 'ex > 120', '"exec_seconds": 120.0', what="timeout charge in load")
    add(g, "metrics", "value F1 (f1_values), row F1 (f1), precision and recall of each", "scripts/eval_odp_ablation.py "
        "answer_values, answer_prf")
    g = "statistics"
    bc, pt = inspect.getsource(mt.boot_ci), inspect.getsource(mt.perm_test)
    add(g, "resamples", f"{mt.REPS:,}", "scripts/crosskg/matwerk_tables.py REPS", "bootstrap and permutation test")
    add(g, "random seeds", f'{inspect.signature(mt.boot_ci).parameters["seed"].default} (bootstrap), '
        f'{inspect.signature(mt.perm_test).parameters["seed"].default} (permutation test)', "matwerk_tables.py boot_ci, perm_test")
    p_lo, p_hi = need(bc, r"np\.percentile\(m, ([\d.]+)\)\), float\(np\.percentile\(m, ([\d.]+)\)", "CI percentiles", None).groups()
    add(g, "confidence interval", f"95%: the {p_lo} and {p_hi} percentiles of the resampled means",
        "matwerk_tables.py boot_ci", "over questions")
    tol = need(pt, r"abs\(obs\) - ([\de.-]+)\)", "tolerance")
    add(g, "permutation test", "paired sign flips over questions, two-sided, +1 in numerator and denominator",
        "matwerk_tables.py perm_test", f"tolerance {tol}")
    add(g, "Holm's correction", f"over the {len(mt.TESTS)} value-F1 tests", "matwerk_tables.py TESTS, table_tests")
    add(g, "cell inclusion", f"at least {mt.MIN_SHARE:.0%} of the questions", "matwerk_tables.py MIN_SHARE",
        f"every cell holds all {s.nq}")
    add(g, "questions", f"{s.nq}", "data/crosskg/matwerk/test.json")
    add(g, "unit of the per-question score", "the mean over the included open models", "matwerk_tables.py Study.pq")
    g = "cost"
    has(EVAL, "plain = max(0, in_tok - cache_read - cache_write)",
        "(plain * pin + cache_read * cr + cache_write * cw + out_tok * pout) / 1e6", what="cost formula")
    for m, name in (("claude-opus-5-5", "Claude Opus 5.5"), (FABLE, FABLE_NAME + " (after the paper)")):
        llm = "anthropic|" + m
        pr = [float(x) for x in need(EVAL, r'"%s":\s*\(([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)\)' % re.escape(llm),
                                     f"price {llm}", None).groups()]
        recs = list(records(m).values())
        same = sum(1 for r in recs if abs(r.get("cost_usd", -1) - round(
            (max(0, int(r.get("input_tokens") or 0) - int(r.get("cache_read_tokens") or 0)
                 - int(r.get("cache_write_tokens") or 0)) * pr[0] + int(r.get("cache_read_tokens") or 0) * pr[2]
             + int(r.get("cache_write_tokens") or 0) * pr[3] + int(r.get("output_tokens") or 0) * pr[1]) / 1e6, 6)) < 1e-6)
        add(g, f"price of {name}", f"input {pr[0]:.2f}, output {pr[1]:.2f}, cache read {pr[2]:.2f}, cache write "
            f"{pr[3]:.2f} USD per million tokens", "scripts/eval_odp_ablation.py PRICING",
            f"the formula with these prices gives the recorded cost of {same} of the {len(recs)} records")
    add(g, "open models", "0 (run locally)", "scripts/eval_odp_ablation.py cost_usd")
    return rows


def params_html(rows: list[dict]) -> None:
    groups = []
    for r in rows:
        if r["group"] not in groups:
            groups.append(r["group"])
    body = []
    for gname in groups:
        body.append(f'<tr class="mt-group"><th colspan="3" scope="colgroup">{esc(gname)}</th></tr>')
        for r in rows:
            if r["group"] == gname:
                note = f'<div class="mt-pnote">{cmd_html(r["note"])}</div>' if r["note"] else ""
                body.append(f'<tr data-group="{esc(gname)}"><td>{esc(r["name"])}</td><td>{cmd_html(r["value"])}{note}</td>'
                            f'<td>{where_html(r["where"])}</td></tr>')
    out = ('<div class="mt-params" id="parameters-table">'
           '<div class="mt-filter" hidden><label for="mt-param-filter">Filter</label>'
           '<input type="search" id="mt-param-filter" placeholder="e.g. timeout, seed, patterns" autocomplete="off">'
           '<span class="mt-count" aria-live="polite"></span></div>'
           '<div class="wide-table"><table class="mt-ptable mt-stack"><thead><tr><th>parameter</th><th>value</th>'
           '<th>set in</th></tr></thead><tbody>' + "".join(body) + "</tbody></table></div></div>\n")
    fragment("method_params", out)


# ── main ────────────────────────────────────────────────────────────────────────────────────────
def write_json(name: str, obj) -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    (DATA / name).write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="also print the numbers the page quotes")
    a = ap.parse_args()
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure:
        reconfigure(encoding="utf-8")
    FIG.mkdir(parents=True, exist_ok=True)
    s = Study(RES)
    if not s.nq:
        print(f"no records under {RES}", file=sys.stderr)
        return 1
    prompts, steps = prompts_data(a.check)
    sizes = {"prompts.json": write_json("prompts.json", prompts)}
    acts = action_cards(s, steps, a.check)
    sizes["actions.json"] = write_json("actions.json", acts)
    aids(s, steps, a.check)
    skill(acts["overview"])
    trace_html()
    rows = params(s)
    params_html(rows)
    sizes["params.json"] = write_json("params.json", rows)
    frags = ("method_actions", "method_action_cards", "method_aids", "method_skill", "method_trace", "method_params")
    check_no_mail([DATA / k for k in sizes] + [FIG / (n + ".html") for n in frags])
    for k, v in sizes.items():
        print(f"wrote docs/assets/data/method/{k} ({v / 1024:.0f} KiB)")
    for n in frags:
        print(f"wrote docs/assets/fig/{n}.html ({(FIG / (n + '.html')).stat().st_size / 1024:.0f} KiB)")
    if a.check:
        print(f"parameters: {len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
