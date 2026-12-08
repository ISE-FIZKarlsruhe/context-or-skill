#!/usr/bin/env python3
"""
build_site_ablation.py — the figures and tables of the site's page on the action ablation (docs/ablation.md):
which actions the two agents use, which ones their answers depend on, what the skill-guided agent's aids add,
and where the terms of their final queries come from.

    python scripts/build_site_ablation.py         # --root results/action_ablation --paper results/crosskg_v2

It writes docs/assets/fig/abl_*.html and docs/assets/tab/abl_*.md, which the page includes, and prints what
it found. Every fragment the page includes is always written: while the ablation's records are missing or too
thin for a figure or table, its fragment says which records it needs. When scripts/crosskg/run_action_ablation.sh
has written results/action_ablation/matwerk/test/<model>/ (copy the folders here and rescore them where the pinned
snapshot answers), run the builder again and the page fills in.

Numbers: the records, the inclusion rules, the contrasts and Holm's correction are those of
scripts/crosskg/action_tables.py, and the permutation test and the bootstrap CI those of matwerk_tables.py, so
every number on the page is a number of action_tables' tables. The HTML, the colours, the themes and the
reading aids (tooltips from the data table's columns, hover and legend selections, notes on how each figure is
computed) are those of scripts/build_site_figures.py; the texts of the design tabs are produced by app/agent.py
itself, in scripted episodes that need neither a model nor an endpoint.

Figures (abl_*.html)
  usage       share of the full agents' episodes that use each action, and calls per episode, per class
  assoc       value F1 of the episodes that use an action and of those that do not (paper records)
  forest      Δ value F1 (variant − full agent) per variant, A1 and A2, 95% CI, Holm's correction
  class       the same Δ per complexity class          model    per model
  matrix      per question and variant: Δ, and the questions that depend on an action
  provenance  where the IRIs of the final queries come from
  rebuild     how often a RUN the model wrote does the work of a removed action
  ladder      A2's aids taken apart, from A2 down to A1
Tables (abl_*.md)
  status      which records the page is built from      variants, components   the configurations
  design      what the model sees in each variant        aids                   ... in each step from A1 to A2
  effects     the variant tests                          contrasts              the tests of A2's aids
  matrix_counts  questions that depend on each action    params                 the statistics' parameters
  probes      what the model's own RUN queries explore   budget                 numbers of the paper's runs
                                                                                that the page's outlook uses
"""
from __future__ import annotations

import argparse
import difflib
import html
import inspect
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "scripts", ROOT / "scripts" / "crosskg"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import action_tables as at  # noqa: E402
import build_site_figures as bsf  # noqa: E402  (its main() is guarded)
from matwerk_tables import (API, CLASSES, MIN_SHARE, NAME, OPEN, REPS, boot_ci, delta, f1,  # noqa: E402
                            pcell, perm_test, secs)

M = bsf.M
AGENT_ORDER = list(at.AGENTS.values())                      # "A1 LLM-guided", "A2 skill-guided"
SHORT = {"nosearch": "SEARCH", "noclass": "CLASS", "nopaths": "PATHS", "nodescribe": "DESCRIBE", "norun": "RUN",
         "noclasspaths": "CLASS + PATHS", "nostructure": "CLASS + PATHS + DESCRIBE", "runonly": "all but RUN"}
MAX_STEPS = 10           # replies with an action per episode (run.sh MAX_STEPS); one more asks for the final query
STEPS_WORD = {10: "ten"}.get(MAX_STEPS, str(MAX_STEPS))      # as the page writes it
SIG = 0.05               # significance level of Holm's adjusted p
LADDER_SHOW = ["a2", "a2_nochecks", "a2_nocoach", "a2_method", "a1_obs", "a1"]     # top to bottom
AIDS = {"a1": ("free", "–", "–", "–"), "a1_obs": ("free", "yes", "–", "–"), "a2_method": ("skill", "yes", "–", "–"),
        "a2_nocoach": ("skill", "yes", "–", "yes"), "a2_nochecks": ("skill", "yes", "yes", "–"),
        "a2": ("skill", "yes", "yes", "yes")}                 # method, observations, coach, checks (table 3)
SRC = ["schema overview", "overview and context", "retrieved context", "an action", "nowhere"]
# diverging scale of a difference (palette.md: blue <-> red, gray midpoint; validated in both modes)
DIV = {"light": {"neg": "#ec4647", "mid": "#efefef", "pos": "#257de0"},
       "dark": {"neg": "#eb6263", "mid": "#383838", "pos": "#338ced"}}
# provenance: the site's single-pass blue for the retrieved context, its agent orange for an action, its gray
# for nowhere; categorical slots 3 and 4 (aqua, yellow) for the overview and for both
SRC_EXTRA = {"light": ("#00b894", "#f2a600"), "dark": ("#00a888", "#d28e05")}
NOTE_STYLE = ("border:1px dashed var(--cos-rule-strong);border-radius:4px;padding:0.8em 1.1em;margin:0.1em 0 0.3em;"
              "font-family:var(--cos-sans);font-size:0.74rem;line-height:1.55;color:var(--cos-ink-2)")
SEED_P = inspect.signature(perm_test).parameters["seed"].default
SEED_B = inspect.signature(boot_ci).parameters["seed"].default


# ── small helpers ───────────────────────────────────────────────────────────────────────────────
def mode(T: dict) -> str:
    return "light" if T is bsf.THEMES["light"] else "dark"


def names(ms) -> str:
    return ", ".join(NAME.get(m, m) for m in ms)


def rnd(x, k: int = 1):
    return None if x is None else round(float(x), k) + 0.0


def kilo(x):
    """Tokens in thousands, as the other pages give them."""
    return None if x is None else x / 1000


def mean(xs):
    xs = [float(x) for x in xs]
    return float(np.mean(xs)) if xs else None


def cls_label(s: at.Runs, g: str) -> str:
    return f"all ({s.nq})" if g == "all" else f"{g} ({len(s.groups.get(g, []))})"


def and_join(xs) -> str:
    xs = list(xs)
    return " and ".join(xs) if len(xs) < 3 else ", ".join(xs[:-1]) + " and " + xs[-1]


def removed(v: str) -> str:
    return and_join(x for x in at.ACTIONS if x in at.REMOVED.get(v, set()))


def short_label(c: str) -> str:
    """A configuration's label inside its agent's panel: 'without SEARCH', or the component's label."""
    a, _, v = c.partition("_")
    return at.VARIANTS.get(v) or at.COMPONENTS.get(c) or at.label(c)


def ag1(an: str) -> str:
    return an.split()[0]                                       # "A1 LLM-guided" -> "A1"


def cfg_order(configs) -> list[str]:
    out = []
    for a in at.AGENTS:
        out += [a] + [f"{a}_{v}" for v in at.VARIANTS] + [c for c in at.COMPONENTS if c.startswith(a + "_")]
    return [c for c in out if c in configs] + sorted(c for c in configs if c not in out)


def rel(p: Path) -> str:
    """The path as the page shows it: relative to the repository; outside it, the folder's name only, so that no
    path of this machine reaches the site."""
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(p).resolve().name


def ci_to(lo, hi) -> str:
    """A CI of a difference: '−12.3 to −4.5' (an en dash between two signed numbers would read as a minus)."""
    return "–" if lo is None or hi is None else f"{delta(lo)} to {delta(hi)}"


def cross(*params: str) -> dict:
    """Opacity of a heatmap's cells: full in the row and the column of the cell under the pointer."""
    return {"condition": {"test": {"or": [{"param": p} for p in params]}, "value": 1}, "value": 0.3}


def ring(T: dict, *params: str) -> dict:
    """An ink outline on the cells every param selects (nothing while the pointer is elsewhere)."""
    test = {"and": [{"param": p, "empty": False} for p in params]} if len(params) > 1 else \
        {"param": params[0], "empty": False}
    return {"condition": {"test": test, "value": T["ink"]}, "value": T["surface"]}


def tips(cols: list[tuple], skip: tuple = (), extra: list[tuple] = ()) -> list[dict]:
    """The tooltip: the heading `head`, the columns of the data table (bar those named in `skip`), then
    `extra` columns that the data table leaves out."""
    return bsf.tip(list(extra) + [c for c in cols if c[0] not in skip])


def write_pending(name: str, caption: str, needs: str, notes: list[str] | None = None) -> None:
    """A figure whose records are missing: what it needs, the caption of what it will show, and how it is
    computed."""
    how = ""
    if notes:
        how = ('<details class="fig-how"><summary>How it is computed</summary><ul>'
               + "".join(f"<li>{n}</li>" for n in notes) + "</ul></details>\n")
    out = (f'<figure class="fig" id="fig-{name}">\n'
           f'<div class="fig-pending" style="{NOTE_STYLE}"><b>Not computed yet.</b> {needs}</div>\n'
           f'<figcaption>{caption}</figcaption>\n'
           f'{how}'
           f'</figure>\n')
    (bsf.FIG / f"{name}.html").write_text(out, encoding="utf-8")


def tab_pending(name: str, needs: str) -> None:
    bsf.write_tab(name, f"*Not computed yet. {needs}*")


# ── how the figures are computed (the notes under each figure) ──────────────────────────────────
def tex_int(n: int) -> str:
    return f"{n:,}".replace(",", "{,}")


N_ACTIONS = ("<b>Actions</b>: " + "; ".join(f"<code>{a}</code> {bsf.DOES[a]}" for a in at.ACTIONS)
             + "; <code>FINAL</code> ends the episode with the answer query and is never removed.")
N_CLASS = ("<b>Complexity class</b> of the gold query: aggregation if it counts, groups, or orders and cuts the "
           "result; otherwise one-hop, two-hop or multi-hop by the number of non-type edges from the node the label "
           "filter constrains to the answer (1, 2, or 3 to 5).")
N_PAPER = ("<b>Records</b>: the full agents of the paper's runs (<code>results/crosskg_v2</code>), with kgq's SEARCH "
           "before its fix of 2026-11-28.")
N_ABL = ("<b>Records</b>: the action ablation (<code>results/action_ablation</code>): the full agents run again with "
         "the current code, and every variant in the same run, on the paper's 56 test questions.")
N_OWN = ("<b>Own calls</b>: the calls the model wrote; A2's runs of a final query the model never ran (one of its "
         "checks) are not counted.")
N_DELTA = ("<b>Δ value F1</b>: " + M(r"\bar F_x(q) = \tfrac{1}{|M|} \textstyle\sum_{m \in M} F_{m,x}(q)")
           + " is the mean value F1 of the included open models " + M("M") + " in configuration " + M("x")
           + " on question " + M("q") + "; for a variant " + M("x") + " of the full agent " + M("y") + ", "
           + M(r"d_q = \bar F_x(q) - \bar F_y(q)") + " and " + M(r"\Delta = \tfrac{1}{n} \textstyle\sum_q d_q")
           + ", over the " + M("n") + " questions every included model has in both cells. Below 0, the agent loses "
           "without the action.")
N_CI_D = (f"<b>95% CI of Δ</b>: percentile bootstrap: {REPS:,} resamples of the " + M("n") + " differences "
          + M("d_q") + f" with replacement (numpy seed {SEED_B}); the interval runs from the 2.5th to the 97.5th "
          "percentile of the resampled means. It covers the sampling of questions, not the variation between runs.")
N_CI_F = (f"<b>95% CI</b>: the same bootstrap ({REPS:,} resamples of the questions, seed {SEED_B}) on "
          + M(r"\bar F_x(q)") + " instead of " + M("d_q") + ".")
N_TEST_D = (f"<b>p</b>: paired sign-flip permutation test, two-sided. Each of {REPS:,} resamples " + M("r")
            + f" (numpy seed {SEED_P}) gives every " + M("d_q") + " an independent random sign "
            + M(r"s^{(r)}_q = \pm 1") + ", "
            + M(r"\Delta^{(r)} = \tfrac{1}{n} \textstyle\sum_q s^{(r)}_q\, d_q") + ", and "
            + M(r"p = \bigl(1 + \#\{\,r : |\Delta^{(r)}| \ge |\Delta| - 10^{-9}\,\}\bigr) \,/\, " + tex_int(REPS + 1))
            + "; if every " + M("d_q") + " is 0, " + M("p = 1") + ".")
N_MEAN_F = ("<b>Mean</b>: each question's value F1 is averaged over the included open models " + M("M") + ", "
            + M(r"\bar F_x(q) = \tfrac{1}{|M|} \textstyle\sum_{m \in M} F_{m,x}(q)") + ", and then over the "
            + M("n") + " questions all of them have.")
N_ROW_D = ("<b>Δ row F1</b>: the same difference on row F1, which applies the formula of value F1 to the sets of "
           "rows, a row being the tuple of its values, so every extra or missing column costs.")
N_REFUSED = ("<b>Refused</b>: replies per episode spent on a removed action. The program runs nothing, the reply "
             f"counts against the {STEPS_WORD}, and the record counts it in <code>blocked_actions</code>, not in "
             "<code>tool_calls</code>.")


def n_holm(m: int, what: str, planned: bool = False) -> str:
    """planned: no test is computed yet, and m is the number the default run will give."""
    return (f"<b>Holm's correction</b> over the {m} {what}{' of the default run' if planned else ''}: with the p "
            "values sorted, "
            + M(r"p_{(1)} \le \dots \le p_{(" + str(m) + ")}") + ", the adjusted value is "
            + M(r"\tilde p_{(i)} = \max_{j \le i} \min\{1,\ (" + str(m + 1) + r" - j)\, p_{(j)}\}")
            + "; a difference is significant if " + M(r"\tilde p < " + str(SIG)) + ".")


def n_incl(nq: int) -> str:
    need = f" ({int(np.ceil(MIN_SHARE * nq))} of {nq})" if nq else ""
    return (f"<b>Models included</b>: an open model enters a comparison if each of its cells holds at least "
            f"{MIN_SHARE:.0%} of the questions{need}, after error records and questions whose gold query returns "
            f"nothing are left out. Only the {len(OPEN)} open models enter the means and tests; "
            f"{and_join(NAME[m] for m in API)} and any other model are shown per model only.")


# ── what the records hold ───────────────────────────────────────────────────────────────────────
def so_far(s: at.Runs, cfgs) -> str:
    """'a1_nosearch: Qwen3.5 27B 30, ...' for the cells that exist (what a pending figure has so far)."""
    bits = [f"{c} " + ", ".join(f"{NAME.get(m, m)} {len(s.recs(m, c))}" for m in s.models if s.recs(m, c))
            for c in cfg_order(cfgs) if any(s.recs(m, c) for m in s.models)]
    return ("Questions per model so far: " + "; ".join(bits) + ".") if bits else ""


def needs_text(s: at.Runs, root: Path, what: str, cfgs=()) -> str:
    where = f"<code>{html.escape(rel(root))}/matwerk/test/&lt;model&gt;/eval_raw.json</code>"
    if not s.nq:
        return f"It needs {what}, in {where}; there are no records of the action ablation there yet."
    extra = so_far(s, cfgs)
    return (f"It needs {what}, in {where}. A model enters a comparison when each configuration it needs holds at "
            f"least {MIN_SHARE:.0%} of the {s.nq} questions." + (f" {html.escape(extra)}" if extra else ""))


def tab_status(s: at.Runs, root: Path, paper: at.Runs, paper_root: Path) -> None:
    pre = (f"The sections *How the full agents use the actions* and *What to build next* are computed from the paper's "
           f"records (`{rel(paper_root)}`: {len(paper.open)} open models, "
           f"{sum(len(paper.recs(m, a)) for m in paper.open for a in at.AGENTS)} episodes of the two full agents).")
    if not s.nq:
        bsf.write_tab("abl_status", pre + f" The results of the ablation are computed from `{rel(root)}`, which holds "
                      "no records yet: each figure and table under *Results* says which records it needs, and fills in "
                      "when `scripts/build_site_ablation.py` runs on them.")
        return
    cfgs = cfg_order(s.configs)
    eps = sum(len(s.recs(m, c)) for m in s.models for c in s.configs)
    # every model of the ablation runs every configuration, so a cell without a single valid record is a gap too
    thin = [(m, c, len(s.recs(m, c))) for c in cfgs for m in s.models if not s.complete(m, c)]
    out = [pre + f" The results of the ablation are computed from `{rel(root)}`: {eps} episodes of {len(s.models)} "
           f"models ({names(s.models)}) in {len(cfgs)} configurations."]
    if thin:
        shown = "; ".join(f"{NAME.get(m, m)} in `{c}` ({n})" for m, c, n in thin[:8])
        out[0] += (f" Cells with fewer than {MIN_SHARE:.0%} of the {s.nq} questions enter no mean and no test yet: "
                   + shown + (f"; and {len(thin) - 8} more" if len(thin) > 8 else "") + ".")
    else:
        out[0] += f" Every cell holds at least {MIN_SHARE:.0%} of the {s.nq} questions."
    out += ["", '??? info "Questions per model and configuration"', "",
            "    | configuration | " + " | ".join(NAME.get(m, m) for m in s.models) + " |",
            "    |---|" + "---:|" * len(s.models)]
    for c in cfgs:
        cells = []
        for m in s.models:
            n = len(s.recs(m, c))
            cells.append("–" if not n else str(n) if s.complete(m, c) else f"*{n}*")
        out.append(f"    | {at.label(c)} (`{c}`) | " + " | ".join(cells) + " |")
    out += ["", f"    In italics: fewer than {MIN_SHARE:.0%} of the questions."]
    bsf.write_tab("abl_status", "\n".join(out))


def report(s: at.Runs, root: Path, tag: str) -> None:
    if not s.nq:
        print(f"{tag} ({rel(root)}): no A1/A2 records")
        return
    eps = sum(len(s.recs(m, c)) for m in s.models for c in s.configs)
    print(f"{tag} ({rel(root)}): {len(s.models)} models ({names(s.models)}), {len(s.configs)} configurations, "
          f"{eps} episodes, {s.nq} questions")
    for c in cfg_order(s.configs):
        have = [m for m in s.models if s.recs(m, c)]
        full = [m for m in have if s.complete(m, c)]
        print(f"   {c:15} {len(have)} models, {len(full)} complete, "
              f"{sum(len(s.recs(m, c)) for m in have)} episodes")


# ── what the agents use now (the paper's records) ──────────────────────────────────────────────
HEAD_ROW = {"labelAngle": 0, "labelOrient": "top", "labelAnchor": "start", "labelAlign": "left", "labelPadding": 8,
            "labelFontSize": 13}
# left-aligned: Vega-Lite sizes a right-aligned row header at twice its text, which leaves a gap
HEAD_LEFT = {"labelAngle": 0, "labelOrient": "left", "labelAlign": "left", "labelBaseline": "middle",
             "labelPadding": 10, "labelFontWeight": 400, "labelFontSize": 12}
# rect marks of the heatmaps keep the cells whose value is missing (drawn in the surface colour, with their
# tooltip), which Vega-Lite's default would filter out
RECT = {"type": "rect", "invalid": None}


def fig_usage(s: at.Runs, paper_root: Path) -> None:
    name = "abl_usage"
    rows, raw = [], {}               # raw: the unrounded share and calls, so the caption rounds once, as the cells
    for a, an in at.AGENTS.items():
        ms = s.included([a]) if a in s.configs else []
        if not ms:
            continue
        for g in CLASSES + ["all"]:
            eps = s.episodes(a, list(s.cats) if g == "all" else s.groups.get(g, []))
            if not eps:
                continue
            rep = mean(float(r.get("steps") or 0) for r in eps)
            for x in at.ACTIONS:
                calls = [at.own_calls(r, x) for r in eps]
                share, per = 100 * float(np.mean([c > 0 for c in calls])), float(np.mean(calls))
                raw[(an, x, cls_label(s, g))] = (share, per)
                rows.append({"agent": an, "action": x, "cls": cls_label(s, g), "head": f"{an} · {x} · {cls_label(s, g)}",
                             "does": bsf.DOES[x], "share": rnd(share), "calls": rnd(per, 2),
                             "lab": f"{share:.0f}%\n{per:.1f}", "replies": rnd(rep), "episodes": len(eps),
                             "models": names(ms)})
    cols = [("agent", "agent"), ("action", "action"), ("cls", "class (questions)"),
            ("share", "episodes that call it (%)", ".1f"), ("calls", "own calls per episode", ".2f"),
            ("replies", "replies per episode", ".1f"), ("episodes", "episodes"), ("models", "models")]
    what = ("How the full agents use the actions, per complexity class of the gold query (number of questions): the "
            "colour and the upper number are the share of the agent's episodes that call the action at least once, "
            "the lower number the model's own calls of it per episode; the more a cell stands out from the background, "
            "the higher the share.")
    notes = ["<b>Marks</b>: a cell per action and class; colour (blue ramp from 0 to 100%) and upper number, the share "
             "of the episodes with at least one call; lower number, the mean number of calls per episode.",
             N_ACTIONS, N_OWN, N_CLASS, bsf.N_EPISODE, N_PAPER, bsf.N_SETUP]
    if not rows:
        write_pending(name, what, needs_text(s, paper_root, "the records of A1 and A2 of the paper's runs"), notes)
        return
    allc = cls_label(s, "all")
    bits = []
    for a, an in at.AGENTS.items():
        us = [(x, *raw[(an, x, allc)]) for x in at.ACTIONS if (an, x, allc) in raw]
        if us:
            bits.append(f"{ag1(an)} calls " + and_join(
                f"{x} in {sh:.0f}% of its episodes ({pe:.1f} per episode)" if i == 0 else
                f"{x} in {sh:.0f}% ({pe:.1f})" for i, (x, sh, pe) in enumerate(us)))
    ms_n = len(s.included(["a1"]) if "a1" in s.configs else s.included(["a2"]))
    caption = (what + f" The paper's runs, {ms_n} open models." + (" Over all questions, " + "; ".join(bits) + "."
                                                                  if bits else ""))
    order = [cls_label(s, g) for g in CLASSES + ["all"]]
    tt = tips(cols, skip=("agent", "action", "cls"), extra=[("does", "what it does")])

    def build(T):
        x = {"field": "cls", "type": "nominal", "sort": order, "title": None, "scale": {"paddingInner": 0.1},
             "axis": {"orient": "top", "labelAngle": 0, "domain": False, "ticks": False, "labelPadding": 6}}
        y = {"field": "action", "type": "nominal", "sort": at.ACTIONS, "title": None, "scale": {"paddingInner": 0.1},
             "axis": {"domain": False, "ticks": False, "labelFontWeight": 600, "labelPadding": 6}}
        both = cross("ha", "hc")
        return {"data": {"values": rows},
                "facet": {"row": {"field": "agent", "type": "nominal", "sort": AGENT_ORDER, "title": None,
                                  "header": HEAD_ROW}},
                "spec": {"width": {"step": 88}, "height": {"step": 48}, "layer": [
                    {"params": [bsf.p_hover("action", name="ha"), bsf.p_hover("cls", name="hc")],
                     "mark": {**RECT, "cornerRadius": 3, "strokeWidth": 2},
                     "encoding": {"x": x, "y": y, "tooltip": tt, "opacity": both, "stroke": ring(T, "ha", "hc"),
                                  "color": {"field": "share", "type": "quantitative",
                                            "title": ["episodes that", "call it (%)"],
                                            "scale": {"domain": [0, 100], "range": T["ramp"]},
                                            "legend": {"orient": "right", "gradientLength": 160,
                                                       "direction": "vertical"}}}},
                    {"mark": {"type": "text", "fontSize": 12, "lineBreak": "\n", "lineHeight": 15},
                     "encoding": {"x": x, "y": y, "text": {"field": "lab"}, "opacity": both, "tooltip": tt,
                                  "color": {"condition": {"test": "datum.share >= 50", "value": T["cell_dark"]},
                                            "value": T["cell_light"]}}}]},
                "resolve": {"scale": {"y": "independent"}, "axis": {"x": "independent"}},
                "spacing": {"row": 20}}
    bsf.write_fig(name, build, caption, rows, cols, 640,
                  hint="Hover a cell for its values; its action and class stay in focus in both panels.",
                  notes=notes)


def fig_assoc(s: at.Runs, paper_root: Path) -> None:
    name = "abl_assoc"
    rows, trows = [], []
    for a, an in at.AGENTS.items():
        if a not in s.configs:
            continue
        for g in CLASSES + ["all"]:
            cl = cls_label(s, g)
            eps = s.episodes(a, list(s.cats) if g == "all" else s.groups.get(g, []))
            if not eps:
                continue
            for x in at.ACTIONS:
                used = [float(r.get("f1_values") or 0) for r in eps if at.own_calls(r, x) > 0]
                not_used = [float(r.get("f1_values") or 0) for r in eps if at.own_calls(r, x) == 0]
                base = {"agent": an, "cls": cl, "action": x, "head": f"{an} · {x} · {cl}",
                        "n_use": len(used), "n_not": len(not_used)}
                if len(used) < 5 or len(not_used) < 5:        # table 2 of action_tables leaves the pair out
                    trows.append({**base, "f1_use": rnd(mean(used)), "f1_not": rnd(mean(not_used)), "gap": None})
                    rows.append({**base, "missing": "fewer than five episodes on one side"})
                    continue
                mu, mn = rnd(mean(used)), rnd(mean(not_used))
                t = {**base, "f1_use": mu, "f1_not": mn, "gap": rnd(mu - mn)}   # the difference of the shown means
                trows.append(t)
                for grp, val in (("does not", mn), ("calls it", mu)):     # ink drawn last, on top where they meet
                    rows.append({**t, "group": grp, "f1": rnd(val)})
    cols = [("agent", "agent"), ("cls", "class (questions)"), ("action", "action"),
            ("f1_use", "value F1, episodes that call it (%)", ".1f"), ("n_use", "episodes that call it"),
            ("f1_not", "value F1, episodes that do not (%)", ".1f"), ("n_not", "episodes that do not"),
            ("gap", "calls it − does not (points)", "+.1f")]
    what = ("Value F1 of the full agents' episodes that call an action at least once (ink) and of those that do not "
            "(grey), per complexity class (number of questions); a pair is left out where one side has fewer than "
            "five episodes (A2 searches in every episode). An association, not an effect: a question that is hard "
            "for a model also draws more actions.")
    notes = ["<b>Marks</b>: per action, a point for the mean value F1 of the episodes that call it and one for those "
             "that do not; the grey bar joins the two.", bsf.N_VALUE, N_OWN, N_ACTIONS, N_CLASS, bsf.N_EPISODE,
             N_PAPER]
    if not trows:
        write_pending(name, what, needs_text(s, paper_root, "the records of A1 and A2 of the paper's runs"), notes)
        return
    allc = cls_label(s, "all")
    bits = []
    for an in AGENT_ORDER:
        rs = sorted((r for r in trows if r["agent"] == an and r["cls"] == allc and r["gap"] is not None),
                    key=lambda r: r["gap"])
        if rs:
            lo, hi = rs[0], rs[-1]
            bits.append(f"{ag1(an)}'s episodes that call {hi['action']} score {hi['f1_use']:.1f} against "
                        f"{hi['f1_not']:.1f} for those that do not, those that call {lo['action']} "
                        f"{lo['f1_use']:.1f} against {lo['f1_not']:.1f}")
    caption = what + (" Over all questions, " + "; ".join(bits) + "." if bits else "")
    order = [cls_label(s, g) for g in CLASSES + ["all"]]
    tt = tips(cols, skip=("agent", "cls", "action"))
    tt_missing = bsf.tip([("missing", "not shown"), ("n_use", "episodes that call it"),
                          ("n_not", "episodes that do not")])

    def build(T):
        y = {"field": "action", "type": "nominal", "sort": at.ACTIONS, "title": None,
             "axis": {"labelFontWeight": 600, "domain": False, "ticks": False}}
        xs = {"domain": [0, 100]}
        op = bsf.focus("hover", "pick")
        return {"data": {"values": rows},
                "facet": {"row": {"field": "cls", "type": "nominal", "sort": order, "title": None, "header": HEAD_LEFT},
                          "column": {"field": "agent", "type": "nominal", "sort": AGENT_ORDER, "title": None,
                                     "header": {"labelFontWeight": 600, "labelFontSize": 13}}},
                "spec": {"width": 160, "height": {"step": 20}, "layer": [
                    {"transform": [{"filter": "datum.group == 'calls it'"}],
                     "mark": {"type": "rule", "color": T["axis"], "strokeWidth": 2},
                     "encoding": {"y": y, "x": {"field": "f1_use", "type": "quantitative", "scale": xs},
                                  "x2": {"field": "f1_not"}, "opacity": bsf.focus("hover")}},
                    {"transform": [{"filter": "isValid(datum.group)"}],
                     "params": [bsf.p_hover("action", nearest=True), bsf.p_pick("group")],
                     "mark": {"type": "point", "size": 80, "filled": True, "stroke": T["surface"], "strokeWidth": 1.5},
                     "encoding": {"y": y, "x": {"field": "f1", "type": "quantitative", "scale": xs,
                                                "title": "value F1 (%)", "axis": {"tickCount": 5}},
                                  "color": {"field": "group", "type": "nominal", "title": None,
                                            "scale": {"domain": ["calls it", "does not"],
                                                      "range": [T["focus"], T["other"]]}},
                                  "opacity": op, "tooltip": tt}},
                    {"transform": [{"filter": "isValid(datum.missing)"}],
                     "mark": {"type": "text", "align": "left", "dx": 2, "fontSize": 11, "color": T["text2"],
                              "text": "too few episodes to compare"},
                     "encoding": {"y": y, "x": {"datum": 0, "type": "quantitative", "scale": xs},
                                  "tooltip": tt_missing}}]},
                "spacing": {"row": 10, "column": 24}}
    bsf.write_fig(name, build, caption, trows, cols, 700,
                  hint=("Hover near a point for its values; its action stays in focus in every panel. Click a legend "
                        "entry to show only that group; click an empty spot to show both again."),
                  notes=notes)


def probe_counts(s: at.Runs, c: str, kinds_of, memo: dict, keys=None, ms=None):
    """The episodes of a configuration (with their trace) and, per episode, what each RUN the model wrote
    that ran explores (table 9 of action_tables: an answer draft, or the kinds of run_probe_kinds)."""
    eps = [e for e in s.episodes(c, keys, ms) if "_trace" in e]
    cnts = []
    for r in eps:
        cnt = Counter()
        for q in at.written_runs(r):
            if q not in memo:
                memo[q] = kinds_of(q)
            cnt.update(memo[q] or ["draft"])
        cnts.append(cnt)
    return eps, cnts


def tab_probes(s: at.Runs, kinds_of, memo: dict, paper_root: Path) -> None:
    if kinds_of is None:
        tab_pending("abl_probes", "The classifier of RUN queries (`app.agent.run_probe_kinds`) cannot be imported here.")
        return
    out = ["| agent | RUN queries that ran, per episode | answer drafts | search | class | paths | describe | schema | "
           "unread | models |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for a, an in at.AGENTS.items():
        if a not in s.configs:
            continue
        eps, cnts = probe_counts(s, a, kinds_of, memo)
        if not eps:
            continue
        vals = [f"{np.mean([len(at.written_runs(r)) for r in eps]):.2f}"] + \
               [f"{np.mean([x.get(k, 0) for x in cnts]):.2f}" for k in ["draft"] + at.PROBES]
        out.append(f"| {an} | " + " | ".join(vals) + f" | {len(s.included([a]))} |")
    if len(out) == 2:
        tab_pending("abl_probes", f"It needs the episodes (`agent_traces.jsonl`) of the paper's runs in `{rel(paper_root)}`.")
        return
    bsf.write_tab("abl_probes", "\n".join(out))


def tab_budget(s: at.Runs, bench: list[dict]) -> None:
    """Numbers of the paper's runs that the outlook of the page quotes, each recomputed here."""
    deep = {q["id"] for q in bench if int(q.get("hops") or 0) >= 4}
    src = {}
    for m in s.cells:
        for c in s.cells[m]:
            for k, r in s.cells[m][c].items():
                if r.get("source_id") and r.get("example_ids") is not None:
                    src.setdefault(k, r["source_id"] in r["example_ids"])
    cols = {}
    for a, an in at.AGENTS.items():
        eps = s.episodes(a)
        if not eps:
            continue
        ms = s.included([a])
        pq = s.pq(ms, a)
        n = len(eps)
        f = lambda rs: mean(float(r.get("f1_values") or 0) for r in rs)  # noqa: E731
        lim = [r for r in eps if int(r.get("steps") or 0) > MAX_STEPS]
        early = [r for r in eps if int(r.get("steps") or 0) <= MAX_STEPS]
        pairs = Counter()
        for r in eps:
            acts = [st.get("action") for st in r.get("_trace") or []]
            pairs.update(zip(acts, acts[1:]))
        over = [r for r in eps if float(r.get("recall_values") or 0) >= 99.95 and float(r.get("precision_values") or 0) < 99.95]
        norun = [r for r in eps if at.own_calls(r, "RUN") == 0]
        col = {"episodes": f"{n}",
               "limit": f"{100 * len(lim) / n:.0f}% ({len(lim)})",
               "limit_f1": f"{f(lim):.1f} / {f(early):.1f}" if lim and early else "–",
               "unread": f"{mean(float(r.get('format_errors') or 0) for r in eps):.2f}",
               "ss": f"{pairs[('SEARCH', 'SEARCH')] / n:.2f}", "dd": f"{pairs[('DESCRIBE', 'DESCRIBE')] / n:.2f}",
               "norun": f"{100 * len(norun) / n:.0f}% ({len(norun)})",
               "over": f"{100 * len(over) / n:.0f}% ({len(over)})",
               "ceiling": f"+{sum(100 - float(r.get('f1_values') or 0) for r in over) / n:.1f}",
               "deep": f"{mean(v for k, v in pq.items() if k[1] in deep):.1f}" if any(k[1] in deep for k in pq) else "–",
               "src": (f"{mean(v for k, v in pq.items() if src.get(k) is False):.1f} / "
                       f"{mean(v for k, v in pq.items() if src.get(k) is True):.1f}") if any(src.get(k) is False for k in pq) else "–"}
        # the final query never ran: its query_key matches no RUN that ran (the model's own, and A2's run of
        # an unrun final query); the query of the reply after the limit is taken as the answer unrun
        never = []
        for r in eps:
            ran = {at.query_key(q) for q in at.written_runs(r)}
            ran |= {at.query_key(st.get("query")) for st in r.get("_trace") or [] if st.get("gate") == "unrun"}
            never.append(at.query_key(r.get("sparql")) not in ran)
        nv = [r for r, x in zip(eps, never) if x]
        rn = [r for r, x in zip(eps, never) if not x]
        col["never"] = f"{100 * len(nv) / n:.0f}% ({len(nv)})"
        col["never_f1"] = f"{f(nv):.1f} / {f(rn):.1f}" if nv and rn else "–"
        cols[ag1(an)] = col
    if not cols:
        tab_pending("abl_budget", "It needs the records and episodes of A1 and A2 of the paper's runs.")
        return
    n_deep, n_src = len(deep), sum(1 for v in src.values() if v is False)
    how = [("episodes", "episodes of the open models", "every model × question"),
           ("limit", "reach the reply limit", f"{MAX_STEPS + 1} replies: ten with an action and the one asked for "
                                               "after the tenth (`steps` > 10)"),
           ("limit_f1", "value F1 at the limit / before it", "mean value F1 of the two groups of episodes"),
           ("unread", "replies the parser cannot read, per episode", "`format_errors`; each spends a reply"),
           ("ss", "SEARCH right after SEARCH, per episode", "consecutive actions in the episode's trace"),
           ("dd", "DESCRIBE right after DESCRIBE, per episode", "consecutive actions in the episode's trace"),
           ("norun", "the model never calls RUN", "no RUN call of the model's own (A2's runs of an unrun final "
                                                  "query do not count)"),
           ("never", "the final query is not one that ran", "its text (whitespace, PREFIX declarations and # comments "
                                                             "aside) matches no RUN that ran, the model's own or A2's "
                                                             "run of an unrun final query; the query of the reply "
                                                             "after the limit never counts as run"),
           ("never_f1", "value F1 of those / of the others", "mean value F1 of the two groups of episodes"),
           ("over", "over-answer", "value recall 100 and value precision below 100: every gold value, and more"),
           ("ceiling", "at most this gain if they answered exactly", "Σ (100 − value F1) of those episodes ÷ all "
                                                                      "episodes"),
           ("deep", f"the {n_deep} questions whose gold walks four or more edges", "open-model mean on the questions "
                                                                                   "with `hops` ≥ 4 in the benchmark"),
           ("src", f"the {n_src} questions without their source query among the examples / the others",
            "open-model mean; the source query is not among the three retrieved SPARQL query examples")]
    out = ["| measure | " + " | ".join(cols) + " | how it is computed |", "|---|" + "---:|" * len(cols) + "---|"]
    for key, label, h in how:
        if all(key not in c for c in cols.values()):
            continue
        out.append(f"| {label} | " + " | ".join(c.get(key, "–") for c in cols.values()) + f" | {h} |")
    bsf.write_tab("abl_budget", "\n".join(out))


# ── the variant tests ───────────────────────────────────────────────────────────────────────────
def forest_rows(s: at.Runs, res: dict) -> list[dict]:
    rows = []
    for a, an in at.AGENTS.items():
        for v in at.VARIANTS:
            t = res.get((a, v))
            if not t:
                continue
            c, ms = f"{a}_{v}", t["models"]
            ref = s.mean(ms, c, lambda r: float(sum((r.get("blocked_actions") or {}).values())))
            rows.append({"agent": an, "variant": v, "vlabel": at.VARIANTS[v], "config": c, "removes": removed(v),
                         "head": f"{ag1(an)} {at.VARIANTS[v]}",
                         "x": rnd(t["x"]), "y": rnd(t["y"]), "d": rnd(t["d"]), "lo": rnd(t["lo"]), "hi": rnd(t["hi"]),
                         "ci": ci_to(t["lo"], t["hi"]), "p": t["p"], "p_txt": pcell(t["p"]),
                         "holm": t["holm"], "holm_txt": pcell(t["holm"]),
                         "sig": "yes" if t["holm"] < SIG else "no", "rowd": rnd(t["rowd"]), "n": t["n"],
                         "k": len(ms), "models": names(ms), "refused": rnd(ref, 2),
                         "rep": rnd(s.mean(ms, c, "steps")), "secs": rnd(s.mean(ms, c, "total_seconds")),
                         "tok_k": rnd(kilo(s.mean(ms, c, "total_tokens")), 1)})
    return rows


FOREST_COLS = [("agent", "agent"), ("vlabel", "variant"), ("removes", "removed"), ("x", "value F1, variant (%)", ".1f"),
               ("y", "value F1, full agent (%)", ".1f"), ("d", "Δ value F1 (points)", "+.1f"), ("ci", "95% CI of Δ"),
               ("p_txt", "p"), ("holm_txt", "Holm-adjusted p"), ("sig", "significant"),
               ("rowd", "Δ row F1 (points)", "+.1f"), ("n", "questions"), ("k", "models"),
               ("models", "models included"), ("refused", "refused replies per episode", ".2f"),
               ("rep", "replies per episode", ".1f"), ("secs", "seconds per question", ".0f"),
               ("tok_k", "thousand tokens per question", ".1f")]


def fig_forest(s: at.Runs, res: dict, root: Path, m_default: int) -> list[dict]:
    name = "abl_forest"
    rows = [r for r in forest_rows(s, res) if r["lo"] is not None and r["hi"] is not None]
    m = len(res) or m_default
    family = (f"all {m} variant tests of both agents" if res else
              f"all variant tests of both agents ({m_default} in the default run)")
    what = ("Δ value F1 of each variant against its full agent (variant − full agent, in points of the open-model "
            "mean), with its bootstrap 95% confidence interval; A1 circles, A2 squares. Filled: significant after "
            f"Holm's correction over {family}; hollow: not. Left of zero, the agent loses without the action.")
    notes = ["<b>Marks</b>: a point per variant and agent at Δ, the line through it its 95% CI; filled if Holm's "
             f"adjusted p is below {SIG}.", bsf.N_VALUE, N_DELTA, N_CI_D, N_TEST_D,
             n_holm(m, "variant tests of both agents (one family)", planned=not res), n_incl(s.nq or 56), N_ROW_D,
             N_REFUSED,
             bsf.N_SECS, bsf.N_TOK, N_ABL]
    if not rows:
        write_pending(name, what, needs_text(s, root, "the full agents (<code>a1</code>, <code>a2</code>) and at least one "
                                             "variant (<code>a1_nosearch</code>, ...) of the same models",
                                             list(s.configs)), notes)
        return rows

    def tag(r):
        return f"{ag1(r['agent'])} {r['vlabel']} ({delta(r['d'])})"
    sig = [r for r in rows if r["sig"] == "yes"]
    losses = sorted((r for r in sig if r["d"] < 0), key=lambda r: r["d"])
    gains = sorted((r for r in sig if r["d"] > 0), key=lambda r: -r["d"])
    worst = min(rows, key=lambda r: r["d"])
    n = len(rows)
    if not sig:
        none = {1: "The difference is not", 2: "Neither difference is"}.get(n, f"None of the {n} differences is")
        finding = (f" {none} significant after Holm's correction; the largest loss is {tag(worst)}." if worst["d"] < 0
                   else f" {none} significant after Holm's correction.")
    else:
        if len(sig) == n:
            some = {1: "The difference is", 2: "Both differences are"}.get(n, f"All {n} differences are")
        else:
            some = f"{len(sig)} of the {n} differences {'is' if len(sig) == 1 else 'are'}"
        finding = f" {some} significant after Holm's correction"
        if losses:
            finding += ((": a loss for " if len(losses) == 1 else ": losses for ") + and_join(tag(r) for r in losses)
                        if len(losses) <= 4 else
                        f"; the largest of these {len(losses)} losses are for " + and_join(tag(r) for r in losses[:3]))
        if gains:
            finding += ("; " if losses else ": ") + (
                "a gain for " + tag(gains[0]) if len(gains) == 1 else
                "gains for " + and_join(tag(r) for r in gains) if len(gains) <= 4 else
                f"{len(gains)} gains, the largest for " + and_join(tag(r) for r in gains[:3]))
        finding += "."
    order = [at.VARIANTS[v] for v in at.VARIANTS if any(r["variant"] == v for r in rows)]
    present = [an for an in AGENT_ORDER if any(r["agent"] == an for r in rows)]
    lo_d, hi_d = min(0.0, min(r["lo"] for r in rows)), max(0.0, max(r["hi"] for r in rows))
    step = 5 if hi_d - lo_d <= 50 else 10
    lo, hi = step * np.floor(lo_d / step - 0.2), step * np.ceil(hi_d / step + 0.2)
    ticks = [float(v) for v in np.arange(lo, hi + step / 2, step)]
    tt = tips(FOREST_COLS, skip=("agent", "vlabel"), extra=[("config", "configuration")])

    def build(T):
        sc = bsf.agent_scale(T)
        y = {"field": "vlabel", "type": "nominal", "sort": order, "title": None,
             "axis": {"labelLimit": 260, "labelFontWeight": 600, "domain": False, "ticks": False, "labelPadding": 8}}
        yo = {"field": "agent", "type": "nominal", "sort": AGENT_ORDER, "scale": {"domain": present, "paddingOuter": 0.5}}
        xs = {"domain": [float(lo), float(hi)], "nice": False}
        op = bsf.focus("pick", "hover")
        color = {"field": "agent", "type": "nominal", "scale": sc, "title": None}
        shape = {"field": "agent", "type": "nominal", "title": None,
                 "scale": {"domain": AGENT_ORDER, "range": ["circle", "square"]}}
        return {"width": "container", "height": 54 * len(order), "data": {"values": rows}, "layer": [
            {"mark": {"type": "rule", "color": T["axis"], "strokeWidth": 1},
             "encoding": {"x": {"datum": 0, "type": "quantitative", "scale": xs}}},
            {"mark": {"type": "rule", "strokeWidth": 2},
             "encoding": {"y": y, "yOffset": yo, "x": {"field": "lo", "type": "quantitative", "scale": xs,
                                                       "title": "Δ value F1, variant − full agent (points)",
                                                       "axis": {"values": ticks, "format": "+d"}},
                          "x2": {"field": "hi"}, "color": color, "opacity": op, "tooltip": tt}},
            {"params": [bsf.p_hover("vlabel", nearest=True), bsf.p_pick("agent")],
             "mark": {"type": "point", "size": 110, "strokeWidth": 2, "filled": False, "fill": T["surface"]},
             "encoding": {"y": y, "yOffset": yo, "x": {"field": "d", "type": "quantitative", "scale": xs},
                          "color": color, "shape": shape, "opacity": op, "tooltip": tt}},
            {"transform": [{"filter": "datum.sig == 'yes'"}],
             "mark": {"type": "point", "size": 110, "filled": True, "stroke": T["surface"], "strokeWidth": 1},
             "encoding": {"y": y, "yOffset": yo, "x": {"field": "d", "type": "quantitative", "scale": xs},
                          "color": color, "shape": shape, "opacity": op, "tooltip": tt}},
        ]}
    bsf.write_fig(name, build, what + finding, rows, FOREST_COLS, 54 * len(order) + 90,
                  hint=("Hover near a point for its values; its variant stays in focus. Click a legend entry to show "
                        "only that agent; click an empty spot to show both again. Filled: significant after Holm's "
                        "correction."),
                  notes=notes)
    return rows


def tab_effects(rows: list[dict]) -> None:
    if not rows:
        tab_pending("abl_effects", "It needs the full agents and their variants of the ablation (see the figure above).")
        return
    out = ["| agent | variant | models | questions | value F1 | full agent | Δ value F1 | 95% CI | p | Holm p | "
           "Δ row F1 | seconds | thousand tokens | replies | refused |",
           "|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        d = delta(r["d"])
        rep = "–" if r["rep"] is None else f"{r['rep']:.1f}"
        ref = "–" if r["refused"] is None else f"{r['refused']:.2f}"
        tok = "–" if r["tok_k"] is None else f"{r['tok_k']:.1f}"
        out.append(f"| {ag1(r['agent'])} | {r['vlabel']} | {r['k']} | {r['n']} | {f1(r['x'])} | {f1(r['y'])} | "
                   f"{'**' + d + '**' if r['sig'] == 'yes' else d} | {r['ci']} | {r['p_txt']} | {r['holm_txt']} | "
                   f"{delta(r['rowd'])} | {secs(r['secs'])} | {tok} | {rep} | {ref} |")
    bsf.write_tab("abl_effects", "\n".join(out))


def div_scale(T: dict, span: float, title=("Δ value F1", "(points)")) -> dict:
    D = DIV[mode(T)]
    return {"field": "d", "type": "quantitative", "title": list(title),
            "scale": {"domain": [-span, 0, span], "range": [D["neg"], D["mid"], D["pos"]], "interpolate": "lab",
                      "clamp": True},
            "legend": {"orient": "right", "gradientLength": 160, "direction": "vertical", "tickCount": 5}}


def div_text(T: dict, span: float, empty: str | None = None) -> dict:
    """Cell labels: ink on the light theme's cells; on the dark theme, light text near the dark midpoint and
    dark text near the light poles. `empty`: the colour of a cell without a value."""
    conds = [{"test": "datum.d == null", "value": empty}] if empty else []
    if mode(T) == "dark":
        conds.append({"test": f"abs(datum.d) >= {0.75 * span}", "value": "#191919"})
        return {"condition": conds, "value": "#efefef"}
    return {"condition": conds, "value": T["ink"]} if conds else {"value": T["ink"]}


def span_of(vals, cap: float = 50.0) -> float:
    m = max([abs(v) for v in vals if v is not None] or [0.0])
    return float(min(cap, max(10.0, 5 * np.ceil(m / 5))))


def fig_class(s: at.Runs, res: dict, root: Path) -> None:
    name = "abl_class"
    rows = []
    for a, an in at.AGENTS.items():
        for v in at.VARIANTS:
            t = res.get((a, v))
            if not t:
                continue
            c, ms = f"{a}_{v}", t["models"]
            for g in CLASSES:
                grp = set(s.groups.get(g, []))
                ks = [k for k in t["diff"] if k in grp]
                if not ks:
                    continue
                # no test per class: Δ is the difference of the two means as shown (one decimal)
                x, y = rnd(mean(s.pq(ms, c, keys=ks).values())), rnd(mean(s.pq(ms, a, keys=ks).values()))
                rows.append({"agent": an, "variant": v, "vlabel": at.VARIANTS[v], "removes": removed(v), "config": c,
                             "cls": cls_label(s, g), "head": f"{ag1(an)} {at.VARIANTS[v]} · {cls_label(s, g)}",
                             "d": rnd(x - y), "x": x, "y": y,
                             "nq": len(ks), "k": len(ms), "models": names(ms), "d_all": rnd(t["d"]),
                             "holm_txt": pcell(t["holm"])})
    cols = [("agent", "agent"), ("vlabel", "variant"), ("cls", "class (questions)"), ("nq", "questions compared"),
            ("x", "value F1, variant (%)", ".1f"), ("y", "value F1, full agent (%)", ".1f"),
            ("d", "Δ value F1 in the class (points)", "+.1f"), ("d_all", "Δ over all questions", "+.1f"),
            ("holm_txt", "Holm p (all questions)"), ("k", "models"), ("models", "models included")]
    what = ("Δ value F1 (variant − full agent) per complexity class of the gold query (number of questions): the mean "
            "of the per-question differences of Figure 3 over the class's questions, on the same models. Red: the "
            "agent loses without the action; blue: it does better without it; grey: no difference. Descriptive: "
            "there is no test per class, and with four one-hop questions only large differences there mean anything.")
    notes = ["<b>Marks</b>: a cell per variant and class; colour and number, the mean of " + M("d_q") + " over the "
             "class's questions, as the difference of the variant's and the full agent's means there, each to one "
             "decimal (diverging scale, saturated at the value the caption gives).",
             N_DELTA.replace("over the " + M("n") + " questions every", "here over the class's questions that every"),
             N_CLASS, bsf.N_VALUE, n_incl(s.nq or 56), N_ABL]
    if not rows:
        write_pending(name, what, needs_text(s, root, "the full agents and at least one variant of the ablation",
                                             list(s.configs)), notes)
        return
    span = span_of([r["d"] for r in rows])
    worst = {an: min((r for r in rows if r["agent"] == an), key=lambda r: r["d"], default=None) for an in AGENT_ORDER}
    finding = " The largest loss in a class: " + "; ".join(
        f"{ag1(w['agent'])} {w['vlabel']} on the {w['cls'].split(' (')[0]} questions ({delta(w['d'])})"
        for w in worst.values() if w) + f". Colours saturate at ±{span:.0f} points."
    order = [at.VARIANTS[v] for v in at.VARIANTS if any(r["variant"] == v for r in rows)]
    corder = [cls_label(s, g) for g in CLASSES]
    tt = tips(cols, skip=("agent", "vlabel", "cls"))
    n_var = {an: len({r["vlabel"] for r in rows if r["agent"] == an}) for an in AGENT_ORDER}

    def build(T):
        x = {"field": "cls", "type": "nominal", "sort": corder, "title": None,
             "axis": {"orient": "top", "labelAngle": 0, "domain": False, "ticks": False, "labelPadding": 6}}
        y = {"field": "vlabel", "type": "nominal", "sort": order, "title": None,
             "axis": {"domain": False, "ticks": False, "labelLimit": 240, "labelPadding": 6}}
        both = cross("hv", "hc")
        return {"data": {"values": rows},
                "facet": {"row": {"field": "agent", "type": "nominal", "sort": AGENT_ORDER, "title": None,
                                  "header": HEAD_ROW}},
                "spec": {"width": {"step": 86}, "height": {"step": 30}, "layer": [
                    {"params": [bsf.p_hover("vlabel", name="hv"), bsf.p_hover("cls", name="hc")],
                     "mark": {**RECT, "cornerRadius": 3, "strokeWidth": 2},
                     "encoding": {"x": x, "y": y, "opacity": both,
                                  "color": {"condition": {"test": "datum.d == null", "value": T["surface"]},
                                            **div_scale(T, span)},
                                  "stroke": ring(T, "hv", "hc"), "tooltip": tt}},
                    {"mark": {"type": "text", "fontSize": 12},
                     "encoding": {"x": x, "y": y, "text": {"field": "d", "format": "+.1f"}, "color": div_text(T, span),
                                  "opacity": both, "tooltip": tt}}]},
                "resolve": {"scale": {"y": "independent"}, "axis": {"x": "independent"}}, "spacing": {"row": 20}}
    bsf.write_fig(name, build, what + finding, rows, cols, 110 + 30 * sum(n_var.values()) + 60 * len(n_var),
                  hint="Hover a cell for its values; its variant and class stay in focus in both panels.",
                  notes=notes)


def fig_model(s: at.Runs, root: Path) -> None:
    name = "abl_model"
    cfgs = [c for c in s.configs if c not in at.AGENTS]
    models = [m for m in s.models if any(c in s.cells.get(m, {}) for c in cfgs)]
    rows = []
    for a, an in at.AGENTS.items():
        confs = [c for c in [f"{a}_{v}" for v in at.VARIANTS] + [c for c in at.COMPONENTS if c.startswith(a)]
                 if c in s.configs]
        for c in confs:
            for m in models:
                ra, rb = s.recs(m, c), s.recs(m, a)
                ks = sorted(set(ra) & set(rb))
                ok = s.complete(m, c) and s.complete(m, a) and bool(ks)
                # no test per model: Δ is the difference of the model's two means as shown (one decimal)
                x = rnd(mean(float(ra[k].get("f1_values") or 0) for k in ks)) if ok else None
                y = rnd(mean(float(rb[k].get("f1_values") or 0) for k in ks)) if ok else None
                dv = rnd(x - y) if ok else None
                why = ("" if ok else "the full agent's cell holds fewer than "
                       f"{MIN_SHARE:.0%} of the questions" if not s.complete(m, a) else
                       f"this cell holds fewer than {MIN_SHARE:.0%} of the questions")
                rows.append({"agent": an, "config": c, "clabel": short_label(c), "key": c.partition("_")[2] or c,
                             "head": f"{NAME.get(m, m)} · {at.label(c)}",
                             "removes": removed(c.partition("_")[2]) or "– (an aid)", "model": NAME.get(m, m),
                             "kind": "API reference, per model only" if m in API else
                                     ("open, in the means" if m in OPEN else "per model only"),
                             "d": dv, "lab": "–" if dv is None else bsf.pyfmt(dv, "+.1f"), "x": x, "y": y,
                             "nq": len(ks), "n_cfg": len(ra), "n_full": len(rb), "why": why or "–"})
    cols = [("agent", "agent"), ("clabel", "configuration"), ("model", "model"), ("nq", "questions compared"),
            ("x", "value F1, configuration (%)", ".1f"), ("y", "value F1, full agent (%)", ".1f"),
            ("d", "Δ value F1 (points)", "+.1f"), ("n_cfg", "questions in this cell"),
            ("n_full", "questions in the full agent's cell"), ("kind", "kind of model"), ("why", "not compared because")]
    what = ("Δ value F1 (configuration − full agent) of each model on the questions both cells hold, for every variant "
            "and, under them, the configurations between A1 and A2 (<code>a1_obs</code> against A1; "
            "<code>a2_method</code>, <code>a2_nocoach</code> and <code>a2_nochecks</code> against A2). Red: the model "
            f"loses; blue: it gains. '–': one of the two cells holds fewer than {MIN_SHARE:.0%} of the questions. "
            f"{and_join(NAME[m] for m in API)} and any model outside the seven open ones appear here only, not in the "
            "means.")
    notes = ["<b>Marks</b>: a cell per configuration and model; colour and number, the model's own Δ.",
             "<b>Δ of one model</b> " + M("m") + " between a configuration " + M("x") + " and its full agent "
             + M("y") + ": " + M(r"\tfrac{1}{n_m} \textstyle\sum_q F_{m,x}(q) - \tfrac{1}{n_m} \textstyle\sum_q F_{m,y}(q)")
             + ", each mean to one decimal, over the " + M("n_m") + " questions both cells hold, if each holds at least "
             f"{MIN_SHARE:.0%} of the questions; no test per model.", bsf.N_VALUE, N_ABL]
    if not any(r["d"] is not None for r in rows):
        write_pending(name, what, needs_text(s, root, "a full agent and at least one variant or aid configuration of the "
                                             "same model", list(s.configs)), notes)
        return
    span = span_of([r["d"] for r in rows])
    good = [r for r in rows if r["d"] is not None]
    worst = min(good, key=lambda r: r["d"])
    spread = {}
    for r in good:
        spread.setdefault(r["config"], []).append(r["d"])
    finding = f" The largest single loss: {worst['model']}, {at.label(worst['config'])} ({delta(worst['d'])})."
    multi = {c: v for c, v in spread.items() if len(v) > 1}
    if multi:
        c, v = max(multi.items(), key=lambda kv: max(kv[1]) - min(kv[1]))
        finding += f" The models disagree most on {at.label(c)}: from {delta(min(v))} to {delta(max(v))}."
    finding += f" Colours saturate at ±{span:.0f} points."
    morder = [NAME.get(m, m) for m in models]
    corders = list(dict.fromkeys(short_label(c) for c in cfg_order(cfgs)))
    tt = tips(cols, skip=("agent", "clabel", "model"), extra=[("removes", "removed")])
    n_rows = len({(r["agent"], r["clabel"]) for r in rows})

    def build(T):
        x = {"field": "model", "type": "nominal", "sort": morder, "title": None,
             "axis": {"orient": "top", "labelAngle": -35, "labelAlign": "left", "labelBaseline": "middle",
                      "domain": False, "ticks": False, "labelPadding": 6, "labelLimit": 140}}
        y = {"field": "clabel", "type": "nominal", "sort": corders, "title": None,
             "axis": {"domain": False, "ticks": False, "labelLimit": 240, "labelPadding": 6}}
        both = cross("hc", "hm")
        return {"data": {"values": rows},
                "facet": {"row": {"field": "agent", "type": "nominal", "sort": AGENT_ORDER, "title": None,
                                  "header": HEAD_ROW}},
                "spec": {"width": {"step": 54}, "height": {"step": 30}, "layer": [
                    {"params": [bsf.p_hover("clabel", name="hc"), bsf.p_hover("model", name="hm")],
                     "mark": {**RECT, "cornerRadius": 3, "strokeWidth": 2},
                     "encoding": {"x": x, "y": y, "opacity": both, "stroke": ring(T, "hc", "hm"), "tooltip": tt,
                                  "color": {"condition": {"test": "datum.d == null", "value": T["surface"]},
                                            **div_scale(T, span)}}},
                    {"mark": {"type": "text", "fontSize": 11},
                     "encoding": {"x": x, "y": y, "text": {"field": "lab"}, "opacity": both, "tooltip": tt,
                                  "color": div_text(T, span, empty=T["text2"])}}]},
                "resolve": {"scale": {"y": "independent"}, "axis": {"x": "independent"}}, "spacing": {"row": 20}}
    bsf.write_fig(name, build, what + finding, rows, cols, 150 + 30 * n_rows, wide=True,
                  hint="Hover a cell for its values; its configuration and model stay in focus in both panels.",
                  notes=notes)


def fig_matrix(s: at.Runs, res: dict, bench: dict, root: Path) -> None:
    name = "abl_matrix"
    rows, table = [], {}
    agents_used = []
    for a, an in at.AGENTS.items():
        vs = [v for v in at.MATRIX if (a, v) in res]
        ms = s.included([a] + [f"{a}_{v}" for v in vs]) if vs else []
        if not ms:
            continue
        agents_used.append((an, ms, vs))
        full = s.pq(ms, a)
        var = {v: s.pq(ms, f"{a}_{v}") for v in vs}
        for g in CLASSES:
            for key in sorted(k for k in s.groups.get(g, []) if k in full):
                q = bench.get(key[1], {})
                trow = table.setdefault(key, {"qid": key[1], "cls": g, "question": bsf.mask(q.get("question", ""))})
                trow[f"{an}|full"] = rnd(full[key])
                for v in vs:
                    if key not in var[v]:
                        continue
                    d = var[v][key] - full[key]                  # exact: whether the question depends on it
                    shown = rnd(rnd(var[v][key]) - rnd(full[key]))  # the difference of the two means as shown
                    trow[f"{an}|{v}"] = shown
                    # the question's text, the heading and the models are added in the chart (lookup, calculate)
                    rows.append({"agent": an, "cls": cls_label(s, g), "qid": key[1], "vshort": SHORT[v],
                                 "vlabel": at.VARIANTS[v], "full": rnd(full[key]), "x": rnd(var[v][key]),
                                 "d": shown, "depends": "yes" if d <= -at.DEPENDS else "no"})
    what = ("Every question (rows, by complexity class) and every variant that removes one action, or CLASS and PATHS "
            "together (columns): Δ value F1 of the question's open-model mean (variant − full agent). A dot marks a "
            "question that depends "
            f"on the action: removing it costs at least {at.DEPENDS:.0f} points. The models are those complete in the "
            "full agent and in every variant shown; colours saturate at ±50 points.")
    notes = ["<b>Marks</b>: a cell per question and variant; colour, " + M("d_q") + "; dot, "
             + M(r"d_q \le -" + f"{at.DEPENDS:.0f}") + ".",
             N_DELTA.replace("over the " + M("n") + " questions every included model has in both cells",
                             "here per question, on the models complete in the full agent and every variant shown"),
             f"<b>Depends</b>: a question depends on an action if removing it costs at least {at.DEPENDS:.0f} points "
             "(<code>DEPENDS</code> in action_tables.py); one question per row, no test per question.",
             N_CLASS, bsf.N_VALUE, N_ABL]
    if not rows:
        vlist = [at.VARIANTS[v] for v in at.MATRIX]           # "without SEARCH, ..., and without RUN"
        write_pending(name, what, needs_text(s, root, "the full agents and the variants " + ", ".join(vlist[:-1])
                                             + ", and " + vlist[-1] + ", complete for the same models",
                                             list(s.configs)), notes)
    if not res:
        tab_pending("abl_matrix_counts", "It needs the full agents and their variants of the ablation.")
        return
    if not rows:
        tab_counts(s, res)
        return
    dep = Counter((r["agent"], r["vshort"]) for r in rows if r["depends"] == "yes")
    qdep = Counter((r["agent"], r["qid"]) for r in rows if r["depends"] == "yes")
    def nq(n: int) -> str:
        return f"{n} question depends" if n == 1 else f"{n} questions depend"

    bits = []
    for an, ms, vs in agents_used:
        counts = {SHORT[v]: dep.get((an, SHORT[v]), 0) for v in vs}
        most = max(counts.values())
        tops = [v for v, n in counts.items() if n == most]               # ties: every action with the most
        none = sum(1 for key in table if not qdep.get((an, key[1])) and f"{an}|full" in table[key])
        head = f"{ag1(an)} ({len(ms)} models): "
        if most == 0:
            bits.append(head + "no question depends on " + (tops[0] if len(vs) == 1 else "any action shown"))
            continue
        parts = [f"{nq(most)} on {tops[0]}"] + [f"{most} on {t}" for t in tops[1:]]
        said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        if len(vs) == 1:
            bits.append(head + said + f", {none} {'does' if none == 1 else 'do'} not")
        else:
            bits.append(head + said + ", more than on any other action shown, and "
                        + (f"{none} on none of them" if none else "every question depends on at least one of them"))
    caption = what + " " + "; ".join(bits) + "."
    corder = [cls_label(s, g) for g in CLASSES]
    vorder = [SHORT[v] for v in at.MATRIX]
    cols_t = [("agent", "agent"), ("qid", "question"), ("question", "text"), ("cls", "class"), ("vlabel", "variant"),
              ("full", "value F1, full agent (%)", ".1f"), ("x", "value F1, variant (%)", ".1f"),
              ("d", "Δ value F1 (points)", "+.1f"), ("depends", f"depends (Δ ≤ −{at.DEPENDS:.0f})"),
              ("k", "models"), ("models", "models included")]
    tt = tips(cols_t, skip=("agent", "qid", "vlabel"))

    def build(T):
        x = {"field": "vshort", "type": "nominal", "sort": vorder, "title": None,
             "axis": {"orient": "top", "labelAngle": -55, "labelAlign": "left", "domain": False, "ticks": False,
                      "labelFontWeight": 600, "labelFontSize": 11}}
        y = {"field": "qid", "type": "nominal", "title": None, "sort": "ascending",
             "axis": {"domain": False, "ticks": False, "labelFontSize": 10}}
        legend = {"orient": "top", "direction": "horizontal", "gradientLength": 180, "titleOrient": "left",
                  "titleAnchor": "middle", "tickCount": 5}
        texts = [{"qid": t["qid"], "question": t["question"]} for t in trows]
        models = [{"agent": an, "k": len(ms), "models": names(ms)} for an, ms, vs in agents_used]
        return {"data": {"values": rows}, "align": {"row": "each", "column": "all"},
                "transform": [
                    {"lookup": "qid", "from": {"data": {"values": texts}, "key": "qid", "fields": ["question"]}},
                    {"lookup": "agent", "from": {"data": {"values": models}, "key": "agent",
                                                 "fields": ["k", "models"]}},
                    {"calculate": "datum.qid + ' · ' + split(datum.agent, ' ')[0] + ' ' + datum.vlabel",
                     "as": "head"}],
                "facet": {"row": {"field": "cls", "type": "nominal", "sort": corder, "title": None, "header": HEAD_LEFT},
                          "column": {"field": "agent", "type": "nominal", "sort": AGENT_ORDER, "title": None,
                                     "header": {"labelFontWeight": 600, "labelFontSize": 13}}},
                "spec": {"width": {"step": 28}, "height": {"step": 15}, "layer": [
                    {"params": [bsf.p_hover("qid")],
                     "mark": {**RECT, "strokeWidth": 1.5},
                     "encoding": {"x": x, "y": y, "color": {**div_scale(T, 50.0), "legend": legend},
                                  "stroke": ring(T, "hover"), "tooltip": tt}},
                    {"mark": {"type": "point", "shape": "circle", "size": 26, "filled": True, "color": T["ink"],
                              "stroke": T["surface"], "strokeWidth": 1},
                     "encoding": {"x": x, "y": y, "tooltip": tt,
                                  "opacity": {"condition": {"test": "datum.depends == 'yes'", "value": 1},
                                              "value": 0}}}]},
                "resolve": {"scale": {"y": "independent"}}, "spacing": {"row": 14, "column": 22}}
    cols = [("qid", "question"), ("cls", "class"), ("question", "text")]
    for an, ms, vs in agents_used:
        cols += [(f"{an}|full", f"{ag1(an)} full agent (%)", ".1f")]
        cols += [(f"{an}|{v}", f"{ag1(an)} Δ {SHORT[v]}", "+.1f") for v in vs]
    trows = [table[k] for k in sorted(table, key=lambda k: (CLASSES.index(table[k]["cls"]) if table[k]["cls"] in CLASSES
                                                            else 9, k[1]))]
    bsf.write_fig(name, build, caption, trows, cols, 15 * len(table) + 220, wide=True,
                  hint="Hover a cell for the question and its values; the question is outlined in both panels.",
                  notes=notes)
    tab_counts(s, res)


def tab_counts(s: at.Runs, res: dict) -> None:
    """Questions per class that depend on each action (table 7's first part): each variant on the models
    of its own test."""
    out = ["| agent | variant | models | " + " | ".join(f"{g} ({len(s.groups.get(g, []))})" for g in CLASSES)
           + " | all |", "|---|---|---:|" + "---:|" * (len(CLASSES) + 1)]
    for a, an in at.AGENTS.items():
        for v in at.VARIANTS:
            t = res.get((a, v))
            if not t:
                continue
            counts = [sum(1 for k in s.groups.get(g, []) if t["diff"].get(k, 0) <= -at.DEPENDS) for g in CLASSES]
            out.append(f"| {ag1(an)} | {at.VARIANTS[v]} | {len(t['models'])} | " + " | ".join(map(str, counts))
                       + f" | {sum(counts)} |")
    bsf.write_tab("abl_matrix_counts", "\n".join(out))


# ── provenance ──────────────────────────────────────────────────────────────────────────────────
def fig_provenance(s: at.Runs, root: Path) -> None:
    name = "abl_provenance"
    cfgs = [c for c in cfg_order(s.configs)
            if any("provenance" in r for m in s.cells for r in s.recs(m, c).values())]
    rows, trows, raw = [], [], {}    # raw: the unrounded shares, so the caption rounds once
    for c in cfgs:
        eps = [e for e in s.episodes(c) if "provenance" in e]
        tot = Counter()
        for r in eps:
            tot.update({k: v for k, v in (r.get("provenance") or {}).items() if k != "iris"})
        n = sum(int((r.get("provenance") or {}).get("iris", 0)) for r in eps)
        if not n:
            continue
        acted = [any((r.get("provenance") or {}).get(x) for x in at.ACTIONS) for r in eps]
        w = [float(r.get("f1_values") or 0) for r, x in zip(eps, acted) if x]
        wo = [float(r.get("f1_values") or 0) for r, x in zip(eps, acted) if not x]
        ms = s.included([c])
        by_action = " · ".join(f"{x} {100 * tot.get(x, 0) / n:.0f}%" for x in at.ACTIONS if tot.get(x))
        counts = {"schema overview": tot.get("overview", 0), "overview and context": tot.get("both", 0),
                  "retrieved context": tot.get("context", 0), "an action": sum(tot.get(x, 0) for x in at.ACTIONS),
                  "nowhere": tot.get("unseen", 0)}
        base = {"config": c, "clabel": at.label(c), "agent": at.AGENTS.get(c.partition("_")[0], ""), "iris": n,
                "episodes": len(eps), "iris_ep": rnd(n / len(eps), 2), "by_action": by_action or "–",
                "f1_with": rnd(mean(w)), "n_with": len(w), "f1_without": rnd(mean(wo)), "n_without": len(wo),
                "k": len(ms), "models": names(ms)}
        for i, src in enumerate(SRC):
            rows.append({**base, "source": src, "k_src": i, "count": counts[src], "share": rnd(100 * counts[src] / n),
                         "head": f"{at.label(c)} · {src}"})
        trows.append({**base, **{src: rnd(100 * counts[src] / n) for src in SRC}})
        raw[c] = {**{src: 100 * counts[src] / n for src in SRC}, "f1_with": mean(w), "f1_without": mean(wo)}
    cols = ([("clabel", "configuration"), ("iris", "IRIs"), ("iris_ep", "IRIs per episode", ".2f")]
            + [(src, f"{src} (%)", ".1f") for src in SRC]
            + [("by_action", "first seen in an action, by action"),
               ("f1_with", "value F1, episodes with an action's term (%)", ".1f"), ("n_with", "episodes with one"),
               ("f1_without", "value F1, the other episodes (%)", ".1f"), ("n_without", "the other episodes"),
               ("models", "models included")])
    what = ("For each IRI of a final query, the first place the model saw it: the task (the schema overview, the "
            "retrieved context of ontology elements, SPARQL query examples and patterns, or both), else the "
            "observation of an action, else nowhere (from the model's memory, or invented). Share of all IRIs of the "
            "final queries of the open models complete in the configuration.")
    notes = ["<b>Marks</b>: a bar per configuration, split by where the IRIs of its final queries were first seen; "
             "numbers on segments of 8% or more.",
             "<b>First seen</b>: an IRI counts for the task if the schema overview or the retrieved context shows it "
             "(both: both show it); otherwise for the first action whose observation shows it, an observation never "
             "counting for an IRI its own request named; otherwise for nowhere. An IRI is shown in full or by the "
             "prefixed name kgq writes for it, as a whole term; RDF, RDFS, OWL and XSD terms are not counted "
             "(<code>provenance</code> in app/agent.py).",
             "<b>Value F1 with an action's term</b>: the episodes whose final query holds at least one IRI first seen "
             "in an action, against the others.", n_incl(s.nq or 56), N_ABL]
    if not rows:
        write_pending(name, what, needs_text(s, root, "records that store where the model first saw each IRI (recorded "
                                             "since the action ablation; the paper's records lack it)",
                                             list(s.configs)), notes)
        return
    full = {r["config"]: r for r in trows}
    bits = []
    for a in at.AGENTS:
        r = raw.get(a)
        if r:
            bits.append(f"{a.upper()}: {r['retrieved context'] + r['overview and context']:.0f}% of the IRIs are in the "
                        f"retrieved context ({r['overview and context']:.0f}% in the schema overview too), "
                        f"{r['schema overview']:.0f}% in the schema overview only, {r['an action']:.0f}% come from an "
                        f"action first, {r['nowhere']:.0f}% from nowhere; its episodes that use an action's term score "
                        f"{f1(r['f1_with'])} against {f1(r['f1_without'])}")
    caption = what + (" " + "; ".join(bits) + "." if bits else "")
    order = [at.label(c) for c in cfgs if c in full]
    tt = bsf.tip([("source", "first seen in"), ("share", "share of the IRIs (%)", ".1f"), ("count", "IRIs")]
                 + [c for c in cols if c[0] not in SRC and c[0] != "clabel"])

    def build(T):
        extra = SRC_EXTRA[mode(T)]
        rng = [extra[0], extra[1], T["S"], T["A"], T["other"]]
        y = {"field": "clabel", "type": "nominal", "sort": order, "title": None,
             "axis": {"labelLimit": 270, "domain": False, "ticks": False}}
        op = bsf.focus("hover", "pick")
        return {"width": "container", "height": 28 * len(order), "data": {"values": rows},
                "transform": [{"stack": "share", "groupby": ["clabel"], "sort": [{"field": "k_src"}],
                               "offset": "normalize", "as": ["x0", "x1"]},
                              {"calculate": "(datum.x0 + datum.x1) / 2", "as": "xm"},
                              {"calculate": "datum.x1 - datum.x0", "as": "frac"}],
                "layer": [
                    {"params": [bsf.p_hover("clabel"), bsf.p_pick("source")],
                     "mark": {"type": "bar", "height": {"band": 0.72}, "stroke": T["surface"], "strokeWidth": 2,
                              "cornerRadius": 0},
                     "encoding": {"y": y, "x": {"field": "x0", "type": "quantitative",
                                                "title": "share of the IRIs of the final queries",
                                                "axis": {"format": "%", "values": [0, 0.2, 0.4, 0.6, 0.8, 1]},
                                                "scale": {"domain": [0, 1]}},
                                  "x2": {"field": "x1"},
                                  "color": {"field": "source", "type": "nominal", "title": None, "sort": SRC,
                                            "scale": {"domain": SRC, "range": rng},
                                            "legend": {"orient": "top", "columns": 3, "columnPadding": 18,
                                                       "rowPadding": 6, "labelLimit": 0}},
                                  "opacity": op, "tooltip": tt}},
                    {"transform": [{"filter": "datum.frac >= 0.08"}],
                     "mark": {"type": "text", "fontSize": 11},
                     "encoding": {"y": y, "x": {"field": "xm", "type": "quantitative"},
                                  "text": {"field": "frac", "format": ".0%"}, "opacity": op, "tooltip": tt,
                                  "color": ({"condition": {"test": "datum.source == 'nowhere'", "value": "#efefef"},
                                             "value": "#191919"} if mode(T) == "dark" else {"value": T["ink"]})}}]}
    bsf.write_fig(name, build, caption, trows, cols, 28 * len(order) + 90,
                  hint=("Hover a segment for its values; its configuration stays in focus. Click a legend entry to "
                        "show only that source; click an empty spot to show all again."),
                  notes=notes)


# ── hand-written substitutes ───────────────────────────────────────────────────────────────────
def fig_rebuild(s: at.Runs, kinds_of, memo: dict, root: Path) -> None:
    name = "abl_rebuild"
    rows, trows, raw = [], [], {}
    what = ("For each variant that removes an action that explores the graph: the share of its episodes with at least "
            "one RUN the model wrote that does the work of a removed action, against the same share in the full agent "
            "on the same models and questions. A variant's point right of its full agent's: without the action, the "
            "model writes such queries more often. A RUN rdflib cannot read counts as no rebuild, so the shares are "
            "lower bounds.")
    notes = ["<b>Marks</b>: per variant, a point for the variant (ink) and one for its full agent on the same models "
             "and questions (grey); the bar joins the two.",
             "<b>Rebuild</b>: a RUN the model wrote that ran and that <code>app.agent.run_probe_kinds</code> reads as "
             "the work of a removed action: a label test (SEARCH), a variable predicate on a typed node (CLASS), "
             "variable predicates between two anchored nodes (PATHS), a variable predicate next to a fixed IRI "
             "(DESCRIBE); for RUN alone, any of these or a look at the schema.",
             "<b>Value F1 with a rebuild</b>: the variant's episodes with such a RUN, against the others.",
             n_incl(s.nq or 56), N_ABL]
    if kinds_of is None:
        write_pending(name, what, "The classifier of RUN queries (<code>app.agent.run_probe_kinds</code>) cannot be "
                                  "imported here.", notes)
        return
    for a, an in at.AGENTS.items():
        if a not in s.configs:
            continue
        for v in at.VARIANTS:
            c = f"{a}_{v}"
            if c not in s.configs:
                continue
            sub = {at.SUBSTITUTE[x] for x in at.REMOVED[v] if x in at.SUBSTITUTE}
            if v == "runonly":
                sub |= {"schema"}
            if not sub:
                continue
            ms = s.included([a, c])
            if not ms:
                continue
            keys = set.intersection(*[set(s.recs(m, c)) & set(s.recs(m, a)) for m in ms])
            eps, cnts = probe_counts(s, c, kinds_of, memo, keys, ms)
            beps, bcnts = probe_counts(s, a, kinds_of, memo, keys, ms)
            if not eps or not beps:
                continue
            rebuilt = [bool(sub & set(x)) for x in cnts]
            base = [bool(sub & set(x)) for x in bcnts]
            w = [float(r.get("f1_values") or 0) for r, b in zip(eps, rebuilt) if b]
            wo = [float(r.get("f1_values") or 0) for r, b in zip(eps, rebuilt) if not b]
            info = {"agent": an, "config": c, "clabel": at.label(c), "removes": removed(v),
                    "kinds": ", ".join(sorted(sub)), "episodes": len(eps), "k": len(ms), "models": names(ms),
                    "runs": rnd(mean(len(at.written_runs(r)) for r in eps), 2),
                    "drafts": rnd(mean(x.get("draft", 0) for x in cnts), 2),
                    "f1_with": rnd(mean(w)), "n_with": len(w), "f1_without": rnd(mean(wo)), "n_without": len(wo),
                    "share": rnd(100 * np.mean(rebuilt)), "base": rnd(100 * np.mean(base))}
            raw[c] = (100 * float(np.mean(rebuilt)), 100 * float(np.mean(base)))   # the caption rounds these once
            trows.append(info)
            rows += [{**info, "series": "this variant", "val": info["share"], "head": f"{at.label(c)} · this variant"},
                     {**info, "series": "the full agent, same questions", "val": info["base"],
                      "head": f"{at.label(c)} · the full agent"}]
    cols = [("clabel", "configuration"), ("kinds", "a RUN counts if it is a"),
            ("share", "episodes with such a RUN, variant (%)", ".1f"), ("base", "the same, full agent (%)", ".1f"),
            ("f1_with", "value F1, episodes with such a RUN (%)", ".1f"), ("n_with", "episodes with such a RUN"),
            ("f1_without", "value F1, the others (%)", ".1f"), ("n_without", "the other episodes"),
            ("runs", "RUNs that ran per episode", ".2f"), ("drafts", "answer drafts per episode", ".2f"),
            ("models", "models included")]
    if not rows:
        write_pending(name, what, needs_text(s, root, "variants that remove SEARCH, CLASS, PATHS or DESCRIBE, their full "
                                             "agent, and the episodes (<code>agent_traces.jsonl</code>) next to the "
                                             "records", list(s.configs)), notes)
        return
    top = max(trows, key=lambda r: raw[r["config"]][0])
    caption = what + (f" The most frequent rebuild: {top['clabel']}, {raw[top['config']][0]:.0f}% of its episodes "
                      f"(the full agent: {raw[top['config']][1]:.0f}%).")
    order = [r["clabel"] for r in trows]
    tt = bsf.tip([("series", "series"), ("val", "episodes with such a RUN (%)", ".1f")]
                 + [c for c in cols if c[0] != "clabel"])

    def build(T):
        y = {"field": "clabel", "type": "nominal", "sort": order, "title": None, "axis": {"labelLimit": 270}}
        xs = {"domain": [0, 100]}
        return {"width": "container", "height": 32 * len(order), "data": {"values": rows}, "layer": [
            {"mark": {"type": "rule", "color": T["axis"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"aggregate": "min", "field": "val", "type": "quantitative", "scale": xs},
                          "x2": {"aggregate": "max", "field": "val"}, "opacity": bsf.focus("hover")}},
            {"params": [bsf.p_hover("clabel", nearest=True), bsf.p_pick("series")],
             "mark": {"type": "point", "size": 110, "filled": True, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "val", "type": "quantitative", "scale": xs,
                                        "title": "episodes with at least one such RUN (%)"},
                          "color": {"field": "series", "type": "nominal", "title": None,
                                    "scale": {"domain": ["this variant", "the full agent, same questions"],
                                              "range": [T["focus"], T["other"]]}},
                          "opacity": bsf.focus("pick", "hover"), "tooltip": tt}}]}
    bsf.write_fig(name, build, caption, trows, cols, 32 * len(order) + 90, hint=bsf.HINT_DOTS, notes=notes)


# ── A2's aids taken apart ──────────────────────────────────────────────────────────────────────
def fig_ladder(s: at.Runs, root: Path) -> None:
    name = "abl_ladder"
    present = [c for c in at.LADDER if c in s.configs]
    desc = {"a2": "A2", "a2_nochecks": "A2 without the final-answer checks", "a2_nocoach": "A2 without the next-step coach",
            "a2_method": "the written method with A2's observations only", "a1_obs": "A1 with A2's observations",
            "a1": "A1"}

    def what_of(cs: list[str]) -> str:
        return ("Value F1 of the configurations between A1 and A2, the per-question mean of the open models complete "
                "in all of them, with its bootstrap 95% confidence interval. From the top: "
                + "; ".join(desc[c] for c in cs) + ". Light orange: A1's prompt; dark orange: the skill's method as "
                "the prompt.")
    what = what_of(LADDER_SHOW)

    def notes(m: int, planned: bool = False) -> list[str]:
        return ["<b>Marks</b>: a point per configuration at its mean value F1, the line its 95% CI.",
                "<b>Aids</b>: A2's observations are the triple patterns of PATHS and DESCRIBE, the NOTE lines under a "
                "RUN that returned nothing or failed, and the feedback on a reply the parser cannot read; the coach "
                "names the next step of the method after each observation; the checks send back a RUN or final query "
                "given before any SEARCH, CLASS, PATHS or DESCRIBE has found something, a final query never run and "
                "one that returned nothing, each at most once per episode.",
                bsf.N_VALUE, N_MEAN_F.replace("the included open models", "the open models complete in every "
                                                                          "configuration shown"), N_CI_F,
                "<b>Contrasts</b> (Table 6): for a contrast " + M("x") + " − " + M("y") + ", "
                + M(r"d_q = \bar F_x(q) - \bar F_y(q)") + " and " + M(r"\Delta = \tfrac{1}{n} \textstyle\sum_q d_q")
                + ", on the same models and questions as the figure, with the CI and the test of the variants.",
                N_TEST_D, n_holm(m, "contrasts of Table 6", planned=planned), bsf.N_SECS, N_ABL]
    if not any(c in at.COMPONENTS for c in present):
        write_pending(name, what, needs_text(s, root, "A1 (<code>a1</code>), A2 (<code>a2</code>) and at least one of "
                                             "<code>a1_obs</code>, <code>a2_method</code>, <code>a2_nocoach</code>, "
                                             "<code>a2_nochecks</code>", list(s.configs)), notes(len(at.CONTRASTS), True))
        tab_pending("abl_contrasts", "It needs A1, A2 and the configurations between them (see the figure above).")
        return
    ms = s.included(present)
    if not ms:
        write_pending(name, what, needs_text(s, root, "an open model complete in every one of "
                                             + ", ".join(f"<code>{c}</code>" for c in present), present),
                      notes(len(at.CONTRASTS), True))
        tab_pending("abl_contrasts", "No open model is complete in all of A1, A2 and the configurations between them yet.")
        return
    tests = {(x, y): t for x, y, _ in at.CONTRASTS if x in present and y in present for t in [s.contrast(x, y, ms)] if t}
    if tests:
        at.holm(tests)
    rows = []
    for c in [c for c in LADDER_SHOW if c in present]:
        pq = s.pq(ms, c)
        lo, hi = boot_ci(pq.values())
        unread = s.mean(ms, c, "format_errors")
        con = [f"− {at.label(y)}: {delta(t['d'])} ({ci_to(t['lo'], t['hi'])}), Holm p {pcell(t['holm'])}"
               for (x, y), t in tests.items() if x == c]
        method, obs, coach, checks = AIDS[c]
        rows.append({"config": c, "clabel": at.label(c), "head": f"{at.label(c)} ({c})",
                     "family": "A1's prompt" if method == "free" else "the skill's method",
                     "method": "A1's" if method == "free" else "the skill's method", "obs": obs, "coach": coach,
                     "checks": checks, "f1": rnd(mean(pq.values())), "lo": rnd(lo), "hi": rnd(hi),
                     "ci": bsf.ci_txt(lo, hi), "rowf1": rnd(s.mean(ms, c, "f1")),
                     "secs": rnd(s.mean(ms, c, "total_seconds")), "tok_k": rnd(kilo(s.mean(ms, c, "total_tokens")), 1),
                     "rep": rnd(s.mean(ms, c, "steps")), "unread": rnd(unread, 2), "n": len(pq), "k": len(ms),
                     "models": names(ms), "contrasts": "; ".join(con) or "–"})
    cols = [("clabel", "configuration"), ("method", "prompt"), ("obs", "A2's observations"), ("coach", "coach"),
            ("checks", "checks"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"), ("rowf1", "row F1 (%)", ".1f"),
            ("rep", "replies per episode", ".1f"), ("unread", "unreadable replies per episode", ".2f"),
            ("secs", "seconds per question", ".0f"), ("tok_k", "thousand tokens per question", ".1f"),
            ("n", "questions"),
            ("contrasts", "contrasts with it first")]
    sig = [(x, y, t) for (x, y), t in tests.items() if t["holm"] < SIG]
    finding = ""
    if ("a2", "a1") in tests:
        t = tests[("a2", "a1")]
        finding += f" A2 − A1: {delta(t['d'])} (95% CI {ci_to(t['lo'], t['hi'])}, Holm p {pcell(t['holm'])})."
    nt = len(tests)
    over = "the one contrast" if nt == 1 else f"the {nt} contrasts"
    none = {1: "The contrast is not", 2: "Neither contrast is"}.get(nt, f"None of the {nt} contrasts is")
    if not tests:
        finding += " No contrast of Table 6 can be computed from these configurations yet."
    elif sig:
        finding += (f" Significant after Holm's correction over {over}: "
                    + "; ".join(f"{at.label(x)} − {at.label(y)} ({delta(t['d'])})" for x, y, t in sig) + ".")
    else:
        finding += f" {none} significant after Holm's correction."
    order = [r["clabel"] for r in rows]
    tt = tips(cols, skip=("clabel",), extra=[("models", "models included")])

    def build(T):
        fam = {"domain": ["A1's prompt", "the skill's method"], "range": [T["A1"], T["A2"]]}
        y = {"field": "clabel", "type": "nominal", "sort": order, "title": None,
             "axis": {"labelLimit": 270, "labelFontWeight": 600}}
        xs = {"domain": [0, 100]}
        color = {"field": "family", "type": "nominal", "scale": fam, "title": None}
        op = bsf.focus("hover", "pick")
        return {"width": "container", "height": 40 * len(order), "data": {"values": rows}, "layer": [
            {"mark": {"type": "rule", "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "lo", "type": "quantitative", "scale": xs,
                                        "title": "value F1 (%), mean of the open models included"},
                          "x2": {"field": "hi"}, "color": color, "opacity": op, "tooltip": tt}},
            {"params": [bsf.p_hover("clabel", nearest=True), bsf.p_pick("family")],
             "mark": {"type": "point", "size": 120, "filled": True, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "f1", "type": "quantitative", "scale": xs}, "color": color,
                          "opacity": op, "tooltip": tt}},
            {"mark": {"type": "text", "align": "left", "dx": 8, "fontSize": 11, "color": T["text2"]},
             "encoding": {"y": y, "x": {"field": "hi", "type": "quantitative", "scale": xs},
                          "text": {"field": "f1", "format": ".1f"}, "opacity": op}}]}
    bsf.write_fig(name, build, what_of([r["config"] for r in rows]) + f" {len(ms)} models: {names(ms)}." + finding,
                  rows, cols, 40 * len(order) + 90,
                  hint=("Hover near a point for its values and its contrasts; its configuration stays in focus. Click "
                        "a legend entry to show only that prompt; click an empty spot to show all again."),
                  notes=notes(len(tests) or len(at.CONTRASTS)))
    out = ["| contrast | what it isolates | models | questions | Δ value F1 | 95% CI | p | Holm p | Δ row F1 |",
           "|---|---|---:|---:|---:|---|---:|---:|---:|"]
    for x, y, what_ in at.CONTRASTS:
        t = tests.get((x, y))
        if t:
            d = delta(t["d"])
            out.append(f"| {at.label(x)} − {at.label(y)} | {what_} | {len(t['models'])} | {t['n']} | "
                       f"{'**' + d + '**' if t['holm'] < SIG else d} | {ci_to(t['lo'], t['hi'])} | "
                       f"{pcell(t['p'])} | {pcell(t['holm'])} | {delta(t['rowd'])} |")
    if len(out) == 2:
        tab_pending("abl_contrasts", "No contrast between these configurations can be computed yet.")
    else:
        bsf.write_tab("abl_contrasts", "\n".join(out))


# ── what the model sees (texts produced by app/agent.py) ───────────────────────────────────────
class _Scripted:
    """A model that writes the given replies (then a FINAL), and records what it was sent."""

    def __init__(self, replies):
        self.replies, self.seen, self.last_usage, self.cache_conversation = list(replies), [], {}, False

    def chat_messages(self, system, messages, provider=None, model=None):
        self.seen.append((system, [dict(m) for m in messages]))
        return self.replies.pop(0) if self.replies else _FINAL


_Q = "```sparql\nSELECT ?x WHERE { ?x a ex:Software }\n```"
_FINAL = "FINAL:\n" + _Q
_FIRST = {"SEARCH": "SEARCH: fortran", "CLASS": "CLASS: ex:Software", "PATHS": "PATHS: ex:Software ; ex:Language",
          "DESCRIBE": "DESCRIBE: ex:E1", "RUN": "RUN:\n" + _Q}
_RUN_OBS = "1 rows x 1 columns  (0.1s)\n?x\nex:S1"            # as kgq prints one row of one column
_SEARCH_FOUND = ('"fortran": 1 matching labels\n  ENTITIES (type; incoming links)\n'
                 '    ex:Fortran "Fortran"  a ex:Language')       # as kgq prints a SEARCH that finds a label


def _episode(ag, replies, method, drop=(), aids=None, found=False):
    """One offline episode: the endpoint, the overview and the retrieved context are stubbed. found: SEARCH
    lists a matching label (it grounds a term: the coach moves on, the grounding check stays quiet)."""
    model = _Scripted(replies)
    with tempfile.TemporaryDirectory() as tmp:
        agent = ag.KGAgent(endpoint="http://kg.example/sparql", generator=model, cache_dir=tmp)
        agent.act = lambda action, arg, query, tools: (_RUN_OBS if action == "RUN" else
                                                       _SEARCH_FOUND if found and action == "SEARCH" else
                                                       f"(the observation of {action})")
        agent.overview = lambda: "(the schema overview)\n" + ag._KGQ_NEXT_LINE
        agent.context = lambda *a, **k: "(the retrieved context)"
        agent._notes = lambda kg, q, obs: []
        agent.answer("Which software is written in Fortran?", tools="all", method=method, drop=drop, aids=aids,
                     tolerant=True if method == "free" else None)
    return model.seen


def _block(lang: str, text: str, indent: str = "    ") -> list[str]:
    return [indent + f"```{lang}"] + [indent + ln for ln in text.rstrip("\n").split("\n")] + [indent + "```", ""]


def _actions(system: str) -> str:
    """The action list of a system prompt, with the line that follows it."""
    lines = system.split("\n")
    i = lines.index("Actions:")
    j = next(k for k in range(i + 1, len(lines)) if lines[k].startswith("Classes and entities"))
    return "\n".join(lines[i:j + 1])


def _entries(block: str) -> dict:
    """{action: its description} of an action list, the continuation lines joined."""
    out, cur = {}, None
    for ln in block.split("\n")[1:]:
        m = re.match(r"^  ([A-Z]+):\s+(?:<[^>]*>(?: \[[^\]]*\])*(?: ; <[^>]*>(?: \[[^\]]*\])*)*\s+)?(.*)$", ln)
        if m:
            cur = m.group(1)
            out[cur] = m.group(2).strip()
        elif cur and ln.startswith("   "):
            out[cur] += " " + ln.strip()
        else:
            cur = None
    return out


def _esc(text: str) -> str:
    """Text for a Markdown table cell inside <code>: HTML-escaped, and the characters Markdown would read
    (code spans, emphasis, links, cell borders) as entities."""
    t = html.escape(text, quote=False)
    for ch, ent in (("`", "&#96;"), ("|", "&#124;"), ("*", "&#42;"), ("_", "&#95;"), ("[", "&#91;"), ("]", "&#93;"),
                    ("\\", "&#92;")):
        t = t.replace(ch, ent)
    return t


# the site's stylesheet keeps code in table cells on one line (for identifiers); these texts are sentences
WRAP = ' style="white-space:normal;overflow-wrap:anywhere"'


def _code(text: str) -> str:
    """A text in a table cell, each line its own code span."""
    return "<br>".join(f"<code{WRAP}>{_esc(ln)}</code>" for ln in text.split("\n") if ln.strip())


def _diff(before: str, after: str) -> str:
    """A word-level difference in a table cell: struck what this variant no longer shows, marked what it shows
    instead (Material's colours for deleted and inserted text). Changes separated by a word or less are shown
    as one, so a rewritten clause reads as a clause."""
    if not after.strip():
        return f'<code{WRAP}><del class="critic">{_esc(before)}</del></code>'
    tok = lambda t: re.findall(r"\w+|[^\w\s]|\s+", t)          # noqa: E731
    a, b = tok(before), tok(after)
    ops = []
    for op in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if (op[0] != "equal" and len(ops) >= 2 and ops[-1][0] == "equal" and ops[-2][0] != "equal"
                and sum(1 for x in a[ops[-1][1]:ops[-1][2]] if x.strip()) <= 1):
            ops[-2:] = [("replace", ops[-2][1], op[2], ops[-2][3], op[4])]
        else:
            ops.append(op)
    out = []
    for op, i1, i2, j1, j2 in ops:
        if op == "equal":
            out.append(_esc("".join(a[i1:i2])))
            continue
        if i2 > i1:
            out.append(f'<del class="critic">{_esc("".join(a[i1:i2]))}</del>')
        if j2 > j1:
            out.append(f'<ins class="critic">{_esc("".join(b[j1:j2]))}</ins>')
    return f"<code{WRAP}>" + "".join(out) + "</code>"


def _pre(text: str, indent: str = "    ") -> list[str]:
    """A message as the model sees it, in a code block whose long lines wrap (fenced blocks scroll instead)."""
    body = html.escape(text.rstrip("\n"), quote=False)
    return [indent + '<div class="highlight"><pre><code style="white-space:pre-wrap;overflow-wrap:anywhere">'
            + body.replace("\n", "&#10;") + "</code></pre></div>", ""]


# kgq's own messages (.claude/skills/sparql-kg-qa/scripts/kgq.py) and the NOTE lines of A2 and a1_obs
# (app/agent.py, KGAgent._notes) that name actions, with example values where they fill in a term, and the
# actions whose observation can carry them (None: the schema overview, which every task shows)
_KGQ_TEXTS = [
    ("the last line of the schema overview", None, None),
    ("the schema overview's prefix header",
     "PREFIXES (auto-declared by `run`; declare them yourself in a final query):", None),
    ("kgq's warning under a RUN that returned nothing",
     "WARNING: EMPTY. Usual causes: a class or property the data does not use (`search`, `class`), a wrong edge "
     "direction (`paths`), a label FILTER that does not match the stored text (`search` the name), or a required "
     "triple that only some instances have (make it OPTIONAL).", {"RUN"}),
    ("kgq, when CLASS or PATHS cannot resolve a class label",
     "no class labelled 'programming language' among instantiated classes; try `search programming language`",
     {"CLASS", "PATHS"}),
    ("kgq, when CLASS profiles a class without instances",
     "ex:Empty \"empty class\" has no instances. Use `search` to find the class the data actually uses.", {"CLASS"}),
    ("kgq, when CLASS or PATHS resolves a class label",
     "resolved 'softw' -> ex:Software \"software\" (239 instances); also: ex:SoftwareTitle \"software title\" (214)",
     {"CLASS", "PATHS"}),
    ("NOTE line under a RUN that returned nothing (A2, a1_obs): a class without instances",
     "NOTE: ex:C has no instances in this graph: no node is a ex:C (SEARCH or CLASS shows the classes the data "
     "uses).", {"RUN"}),
    ("NOTE line under a RUN that returned nothing (A2, a1_obs): a declared property the data never uses",
     "NOTE: ex:p <http://ex.org/p> is never used as a property in this graph: it is a property the ontology "
     "declares, but no triple of the data uses it: use a property CLASS or PATHS shows.", {"RUN"}),
]
RUN_SH = ROOT / "scripts" / "crosskg" / "run_action_ablation.sh"


def run_stages() -> dict:
    """{configuration: stage} of the default run of run_action_ablation.sh, read from its defaults."""
    try:
        text = RUN_SH.read_text(encoding="utf-8")
    except OSError:
        return {}

    def get(name: str) -> list[str]:
        m = re.search(r'^%s="\$\{%s:?-([^}]*)\}"' % (name, name), text, re.M)
        return m.group(1).split() if m else []
    agents, out = get("AGENTS"), {}
    for stage in ("CORE", "EXTRA"):
        for c in (agents if stage == "CORE" else []) + get(f"{stage}_COMPONENTS"):
            out[c] = stage.lower()
        for v in get(f"{stage}_VARIANTS"):
            out.update({f"{a}_{v}": stage.lower() for a in agents})
    return out


def stage_text(st: str | None) -> str:
    return {"core": "core", "extra": "extra"}.get(st or "", "not in the default run")


def tab_variants(stages: dict) -> None:
    out = ["| variant | configurations | removes | actions left | stage of the default run |",
           "|---|---|---|---|---|",
           f"| the full agents | `a1`, `a2` | – | {', '.join(at.ACTIONS)} | {stage_text(stages.get('a1'))}: run again "
           f"as the baseline |"]
    for v in at.VARIANTS:
        left = [x for x in at.ACTIONS if x not in at.REMOVED[v]]
        out.append(f"| {at.VARIANTS[v]} | `a1_{v}`, `a2_{v}` | {removed(v)} | {', '.join(left)} | "
                   f"{stage_text(stages.get(f'a1_{v}'))} |")
    bsf.write_tab("abl_variants", "\n".join(out))
    prompt = {"free": "A1's", "skill": "the skill's method"}
    out = ["| configuration | prompt | A2's observations | next-step coach | final-answer checks | stage of the default run |",
           "|---|---|---|---|---|---|"]
    for c in at.LADDER:
        method, obs, coach, checks = AIDS[c]
        out.append(f"| {at.label(c)} (`{c}`) | {prompt[method]} | {obs} | {coach} | {checks} | "
                   f"{stage_text(stages.get(c))} |")
    bsf.write_tab("abl_components", "\n".join(out))


def tab_params(s: at.Runs, sp: at.Runs, stages: dict) -> None:
    """The parameters of the statistics, read from the code."""
    nq = s.nq or sp.nq
    n_var = sum(1 for c in stages if c.startswith("a1_") and c.partition("_")[2] in at.VARIANTS)
    rows = [
        ("resamples of the permutation test and of the bootstrap", f"{REPS:,}", "`REPS`, matwerk_tables.py"),
        ("random seed of each test and each interval", f"{SEED_P} (test), {SEED_B} (interval), numpy's "
         "`default_rng`", "`perm_test`, `boot_ci`"),
        ("confidence interval", "95%: the 2.5th and 97.5th percentiles of the resampled means", "`boot_ci`"),
        ("a model's cell enters a test if it holds at least",
         f"{MIN_SHARE:.0%} of the questions ({int(np.ceil(MIN_SHARE * nq))} of {nq})", "`MIN_SHARE`"),
        ("models in the means and tests", f"the {len(OPEN)} open models; {and_join(NAME[m] for m in API)} and any "
         "other model per model only", "`OPEN`, `API`"),
        ("a question depends on an action if removing it costs at least", f"{at.DEPENDS:.0f} points of value F1 "
         "(open-model mean)", "`DEPENDS`, action_tables.py"),
        ("significance level, after Holm's correction", f"{SIG}", "the bold Δ of the tables"),
        ("variant tests corrected together", f"{n_var} variants × {len(at.AGENTS)} agents = {n_var * len(at.AGENTS)} in "
         "the default run (every variant test present, both agents)", "`variant_tests`"),
        ("contrasts of A2's aids corrected together", f"{len(at.CONTRASTS)}", "`CONTRASTS`, action_tables.py"),
        ("replies per episode", f"{MAX_STEPS} with an action, then one asked for the final query",
         "`MAX_STEPS`, run.sh"),
        ("a refused action", "spends a reply; counted in `blocked_actions`, not in `tool_calls`", "app/agent.py"),
        ("a predicted query that timed out after more than 120 s", "charged 120 seconds", "`load`, action_tables.py"),
        ("records left out", "errors, and questions whose gold query returns nothing (`gold_rows` = 0)", "`load`"),
        ("association of an action with value F1 (Figure 2)", "shown where both groups have at least 5 episodes",
         "`table_association`, action_tables.py"),
    ]
    out = ["| parameter | value | in the code |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in rows]
    bsf.write_tab("abl_params", "\n".join(out))


def paths_example(sp: at.Runs, ag):
    """A real PATHS observation of A1 (complete: the episode file keeps 400 characters) that A2's
    observations rewrite as triple patterns: (model, question, raw, bound)."""
    best = None
    for m in sp.models:
        for k, r in sorted(sp.recs(m, "a1").items()):
            for st in r.get("_trace") or []:
                obs = str(st.get("observation") or "")
                if st.get("action") != "PATHS" or len(obs) >= 400 or obs.count("\n  [") < 3:
                    continue
                bound = ag._bind_obs("PATHS", obs)
                if bound != obs and (best is None or len(obs) < len(best[2])):
                    best = (m, k[1], obs, bound)
    return best


def tab_design(sp: at.Runs, stages: dict) -> None:
    try:
        import app.agent as ag
    except Exception as e:                                  # noqa: BLE001
        msg = f"The texts are produced by `app/agent.py`, which cannot be imported here ({e})."
        tab_pending("abl_design", msg)
        tab_pending("abl_aids", msg)
        return
    out = []
    g_full = ag.KGAgent._ground_gate(Counter(), [], frozenset())
    base = {meth: _episode(ag, [_FINAL], meth) for meth in ("free", "skill")}
    b_last = {k: v[0][1][0]["content"].splitlines()[-1] for k, v in base.items()}
    b_ent = {k: _entries(_actions(v[0][0])) for k, v in base.items()}
    for v in at.VARIANTS:
        drop = frozenset(at.REMOVED[v])
        first = next(x for x in at.ACTIONS if x in drop)
        ep = {meth: _episode(ag, [_FIRST[first], _FINAL], meth, drop) for meth in ("free", "skill")}
        blocks = {k: _actions(e[0][0]) for k, e in ep.items()}
        left = [x for x in at.ACTIONS if x not in drop] + ["FINAL"]
        st = stages.get(f"a1_{v}")
        out += [f'=== "{at.VARIANTS[v]}"', ""]
        out += [f"    `a1_{v}` and `a2_{v}` remove {removed(v)}; {and_join(left)} are left "
                + (f"(stage *{st}* of the default run)" if st else "(defined in the code, not in the default run)")
                + ". Everything else is the full agent's: the question, the retrieved context, the schema overview, "
                  "the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: "
                  "what the full agent shows and this variant does not; marked: what this variant shows instead):", ""]
        rows = []
        notice = {k: b.split("\n")[-2] for k, b in blocks.items()}          # the line after the list
        rows.append(("after the list of actions", _code(notice["free"]),
                     "*the same*" if notice["skill"] == notice["free"] else _code(notice["skill"])))
        ents = {k: _entries(b) for k, b in blocks.items()}
        for x in left:
            cells = []
            for meth in ("free", "skill"):
                was, now = b_ent[meth].get(x, ""), ents[meth].get(x, "")
                cells.append("*unchanged*" if was == now else _diff(was, now))
            if any(c != "*unchanged*" for c in cells):
                rows.append((f"the entry of {x}", *cells))
        cells = []
        for meth in ("free", "skill"):
            was, now = b_last[meth], ep[meth][0][1][0]["content"].splitlines()[-1]
            cells.append(f"*unchanged:* {_code(now)}" if was == now else _diff(was, now))
        rows.append(("the task's last line", *cells))
        refusal = {k: e[1][1][-1]["content"] for k, e in ep.items()}
        rows.append((f"{first}, written anyway", _code(refusal["free"]),
                     _code(refusal["skill"])))
        g_var = ag.KGAgent._ground_gate(Counter(), [], drop)
        if g_var is None:
            rows.append(("A2's grounding check", "–", "never fires: no action that grounds a term is left"))
        elif g_var[1] != g_full[1]:
            rows.append(("A2's grounding check", "–", _diff(g_full[1], g_var[1])))
        if "RUN" in drop:
            rows.append(("a draft or a final query", "nothing runs: the model writes its final query without seeing a "
                         "result", "nothing runs, neither the model's drafts nor A2's run of a final query the model "
                         "never ran; of the three checks only the grounding check is left"))
        out += ["    | what the model sees | A1 | A2 |", "    |---|---|---|"]
        out += [f"    | {a} | {b} | {c} |" for a, b, c in rows]
        out += ["", f"    A refused action runs nothing: the reply is spent (it counts against the {STEPS_WORD}), and "
                "`blocked_actions` counts it.", ""]
        diffs = []
        for what, text, src in _KGQ_TEXTS:
            if src is not None and not (src - drop):
                continue                                   # no action left that could show it
            before = ag._KGQ_NEXT_LINE if text is None else text
            after = ag._scrub(ag._scrub_overview(before, drop), drop)
            if after != before:
                diffs.append((what, _diff(before, after)))
        if diffs:
            out += ["    The program's other texts name only the actions that are left: kgq's messages and the NOTE "
                    "lines, as they read in this variant (example terms):", "",
                    "    | where the model sees it | the text |", "    |---|---|"]
            out += [f"    | {w} | {d} |" for w, d in diffs]
            out += [""]
        out += ['    ??? example "The list of actions in the system prompt: A1, then A2"', ""]
        out += _block("text", blocks["free"], "        ") + _block("text", blocks["skill"], "        ")
    bsf.write_tab("abl_design", "\n".join(out))

    # the configurations between A1 and A2
    plain = _episode(ag, ["no action here", "SEARCH: fortran", _FINAL], "free")
    obs_a1 = _episode(ag, ["no action here", "SEARCH: fortran", _FINAL], "free",
                      aids={"triples": True, "notes": True, "protocol": True})
    full = _episode(ag, ["SEARCH: fortran", _FINAL, _FINAL, _FINAL], "skill")
    meth = _episode(ag, ["SEARCH: fortran", _FINAL], "skill", aids={"coach": False, "checks": False})
    noco = _episode(ag, ["SEARCH: fortran", _FINAL, _FINAL, _FINAL], "skill", aids={"coach": False})
    noch = _episode(ag, ["SEARCH: fortran", _FINAL], "skill", aids={"checks": False}, found=True)
    last = lambda seen: seen[0][1][0]["content"].splitlines()[-1]  # noqa: E731
    announce = lambda seen: next(ln for ln in seen[0][0].split("\n") if "OBSERVATION" in ln).strip()  # noqa: E731
    ex = paths_example(sp, ag)
    out = ['=== "A1"', "",
           f"    `a1`, the LLM-guided agent. The prompt lists the actions and the rules, and the model chooses every "
           f"action; the task ends in `{last(plain)}`" + ("" if last(plain).endswith(".") else ".")
           + " It sees kgq's output as it is, gets no NOTE lines, no next step "
           f"and no check, and a reply the parser cannot read gets:", ""]
    out += _pre(plain[1][1][-1]["content"])
    if ex:
        out += [f"    A PATHS observation as A1 saw it ({NAME.get(ex[0], ex[0])}, question `{ex[1]}`; the paper's "
                f"records):", ""]
        out += _block("text", ex[2])
    out += ['=== "A1 with A2\'s observations"', "",
            "    `a1_obs`: A1's prompt and task, no coach and no checks, with the three aids that are observations and "
            "diagnostics: PATHS and DESCRIBE observations written as triple patterns to copy; NOTE lines under a RUN "
            "that returned nothing or failed, saying what in the query cannot match, each checked on the endpoint; and "
            "the longer feedback on a reply the parser cannot read:", ""]
    out += _pre(obs_a1[1][1][-1]["content"])
    if ex:
        out += ["    The same PATHS observation, written as triple patterns (`_bind_obs`): the entity end replaces its "
                "variable, so each line can be copied into a query.", ""]
        out += _block("text", ex[3])
    out += ['=== "A2, written method and observations"', "",
            f"    `a2_method`: the skill's method is the system prompt, with A2's observations, but without the coach "
            f"and the checks. The prompt says `{announce(meth)}` where A2's says `{announce(full)}`; the task ends in "
            f"`{last(meth)}` instead of `{last(full)}`; an observation carries no next step, and a final query is taken "
            f"as it is.", ""]
    out += ['=== "A2 without the coach"', "",
            "    `a2_nocoach`: `a2_method` with the final-answer checks. Each check fires at most once per episode, so a "
            "model can always insist. A final query given before any SEARCH, CLASS, PATHS or DESCRIBE has found "
            "something gets the first message; the same query, given again but never run, is run by the program, which "
            "shows its rows:", ""]
    out += _pre("\n\n".join(m[1][-1]["content"] for m in noco[2:4]))
    out += ['=== "A2 without the checks"', "",
            f"    `a2_nochecks`: `a2_method` with the next-step coach. The prompt says `{announce(noch)}`, the task ends "
            f"in `{last(noch)}`, and every observation ends in the next step of the method; a final query is taken as it "
            f"is. After a SEARCH:", ""]
    out += _pre(noch[1][1][-1]["content"])
    out += ['=== "A2"', "",
            "    `a2`, the skill-guided agent: the skill's method, A2's observations, the coach and the checks. The checks "
            "send back a RUN or final query given before any SEARCH, CLASS, PATHS or DESCRIBE has found something, a "
            "final query never run (the program runs it and shows its rows) and a final query that returned nothing. "
            "The first two, as the model sees them:", ""]
    out += _pre("\n\n".join(m[1][-1]["content"] for m in full[2:4]))
    bsf.write_tab("abl_aids", "\n".join(out))


# ── main ────────────────────────────────────────────────────────────────────────────────────────
FRAGMENTS_FIG = ["abl_usage", "abl_assoc", "abl_forest", "abl_class", "abl_model", "abl_matrix", "abl_provenance",
                 "abl_rebuild", "abl_ladder"]
FRAGMENTS_TAB = ["abl_status", "abl_variants", "abl_components", "abl_design", "abl_aids", "abl_params", "abl_effects",
                 "abl_contrasts", "abl_matrix_counts", "abl_probes", "abl_budget"]


def check_no_mail() -> None:
    """No e-mail address, whole or cut after its @, in any fragment the page includes: bsf.leak() finds nothing in
    the text between the tags ("[...]@domain" is the mask); and no path of this machine's home folder. A fragment
    with either is removed, and the build stops."""
    home = {h.lower() for h in (str(Path.home()), Path.home().as_posix(), json.dumps(str(Path.home()))[1:-1])
            if len(h) > 3}                                         # as written, with / and JSON-escaped
    for p in [bsf.FIG / f"{n}.html" for n in FRAGMENTS_FIG] + [bsf.TAB / f"{n}.md" for n in FRAGMENTS_TAB]:
        if not p.exists():
            continue
        for t in (html.unescape(x) for x in re.split(r"<[^>]*>", p.read_text(encoding="utf-8"))):
            left = bsf.leak(t)
            if left or any(h in t.lower() for h in home):
                p.unlink()
                raise SystemExit(f"build_site_ablation: {'an e-mail address' if left else 'a local path'} in "
                                 f"{p.name}; fragment removed")


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results" / "action_ablation",
                    help="the ablation's records (default: results/action_ablation)")
    ap.add_argument("--paper", type=Path, default=ROOT / "results" / "crosskg_v2",
                    help="the paper's records (default: results/crosskg_v2)")
    ap.add_argument("--docs", type=Path, default=ROOT / "docs",
                    help="write the fragments under <docs>/assets (default: the site's docs)")
    a = ap.parse_args()
    bsf.FIG, bsf.TAB = a.docs / "assets" / "fig", a.docs / "assets" / "tab"
    bsf.FIG.mkdir(parents=True, exist_ok=True)
    bsf.TAB.mkdir(parents=True, exist_ok=True)
    for name in FRAGMENTS_FIG:                    # never leave a stale figure behind
        (bsf.FIG / f"{name}.html").unlink(missing_ok=True)
    for name in FRAGMENTS_TAB:
        (bsf.TAB / f"{name}.md").unlink(missing_ok=True)

    s, sp = at.Runs(a.root), at.Runs(a.paper)
    report(sp, a.paper, "paper records")
    report(s, a.root, "ablation records")
    bench_rows = json.loads(bsf.BENCH.read_text(encoding="utf-8"))
    bench = {q["id"]: q for q in bench_rows}
    kinds_of = at._probe_kinds()
    memo: dict = {}
    stages = run_stages()
    n_var = sum(1 for c in stages if c.startswith("a1_") and c.partition("_")[2] in at.VARIANTS)

    tab_status(s, a.root, sp, a.paper)
    tab_variants(stages)
    tab_params(s, sp, stages)
    fig_usage(sp, a.paper)
    fig_assoc(sp, a.paper)
    tab_probes(sp, kinds_of, memo, a.paper)
    tab_budget(sp, bench_rows)
    tab_design(sp, stages)

    res = at.variant_tests(s)
    rows = fig_forest(s, res, a.root, n_var * len(at.AGENTS))
    tab_effects(rows)
    fig_class(s, res, a.root)
    fig_model(s, a.root)
    fig_matrix(s, res, bench, a.root)
    fig_provenance(s, a.root)
    fig_rebuild(s, kinds_of, memo, a.root)
    fig_ladder(s, a.root)
    check_no_mail()

    if res:
        sig = sorted((k for k, t in res.items() if t["holm"] < SIG), key=lambda k: res[k]["d"])
        print(f"variant tests: {len(res)} (one Holm family), significant after Holm: "
              + (", ".join(f"{k[0]}_{k[1]} {delta(res[k]['d'])}" for k in sig) or "none"))
    done = [n for n in FRAGMENTS_FIG if 'class="vl-chart"' in (bsf.FIG / f"{n}.html").read_text(encoding="utf-8")]
    print(f"wrote {len(FRAGMENTS_FIG)} figures ({len(done)} with data: {', '.join(done) or 'none'}) to "
          f"{rel(bsf.FIG)} and {len(FRAGMENTS_TAB)} tables to {rel(bsf.TAB)}")
    missing = [n for n in FRAGMENTS_FIG if not (bsf.FIG / f"{n}.html").exists()] + \
              [n for n in FRAGMENTS_TAB if not (bsf.TAB / f"{n}.md").exists()]
    if missing:
        print("not written: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
