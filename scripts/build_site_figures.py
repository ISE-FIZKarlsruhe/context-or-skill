#!/usr/bin/env python3
"""
build_site_figures.py — the figures and tables of the project site (docs/), computed from the records.

    python scripts/build_site_figures.py            # writes docs/assets/fig/*.html, docs/assets/tab/*.md
    python scripts/build_site_figures.py --check    # also prints the values the pages quote

Every figure is a Vega-Lite specification (one for the light and one for the dark theme) inlined in an
HTML snippet with its caption, a collapsible table of the numbers it shows and a collapsible note on how they
are computed (formulas and parameters); the pages include the snippets (pymdownx.snippets) and
docs/javascripts/charts.js renders them. Means, confidence intervals and tests come from
scripts/crosskg/matwerk_tables.py, so they are the numbers of the paper's tables.

Colours follow one rule across the site: single passes blue, agents orange (A1 light, A2 dark when the two
agents are compared), magnitudes a blue ramp, answer outcomes the status palette, and a group in focus ink
against grey; models are never told apart by colour alone.

Interaction follows one rule too. The tooltip of a mark lists the fields of its row in the figure's data
table. Hovering a mark keeps its entity (the configuration, the model, the question) in focus across the
figure and fades the rest. A click on a legend entry shows only that series (shift-click adds one, a click on
an empty spot shows all again). Only the scatter of value F1 against seconds zooms and pans.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "crosskg"))
from matwerk_tables import API, CFGS, CLASSES, LABEL, NAME, OPEN, TESTS, Study, boot_ci, perm_test  # noqa: E402

FIG = ROOT / "docs" / "assets" / "fig"
TAB = ROOT / "docs" / "assets" / "tab"
# The family names are quoted: unquoted, "Source Sans 3" is not a valid CSS family (its last word is a number), so
# browsers dropped the whole list, drew the text in the page's serif and measured it in canvas's default font.
FONT = '"Source Sans 3", "Source Sans Pro", system-ui, -apple-system, "Segoe UI", sans-serif'
SCHEMA = "https://vega.github.io/schema/vega-lite/v5.json"
FAMILY = {c: ("single pass" if c.startswith("S") else "agent") for c in CFGS}
# parameters as the developers state them; the two gpt-oss models are mixtures of experts (OpenAI's gpt-oss model
# card: 20.9B parameters in all and 3.6B active per token, 116.8B and 5.1B)
PARAMS = {"ministral-3:8b": "8B", "qwen3.5:9b": "9B", "gemma4:12b": "12B",
          "gpt-oss:20b": "21B (3.6B active, mixture of experts)", "qwen3.5:27b": "27B",
          "olmo-3.1:32b-instruct": "32B", "gpt-oss:120b": "117B (5.1B active, mixture of experts)"}
DEV = {"ministral-3:8b": "Mistral AI", "qwen3.5:9b": "Alibaba", "gemma4:12b": "Google", "gpt-oss:20b": "OpenAI",
       "qwen3.5:27b": "Alibaba", "olmo-3.1:32b-instruct": "Ai2", "gpt-oss:120b": "OpenAI",
       "claude-opus-5-5": "Anthropic"}
REASON = {"gpt-oss:20b": "lowest effort (cannot be off)", "gpt-oss:120b": "lowest effort (cannot be off)",
          "qwen3.5:9b": "off", "qwen3.5:27b": "off", "gemma4:12b": "off", "ministral-3:8b": "no reasoning mode",
          "olmo-3.1:32b-instruct": "no reasoning mode", "claude-opus-5-5": "adaptive thinking, medium effort"}
BENCH = ROOT / "data" / "benchmark" / "matwerk-cq-v2.2.1.json"
PUBLISHED = ROOT / "data" / "benchmark" / "matwerk-published-queries-v2.2.1.json"
# US$ per million tokens at which the records are costed (PRICING in scripts/eval_odp_ablation.py): new input,
# cache writes, cache reads, output. fig_opus_cost checks that they reproduce the recorded cost of every record.
PRICE = {"claude-opus-5-5": (4.00, 5.00, 0.20, 20.00), "claude-fable-5-2": (8.00, 10.00, 0.20, 40.00)}

# ── themes: the validated palette (light/dark steps of the same hues) ─────────────────────────
# `steps` is the ordinal blue of the edge counts (classes_count): validate_palette.js --ordinal passes in both
# modes (the lightest step of `ramp` is too faint for a bar on the surface; the heatmap labels its cells).
LIGHT = dict(surface="#ffffff", ink="#191919", text2="#666666", grid="#e7e7e7", axis="#c2c2c2",
             S="#257de0", A="#f47230", A1="#f9a272", A2="#d4520f", focus="#191919", other="#9c9c9c",
             good="#0aac23", warning="#fbb315", serious="#f18a59", critical="#dc3c3d",
             ramp=["#cce3fd", "#9dc8f7", "#519ced", "#2370cd", "#0e3d7e"], cell_dark="#ffffff", cell_light="#191919",
             steps=["#7fb5f1", "#4f97e8", "#2370cd", "#1a5aa8", "#0e3d7e"])
DARK = dict(surface="#191919", ink="#efefef", text2="#9c9c9c", grid="#303030", axis="#474747",
            S="#338ced", A="#e76624", A1="#f6a06d", A2="#c9561c", focus="#efefef", other="#6b6b6b",
            good="#0aac23", warning="#fbb315", serious="#f18a59", critical="#dc3c3d",
            ramp=["#17304d", "#1b4f8a", "#2370cd", "#6aabf1", "#cce3fd"], cell_dark="#191919", cell_light="#efefef",
            steps=["#2d5f9f", "#2f78cc", "#4a98ee", "#7db6f3", "#b5d6fa"])
THEMES = {"light": LIGHT, "dark": DARK}
NARROW = 520            # px of the chart's container below which labels and legends take their short forms


def config(T: dict) -> dict:
    return {
        "font": FONT, "background": None, "view": {"stroke": None},
        "axis": {"labelColor": T["text2"], "titleColor": T["text2"], "gridColor": T["grid"],
                 "domainColor": T["axis"], "tickColor": T["axis"], "labelFontSize": 12, "titleFontSize": 12,
                 "titleFontWeight": "normal", "labelFont": FONT, "titleFont": FONT},
        "axisX": {"titleLimit": {"expr": "width"}},     # a long title on a narrow plot ends in "…", not off the edge
        "legend": {"labelColor": T["text2"], "titleColor": T["text2"], "labelFontSize": 12, "titleFontSize": 12,
                   "titleFontWeight": "normal", "orient": "top", "symbolSize": 90, "labelLimit": 300,
                   "columns": {"expr": f"containerSize()[0] < {NARROW} ? 1 : 0"}},   # a phone: one entry per row
        "header": {"labelColor": T["ink"], "titleColor": T["text2"], "labelFontSize": 13, "titleFontSize": 12,
                   "labelFont": FONT, "titleFont": FONT, "labelFontWeight": 600},
        "text": {"color": T["ink"], "font": FONT, "fontSize": 12},
        "title": {"color": T["ink"], "font": FONT},
        "bar": {"cornerRadiusEnd": 4},
        "tick": {"thickness": 2},
        "line": {"strokeWidth": 2},
        "point": {"size": 90, "filled": True},
        "scale": {"bandPaddingInner": 0.25},
    }


def fam_scale(T: dict) -> dict:
    return {"domain": ["single pass", "agent"], "range": [T["S"], T["A"]]}


def agent_scale(T: dict) -> dict:
    return {"domain": ["A1 LLM-guided", "A2 skill-guided"], "range": [T["A1"], T["A2"]]}


# ── output ──────────────────────────────────────────────────────────────────────────────────────
def table_html(rows: list[dict], cols: list[tuple]) -> str:
    """The data table of a figure. A column is (key, title) or (key, title, format); with a d3-format specifier
    a number is printed as the tooltip prints it. Columns of numbers align right ("num"); a column of long text
    ("txt") wraps, while every other cell stays on one line (site.css)."""
    def isnum(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    num = [any(isnum(r.get(c[0])) for r in rows) for c in cols]
    kind = ["num" if n else ("txt" if any(len(str(r.get(c[0]) or "")) > 32 for r in rows) else "")
            for c, n in zip(cols, num)]
    cls = lambda k: f' class="{k}"' if k else ""  # noqa: E731
    head = "".join(f"<th{cls(k)}>{html.escape(c[1])}</th>" for c, k in zip(cols, kind))
    body = "".join("<tr>" + "".join(f"<td{cls(k)}>{html.escape(pyfmt(r.get(c[0]), c[2] if len(c) > 2 else None))}</td>"
                                    for c, k in zip(cols, kind)) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.1f}" if abs(v) < 1000 else f"{v:,.0f}"
    return str(v)


def pyfmt(v, spec: str | None = None) -> str:
    """A value as the tooltip prints it with the d3-format specifier `spec` (minus sign U+2212). The figures round
    every number to the precision shown before it reaches d3 and Python, which round ties differently."""
    if v is None or isinstance(v, str) or not spec:
        return fmt(v)
    cur = spec.startswith("$")
    out = format(v, spec[1:] if cur else spec)
    if cur:
        out = "-$" + out[1:] if out.startswith("-") else "$" + out
    return out.replace("-", "−")


def write_fig(name: str, build, caption: str, rows: list[dict], cols: list[tuple], height: int | None = None, *,
              hint: str | None = None, notes: list[str] | str | None = None, wide: bool = False) -> None:
    """One figure: the specification for each theme, the caption and the data table. Optional: a reading hint
    for the toolbar of charts.js, notes on how the numbers are computed (HTML; formulas typeset by MathJax), and
    `wide`, which offers the enlarged view."""
    caption = re.sub(r"^<b>Figure \d+\.</b>\s*", "", caption)   # numbered per page by the stylesheet
    specs = {}
    for th, T in THEMES.items():
        spec = build(T)
        spec.setdefault("$schema", SCHEMA)
        spec["config"] = config(T)
        spec.setdefault("description", html.unescape(re.sub(r"<[^>]+>", "", caption)))
        specs[th] = json.dumps(spec, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    attrs = f' style="min-height:{height}px"' if height else ""
    if hint:
        attrs += f' data-hint="{html.escape(hint)}"'
    if wide:
        attrs += ' data-wide="1"'
    how = ""
    if notes:
        items = [notes] if isinstance(notes, str) else list(notes)
        how = ('<details class="fig-how"><summary>How it is computed</summary><ul>'
               + "".join(f"<li>{n}</li>" for n in items) + "</ul></details>\n")
    out = (f'<figure class="fig" id="fig-{name}">\n'
           f'<div class="vl-chart"{attrs}>'
           f'<script type="application/json" class="vl-light">{specs["light"]}</script>'
           f'<script type="application/json" class="vl-dark">{specs["dark"]}</script></div>\n'
           f'<figcaption>{caption}</figcaption>\n'
           f'<details class="fig-data"><summary>Data</summary>{table_html(rows, cols)}</details>\n'
           f'{how}'
           f'</figure>\n')
    (FIG / f"{name}.html").write_text(out, encoding="utf-8")


def write_tab(name: str, md: str, cls: str | None = None) -> None:
    """A table for a page to include. `cls` wraps it in <div class="..." markdown>: "tab-compact" (site.css) lets a
    table of many columns fit the text width (headers wrap, numbers stay on one line); with "tab-text" its columns
    of text wrap as well."""
    if cls:
        md = f'<div class="{cls}" markdown>\n\n{md.rstrip()}\n\n</div>'
    (TAB / f"{name}.md").write_text(md.rstrip() + "\n", encoding="utf-8")


_MAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
# What a cut leaves of an address (the records keep the first 400 characters of an observation): a local part that
# ends in a word character, "@", no complete domain but at most its first label, and then the cut: the end of the
# text, an ellipsis ("..." or "…") or a clip's "[... N more characters]". A language tag after a quoted literal
# ("..."@en) has a quote before the "@"; text that goes on after the "@" is no cut ("NFDI@MPG workshop", an IRI's
# "#label@en>"); neither changes.
_MAIL_CUT = re.compile(r"[\w.+-]*\w@(?![\w-]+(?:\.[\w-]+)+)[\w-]*\.?(?:\.{2,}|…|(?=\s*\[\.\.\.)|(?=\s*\Z))")


def mask(text: str) -> str:
    """E-mail addresses shown on the site keep only their domain (they are in the graph, but the site need not repeat
    them): [...]@domain. An address that a cut ends before or inside its domain keeps nothing: [...]@…"""
    return _MAIL_CUT.sub("[...]@…", _MAIL.sub(r"[...]@\1", text or ""))


def leak(text: str) -> str | None:
    """What mask() would still change in `text` (an address left whole, or cut after its "@"), with some context;
    None when there is nothing. The builders run it over every text they write, so one definition decides."""
    t = text or ""
    for rx in (_MAIL, _MAIL_CUT):
        m = rx.search(t)
        if m:
            return t[max(0, m.start() - 24):m.end() + 12]
    return None


def strings(obj):
    """Every string in a JSON-like object, keys included."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from strings(v)


# ── reading aids shared by the figures ──────────────────────────────────────────────────────────
FADE = 0.2              # opacity of the marks out of focus while a series or an entity is in focus
LINES = {"S0": ["zero-shot"], "S1": ["ontology", "elements"], "S2": ["SPARQL query", "examples"], "S3": ["patterns"],
         "S4": ["S1 + S2"], "S5": ["S1 + S2", "+ S3"], "A1": ["LLM-guided", "agent"], "A2": ["skill-guided", "agent"]}
ZOOM = {"name": "zoom", "bind": "scales",
        "select": {"type": "interval", "zoom": "wheel![event.shiftKey]",
                   "translate": "[pointerdown[event.pointerType === 'mouse'], window:pointerup] > window:pointermove!"}}
HINT_BARS = ("Hover a bar for its values. Click a legend entry to show only that series; click an empty spot "
             "to show all again.")
HINT_DOTS = ("Hover near a point for its values; its row stays in focus. Click a legend entry to show only that "
             "series; click an empty spot to show all again.")
HINT_PANELS = ("Hover a bar for its values; the configuration stays in focus in every panel. Click a legend entry "
               "to show only that series; click an empty spot to show all again.")


def r1(x, n: int = 1):
    """x rounded to the precision shown (and never −0.0)."""
    return None if x is None else round(float(x), n) + 0.0


def ci_txt(lo, hi) -> str:
    return "–" if lo is None or hi is None else f"{lo:.1f}–{hi:.1f}"


def pc(p) -> str:
    return "–" if p is None else ("<0.001" if p < 0.001 else f"{p:.3f}")


def cfgl(c: str) -> str:
    return f"{c} {LABEL[c]}"


def usd(m: str, x: dict | None) -> str:
    """US$ per question: recorded for the API models; an open model costs GPU time only."""
    if not x:
        return "–"
    return f"${x['usd']:.3f}" if m in API or m == FABLE else "none (own GPU)"


_CI: dict = {}


def model_ci(s: Study, m: str, c: str):
    """Bootstrap 95% CI of one model's value F1 over its questions, in record order (as fable_rows has it)."""
    k = (id(s), m, c)
    if k not in _CI:
        _CI[k] = boot_ci([float(r.get("f1_values") or 0) for r in s.recs(m, c).values()])
    return _CI[k]


def tip(cols: list[tuple], head: str | None = "head", skip: tuple = ()) -> list[dict]:
    """Tooltip fields from the data table's columns; vega-tooltip prints the entry titled "title" as the heading."""
    out = [{"field": head, "type": "nominal", "title": "title"}] if head else []
    for c in cols:
        if c[0] in skip:
            continue
        d = {"field": c[0], "title": c[1], "type": "nominal"}
        if len(c) > 2 and c[2]:
            d.update(type="quantitative", format=c[2])
        out.append(d)
    return out


def p_hover(*fields: str, nearest: bool = False, name: str = "hover") -> dict:
    """The pointer puts the mark's entity in focus; nearest: the closest point counts, not only the one hit."""
    sel = {"type": "point", "fields": list(fields), "on": "pointerover", "clear": "pointerout"}
    if nearest:
        sel["nearest"] = True
    return {"name": name, "select": sel}


def p_pick(field: str) -> dict:
    """A click on a legend entry keeps only that series in focus."""
    return {"name": "pick", "select": {"type": "point", "fields": [field]}, "bind": "legend"}


def focus(*params: str, on: float = 1, off: float = FADE) -> dict:
    """Opacity: full where every param holds (an empty param holds everywhere), faded elsewhere."""
    preds = [{"param": p} for p in params]
    return {"condition": {"test": preds[0] if len(preds) == 1 else {"and": preds}, "value": on}, "value": off}


def band(px: int = 24, share: float = 0.62, ch: str = "x") -> dict:
    """Bar thickness: a share of the band, at most px."""
    return {"expr": f"min({px}, bandwidth('{ch}') * {share})"}


# px per configuration from which the x labels carry the names: at 12 px the widest line, "SPARQL query", is 71 px
# and its neighbours' 46 and 42 px, so two neighbouring labels need about 65 px between their centres
X_STEP = 66


def ax_cfg_x(**extra) -> dict:
    """Axis of the configurations along x: the ID and, where a column is wide enough, what the model gets."""
    lines = json.dumps({c: [c] + LINES[c] for c in CFGS}, ensure_ascii=False)
    step = "abs(range('x')[1] - range('x')[0]) / max(1, length(domain('x')))"
    return {"labelAngle": 0, "labelLineHeight": 14,
            "labelExpr": f"{step} < {X_STEP} ? datum.label : {lines}[datum.label]", **extra}


def ax_cfg_y(**extra) -> dict:
    """Axis of the configurations along y: the ID and its label where the chart is wide enough."""
    names = json.dumps({c: cfgl(c) for c in CFGS}, ensure_ascii=False)
    return {"labelExpr": f"containerSize()[0] < {NARROW} ? datum.label : " + names + "[datum.label]", "labelLimit": 230,
            **extra}


def M(tex: str) -> str:
    """An inline formula; docs/javascripts/mathjax.js typesets elements of class arithmatex only."""
    return f'<span class="arithmatex">\\({tex}\\)</span>'


N_VALUE = ("<b>Value F1</b> compares the set " + M("V_p") + " of all values the result of the final query binds "
           "with the set " + M("V_g") + " of the gold result: " + M(r"P = |V_p \cap V_g| \,/\, |V_p|") + ", "
           + M(r"R = |V_p \cap V_g| \,/\, |V_g|") + ", " + M(r"F_1 = 2PR \,/\, (P + R)") + ", in %. Column order "
           "and layout do not matter; a query that does not parse, fails or is cut off scores 0.")
N_ROW = ("<b>Row F1</b> applies the same formula to the sets of rows, a row being the tuple of its values, so "
         "every extra or missing column costs.")
N_OPEN = ("<b>Mean of the open models</b>: each question's F1 is averaged over the seven open models, "
          + M(r"\bar F_q = \tfrac{1}{7} \textstyle\sum_m F_{m,q}") + ", and then over the questions, "
          + M(r"\bar F = \tfrac{1}{n} \textstyle\sum_q \bar F_q") + ", with " + M("n = 56") + " unless stated.")
N_CI = ("<b>95% CI</b>: percentile bootstrap of the mean over questions: 10,000 resamples of the questions with "
        "replacement (seed 0); the interval runs from the 2.5th to the 97.5th percentile of the resampled means.")
N_CI_MODEL = ("<b>95% CI of one model</b>: the same bootstrap over that model's 56 values " + M("F_{m,q}") + ".")
N_TEST = ("<b>Paired sign-flip permutation test</b> over the questions both sides have: with "
          + M(r"d_q = F^{A}_q - F^{B}_q") + " and " + M(r"\Delta = \tfrac{1}{n} \textstyle\sum_q d_q") + ", each of "
          "10,000 resamples (seed 0) gives every " + M("d_q") + " a random sign, and "
          + M(r"p = \bigl(1 + \#\{\,|\Delta^{*}| \ge |\Delta|\,\}\bigr) \,/\, 10{,}001") + " (two-sided).")
N_HOLM = ("<b>Holm's correction</b> over the ten tests: with the p values sorted, "
          + M(r"p_{(1)} \le \dots \le p_{(10)}") + ", the adjusted value is "
          + M(r"\tilde p_{(i)} = \max_{j \le i} \min\{1,\ (11 - j)\, p_{(j)}\}") + ".")
N_SECS = ("<b>Seconds</b>: wall-clock time per question: the LLM calls, the agents' tool calls on the endpoint and "
          "the scorer's queries, all on a local copy of release v2.2.1; a predicted query that timed out is charged "
          "120 s, the time of one try.")
N_TOK = ("<b>Tokens</b>: input and output tokens as the model server reports them, summed over all calls for a "
         "question.")
N_USD = ("<b>US$</b> (Claude Opus 5.5, list prices of November 2026): " + M(r"c = (4\,I + 5\,W + 0.2\,R + 20\,O) "
         r"\,/\, 10^{6}") + " for " + M("I") + " new input, " + M("W") + " cache-write, " + M("R") + " cache-read "
         "and " + M("O") + " output tokens. The open models cost GPU time only.")
N_SETUP = ("<b>Models</b>: the seven open models run through Ollama on one NVIDIA A100 80 GB in the default "
           "quantisation of their tags and decode greedily (temperature 0, seed 42); Claude Opus 5.5 runs over the "
           "Anthropic API with adaptive thinking at medium effort and prompt caching. Each condition ran once.")
N_CFGS = ("<b>Configurations</b>: S0 the question only; S1 10 ontology elements; S2 3 SPARQL query examples; S3 3 "
          "patterns; S4 S1 + S2; S5 S1 + S2 + S3. A1 and A2 get the context of S5 and an overview of the endpoint's "
          "schema; A1 is LLM-guided, A2 skill-guided.")
N_EPISODE = ("<b>Episode</b>: one agent's work on one question: at most ten replies with an action, then one "
             "request for the final query; 7 open models × 56 questions = 392 episodes per agent.")
N_INCL = ("A model's cell enters a mean only if it holds at least 90% of the questions; every cell holds all 56.")


# ── data ────────────────────────────────────────────────────────────────────────────────────────
def short(m: str) -> str:
    return NAME[m]


def collect(s: Study) -> dict:
    D: dict = {}
    means = {c: s.mean_cell(c) for c in CFGS}
    D["means"] = means
    D["cells"] = {m: {c: s.cell(m, c) for c in CFGS} for m in OPEN + API}
    D["tests"] = {(a, b): s.test(a, b) for a, b, _, _ in TESTS}
    ps = sorted(((t["p"], k) for k, t in D["tests"].items() if t), key=lambda x: x[0])
    holm, run = {}, 0.0
    for i, (p, k) in enumerate(ps):
        run = max(run, min(1.0, (len(ps) - i) * p))
        holm[k] = run
    D["holm"] = holm
    groups = defaultdict(list)
    for key, cat in s.cats.items():
        groups[cat].append(key)
    D["groups"] = groups
    flag = {}
    for m in OPEN + API:
        for key, r in s.recs(m, "S2").items():
            ex = r.get("example_ids")
            if r.get("source_id") and ex is not None:
                flag.setdefault(key, r["source_id"] in ex)
    D["src"] = flag
    return D


# ── figures ─────────────────────────────────────────────────────────────────────────────────────
def fig_overview(s: Study, D: dict) -> None:
    rows = []
    for c in CFGS:
        m = D["means"][c]
        rows.append({"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "family": FAMILY[c], "f1": r1(m["mean"]),
                     "lo": r1(m["lo"]), "hi": r1(m["hi"]), "ci": ci_txt(m["lo"], m["hi"]), "row": r1(m["f1"]),
                     "n": m["n"], "secs": r1(m["secs"]), "tokens": round(m["tok"])})
    cols = [("cfgl", "configuration"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"), ("row", "row F1 (%)", ".1f"),
            ("n", "questions"), ("secs", "seconds per question", ".1f"), ("tokens", "tokens per question", ",.0f")]
    tt = tip(cols, skip=("cfgl",))

    def build(T):
        x = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_x()}
        op = focus("pick", "hover")
        return {"width": "container", "height": 300, "data": {"values": rows}, "layer": [
            {"params": [p_pick("family"), p_hover("cfg")],
             "mark": {"type": "bar", "width": band()},
             "encoding": {"x": x, "y": {"field": "f1", "type": "quantitative",
                                         "title": "value F1 (%), mean of the seven open models",
                                         "scale": {"domain": [0, 60]}, "axis": {"tickCount": 6}},
                          "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                          "opacity": op, "tooltip": tt}},
            {"mark": {"type": "rule", "color": T["ink"], "strokeWidth": 1.5},
             "encoding": {"x": x, "y": {"field": "lo", "type": "quantitative"}, "y2": {"field": "hi"},
                          "opacity": op, "tooltip": tt}},
            {"mark": {"type": "text", "dy": -9, "fontSize": 12, "color": T["ink"]},
             "encoding": {"x": x, "y": {"field": "hi", "type": "quantitative"}, "text": {"field": "f1", "format": ".1f"},
                          "opacity": op, "tooltip": tt}},
        ]}
    ratio = (D["means"]["A1"]["mean"] / D["means"]["S5"]["mean"], D["means"]["A2"]["mean"] / D["means"]["S5"]["mean"])
    write_fig("overview", build,
              "<b>Figure 1.</b> Value F1 of the eight configurations: each bar is the mean of the seven open models "
              "over the 56 questions, the whisker its bootstrap 95% confidence interval. Single passes (S0–S5) "
              "in blue, agents (A1, A2) in orange. Both agents receive the retrieved context of S5 and reach "
              f"{ratio[0]:.1f} and {ratio[1]:.1f} times its value F1.",
              rows, cols, 400, hint=HINT_BARS,
              notes=["<b>Marks</b>: bar and number, the mean value F1 of the open models; whisker, its 95% CI.",
                     N_VALUE, N_OPEN, N_CI, N_ROW, N_SECS, N_TOK, N_CFGS, N_SETUP, N_INCL])


def fig_heatmap(s: Study, D: dict) -> None:
    models = OPEN + API
    rows = []
    for m in models:
        cells = {c: D["cells"][m][c] for c in CFGS if D["cells"][m][c]}
        for c, x in cells.items():
            lo, hi = model_ci(s, m, c)
            rank = 1 + sum(1 for o in cells.values() if o["f1v"] > x["f1v"] + 1e-9)
            rows.append({"model": short(m), "group": "API reference" if m in API else "open weights", "cfg": c,
                         "cfgl": cfgl(c), "head": f"{short(m)} · {cfgl(c)}", "f1": r1(x["f1v"]), "ci": ci_txt(lo, hi),
                         "row": r1(x["f1"]), "n": x["n"], "secs": r1(x["secs"]), "tokens": round(x["tok"]),
                         "usd": usd(m, x), "rank": f"{rank} of {len(cells)}"})
    order = [short(m) for m in models]
    cols = [("model", "model"), ("cfgl", "configuration"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("row", "row F1 (%)", ".1f"), ("n", "questions"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f"), ("usd", "US$ per question"),
            ("rank", "rank among the model's configurations")]
    tt = tip(cols, skip=("model", "cfgl"))

    def build(T):
        enc = {"x": {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None,
                     "axis": ax_cfg_x(orient="top", domain=False, ticks=False)},
               "y": {"field": "model", "type": "nominal", "sort": order, "title": None,
                     "axis": {"domain": False, "ticks": False, "labelLimit": 160}}}
        both = {"condition": {"test": {"or": [{"param": "hm"}, {"param": "hc"}]}, "value": 1}, "value": 0.3}
        cell = {"and": [{"param": "hm", "empty": False}, {"param": "hc", "empty": False}]}
        return {"width": "container", "height": 330, "data": {"values": rows}, "layer": [
            {"params": [p_hover("model", name="hm"), p_hover("cfg", name="hc")],
             "mark": {"type": "rect", "cornerRadius": 3, "strokeWidth": 2},
             "encoding": {**enc, "color": {"field": "f1", "type": "quantitative", "title": "value F1 (%)",
                                           "scale": {"domain": [0, 100], "range": T["ramp"]},
                                           "legend": {"orient": "bottom", "direction": "horizontal", "gradientLength": 160}},
                          "stroke": {"condition": {"test": cell, "value": T["ink"]}, "value": T["surface"]},
                          "opacity": both, "tooltip": tt}},
            # the number in a cell where the cell is wide enough for it (on a phone the colour and the tooltip)
            {"mark": {"type": "text", "fontSize": {"expr": "bandwidth('x') >= 34 ? 12 : 0"}},
             "encoding": {**enc, "text": {"field": "f1", "format": ".1f"},
                          "color": {"condition": {"test": "datum.f1 >= 50", "value": T["cell_dark"]}, "value": T["cell_light"]},
                          "opacity": both, "tooltip": tt}},
        ]}
    write_fig("heatmap", build,
              "<b>Figure 2.</b> Value F1 per model and configuration on the 56 questions; the more a cell stands out "
              "from the background, the higher the value. Every open model answers nothing zero-shot (S0), and every "
              "one of them does best with an agent (A1 or A2).",
              rows, cols, 420, wide=True,
              hint="Hover a cell for its values; the cell's model and configuration stay in focus.",
              notes=["<b>Marks</b>: one cell per model and configuration; its colour and number, the model's mean "
                     "value F1 over the 56 questions (blue ramp from 0 to 100).",
                     N_VALUE, N_CI_MODEL, N_ROW, N_SECS, N_TOK, N_USD,
                     "<b>Rank</b>: the configuration's place among the model's eight, by value F1 (1 = best).",
                     N_CFGS, N_SETUP])


def fig_classes(s: Study, D: dict) -> None:
    rows = []
    for g in CLASSES:
        keys = D["groups"].get(g, [])
        for c in CFGS:
            ms = s.included([c])
            d = s.pq(ms, c, keys=keys) if ms else {}
            if d:
                lo, hi = boot_ci(d.values())
                rows.append({"class": f"{g} ({len(keys)})", "cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}",
                             "family": FAMILY[c], "f1": r1(np.mean(list(d.values()))), "ci": ci_txt(lo, hi),
                             "row": r1(np.mean(list(s.pq(ms, c, "f1", keys=keys).values()))),
                             "secs": r1(np.mean(list(s.pq(ms, c, "total_seconds", keys=keys).values()))),
                             "tokens": round(float(np.mean(list(s.pq(ms, c, "total_tokens", keys=keys).values()))))})
    cols = [("class", "class (questions)"), ("cfgl", "configuration"), ("f1", "value F1 (%)", ".1f"),
            ("ci", "95% CI"), ("row", "row F1 (%)", ".1f"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f")]
    tt = tip(cols, skip=("cfgl",))

    def build(T):
        return {"data": {"values": rows}, "columns": 4,
                "facet": {"field": "class", "type": "nominal", "sort": [f"{g} ({len(D['groups'][g])})" for g in CLASSES],
                          "title": None},
                "spec": {"width": 175, "height": 200, "params": [p_pick("family"), p_hover("cfg")],
                         "mark": {"type": "bar", "width": {"band": 0.7}},
                         "encoding": {"x": {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None,
                                            "axis": {"labelAngle": 0, "labelFontSize": 10}},
                                      "y": {"field": "f1", "type": "quantitative", "title": "value F1 (%)",
                                            "scale": {"domain": [0, 70]}},
                                      "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                                      "opacity": focus("pick", "hover"), "tooltip": tt}},
                "resolve": {"axis": {"y": "shared"}}}
    write_fig("classes", build,
              "<b>Figure 3.</b> Value F1 by complexity class of the gold query (number of questions in parentheses), "
              "mean of the seven open models; single passes in blue, agents in orange. The agents gain in every "
              "class, least on the aggregation questions, where the patterns (S3) are the best single pass.",
              rows, cols, 330, wide=True, hint=HINT_PANELS,
              notes=["<b>Marks</b>: one panel per complexity class; a bar, the mean value F1 of the open models on the "
                     "class's questions.",
                     "<b>Complexity class</b> of the gold query: aggregation if it counts, groups, or orders and cuts "
                     "the result; otherwise one-hop, two-hop or multi-hop by the number of non-type edges from the "
                     "node the label filter constrains to the answer (1, 2, or 3 to 5).",
                     N_VALUE, N_OPEN.replace("with " + M("n = 56") + " unless stated", "with " + M("n")
                                             + " the questions of the class"),
                     N_CI, N_ROW, N_SECS, N_TOK, N_CFGS])


def fig_source(s: Study, D: dict) -> None:
    rows, lines = [], []
    n_with = sum(1 for v in D["src"].values() if v)
    n_without = sum(1 for v in D["src"].values() if not v)
    for c in CFGS:
        ms = s.included([c])
        pair = {}
        for val, tag in ((True, "source query among the examples"), (False, "source query not retrieved")):
            keys = [k for k, v in D["src"].items() if v == val]
            d = s.pq(ms, c, keys=keys) if ms else {}
            if d:
                lo, hi = boot_ci(d.values())
                pair[val] = {"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "group": f"{tag} ({len(keys)})",
                             "f1": r1(np.mean(list(d.values()))), "ci": ci_txt(lo, hi),
                             "row": r1(np.mean(list(s.pq(ms, c, "f1", keys=keys).values()))), "n": len(d)}
        if len(pair) == 2:
            gap = r1(pair[True]["f1"] - pair[False]["f1"])
            for v in pair.values():
                v["gap"] = gap
            lines.append({"cfg": c, "lo": min(v["f1"] for v in pair.values()), "hi": max(v["f1"] for v in pair.values())})
        rows += list(pair.values())
    groups = sorted({r["group"] for r in rows}, key=lambda g: 0 if g.startswith("source query among") else 1)
    cols = [("cfgl", "configuration"), ("group", "questions"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("row", "row F1 (%)", ".1f"), ("gap", "retrieved − not retrieved (points)", "+.1f")]
    tt = tip(cols, skip=("cfgl",))

    def build(T):
        y = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_y()}
        return {"width": "container", "height": 300, "layer": [
            {"data": {"values": lines}, "mark": {"type": "rule", "color": T["axis"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "lo", "type": "quantitative"}, "x2": {"field": "hi"},
                          "opacity": focus("hover")}},
            {"data": {"values": rows}, "params": [p_pick("group"), p_hover("cfg", nearest=True)],
             "mark": {"type": "point", "size": 110, "filled": True, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "f1", "type": "quantitative", "title": "value F1 (%), mean of the open models",
                                         "scale": {"domain": [0, 60]}},
                          "color": {"field": "group", "type": "nominal", "title": None,
                                    "scale": {"domain": groups, "range": [T["focus"], T["other"]]}},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
        ]}
    write_fig("source", build,
              f"<b>Figure 4.</b> Value F1 on the {n_with} questions whose own source query retrieval placed among the "
              f"three SPARQL query examples (ink) and on the {n_without} others (grey), mean of the open models; the "
              "grey bar joins the two groups of a configuration. The examples carry the single pass where they hold "
              "the related query; the agents also answer the questions without one.",
              rows, cols, 360, hint=HINT_DOTS,
              notes=["<b>Groups</b>: whether retrieval placed the question's own source query (the published query it "
                     "was derived from) among the three SPARQL query examples of its prompt, as the S2 records list "
                     "them.",
                     N_VALUE, N_OPEN.replace("with " + M("n = 56") + " unless stated", "with " + M("n")
                                             + " the questions of the group"),
                     N_CI, N_ROW, N_CFGS])


def fig_agents(s: Study, D: dict) -> None:
    rows, rows_l = [], []
    for m in OPEN + API:
        a1, a2 = D["cells"][m]["A1"], D["cells"][m]["A2"]
        if not (a1 and a2):
            continue
        t = perm_test({k: float(r.get("f1_values") or 0) for k, r in s.recs(m, "A2").items()},
                      {k: float(r.get("f1_values") or 0) for k, r in s.recs(m, "A1").items()})
        # the difference of the two means as displayed, each rounded to one decimal, as the pages and the paper give
        # a per-model difference (gpt-oss 20B: 44.2 − 32.4 = +11.8), so that text, figure and tooltip agree
        diff = r1(r1(a2["f1v"]) - r1(a1["f1v"]))
        both = f"{r1(a1['f1v']):.1f} / {r1(a2['f1v']):.1f}"
        p = pc(t[4]) if t else "–"
        rows.append({"model": short(m), "A1": r1(a1["f1v"]), "A2": r1(a2["f1v"]), "diff": diff})
        for c, name, x in (("A1", "A1 LLM-guided", a1), ("A2", "A2 skill-guided", a2)):
            lo, hi = model_ci(s, m, c)
            rows_l.append({"model": short(m), "agent": name, "head": f"{short(m)} · {cfgl(c)}", "f1": r1(x["f1v"]),
                           "ci": ci_txt(lo, hi), "row": r1(x["f1"]), "secs": r1(x["secs"]), "tokens": round(x["tok"]),
                           "usd": usd(m, x), "both": both, "diff": diff, "p": p})
    order = [r["model"] for r in sorted(rows, key=lambda r: -r["diff"])]
    for r in rows:
        r["dnum"] = pyfmt(r["diff"], "+.1f")
        r["dtxt"] = ("A2 − A1: " if r["model"] == order[0] else "") + r["dnum"]
    rows_l.sort(key=lambda r: (order.index(r["model"]), r["agent"]))
    cols = [("model", "model"), ("agent", "agent"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("row", "row F1 (%)", ".1f"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f"), ("usd", "US$ per question"),
            ("both", "value F1 of A1 / A2 (%)"), ("diff", "A2 − A1 (points)", "+.1f"), ("p", "p (paired, A2 vs A1)")]
    tt = tip(cols, skip=("model", "agent"))

    def build(T):
        y = {"field": "model", "type": "nominal", "sort": order, "title": None, "axis": {"labelLimit": 160}}
        return {"width": "container", "height": 300, "layer": [
            {"data": {"values": rows}, "mark": {"type": "rule", "color": T["axis"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "A1", "type": "quantitative"}, "x2": {"field": "A2"},
                          "opacity": focus("hover")}},
            {"data": {"values": rows_l}, "params": [p_pick("agent"), p_hover("model", nearest=True)],
             "mark": {"type": "point", "size": 120, "filled": True, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "f1", "type": "quantitative", "title": "value F1 (%)",
                                         "scale": {"domain": [0, 100]}},
                          "color": {"field": "agent", "type": "nominal", "scale": agent_scale(T), "title": None},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
            {"data": {"values": rows},     # on a phone the number only (the caption names it)
             "mark": {"type": "text", "align": "right", "dx": -4, "fontSize": 11, "color": T["text2"],
                      "text": {"expr": f"containerSize()[0] < {NARROW} ? datum.dnum : datum.dtxt"}},
             "encoding": {"y": y, "x": {"value": "width"}, "opacity": focus("hover")}},
        ]}
    write_fig("agents", build,
              "<b>Figure 5.</b> Value F1 of the two agents per model (A1 light, A2 dark orange), sorted by the skill's "
              "effect, A2 − A1, printed at the right. The skill helps five of the seven open models; Qwen3.5 9B loses "
              "with it, Qwen3.5 27B steers itself as well, and Claude Opus 5.5 does better without it.",
              rows_l, cols, 350, hint=HINT_DOTS,
              notes=["<b>Marks</b>: a point per model and agent, its value F1 over the 56 questions; the grey bar joins "
                     "the two agents of a model.",
                     N_VALUE, N_CI_MODEL,
                     "<b>A2 − A1 and its p</b>: the difference of the model's two means as shown, each rounded to "
                     "one decimal, and a paired sign-flip permutation test over its 56 questions (10,000 resamples, "
                     "seed 0, two-sided, uncorrected; not one of the ten tests of the study).",
                     N_ROW, N_SECS, N_TOK, N_USD, N_EPISODE, N_SETUP])


def fig_strip(s: Study, D: dict, bench: dict) -> None:
    ms_of = {c: s.included([c]) for c in CFGS}
    per = {c: s.pq(ms_of[c], c) for c in CFGS}
    keys = sorted({k for c in CFGS for k in per[c]})
    jit = {k: round(((i * 0.6180339887) % 1 - 0.5) * 0.7, 3) for i, k in enumerate(keys)}
    rows, qs = [], {}
    for c in CFGS:
        ms = ms_of[c]
        for (qset, qid), v in per[c].items():
            k = sum(1 for m in ms if float((s.recs(m, c).get((qset, qid)) or {}).get("f1_values") or 0) >= 99.95)
            rows.append({"cfg": c, "qid": qid, "f1": r1(v), "k": k, "jit": jit[(qset, qid)]})
            if qid not in qs:
                text = mask(bench.get(qid, {}).get("question", ""))
                qs[qid] = {"qid": qid, "class": s.cats.get((qset, qid)),
                           "head": f"{qid}: " + (text if len(text) <= 90 else text[:88].rstrip() + "…"),
                           "question": text}
    nmod = {c: len(ms_of[c]) for c in CFGS}
    meds = []
    for c in CFGS:
        vals = [r["f1"] for r in rows if r["cfg"] == c]     # as printed: the counts at 0 and 100 match the cells
        # the median of the unrounded means, rounded once (rounding twice put three medians 0.1 too low)
        meds.append({"cfg": c, "cfgl": cfgl(c), "family": FAMILY[c], "median": r1(statistics.median(per[c].values())),
                     "zero": sum(1 for v in vals if v == 0), "full": sum(1 for v in vals if v >= 99.95), "n": nmod[c]})
    # the data table: one row per question, a column per configuration ("mean (models at 100)"), and the summary
    by_q = defaultdict(dict)
    for r in rows:
        by_q[r["qid"]][r["cfg"]] = f"{r['f1']:.1f} ({r['k']})"
    table = [{"qid": q, "class": qs[q]["class"], "question": qs[q]["question"], **by_q[q]} for q in sorted(by_q)]
    table += [{"qid": "median", **{m["cfg"]: f"{m['median']:.1f}" for m in meds}},
              {"qid": "questions at 0", **{m["cfg"]: str(m["zero"]) for m in meds}},
              {"qid": "questions at 100", **{m["cfg"]: str(m["full"]) for m in meds}}]
    tcols = [("qid", "question"), ("class", "class"), ("question", "text")] + [(c, c) for c in CFGS]
    tt = [{"field": "head", "type": "nominal", "title": "title"}, {"field": "class", "type": "nominal", "title": "class"},
          {"field": "cfgl", "type": "nominal", "title": "configuration"},
          {"field": "f1", "type": "quantitative", "format": ".1f", "title": "value F1 (%), mean of the open models"},
          {"field": "kt", "type": "nominal", "title": "open models at value F1 = 100"},
          {"field": "median", "type": "quantitative", "format": ".1f", "title": "median of the configuration"}]

    def build(T):
        x = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_x()}
        y = {"field": "f1", "type": "quantitative", "title": "value F1 (%) per question, mean of the open models",
             "scale": {"domain": [0, 100]}}
        return {"width": "container", "height": 320, "layer": [
            {"data": {"values": meds}, "mark": {"type": "tick", "color": T["ink"], "thickness": 2, "size": 36},
             "encoding": {"x": x, "y": {"field": "median", "type": "quantitative"}, "opacity": focus("pick")}},
            {"data": {"values": rows},
             "transform": [{"lookup": "qid", "from": {"data": {"values": list(qs.values())}, "key": "qid",
                                                       "fields": ["head", "class"]}},
                           {"lookup": "cfg", "from": {"data": {"values": meds}, "key": "cfg",
                                                       "fields": ["cfgl", "family", "median", "n"]}},
                           {"calculate": "datum.k + ' of ' + datum.n", "as": "kt"}],
             "params": [p_pick("family"), p_hover("qid", nearest=True)],
             "mark": {"type": "point", "filled": True},
             "encoding": {"x": x, "xOffset": {"field": "jit", "type": "quantitative", "scale": {"domain": [-0.5, 0.5]}},
                          "y": y, "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                          "size": {"condition": {"param": "hover", "empty": False, "value": 110}, "value": 42},
                          "stroke": {"condition": {"param": "hover", "empty": False, "value": T["surface"]}, "value": None},
                          "strokeWidth": {"condition": {"param": "hover", "empty": False, "value": 2}, "value": 0},
                          "opacity": {"condition": [{"param": "hover", "empty": False, "value": 1},
                                                    {"test": {"and": [{"param": "pick"}, {"param": "hover"}]}, "value": 0.55}],
                                      "value": 0.1},
                          "tooltip": tt}},
        ]}
    write_fig("strip", build,
              "<b>Figure 6.</b> Every question's value F1, averaged over the seven open models, per configuration; "
              "the horizontal tick is the median. The single passes split into questions they solve and questions they "
              "never solve; the agents lift the whole distribution. In the data table, a cell holds the mean and, in "
              "parentheses, how many of the seven models score 100.",
              table, tcols, 410, wide=True,
              hint=("Hover near a point to see its question, which then stays in focus in every configuration. "
                    "Click a legend entry to show only that series; click an empty spot to show all again."),
              notes=["<b>Marks</b>: a point per question and configuration, at the question's " + M(r"\bar F_q")
                     + "; the tick, the median over the 56 questions. Within a column a question keeps the same "
                     "horizontal offset in every configuration; the offset only separates the points.",
                     N_VALUE, N_OPEN, N_CFGS, N_SETUP])


OUTCOMES = ["correct (F1 = 100)", "partial", "ran, wrong or no rows", "failed (syntax or execution error)"]


def outcome(r: dict) -> str:
    v = float(r.get("f1_values") or 0)
    if v >= 99.95:
        return OUTCOMES[0]
    if v > 0:
        return OUTCOMES[1]
    if not r.get("valid") or str(r.get("exec_error") or "").strip():
        return OUTCOMES[3]
    return OUTCOMES[2]


def fig_outcomes(s: Study, D: dict) -> None:
    rows = []
    for c in CFGS:
        cnt = Counter(outcome(r) for m in s.included([c]) for r in s.recs(m, c).values())
        n = sum(cnt.values())
        for o in OUTCOMES:
            rows.append({"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "outcome": o,
                         "share": r1(100 * cnt[o] / n), "n": cnt[o], "of": n, "answers": f"{cnt[o]} of {n}"})
    cols = [("cfgl", "configuration"), ("outcome", "outcome"), ("answers", "answers"), ("share", "share (%)", ".1f")]
    tt = tip(cols, skip=("cfgl",))
    # the caption's numbers, from the rows above (shares to one decimal, as the data table prints them)
    sh = {(r["cfg"], r["outcome"]): r for r in rows}
    fail = {c: sh[(c, OUTCOMES[3])]["share"] for c in CFGS}
    empty = {c: sh[(c, OUTCOMES[2])]["share"] for c in CFGS}
    ok = {c: sh[(c, OUTCOMES[0])]["n"] + sh[(c, OUTCOMES[1])]["n"] for c in CFGS}
    ctx = [c for c in CFGS if c.startswith("S") and c != "S0"]
    other = [fail[c] for c in ctx if c != "S3"]
    # what the caption says: only the patterns fail less often than zero-shot, and examples cut the empty or wrong runs
    assert [c for c in ctx if fail[c] < fail["S0"]] == ["S3"] and empty["S2"] < empty["S0"] and ok["S0"] == 0, \
        (fail, empty, ok)

    def build(T):
        return {"width": "container", "height": 300, "data": {"values": rows},
                "transform": [{"calculate": f"indexof({json.dumps(OUTCOMES)}, datum.outcome)", "as": "k"}],
                "params": [p_pick("outcome"), p_hover("outcome")],
                "mark": {"type": "bar", "height": band(22, 0.7, "y"), "stroke": T["surface"], "strokeWidth": 2,
                         "cornerRadius": 0},
                "encoding": {"y": {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_y()},
                             "x": {"field": "share", "type": "quantitative", "stack": "normalize",
                                   "title": "share of the open models' answers", "axis": {"format": "%"}},
                             "order": {"field": "k", "type": "quantitative"},
                             "color": {"field": "outcome", "type": "nominal", "title": None,
                                       "legend": {"columns": {"expr": f"containerSize()[0] < {NARROW} ? 1 : 2"}},
                                       "scale": {"domain": OUTCOMES, "range": [T["good"], T["warning"], T["serious"], T["critical"]]}},
                             "opacity": focus("pick", "hover"), "tooltip": tt}}
    write_fig("outcomes", build,
              "<b>Figure 7.</b> What happens to the open models' final queries: the share of the 392 answers per "
              "configuration (7 models × 56 questions) that are correct, partly correct, run but wrong or empty, or "
              "fail. Context does not make the single pass fail less often, except for the patterns (S3: "
              f"{fail['S3']:.1f}% of the queries fail, against {fail['S0']:.1f}% zero-shot and {min(other):.1f} to "
              f"{max(other):.1f}% with any other context). What it changes is the share of queries that run but are "
              f"wrong or empty: {empty['S0']:.1f}% zero-shot, {empty['S2']:.1f}% with SPARQL query examples, where "
              f"{ok['S2']} of the {sh[('S2', OUTCOMES[0])]['of']} answers are correct or partly correct. The agents, "
              "which run their drafts and read the result, cut the failures to "
              f"{fail['A1']:.1f}% (A1) and {fail['A2']:.1f}% (A2), and {sh[('A1', OUTCOMES[0])]['share']:.1f}% and "
              f"{sh[('A2', OUTCOMES[0])]['share']:.1f}% of their answers are correct.",
              rows, cols, 380, wide=True,
              hint=("Hover a segment for its values; the outcome stays in focus in every configuration. Click a "
                    "legend entry to show only that outcome; click an empty spot to show all again."),
              notes=["<b>Outcomes</b> of a final query: correct, value F1 = 100; partial, 0 &lt; value F1 &lt; 100; "
                     "ran, wrong or no rows, value F1 = 0 although the query ran; failed, the query is not valid "
                     "SPARQL or the endpoint returned an error, a timeout included.",
                     "<b>Share</b>: answers with the outcome / the 392 answers of the configuration.",
                     N_VALUE, N_CFGS, N_SETUP])


def fig_tests(s: Study, D: dict) -> None:
    rows = []
    for a, b, q, what in TESTS:
        t = D["tests"][(a, b)]
        h = D["holm"][(a, b)]
        sig = "significant after Holm" if h < 0.05 else ("p < 0.05, not after Holm" if t["p"] < 0.05 else "not significant")
        rows.append({"contrast": f"{a} vs {b}: {what}", "head": f"{a} vs {b}: {what}",
                     "sides": f"{a} {t['a']:.1f} vs {b} {t['b']:.1f}", "d": r1(t["d"]), "p": t["p"], "holm": h,
                     "rowd": r1(t["rowd"]), "rowp": pc(t["rowp"]), "sig": sig, "n": t["n"],
                     "p_txt": pc(t["p"]), "holm_txt": pc(h)})
    order = [r["contrast"] for r in rows]
    SIG = ["significant after Holm", "p < 0.05, not after Holm", "not significant"]
    cols = [("contrast", "contrast"), ("sides", "value F1 (%) of the two sides"), ("d", "Δ value F1 (points)", "+.1f"),
            ("p_txt", "p"), ("holm_txt", "Holm-adjusted p"), ("rowd", "Δ row F1 (points)", "+.1f"),
            ("rowp", "p (row F1)"), ("n", "questions"), ("sig", "result")]
    tt = tip(cols, skip=("contrast",))

    def build(T):
        # on a phone the contrast only ("S2 vs S0"); the tooltip and the data table say what it tests
        y = {"field": "contrast", "type": "nominal", "sort": order, "title": None,
             "axis": {"labelLimit": 330, "labelExpr": f"containerSize()[0] < {NARROW} ? "
                                                      "slice(datum.label, 0, indexof(datum.label, ':')) : datum.label"}}
        return {"width": "container", "height": 330, "layer": [
            {"data": {"values": [{}]}, "mark": {"type": "rule", "color": T["axis"]}, "encoding": {"x": {"datum": 0}}},
            # fill and stroke are encoded apart (a `color` next to `fill` would be dropped, leaving the hollow
            # points without an outline)
            {"data": {"values": rows}, "params": [p_pick("sig"), p_hover("contrast", nearest=True)],
             "mark": {"type": "point", "size": 110, "strokeWidth": 2, "filled": True},
             "encoding": {"y": y, "x": {"field": "d", "type": "quantitative", "title": "Δ value F1 (points), A − B"},
                          "shape": {"field": "sig", "type": "nominal", "title": None,
                                    "scale": {"domain": SIG, "range": ["circle", "circle", "circle"]}},
                          "fill": {"field": "sig", "type": "nominal", "title": None,
                                   "scale": {"domain": SIG, "range": [T["ink"], T["surface"], T["surface"]]}},
                          "stroke": {"field": "sig", "type": "nominal", "title": None,
                                     "scale": {"domain": SIG, "range": [T["ink"], T["ink"], T["other"]]}},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
        ]}
    write_fig("tests", build,
              "<b>Figure 8.</b> The ten paired tests on the per-question mean of the open models: the difference in "
              "value F1 between two configurations, A − B. Filled: significant after Holm's correction over the ten "
              "tests; hollow ink: p &lt; 0.05 uncorrected only (the skill's gain, A2 vs A1); grey: not significant.",
              rows, cols, 380, wide=True, hint=HINT_DOTS,
              notes=["<b>Marks</b>: a point per contrast at its Δ; the vertical line marks no difference.",
                     N_TEST.replace(M(r"d_q = F^{A}_q - F^{B}_q"), M(r"d_q = \bar F^{A}_q - \bar F^{B}_q")),
                     N_HOLM, "<b>Δ row F1</b> and its p: the same test on row F1, without correction.",
                     N_VALUE, N_OPEN, N_ROW, N_CFGS])


def fig_value_row(s: Study, D: dict) -> None:
    rows, lines = [], []
    for c in CFGS:
        m = D["means"][c]
        rlo, rhi = boot_ci(s.pq(m["models"], c, "f1").values())
        gap = r1(r1(m["mean"]) - r1(m["f1"]))      # of the two means as displayed next to it
        rows += [{"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "metric": "value F1 (primary)",
                  "f1": r1(m["mean"]), "ci": ci_txt(m["lo"], m["hi"]), "gap": gap, "n": m["n"]},
                 {"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "metric": "row F1 (strict on columns)",
                  "f1": r1(m["f1"]), "ci": ci_txt(rlo, rhi), "gap": gap, "n": m["n"]}]
        lines.append({"cfg": c, "lo": min(r1(m["mean"]), r1(m["f1"])), "hi": max(r1(m["mean"]), r1(m["f1"]))})
    cols = [("cfgl", "configuration"), ("metric", "metric"), ("f1", "F1 (%)", ".1f"), ("ci", "95% CI"),
            ("gap", "value F1 − row F1 (points)", "+.1f"), ("n", "questions")]
    tt = tip(cols, skip=("cfgl",))

    def build(T):
        y = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_y()}
        return {"width": "container", "height": 280, "layer": [
            {"data": {"values": lines}, "mark": {"type": "rule", "color": T["axis"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "lo", "type": "quantitative"}, "x2": {"field": "hi"},
                          "opacity": focus("hover")}},
            {"data": {"values": rows}, "params": [p_pick("metric"), p_hover("cfg", nearest=True)],
             "mark": {"type": "point", "size": 110, "filled": True, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {"field": "f1", "type": "quantitative", "title": "F1 (%), mean of the open models"},
                          "color": {"field": "metric", "type": "nominal", "title": None,
                                    "scale": {"domain": ["value F1 (primary)", "row F1 (strict on columns)"],
                                              "range": [T["focus"], T["other"]]}},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
        ]}
    write_fig("value_row", build,
              "<b>Figure 9.</b> Value F1 (the sets of values a result binds, ink) against row F1 (rows compared as "
              "sets, so every extra or missing column costs, grey), mean of the open models. Row F1 is lower in "
              "every configuration but S0 and agrees in direction on every contrast with p &lt; 0.05.",
              rows, cols, 340, hint=HINT_DOTS,
              notes=["<b>Marks</b>: a point per configuration and metric; the grey bar joins the two metrics.",
                     N_VALUE, N_ROW, N_OPEN, N_CI,
                     "<b>Value F1 − row F1</b>: the difference of the two means as shown, each rounded to one decimal.",
                     N_CFGS])


def fig_f1_seconds(s: Study, D: dict) -> None:
    MEAN = "mean of the seven open models"
    KINDS = ["an open model", "Claude Opus 5.5", MEAN]
    pts = []
    for m in OPEN + API:
        for c in CFGS:
            x = D["cells"][m][c]
            if x:
                lo, hi = model_ci(s, m, c)
                pts.append({"model": short(m), "kind": KINDS[1] if m in API else KINDS[0], "cfg": c, "cfgl": cfgl(c),
                            "head": f"{short(m)} · {cfgl(c)}", "family": FAMILY[c], "f1": r1(x["f1v"]),
                            "ci": ci_txt(lo, hi), "row": r1(x["f1"]), "secs": r1(x["secs"]),
                            "tokens": round(x["tok"]), "usd": usd(m, x)})
    for c in CFGS:
        mm = D["means"][c]
        pts.append({"model": MEAN, "kind": MEAN, "cfg": c, "cfgl": cfgl(c), "head": f"Mean of the open models · {cfgl(c)}",
                    "family": FAMILY[c], "f1": r1(mm["mean"]), "ci": ci_txt(mm["lo"], mm["hi"]), "row": r1(mm["f1"]),
                    "secs": r1(mm["secs"]), "tokens": round(mm["tok"]), "usd": "none (own GPU)"})
    # where a mean's label goes: the first of right, left, above and below that keeps clear of the means' points
    # and of the labels placed before it, and above the floor (geometry at the page's width: about 210 px per
    # decade of seconds and 3.8 px per point of F1; a label 16 x 12 px, a point with its ring 20 x 20 px)
    means = sorted((p for p in pts if p["kind"] == MEAN), key=lambda p: p["secs"])
    xy = {p["cfg"]: (210 * float(np.log10(p["secs"])), 3.8 * p["f1"]) for p in means}
    taken = {("point", c): (x - 10, y - 10, x + 10, y + 10) for c, (x, y) in xy.items()}
    for p in means:
        x, y = xy[p["cfg"]]
        boxes = {"right": (x + 13, y - 6, x + 29, y + 6), "left": (x - 29, y - 6, x - 13, y + 6),
                 "up": (x - 8, y + 9, x + 8, y + 21), "down": (x - 8, y - 21, x + 8, y - 9)}
        free = [k for k, b in boxes.items() if b[1] >= 0 and not any(
            b[0] < t[2] and t[0] < b[2] and b[1] < t[3] and t[1] < b[3]
            for key, t in taken.items() if key != ("point", p["cfg"]))]
        p["side"] = free[0] if free else "right"
        taken[("label", p["cfg"])] = boxes[p["side"]]
    cols = [("model", "model"), ("cfgl", "configuration"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("row", "row F1 (%)", ".1f"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f"), ("usd", "US$ per question")]
    tt = tip(cols, skip=("model", "cfgl"))

    def build(T):
        x = {"field": "secs", "type": "quantitative", "title": "seconds per question (log scale)",
             "scale": {"type": "log", "domain": [1, 400]}}
        y = {"field": "f1", "type": "quantitative", "title": "value F1 (%)", "scale": {"domain": [0, 100]}}
        mean = f"datum.kind === '{MEAN}'"
        hair = {"type": "rule", "color": T["axis"], "strokeWidth": 1, "clip": True}
        return {"width": "container", "height": 380, "data": {"values": pts}, "layer": [
            {"transform": [{"filter": {"param": "pt", "empty": False}}], "mark": hair, "encoding": {"x": x}},
            {"transform": [{"filter": {"param": "pt", "empty": False}}], "mark": hair, "encoding": {"y": y}},
            {"params": [p_pick("family"), p_hover("model", nearest=True), p_hover("model", "cfg", name="pt"), ZOOM],
             "mark": {"type": "point", "filled": True, "clip": True},
             "encoding": {"x": x, "y": y, "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                          "shape": {"field": "kind", "type": "nominal", "title": None,
                                    "scale": {"domain": KINDS, "range": ["circle", "diamond", "circle"]},
                                    "legend": {"symbolFillColor": T["text2"], "symbolStrokeColor": T["surface"],
                                               "labelExpr": f"containerSize()[0] < {NARROW} && datum.label === '{MEAN}'"
                                                            " ? 'mean of the open models' : datum.label",
                                               "encode": {"symbols": {"update": {"size": {"signal": f"datum.value === '{MEAN}' ? 190 : 60"}}}}}},
                          "size": {"condition": {"test": mean, "value": 210}, "value": 55},
                          "stroke": {"condition": {"test": mean, "value": T["surface"]}, "value": None},
                          "strokeWidth": {"condition": {"test": mean, "value": 2}, "value": 0},
                          "opacity": {"condition": [{"param": "hover", "empty": False, "value": 1},
                                                    {"test": {"and": [{"param": "pick"}, {"param": "hover"}]},
                                                     "value": {"expr": f"{mean} ? 1 : 0.5"}}],
                                      "value": 0.08},
                          "tooltip": tt}},
        ] + [{"transform": [{"filter": f"{mean} && datum.side === '{side}'"}],
              "mark": {"type": "text", **place, "fontWeight": 600, "fontSize": 12, "clip": True},
              "encoding": {"x": x, "y": y, "text": {"field": "cfg"}, "opacity": focus("pick", "hover"), "tooltip": tt}}
             for side, place in (("right", {"dx": 13, "align": "left"}), ("left", {"dx": -13, "align": "right"}),
                                 ("up", {"dy": -15, "align": "center"}), ("down", {"dy": 15, "align": "center"}))]}
    write_fig("f1_seconds", build,
              "<b>Figure 10.</b> Accuracy against time. Value F1 and seconds per question (log scale) of every model "
              "in every configuration: small points the models (diamonds: Claude Opus 5.5), large labelled points the "
              "means of the seven open models; single passes blue, agents orange. Exploring doubles the single pass "
              "at three to six times its seconds.",
              pts, cols, 440, wide=True,
              hint=("Hover near a point for its values; its model stays in focus in every configuration. Shift + "
                    "scroll zooms, drag pans, double-click resets. Click a legend entry to show only that series."),
              notes=["<b>Marks</b>: a point per model and configuration; the means of the open models are the large "
                     "points labelled with their configuration. The thin cross marks the point under the pointer.",
                     N_VALUE, N_CI_MODEL, N_OPEN, N_CI, N_ROW, N_SECS, N_TOK, N_USD, N_CFGS, N_SETUP])


def fig_cost_bars(s: Study, D: dict) -> None:
    rows = []
    s5 = D["means"]["S5"]["tok"]
    for c in CFGS:
        mm = D["means"][c]
        ms = mm["models"]
        cell = {m: D["cells"][m][c] for m in ms}
        fast, slow = min(ms, key=lambda m: cell[m]["secs"]), max(ms, key=lambda m: cell[m]["secs"])
        few, many = min(ms, key=lambda m: cell[m]["tok"]), max(ms, key=lambda m: cell[m]["tok"])
        lo, hi = boot_ci(s.pq(ms, c, "total_seconds").values())
        rows.append({"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "family": FAMILY[c], "secs": r1(mm["secs"]),
                     "secs_ci": ci_txt(lo, hi), "fast": f"{short(fast)}, {cell[fast]['secs']:.1f}",
                     "slow": f"{short(slow)}, {cell[slow]['secs']:.1f}", "f1": r1(mm["mean"]),
                     "tokens": round(mm["tok"]), "tok_k": r1(mm["tok"] / 1000), "ratio": f"×{mm['tok'] / s5:.1f}",
                     "few": f"{short(few)}, {cell[few]['tok']:,.0f}", "many": f"{short(many)}, {cell[many]['tok']:,.0f}"})
    scols = [("cfgl", "configuration"), ("secs", "seconds per question", ".1f"), ("secs_ci", "95% CI"),
             ("fast", "fastest open model (s)"), ("slow", "slowest open model (s)"), ("f1", "value F1 (%)", ".1f")]
    tcols = [("cfgl", "configuration"), ("tokens", "tokens per question", ",.0f"), ("tok_k", "thousand tokens", ".1f"),
             ("ratio", "relative to S5"), ("few", "fewest, open model"), ("many", "most, open model")]

    def bars(T, field, title, scale, cols, label_fmt):
        x = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_x()}
        y = {"field": field, "type": "quantitative", "title": title, **({"scale": scale} if scale else {})}
        tt = tip(cols, skip=("cfgl",))
        return {"width": "container", "height": 240, "data": {"values": rows}, "layer": [
            {"params": [p_pick("family"), p_hover("cfg")], "mark": {"type": "bar", "width": band()},
             "encoding": {"x": x, "y": y, "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
            {"mark": {"type": "text", "dy": -8},
             "encoding": {"x": x, "y": {"field": field, "type": "quantitative"}, "text": {"field": field, "format": label_fmt},
                          "opacity": focus("pick", "hover"), "tooltip": tt}}]}

    a1, a2, s5s = D["means"]["A1"], D["means"]["A2"], D["means"]["S5"]
    write_fig("seconds", lambda T: bars(T, "secs", "seconds per question", None, scols, ".1f"),
              "<b>Figure 11.</b> Seconds per question, mean of the seven open models on one NVIDIA A100 80 GB: LLM "
              f"calls, tool calls and the scorer's queries. The agents take about {a1['secs'] / s5s['secs']:.0f} (A1) "
              f"and {a2['secs'] / s5s['secs']:.0f} (A2) times as long as S5, the single pass with their context.",
              rows, scols, 330, hint=HINT_BARS,
              notes=["<b>Marks</b>: bar and number, the mean seconds per question of the open models.",
                     N_SECS, "<b>Mean</b>: per question over the seven open models, then over the 56 questions; its "
                     "95% CI is the bootstrap over questions (10,000 resamples, seed 0).",
                     "<b>Fastest and slowest open model</b>: the model with the lowest and the highest mean seconds "
                     "in the configuration.", N_CFGS, N_SETUP])
    # a linear scale: bars on a log scale have no baseline (they were drawn with no height at all)
    write_fig("tokens", lambda T: bars(T, "tok_k", "thousand tokens per question", None, tcols, ".1f"),
              "<b>Figure 12.</b> Input and output tokens per question, mean of the seven open models, in thousands. "
              "An agent re-reads its growing transcript at every step: A1 processes "
              f"{a1['tok'] / s5s['tok']:.0f} and A2 {a2['tok'] / s5s['tok']:.0f} times the tokens of S5.",
              rows, tcols, 330, hint=HINT_BARS,
              notes=["<b>Marks</b>: bar and number, the mean thousand tokens per question of the open models.",
                     N_TOK, "<b>Relative to S5</b>: the configuration's mean tokens / those of S5, the single pass "
                     "with the agents' context.", N_CFGS, N_SETUP])


def fig_model_seconds(s: Study, D: dict) -> None:
    SERIES = {"S5": "S5 single pass", "A1": "A1 LLM-guided", "A2": "A2 skill-guided"}
    rows, pts = [], []
    for m in OPEN + API:
        cs = {c: D["cells"][m][c] for c in SERIES}
        if not (cs["A1"] and cs["A2"] and cs["S5"]):
            continue
        rows.append({"model": short(m), "lo": min(r1(x["secs"]) for x in cs.values()),
                     "hi": max(r1(x["secs"]) for x in cs.values())})
        for c, name in SERIES.items():
            x = cs[c]
            lo, hi = model_ci(s, m, c)
            pts.append({"model": short(m), "series": name, "head": f"{short(m)} · {cfgl(c)}", "secs": r1(x["secs"]),
                        "ratio": f"×{x['secs'] / cs['S5']['secs']:.1f}", "f1": r1(x["f1v"]), "ci": ci_txt(lo, hi),
                        "tokens": round(x["tok"]), "usd": usd(m, x)})
    order = [short(m) for m in OPEN + API]
    lowest = min(p["secs"] for p in pts)
    dom = [2 if lowest < 3 else 3, 300]
    agents = [p for p in pts if not p["series"].startswith("S5")]
    rmin = min(float(p["ratio"][1:]) for p in agents)
    rmax = max(float(p["ratio"][1:]) for p in agents)
    cols = [("model", "model"), ("series", "configuration"), ("secs", "seconds per question", ".1f"),
            ("ratio", "relative to S5"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("tokens", "tokens per question", ",.0f"), ("usd", "US$ per question")]
    tt = tip(cols, skip=("model", "series"))

    def build(T):
        y = {"field": "model", "type": "nominal", "sort": order, "title": None, "axis": {"labelLimit": 160}}
        x = {"type": "quantitative", "scale": {"type": "log", "domain": dom},
             "axis": {"labelOverlap": "greedy", "labelSeparation": 4}}     # a narrow plot drops crowded labels
        return {"width": "container", "height": 290, "layer": [
            {"data": {"values": rows}, "mark": {"type": "rule", "color": T["axis"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {**x, "field": "lo"}, "x2": {"field": "hi"}, "opacity": focus("hover")}},
            {"data": {"values": pts}, "params": [p_pick("series"), p_hover("model", nearest=True)],
             "mark": {"type": "point", "size": 110, "filled": True, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "x": {**x, "field": "secs", "title": "seconds per question (log scale)"},
                          "color": {"field": "series", "type": "nominal", "title": None,
                                    "scale": {"domain": list(SERIES.values()), "range": [T["S"], T["A1"], T["A2"]]}},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
        ]}
    write_fig("model_seconds", build,
              "<b>Figure 13.</b> Seconds per question per model: the single pass with the agents' context, S5 (blue), "
              "and the two agents (A1 light, A2 dark orange). Open models on one A100 GPU; Claude Opus 5.5 over its "
              f"API. An agent takes {rmin:.1f} to {rmax:.0f} times the seconds of the model's S5.",
              pts, cols, 350, hint=HINT_DOTS,
              notes=["<b>Marks</b>: a point per model and configuration at its mean seconds per question; the grey "
                     "bar spans the three.", N_SECS,
                     "<b>Relative to S5</b>: the configuration's mean seconds / the model's S5 seconds.",
                     N_VALUE, N_CI_MODEL, N_TOK, N_USD, N_SETUP])


ACTIONS = ["SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN"]
DOES = {"SEARCH": "finds classes, properties and entities whose label matches, with their types and instance counts",
        "CLASS": "profiles a class on a sample of up to 300 of its instances: the 25 most used predicates, the type of "
                 "node each reaches, literals one hop further, and incoming links",
        "PATHS": "shows how instances of two classes, or a class and an entity, actually connect",
        "DESCRIBE": "lists the triples around one entity, up to 60 outgoing and 60 incoming",
        "RUN": "runs a draft and reports rows, distinct counts, empty columns and duplicates"}


def fig_actions(s: Study, D: dict, check: bool) -> None:
    rows, steps, full = [], [], {}
    names = ["A1 LLM-guided", "A2 skill-guided"]
    for c, name in (("A1", names[0]), ("A2", names[1])):
        eps = [r for m in s.included([c]) for r in s.recs(m, c).values()]
        for a in ACTIONS:
            calls = [float((r.get("tool_calls") or {}).get(a, 0)) for r in eps]
            rows.append({"action": a, "agent": name, "mean": round(float(np.mean(calls)), 2),
                         "head": f"{name} · {a}", "does": DOES[a], "share": r1(100 * np.mean([v > 0 for v in calls])),
                         "eps": len(eps)})
        # `steps` counts the model's replies, the one with the final query included: at most ten action
        # replies, then one more when the model is asked for its final query after the tenth.
        cum = 0
        for k, n in sorted(Counter(int(r.get("steps") or 0) for r in eps).items()):
            cum += n
            steps.append({"agent": name, "steps": k, "episodes": n, "head": f"{name} · {k} {'reply' if k == 1 else 'replies'}",
                          "share": r1(100 * n / len(eps)), "cum": r1(100 * cum / len(eps))})
        full[c] = round(100 * float(np.mean([int(r.get("steps") or 0) > 10 for r in eps])))
        if check:
            print(c, "episodes", len(eps), {a: next(x["mean"] for x in rows if x["agent"] == name and x["action"] == a) for a in ACTIONS},
                  "forced", round(100 * np.mean([bool(r.get("forced_final")) for r in eps]), 1))
    acols = [("agent", "agent"), ("action", "action"), ("does", "what the program does"),
             ("mean", "calls per episode", ".2f"), ("share", "episodes with the action (%)", ".1f")]
    scols = [("agent", "agent"), ("steps", "replies"), ("episodes", "episodes"),
             ("share", "share of the agent's episodes (%)", ".1f"), ("cum", "episodes with at most this many replies (%)", ".1f")]

    def build(T):
        x = {"field": "action", "type": "nominal", "sort": ACTIONS, "title": None,
             "axis": {"labelAngle": 0, "labelFontWeight": 600,
                      "labelFontSize": {"expr": f"containerSize()[0] < {NARROW} ? 10 : 12"}}}
        return {"width": "container", "height": 260, "data": {"values": rows},
                "params": [p_pick("agent"), p_hover("action")],
                "mark": {"type": "bar"},
                "encoding": {"x": x, "xOffset": {"field": "agent", "sort": names,
                                                  "scale": {"paddingInner": 0.08, "paddingOuter": 1.2}},
                             "y": {"field": "mean", "type": "quantitative", "title": "calls per episode, mean of the open models"},
                             "color": {"field": "agent", "type": "nominal", "scale": agent_scale(T), "title": None},
                             "opacity": focus("pick", "hover"), "tooltip": tip(acols, skip=("agent", "action"))}}

    def build_steps(T):
        return {"width": "container", "height": 240, "data": {"values": steps},
                "params": [p_pick("agent"), p_hover("steps")],
                "mark": {"type": "bar"},
                "encoding": {"x": {"field": "steps", "type": "ordinal", "title": "model replies in the episode, the final one included",
                                   "axis": {"labelAngle": 0}},
                             "xOffset": {"field": "agent", "sort": names, "scale": {"paddingInner": 0.08, "paddingOuter": 0.3}},
                             "y": {"field": "episodes", "type": "quantitative", "title": "episodes"},
                             "color": {"field": "agent", "type": "nominal", "scale": agent_scale(T), "title": None},
                             "opacity": focus("pick", "hover"), "tooltip": tip(scols, skip=("agent", "steps"))}}
    write_fig("actions", build,
              "<b>Figure 14.</b> Endpoint actions per episode, mean over the open models' 392 episodes per agent "
              "(A1 light, A2 dark orange), as the agent loop recorded them. Guided by the skill, the model searches "
              "less and profiles classes and runs queries more. A2's runs include those the program makes of a final "
              "query the model never ran (without them: 2.5 per episode).",
              rows, acols, 320, hint=("Hover a bar for its values; the action stays in focus for both agents. Click a "
                                      "legend entry to show only that agent; click an empty spot to show both again."),
              notes=["<b>Marks</b>: a bar per action and agent, the mean number of calls per episode.",
                     "<b>Actions</b>: " + "; ".join(f"<code>{a}</code> {DOES[a]}" for a in ACTIONS) + ".",
                     "<b>Calls per episode</b>: the calls of the action summed over an episode, averaged over the "
                     "episodes; <b>episodes with the action</b>: the share with at least one call.",
                     N_EPISODE, N_SETUP])
    write_fig("steps", build_steps,
              "<b>Figure 15.</b> Length of the agents' episodes in model replies, the reply with the final query "
              "included, over the seven open models' 392 episodes per agent (A1 light, A2 dark orange). An episode "
              "has at most ten replies with an action; after the tenth the model is asked once for its final query, "
              f"so eleven replies mean that it used every action: {full['A1']}% of the LLM-guided and {full['A2']}% "
              "of the skill-guided episodes.",
              steps, scols, 300, hint=("Hover a bar for its values; the episode length stays in focus for both agents. "
                                       "Click a legend entry to show only that agent; click an empty spot to show "
                                       "both again."),
              notes=["<b>Marks</b>: a bar per reply count and agent, the number of episodes of that length.",
                     N_EPISODE, "<b>Replies</b>: the model's replies in the episode, each with one action, the reply "
                     "with the final query included.", N_SETUP])


def fig_opus_cost(s: Study, D: dict) -> None:
    m = API[0]
    pi, pw, pr, po = PRICE[m]
    rows = []
    for c in CFGS:
        x = D["cells"][m][c]
        if not x:
            continue
        R = list(s.recs(m, c).values())
        tok = {k: float(np.mean([float(r.get(k) or 0) for r in R]))
               for k in ("input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens")}
        new = tok["input_tokens"] - tok["cache_write_tokens"] - tok["cache_read_tokens"]
        parts = {"c_new": (new, pi), "c_cw": (tok["cache_write_tokens"], pw), "c_cr": (tok["cache_read_tokens"], pr),
                 "c_out": (tok["output_tokens"], po)}
        for r in R:     # the prices above reproduce the recorded cost of every record
            ii, ww, rr, oo = (float(r.get(k) or 0) for k in ("input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens"))
            assert abs(((ii - ww - rr) * pi + ww * pw + rr * pr + oo * po) / 1e6 - float(r.get("cost_usd") or 0)) < 1e-5, r["question_id"]
        lo, hi = model_ci(s, m, c)
        rows.append({"cfg": c, "cfgl": cfgl(c), "head": f"{c} · {LABEL[c]}", "family": FAMILY[c],
                     "usd": round(x["usd"], 4), "cents": r1(100 * x["usd"]), "usd_txt": f"${x['usd']:.3f}",
                     "k": f"${1000 * x['usd']:,.0f}",
                     "f1": r1(x["f1v"]), "ci": ci_txt(lo, hi), "secs": r1(x["secs"]), "tokens": round(x["tok"]),
                     **{k: f"${n * p / 1e6:.4f} for {n:,.0f}" for k, (n, p) in parts.items()}})
    cols = [("cfgl", "configuration"), ("cents", "US cents per question", ".1f"), ("usd_txt", "US$ per question"),
            ("k", "US$ per 1,000 questions"),
            ("c_new", "new input (US$ for tokens)"), ("c_cw", "cache writes (US$ for tokens)"),
            ("c_cr", "cache reads (US$ for tokens)"), ("c_out", "output (US$ for tokens)"),
            ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f")]
    tt = tip(cols, skip=("cfgl",))
    sp = [r["usd"] for r in rows if r["family"] == "single pass"]
    ag = {r["cfg"]: r["usd"] for r in rows if r["family"] == "agent"}

    def build(T):
        x = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_x()}
        return {"width": "container", "height": 240, "data": {"values": rows}, "layer": [
            {"params": [p_pick("family"), p_hover("cfg")], "mark": {"type": "bar", "width": band()},
             "encoding": {"x": x, "y": {"field": "cents", "type": "quantitative", "title": "US cents per question"},
                          "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                          "opacity": focus("pick", "hover"), "tooltip": tt}},
            # cents, as the caption and the Fable table give them: short enough to label every bar, also on a phone
            {"mark": {"type": "text", "dy": -8},
             "encoding": {"x": x, "y": {"field": "cents", "type": "quantitative"}, "text": {"field": "cents", "format": ".1f"},
                          "opacity": focus("pick", "hover"), "tooltip": tt}}]}
    write_fig("opus_cost", build,
              "<b>Figure 16.</b> What a question costs with Claude Opus 5.5, in US cents at the list prices of "
              "November 2026. The agents pay for re-reading their transcript, partly offset by prompt caching: "
              f"{100 * ag['A1']:.1f} (A1) and {100 * ag['A2']:.1f} (A2) US cents per question, against "
              f"{100 * min(sp):.1f} to {100 * max(sp):.1f} in a single pass.",
              rows, cols, 330, hint=HINT_BARS,
              notes=["<b>Marks</b>: bar and number, the mean recorded cost per question of Claude Opus 5.5.",
                     N_USD.replace(" The open models cost GPU time only.", "") + " The parts in the data table are "
                     "the four terms of the sum, averaged over the questions.",
                     "<b>Prompt caching</b>: the prompt prefix that repeats between calls is written to the cache once "
                     "and read back at 0.20 instead of 4 per million tokens.",
                     N_VALUE, N_CI_MODEL, N_SECS, N_TOK, N_CFGS])


def fig_profiles(s: Study, D: dict) -> None:
    rows = []
    for m in OPEN + API:
        cells = {c: D["cells"][m][c] for c in CFGS if D["cells"][m][c]}
        best = max(cells, key=lambda c: cells[c]["f1v"]) if cells else None
        for c, x in cells.items():
            lo, hi = model_ci(s, m, c)
            rank = 1 + sum(1 for o in cells.values() if o["f1v"] > x["f1v"] + 1e-9)
            rows.append({"model": short(m), "cfg": c, "cfgl": cfgl(c), "head": f"{short(m)} · {cfgl(c)}",
                         "family": FAMILY[c], "f1": r1(x["f1v"]), "ci": ci_txt(lo, hi), "row": r1(x["f1"]),
                         "secs": r1(x["secs"]), "tokens": round(x["tok"]), "usd": usd(m, x),
                         "rank": f"{rank} of {len(cells)}", "best": c == best})
    cols = [("model", "model"), ("cfgl", "configuration"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("row", "row F1 (%)", ".1f"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f"), ("usd", "US$ per question"),
            ("rank", "rank among the model's configurations")]
    tt = tip(cols, skip=("model", "cfgl"))

    def build(T):
        x = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": {"labelAngle": 0, "labelFontSize": 10}}
        y = {"field": "f1", "type": "quantitative", "title": "value F1 (%)", "scale": {"domain": [0, 100]},
             "axis": {"tickCount": 3}}
        return {"data": {"values": rows}, "columns": 4,
                "facet": {"field": "model", "type": "nominal", "sort": [short(m) for m in OPEN + API], "title": None},
                "spec": {"width": 175, "height": 130, "layer": [
                    {"params": [p_pick("family"), p_hover("cfg")], "mark": {"type": "bar", "width": {"band": 0.7}},
                     "encoding": {"x": x, "y": y, "color": {"field": "family", "type": "nominal", "scale": fam_scale(T), "title": None},
                                  "opacity": focus("pick", "hover"), "tooltip": tt}},
                    {"transform": [{"filter": "datum.best"}], "mark": {"type": "text", "dy": -7, "fontSize": 11},
                     "encoding": {"x": x, "y": {"field": "f1", "type": "quantitative"}, "text": {"field": "f1", "format": ".1f"},
                                  "opacity": focus("pick", "hover"), "tooltip": tt}}]}}
    write_fig("profiles", build,
              "<b>Figure 17.</b> One profile per model: value F1 in the eight configurations, single passes blue, "
              "agents orange; the number marks the model's best configuration. Small and large models alike gain "
              "from exploring; which single pass suits a model differs.",
              rows, cols, 470, wide=True, hint=HINT_PANELS,
              notes=["<b>Marks</b>: one panel per model; a bar, the model's mean value F1 over the 56 questions in "
                     "the configuration.", N_VALUE, N_CI_MODEL, N_ROW, N_SECS, N_TOK, N_USD,
                     "<b>Rank</b>: the configuration's place among the model's eight, by value F1 (1 = best).",
                     N_CFGS, N_SETUP])


def fig_benchmark(bench_rows: list[dict], published: list[dict] | None = None) -> None:
    per = Counter(q["source_id"] for q in bench_rows)
    asks = {p["source_id"]: mask(p.get("question", "")) for p in (published or [])}
    derived = defaultdict(list)
    for q in sorted(bench_rows, key=lambda q: q["id"]):
        derived[q["source_id"]].append(f"{q['id']} ({q.get('category')})")
    rows = []
    for i in range(1, 23):
        g = f"gq{i:02d}"
        a = asks.get(g, "")
        rows.append({"query": g, "questions": per.get(g, 0), "asks": a,
                     "head": f"{g}: " + (a if len(a) <= 90 else a[:88].rstrip() + "…"),
                     "derived": "; ".join(derived.get(g, [])) or "none (its entries are not in release v2.2.1)"})
    cols = [("query", "published query"), ("asks", "the published query asks"), ("questions", "test questions derived"),
            ("derived", "the test questions (class)")]

    def build(T):
        x = {"field": "query", "type": "nominal", "title": "published query",
             "axis": {"labelAngle": -45, "labelOverlap": "greedy"}}     # on a phone every second or third label
        return {"width": "container", "height": 220, "data": {"values": rows}, "params": [p_hover("query")],
                "mark": {"type": "bar", "width": band(24, 0.7), "color": T["S"]},
                "encoding": {"x": x, "y": {"field": "questions", "type": "quantitative", "title": "test questions derived",
                                            "axis": {"values": list(range(max(r["questions"] for r in rows) + 1)),
                                                     "format": "d"}},
                             "opacity": focus("hover"), "tooltip": tip(cols, skip=("query", "asks"))}}
    write_fig("per_query", build,
              "<b>Figure 18.</b> Test questions derived from each of the maintainers' 22 published SPARQL queries "
              "(one to four each; the metadata entries gq15 asks for are not in release v2.2.1).",
              rows, cols, 290, wide=True, hint="Hover a bar to see what the published query asks and which test "
                                               "questions derive from it.",
              notes=["<b>Marks</b>: a bar per published query, the number of test questions derived from it.",
                     "<b>Derivation</b>: each question has a single information need about one entity, a condition "
                     "or an aggregate; its gold query is derived from the source query and verified on the pinned "
                     "snapshot of release v2.2.1, where it returns one to nine rows."])

    n_all = len(bench_rows)
    sizes = Counter(int(q.get("gold_rows") or 0) for q in bench_rows)
    srows = []
    for k in sorted(sizes):
        by = Counter(q.get("category") for q in bench_rows if int(q.get("gold_rows") or 0) == k)
        srows.append({"rows": k, "questions": sizes[k], "head": f"{k} {'row' if k == 1 else 'rows'} in the gold answer",
                      "share": r1(100 * sizes[k] / n_all), "by": ", ".join(f"{c} {by[c]}" for c in CLASSES if by[c])})
    scols = [("rows", "gold rows"), ("questions", "questions"), ("share", "share of the questions (%)", ".1f"),
             ("by", "by complexity class")]

    def build2(T):
        return {"width": "container", "height": 200, "data": {"values": srows}, "params": [p_hover("rows")],
                "mark": {"type": "bar", "width": band(24, 0.7), "color": T["S"]},
                "encoding": {"x": {"field": "rows", "type": "ordinal", "title": "rows of the gold answer", "axis": {"labelAngle": 0}},
                             "y": {"field": "questions", "type": "quantitative", "title": "questions"},
                             "opacity": focus("hover"), "tooltip": tip(scols, skip=("rows",))}}
    write_fig("answer_sizes", build2,
              "<b>Figure 19.</b> Size of the gold answers on the pinned release v2.2.1: every question returns one to nine "
              "rows, most of them exactly one.",
              srows, scols, 260, hint="Hover a bar for its values.",
              notes=["<b>Marks</b>: a bar per answer size, the number of questions whose gold query returns that "
                     "many rows on the pinned snapshot of release v2.2.1 (stored as <code>gold_rows</code>)."])

    cls = Counter((q.get("category"), int(q.get("hops") or 0)) for q in bench_rows)
    tot = Counter(q.get("category") for q in bench_rows)
    first = {}
    for q in sorted(bench_rows, key=lambda q: q["id"]):
        first.setdefault((q.get("category"), int(q.get("hops") or 0)), q)
    crow = []
    for (c, h), n in sorted(cls.items(), key=lambda x: (CLASSES.index(x[0][0]), x[0][1])):
        ex = first[(c, h)]
        crow.append({"class": c, "hops": h, "questions": n, "head": f"{c}, {h} {'edge' if h == 1 else 'edges'}",
                     "share": r1(100 * n / tot[c]), "example": f"{ex['id']}: {mask(ex['question'])}"})
    hops = sorted({r["hops"] for r in crow})
    ccols = [("class", "class"), ("hops", "edges"), ("questions", "questions"), ("share", "share of the class (%)", ".1f"),
             ("example", "first question")]

    def build3(T):
        return {"width": "container", "height": 200, "data": {"values": crow},
                "params": [p_pick("hops"), p_hover("hops")],
                "mark": {"type": "bar", "height": band(24, 0.7, "y"), "stroke": T["surface"], "strokeWidth": 2},
                "encoding": {"y": {"field": "class", "type": "nominal", "sort": CLASSES, "title": None},
                             "x": {"field": "questions", "type": "quantitative", "title": "questions", "stack": "zero"},
                             "order": {"field": "hops", "type": "quantitative"},
                             "color": {"field": "hops", "type": "ordinal", "title": "edges from anchor to answer",
                                       "scale": {"domain": hops, "range": T["steps"][:len(hops)]},
                                       "legend": {"columns": len(hops)}},     # one short row, also on a phone
                             "opacity": focus("pick", "hover"), "tooltip": tip(ccols, skip=("class",))}}
    write_fig("classes_count", build3,
              "<b>Figure 20.</b> The complexity classes of the 56 questions, split by the number of non-type edges the "
              "gold query walks from the entity the question names to the answer; the more a segment stands out from "
              "the background, the more edges.",
              crow, ccols, 270,
              hint=("Hover a segment for its values; the edge count stays in focus in every class. Click a legend "
                    "entry to show only that count; click an empty spot to show all again."),
              notes=["<b>Marks</b>: a bar per class, split into segments by edge count; a segment's length, its "
                     "number of questions.",
                     "<b>Class</b>, from the gold query by a fixed rule (<code>scripts/crosskg/cq_complexity.py</code>): "
                     "aggregation if it counts, groups, or orders and cuts the result; otherwise one-hop, two-hop or "
                     "multi-hop by the number of non-type edges on the path from the node the label filter constrains, "
                     "through the entity the question names, to the answer (1, 2, or 3 to 5)."])


def fig_graph() -> None:
    # Records per type in ONE named graph of the pinned release v2.2.1 (Zenodo record 23531121): the dump
    # spreadsheets_assertions_v2.2.1.ttl, graph <https://nfdi.fiz-karlsruhe.de/matwerk/spreadsheets_assertions>
    # (30,498 triples). A record is a distinct IRI subject with an asserted rdf:type of the classes named; counted
    # with rdflib over the dump on 2026-12-03 and written down here, as the Pages build has no snapshot.
    #   publications                 obo:IAO_0000311 (publication)
    #   software                     the subclasses of obo:IAO_0000010 (software), which no record has itself: 237
    #                                records, less the 26 of nfdi:NFDI_0001095 (their own bar) and the 9 of
    #                                nfdi:NFDI_0001047 (operating system)
    #   persons                      nfdi:NFDI_0000004 (person); 65 in spreadsheets_inferences and over all graphs
    #   organisations                obo:OBI_0000245 (organization) itself; 145 with the records of its subclasses
    #                                nfdi:NFDI_0000006 (consortium, 29) and mwo:MWO_0001022 (nfdi matwerk
    #                                consortium, 60)
    #   datasets                     obo:IAO_0001000 (data collection) itself; 56 with its subclass
    #                                nfdi:NFDI_0001204 (reference dataset, 4)
    #   registered SPARQL endpoints  nfdi:NFDI_0001095 (sparql endpoint)
    #   instruments                  pmd:PMD_0000602 (device; pmd: is https://w3id.org/pmd/co/)
    #   large-scale facilities       nfdi:NFDI_0001206 (large scale facility)
    # No record falls in two bars. The five dumps of the release hold 209,998 triples.
    data = [("publications", 235), ("software", 202), ("persons", 60), ("organisations", 56), ("datasets", 52),
            ("registered SPARQL endpoints", 26), ("instruments", 11), ("large-scale facilities", 8)]
    total = sum(v for _, v in data)
    rows = [{"class": k, "instances": v, "head": k, "share": r1(100 * v / total)} for k, v in data]
    cols = [("class", "type"), ("instances", "records"), ("share", "share of these records (%)", ".1f")]
    tt = tip(cols, skip=("class",))

    order = [k for k, _ in sorted(data, key=lambda kv: -kv[1])]

    def build(T):
        y = {"field": "class", "type": "nominal", "sort": order, "title": None, "axis": {"labelLimit": 240}}
        return {"width": "container", "height": 230, "data": {"values": rows}, "layer": [
            {"params": [p_hover("class")], "mark": {"type": "bar", "height": band(20, 0.66, "y"), "color": T["S"]},
             "encoding": {"y": y, "x": {"field": "instances", "type": "quantitative",
                                         "title": "records in the graph spreadsheets_assertions of release v2.2.1"},
                          "opacity": focus("hover"), "tooltip": tt}},
            {"mark": {"type": "text", "align": "left", "dx": 5},
             "encoding": {"y": y, "x": {"field": "instances", "type": "quantitative"},
                          "text": {"field": "instances"}, "opacity": focus("hover"), "tooltip": tt}}]}
    write_fig("graph", build,
              "<b>Figure 21.</b> What the curated part of MatWerk KG release v2.2.1 describes: records per type in "
              "its named graph of asserted spreadsheet content, <code>spreadsheets_assertions</code>, by the class "
              "asserted for each record (listed under How it is computed). Over all graphs of the release, with the "
              "inferred triples, the query under <a href=\"#try-the-endpoint\">Try the endpoint</a> counts 65 "
              "persons. The release holds 209,998 triples in five named graphs.",
              rows, cols, 260, hint="Hover a bar for its values.",
              notes=["<b>Marks</b>: a bar per type of record, the number of records of that type in the graph "
                     f"<code>spreadsheets_assertions</code> of release v2.2.1; <b>share</b>: records of the type / the "
                     f"{total} records shown.",
                     "<b>Types</b>: a record is a distinct subject with an asserted <code>rdf:type</code> in that "
                     "graph: publications <code>obo:IAO_0000311</code>; software, the subclasses of "
                     "<code>obo:IAO_0000010</code> except registered SPARQL endpoints (their own bar) and operating "
                     "systems (<code>nfdi:NFDI_0001047</code>); persons <code>nfdi:NFDI_0000004</code>; organisations "
                     "<code>obo:OBI_0000245</code> itself (its subclasses, consortia among them, hold 89 more); "
                     "datasets <code>obo:IAO_0001000</code> itself (its subclass reference dataset holds 4 more); "
                     "registered SPARQL endpoints <code>nfdi:NFDI_0001095</code>; instruments "
                     "<code>pmd:PMD_0000602</code> (device); large-scale facilities <code>nfdi:NFDI_0001206</code>. "
                     "No record counts in two bars. Prefixes: <code>obo:</code> http://purl.obolibrary.org/obo/, "
                     "<code>nfdi:</code> https://nfdi.fiz-karlsruhe.de/ontology/, <code>pmd:</code> "
                     "https://w3id.org/pmd/co/."])


# ── tables ──────────────────────────────────────────────────────────────────────────────────────
def tab_results(s: Study, D: dict) -> None:
    head = "| model | " + " | ".join(CFGS) + " |\n|---|" + "---:|" * len(CFGS) + "\n"
    lines = []
    for m in OPEN + API:
        vals = [D["cells"][m][c] for c in CFGS]
        best = max(v["f1v"] for v in vals if v)
        lines.append(f"| {short(m)} | " + " | ".join(
            ("**" + f"{v['f1v']:.1f}" + "**") if v and abs(v["f1v"] - best) < 1e-9 else (f"{v['f1v']:.1f}" if v else "–")
            for v in vals) + " |")
        if m == OPEN[-1]:
            mm = [D["means"][c] for c in CFGS]
            lines.append("| *mean of the open models* | " + " | ".join(f"*{x['mean']:.1f}*" for x in mm) + " |")
            lines.append("| *95% CI* | " + " | ".join(f"*{x['lo']:.0f}–{x['hi']:.0f}*" for x in mm) + " |")
            lines.append("| *seconds* | " + " | ".join(f"*{x['secs']:.1f}*" if x["secs"] < 10 else f"*{x['secs']:.0f}*" for x in mm) + " |")
            lines.append("| *tokens* | " + " | ".join(
                f"*{x['tok'] / 1000:.1f}k*" if x["tok"] < 10000 else f"*{x['tok'] / 1000:.0f}k*" for x in mm) + " |")
    write_tab("results", head + "\n".join(lines), cls="tab-compact")


def signed(x: float) -> str:
    """+1.0 / −1.0 with a true minus sign (U+2212)."""
    return f"+{x:.1f}" if x >= 0 else f"−{abs(x):.1f}"


def tab_tests(s: Study, D: dict) -> None:
    out = ["| contrast | Δ value F1 | p | Holm p | Δ row F1 | p (row) |", "|---|---:|---:|---:|---:|---:|"]
    pc = lambda p: "<0.001" if p < 0.001 else f"{p:.3f}"  # noqa: E731
    for a, b, q, what in TESTS:
        t, h = D["tests"][(a, b)], D["holm"][(a, b)]
        mark = " †" if t["p"] < 0.05 <= h else ""
        out.append(f"| {a} vs {b}: {what} | {signed(t['d'])} | {pc(t['p'])}{mark} | {pc(h)} | {signed(t['rowd'])} | "
                   f"{pc(t['rowp'])} |")
    write_tab("tests", "\n".join(out), cls="tab-compact")


def tab_models(s: Study, D: dict) -> None:
    # the parameters are text, left-aligned, so that they wrap (site.css keeps right-aligned cells on one line)
    out = ["| model | developer | parameters | reasoning | best configuration | value F1 | seconds |",
           "|---|---|---|---|---|---:|---:|"]
    for m in OPEN + API:
        cells = {c: D["cells"][m][c] for c in CFGS if D["cells"][m][c]}
        best = max(cells, key=lambda c: cells[c]["f1v"])
        size = PARAMS.get(m, "not disclosed")
        out.append(f"| {short(m)} (`{m}`) | {DEV[m]} | {size} | {REASON[m]} | {best} ({LABEL[best]}) | "
                   f"{cells[best]['f1v']:.1f} | {cells[best]['secs']:.0f} |")
    write_tab("models", "\n".join(out), cls="tab-compact tab-text")


def tab_questions(bench_rows: list[dict]) -> None:
    out = ["| id | class | edges | rows | from | question |", "|---|---|---:|---:|---|---|"]
    for q in sorted(bench_rows, key=lambda q: q["id"]):
        out.append(f"| `{q['id']}` | {q.get('category')} | {q.get('hops')} | {q.get('gold_rows')} | {q.get('source_id')} | "
                   f"{mask(q['question']).replace('|', '/')} |")
    write_tab("questions", "\n".join(out), cls="tab-compact tab-text")


def clip(text: str, n: int) -> str:
    text = (text or "").rstrip()
    return text if len(text) <= n else text[:n].rstrip() + f"\n[... {len(text) - n} more characters]"


def tab_prompt(root: Path) -> None:
    """The logged S5 prompt of one question (Qwen3.5 27B), as sent: system and user part."""
    p = root / "matwerk" / "test" / "qwen3.5_27b" / "prompt_log.jsonl"
    rec = next((json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()
                if l.strip() and json.loads(l).get("config") == "s5" and json.loads(l).get("question_id") == "cq_gq06_1"), None)
    if not rec:
        return
    md = ["=== \"System prompt\"", "", "    ```text"] + ["    " + l for l in mask(rec["system"]).splitlines()] + ["    ```", "",
          "=== \"User prompt (question and retrieved context)\"", "", "    ```text"] + \
         ["    " + l for l in clip(mask(rec["messages"][-1]["content"]), 5200).splitlines()] + ["    ```", "",
          "=== \"Reply\"", "", "    ```text"] + ["    " + l for l in mask(rec.get("reply", "")).splitlines()] + ["    ```"]
    write_tab("prompt_s5", "\n".join(md))


# ── Claude Fable 5.2: run on 2026-12-01, after the paper; shown apart from the paper's results ────────────
FABLE = "claude-fable-5-2"
FABLE_NAME = "Claude Fable 5.2"
WHAT = {"S0": "the question only", "S1": "10 ontology elements", "S2": "3 SPARQL query examples",
        "S3": "3 patterns", "S4": "S1 + S2", "S5": "S1 + S2 + S3",
        "A1": "S5 and a schema overview; the model chooses its actions",
        "A2": "the same, following the skill's method, with next-step coaching and final-answer checks"}


def fable_rows(s: Study, fab: Study) -> list[dict]:
    m = API[0]
    rows = []
    for c in CFGS:
        cf, co = fab.cell(FABLE, c), s.cell(m, c)
        if not cf or not co:
            continue
        vf = {k: float(r.get("f1_values") or 0) for k, r in fab.recs(FABLE, c).items()}
        vo = {k: float(r.get("f1_values") or 0) for k, r in s.recs(m, c).items()}
        t = perm_test(vf, vo)
        lo, hi = boot_ci(vf.values())
        olo, ohi = boot_ci(vo.values())
        om = s.mean_cell(c)
        rows.append({"cfg": c, "fable": cf["f1v"], "lo": lo, "hi": hi, "opus": co["f1v"], "olo": olo, "ohi": ohi,
                     "d": t[3] if t else None, "p": t[4] if t else None, "open": om["mean"] if om else None,
                     "fsecs": cf["secs"], "osecs": co["secs"], "fusd": cf["usd"], "ousd": co["usd"],
                     "ftok": cf["tok"], "otok": co["tok"], "n": cf["n"]})
    return rows


def fig_fable(s: Study, fab: Study | None) -> None:
    if fab is None:
        (FIG / "fable.html").write_text(f'<p class="note">No records of {FABLE_NAME} under results/fable52.</p>\n',
                                        encoding="utf-8")
        write_tab("fable", "")
        return
    F = fable_rows(s, fab)
    rows = []
    for r in F:
        c = r["cfg"]
        common = {"cfg": c, "cfgl": cfgl(c), "d": r1(r["d"]), "p": pc(r["p"]), "open": r1(r["open"])}
        rows.append({**common, "model": FABLE_NAME, "head": f"{FABLE_NAME} · {cfgl(c)}", "f1": r1(r["fable"]),
                     "lo": r1(r["lo"]), "hi": r1(r["hi"]), "ci": ci_txt(r["lo"], r["hi"]), "usd": f"${r['fusd']:.3f}",
                     "secs": r1(r["fsecs"]), "tokens": round(r["ftok"])})
        rows.append({**common, "model": NAME[API[0]], "head": f"{NAME[API[0]]} · {cfgl(c)}", "f1": r1(r["opus"]),
                     "lo": r1(r["olo"]), "hi": r1(r["ohi"]), "ci": ci_txt(r["olo"], r["ohi"]), "usd": f"${r['ousd']:.3f}",
                     "secs": r1(r["osecs"]), "tokens": round(r["otok"])})
    models = [FABLE_NAME, NAME[API[0]]]
    cols = [("cfgl", "configuration"), ("model", "model"), ("f1", "value F1 (%)", ".1f"), ("ci", "95% CI"),
            ("d", f"Δ value F1, Fable − Opus (points)", "+.1f"), ("p", "p (paired)"),
            ("open", "open models' mean (%)", ".1f"), ("secs", "seconds per question", ".1f"),
            ("tokens", "tokens per question", ",.0f"), ("usd", "US$ per question")]
    tt = tip(cols, skip=("cfgl", "model"))
    ahead = [r["cfg"] for r in F if r["d"] is not None and r["d"] > 0]
    behind = [cfgl(r["cfg"]) for r in F if r["d"] is not None and r["d"] <= 0]

    def build(T):
        y = {"field": "cfg", "type": "nominal", "sort": CFGS, "title": None, "axis": ax_cfg_y()}
        off = {"field": "model", "type": "nominal", "sort": models}
        col = {"field": "model", "type": "nominal", "sort": models, "title": None,
               "scale": {"domain": models, "range": [T["focus"], T["other"]]}}
        return {"width": "container", "height": 330, "data": {"values": rows}, "layer": [
            {"mark": {"type": "rule", "strokeWidth": 2},
             "encoding": {"y": y, "yOffset": off, "x": {"field": "lo", "type": "quantitative", "title": "value F1 (%)",
                                                         "scale": {"domain": [0, 100]}},
                          "x2": {"field": "hi"}, "color": col, "opacity": focus("pick", "hover")}},
            {"params": [p_pick("model"), p_hover("cfg", nearest=True)],
             "mark": {"type": "point", "filled": True, "size": 110, "stroke": T["surface"], "strokeWidth": 2},
             "encoding": {"y": y, "yOffset": off, "x": {"field": "f1", "type": "quantitative"}, "color": col,
                          "opacity": focus("pick", "hover"), "tooltip": tt}}]}
    write_fig("fable", build,
              f"<b>Figure 1.</b> {FABLE_NAME} (ink) against {NAME[API[0]]} (grey): value F1 per configuration with its "
              f"bootstrap 95% confidence interval over the 56 questions. {FABLE_NAME}, run on 1 December 2026 after the "
              f"paper, is ahead in {len(ahead)} of the {len(F)} configurations"
              + (f"; the exception is {', '.join(behind)}." if behind else "."),
              rows, cols, 400, wide=True, hint=HINT_DOTS,
              notes=["<b>Marks</b>: a point per model and configuration at its value F1, the line through it its 95% CI.",
                     N_VALUE, N_CI_MODEL,
                     "<b>Δ and p</b>: Fable − Opus, the difference of the two means, and a paired sign-flip "
                     "permutation test over the 56 questions (10,000 resamples, seed 0, two-sided, uncorrected).",
                     "<b>Open models' mean</b>: the paper's mean of the seven open models, for reference.",
                     N_SECS, N_TOK,
                     "<b>US$</b> per million tokens of new input, cache writes, cache reads and output: "
                     f"{FABLE_NAME} 8, 10, 0.20 and 40; {NAME[API[0]]} 4, 5, 0.20 and 20.",
                     "Both models run with effort <code>medium</code>, the same prompts, retrieval and scoring; the "
                     f"agents of {FABLE_NAME} used the endpoint tool with <code>SEARCH</code> as corrected on 28 "
                     "November 2026.", N_CFGS])
    # tab-compact (site.css): the headers wrap and the numbers do not, so the eight columns fit the text width
    out = ['<div class="tab-compact" markdown>', "",
           "| configuration | " + FABLE_NAME + " [95% CI] | " + NAME[API[0]] + " | Δ (Fable − Opus) | p (paired) | "
           "open models (mean) | seconds (Fable / Opus) | US cents (Fable / Opus) |", "|---|---|---|---|---|---|---|---|"]
    for r in F:
        p = "–" if r["p"] is None else ("<0.001" if r["p"] < 0.001 else f"{r['p']:.3f}")
        fv, ov = f"{r['fable']:.1f}", f"{r['opus']:.1f}"
        top = max(float(fv), float(ov))      # the higher value F1 of the row in bold (both, if they print the same)
        fv, ov = (f"**{v}**" if float(v) == top else v for v in (fv, ov))
        out.append(f"| {r['cfg']} {LABEL[r['cfg']]} | {fv} [{r['lo']:.0f}–{r['hi']:.0f}] | {ov} | "
                   f"{signed(r['d'])} | {p} | {r['open']:.1f} | {r['fsecs']:.1f} / {r['osecs']:.1f} | "
                   f"{100 * r['fusd']:.1f} / {100 * r['ousd']:.1f} |")
    tf = sum(r["fusd"] * r["n"] for r in F)
    to = sum(r["ousd"] * r["n"] for r in F)
    out += ["", "</div>", ""]
    out.append(f"The whole run ({sum(r['n'] for r in F)} records) cost US$ {tf:.2f} with {FABLE_NAME} and "
               f"US$ {to:.2f} with {NAME[API[0]]}, at the list prices of each.")
    write_tab("fable", "\n".join(out))
    for a_, b_ in [("A1", "S5"), ("A2", "S5"), ("A2", "A1")]:
        va = {k: float(r.get("f1_values") or 0) for k, r in fab.recs(FABLE, a_).items()}
        vb = {k: float(r.get("f1_values") or 0) for k, r in fab.recs(FABLE, b_).items()}
        t = perm_test(va, vb)
        if t:
            print(f"  {FABLE_NAME} {a_} vs {b_}: {t[1]:.1f} vs {t[2]:.1f} ({t[3]:+.1f}, p {t[4]:.4f})")
    agent = fab.recs(FABLE, "A1").values()
    print(f"  {FABLE_NAME}: A1 replies {np.mean([float(r.get('steps') or 0) for r in agent]):.1f}, total "
          f"${tf:.2f} (Opus ${to:.2f})")


def tab_deploy(s: Study, D: dict, fab: Study | None) -> None:
    """The configurations as a deployment sees them: what the model gets, and value F1 and seconds of the best open
    model, the open models' mean and Claude Opus 5.5."""
    q = "qwen3.5:27b"
    out = ["| configuration | what the model gets | Qwen3.5 27B | seconds | open models (mean) | seconds | "
           "Claude Opus 5.5 | seconds |", "|---|---|---|---|---|---|---|---|"]
    for c in CFGS:
        a, m, o = D["cells"][q][c], D["means"][c], D["cells"][API[0]][c]
        out.append(f"| **{c}** {LABEL[c]} | {WHAT[c]} | {a['f1v']:.1f} | {a['secs']:.0f} | {m['mean']:.1f} | "
                   f"{m['secs']:.0f} | {o['f1v']:.1f} | {o['secs']:.0f} |")
    write_tab("deploy_configs", "\n".join(out), cls="tab-compact tab-text")


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results" / "crosskg_v2")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    FIG.mkdir(parents=True, exist_ok=True)
    TAB.mkdir(parents=True, exist_ok=True)
    s = Study(a.root)
    D = collect(s)
    bench_rows = json.loads(BENCH.read_text(encoding="utf-8"))
    bench = {q["id"]: q for q in bench_rows}
    published = json.loads(PUBLISHED.read_text(encoding="utf-8")) if PUBLISHED.exists() else None
    fig_overview(s, D); fig_heatmap(s, D); fig_classes(s, D); fig_source(s, D); fig_agents(s, D)
    fig_strip(s, D, bench); fig_outcomes(s, D); fig_tests(s, D); fig_value_row(s, D); fig_f1_seconds(s, D)
    fig_cost_bars(s, D); fig_model_seconds(s, D); fig_actions(s, D, a.check); fig_opus_cost(s, D); fig_profiles(s, D)
    fig_benchmark(bench_rows, published); fig_graph()
    tab_results(s, D); tab_tests(s, D); tab_models(s, D); tab_questions(bench_rows)
    tab_prompt(a.root)     # the Method page shows an agent episode through its player (build_site_method.py)
    fab_root = ROOT / "results" / "fable52"
    fab = Study(fab_root) if (fab_root / "matwerk").is_dir() else None
    fig_fable(s, fab); tab_deploy(s, D, fab)
    if a.check:
        print({c: round(D["means"][c]["mean"], 1) for c in CFGS})
        print({c: round(D["means"][c]["secs"], 1) for c in CFGS})
        print("A2-A1", round(D["tests"][("A2", "A1")]["d"], 1), round(D["tests"][("A2", "A1")]["p"], 3), round(D["holm"][("A2", "A1")], 3))
        print("source split:", sum(D["src"].values()), "of", len(D["src"]))
    print(f"wrote {len(list(FIG.glob('*.html')))} figures to {FIG.relative_to(ROOT)} and "
          f"{len(list(TAB.glob('*.md')))} tables to {TAB.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
