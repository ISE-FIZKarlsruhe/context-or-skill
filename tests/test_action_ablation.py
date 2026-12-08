"""The action ablation and A2's aids (app/agent.py answer(drop=..., aids=...)), the probe classifier of
hand-written RUN queries, and the tables of scripts/crosskg/action_tables.py."""
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

import app.agent as ag  # noqa: E402

EP = "http://kg.example/sparql"
ALL_DROPS = [frozenset(d) for d in (("SEARCH",), ("CLASS",), ("PATHS",), ("DESCRIBE",), ("RUN",),
                                    ("CLASS", "PATHS"), ("CLASS", "PATHS", "DESCRIBE"),
                                    ("SEARCH", "CLASS", "PATHS", "DESCRIBE"))]


# ── an episode with a scripted model and a stubbed endpoint ─────────────────────────────────────
class ScriptedModel:
    """Replies from a list; records every system prompt and transcript it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []
        self.last_usage = {}
        self.cache_conversation = False

    def chat_messages(self, system, messages, provider=None, model=None):
        self.seen.append((system, [dict(m) for m in messages]))
        return self.replies.pop(0) if self.replies else "FINAL:\n```sparql\nSELECT ?x WHERE { ?x a ex:C }\n```"


# kgq's own texts that name its commands (scripts/kgq.py), as the agents see them
KGQ_EMPTY = ("WARNING: EMPTY. Usual causes: a class or property the data does not use (`search`, `class`), a "
             "wrong edge direction (`paths`), a label FILTER that does not match the stored text (`search` the "
             "name), or a required triple that only some instances have (make it OPTIONAL).")
KGQ_NO_LABEL = "no class labelled 'programming language' among instantiated classes; try `search programming language`"
KGQ_NO_INST = 'ex:Empty "empty class" has no instances. Use `search` to find the class the data actually uses.'
KGQ_RESOLVED = ('resolved \'softw\' -> ex:Software "software" (239 instances); also: ex:SoftwareTitle "software '
                'title" (214), ex:SoftwareRepository "software repository" (122)')
OVERVIEW = ("ENDPOINT http://kg.example/sparql\nCLASSES (most instances)\n     12  ex:Software \"software\"\n"
            "PREFIXES (auto-declared by `run`; declare them yourself in a final query):\n  ex: <http://ex.org/>\n"
            + ag._KGQ_NEXT_LINE)
OBS = {
    "SEARCH": '"fortran": 2 matching labels\n  CLASSES (distinct instances)\n        12  ex:Software "software"',
    "CLASS": KGQ_RESOLVED + '\nCLASS ex:Software "software": 12 instances\n  ex:lang -> ex:Language [12]\n'
             '    then rdfs:label -> literal\n' + KGQ_NO_INST,
    "PATHS": 'PATHS from ex:Software (class) to ex:Language (class)\n 1 hop:\n  ?a ex:lang ?b  [12]\n' + KGQ_NO_LABEL,
    "DESCRIBE": 'ENTITY ex:E1 "Fortran"\n  rdfs:label "Fortran"',
    "RUN": "3 rows x 1 columns  (0.1s)\n?x\nex:S1",
}


def episode(monkeypatch, tmp_path, replies, **kw):
    """Runs one episode; returns (result, the model's view, the actions the endpoint got)."""
    model = ScriptedModel(replies)
    agent = ag.KGAgent(endpoint=EP, generator=model, cache_dir=str(tmp_path))
    acted = []

    def act(action, arg, query, tools):
        acted.append(action)
        return OBS[action] if action != "RUN" or "EMPTY" not in query else "0 rows x 1 columns  (0.1s)\n" + KGQ_EMPTY
    monkeypatch.setattr(agent, "act", act)
    monkeypatch.setattr(agent, "overview", lambda: OVERVIEW)
    monkeypatch.setattr(agent, "context", lambda *a, **k: "Retrieved context:\nex:lang")
    monkeypatch.setattr(agent, "_notes", lambda kg, q, obs: ["a NOTE about (SEARCH or CLASS shows the classes the data uses)"])
    out = agent.answer("Which software is written in Fortran?", tools="all", **kw)
    return out, model.seen, acted


Q = "```sparql\nSELECT ?x WHERE { ?x a ex:Software ; ex:lang ?l . ?l rdfs:label ?n FILTER(CONTAINS(LCASE(?n), \"fortran\")) }\n```"


def test_a_removed_action_is_refused_and_spends_the_reply(monkeypatch, tmp_path):
    out, seen, acted = episode(monkeypatch, tmp_path, ["SEARCH: fortran", "CLASS: ex:Software",
                                                        "RUN:\n" + Q, "FINAL:\n" + Q],
                               method="skill", drop=("CLASS",))
    assert "CLASS" not in acted and acted.count("SEARCH") == 1
    assert out["blocked_actions"] == {"CLASS": 1} and out["dropped_actions"] == ["CLASS"]
    assert "CLASS" not in out["tool_calls"] and out["steps"] == 4
    refusal = seen[2][1][-1]["content"]
    assert refusal.startswith("OBSERVATION:\nNot available in this task: CLASS.")
    system = seen[0][0]
    assert "  CLASS: <class>" not in system and "Not available in this task: CLASS." in system
    for a in ("SEARCH", "PATHS", "DESCRIBE", "RUN", "FINAL"):
        assert re.search(rf"^  {a}:", system, re.M), a


def test_without_run_the_program_runs_no_query(monkeypatch, tmp_path):
    out, seen, acted = episode(monkeypatch, tmp_path, ["SEARCH: fortran", "RUN:\n" + Q, "FINAL:\n" + Q],
                               method="skill", drop=("RUN",))
    assert "RUN" not in acted                      # neither the model's RUN nor the unrun check
    assert out["blocked_actions"] == {"RUN": 1} and not out.get("gates")
    assert out["sparql"].endswith(Q.split("\n")[1] + "\n") or "SELECT ?x" in out["sparql"]
    assert "a query you have RUN" not in seen[0][0] and "the ```sparql block of your query" in seen[0][0]


def _names(text: str, action: str) -> bool:
    """Whether a text names an action: as the protocol writes it, or as kgq writes its command."""
    return bool(re.search(rf"\b{action}\b", text) or re.search(rf"`{action.lower()}\b", text))


@pytest.mark.parametrize("method", ["free", "skill"])
def test_the_program_never_names_a_removed_action(monkeypatch, tmp_path, method):
    for drop in ALL_DROPS:
        replies = ["SEARCH: fortran", "CLASS: ex:Software", "PATHS: ex:Software ; ex:Language",
                   "DESCRIBE: ex:E1", "RUN:\n" + Q.replace("fortran", "EMPTY"), "no action here", "FINAL:\n" + Q]
        out, seen, _ = episode(monkeypatch, tmp_path, replies, method=method, tolerant=True, drop=drop)
        program = "\n".join(m["content"] for m in seen[-1][1] if m["role"] == "user")
        # what the program wrote: the task (overview included) and the observations, without the
        # refusals, which name the action the model tried
        program = re.sub(r"Not available in this task: [A-Z, ]+\.", "", program)
        for a in drop:
            for line in program.splitlines():
                if line.startswith(("Question:", "SPARQL endpoint:")):
                    continue
                assert not _names(line, a), (method, sorted(drop), a, line)


def test_kgq_texts_are_the_ones_scrubbed():
    """The overview line and hints _scrub and _scrub_overview rewrite are kgq's own (no drift)."""
    src = ag.KGQ_PATH.read_text(encoding="utf-8")
    assert '"NEXT: `search <words>` for the question\'s concepts and names; `class <CLASS>` for how "' in src
    assert '"instances are described; `paths <A> <B>` for how two things connect."' in src
    assert "PREFIXES (auto-declared by `run`; declare them yourself in a final query):" in src
    assert "try `search %s`" in src and "Use `search` to find the class the data actually uses." in src
    assert "resolved %r -> %s (%d instances); also: %s" in src


@pytest.mark.parametrize("drop", ALL_DROPS)
def test_kgq_texts_lose_every_removed_command(drop):
    for text in (OVERVIEW, KGQ_EMPTY, KGQ_NO_LABEL, KGQ_NO_INST, KGQ_RESOLVED):
        out = ag._scrub(ag._scrub_overview(text, drop), drop)
        for a in drop:
            assert not _names(out, a), (sorted(drop), a, out)
    if "SEARCH" in drop:
        assert "also:" not in ag._scrub(KGQ_RESOLVED, drop)
        assert ag._scrub(KGQ_NO_LABEL, drop) == "no class labelled 'programming language' among instantiated classes"


def test_coach_sentences_without_actions_name_only_what_is_left():
    obs = ag._COACH_OBS
    for drop in ALL_DROPS:
        for bits in range(16):
            ok = Counter({a: (bits >> i) & 1 for i, a in enumerate(("SEARCH", "CLASS", "PATHS", "RUN"))})
            for act in ("", "SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN"):
                if act in drop:
                    continue                      # a removed action is never run, so never coached on
                for o in obs:
                    text = ag._next_step(ok, act, o, drop)
                    for a in drop:
                        assert not re.search(rf"\b{a}\b", text), (sorted(drop), act, o, text)


def test_full_agents_are_unchanged():
    for system in (ag.SYSTEM_ALL, ag.SYSTEM_SKILL):
        formatted = system.format(rules="R", max_steps=10)
        assert ag._system_without(formatted, frozenset()) == formatted
    assert ag._coach_texts(frozenset()) is ag._coach_texts()
    for text in (OVERVIEW, KGQ_EMPTY, KGQ_NO_LABEL, KGQ_NO_INST, KGQ_RESOLVED):
        assert ag._scrub(text, frozenset()) == text and ag._scrub_overview(text, frozenset()) == text


def test_kgq_hints_and_notes_lose_removed_actions():
    empty = ("EMPTY. Usual causes: a class or property the data does not use (`search`, `class`), a wrong "
             "edge direction (`paths`), a label FILTER that does not match the stored text (`search` the name).")
    out = ag._scrub(empty, frozenset({"SEARCH", "PATHS"}))
    assert "`search`" not in out and "`paths`" not in out and "(`class`)" in out
    assert ag._scrub("(SEARCH or CLASS shows the classes the data uses)", frozenset({"CLASS"})) == \
        "(SEARCH shows the classes the data uses)"


A1_OBS = dict(method="free", tolerant=True, aids={"triples": True, "notes": True, "protocol": True})
A2_METHOD = dict(method="skill", aids={"coach": False, "checks": False})


def test_a1_with_a2s_observations(monkeypatch, tmp_path):
    out, seen, _ = episode(monkeypatch, tmp_path, ["PATHS: ex:Software ; ex:Language",
                                                    "RUN:\n" + Q.replace("fortran", "EMPTY"), "FINAL:\n" + Q], **A1_OBS)
    user = [m["content"] for m in seen[-1][1] if m["role"] == "user"]
    assert "NOTE: a NOTE" in user[2]                      # the diagnostics under the empty RUN
    assert "Next (step" not in "\n".join(user)            # no coach
    assert not out.get("gates") and out["aids"] == {"triples": True, "notes": True, "protocol": True,
                                                     "coach": False, "checks": False}
    assert seen[0][0] == ag.SYSTEM_ALL.format(rules=ag._RULES, max_steps=10)   # A1's own prompt
    assert seen[0][1][0]["content"].endswith("Begin with your first action.")


def test_a1_obs_and_a2_method_see_the_same_observations(monkeypatch, tmp_path):
    """They differ in the system prompt only; the feedback on a FINAL without its query names the
    skill's rule (a query you have RUN) for A2."""
    replies = ["SEARCH: fortran", "CLASS: ex:Software", "PATHS: ex:Software ; ex:Language", "DESCRIBE: ex:E1",
               "RUN:\n" + Q.replace("fortran", "EMPTY"), "no action here", "FINAL: the answer", "FINAL:\n" + Q]
    _, a1, _ = episode(monkeypatch, tmp_path, replies, **A1_OBS)
    _, a2, _ = episode(monkeypatch, tmp_path, replies, **A2_METHOD)
    obs1 = [m["content"] for m in a1[-1][1] if m["role"] == "user"]
    obs2 = [m["content"] for m in a2[-1][1] if m["role"] == "user"]
    assert obs1[0] == obs2[0]                             # the task, with the same opening line
    assert obs1[1:7] == obs2[1:7]                         # tool observations and the plain-line hint
    assert obs1[7].replace("your query", "the query you RAN") == obs2[7]
    assert "names the next step" not in a2[0][0] and a1[0][0] != a2[0][0]


def test_a2_without_coach_or_checks(monkeypatch, tmp_path):
    out, seen, acted = episode(monkeypatch, tmp_path, ["FINAL:\n" + Q], **A2_METHOD)
    assert out["gates"] == [] and acted == [] and out["steps"] == 1      # the FINAL is taken as it is
    assert "names the next step" not in seen[0][0] and seen[0][1][0]["content"].endswith("Begin with your first action.")
    out, seen, acted = episode(monkeypatch, tmp_path, ["SEARCH: fortran", "FINAL:\n" + Q], method="skill",
                               aids={"coach": False})
    assert out["gates"] == ["unrun"] and "Next (step" not in seen[-1][1][-1]["content"]
    out, seen, _ = episode(monkeypatch, tmp_path, ["FINAL:\n" + Q], method="skill", aids={"checks": False})
    assert "names the next step" in seen[0][0] and seen[0][1][0]["content"].endswith("Begin with step 2 of the method: SEARCH.")


def test_invalid_ablations_are_refused(monkeypatch, tmp_path):
    agent = ag.KGAgent(endpoint=EP, generator=ScriptedModel([]), cache_dir=str(tmp_path))
    with pytest.raises(ValueError):
        agent.answer("q", drop=("FINAL",))
    with pytest.raises(ValueError):
        agent.answer("q", method="guided", drop=("CLASS",))
    with pytest.raises(ValueError):
        agent.answer("q", method="free", aids={"coach": True})
    with pytest.raises(ValueError):
        agent.answer("q", method="skill", aids={"colour": True})


def test_the_first_step_left_opens_the_episode(monkeypatch, tmp_path):
    _, seen, _ = episode(monkeypatch, tmp_path, ["FINAL:\n" + Q], method="skill",
                         drop=("SEARCH", "CLASS", "PATHS", "DESCRIBE"))
    assert seen[0][1][0]["content"].endswith("Begin with step 5 of the method: RUN.")
    _, seen, _ = episode(monkeypatch, tmp_path, ["FINAL:\n" + Q], method="skill", drop=("SEARCH",))
    assert seen[0][1][0]["content"].endswith("Begin with step 3 of the method: CLASS.")


def test_provenance_takes_the_first_source(tmp_path):
    kgq = ag.load_kgq(str(tmp_path))
    kg = kgq.KG(EP)
    prefixes = {**kgq.WELL_KNOWN, "ex": "http://ex.org/"}
    kg.prefixes = prefixes
    overview, context = "ex:Software (12), ex:knows", "ex:lang is a property; ex:knows; PREFIX has: <http://ex.org/has>"
    steps = [("SEARCH", 'ex:Software "software" and ex:E12', "software"),
             # a RUN whose NOTE quotes the term its own query used: no source of it
             ("RUN", "0 rows\nNOTE: ex:E3 has no instances in this graph", "SELECT * WHERE { ?s ex:p ex:E3 }"),
             ("DESCRIBE", "ex:E1 and <http://ex.org/E2>", "ex:E9")]
    q = ("PREFIX has: <http://ex.org/has>\nSELECT ?x WHERE { ?x a ex:Software ; ex:lang ex:E1 ; has: ?h . "
         "?y ex:knows <http://ex.org/E2> , ex:E3 }")
    got = ag.provenance(q, overview, context, steps, kg, prefixes)
    # E1 is not E12; has: is a term written as a prefix with nothing after its colon; E3 stays unseen
    assert got == {"iris": 7, "unseen": 1, "overview": 1, "context": 2, "both": 1, "DESCRIBE": 2}
    # a DESCRIBE of E1 does not show E1 itself
    got = ag.provenance("SELECT * WHERE { ex:E1 ?p ?o }", "", "", [("DESCRIBE", "ENTITY ex:E1", "ex:E1")], kg, prefixes)
    assert got == {"iris": 1, "unseen": 1}
    assert "http://ex.org/has" not in ag._query_iris(q, prefixes)        # kg_unknown_iris: unchanged


@pytest.mark.parametrize("query,kinds", [
    ('SELECT ?x ?l WHERE { ?x rdfs:label ?l FILTER(CONTAINS(LCASE(?l), "fortran")) }', ["search"]),
    ('SELECT ?x WHERE { ?x ?p ?o FILTER(REGEX(STR(?o), "Wulfinghoff")) }', ["search"]),
    ('SELECT ?x ?t WHERE { ?x obo:IAO_0000590 ?n ; a ?t FILTER(CONTAINS(?n, "Atomistica")) }', ["search"]),
    ("SELECT ?p (COUNT(*) AS ?n) WHERE { ?x a nfdi:NFDI_0000123 . ?x ?p ?o } GROUP BY ?p", ["class"]),
    ("SELECT ?p WHERE { ?s ?p ?x . ?x a nfdi:C }", ["class"]),
    ("SELECT ?p ?o WHERE { <https://ex.org/E1> ?p ?o }", ["describe"]),
    ("SELECT ?s ?p WHERE { ?s ?p nfdi:E1 }", ["describe"]),
    ("SELECT * WHERE { ?a a nfdi:A . ?a ?p ?m . ?m ?q ?b . ?b a nfdi:B }", ["paths"]),
    ("SELECT ?p WHERE { ?a a nfdi:A . ?b a nfdi:B . ?a ?p ?b }", ["paths"]),
    ("SELECT ?p WHERE { ?a a nfdi:A . ?a ?p nfdi:E1 }", ["paths"]),
    ("SELECT DISTINCT ?t WHERE { ?x a ?t }", ["schema"]),
    ("SELECT ?c WHERE { ?c rdfs:subClassOf obo:BFO_0000040 }", ["schema"]),
    ("SELECT DISTINCT ?p WHERE { ?s ?p ?o }", ["schema"]),
    ('SELECT ?e WHERE { ?p rdfs:label ?n ; obo:RO_0000056 ?c . ?c obo:IAO_0000235 ?e '
     'FILTER(CONTAINS(LCASE(?n), "wulf")) }', []),
    ("SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE { ?s a nfdi:NFDI_0000123 }", []),
    ("this is not SPARQL", ["unread"]),
    ("SELECT ?x WHERE { VALUES ?x { 1 2 } }", []),
])
def test_run_probe_kinds(query, kinds):
    assert ag.run_probe_kinds(query) == kinds


def test_evaluation_configs_of_the_ablation():
    code = ("import json, sys; sys.path.insert(0, 'scripts'); import eval_odp_ablation as ev; "
            "print(json.dumps({k: ev.AGENT_CONFIGS[k] for k in ev.AGENT_CONFIGS}, default=list))")
    env = {k: v for k, v in os.environ.items() if k not in ("PROMPT_STYLE", "ODP_CATALOG_PATH")}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    cfg = json.loads(out.stdout.strip().splitlines()[-1])
    assert "drop" not in cfg["a1"] and "aids" not in cfg["a1"] and "drop" not in cfg["a2"]
    assert cfg["a1_noclasspaths"]["drop"] == ["CLASS", "PATHS"] and cfg["a2_runonly"]["drop"] == [
        "SEARCH", "CLASS", "PATHS", "DESCRIBE"]
    for a in ("a1", "a2"):
        for v in ("nosearch", "noclass", "nopaths", "nodescribe", "norun", "noclasspaths", "nostructure", "runonly"):
            c = cfg[f"{a}_{v}"]
            assert {k: c[k] for k in c if k != "drop"} == cfg[a], (a, v)
    assert cfg["a1_obs"]["aids"] == {"triples": True, "notes": True, "protocol": True}
    assert cfg["a2_method"]["aids"] == {"coach": False, "checks": False}
    assert cfg["a2_nocoach"]["method"] == "skill" and cfg["a2_nochecks"]["aids"] == {"checks": False}


def test_action_tables_on_records(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts" / "crosskg"))
    import action_tables as at
    qs = [(f"q{i}", ["one-hop", "two-hop", "multi-hop", "aggregation"][i % 4]) for i in range(8)]
    for model in ("ministral-3:8b", "qwen3.5:27b"):
        folder = tmp_path / "matwerk" / "test" / model.replace(":", "_")
        folder.mkdir(parents=True)
        recs, traces = [], []
        for qid, cat in qs:
            for cfg, f in (("a1", 80.0), ("a1_noclass", 50.0), ("a2", 70.0), ("a1_obs", 75.0)):
                recs.append({"question_id": qid, "llm": f"ollama|{model}", "config": cfg, "category": cat,
                             "f1_values": f, "f1": f - 10, "total_seconds": 30.0, "total_tokens": 60000,
                             "steps": 6, "tool_calls": {"SEARCH": 2, "RUN": 1}, "gold_rows": 1,
                             **({"blocked_actions": {"CLASS": 1}} if cfg == "a1_noclass" else {}),
                             "provenance": {"iris": 3, "context": 1, "SEARCH": 2}})
                run = ("SELECT ?p WHERE { ?x a ex:C . ?x ?p ?o }" if cfg == "a1_noclass"
                       else "SELECT ?x WHERE { ?x a ex:C }")
                probe = "SELECT ?p ?o WHERE { <http://ex.org/E1> ?p ?o }"      # never ran: not counted
                traces.append({"llm": f"ollama|{model}", "config": cfg, "question_id": qid,
                               "trace": [{"step": 1, "action": "RUN", "query": run, "observation": "1 rows"},
                                         {"step": 2, "action": "RUN", "query": probe, "gate": "ground",
                                          "observation": "Not yet (steps 2-4): ..."},
                                         {"step": 11, "action": "RUN", "query": probe}]})
        (folder / "eval_raw.json").write_text(json.dumps(recs), encoding="utf-8")
        (folder / "agent_traces.jsonl").write_text("\n".join(json.dumps(t) for t in traces), encoding="utf-8")
    s = at.Runs(tmp_path)
    res = at.variant_tests(s)
    assert set(res) == {("a1", "noclass")}
    t = res[("a1", "noclass")]
    assert t["d"] == pytest.approx(-30.0) and t["x"] == pytest.approx(50.0) and len(t["models"]) == 2
    text = "\n".join(at.table_effect(s, res) + at.table_aids(s) + at.table_probes(s, at._probe_kinds()))
    assert "**−30.0**" in text and "A1 with A2's observations" in text
    probe_rows = [ln for ln in text.splitlines() if ln.startswith("| A1 without CLASS |")]
    assert probe_rows and "| 100% | 0% |" in probe_rows[0]           # every episode rebuilt CLASS with a RUN
    cells = [c.strip() for c in probe_rows[0].strip("|").split("|")]
    # configuration | RUNs | drafts | search | class | paths | describe | schema | ...: the gated and the
    # unrun DESCRIBE-like queries are not counted, so one RUN per episode, a class probe, no describe
    assert cells[1] == "1.00" and cells[4] == "1.00" and cells[6] == "0.00"
