#!/usr/bin/env python3
"""
prompt_examples.py — the exact prompts of the evaluation: every LLM call the runs logged for the
example questions (run.sh / run_api.sh set PROMPT_LOG_IDS; each cell writes
<cell>/prompt_log.jsonl), rendered as Markdown.

  single pass (S0-S5)  the system prompt, the user prompt with its context blocks, the reply
  agents (A1, A2)      the system prompt and the whole transcript: each reply (one action), the
                       observation the program sent back, the next reply ...

    python scripts/crosskg/prompt_examples.py [--root results/crosskg_v2] [--model qwen3.5:27b]
        [--out results/crosskg_v2/prompt_examples_<model>.md] [--clip 1800]
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORDER = ["s0", "s1", "s2", "s3", "s4", "s5", "a1", "a2"]
NAME = {"s0": "S0 zero-shot", "s1": "S1 ontology elements", "s2": "S2 SPARQL query examples",
        "s3": "S3 patterns", "s4": "S4 ontology elements + SPARQL query examples",
        "s5": "S5 ontology elements + SPARQL query examples + patterns",
        "a1": "A1 LLM-guided agent", "a2": "A2 skill-guided agent"}


def clip(text: str, n: int) -> str:
    text = text or ""
    return text if n <= 0 or len(text) <= n else text[:n] + f"\n[... {len(text) - n} more characters]"


def fence(text: str) -> str:
    return "````text\n" + text.rstrip() + "\n````"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT / "results/crosskg_v2")
    ap.add_argument("--model", default=None, help="substring of the model to show (default: the first found)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--clip", type=int, default=1800, help="clip each prompt or reply (0 = full)")
    a = ap.parse_args()

    calls = defaultdict(list)
    for p in sorted(a.root.glob("*/*/*/prompt_log.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if a.model and a.model not in r.get("llm", ""):
                continue
            calls[(r.get("kg") or p.parts[-4], r["question_id"], r["llm"], r["config"])].append(r)
    if not calls:
        raise SystemExit(f"no logged prompts under {a.root}" + (f" for {a.model}" if a.model else "")
                         + ": none of the questions run was in PROMPT_LOG_IDS (a smoke run's questions "
                         "usually are not)")
    model = sorted({k[2] for k in calls})[0]           # the full "provider|model" name of the calls
    calls = {k: v for k, v in calls.items() if k[2] == model}
    md = [f"# Prompt examples ({model.split('|')[-1]})", "",
          "Every LLM call of the example questions, as sent. Retrieved context is part of the user prompt.", ""]
    for kg in ("matwerk",):
        qids = sorted({k[1] for k in calls if k[0] == kg and model in k[2]})
        for qid in qids:
            first = next(v[0] for k, v in calls.items() if k[0] == kg and k[1] == qid)
            md += [f"## {kg}: {qid}", "", f"> {first.get('question', '')}", ""]
            for cfg in ORDER:
                cs = sorted(calls.get((kg, qid, model, cfg), []), key=lambda r: r["call"])
                if not cs:
                    continue
                md += [f"### {NAME[cfg]}", ""]
                if cfg.startswith("s"):
                    c = cs[0]
                    md += ["**System prompt**", "", fence(clip(c["system"], a.clip)), "",
                           "**User prompt**", "", fence(clip(c["messages"][-1]["content"], a.clip)), "",
                           "**Reply**", "", fence(clip(c["reply"], a.clip)), ""]
                elif cfg in ("a1", "a2"):
                    last = cs[-1]
                    md += ["**System prompt**", "", fence(clip(last["system"], a.clip)), ""]
                    for i, m in enumerate(last["messages"] + [{"role": "assistant", "content": last["reply"]}]):
                        who = "Task" if i == 0 else ("Model" if m["role"] == "assistant" else "Program (observation)")
                        md += [f"**{who}**", "", fence(clip(m["content"], a.clip)), ""]
                else:                                   # a method with a fresh prompt per step
                    md += [f"**System prompt (step 1)**", "", fence(clip(cs[0]["system"], a.clip)), ""]
                    for c in cs:
                        kind = "JSON" if c.get("json_schema") else "text"
                        md += [f"**Step {c['call'] + 1} prompt** ({kind} reply)", "",
                               fence(clip(c["messages"][-1]["content"], a.clip)), "",
                               f"**Step {c['call'] + 1} reply**", "", fence(clip(c["reply"], a.clip)), ""]
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in model.split("|")[-1])
    out = a.out or a.root / f"prompt_examples_{safe}.md"
    out.write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {out} ({sum(len(v) for v in calls.values())} logged calls)")


if __name__ == "__main__":
    main()
