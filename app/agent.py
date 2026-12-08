"""
agent.py — Tool-using NL->SPARQL agent: the sparql-kg-qa skill's method for ANY LLM.

The Claude Code skill (.claude/skills/sparql-kg-qa) gives Claude an endpoint-
introspection tool (kgq.py) and a method. This module gives the SAME tool and
method to every backend the RGVC pipeline supports (Ollama, OpenAI, Gemini,
Anthropic, HuggingFace) through a plain-text action protocol, so open models
without native function calling take part on equal terms:

    SEARCH: <text> [; <text> ...]     CLASS: <class>             PATHS: <A> ; <B> [; 3]
    DESCRIBE: <IRI>                   RUN: + ```sparql block     FINAL: + ```sparql block

Ablation knobs (the ag_* configs in scripts/eval_odp_ablation.py):
    tools    "run" — execute-only: the model explores with its own queries and sees
                     raw result rows (a naive agent with endpoint access)
             "all" — the skill's toolset: schema overview, label search, class
                     profiles, path finding, and `run` with diagnostics
    context  any of "terms", "examples", "odps", "props": the RGVC pipeline's own
             retrieved context blocks (same retriever, same formatting) added to the task
    method   how the skill's workflow reaches the model (tools "all" only):
             "free"   — a condensed method paragraph; the model picks every action
             "skill"  — an adaptation of SKILL.md (steps, final-query rules, common
                        mistakes) as the system prompt; after each observation the program
                        names the next step, and it sends back, once each, the first RUN or
                        FINAL before any term was grounded, a FINAL whose query was never
                        RUN, and a FINAL whose query returned nothing
             "guided" — the program runs the workflow (plan -> SEARCH -> choose anchor ->
                        CLASS -> PATHS -> draft -> RUN -> check: DONE, a corrected query,
                        or one lookup) and asks the model one small question per step in a
                        fresh prompt: JSON choices (schema-constrained on Ollama), the query;
                        it DESCRIBEs the linked entity, or else the entity the question names,
                        when no path reaches it or the first query returns nothing (SKILL.md
                        step 6), and tells the model to write that entity's IRI
             "skill" and "guided" also show PATHS and DESCRIBE results as triple patterns to
             copy, and add NOTE lines to a query that returned nothing or failed: what in it
             cannot match, each checked against the endpoint (_query_notes). "free" sees kgq's
             output as it is.
    tolerant also read replies that bend the plain protocol: native tool calls (XML <invoke>,
             JSON action objects), an action without its colon, after a label in the coach's
             style or after an echoed observation, an unfenced query, and arguments in a copied
             notation (a term followed by its label, '[; ...]', comma lists); on by default for
             "skill"/"guided"

Action ablation (scripts/crosskg/run_action_ablation.sh): answer(drop=...) runs the free or skill
method without some of SEARCH, CLASS, PATHS, DESCRIBE and RUN (FINAL always stays). The removed
actions leave the action list of the system prompt, and one line says they are not available; the
rest of the prompt is unchanged, so a variant differs from the full agent in its actions alone. A
removed action the model writes anyway is not run: the reply is spent and the observation says so
(counted in blocked_actions). The program never names a removed action: the step coach, the gates,
the NOTE lines and kgq's warnings name only what is left, and without RUN the program does not run
the final query either (no execution feedback at all). With nothing removed, prompts, parsing and
observations are the full agent's, byte for byte. Every episode of the free and skill methods also
records the provenance of its final query: for each IRI it names, where the model saw it first (the
retrieved context, the schema overview, the observation of an action, or nowhere).

Run-level switch: KGAgent(lenient_skips=True) accepts a class profile or path search in which
kgq skipped a section after its own timeout (after the usual three attempts), instead of
discarding the episode as an endpoint failure. Off by default, which is the behaviour of the runs
before the cross-KG study; the cross-KG runs (scripts/crosskg/run.sh --lenient-skips) and the
service (app/service.py) use it. Use it only for runs in which every compared config is run the
same way.
"""
from __future__ import annotations

import argparse
import builtins
import importlib.util
import io
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from .config import get_settings
from .prompts import ANSWER_RULES, SPARQL_RULES, _example_block, _odp_block, _prop_block, _term_block
from .rag import Generator
from .validator import validate_sparql

ROOT = Path(__file__).resolve().parent.parent
KGQ_PATH = ROOT / ".claude" / "skills" / "sparql-kg-qa" / "scripts" / "kgq.py"
MAX_OBS_CHARS = 6000          # observations are clipped so small-context models keep up

# identical to the RGVC evaluation prompts (app/prompts.py); with PROMPT_STYLE=v2 (the cross-KG
# study) the agents also get the single pass's SPARQL syntax rules
_RULES = (f"{SPARQL_RULES}\n{ANSWER_RULES}" if os.getenv("PROMPT_STYLE", "").lower() == "v2"
          else ANSWER_RULES)

SYSTEM_ALL = """\
You answer a question over a knowledge graph by writing SPARQL for its endpoint. You work in
steps. In each reply write one short line of reasoning, then exactly ONE action, then stop:
the system answers with an OBSERVATION.

Actions:
  SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
  CLASS: <class>                 how instances of a class are described: each outgoing predicate,
                                 the type of node it reaches, literal values one hop further,
                                 and incoming links
  PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity),
                                 in 1-2 hops (or 3)
  DESCRIBE: <IRI>                every triple around one entity
  RUN:                           execute the query in a ```sparql block under this line; returns
                                 row count, distinct values per column, warnings, first rows
  FINAL:                         your answer: the ```sparql block whose result answers the
                                 question, then one sentence
Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.

Method: the live graph, not your memory of an ontology, decides which classes, properties and
paths exist. SEARCH the question's concepts and names (try synonyms); CLASS the anchor class to
see where names, URLs or identifiers actually sit (often on an intermediate node); PATHS when two
things must be connected; RUN the query and read its warnings (EMPTY, duplicates,
cross-products, never-bound columns, LIMIT reached); compare counts with what CLASS reported;
then FINAL.

{rules}
You have at most {max_steps} actions. FINAL ends the task."""

SYSTEM_RUN = """\
You answer a question over a knowledge graph by writing SPARQL for its endpoint. You work in
steps. In each reply write one short line of reasoning, then exactly ONE action, then stop:
the system answers with an OBSERVATION.

Actions:
  RUN:     execute the query in a ```sparql block under this line; returns the row count and
           the first rows
  FINAL:   your answer: the ```sparql block whose result answers the question, then one sentence

You may explore the graph with your own queries (which classes and predicates exist, how
instances of a class are described) before answering.

{rules}
You have at most {max_steps} actions. FINAL ends the task."""

# method="skill": .claude/skills/sparql-kg-qa/SKILL.md for the text protocol (each kgq command
# is an action; `run --final` is not needed because the program declares the prefixes).
SYSTEM_SKILL = """\
You answer a question over a knowledge graph by writing SPARQL for its endpoint, following the
method below step by step. In each reply write one short line of reasoning, then exactly ONE
action, then stop: the system answers with an OBSERVATION and names the next step.

The live graph, not your memory of an ontology, decides which classes, properties and paths
exist. Ground every term in the endpoint, find the path the instances actually use, run the
query, and let the result counts tell you whether it is right.

Actions:
  SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
  CLASS: <class>                 how instances of a class are described
  PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity)
  DESCRIBE: <IRI>                every triple around one entity
  RUN:                           execute the query in a ```sparql block under this line
  FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                 one sentence
Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.

Method:
1. The schema overview in the task lists the named graphs, the most-used classes and properties
   with labels and counts, and the prefixes RUN declares for you.
2. SEARCH each concept and named entity in the question, one text each, separated by ';'.
   Search synonyms too (author: creator, contributor; city: place, location). A class flagged
   !obsolete or with 0 instances is not the one the data uses.
3. CLASS the anchor class, the things the question asks for: every outgoing predicate with the
   type of node it reaches, the literal values one hop further (names, URLs and e-mails often
   sit on an intermediate node), and incoming links.
4. PATHS shows how instances of two classes, or a class and one entity, actually connect:
   direction, intermediate node type, how many instances. Add '; 3' when 1-2 hops find nothing.
5. RUN the query and read its warnings before you trust the rows:
   - EMPTY: a term, an edge direction or a label filter is wrong. Re-check with SEARCH, CLASS,
     PATHS; one empty result is not an answer.
   - duplicates, or rows far above every column's distinct count: add DISTINCT; tie each
     OPTIONAL to its own node type, or the OPTIONALs multiply.
   - LIMIT or server cap reached: the answer is cut off.
   - a column never bound: its OPTIONAL never matches; the value lives somewhere else (CLASS
     shows where).
   - compare the row count with the instance count CLASS reported (12 projects should not give
     900 rows).
6. DESCRIBE an entity when a join or filter misbehaves.
7. FINAL with the query whose result answers the question.

{rules}
Match a named entity case-insensitively on its label: ?x rdfs:label ?name .
FILTER(CONTAINS(LCASE(STR(?name)), "...")), with the label text you saw in SEARCH, in lower case,
in place of ...; or write the entity's IRI from SEARCH in the query.

Common mistakes:
- writing a predicate you expect (worksAt, hasAuthor): SEARCH and CLASS, use what the data has
- pasting a shown label into a query: a term is shown as prefix:local "label"; write only
  prefix:local. A class follows "a", a property is the middle of a triple, an entity never is
- following the ontology's intended path when the data uses another: PATHS shows what the
  instances really do
- trusting a non-empty result: check row and distinct counts against CLASS
- reading a name with rdfs:label on the entity itself: CLASS shows whether names hang off an
  intermediate node
- COUNT without DISTINCT: the store may hold the same triple in several graphs

You have at most {max_steps} actions. FINAL ends the task."""

# method="guided": one system prompt for the JSON steps, one for writing and checking queries.
G_SYSTEM_JSON = ("You prepare a SPARQL query over a knowledge graph. Reply with one JSON object "
                 "and nothing else.")
_G_CORE = """\
You write SPARQL for a knowledge graph. The evidence comes from the graph's live endpoint: use
only the classes, properties, edge directions and paths it shows, not the ones you expect from
an ontology. In a class profile, "P -> T [n]" means ?x P ?y with ?y a T, and an indented
"then Q -> literal" under it means the value sits one node further: ?x P ?y . ?y Q ?value
(names, URLs and e-mails often do). A path line or a triple line is a pattern you can copy.
The evidence shows a term as prefix:local "label": write only prefix:local in a query, never the
label in quotes. A class follows "a" (?x a <class>); a property is the middle of a triple; an
entity is the subject or object of a triple, never the middle.
{rules}
For an entity the question names, write its IRI from the evidence where its node goes. To match
a name instead, bind the label and test it: ?x rdfs:label ?name . FILTER(CONTAINS(LCASE(STR(?name)),
"...")), with the label text from the evidence, in lower case, in place of ..."""
G_SYSTEM_DRAFT = _G_CORE + "\nReply with the query in one ```sparql block."
G_SYSTEM_CHECK = _G_CORE + "\nYou now check a query's result: reply in one of the three forms the task lists."

G_PLAN_SCHEMA = {"type": "object",
                 "properties": {"names": {"type": "array", "items": {"type": "string"}},
                                "concepts": {"type": "array", "items": {"type": "string"}},
                                "synonyms": {"type": "array", "items": {"type": "string"}}},
                 "required": ["names", "concepts", "synonyms"]}
G_CHOOSE_SCHEMA = {"type": "object",
                   "properties": {"anchor": {"type": "string"}, "linked": {"type": "string"}},
                   "required": ["anchor", "linked"]}

G_CHECKLIST = """\
Check the result as the method says:
- EMPTY: a term, an edge direction or a label filter is wrong; one empty result is not an answer.
- ERROR: fix the syntax (braces, dots, prefixes) or the term.
- duplicate rows, or rows far above every column's distinct count: add DISTINCT; tie each
  OPTIONAL to its own node type.
- LIMIT or server cap reached: the answer is cut off; no LIMIT when the question asks for all.
- a column never bound: its value lives somewhere else (the class profile shows where).
- the row count should fit the instance counts in the class profile.
- the columns: what the question asks for and nothing else; for "how many", one COUNT(DISTINCT ...).
Reply with exactly one of these:
- DONE, if the result answers the question
- a corrected query, in one ```sparql block
- one lookup for evidence you are missing, as a single line in one of these forms:
    SEARCH: <one word or name, as the graph's labels would write it>
    CLASS: <class>
    PATHS: <A> ; <B>      (how instances of class A connect to class or entity B)
    DESCRIBE: <IRI>       (every triple around one entity)"""

_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)          # reasoning models (deepseek-r1)
_ACTION = re.compile(r"^[ \t>*_`#-]*(SEARCH|CLASS|PATHS|DESCRIBE|RUN|"
                     r"FINAL(?:[ \t]+(?:ANSWER|QUERY|SPARQL(?:[ \t]+QUERY)?))?)"
                     r"[ \t*_`]*:[ \t]*(.*)$", re.I | re.M)
# Common variant: "Action: SEARCH" / "Action: RUN" with the argument after it or on an
# "Input:" line below (ReAct habit of many models).
_ACTION_ALT = re.compile(r"^[ \t>*_`#-]*Action[ \t*_`]*:[ \t*_`]*(SEARCH|CLASS|PATHS|DESCRIBE|RUN|FINAL)"
                         r"[ \t*_`]*:?[ \t]*(.*)$", re.I | re.M)
_INPUT = re.compile(r"^[ \t>*_`#-]*(?:Action[ \t]+)?Input[ \t*_`]*:[ \t]*(.*)$", re.I | re.M)
_FENCE = re.compile(r"```[ \t]*[A-Za-z]*[ \t]*\n(.*?)```", re.S)
_QUERY_FORM = re.compile(r"\b(SELECT|ASK|CONSTRUCT)\b", re.I)
_QUERY_START = re.compile(r"\s*(PREFIX|BASE|SELECT|ASK|CONSTRUCT)\b", re.I)
_ROWS = re.compile(r"^(\d+) rows", re.M)
# Endpoint unreachable (not a model error): kgq's network/timeout wrapper and gateway errors.
_TRANSPORT = re.compile(r"network error or timeout|HTTP 50[234]\b", re.I)
# A section kgq skipped after its own timeout: "(two-hop values skipped: network error or
# timeout ...)" in a class profile, "(2-hop pattern ... skipped: ...)" in a path search. With
# lenient_skips the rest of such an output is a valid partial observation. A search whose
# classification failed ("partly failed") is not: it lists every hit as an entity.
_SKIPPED = re.compile(r"^\s*\([^()\n]*skipped[^\n]*$", re.M)
# kgq's failure line "network error or timeout after <N>s: <reason>"; a gateway error has no reason
_FAILURE = re.compile(r"network error or timeout after [\d.]+s: ([^\n)]*)|HTTP 50[234]\b")


def _read_timeouts_only(text: str) -> bool:
    """Every failure in a tool output is a read timeout (the store accepted the query and did not
    answer in time): none is a refused or reset connection or a gateway error, and no search lost
    its classification (such a search lists every hit as an entity, see _SKIPPED)."""
    reasons = [m.group(1) for m in _FAILURE.finditer(text)]
    # "timed out" over HTTP, "The read operation timed out" over HTTPS; a connect timeout is
    # "<urlopen error timed out>" and stays an outage
    return (bool(reasons) and all(re.fullmatch(r"(?:The read operation )?timed out", (r or "").strip())
                                  for r in reasons)
            and "classification partly failed" not in text)


class EndpointUnavailable(RuntimeError):
    """Raised by KGAgent.answer when tool calls failed on transport: the episode is not a model
    result, so the evaluation records an error and --resume retries the question."""


def _queries(text: str) -> list[str]:
    return [b.strip() for b in _FENCE.findall(text) if _QUERY_FORM.search(b)]


# ── the tolerant parser: native tool-call syntax read as one protocol action ──
# Tool names are matched on their word tokens ("run_sparql", "searchClasses"), so a name such
# as "Brunel University" is not RUN; the first action in this order whose words occur wins.
_TOOL_PRIORITY = (("SEARCH", {"search", "lookup"}), ("PATHS", {"path", "paths"}),
                  ("DESCRIBE", {"describe"}), ("CLASS", {"class", "classes", "profile"}),
                  ("FINAL", {"final", "answer"}), ("RUN", {"run", "execute", "sparql", "query"}))
_CALL_NAME_KEYS = ("action", "tool", "tool_name", "type", "function", "command", "actions")
_ARG_KEYS = ("action_input", "input", "arguments", "parameters", "args", "params")
_QUERY_KEYS = ("query", "sparql", "q", "code", "input", "body", "command", "text")
_OPTION_KEYS = {"limit", "sample", "top", "top_in", "max_rows", "timeout", "refresh", "method", "url",
                "endpoint", "language", "format", "headers", "reasoning", "thought", "explanation",
                "description", "comment"}
_XML_CALL = re.compile(r"<function_calls\b|</invoke>|<parameter\b", re.I)   # real markup, not a quoted tag
_XML_OPEN = re.compile(r"<invoke\s+name=[\"']([^\"']+)[\"'][^<>]*>", re.I)
_XML_TAGS = re.compile(r"<invoke\b[^<>]*>|</invoke>|</function_calls>", re.I)
_XML_STOP = r"(?=</parameter>|</invoke>|<parameter\b|<invoke\b|</function_calls>|$)"
_XML_PARAM = re.compile(r"<parameter\s+name=[\"']([^\"']+)[\"'][^<>]*>(.*?)" + _XML_STOP, re.S | re.I)
_XML_INNER = re.compile(r"<invoke\s+name=[\"']([^\"']+)[\"'][^<>]*>(.*?)" + _XML_STOP, re.S | re.I)
_XML_TAG = re.compile(r"</?(?:invoke|parameter|function_calls)\b[^<>]*>", re.I)
# Where a SPARQL query really starts (not prose such as "Select this" or "ask for"): a prefix
# declaration, SELECT followed by a variable, * or (, or ASK / CONSTRUCT followed by a group.
_SPARQL_START = (r"(PREFIX\s+[\w-]*:\s*<|BASE\s*<|SELECT\s+(?:DISTINCT\s+|REDUCED\s+)?[?$*(]|"
                 r"ASK\s*(?:WHERE\s*)?\{|CONSTRUCT\s*(?:WHERE\s*)?\{)")
_SPARQL_LINE = re.compile(r"(?im)^[^\S\n]*" + _SPARQL_START)   # not ^\s*: linear on runs of blank lines
_SPARQL_ANY = re.compile(r"(?i)(?<![\w:?$])" + _SPARQL_START)
# The tolerant parser's last resort: an action written without its colon ("SEARCH FIZ
# Karlsruhe", "RUN" above an unfenced query), in capitals at the start of a line, so prose
# such as "Run the query below" is not read as one.
_BARE = re.compile(r"^[ \t>*_`#-]*(SEARCH|CLASS|PATHS|DESCRIBE|RUN|FINAL)\b[ \t*_`]*(.*)$", re.M)
# a class, entity or property named by IRI or prefixed name (the prefix is bounded, so a long
# degenerate word costs linear time; a bare IRI ends before a backtick or '*' of markdown)
_TERM = re.compile(r"<[^<>\s]+>|https?://[^\s<>\"'`*]+|[A-Za-z][\w-]{0,63}:[A-Za-z0-9_][\w.-]*")


def _tool_action(name) -> str | None:
    """The protocol action a short tool name stands for; None for long or unknown names."""
    name = str(name or "").strip()
    toks = {t.lower() for t in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)}
    if not toks or len(name) > 40 or len(toks) > 4:
        return None
    if "describe" in toks and toks & {"class", "classes"}:    # describe_class = a class profile
        return "CLASS"
    return next((a for a, words in _TOOL_PRIORITY if toks & words), None)


# Solution modifiers after the WHERE group, in SPARQL syntax only (so "Limit the output ..."
# or the rest of a curl command after "LIMIT 50" is not taken for part of the query).
_PAREN = r"\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"   # a parenthesised expression, two levels of nesting
# a function call as a sort key: a SPARQL built-in or aggregate, or a cast / extension function named
# by prefixed name or IRI, with its '(' right after the name -- not prose after the query ('Note
# (important)', 'Organisations (145 in total)'), the next query's 'SELECT (COUNT(...) AS ?n)' or a
# trailing 'VALUES (?a ?b)'
_SORT_FN = (r"(?:(?:STR|LANG|LANGMATCHES|DATATYPE|BOUND|IRI|URI|BNODE|RAND|ABS|CEIL|FLOOR|ROUND|"
            r"CONCAT|SUBSTR|STRLEN|REPLACE|UCASE|LCASE|ENCODE_FOR_URI|CONTAINS|STRSTARTS|STRENDS|"
            r"STRBEFORE|STRAFTER|YEAR|MONTH|DAY|HOURS|MINUTES|SECONDS|TIMEZONE|TZ|NOW|UUID|STRUUID|"
            r"MD5|SHA1|SHA256|SHA384|SHA512|COALESCE|IF|STRLANG|STRDT|sameTerm|isIRI|isURI|isBLANK|"
            r"isLITERAL|isNUMERIC|REGEX|COUNT|SUM|MIN|MAX|AVG|SAMPLE|GROUP_CONCAT)"
            r"|[A-Za-z][\w-]*:[A-Za-z_][\w.-]*|<[^<>\s]*>)" + _PAREN)
_SOLUTION_MOD = re.compile(
    r"\s*(ORDER\s+BY(?:\s*(?:(?:ASC|DESC)\s*" + _PAREN + r"|\?\w+|" + _SORT_FN + r"|" + _PAREN + r"))+"
    r"|GROUP\s+BY(?:\s*(?:\?\w+|" + _PAREN + r"))+|HAVING\s*" + _PAREN +
    r"|LIMIT\s+\d+|OFFSET\s+\d+)", re.I)


def _group_end(q: str, i: int) -> int:
    """Index just past the brace that closes the group opening at q[i] ('{'); -1 if it never
    closes. Braces inside string literals do not count."""
    depth, quote, j = 0, "", i
    while j < len(q):
        c = q[j]
        if quote:
            if c == "\\":
                j += 1
            elif c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def _sparql_span(text: str, start: re.Pattern) -> str:
    """The query in text from `start` to the brace that closes its group (for CONSTRUCT the
    WHERE group after the template), plus the solution modifiers right after it; '' if there
    is no real query start or no closed group. Braces and modifiers are read with IRIs, strings
    and '#' comments blanked (_mask), so an apostrophe or a brace in a comment counts for nothing."""
    m = start.search(text)
    if not m:
        return ""
    q = text[m.start(1):]
    mq = _mask(q)                                         # same positions as q
    first = mq.find("{")
    end = _group_end(mq, first) if first >= 0 else -1
    if end < 0:
        return ""
    if re.search(r"(?i)\bCONSTRUCT\b", mq[:first]):       # CONSTRUCT { template } WHERE { ... }
        nxt = re.match(r"(?i)\s*(?:WHERE\s*)?\{", mq[end:])
        if nxt:
            end2 = _group_end(mq, end + nxt.end() - 1)
            end = end2 if end2 > 0 else end
    pos = end
    while (mod := _SOLUTION_MOD.match(mq, pos)):
        pos = mod.end()
    return q[:pos].strip()


def _sparql_in(text: str) -> str:
    """The SPARQL query inside a tool argument: a fenced block, else the span from a real query
    start, wherever it begins (e.g. after 'query=' in a curl command)."""
    qs = _queries(text)
    return qs[0] if qs else _sparql_span(text, _SPARQL_ANY)


def _call_action(name: str, params: dict) -> str | None:
    """The action a tool call names: a short action/tool/type/... parameter that maps to one
    (removed from params), else the call's own name, else a short 'name' parameter."""
    for k in _CALL_NAME_KEYS:
        act = _tool_action(params.get(k, ""))
        if act:
            params.pop(k)
            return act
    act = _tool_action(name)
    if act is None and _tool_action(params.get("name", "")):
        act = _tool_action(params.pop("name"))
    return act


def _call_result(act: str | None, params: dict, body: str) -> tuple[str | None, str, str]:
    """(action, argument, query) from a call's parameters, or None when the call carries no
    usable argument: no text for SEARCH/CLASS/PATHS/DESCRIBE, no SPARQL query for RUN/FINAL.
    A call naming no known tool (a shell or HTTP call) that carries a query is a RUN."""
    if act in (None, "RUN", "FINAL"):
        cands = [params[k] for k in _QUERY_KEYS if params.get(k)] + list(params.values()) + [body]
        query = next((q for q in map(_sparql_in, cands) if q), "")
        return (act or "RUN", "", query) if query else (None, "", "")
    hops = _hops(str(params.pop("hops", "")).strip())   # '3', '3 hops', '--hops 3'
    vals = [v.strip() for k, v in params.items() if v.strip() and k not in _OPTION_KEYS] or (
        [body.strip()] if body.strip() else [])
    if not vals:
        return None, "", ""
    if act == "PATHS":
        return act, " ; ".join(vals[:2] + (["3"] if hops == "3" else [])), ""
    return act, ("; ".join(vals) if act == "SEARCH" else vals[0]), ""


def _xml_call(text: str):
    """(name, params, body) of the first XML tool call: <invoke name=...> with <parameter>
    tags, nested <invoke name=k>v</invoke> used as parameters, or bare text inside the call."""
    if not _XML_CALL.search(text):
        return None
    m, p = _XML_OPEN.search(text), _XML_PARAM.search(text)
    if m:
        start = m.end()
    elif p:
        start = p.start()
    else:
        return None
    # the call ends where its <invoke> closes (nested invokes counted) or at </function_calls>
    end, depth = len(text), 1 if m else 0
    for tag in _XML_TAGS.finditer(text, start):
        t = tag.group(0).lower()
        if t.startswith("</function_calls"):
            end = tag.start()
            break
        depth += -1 if t.startswith("</invoke") else 1
        if depth <= 0:
            end = tag.start()
            break
    region = text[start:end]
    params: dict[str, str] = {}
    for k, v in _XML_PARAM.findall(region) + _XML_INNER.findall(region):
        if v.strip():
            params.setdefault(k.lower(), v.strip())
    body = "" if params else _XML_TAG.sub(" ", region).strip()
    return (m.group(1) if m else ""), params, body


def _is_call(obj: dict) -> bool:
    """A JSON object with an explicit tool-call key, not a data record such as
    {"type": "class", "label": "Software"}."""
    return any(k in obj for k in ("action", "tool", "tool_name", "function")) or (
        any(k in obj for k in ("name", "type")) and any(k in obj for k in ("arguments", "action_input", "parameters")))


def _json_tool_obj(text: str) -> dict | None:
    """A JSON object that is the reply's tool call: inside <tool_call> tags, in a fence, the
    reply itself, or -- with an explicit call key -- the object that ends the reply after a
    line of reasoning (optionally after 'Action:'); not a JSON record quoted in prose."""
    m = re.search(r"<tool_call>(.*?)(?:</tool_call>|$)", text, re.S | re.I)
    if m:
        obj = _json_obj(m.group(1))
    elif (m := re.search(r"```[ \t]*(?:json)?[ \t]*\n?\s*(\{.*\})\s*```", text, re.S | re.I)):
        obj = _json_obj(m.group(1))
    elif text.strip().startswith("{"):
        obj = _json_obj(text)
    else:
        m = re.search(r"(?ms)^[ \t>*_`-]*(?:Action[ \t*_`]*:[ \t]*\n?[ \t]*)?(\{.*\})\s*\Z", text)
        obj = _json_obj(m.group(1)) if m else None
    return obj if obj and _is_call(obj) else None


def _json_call(obj: dict) -> tuple[str | None, str, str]:
    if isinstance(obj.get("function"), dict):     # OpenAI style {"type": "function", "function": {...}}
        obj = obj["function"]
    names = {k: obj[k] for k in (*_CALL_NAME_KEYS, "name") if isinstance(obj.get(k), str)}
    raw = next((obj[k] for k in _ARG_KEYS if k in obj), {k: v for k, v in obj.items() if k not in names})
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            raw = json.loads(raw)                 # "arguments": "{\"text\": ...}"
        except ValueError:
            raw = {"input": raw}
    if isinstance(raw, (str, list)):
        raw = {"input": raw}
    params = ({str(k).lower(): "; ".join(s for s in _strings(v) if s.strip()) for k, v in raw.items()}
              if isinstance(raw, dict) else {})
    act = _call_action("", names)
    return _call_result(act, params, "") if act else (None, "", "")


def _tool_call(text: str) -> tuple[str | None, str, str]:
    """A reply written in a model's native tool-call syntax, read as one action: Anthropic-style
    XML (<invoke name=...> with <parameter> tags, nested invokes, or a bare body), or a JSON
    object such as {"action": "SEARCH", "action_input": "..."}, {"name": "run_sparql",
    "arguments": {...}} or <tool_call>{...}</tool_call>. Used by the tolerant parser only, after
    the plain protocol found nothing; (None, "", "") when no usable call is found."""
    got = _xml_call(text)
    if got:
        name, params, body = got
        orig = dict(params)
        act = _call_action(name, params)          # the call's own name or action parameter
        if act:
            read = _call_result(act, params, body)
            if read[0]:
                return read
        for k, v in [*orig.items(), ("", body)]:  # a value in the plain protocol: "SEARCH: dataset"
            if not v or k in _OPTION_KEYS:
                continue
            a, arg, q = parse_action(v)
            if (a in ("SEARCH", "CLASS", "PATHS", "DESCRIBE") and arg.strip()) or (
                    a in ("RUN", "FINAL") and q and _ACTION.search(v)):
                return a, arg, q
        for v in orig.values():                   # JSON inside a parameter
            obj = _json_obj(v) if v.lstrip().startswith(("{", "[")) else None
            if obj:
                got_json = _json_call(obj)
                if got_json[0]:
                    return got_json
        return _call_result(None, dict(orig), body) if act is None else (None, "", "")
    obj = _json_tool_obj(text)
    return _json_call(obj) if obj else (None, "", "")


# the header line of a kgq class profile or path list, which a model echoing an observation
# copies: never an action
_KGQ_HEAD = re.compile(r'CLASS \S+(?: "[^"\n]*")?: \d+ instances|PATHS from \S+(?: "[^"\n]*")? \((?:class|entity)\) to ')


def _bare_action(text: str) -> tuple[str | None, str, str]:
    """An action written without its colon (see _BARE), else an unfenced query alone, read as
    RUN. The argument of SEARCH / CLASS / PATHS / DESCRIBE may stand on the next line; the
    query of RUN / FINAL is the unfenced one from the action line on. An echoed kgq header line
    is no action. Used by the tolerant parser only, after everything else found nothing."""
    m = next((b for b in _BARE.finditer(text) if not _KGQ_HEAD.match(b.group(0).strip(" \t>*_`#-"))), None)
    if not m:
        q = _sparql_span(text, _SPARQL_LINE)
        return ("RUN", "", q) if q else (None, "", "")
    act, arg = m.group(1), m.group(2).strip()
    if act in ("RUN", "FINAL"):
        return act, arg, _sparql_span(text[m.start(2):], _SPARQL_ANY)
    if not arg:
        nxt = re.match(r"[ \t]*\n\s*([^\n]+)", text[m.end():])
        arg = nxt.group(1).strip() if nxt and not _BARE.match(nxt.group(1)) else ""
    arg = re.sub(r"^\((.*)\)$", r"\1", arg).strip("`*\"' ")       # SEARCH("FIZ Karlsruhe")
    return (act, arg, "") if arg else (None, "", "")


# the '[; <text> ...]' notation of the action list, copied into an argument ('FIZ [; ROR]')
_NOTATION = re.compile(r"\[\s*(?=;)|(?<=\S)\s*\](?=\s*(?:\[|;|$))")
_COMMENT = re.compile(r"(?<!\s)\s+#\s.*$", re.S)                # 'website  # Focus on ...'


def _search_texts(arg: str) -> str:
    """A SEARCH argument as the protocol means it: the brackets of the '[; ...]' notation dropped
    ('FIZ Karlsruhe [; ROR identifier]' -> 'FIZ Karlsruhe ; ROR identifier'), a bracketed list
    read as more texts ('work [workplace, employment]'), a trailing '# comment' cut, and comma-
    separated texts split when no ';' or '|' separates them (SEARCH matches label substrings, so a
    part of a name still finds the label that holds it). A single digit is the hop count of PATHS
    copied into the wrong action ('[; 3]'), not a text. An argument whose texts this leaves as
    they are is returned unchanged."""
    texts = lambda a: [t.strip().strip("\"'") for t in re.split(r"[;|]", a) if t.strip()]  # as act() reads them  # noqa: E731
    out = _COMMENT.sub("", arg)
    if re.search(r"\[\s*;", out) or re.search(r";[^;\[]*\]\s*$", out):
        out = _NOTATION.sub("", out)
    # a list in brackets set off from the words ('work [a, b]') or holding a comma ('work[a, b]'),
    # not a bracket inside a label ('[35S]GTP-gamma S')
    out = re.sub(r"(?:(?<!\w)|(?=\[[^\[\]]*,))\[([^\[\]]*)\](?!\w)", lambda m: " ; " + m.group(1).replace(",", ";"), out)
    if "," in out and not re.search(r"[;|]", out):
        out = out.replace(",", ";")
    raw = re.split(r"[;|]", out)                  # split, then strip: linear on runs of whitespace
    parts = [(p.lstrip() if i else p) for i, p in enumerate(raw)]
    parts = [(p.rstrip() if i < len(raw) - 1 else p).strip(" .:\"'`") for i, p in enumerate(parts)]
    out = " ; ".join(p for p in parts if p and not (len(p) == 1 and p.isdigit()))
    return arg if texts(out) == texts(arg) else out


# the hop count of PATHS as models write it: '3', '3,', '3.', '`3`', '3 hops', '(3 hops)', '--hops 3',
# 'hops=3'; alone (an end is never read as one), or before prose ('3, or re-check ...'). No two
# parts of a pattern match the same characters, so a long run of punctuation costs linear time.
_HOPS_ALONE = re.compile(r"[\W_]*(?:hops?\s*[=:]?\s*)?([23])(?:\s*(?:-\s*)?hops?)?[\W_]*", re.I)
_HOPS_LEAD = re.compile(r"[\W_]*(?:hops?\s*[=:]?\s*)?([23])(?!\d)", re.I)
# a hop count glued to the last end ('A ; B --hops 3', as kgq's own hint writes it); a match starts
# only at the first space of a run
_HOPS_TAIL = re.compile(r"(?<!\s)\s+(?:-*hops?\s*[=:]?\s*([23])|\(?([23])\s*-?\s*hops?\)?)[\s.,;:`*]*$", re.I)


def _hops(part: str, lead: bool = False) -> str:
    m = (_HOPS_LEAD.match if lead else _HOPS_ALONE.fullmatch)(part)
    return m.group(1) if m else part


def _term_arg(act: str | None, arg: str) -> str:
    """A CLASS / DESCRIBE / PATHS argument reduced to the terms it names: a prefixed name or IRI
    followed by its label as SEARCH printed it ('nfdi:NFDI_0001013 "ROR identifier"') or with
    the label around it ('organization (obo:OBI_0000245)') is the prefixed name or IRI alone;
    a label alone stays as it is, without markdown or a closing period. PATHS without ';'
    between two such terms gets one, loses the brackets of the '[; 3]' notation ('A ; B ; 3]'
    -> 'A ; B ; 3'), and its hop count is the digit ('3.', '3 hops'). SEARCH: _search_texts.
    Any argument ends where a second action starts ('ROR | CLASS: nfdi:X')."""
    def term(part: str) -> str:
        m = _TERM.search(part)
        if m:
            return m.group(0).rstrip(".,;:)]")
        lab = part.rstrip(".,;:`*\"' \t\n").lstrip("`*\"' \t\n")   # str methods: linear on long text
        return lab or part.strip()                # 'CLASS: .' stays '.', not '' (any class)
    # one action per reply: 'SEARCH: ROR | CLASS: nfdi:X | PATHS: a ; b' is the SEARCH alone
    cut = re.search(r"[|;](?=\s*(?:SEARCH|CLASS|PATHS|DESCRIBE|RUN|FINAL)\b\s*:)", arg)
    arg = arg[:cut.start()].rstrip() if cut else arg
    if act in ("CLASS", "DESCRIBE"):
        return term(arg)
    if act == "PATHS":
        parts = [p.strip().strip("[]").strip() for p in re.sub(r"\[\s*;", ";", arg).split(";")]
        parts = [p for p in parts if p]
        tail = _HOPS_TAIL.search(parts[-1]) if 0 < len(parts) <= 2 else None
        if tail:
            parts = [p for p in parts[:-1] + [parts[-1][:tail.start()].strip(), tail.group(1) or tail.group(2)] if p]
        # two terms side by side, alone or before a hop count ('A B ; 3' is A to B in 3 hops)
        if len(parts) == 1 or (len(parts) == 2 and _hops(parts[1]) in ("2", "3")):
            toks = [t.rstrip(".,;:)]") for t in _TERM.findall(parts[0])]
            if len(toks) >= 2:
                return " ; ".join(toks[:2] + [_hops(p) for p in parts[1:]])
            if len(parts) == 1:
                return arg
        return " ; ".join([term(p) for p in parts[:2]] + [_hops(p, lead=True) for p in parts[2:3]] + parts[3:])
    if act == "SEARCH":
        return _search_texts(arg)
    return arg


_LEAD_COMMENTS = re.compile(r"(?:[^\S\n]*(?:\n[^\S\n]*)*#[^\n]*)+")
_TRAILING_VALUES = re.compile(r"\s*VALUES\s*(?:[?$]\w+|\((?:\s*[?$]\w+)*\s*\))\s*(?=\{)", re.I)


def _lead_cut(query: str) -> str:
    """Tolerant only: a query block that does not begin with the query ('RUN' or a list of
    actions above 'PREFIX ...') cut to the whole query inside it, when there is one: its span,
    and what continues it -- comments, solution modifiers, a trailing VALUES block, in any order
    -- but nothing after that (a second query, prose)."""
    if not query or _QUERY_START.match(query):
        return query
    span, m = _sparql_span(query, _SPARQL_LINE), _SPARQL_LINE.search(query)
    if not span or not m:
        return query
    tail = query[m.start(1):].strip()             # the block from its query start on
    keep = len(span)
    while True:
        c = _LEAD_COMMENTS.match(tail, keep)
        p = c.end() if c else keep
        mod = _SOLUTION_MOD.match(tail, p)
        if mod:
            keep = mod.end()
            continue
        v = _TRAILING_VALUES.match(tail, p)
        end = _group_end(tail, v.end()) if v else -1
        if end > 0:
            keep = end
            continue
        return tail[:keep]


# an exploration action after a leading label, in the coach's own style ('Next (step 4): PATHS
# A ; B', 'NEXT: `SEARCH x`', 'OBSERVATION: PATHS: A ; B', 'Step 2 action: `SEARCH: x`'); RUN and
# FINAL are left out: 'Next (step 5): RUN a draft query ...' restates the coach, it is no action.
# After OBSERVATION the action needs its colon: 'OBSERVATION: CLASS x "l": 22 instances' is an
# echoed observation.
_LABELLED = re.compile(r"^[ \t>*_`#-]*(?:(?:NEXT|Next|STEP|Step|REPAIR)\b[^:\n]{0,24}:"
                       r"[ \t*_`]*(SEARCH|CLASS|PATHS|DESCRIBE)\b[ \t*_`]*:?"
                       r"|(?:OBSERVATION|Observation)[ \t]*:[ \t*_`]*(SEARCH|CLASS|PATHS|DESCRIBE)[ \t*_`]*:)"
                       r"[ \t]*(.*)$", re.M)
_COACH: list[str] = []                    # the step coach's sentences, normalised (see _coach_texts)
_COACH_WITHOUT: dict[frozenset, list[str]] = {}   # the same, plus the coach's sentences without some actions


def _norm_text(s: str) -> str:
    """A line as the coach filter compares it: no markdown ('**Next (step 2):** `SEARCH` ...' is
    the coach's own line), spaces collapsed, lower case."""
    return re.sub(r"\s+", " ", re.sub(r"[*`\"]", "", s)).strip(" \t>_#-").lower()


_COACH_OBS = ["", "no labels contain", "PATHS needs two", "0 rows\nNOTE: x", "no connection within 2 hops",
              "no connection within 3 hops", "RUN needs the query", "ERROR", "0 rows", "3 rows\nWARNING x",
              "3 rows", "has no instances", "matching labels", "CLASS x: 3 instances", " 1 hop:"]


def _coach_sentences(drop: frozenset = frozenset()) -> set[str]:
    texts = set()
    for bits in range(16):
        ok = Counter({a: (bits >> i) & 1 for i, a in enumerate(("SEARCH", "CLASS", "PATHS", "RUN"))})
        for act in ("", "SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN"):
            texts.update(_norm_text(_next_step(ok, act, o, drop)) for o in _COACH_OBS)
    return texts


def _coach_texts(drop: frozenset = frozenset()) -> list[str]:
    """Every sentence _next_step can return, normalised: a model that echoes an observation also
    echoes its coach line, which must not be read as the model's action. Without some actions (an
    action ablation), the coach's sentences of that episode are added; the full agent's list is the
    same as it always was."""
    if not _COACH:
        _COACH.extend(sorted(_coach_sentences()))
    if not drop:
        return _COACH
    if drop not in _COACH_WITHOUT:
        _COACH_WITHOUT[drop] = sorted(set(_COACH) | _coach_sentences(drop))
    return _COACH_WITHOUT[drop]


def _labelled_action(text: str, drop: frozenset = frozenset()) -> tuple[str | None, str, str]:
    """Tolerant only, after everything else found nothing: the first labelled action (see
    _LABELLED) that is not the coach's own sentence, with or without markdown."""
    for m in _LABELLED.finditer(text):
        line = _norm_text(m.group(0))
        if any(line.startswith(c[:40]) for c in _coach_texts(drop)):
            continue                              # the coach line of an echoed observation
        arg = m.group(3).strip().rstrip(".,;:").strip("`*\"' ")     # 'NEXT: `CLASS organization`.'
        return ((m.group(1) or m.group(2)), arg, "") if arg else (None, "", "")
    return None, "", ""


def _after_echo(text: str, seen: re.Match, drop: frozenset = frozenset()) -> tuple[str | None, str, str]:
    """Tolerant only, for a reply with no action before its first OBSERVATION line: a model that
    opens by echoing an observation (mistral restates the last one, then writes its action) is
    read from the line after it, up to the next OBSERVATION line -- the colon protocol, a fenced
    query or a native tool call anywhere there, an action without its colon only after the
    echoed paragraph, so the header of an echoed class profile or path list is never one."""
    eol = text.find("\n", seen.end())
    rest = text[eol:] if eol >= 0 else ""
    if parse_action(rest)[0] is not None:
        return parse_action(rest, True, drop)
    nxt = re.search(r"^[^\S\n]*OBSERVATION\b", rest, re.M | re.I)
    seg = rest[:nxt.start()] if nxt else rest
    act, arg, query = _tool_call(seg)
    if act is None:
        para = re.search(r"\n[ \t]*\n", seg)
        act, arg, query = _bare_action(seg[para.end():]) if para else (None, "", "")
    return act, _term_arg(act, arg), query


def parse_action(reply: str, tolerant: bool = False,
                 drop: frozenset = frozenset()) -> tuple[str | None, str, str]:
    """(action, argument, query) of one model reply; action None if none was found. `tolerant`
    also reads a reply written as a native tool call (see _tool_call), as an action without its
    colon (see _bare_action), after a label in the coach's style (_labelled_action) or after an
    echoed observation (see _after_echo), takes an unfenced
    query under RUN: / FINAL: and cuts action lines off the top of a query block (_lead_cut), and
    normalises the argument of SEARCH, CLASS, DESCRIBE and PATHS (_term_arg). In a reply the
    strict parser reads it changes nothing but such an argument and such a query. `drop` (an
    action ablation) only adds the coach's sentences of that episode to the coach filter."""
    text = _THINK.sub("", reply)
    # a model inventing the observation (not ^\s*: linear on runs of blank lines; the parse of
    # the text before it is the same either way)
    seen = re.search(r"^[^\S\n]*OBSERVATION\b", text, re.M | re.I)
    if seen:
        text = text[:seen.start()]
    m = _ACTION.search(text) or _ACTION_ALT.search(text)
    if not m:
        qs = _queries(text)
        if qs:
            return "RUN", "", (_lead_cut(qs[-1]) if tolerant else qs[-1])
        if not tolerant:
            return None, "", ""
        act, arg, query = _tool_call(text)
        if act is None:
            act, arg, query = _bare_action(text)
        if act is None:                           # a label above any OBSERVATION line: the model's own
            act, arg, query = _labelled_action(text, drop)
        if act is None and seen:
            full = _THINK.sub("", reply)
            got = _after_echo(full, seen, drop)
            if got[0] is not None:
                return got
            # 'OBSERVATION: PATHS: a ; b', or a label after the echoed observation
            act, arg, query = _labelled_action(full[seen.start():], drop)
        return act, _term_arg(act, arg), query
    act, arg = m.group(1).upper().split()[0], m.group(2).strip()
    if not arg:
        inp = _INPUT.search(text, m.end())
        arg = inp.group(1).strip() if inp else ""
    if act in ("RUN", "FINAL"):
        after = _queries(text[m.end():])
        before = _queries(text[:m.start()]) if act == "FINAL" else []
        query = (after[0] if after else
                 before[-1] if before else
                 arg if _QUERY_START.match(arg) else "")      # an inline query, not prose
        if tolerant and not (after or before) and not _sparql_span(query, _SPARQL_LINE):
            # no whole query: an unfenced one under the action line, or an inline one that
            # goes on below it
            query = _sparql_span(text[m.start(2):], _SPARQL_ANY) or query
        return act, arg, (_lead_cut(query) if tolerant else query)
    arg = arg.strip("`*\"' ")
    return act, (_term_arg(act, arg) if tolerant else arg), ""


def _clip(text: str) -> str:
    text = text.strip() or "(no output)"
    return text if len(text) <= MAX_OBS_CHARS else text[:MAX_OBS_CHARS] + "\n[... output clipped]"


# ── action ablation: an episode without some of the actions (answer(drop=...)) ─
ACTIONS = ("SEARCH", "CLASS", "PATHS", "DESCRIBE", "RUN")           # FINAL cannot be removed
# The program's aids of method "skill", which answer(aids=...) switches one by one:
#   triples   PATHS and DESCRIBE observations written as triple patterns to copy (_bind_obs)
#   notes     NOTE lines under a RUN that returned nothing or failed: what in the query cannot match
#   protocol  the feedback on a reply the parser cannot read: the plain-line hint ('Write the action
#             as a plain line, ..., not as a function call') and 'FINAL needs its query'
#   coach     the next step of the method after every observation (_next_step), the sentence in the
#             system prompt that announces it, and the opening line that names the first step
#   checks    the final-answer checks: a FINAL or RUN before any term was grounded, a FINAL never
#             RUN (the program runs it and shows the rows), a FINAL that returned nothing; each
#             check's own message says what to do instead, so the checks carry step instructions too
# triples, notes and protocol are observations and diagnostics, which a free agent can get too
# (a1_obs: A1 with A2's observations); coach and checks follow the method's steps.
AIDS = ("triples", "notes", "protocol", "coach", "checks")
_EXPLORE = ("SEARCH", "CLASS", "PATHS", "DESCRIBE")                 # the actions that ground terms
_SYNTAX = {"SEARCH": "SEARCH: <text>", "CLASS": "CLASS: <class>", "PATHS": "PATHS: <A> ; <B>",
           "DESCRIBE": "DESCRIBE: <IRI>", "RUN": "RUN: with the ```sparql block under it"}


def drop_set(drop) -> frozenset:
    """The actions an episode runs without, checked: a subset of ACTIONS."""
    d = frozenset(str(a).strip().upper() for a in (drop or ()) if str(a).strip())
    bad = d - set(ACTIONS)
    if bad:
        raise ValueError(f"cannot remove {', '.join(sorted(bad))}: the removable actions are "
                         f"{', '.join(ACTIONS)} (FINAL always stays)")
    return d


def _one_of(names, drop, last: str = " or ", sep: str = ", ") -> str:
    """'SEARCH, CLASS or PATHS' without the removed actions; '' when none is left."""
    xs = [n for n in names if n not in drop]
    return "" if not xs else xs[0] if len(xs) == 1 else sep.join(xs[:-1]) + last + xs[-1]


def _system_without(system: str, drop: frozenset) -> str:
    """A formatted system prompt (SYSTEM_ALL or SYSTEM_SKILL) without the entries of the removed
    actions in its action list, followed by one line that says they are not available. Nothing else
    changes: the method keeps its wording, so a variant differs from the full agent in its actions."""
    if not drop:
        return system
    out, in_list, skip = [], False, False
    for line in system.split("\n"):
        if line == "Actions:":
            in_list = True
        elif in_list:
            head = re.match(r"  ([A-Z]+):", line)
            if head:                                   # an action's entry begins
                skip = head.group(1) in drop
            elif not line.startswith("   "):           # the first line after the list
                in_list = skip = False
                gone = [a for a in ACTIONS if a in drop]
                out.append(f"Not available in this task: {', '.join(gone)}. Skip what these instructions "
                           f"say about {'it' if len(gone) == 1 else 'them'}.")
            if skip:
                continue
        out.append(line)
    text = "\n".join(out)
    if "RUN" in drop:                                  # SYSTEM_SKILL's FINAL entry
        text = re.sub(r"the ```sparql block of a query you have RUN, then\s+one sentence",
                      "the ```sparql block of your query, then one sentence", text)
    return text


_KGQ_HINT = re.compile(r" \(((?:`(?:search|class|paths|describe)`(?:, )?)+)\)")
# kgq's schema overview ends with a line that names three commands (print_overview)
_KGQ_NEXT = {"SEARCH": "`search <words>` for the question's concepts and names",
             "CLASS": "`class <CLASS>` for how instances are described",
             "PATHS": "`paths <A> <B>` for how two things connect"}
_KGQ_NEXT_LINE = "NEXT: " + "; ".join(_KGQ_NEXT.values()) + "."


def _scrub_overview(text: str, drop: frozenset) -> str:
    """kgq's schema overview without the commands of removed actions: its NEXT line keeps the ones
    left (and goes when none is), and its PREFIXES header no longer says `run` declares them."""
    if not drop or not text:
        return text
    left = [v for a, v in _KGQ_NEXT.items() if a not in drop]
    text = text.replace(_KGQ_NEXT_LINE, ("NEXT: " + "; ".join(left) + ".") if left else "")
    if "RUN" in drop:
        text = text.replace("PREFIXES (auto-declared by `run`; declare them yourself in a final query):",
                            "PREFIXES (declare them yourself in a final query):")
    return text.rstrip("\n") if not left else text


def _scrub(text: str, drop: frozenset) -> str:
    """kgq's warnings and hints and the NOTE lines without the removed actions they suggest."""
    if not drop or not text:
        return text

    def hint(m: re.Match) -> str:
        keep = [c for c in re.findall(r"`(\w+)`", m.group(1)) if c.upper() not in drop]
        return " (" + ", ".join(f"`{c}`" for c in keep) + ")" if keep else ""
    text = _KGQ_HINT.sub(hint, text)                   # 'a class or property ... (`search`, `class`)'
    if "SEARCH" in drop:
        text = text.replace(" (`search` the name)", "")
        text = re.sub(r"; try `search [^`\n]*`", "", text)                # a class label CLASS/PATHS missed
        text = text.replace(" Use `search` to find the class the data actually uses.",
                            " The schema overview lists the classes the data uses.")
        # a label CLASS or PATHS resolved: the other classes whose label matches are a search of its own
        text = re.sub(r"^(resolved .*?\(\d+ instances\)); also: .*$", r"\1", text, flags=re.M)
    sc, cp = _one_of(("SEARCH", "CLASS"), drop), _one_of(("CLASS", "PATHS"), drop)
    text = text.replace("(SEARCH or CLASS shows the classes the data uses)",
                        f"({sc} shows the classes the data uses)" if sc
                        else "(the schema overview lists the classes the data uses)")
    return text.replace("use a property CLASS or PATHS shows",
                        f"use a property {cp} shows" if cp else "use a property the evidence shows")


def _query_iris(query: str, well_known: dict, empty_local: bool = False) -> set[str]:
    """The IRIs a query names, in full, without the RDF, RDFS, OWL and XSD vocabulary. With
    `empty_local` (provenance only), also a term written as a declared prefix with nothing after its
    colon ('denoted_by:', the style of the published example queries); kg_unknown_iris leaves it out."""
    declared = dict(re.findall(r"(?i)PREFIX\s+([A-Za-z][\w-]*)?:\s*<([^>]*)>", query))
    prefixes = {**well_known, **declared}
    body = re.sub(r"(?i)PREFIX\s+[A-Za-z]?[\w-]*:\s*<[^>]*>", "", query)
    body = re.sub(r"\"[^\"\n]*\"|'[^'\n]*'", '""', body)
    body = re.sub(r"#[^\n]*", "", body)
    iris = set(re.findall(r"<([^<>\s]+)>", body))
    bare = re.sub(r"<[^<>\s]*>", "<>", body)
    for p, local in re.findall(r"(?<![\w:#?<\"'-])([A-Za-z][\w-]*)?:([A-Za-z0-9_][\w.-]*)", bare):
        if (p or "") in prefixes:
            iris.add(prefixes[p or ""] + local.rstrip("."))
    if empty_local:
        for p in re.findall(r"(?<![\w:#?<\"'-])([A-Za-z][\w-]*):(?![\w.-])", bare):
            if p in declared:
                iris.add(declared[p])
    return {i for i in iris if i.startswith("http") and not i.startswith(
        ("http://www.w3.org/2001/XMLSchema#", "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
         "http://www.w3.org/2000/01/rdf-schema#", "http://www.w3.org/2002/07/owl#"))}


def _shows(text: str, iri: str, short: str) -> bool:
    """Whether a text shows an IRI, in full or by the prefixed name kgq writes for it (a whole
    term: NFDI_0000123 is not shown by NFDI_00001234)."""
    if re.search(re.escape(iri) + r"(?![\w-]|\.\w)", text):
        return True
    return bool(short) and not short.startswith("<") and re.search(
        r"(?<![\w:/#.-])" + re.escape(short) + r"(?![\w-]|\.\w)", text) is not None


def provenance(query: str, overview: str, context: str, steps: list[tuple[str, str, str]], kg,
               well_known: dict) -> dict:
    """Where the model saw each IRI of its final query first. The task shows the schema overview and
    the retrieved context together, so an IRI either of them shows counts as "overview", "context",
    or "both"; otherwise the first observation that showed it counts under the action that produced
    it (`steps`: action, observation, request, in order); "unseen" are IRIs nothing showed (from the
    model's memory, or invented). An observation never shows an IRI its own request named: a RUN's
    NOTE lines or errors quote its query, and CLASS or DESCRIBE repeat the term they were given."""
    out = {"iris": 0, "unseen": 0}
    for iri in sorted(_query_iris(query or "", well_known, empty_local=True)):
        out["iris"] += 1
        short = kg.short(iri) if kg is not None else ""
        ov, ctx = _shows(overview, iri, short), _shows(context, iri, short)
        first = ("both" if ov and ctx else "overview" if ov else "context" if ctx else
                 next((src for src, text, request in steps
                       if _shows(text, iri, short) and not _shows(request, iri, short)), "unseen"))
        out[first] = out.get(first, 0) + 1
    return out


# ── helpers of method="skill" and method="guided" ─────────────────────────────
_CLASS_OK = re.compile(r"^CLASS \S.*: \d+ instances", re.M)
_SECTION = re.compile(r"^\s+(CLASSES|PROPERTIES|ENTITIES)\b")
_HIT = re.compile(r'^\s+(?:(\d+)\s+)?(\S+) "([^"\n]*)"')
# DONE as the first or last word of a line in upper case (unless "not" precedes it), or "done"
# alone on a line in any case -- not inside a sentence such as "I can't reply DONE: ..."
_DONE = re.compile(r"(?<![Nn][Oo][Tt] )(?:^\W*DONE\b|\bDONE\W*$)|^\W*(?i:done)\W*$", re.M)
_STOP = set("""what which who whom whose where when many much list with from that this these
those there their does have were into each some give show find tell about name names""".split())
_NOTHING = {"", "na", "n/a", "none", "null", "no", "nothing", "nil", "-", "--", "(none)", "empty"}


def _norm_query(q: str) -> str:
    """A query without PREFIX lines and whitespace differences."""
    q = re.sub(r"(?i)PREFIX\s+[\w-]*:\s*<[^>]*>", " ", q or "")
    return re.sub(r"\s+", " ", q).strip()


def _query_key(q: str, prefixes: dict) -> tuple:
    """What tells two queries apart (was this one RUN? is a reply a revision?): the text without
    whitespace differences and without the PREFIX lines the program declares anyway, plus every
    PREFIX that declares another namespace -- fixing a namespace is a real revision."""
    decl = re.findall(r"(?i)PREFIX\s+([\w-]*):\s*<([^>]*)>", q or "")
    return _norm_query(q), frozenset((p, i) for p, i in decl if prefixes.get(p) != i)


def _run_rows(obs: str) -> int:
    """Rows a RUN observation reports; an ASK counts as one row, an error as -1."""
    m = _ROWS.search(obs)
    if m:
        return int(m.group(1))
    return 1 if re.search(r"^ASK -> ", obs, re.M) else -1


def _succeeded(action: str, obs: str) -> bool:
    """Whether a tool call produced a result, not an error or a miss (for the step coach)."""
    if action == "SEARCH":
        return "matching labels" in obs
    if action == "CLASS":
        return bool(_CLASS_OK.search(obs))
    if action == "PATHS":                     # a found connection, not just the header
        return bool(re.search(r"^ \d hops?:", obs, re.M))
    if action == "DESCRIBE":                  # at least one triple under the header
        return obs.lstrip().startswith("ENTITY ") and len([ln for ln in obs.splitlines() if ln.strip()]) > 1
    return action == "RUN" and _run_rows(obs) >= 0


def _next_step(ok: Counter, action: str, obs: str, drop: frozenset = frozenset()) -> str:
    """method="skill": the step of SKILL.md's workflow that comes next, given what succeeded
    (_next_step_without when actions were removed)."""
    if drop:
        return _next_step_without(ok, action, obs, drop)
    if action == "SEARCH" and not _succeeded("SEARCH", obs) and "no labels contain" in obs:
        return ("Next (step 2): no label contains these texts. SEARCH one name or one concept per "
                "text, in fewer words or a synonym, separated by ';'.")
    if action == "PATHS" and obs.startswith("PATHS needs two"):
        return "Next (step 4): write PATHS: <A> ; <B> with ';' between the two ends."
    if action == "RUN" and _run_rows(obs) <= 0 and "\nNOTE: " in obs:
        return ("Next (step 5): the NOTE lines say what in the query cannot match. Fix that and RUN "
                "it again, or re-check the terms with SEARCH, CLASS or PATHS.")
    if action == "PATHS" and "no connection within 2 hops" in obs:
        return ("Next (step 4): no path within 2 hops; try PATHS: <A> ; <B> ; 3, or re-check the two "
                "classes with SEARCH / CLASS.")
    if action == "PATHS" and "no connection within" in obs:
        return ("Next (step 4): no path within 3 hops either; re-check the two classes with SEARCH / "
                "CLASS, or DESCRIBE one instance.")
    if action == "RUN" and obs.startswith("RUN needs the query"):
        return "Next (step 5): put the query in a ```sparql block under the RUN: line."
    if action == "RUN":
        rows = _run_rows(obs)
        if rows < 0:
            return ("Next (step 5): the query failed. Fix it (braces, dots, prefixes, or a term "
                    "SEARCH / CLASS showed) and RUN it again.")
        if rows == 0:
            return ("Next (step 5): EMPTY - a term, an edge direction or a label filter is wrong; one "
                    "empty result is not an answer. Re-check with SEARCH, CLASS or PATHS, then RUN again.")
        if "WARNING" in obs:
            return ("Next (step 5): fix what the WARNING lines report and RUN again, or FINAL if they "
                    "do not apply to this question.")
        return ("Next (steps 5 and 7): compare the row count with the instance counts CLASS reported. "
                "If the rows answer the question, FINAL with this query; otherwise correct it and RUN it.")
    if action == "CLASS" and not _succeeded("CLASS", obs):
        if not ok["SEARCH"]:
            return ("Next (step 2): SEARCH the question's concepts and names first, then CLASS a class "
                    "SEARCH listed with instances, by its prefixed name.")
        if "has no instances" in obs:
            return ("Next (step 3): the data has no instances of that term, so it is not the class to "
                    "profile: DESCRIBE it if it is an entity, use it in a query if it is a property, or "
                    "CLASS a class SEARCH listed with instances.")
        return ("Next (step 3): that class did not resolve. CLASS a class SEARCH listed with instances, "
                "by its prefixed name.")
    if not ok["SEARCH"]:
        return "Next (step 2): SEARCH the question's concepts and names, and their synonyms."
    if not ok["CLASS"]:
        return ("Next (step 3): CLASS the anchor class (the things the question asks for), by the "
                "prefixed name SEARCH showed.")
    if not ok["RUN"]:
        if not ok["PATHS"]:
            return ("Next (step 4 or 5): PATHS if the question connects two classes or a class and an "
                    "entity; otherwise RUN a draft query built from the CLASS profile.")
        return "Next (step 5): RUN a draft query built from the CLASS profile and the paths."
    return "Next (step 5 or 7): RUN the corrected query, or FINAL with the query whose result answers the question."


def _next_step_without(ok: Counter, action: str, obs: str, drop: frozenset) -> str:
    """_next_step for an episode without the actions in `drop`: the same steps in the same order, a
    step whose action was removed counts as passed, and every sentence names only the actions that
    are left (without RUN, the step after exploring is FINAL)."""
    have = lambda a: a not in drop                                      # noqa: E731
    ok = Counter(ok)
    for a in drop:
        ok[a] = max(ok[a], 1)
    recheck = _one_of(("SEARCH", "CLASS", "PATHS"), drop)               # 'SEARCH, CLASS or PATHS'
    pair = _one_of(("SEARCH", "CLASS"), drop, last=" / ")               # 'SEARCH / CLASS'
    then = "RUN a draft query" if have("RUN") else "FINAL with your query"
    if action == "SEARCH" and not _succeeded("SEARCH", obs) and "no labels contain" in obs:
        return ("Next (step 2): no label contains these texts. SEARCH one name or one concept per "
                "text, in fewer words or a synonym, separated by ';'.")
    if action == "PATHS" and obs.startswith("PATHS needs two"):
        return "Next (step 4): write PATHS: <A> ; <B> with ';' between the two ends."
    if action == "RUN" and _run_rows(obs) <= 0 and "\nNOTE: " in obs:
        return ("Next (step 5): the NOTE lines say what in the query cannot match. Fix that and RUN "
                "it again" + (f", or re-check the terms with {recheck}." if recheck else "."))
    if action == "PATHS" and "no connection within 2 hops" in obs:
        return ("Next (step 4): no path within 2 hops; try PATHS: <A> ; <B> ; 3"
                + (f", or re-check the two classes with {pair}." if pair else "."))
    if action == "PATHS" and "no connection within" in obs:
        alts = ([f"re-check the two classes with {pair}"] if pair else []) + \
               (["DESCRIBE one instance"] if have("DESCRIBE") else [])
        return ("Next (step 4): no path within 3 hops either; "
                + (", or ".join(alts) if alts else then + " from what you have") + ".")
    if action == "RUN" and obs.startswith("RUN needs the query"):
        return "Next (step 5): put the query in a ```sparql block under the RUN: line."
    if action == "RUN":
        rows = _run_rows(obs)
        if rows < 0:
            return ("Next (step 5): the query failed. Fix it (braces, dots, prefixes"
                    + (f", or a term {pair} showed" if pair else "") + ") and RUN it again.")
        if rows == 0:
            return ("Next (step 5): EMPTY - a term, an edge direction or a label filter is wrong; one "
                    "empty result is not an answer. "
                    + (f"Re-check with {recheck}, then RUN again." if recheck else "Correct the query and RUN it again."))
        if "WARNING" in obs:
            return ("Next (step 5): fix what the WARNING lines report and RUN again, or FINAL if they "
                    "do not apply to this question.")
        counts = ("the instance counts CLASS reported" if have("CLASS") else
                  "the instance counts SEARCH reported" if have("SEARCH") else
                  "the class counts in the schema overview")
        return (f"Next (steps 5 and 7): compare the row count with {counts}. If the rows answer the "
                "question, FINAL with this query; otherwise correct it and RUN it.")
    listed = "a class SEARCH listed with instances" if have("SEARCH") else "a class the schema overview lists"
    if action == "CLASS" and not _succeeded("CLASS", obs):
        if not ok["SEARCH"]:
            return ("Next (step 2): SEARCH the question's concepts and names first, then CLASS a class "
                    "SEARCH listed with instances, by its prefixed name.")
        if "has no instances" in obs:
            return ("Next (step 3): the data has no instances of that term, so it is not the class to "
                    "profile: " + ("DESCRIBE it if it is an entity, " if have("DESCRIBE") else "")
                    + f"use it in a query if it is a property, or CLASS {listed}.")
        return f"Next (step 3): that class did not resolve. CLASS {listed}, by its prefixed name."
    if not ok["SEARCH"]:
        return "Next (step 2): SEARCH the question's concepts and names, and their synonyms."
    if not ok["CLASS"]:
        by = "by the prefixed name SEARCH showed" if have("SEARCH") else "by its prefixed name in the schema overview"
        return f"Next (step 3): CLASS the anchor class (the things the question asks for), {by}."
    basis = ("the CLASS profile" if have("CLASS") else "the schema overview and the retrieved context") + \
            (" and the paths" if have("PATHS") and ok["PATHS"] else "")
    if have("RUN"):
        if not ok["RUN"]:
            if not ok["PATHS"]:
                return ("Next (step 4 or 5): PATHS if the question connects two classes or a class and an "
                        f"entity; otherwise RUN a draft query built from {basis}.")
            return f"Next (step 5): RUN a draft query built from {basis}."
        return "Next (step 5 or 7): RUN the corrected query, or FINAL with the query whose result answers the question."
    if not ok["PATHS"]:
        return ("Next (step 4 or 7): PATHS if the question connects two classes or a class and an entity; "
                f"otherwise FINAL with the query built from {basis}.")
    return f"Next (step 7): FINAL with the query built from {basis}."


def _json_obj(text: str) -> dict | None:
    """The first JSON object in a reply; fences, reasoning and prose around it are skipped."""
    text = _THINK.sub("", text or "")
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _strings(v) -> list[str]:
    """Every string in a JSON value (models nest synonyms in lists or objects)."""
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        v = list(v.values())
    if isinstance(v, list):
        return [s for x in v for s in _strings(x)]
    return []


def _add_term(out: list[str], text: str) -> None:
    t = re.sub(r"\s+", " ", text).strip(" \"'`.,;:?!()[]")
    if 3 <= len(t) <= 80 and t.lower() not in {x.lower() for x in out}:
        out.append(t)


def _singular(word: str) -> str:
    low = word.lower()
    if len(low) > 4 and low.endswith("ies"):
        return word[:-3] + "y"
    if len(low) > 4 and low.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    if len(low) > 3 and low.endswith("s") and not low.endswith(("ss", "us", "is", "ics")):
        return word[:-1]
    return word


def _concept_forms(text: str) -> list[str]:
    """Search forms of a concept: class labels are singular, may spell 'large-scale' either way
    and use US spelling ('organization'), and SEARCH matches label substrings, so 'large-scale
    facilities' or 'organisation' would find nothing."""
    words = text.split()
    if not words:
        return []
    base = " ".join(words[:-1] + [_singular(words[-1])])
    forms = [base, re.sub(r"(?<=[A-Za-z]{3})-(?=[A-Za-z]{3})", " ", base)]
    forms += [re.sub(r"(?i)(?<=[a-z]{3})isation", lambda m: "IZATION" if m.group(0).isupper() else "ization", f)
              for f in forms]
    return list(dict.fromkeys(forms))


def _plan_terms(plan) -> list[str]:
    """Texts to SEARCH from the plan step: names as written, then concepts and synonyms (each
    split at commas and 'concept: synonyms' colons, in singular form), then any other key."""
    out: list[str] = []
    if isinstance(plan, dict):
        for t in _strings(plan.get("names")):
            _add_term(out, t)
        rest = [k for k in plan if k not in ("names", "concepts", "synonyms")]
        for key in ("concepts", "synonyms", *rest):
            for t in _strings(plan.get(key)):
                for part in re.split(r"[,;/:]", t):
                    for form in _concept_forms(part.strip()):
                        _add_term(out, form)
    return out


def _question_terms(question: str) -> list[str]:
    """Fallback when the plan step gave nothing usable: quoted names, acronyms (ROR, KIT), then
    content words in singular form."""
    out: list[str] = []
    for t in re.findall(r"[\"“']([^\"”']{3,80})[\"”']", question):
        _add_term(out, t)
    for t in re.findall(r"\b[A-Z][A-Z0-9]{1,5}\b", question):
        if len(t) >= 3:
            _add_term(out, t)
    for w in re.findall(r"[A-Za-z][\w-]{3,}", question):
        if w.lower() not in _STOP:
            for form in _concept_forms(w):
                _add_term(out, form)
    return out


def _words_pattern(text: str) -> str:
    """A regex for text's words, with any run of spaces or hyphens between them."""
    return r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", text.strip()) if w)


def _names_graph(text: str, question: str) -> bool:
    """Whether a plan text names the graph the question is asked of, not a thing in it: 'MatWerk'
    in '... in the MatWerk knowledge graph' or '... in the MatWerk KG', or such a phrase itself
    ('MatWerk KG', 'knowledge graph' in '... in the knowledge graph')."""
    low = " ".join(text.lower().split())
    if not low:
        return False
    if re.search(r"(?i)\b%s[\s-]+(?:knowledge\s+graph|kg)\b" % _words_pattern(low), question):
        return True
    return bool(re.fullmatch(r"(?:the )?(?:[\w-]+[ -])?(?:knowledge graph|kg)", low)
                and re.search(r"(?i)\bthe\s+%s\b" % _words_pattern(re.sub(r"^the ", "", low)), question))


def _concept_name(name: str, question: str, labels: set, pool: set) -> bool:
    """Whether a plan 'name' is a concept word, not a named entity. A name the question quotes is a
    name. Otherwise it is a concept when it (or its singular) is an instantiated class's label or
    begins one ('Person', 'Infrastructure Use Cases'); when one word is, or begins, one of the
    plan's concepts or synonyms ('ORCID' for 'ORCID identifier'); when it is the acronym of one of
    those ('DOI'); or when the question writes it only in lower case, as a common noun
    ('researchers'). labels, pool: those texts in lower case."""
    low = " ".join(name.lower().split())
    one = _singular(low)
    if not low:
        return False
    quoted = [" ".join(q.lower().split()) for q in re.findall(r"[\"“'‘]([^\"”'’\n]{3,200})[\"”'’]", question)]
    if any(low in q for q in quoted):
        return False

    def begins(fs) -> bool:
        return low in fs or one in fs or any(f.startswith((low + " ", one + " ")) for f in fs)
    if begins(labels) or (" " not in low and begins(pool)):
        return True
    if re.fullmatch(r"[A-Za-z]{3,6}", name) and any(
            " " in f and "".join(w[0] for w in re.findall(r"[a-z0-9]+", f)) == low for f in labels | pool):
        return True
    occ = re.findall(r"(?i)\b%s" % _words_pattern(one), question)
    return bool(occ) and all(o == o.lower() for o in occ)


def _search_hits(obs: str) -> list[tuple[str, int, str, str, bool]]:
    """(section, count, term, label, obsolete) for each result line of SEARCH output."""
    hits, section = [], None
    for line in obs.splitlines():
        if line.startswith('"'):              # the header of the next search text
            section = None
            continue
        m = _SECTION.match(line)
        if m:
            section = m.group(1)
            continue
        m = _HIT.match(line)
        if m and section:
            hits.append((section, int(m.group(1) or 0), m.group(2), m.group(3), "!obsolete" in line))
    return hits


def _named_entity(obs: str, names: list[str]) -> str | None:
    """The entity SEARCH listed first for one of the question's names, in the order of the names
    (kgq lists an exact label match first, then the entity with the most incoming links)."""
    first: dict[str, str] = {}
    text, section = None, None
    for line in obs.splitlines():
        head = re.match(r'"(.*?)": ', line)
        if head:                              # the header of the next search text
            text, section = head.group(1).lower(), None
            continue
        m = _SECTION.match(line)
        if m:
            section = m.group(1)
            continue
        m = _HIT.match(line)
        if m and section == "ENTITIES" and text is not None:
            first.setdefault(text, m.group(2))
    return next((first[n.lower()] for n in names if n.lower() in first), None)


# the header of a PATHS observation: each end with its kind
_PATHS_HEAD = re.compile(r'PATHS from (\S+)(?: ".*?")? \((class|entity)\) to (\S+)(?: ".*?")? '
                         r'\((class|entity)\)')


def _paths_bound(obs: str) -> str:
    """A PATHS observation with an entity end written in place of its variable (?a or ?b), so
    that each path line is a triple pattern to copy; the comments after '#' stay as they are."""
    m = _PATHS_HEAD.match(obs)
    if not m:
        return obs
    ends = [(var, term) for var, term, kind in (("a", m.group(1), m.group(2)), ("b", m.group(3), m.group(4)))
            if kind == "entity"]
    if not ends:
        return obs

    def bind(line: re.Match) -> str:
        pattern = line.group(2)
        for var, term in ends:
            pattern = re.sub(r"\?%s\b" % var, lambda _: term, pattern)
        return line.group(1) + pattern
    return re.sub(r"(?m)^(  \[\d+\] )(.*?)(?=   # |$)", bind, obs)


_NODE = r"(<[^<>\s]+>|[A-Za-z][\w-]*:[\w.-]+)"            # an IRI or a prefixed name
_DESC_OUT = re.compile(r'^  (\S+)( "[^"\n]*")? -> %s( ".*")?$' % _NODE)
_DESC_IN = re.compile(r'^  %s( ".*?")? -> (\S+)( "[^"\n]*")? -> this$' % _NODE)


def _describe_bound(obs: str) -> str:
    """A DESCRIBE observation with every link to or from another node written as a triple pattern
    to copy ('msekg:A obo:RO_0002350 msekg:B .   # member of -> FIZ Karlsruhe'), the labels after
    '#' (small models paste a shown label into a triple); literal values stay as they are."""
    lines = obs.splitlines()
    head = re.match(r"ENTITY (\S+)", lines[0]) if lines else None
    if not head:
        return obs
    s, out, incoming = head.group(1), lines[:1], False
    for line in lines[1:]:
        incoming = incoming or line.startswith("INCOMING")
        m = (_DESC_IN if incoming else _DESC_OUT).match(line)
        pred = (m.group(3) if incoming else m.group(1)) if m else ""
        if not m or "@" in pred:                  # literal value, header, or a tagged pseudo-IRI
            out.append(line)
            continue
        labels = [(m.group(i) or "").strip().strip('"') for i in (2, 4)]   # (pred, obj) or (subj, pred)
        note = " -> ".join(x for x in labels if x)
        if incoming:
            triple = f"{m.group(1)} {pred} {s} ."
        else:
            triple = f"{s} {'a' if pred == 'rdf:type' else pred} {m.group(3)} ."
            note = labels[1] if pred == "rdf:type" else note
        out.append(f"  {triple}" + (f"   # {note}" if note else ""))
    return "\n".join(out)


def _bind_obs(action: str, obs: str) -> str:
    """PATHS and DESCRIBE observations as triple patterns to copy (method skill and guided)."""
    return _paths_bound(obs) if action == "PATHS" else _describe_bound(obs) if action == "DESCRIBE" else obs


def _mask(q: str) -> str:
    """q with IRIs, string literals and comments blanked out, at the same positions."""
    keep = lambda m: m.group(0)[0] + "x" * (len(m.group(0)) - 2) + m.group(0)[-1]   # noqa: E731
    q = re.sub(r"<[^<>\s]*>|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'", keep, q)
    return re.sub(r"#[^\n]*", lambda m: " " * len(m.group(0)), q)


def _filter_spans(masked: str) -> list[tuple[int, int]]:
    """(start, end) of every FILTER(...) clause of a masked query, parentheses balanced."""
    spans = []
    for m in re.finditer(r"(?i)\bFILTER\s*\(", masked):
        depth = 0
        for j in range(m.end() - 1, len(masked)):
            depth += {"(": 1, ")": -1}.get(masked[j], 0)
            if depth == 0:
                spans.append((m.start(), j + 1))
                break
    return spans


_RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
_OWL, _RDFS = "http://www.w3.org/2002/07/owl#", "http://www.w3.org/2000/01/rdf-schema#"
_PROPERTY_TYPES = ", ".join(f"<{t}>" for t in ("http://www.w3.org/1999/02/22-rdf-syntax-ns#Property",
                                                _OWL + "ObjectProperty", _OWL + "DatatypeProperty",
                                                _OWL + "AnnotationProperty"))


def _operands(masked_clause: str) -> list[tuple[int, int]]:
    """(start, end) of the && / || operands inside a masked FILTER( ... ) clause, at any depth,
    so a test reads only its own operand ('FILTER((STRSTARTS(STR(?x), ..) && CONTAINS(?n, "a b")))')."""
    open_ = masked_clause.find("(")
    out, start, j = [], open_ + 1, open_ + 1
    while j < len(masked_clause) - 1:
        if masked_clause[j:j + 2] in ("&&", "||"):
            out.append((start, j))
            start = j = j + 2
            continue
        j += 1
    out.append((start, len(masked_clause) - 1))
    return out


def _bgp_triples(full: str) -> list | None:
    """The triple patterns of a query (rdflib's SPARQL algebra); None if rdflib cannot read it."""
    try:
        from rdflib.plugins.sparql import prepareQuery
        from rdflib.plugins.sparql.parserutils import CompValue
        algebra = prepareQuery(full).algebra
    except Exception:                         # noqa: BLE001 -- a dialect rdflib does not parse
        return None
    out: list = []

    def walk(node) -> None:
        if isinstance(node, CompValue):
            if node.name == "BGP":
                out.extend(node.triples)
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)
    walk(algebra)
    return out


# ── what a hand-written RUN explores (the action ablation: a removed action rebuilt by a query) ─
PROBE_KINDS = ("search", "class", "paths", "describe", "schema")
_PROBE_BASE = {"rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "rdfs": _RDFS, "owl": _OWL,
               "xsd": "http://www.w3.org/2001/XMLSchema#", "skos": "http://www.w3.org/2004/02/skos/core#",
               "obo": "http://purl.obolibrary.org/obo/", "schema": "http://schema.org/",
               "dcterms": "http://purl.org/dc/terms/", "dc": "http://purl.org/dc/elements/1.1/",
               "foaf": "http://xmlns.com/foaf/0.1/"}
_LABEL_IRIS = {_RDFS + "label", "http://www.w3.org/2004/02/skos/core#prefLabel",
               "http://www.w3.org/2004/02/skos/core#altLabel", "http://schema.org/name",
               "http://xmlns.com/foaf/0.1/name", "http://purl.org/dc/terms/title",
               "http://purl.org/dc/elements/1.1/title", "http://purl.obolibrary.org/obo/IAO_0000590"}
_SCHEMA_IRIS = {_RDFS + "subClassOf", _RDFS + "subPropertyOf", _RDFS + "domain", _RDFS + "range",
                _RDFS + "Class", _OWL + "Class", _OWL + "equivalentClass", _OWL + "ObjectProperty",
                _OWL + "DatatypeProperty", _OWL + "AnnotationProperty",
                "http://www.w3.org/1999/02/22-rdf-syntax-ns#Property"}
_TEXT_TEST = re.compile(r"(?i)\b(?:CONTAINS|REGEX|STRSTARTS|STRENDS)\s*\(|=\s*[\"']")


def run_probe_kinds(query: str, prefixes: dict | None = None) -> list[str]:
    """What a model-written RUN query explores instead of answering: the action ablation records
    when a model rebuilds a removed action with a query of its own. Kinds, sorted:
      search    a text test on labels or literals, with at most two triple patterns, all on one
                subject: finds an entity or a class by its name (SEARCH)
      class     a variable predicate next to an instance of a named class: what describes the
                class's instances (CLASS)
      paths     a variable predicate between two anchored nodes (typed variables or IRIs), or a chain
                of variable predicates joining two of them (PATHS)
      describe  a variable predicate next to a fixed IRI, its other end untyped (DESCRIBE)
      schema    types listed by a variable (?x a ?t), the ontology's own terms (subClassOf, domain,
                owl:Class, ...), or a variable predicate between untyped nodes
    [] for a query that explores none of this (an answer draft); ["unread"] for one rdflib cannot
    read (the endpoint may still have run it). Prefixes the query uses without declaring them get
    `prefixes` or a placeholder namespace: only the kind of each term matters here."""
    if not query or not query.strip():
        return []
    masked = _mask(query)
    declared = set(re.findall(r"(?i)PREFIX\s+([A-Za-z][\w-]*)\s*:", query))
    used = set(re.findall(r"(?<![\w:#?$<\"'/.-])([A-Za-z][\w-]*):(?=[A-Za-z0-9_])", masked)) - declared
    known = {**_PROBE_BASE, **(prefixes or {})}
    prologue = "".join(f"PREFIX {p}: <{known.get(p, f'urn:x-undeclared:{p}#')}>\n" for p in sorted(used))
    triples = _bgp_triples(prologue + query)
    if triples is None:
        return ["unread"]
    if not triples:
        return []
    from rdflib import URIRef, Variable
    rdf_type = URIRef(_RDF_TYPE)
    is_var = lambda t: isinstance(t, Variable)                  # noqa: E731
    is_iri = lambda t: isinstance(t, URIRef)                    # noqa: E731
    tests = [query[a:b] for a, b in _filter_spans(masked) if _TEXT_TEST.search(query[a:b])]
    subjects = {s for s, _, _ in triples}

    def labelish(p) -> bool:
        return is_var(p) or p == rdf_type or (is_iri(p) and (
            str(p) in _LABEL_IRIS or re.search(r"(?i)(label|name|title)$", str(p)) is not None))
    if (tests and len(triples) <= 2 and len(subjects) == 1 and is_var(next(iter(subjects)))
            and all(labelish(p) for _, p, _ in triples)):
        return ["search"]
    kinds = set()
    typed = {s for s, p, o in triples if p == rdf_type and is_var(s) and is_iri(o) and str(o) not in _SCHEMA_IRIS}
    for s, p, o in triples:
        if (is_iri(p) and str(p) in _SCHEMA_IRIS) or (is_iri(o) and str(o) in _SCHEMA_IRIS):
            kinds.add("schema")
        if p == rdf_type and is_var(o):
            kinds.add("schema")
    edges = [(s, o) for s, p, o in triples if is_var(p)]
    # chains of variable predicates joining two anchored nodes (typed variables or IRIs) through
    # untyped variables are path searches; their edges are not read one by one
    parent: dict = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for s, o in edges:
        parent[find(s)] = find(o)
    comp_edges, comp_anchors = Counter(), defaultdict(set)
    for s, o in edges:
        comp_edges[find(s)] += 1
        for t in (s, o):
            if is_iri(t) or t in typed:
                comp_anchors[find(s)].add(t)
    chains = {c for c, n in comp_edges.items() if n >= 2 and len(comp_anchors[c]) >= 2}
    if chains:
        kinds.add("paths")
    for s, o in edges:
        if find(s) in chains:
            continue
        if is_iri(s) or is_iri(o):
            other = o if is_iri(s) else s
            kinds.add("paths" if other in typed or is_iri(other) else "describe")
        elif s in typed and o in typed:
            kinds.add("paths")
        elif s in typed or o in typed:
            kinds.add("class")
        else:
            kinds.add("schema")
    return sorted(kinds)


def _overview_block(overview: str, head: str) -> str:
    """One block of the schema overview: the line starting with `head` and its indented lines."""
    lines = overview.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(head):
            block = [line]
            for nxt in lines[i + 1:]:
                if not nxt.startswith(" "):
                    break
                block.append(nxt)
            return "\n".join(block)
    return ""


def _first_query(text: str) -> str:
    """The query in a reply: its last ```sparql block, else unfenced SPARQL from a line where a
    real query starts (not prose such as "Select this query") to the last closing brace and
    any solution modifiers after it."""
    text = _THINK.sub("", text or "")
    qs = _queries(text)
    return qs[-1] if qs else _sparql_span(text, _SPARQL_LINE)


def _reply_queries(text: str) -> list[str]:
    """Every query in a reply, in order: its ```sparql blocks, else the unfenced one."""
    text = _THINK.sub("", text or "")
    qs = _queries(text)
    if qs:
        return qs
    q = _sparql_span(text, _SPARQL_LINE)
    return [q] if q else []


def _prefix_lines(prefixes: dict, text: str) -> str:
    """PREFIX declarations for the prefixed names that occur in `text`."""
    used = sorted(p for p in prefixes
                  if p and re.search(r"(?<![\w:/#?])" + re.escape(p) + r":[A-Za-z0-9_]", text))
    return "\n".join(f"PREFIX {p}: <{prefixes[p]}>" for p in used)


def _run_summary(obs: str) -> str:
    """First line and warnings of a RUN observation (earlier attempts, compactly)."""
    lines = [ln for ln in obs.splitlines() if ln.strip() and not ln.startswith("(auto-declared")]
    keep = lines[:1] + [ln[:160] for ln in lines[1:] if ln.startswith(("WARNING", "ERROR", "hint"))]
    return " | ".join(keep) or "(no output)"


def _plan_prompt(question: str) -> str:
    return (f"Question: {question}\n\n"
            "List what to look up in the knowledge graph's labels:\n"
            '- "names": the specific named entities in the question, exactly as written (people, '
            "organisations, projects, software, datasets, ...); [] if there are none\n"
            '- "concepts": the kinds of things the question is about or asks for, as short singular '
            'nouns (for example "organization", "e-mail", "instrument")\n'
            '- "synonyms": one or two other words for each concept, as a graph may label it, each '
            'its own string (for author: "creator", "contributor"; for city: "place", "location")\n'
            'Reply as JSON: {"names": [...], "concepts": [...], "synonyms": [...]}')


def _choose_prompt(question: str, search: str, classes: str) -> str:
    return (f"Question: {question}\n\n"
            f"Search results for the question's words:\n{search.strip() or '(nothing found)'}\n\n"
            f"{classes}\n\n"
            "Choose, copying the prefixed names exactly as they are shown above:\n"
            '- "anchor": the class whose instances the question asks for (the things to list, count '
            "or describe): the most specific class whose label matches them, not a general upper "
            "class. A class flagged !obsolete or with 0 instances is not the one the data uses.\n"
            '- "linked": a second class, or one specific entity, that the answer must be connected '
            'to; "" if the question is about one kind of thing only.\n'
            'Reply as JSON: {"anchor": "...", "linked": "..."}')


def _draft_prompt(question: str, evidence: str, ctx: str) -> str:
    return "\n\n".join(p for p in [
        f"Question: {question}",
        "Evidence from the endpoint:\n\n" + evidence,
        ctx,
        "Write the SPARQL query that answers the question.",
    ] if p)


def _check_prompt(question: str, evidence: str, ctx: str, attempts: list, note: str) -> str:
    q, obs, _ = attempts[-1]
    earlier = "\n\n".join(f"```sparql\n{p}\n```\n-> {_run_summary(o)}" for p, o, _ in attempts[-4:-1])
    return "\n\n".join(p for p in [
        f"Question: {question}",
        "Evidence from the endpoint:\n\n" + evidence,
        ctx,
        ("Earlier attempts:\n" + earlier) if earlier else "",
        f"Current query:\n```sparql\n{q}\n```\nResult of running it:\n{obs}",
        note,
        G_CHECKLIST,
    ] if p)


def kg_unknown_iris(kgq, endpoint: str, query: str) -> list[str]:
    """IRIs in the query that occur nowhere in the graph (subject, predicate or object): the
    graph-grounded hallucination check, applicable to every config's final query."""
    iris = _query_iris(query, kgq.WELL_KNOWN)
    if not iris:
        return []
    vals = " ".join(f"<{i}>" for i in sorted(iris))
    q = (f"SELECT DISTINCT ?x WHERE {{ VALUES ?x {{ {vals} }} "
         f"FILTER(EXISTS {{ ?x ?p ?o }} || EXISTS {{ ?s ?x ?o }} || EXISTS {{ ?s ?p ?x }}) }}")
    try:
        found = {b["x"]["value"] for b in kgq.sparql(endpoint, q, 60)["results"]["bindings"]}
    except Exception:                         # noqa: BLE001 — unknown, not hallucinated
        return []
    return sorted(iris - found)


def load_kgq(cache_dir: str | os.PathLike | None = None):
    """Import the skill's kgq.py as a module (one implementation for skill and agent)."""
    if not KGQ_PATH.exists():
        raise FileNotFoundError(f"{KGQ_PATH} is missing: the sparql-kg-qa skill must be checked out "
                                f"(.claude/skills/ is tracked; see .gitignore)")
    spec = importlib.util.spec_from_file_location("kgq", KGQ_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {KGQ_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    setattr(mod, "CACHE", str(cache_dir or os.getenv("KGQ_CACHE_DIR") or ROOT / "data" / "kgq_cache"))
    # kgq prints its output. This copy gets its own print, which writes to mod._out while a tool call
    # captures it (KGAgent._kgq_once), else to sys.stdout as looked up at call time (so
    # contextlib.redirect_stdout still captures it, as in scripts/warm_kgq_profiles.py). Swapping the
    # process-wide sys.stdout instead mixes the output of agents that run at once (the service runs
    # one agent per request in a thread pool).
    setattr(mod, "_out", None)

    def _print(*args, **kw):
        if kw.get("file") is None:
            kw["file"] = mod._out or sys.stdout
        builtins.print(*args, **kw)

    setattr(mod, "print", _print)
    return mod


class KGAgent:
    def __init__(self, endpoint: str | None = None, generator: Generator | None = None,
                 pipeline=None, cache_dir: str | None = None, lenient_skips: bool = False):
        self.settings = get_settings()
        self.endpoint = endpoint or self.settings.sparql_endpoint
        self.gen = generator or Generator()
        self._pipe = pipeline                 # RAGPipeline, only needed for context blocks
        self.kgq = load_kgq(cache_dir)
        self._overview: str | None = None
        self._transport_failures = 0          # per answer(): tool calls lost to the endpoint
        self._transport_last = ""             # the latest of them (for the error message)
        # lenient_skips: accept a profile / path search in which kgq skipped a section in all
        # three attempts (see the module docstring); off = the published runs' behaviour
        self.lenient_skips = lenient_skips
        self._partial_served = 0              # per answer(): partial observations shown
        self._slow_queries = 0                # per answer(): queries that timed out on a live store
        self._slow_retry_seconds = 0.0        # per answer(): time spent retrying those queries
        # class profiles kgq could only partly build: kgq never caches them, and on a pinned
        # snapshot a repeat times out again, so reuse them in-process (lenient_skips only)
        self._partial: dict[tuple, str] = {}
        self._asks_down = False               # during one _notes call: an ASK failed on transport

    @property
    def pipe(self):
        if self._pipe is None:
            from .rag import RAGPipeline
            self._pipe = RAGPipeline()
        return self._pipe

    # ── tools ─────────────────────────────────────────────────────────────────
    def _kgq_once(self, fn, **kw) -> str:
        buf = io.StringIO()
        prev = getattr(self.kgq, "_out", None)
        setattr(self.kgq, "_out", buf)        # this agent's kgq copy prints into buf (load_kgq)
        try:
            fn(argparse.Namespace(endpoint=self.endpoint, **kw))
        except SystemExit as e:               # kgq reports user errors via sys.exit(msg)
            if e.code not in (None, 0):
                buf.write(str(e.code))
        except Exception as e:                # noqa: BLE001 — a failing tool is an observation
            buf.write(f"ERROR: {type(e).__name__}: {e}")
        finally:
            setattr(self.kgq, "_out", prev)
        return buf.getvalue()

    def _kgq(self, fn, **kw) -> str:
        """A tool call; transport failures are retried, then counted (see EndpointUnavailable).
        With lenient_skips, an output whose only failure is a section kgq skipped in all three
        attempts is returned as a partial observation: the store answered the call's other
        queries, so it is up, and the skipped ones are queries it cannot finish within kgq's
        timeout (under greedy decoding a retried episode makes the same call again). A path
        search that found nothing while patterns were skipped says that its 'no connection' is
        inconclusive, in a line under its header."""
        key = (("class", kw.get("cls"), kw.get("sample"))
               if self.lenient_skips and fn is self.kgq.cmd_class else None)
        if key in self._partial:
            self._partial_served += 1
            return self._partial[key]
        text, all_slow, t_retry = "", True, 0.0
        for attempt in range(3):
            text = self._kgq_once(fn, **kw)
            if not _TRANSPORT.search(text):
                return _clip(text)
            all_slow = all_slow and _read_timeouts_only(text)
            if not t_retry:
                t_retry = time.time()             # the retries, and their waits, start here
            if self.lenient_skips and attempt == 2:
                rest = _SKIPPED.sub("", text)
                if not _TRANSPORT.search(rest):
                    if "no connection within" in rest:
                        head, _, body = text.strip().partition("\n")
                        text = (f"{head}\n  (inconclusive: {len(_SKIPPED.findall(text))} of the path "
                                f"patterns below timed out on the store, so a connection may run "
                                f"through them)\n{body}")
                    self._partial_served += 1
                    if key:
                        self._partial[key] = _clip(text)
                    return _clip(text)
            time.sleep(5 * (attempt + 1))
        # A query the store accepted but did not finish within kgq's timeout, in all three tries
        # (every failure a read timeout), while the store still answers: with lenient_skips this
        # is the model's query failing, not a call lost to the endpoint, so the episode is kept;
        # the model sees the timeout plus a note that the store is up. Cross-KG run: 32 episodes
        # (mostly dblp RUNs over 7M publications) were discarded, and greedy decoding would have
        # discarded them again on every retry. A refused or reset connection, a gateway error or
        # a search that lost its classification in any try is still an outage. One try counts
        # as the query's time; the retries and their waits are recorded (slow_retry_seconds) so
        # that the evaluation can leave them out of the episode's seconds.
        if self.lenient_skips and all_slow and self._store_up():
            self._slow_queries += 1
            self._slow_retry_seconds += time.time() - t_retry
            return _clip(text.rstrip() + "\n(the store is up and answers other queries: this one did "
                         "not finish within the time limit)")
        m = _TRANSPORT.search(text)
        self._lost(f"{getattr(fn, '__name__', 'tool').replace('cmd_', '')}: "
                   f"{text[m.start():m.start() + 50] if m else text[:50]} | "
                   f"{kw.get('query') or kw.get('cls') or kw.get('a') or kw.get('text') or ''}")
        return _clip(text)

    def _store_up(self) -> bool:
        """The endpoint answers a trivial query (so a timeout was the query's, not an outage)."""
        try:
            return bool(self.kgq.sparql(self.endpoint, "ASK {}", 20).get("boolean"))
        except Exception:                     # noqa: BLE001
            return False

    def _lost(self, what: str) -> None:
        """Count a tool call lost to the endpoint; the latest one goes into the error message, so
        a discarded episode says which call it lost (and whether it was a slow query)."""
        self._transport_failures += 1
        self._transport_last = re.sub(r"\s+", " ", what).strip()[:190]

    def overview(self) -> str:
        if self._overview is None:
            text = self._kgq(self.kgq.cmd_overview, refresh=False, top=40)
            if "ERROR" in text[:200] or _TRANSPORT.search(text):
                raise EndpointUnavailable(f"schema overview failed: {text[:200]}")
            self._overview = text             # memoize only a good overview
        return self._overview

    def _plain_run(self, query: str) -> str:
        """Execute-only observation: row count and raw rows, no diagnostics."""
        error = ""
        for attempt in range(3):
            try:
                data = self.kgq.sparql(self.endpoint, query, 120)
                break
            except Exception as e:            # noqa: BLE001
                error = str(e)
                if not _TRANSPORT.search(error):
                    return f"ERROR: {error}"
                time.sleep(5 * (attempt + 1))
        else:
            self._lost(f"run: {error[:50]} | {query}")
            return f"ERROR: {error}"
        if "boolean" in data:
            return f"ASK -> {data['boolean']}"
        vars_, bs = data["head"]["vars"], data["results"]["bindings"]
        lines = [f"{len(bs)} rows", "\t".join("?" + v for v in vars_)]
        lines += ["\t".join(b[v]["value"][:80] if v in b else "" for v in vars_) for b in bs[:15]]
        if len(bs) > 15:
            lines.append(f"... {len(bs) - 15} more rows")
        return _clip("\n".join(lines))

    def act(self, action: str, arg: str, query: str, tools: str) -> str:
        if action == "RUN":
            if not query:
                return "RUN needs the query in a ```sparql block under the RUN: line."
            if tools == "run":
                return self._plain_run(query)
            return self._kgq(self.kgq.cmd_run, file=None, query=query, max_rows=15,
                             timeout=120, final=False)
        if tools == "run":
            return f"Unknown action {action}. Available actions: RUN, FINAL."
        if action == "SEARCH":
            texts = [t.strip().strip("\"'") for t in re.split(r"[;|]", arg) if t.strip()]
            return self._kgq(self.kgq.cmd_search, text=texts[:4], limit=10) if texts else "SEARCH needs text."
        if action == "CLASS":
            return self._kgq(self.kgq.cmd_class, cls=arg, sample=300, top=25, top_in=12, refresh=False)
        if action == "PATHS":
            parts = [p.strip().strip("\"'") for p in arg.split(";") if p.strip()]
            if len(parts) < 2:
                return "PATHS needs two arguments separated by ';'."
            hops = 3 if len(parts) > 2 and parts[2] == "3" else 2
            return self._kgq(self.kgq.cmd_paths, a=parts[0], b=parts[1], hops=hops, top=8)
        if action == "DESCRIBE":
            return self._kgq(self.kgq.cmd_describe, iri=arg, limit=60)
        return f"Unknown action {action}."

    # ── context blocks (the RGVC pipeline's retrieval, unchanged) ─────────────
    def context(self, question: str, parts, exclude_ids=None, top_k_terms: int = 10,
                top_k_examples: int = 3, odp_retrieval: str = "hybrid", top_k_odp: int = 3) -> str:
        if not parts:
            return ""
        pipe = self.pipe
        terms = pipe.retriever.search_terms(question, k=top_k_terms)
        blocks = []
        if "terms" in parts:
            blocks.append("Ontology terms retrieved for the question:\n" + _term_block(terms))
        if "props" in parts:
            blocks.append(_prop_block(pipe._discover(terms)))
        if "odps" in parts:
            blocks.append(_odp_block(pipe._select_odps(question, terms, top_k_terms, odp_retrieval, top_k_odp)))
        if "examples" in parts:
            ex = pipe.retriever.search_examples(question, k=top_k_examples, exclude_ids=exclude_ids)
            if ex:
                blocks.append("Example questions with their SPARQL:\n" + _example_block(ex))
        body = "\n\n".join(b for b in blocks if b.strip())
        return f"Retrieved context:\n{body}" if body else ""

    def unknown_iris(self, query: str) -> list[str]:
        return kg_unknown_iris(self.kgq, self.endpoint, query)

    def _ask(self, q: str) -> bool | None:
        if self._asks_down:                   # the endpoint stopped answering in this _notes call
            return None
        try:
            return bool(self.kgq.sparql(self.endpoint, q, 30).get("boolean"))
        except Exception as e:                # noqa: BLE001 -- no answer, no note
            # after a transport failure the remaining checks of the call ask nothing: one 30 s
            # wait, not one per ASK, and no note whose premise this ASK should have checked
            self._asks_down = bool(_TRANSPORT.search(str(e)))
            return None

    def _notes(self, kg, query: str, obs: str) -> list[str]:
        """_query_notes, never raising: a diagnostic must not end an episode. An ASK that fails
        on transport ends the checks; the notes gathered before it are kept."""
        self._asks_down = False
        try:
            return self._query_notes(kg, query, obs)
        except Exception:                     # noqa: BLE001
            return []
        finally:
            self._asks_down = False

    def _query_notes(self, kg, query: str, obs: str) -> list[str]:
        """Methods skill and guided: what in a query that returned nothing, or failed, cannot match.
        Each note is a fact about the query or the graph, checked against the endpoint, never a
        guess: where the endpoint stopped reading; a FILTER on a variable no pattern binds; a text
        test on a node, which is an IRI; a property the graph never uses (a class, a property the
        ontology declares but the data does not use, a class without instances, an entity, or
        absent); a class without instances; and, for a plain conjunctive query, a triple pattern
        that matches nothing, the patterns that match together and the one that leaves nothing,
        or -- checked with an ASK that carries the FILTERs -- that the FILTER removes every row.
        Any failure inside the checks gives no note (never a crash: see the callers)."""
        rows, notes = _run_rows(obs), []
        if rows > 0:
            return notes
        full, injected = self.kgq.inject_prefixes(query, kg.prefixes)
        if rows < 0:                              # the SPARQL parser's line (Virtuoso, or 'line N, column M')
            m = re.search(r"SPARQL compiler, line (\d+)", obs) or re.search(r"\bline (\d+), column \d+", obs)
            lines = query.split("\n")
            k = int(m.group(1)) - len(injected) if m else 0
            if 1 <= k <= len(lines) and lines[k - 1].strip():
                notes.append(f"The endpoint stopped reading your query at line {k}: {lines[k - 1].strip()}"
                             + (" (the mistake may be just before it, e.g. a missing '.' at the end of the line "
                                "above)." if k > 1 else ""))      # nothing glued to a quoted line 1
            return notes
        prologue = " ".join(m.group(0) for m in re.finditer(r"(?i)\b(?:PREFIX\s+[\w-]*:|BASE)\s*<[^>]*>", full))
        masked = _mask(query)
        spans = [(s, e) for s, e in _filter_spans(masked) if not re.search(r"(?i)\bEXISTS\b", masked[s:e])]
        body = list(masked)
        for s, e in spans:
            body[s:e] = " " * (e - s)
        where = "".join(body)
        where = where[where.find("{"):] if "{" in where else ""
        flagged, decisive = [], False             # decisive: a note that already explains the empty result
        for s, e in spans:
            top = masked[:s].count("{") - masked[:s].count("}") == 1
            lenient = re.search(r"(?i)\bBOUND\b|\bCOALESCE\b|\bIF\s*\(|\|\||\bIN\s*\(", masked[s:e])
            vs = re.findall(r"[?$](\w+)", masked[s:e])
            unbound = [v for v in dict.fromkeys(vs) if not re.search(r"[?$]%s\b" % re.escape(v), where)]
            # checked, not inferred (this Virtuoso keeps every row for !isIRI(?v), !REGEX(?v, ..) and,
            # in a plain group, ?v = ?x): a clause in the outermost group whose variables are all
            # never bound has one value in every row, and an ASK of the clause alone computes it
            removes = bool(top and not lenient and unbound and len(unbound) == len(set(vs))
                           and any(v not in flagged for v in unbound)
                           and self._ask("%s ASK { %s }" % (prologue, query[s:e])) is False)
            for v in unbound:
                if v not in flagged:
                    flagged.append(v)
                    notes.append(f"?{v} appears only in a FILTER: no triple pattern binds it"
                                 + (", so the FILTER removes every row." if removes else "."))
        try:
            from rdflib import BNode, URIRef, Variable
        except ImportError:                       # no rdflib: the checks on triple patterns are skipped
            BNode = URIRef = Variable = type(None)        # noqa: N806
        triples = _bgp_triples(full) or []
        # nodes: subjects of plain triples (a path such as ^p or p* can put a literal there)
        nodes = {str(s) for s, p, _ in triples if isinstance(s, Variable) and isinstance(p, (URIRef, Variable))}
        for s, e in spans:
            for a, b in _operands(masked[s:e]):  # the space test reads the same && / || operand only
                sub = query[s + a:s + b]
                spaced = any(" " in (x or y) for x, y in re.findall(r'"([^"\n]*)"|\'([^\'\n]*)\'', sub))
                for fn, v in re.findall(r"(?i)\b(STR|LCASE|UCASE|CONTAINS|REGEX|STRSTARTS|STRENDS)\s*\(\s*[?$](\w+)\b", sub):
                    # a fact about the FILTER, like the unbound one: the pattern checks still run
                    if v in nodes and (fn.upper() != "STR" or spaced) and v not in flagged:
                        flagged.append(v)
                        notes.append(f"?{v} is a node (the subject of a triple), so a text test on it reads its "
                                     f"IRI, not its name: bind its label (?{v} rdfs:label ?name) and test ?name, "
                                     f"or write the entity's IRI instead.")
        for p in dict.fromkeys(str(p) for _, p, _ in triples if isinstance(p, URIRef)):
            if self._ask("ASK { ?s <%s> ?o }" % p) is not False:
                continue
            what = self._unused_predicate(kg, p)
            if what:                              # no note when an ASK on the way had no answer
                decisive = True
                notes.append(f"{kg.short(p)} <{p}> is never used as a property in this graph: {what}.")
        for c in dict.fromkeys(str(o) for _, p, o in triples if str(p) == _RDF_TYPE and isinstance(o, URIRef)):
            if self._ask("ASK { ?x a <%s> }" % c) is False:
                decisive = True
                notes.append(f"{kg.short(c)} has no instances in this graph: no node is a {kg.short(c)} "
                             f"(SEARCH or CLASS shows the classes the data uses).")
        if (decisive or not triples or re.search(r"(?i)\b(OPTIONAL|UNION|MINUS|SERVICE|GRAPH|VALUES|BIND)\b", masked)
                or len(re.findall(r"(?i)\bSELECT\b", masked)) > 1):          # not a plain conjunctive query
            return notes

        anon: dict[str, str] = {}                 # shown labels for the blank nodes rdflib generated

        def bnode(x) -> str:
            if "_:" + str(x) in query:            # a label the model wrote itself
                return x.n3()
            if str(x) not in anon:
                used = set(re.findall(r"_:([\w.-]*\w)", query)) | {v[2:] for v in anon.values()}
                i = 1
                while "b%d" % i in used:
                    i += 1
                anon[str(x)] = "_:b%d" % i
            return anon[str(x)]

        def n3(t, short: bool):                   # None for a term rdflib cannot write back
            try:
                return " ".join((kg.short(str(x)) if short and isinstance(x, URIRef) else
                                 bnode(x) if short and isinstance(x, BNode) else x.n3()) for x in t)
            except Exception:                     # noqa: BLE001 -- e.g. a negated path with an inverse member
                return None
        pats, shows = [n3(t, False) for t in triples], [n3(t, True) for t in triples]
        single: dict[str, bool | None] = {}       # a plain pattern -> whether it matches alone
        for t, pat, show in zip(triples, pats, shows):
            if not isinstance(t[1], (URIRef, Variable)) or pat is None or show is None:
                continue                          # a property path: too costly alone
            single[pat] = self._ask("ASK { %s }" % pat)
            if single[pat] is False:
                return notes + [f"The triple pattern {show} matches nothing in this graph: check its "
                                f"property, edge direction and class against the evidence."]
        # the claims about patterns taken together are made on the union of all graphs, so not for a
        # query whose dataset is narrower (FROM / FROM NAMED)
        if re.search(r"(?i)\bFROM\b", masked):
            return notes
        for k in range(2, len(triples) + 1):
            if None in pats[:k] or None in shows[:k]:
                return notes
            got = self._ask("ASK { %s }" % " . ".join(str(x) for x in pats[:k]))
            if got is None:
                return notes
            if not got:
                return notes + [f"These triple patterns match together: {' . '.join(str(x) for x in shows[:k - 1])}; "
                                f"adding {shows[k - 1]} leaves no rows: check how that pattern "
                                f"joins the others (its variables and edge direction) against the evidence."]
        # checked, not inferred: the patterns match together (the k-loop, or the one plain pattern
        # alone) and, with the FILTERs, nothing
        together = len(triples) > 1 or (len(pats) == 1 and pats[0] is not None and single.get(pats[0]) is True)
        if spans and None not in pats and together:
            ask = "%s ASK { %s %s }" % (prologue, " . ".join(str(x) for x in pats), " ".join(query[s:e] for s, e in spans))
            if self._ask(ask) is False:
                notes.append("Its triple patterns match together, so the FILTER removes every row: check the "
                             "text or value it tests against the evidence.")
        return notes

    def _unused_predicate(self, kg, p: str) -> str | None:
        """What an IRI used as a predicate but never used as one in the data is; None when an ASK on
        the way has no answer (no guess)."""
        cls = self._ask("ASK { ?s a <%s> }" % p)
        if cls:
            return "it is a class: write ?x a %s" % kg.short(p)
        if cls is None:
            return None
        prop = self._ask("ASK { <%s> a ?t . FILTER(?t IN (%s)) }" % (p, _PROPERTY_TYPES))
        if prop:
            return "it is a property the ontology declares, but no triple of the data uses it: use a property CLASS or PATHS shows"
        if prop is None:
            return None
        declared = self._ask("ASK { { <%s> a <%sClass> } UNION { <%s> a <%sClass> } UNION { ?c <%ssubClassOf> <%s> } "
                             "UNION { <%s> <%ssubClassOf> ?c } }" % (p, _OWL, p, _RDFS, _RDFS, p, p, _RDFS))
        if declared:
            return "it is a class with no instances in this graph"
        if declared is None:
            return None
        ent = self._ask("ASK { { <%s> ?p ?o } UNION { ?s ?p <%s> } }" % (p, p))
        return ("it is an entity: write it as the subject or object of a triple" if ent else
                "it does not occur in the graph (check the term and its namespace)" if ent is False else None)

    @staticmethod
    def _ground_gate(ok: Counter, used: list, drop: frozenset = frozenset()):
        """method="skill": the first RUN or FINAL before any term was grounded goes back once (never
        when every action that grounds a term was removed)."""
        if set(_EXPLORE) <= drop:
            return None
        if "ground" not in used and not (ok["SEARCH"] or ok["CLASS"] or ok["PATHS"] or ok["DESCRIBE"]):
            if not drop:
                todo = "SEARCH the question's concepts and names first, then CLASS the anchor class."
            elif "SEARCH" not in drop:
                todo = ("SEARCH the question's concepts and names first"
                        + (", then CLASS the anchor class." if "CLASS" not in drop else "."))
            elif "CLASS" not in drop:
                todo = "CLASS the anchor class first."
            else:
                todo = f"Use {_one_of(('PATHS', 'DESCRIBE'), drop)} first."
            return "ground", ("Not yet (steps 2-4): the method grounds every term in the endpoint "
                              "before it runs or answers. " + todo), None
        return None

    def _skill_gate(self, query: str, ok: Counter, ran: dict, used: list, tools: str, kg,
                    drop: frozenset = frozenset(), with_notes: bool = True):
        """method="skill": check a FINAL against SKILL.md's workflow before accepting it. Each
        check fires at most once per episode, so a model can always insist. Returns (kind,
        observation, rows if the gate ran the query) or None to accept the FINAL. A FINAL the
        gate runs gets the NOTE lines of a RUN when it returns nothing or fails (with_notes). Without
        RUN (an action ablation) only the grounding check remains: the program runs no query either."""
        gate = self._ground_gate(ok, used, drop)
        if gate or "RUN" in drop:
            return gate
        key = _query_key(query, kg.prefixes)
        if "unrun" not in used and key not in ran:
            obs = _scrub(self.act("RUN", "", query, tools), drop)
            rows = _run_rows(obs)
            notes = ([_scrub(n, drop) for n in self._notes(kg, query, obs)]
                     if rows <= 0 and with_notes else [])
            obs += "".join("\nNOTE: " + n for n in notes)
            return "unrun", (obs + "\n\nThat is the result of your FINAL query, which you had not RUN " + (
                "(step 5): the NOTE lines say what in it cannot match. Correct it and RUN it." if notes else
                "(step 5: read the warnings before you trust the rows). If it answers the question, reply "
                "FINAL with the same query; otherwise correct it and RUN it.")), rows
        if "empty" not in used and ran.get(key, 1) <= 0:
            recheck = _one_of(("SEARCH", "CLASS", "PATHS"), drop)
            return "empty", ("Your FINAL query returned no rows or failed: one empty result is not an "
                             "answer (step 5). A term, an edge direction or a label filter is wrong; "
                             + (f"re-check with {recheck}, correct the query and RUN it." if recheck
                                else "correct the query and RUN it.")), None
        return None

    # ── the loop ──────────────────────────────────────────────────────────────
    def answer(self, question: str, provider: str | None = None, model: str | None = None,
               tools: str = "all", context=(), max_steps: int = 10,
               exclude_example_ids: list[str] | None = None, method: str = "free",
               tolerant: bool | None = None, drop=(), aids: dict | None = None, **retrieval) -> dict:
        """`tolerant` (default: on for method "skill" and "guided", off for "free") also reads
        replies that bend the plain protocol (see parse_action). `drop`: the actions this episode
        runs without (an action ablation). `aids` switches the program's aids of method "skill" one by
        one (see AIDS); the defaults are the method's: all on for "skill", all off for "free". Both
        need method "free" or "skill" with tools "all"."""
        drop = drop_set(drop)
        if (drop or aids) and (method == "guided" or tools != "all"):
            raise ValueError("an action ablation (drop) or a change of the aids needs method 'free' or "
                             "'skill' with tools 'all'")
        if method == "guided":
            return self.answer_guided(question, provider, model, context, max_steps,
                                      exclude_example_ids, **retrieval)
        # every turn of a ReAct episode re-sends the transcript so far: the one place where prompt
        # caching pays (Anthropic, ANTHROPIC_CACHE=conversation; see Generator._chat_anthropic)
        self.gen.cache_conversation = True
        try:
            return self._answer_react(question, provider, model, tools, context, max_steps,
                                      exclude_example_ids, method, tolerant, drop, aids, **retrieval)
        finally:
            self.gen.cache_conversation = False

    def _answer_react(self, question: str, provider: str | None, model: str | None, tools: str,
                      context, max_steps: int, exclude_example_ids: list[str] | None, method: str,
                      tolerant: bool | None, drop: frozenset = frozenset(), aids: dict | None = None,
                      **retrieval) -> dict:
        skill = method == "skill"
        tolerant = skill if tolerant is None else tolerant
        if skill and tools != "all":
            raise ValueError("method='skill' needs tools='all'")
        aid = {k: skill for k in AIDS}                # the method's own aids, then the caller's changes
        if aids:
            unknown = set(aids) - set(AIDS)
            if unknown:
                raise ValueError(f"unknown aid(s) {', '.join(sorted(unknown))}: use {', '.join(AIDS)}")
            aid.update({k: bool(v) for k, v in aids.items()})
        if not skill and (aid["coach"] or aid["checks"]):
            raise ValueError("the next-step coach and the final-answer checks follow the skill's method: "
                             "method 'skill' only")
        system = _system_without((SYSTEM_SKILL if skill else SYSTEM_ALL if tools == "all" else SYSTEM_RUN).format(
            rules=_RULES, max_steps=max_steps), drop)
        if skill and not aid["coach"]:        # no coach: the prompt does not promise one
            system = system.replace("the system answers with an OBSERVATION and names the next step.",
                                    "the system answers with an OBSERVATION.")
        self._transport_failures = self._partial_served = self._slow_queries = 0
        self._slow_retry_seconds = 0.0
        self._transport_last = ""
        if skill and aid["coach"] and drop:   # the coach names the method's first step that is left
            first = next(((n, a) for n, a in ((2, "SEARCH"), (3, "CLASS"), (4, "PATHS"), (5, "RUN"))
                          if a not in drop), None)
            begin = f"Begin with step {first[0]} of the method: {first[1]}." if first else "Begin with your first action."
        else:
            begin = ("Begin with step 2 of the method: SEARCH." if skill and aid["coach"]
                     else "Begin with your first action.")
        overview = _scrub_overview(self.overview(), drop) if tools == "all" else ""
        ctx = self.context(question, context, exclude_example_ids, **retrieval)
        task = "\n\n".join(p for p in [
            f"Question: {question}",
            f"SPARQL endpoint: {self.endpoint}",
            ("Schema overview of the endpoint:\n" + overview) if tools == "all" else "",
            ctx,
            begin,
        ] if p)
        messages = [{"role": "user", "content": task}]
        usage, calls, trace, blocked = Counter(), Counter(), [], Counter()
        sources = []                          # the observations the model saw, in order (provenance)
        final, last_run, last_rows_run, fmt_errors = "", "", "", 0
        final_labelled = False
        ok, ran, gates = Counter(), {}, []    # the aids' state: results, RUN queries -> rows, gates fired
        kg = self.kgq.KG(self.endpoint) if skill or any(aid.values()) else None
        prefixes = kg.prefixes if kg else {}
        left = [a for a in ACTIONS if a not in drop]
        for step in range(1, max_steps + 2):  # +1: the reply after the last-action notice
            self.gen.last_usage = {}
            reply = self.gen.chat_messages(system, messages, provider, model)
            usage.update({k: int(v or 0) for k, v in (self.gen.last_usage or {}).items()})
            action, arg, query = parse_action(reply, tolerant, drop)
            messages.append({"role": "assistant", "content": _THINK.sub("", reply).strip() or reply})
            trace.append({"step": step, "action": action, "arg": arg[:200], "query": query[:3000]})
            if action is None:
                trace[-1]["reply"] = reply[:800]          # to audit protocol failures
            elif tolerant and action in ("RUN", "FINAL") and not query:
                trace[-1]["reply"] = reply[:800]          # an action whose query was not read
            gate = None
            # FINAL ends the task; after the last-action notice any query in the reply is the answer
            if query and (action == "FINAL" or step > max_steps):
                gate = (self._skill_gate(query, ok, ran, gates, tools, kg, drop, aid["notes"])
                        if aid["checks"] and step <= max_steps else None)
                if gate is None:
                    final, final_labelled = query, action == "FINAL"
                    break
            elif aid["checks"] and action == "RUN" and query and step <= max_steps and "RUN" not in drop:
                gate = self._ground_gate(ok, gates, drop)
            if step > max_steps:
                break
            if gate:
                kind, obs, rows = gate
                gates.append(kind)
                trace[-1]["gate"] = kind
                if rows is not None:                      # the gate ran the FINAL query
                    gnotes = [ln[6:] for ln in obs.split("\n") if ln.startswith("NOTE: ")]   # kgq prints none
                    if gnotes:
                        trace[-1]["notes"] = gnotes
                    calls["RUN"] += 1
                    ok["RUN"] += rows >= 0
                    ran[_query_key(query, prefixes)] = rows
                    last_run = query
                    if rows > 0:
                        last_rows_run = query
                    sources.append(("RUN", obs, query))
            elif action is None or action == "FINAL":
                fmt_errors += 1
                coach = ("\n\n" + _next_step(ok, "", "", drop)) if aid["coach"] else ""
                if aid["protocol"] and action == "FINAL":    # the action was read, only its query is missing
                    obs = ("FINAL needs its query: write FINAL:, then the ```sparql block of "
                           + ("the query you RAN" if skill and "RUN" not in drop else "your query")
                           + ", then one sentence." + coach)
                else:
                    obs = ("No action found. Reply with one line of reasoning and exactly one action from "
                           "the list, or FINAL: followed by a ```sparql block.")
                    if aid["protocol"]:
                        example = _SYNTAX[left[0]] if left else "FINAL: with the ```sparql block under it"
                        obs += (f" Write the action as a plain line, for example {example}, not as a "
                                "function call.")
                    obs += coach
            elif action in drop:                          # a removed action: the reply is spent
                blocked[action] += 1
                obs = (f"Not available in this task: {action}. Use "
                       + (", ".join(left) + " or FINAL." if left else "FINAL."))
                if aid["coach"]:
                    obs += "\n\n" + _next_step(ok, "", "", drop)
            else:
                calls[action] += 1
                obs = _scrub(self.act(action, arg, query, tools), drop)
                if action == "RUN" and query:
                    last_run = query
                    m = _ROWS.search(obs)
                    if m and int(m.group(1)) > 0:
                        last_rows_run = query
                if kg is not None:                        # the aids (all of them for method "skill")
                    if aid["notes"] and action == "RUN" and query and _run_rows(obs) <= 0:
                        notes = [_scrub(n, drop) for n in self._notes(kg, query, obs)]
                        if notes:
                            trace[-1]["notes"] = notes
                        obs += "".join("\nNOTE: " + n for n in notes)
                    if aid["triples"]:
                        obs = _bind_obs(action, obs)
                    ok[action] += _succeeded(action, obs)
                    if action == "RUN" and query:
                        ran[_query_key(query, prefixes)] = _run_rows(obs)
                    if aid["coach"]:
                        obs += "\n\n" + _next_step(ok, action, obs, drop)
                sources.append((action, obs, query if action == "RUN" else arg))
            trace[-1]["observation"] = obs[:400]
            if step == max_steps:
                obs += ("\n\nThat was your last action. Reply now with FINAL: and the ```sparql block "
                        "of your best query.")
            messages.append({"role": "user", "content": "OBSERVATION:\n" + obs})
        if self._transport_failures:
            raise EndpointUnavailable(f"{self._transport_failures} tool call(s) failed on the endpoint "
                                      f"(network/timeout/gateway); episode discarded; "
                                      f"last: {self._transport_last}")
        forced = not final_labelled
        final = final or last_rows_run or last_run
        injected: list[str] = []
        prov = None
        if final and tools == "all":
            kg_all = self.kgq.KG(self.endpoint)
            # where the model saw each IRI of its query first (before the program adds prefixes)
            prov = provenance(final, overview, ctx, sources, kg_all, {**self.kgq.WELL_KNOWN, **kg_all.prefixes})
            # `run` auto-declares the overview's prefixes; give the final query the same ones.
            final, injected = self.kgq.inject_prefixes(final, kg_all.prefixes)
        return {
            "question": question,
            "sparql": final,
            "validation": validate_sparql(final) if final else {"ok": False, "issues": ["no query"],
                                                                 "unknown_iris": []},
            "steps": len(trace), "tool_calls": dict(calls), "format_errors": fmt_errors,
            "forced_final": forced, "prefixes_injected": injected,
            **({"method": method, "gate_pushbacks": len(gates), "gates": gates} if skill else {}),
            **({"tolerant": True} if tolerant else {}),
            **({"dropped_actions": sorted(drop), "blocked_actions": dict(blocked)} if drop else {}),
            **({"aids": dict(aid)} if aids else {}),
            **({"provenance": prov} if prov is not None else {}),
            "partial_observations": self._partial_served, "slow_queries": self._slow_queries,
            "slow_retry_seconds": round(self._slow_retry_seconds, 1),
            "usage": {"input_tokens": usage.get("input_tokens", 0),
                      "output_tokens": usage.get("output_tokens", 0),
                      **{k: v for k, v in usage.items() if k not in ("input_tokens", "output_tokens")}},
            "trace": trace,
        }

    # ── method="guided": the program runs the skill's workflow ───────────────
    def _pick(self, kg, text, hits) -> str | None:
        """IRI of a class or entity the model named: the first IRI or prefixed name in the text
        ('organization (obo:OBI_0000245)', '[obo:OBI_0000245].'), else an exact label (or its
        singular): a class first (one SEARCH listed, then one of the overview's instantiated
        classes), then any other search hit. None for placeholders such as 'NA' or '-' and for
        names that resolve to nothing."""
        t = re.sub(r"\s+", " ", str(text or "")).strip().strip("\"'`").strip()
        if t.lower() in _NOTHING or not re.search(r"[A-Za-z]", t):
            return None
        iri = None
        for tok in re.findall(r"<[^<>\s]+>|https?://[^\s<>\"']+|[A-Za-z][\w-]*:[A-Za-z0-9_][\w.-]*", t):
            iri = kg.expand(tok.rstrip(".,;:)]"))
            if iri:
                break
        low = t.lower().strip(".,;:")
        labels = {low, _singular(low)}
        # a class with that label first, then any hit: the store also holds VoID class-partition
        # nodes labelled like the classes they describe ('ROR identifier' is both)
        if not iri:
            iri = next((kg.expand(term) for sec, _, term, label, _ in hits
                        if sec == "CLASSES" and label.lower() in labels), None)
        if not iri:
            iri = next((c for c, n in (kg.ov or {}).get("classes", [])
                        if n > 0 and kg.labels.get(c, "").lower() in labels), None)
        if not iri:
            iri = next((kg.expand(term) for _, _, term, label, _ in hits if label.lower() in labels), None)
        return iri if iri and not re.search(r'[\s<>"{}|^`\\]', iri) else None

    def _kind(self, iri: str) -> str | None:
        """'class' (it has instances), 'property' (it is used as a predicate), 'entity' (a node of
        the data) or None (absent, or a schema term without data). An endpoint failure is
        retried and then counted like a failed tool call (see EndpointUnavailable)."""
        schema = ", ".join("<%s>" % t for t in (
            "http://www.w3.org/2002/07/owl#Class", "http://www.w3.org/2000/01/rdf-schema#Class",
            "http://www.w3.org/2002/07/owl#ObjectProperty", "http://www.w3.org/2002/07/owl#DatatypeProperty",
            "http://www.w3.org/2002/07/owl#AnnotationProperty", "http://www.w3.org/1999/02/22-rdf-syntax-ns#Property"))
        for kind, q in (("class", "ASK { ?s a <%s> }" % iri),
                        ("property", "ASK { ?s <%s> ?o }" % iri),
                        (None, "ASK { <%s> a ?t FILTER(?t IN (%s)) }" % (iri, schema)),
                        ("entity", "ASK { { <%s> ?p ?o } UNION { ?s ?p <%s> } }" % (iri, iri))):
            for attempt in range(3):
                try:
                    hit = bool(self.kgq.sparql(self.endpoint, q, 30).get("boolean"))
                    break
                except Exception as e:        # noqa: BLE001
                    if not _TRANSPORT.search(str(e)):
                        return None           # a query error: treat the name as unknown
                    time.sleep(5 * (attempt + 1))
            else:
                self._lost(f"ask {q}")
                return None
            if hit:
                return kind
        return None

    def answer_guided(self, question: str, provider: str | None = None, model: str | None = None,
                      context=(), max_steps: int = 10, exclude_example_ids: list[str] | None = None,
                      max_checks: int = 4, **retrieval) -> dict:
        """SKILL.md's workflow run by the program, with one small model decision per step. Each
        step is a fresh single-turn prompt carrying the evidence so far, so a small model never
        has to keep a protocol going over a long transcript:
            plan    JSON: the question's names and concepts, with synonyms    -> SEARCH them
            choose  JSON: the anchor class, and a class or entity it links to -> CLASS, PATHS
            draft   the query                                                 -> RUN (diagnostics)
            check   DONE | a corrected query (-> RUN) | one lookup, at most max_checks times (the
                    first two refused repeats of a lookup cost no check: record field free_refusals)
        When SEARCH found an entity for one of the question's names (the plan's names, without the
        graph's own name and concept words) and the choice links to nothing usable, or to another
        entity that is neither it nor a node whose label the question gives in full, that entity is
        the linked end (fallback "linked"). Path lines show an entity end in place of its
        variable, so each is a triple pattern to copy.
        Exploration calls (SEARCH, CLASS, PATHS, DESCRIBE) are capped at max_steps; RUNs are
        bounded by max_checks. The answer is the latest query that returned rows (one empty
        result is not an answer); if the model accepted a different, empty one, the record says
        final_override."""
        self._transport_failures = self._partial_served = self._slow_queries = 0
        self._slow_retry_seconds = 0.0
        self._transport_last = ""
        overview = self.overview()            # also caches the prefixes and class counts
        usage, calls, trace = Counter(), Counter(), []
        n_llm, fmt_errors, pushbacks, fallbacks = 0, 0, 0, []

        def ask(system: str, prompt: str, schema: dict | None = None) -> str:
            nonlocal n_llm
            self.gen.last_usage = {}
            reply = self.gen.chat_messages(system, [{"role": "user", "content": prompt}],
                                           provider, model, fmt=schema)
            usage.update({k: int(v or 0) for k, v in (self.gen.last_usage or {}).items()})
            n_llm += 1
            return _THINK.sub("", reply).strip()

        def log(action: str, arg: str = "", query: str = "", obs: str = "", **more) -> None:
            trace.append({"step": len(trace) + 1, "action": action, "arg": str(arg)[:200],
                          "query": query[:3000], "observation": obs[:400], **more})

        def explore_left() -> bool:
            return sum(n for a, n in calls.items() if a != "RUN") < max_steps

        def tool(action: str, fn, arg: str, shown: str = "", **kw) -> str:
            calls[action] += 1
            obs = self._kgq(fn, **kw)
            log(action, arg, shown, obs)
            return obs

        # 1. plan, then SEARCH (SKILL.md step 2); never the graph's own name ('the MatWerk
        # knowledge graph'): no answer is linked to the graph, and its hits would steer the anchor
        reply = ask(G_SYSTEM_JSON, _plan_prompt(question), G_PLAN_SCHEMA)
        plan = _json_obj(reply)
        terms = [t for t in _plan_terms(plan) if not _names_graph(t, question)]
        if not terms:
            fallbacks.append("plan")
            terms = [t for t in _question_terms(question) if not _names_graph(t, question)]
        terms = terms[:10]
        names: list[str] = []                         # the question's named entities, as searched
        for t in _strings(plan.get("names")) if isinstance(plan, dict) else []:
            _add_term(names, t)
        names = [n for n in names if not _names_graph(n, question)]
        log("PLAN", "; ".join(terms), reply=reply[:400])
        found = []
        for k in range(0, len(terms), 4):
            if explore_left():
                found.append(tool("SEARCH", self.kgq.cmd_search, "; ".join(terms[k:k + 4]),
                                  text=terms[k:k + 4], limit=6))
        search = "\n".join(found)
        hits = _search_hits(search)

        # 2. choose the anchor class and what the answer links to (steps 3-4)
        kg = self.kgq.KG(self.endpoint)
        classes = _overview_block(overview, "CLASSES by distinct instances")
        reply = ask(G_SYSTEM_JSON, _choose_prompt(question, search, classes), G_CHOOSE_SCHEMA)
        choice = _json_obj(reply) or {}
        anchor = self._pick(kg, choice.get("anchor"), hits)
        linked = self._pick(kg, choice.get("linked"), hits)
        akind = self._kind(anchor) if anchor else None
        lkind = self._kind(linked) if linked else None
        if lkind not in ("class", "entity"):          # a property or schema term links nothing
            linked = lkind = None
        if akind == "entity" and lkind == "class":    # roles swapped: the class is the anchor
            anchor, akind, linked, lkind = linked, lkind, anchor, akind
        elif akind == "entity" and not linked:        # an entity named as the anchor is what it links to
            anchor, akind, linked, lkind = None, None, anchor, akind
        if akind != "class":   # the first class with instances the search listed (exact labels first)
            fallbacks.append("anchor")
            anchor = next((kg.expand(t) for sec, n, t, _, dead in hits
                           if sec == "CLASSES" and n > 0 and not dead and kg.expand(t)), None)
        if linked == anchor:
            linked = lkind = None
        # a node that stands for a class names a concept, not an entity: a VoID class-partition node
        # ('Person', 'Place', 'Dataset') that SEARCH lists among the entities, or that a model chose
        class_labels = {kg.labels.get(c, "").lower() for c, n in (kg.ov or {}).get("classes", []) if n > 0}
        class_labels.discard("")

        def concept(iri) -> bool:
            if not iri:
                return False
            labs = [lab for _, _, t, lab, _ in hits if kg.expand(t) == iri]
            if not labs:
                kg.fetch_labels([iri])
                labs = [kg.labels.get(iri, "")]
            if any(lab and (lab.lower() in class_labels or _singular(lab.lower()) in class_labels) for lab in labs):
                return True
            try:                                  # a partition node of any dataset the store describes
                return bool(self.kgq.sparql(self.endpoint, "ASK { ?d <http://rdfs.org/ns/void#classPartition> "
                                                           "<%s> }" % iri, 30).get("boolean"))
            except Exception:                     # noqa: BLE001 -- no answer: judged by its label alone
                return False
        if lkind == "entity" and concept(linked):
            linked = lkind = None
        # the question's named entities, without the concept words a plan lists among them
        # ('researchers', 'ORCID'); for each, the entity SEARCH listed first, concepts left out
        pool = {f.lower() for t in (_strings(plan.get("concepts")) + _strings(plan.get("synonyms"))
                                    if isinstance(plan, dict) else [])
                for p in re.split(r"[,;/:]", t) for f in _concept_forms(p.strip())}
        pool.discard("")
        names = [n for n in names if not _concept_name(n, question, class_labels, pool)]
        name_ents = [e for e in dict.fromkeys(kg.expand(_named_entity(search, [n]) or "") for n in names)
                     if e and not concept(e)]
        named = name_ents[0] if name_ents else None

        def names_it(e: str) -> bool:
            """Whether the model's entity is the one the question names: SEARCH's first hit for a
            name, or a node with a label that the question gives in full while the plan wrote only
            part of it ('Norouzi' for 'Ebrahim Norouzi', 'Aachen' in 'RWTH Aachen')."""
            if e in name_ents:
                return True
            kg.fetch_labels([e])
            qlow = " ".join(question.lower().split())
            labs = {" ".join(lab.lower().split()) for _, _, t, lab, _ in hits if kg.expand(t) == e}
            labs.add(" ".join((kg.labels.get(e) or "").lower().split()))
            labs.discard("")
            low = [n.lower() for n in names]
            runs = [r.lower() for r in re.findall(r"[A-Z0-9][\w-]*(?:\s+[A-Z0-9][\w-]*)*", question)]
            longer = [r for r in runs for n in low if n in r and n != r]
            return (any(lab in qlow and any(n in lab and n != lab for n in low) for lab in labs)
                    or any(r in lab for r in longer for lab in labs))
        # the question names an entity: the answer links to it -- unless the model linked that
        # entity, or a node whose label the question gives in full -- rather than to a sub-node or
        # an unrelated hit the model picked ('ROR ID of ...' for FIZ Karlsruhe)
        if named and named != anchor and (not linked or (lkind == "entity" and not names_it(linked))):
            fallbacks.append("linked")
            linked, lkind = named, "entity"
        log("CHOOSE", f"anchor={anchor} linked={linked} ({lkind})", reply=reply[:400])

        # 3. CLASS profiles and PATHS (steps 3-4)
        sections = [("Search results for the question's words", search)]
        searched = {t.lower() for t in terms}             # what the evidence already holds:
        held: set[tuple] = set()                          # ("CLASS"|"DESCRIBE", iri), ("PATHS", a, b, hops)
        for role, iri in (("anchor", anchor), ("linked", linked if lkind == "class" else None)):
            if iri and explore_left():
                sections.append((f"Profile of the {role} class {kg.short(iri)}",
                                 tool("CLASS", self.kgq.cmd_class, kg.short(iri), cls=iri,
                                      sample=300, top=25, top_in=12, refresh=False)))
                held.add(("CLASS", iri))
        # the entity the answer links to, or else the one the question names: its IRI and its use
        entity = linked if lkind == "entity" else named if named and named != anchor else None

        if entity:                                        # one entity, one directive
            kg.fetch_labels([entity])
            sections.append(("The linked entity" if entity == linked else "The entity the question names",
                             f"{kg.term(entity)}\nWrite {kg.short(entity)} in the query where this entity's "
                             f"node goes (the subject or object of a triple); then no name FILTER is needed."))

        def describe(why: str) -> bool:
            """SKILL.md step 6: every triple around the entity, once, when a join misbehaves."""
            if not entity or ("DESCRIBE", entity) in held or not explore_left():
                return False
            obs = tool("DESCRIBE", self.kgq.cmd_describe, kg.short(entity), iri=entity, limit=60)
            lookups.append((f"Every triple around {kg.short(entity)} (DESCRIBE, because {why})",
                            _describe_bound(obs)))
            held.add(("DESCRIBE", entity))
            return True

        lookups: list[tuple[str, str]] = []
        if anchor and linked and explore_left():
            arg = f"{kg.short(anchor)} ; {kg.short(linked)}"
            paths, hops = tool("PATHS", self.kgq.cmd_paths, arg, a=anchor, b=linked, hops=2, top=8), 2
            if "no connection within" in paths and explore_left():
                paths, hops = tool("PATHS", self.kgq.cmd_paths, arg + " ; 3", a=anchor, b=linked, hops=3, top=8), 3
            var = f"?a: an instance of {kg.short(anchor)}" + (
                f", ?b: an instance of {kg.short(linked)}" if lkind == "class" else "")
            sections.append((f"Paths from {kg.short(anchor)} to {kg.short(linked)} ({var})", _paths_bound(paths)))
            held.add(("PATHS", anchor, linked, hops))
            if "no connection within" in paths and lkind == "entity":
                describe(f"PATHS found no connection within {hops} hops from a sample of {kg.short(anchor)} instances")
        ctx = self.context(question, context, exclude_example_ids, **retrieval)

        def lookup_keys(action: str, arg: str) -> list[tuple]:
            """What a lookup asks for, normalised: search texts in lower case; classes and
            entities as IRIs (labels resolved like the choose step); paths with their hops."""
            if action == "SEARCH":
                return [("SEARCH", p.strip().strip("\"'`").lower()) for p in re.split(r"[;|]", arg) if p.strip()]
            if action in ("CLASS", "DESCRIBE"):
                return [(action, self._pick(kg, arg, hits) or arg.strip().lower())]
            parts = [p.strip() for p in arg.split(";")]
            ends = [self._pick(kg, p, hits) or p.lower() for p in parts[:2]]
            return [("PATHS", *ends, 3 if len(parts) > 2 and parts[2] == "3" else 2)] if len(ends) == 2 else []

        def already_held(action: str, arg: str) -> bool:
            """Whether a lookup asks for evidence the prompt already holds."""
            ks = lookup_keys(action, arg)
            if not ks:
                return False
            if action == "SEARCH":
                return all(k[1] in searched for k in ks)
            if action == "PATHS":                          # held with at least as many hops
                _, a, b, n = ks[0]
                return any(("PATHS", a, b, h) in held for h in range(n, 4))
            return ks[0] in held

        def remember(action: str, arg: str) -> None:
            for k in lookup_keys(action, arg):
                if action == "SEARCH":
                    searched.add(k[1])
                else:
                    held.add(k)

        def evidence() -> str:
            body = "\n\n".join(f"== {t} ==\n{x.strip()}" for t, x in [*sections, *lookups] if x.strip())
            pfx = _prefix_lines(kg.prefixes, body + ctx)
            return body + (f"\n\n== Prefixes (declared for you when a query runs) ==\n{pfx}" if pfx else "")

        # 4. draft (step 5)
        system = G_SYSTEM_DRAFT.format(rules=_RULES)
        prompt = _draft_prompt(question, evidence(), ctx)
        reply = ask(system, prompt)
        query = _first_query(reply)
        if not query:
            fmt_errors += 1
            reply = ask(system, prompt + "\n\nReply with the query only, in one ```sparql block.")
            query = _first_query(reply)
        log("DRAFT", query=query, **({} if query else {"reply": reply[:400]}))

        # 5. RUN, then check: DONE, a corrected query, or one lookup (steps 5-6)
        attempts: list[tuple[str, str, int]] = []

        def run(q: str) -> None:
            obs = tool("RUN", self.kgq.cmd_run, "", q, file=None, query=q, max_rows=15,
                       timeout=120, final=False)
            rows = _run_rows(obs)
            notes = self._notes(kg, q, obs) if rows <= 0 else []
            if notes:
                trace[-1]["notes"] = notes
            attempts.append((q, obs + "".join("\nNOTE: " + n for n in notes), rows))

        if query:
            run(query)
        system = G_SYSTEM_CHECK.format(rules=_RULES)
        done, note, checks, free_refusals = False, "", 0, 0
        key = lambda x: _query_key(x, kg.prefixes)        # noqa: E731
        while attempts and checks < max_checks:
            checks += 1
            q, _, rows = attempts[-1]
            if rows == 0 and describe("the query returned nothing"):   # ran and matched nothing, not an error
                note = (f"The query returned nothing, so the evidence now also lists every triple around "
                        f"{kg.short(entity)}: the edge the question needs may be there.")
            reply = ask(system, _check_prompt(question, evidence(), ctx, attempts, note))
            note = ""
            # a revision is the last query in the reply that is new in this episode; a reply that
            # only quotes the current query is not one, and one that quotes an earlier attempt
            # either returns to it or (with DONE) mentions it in passing
            shown = _reply_queries(reply)
            others = [x for x in shown if key(x) != key(q)]
            fresh = [x for x in others if all(key(x) != key(a[0]) for a in attempts)]
            quoted = bool(shown) and not others
            new = (fresh or others)[-1] if others else ""
            earlier = None if fresh or not new else next(
                (a for a in attempts[:-1] if key(a[0]) == key(new)), None)
            if earlier:
                if _DONE.search(reply):                   # DONE, quoting an older attempt in passing
                    new, quoted = "", True
                else:                                     # back to an earlier attempt: no re-run
                    attempts.append(earlier)
                    log("CHECK", "revert", query=new)
                    continue
            if new:
                log("CHECK", "revise")
                run(new)
                continue
            action, arg, _ = parse_action(reply, tolerant=True)
            # a capitalised word that only the reading without a colon takes for a lookup
            # ('CLASS obo:X "organization": 145 instances fit' quoted from the evidence) does not
            # outweigh a DONE in the same reply
            if (action and _DONE.search(reply) and parse_action(reply)[0] is None
                    and _tool_call(_THINK.sub("", reply))[0] is None):
                action = None
            if action in ("SEARCH", "CLASS", "PATHS", "DESCRIBE"):
                # one lookup per reply: cut "SEARCH: x | CLASS: y | ..." at the second action
                arg = re.split(r"\s*\|\s*(?=(?:SEARCH|CLASS|PATHS|DESCRIBE)\b)", arg)[0].strip()
                title = f"Lookup {action}: {arg}"
                repeat = already_held(action, arg) or any(t == title for t, _ in lookups)
                if repeat or not explore_left():
                    if repeat and free_refusals < 2:      # the first two repeats cost no check
                        free_refusals += 1
                        checks -= 1
                    note = (f"The evidence above already holds {action}: {arg}. Use it: " if repeat else
                            "No lookups are left. ") + "reply DONE or with a corrected query."
                    log("CHECK", f"lookup refused: {'repeat' if repeat else 'budget'}", lookup=f"{action}: {arg}")
                    continue
                calls[action] += 1
                obs = self.act(action, arg, "", "all")
                log(action, arg, obs=obs)
                lookups.append((title, _bind_obs(action, obs)))
                remember(action, arg)
                note = f"The result of {action}: {arg} is now in the evidence. Correct the query, or reply DONE."
                continue
            if quoted or action == "FINAL" or _DONE.search(reply):
                if rows <= 0 and not pushbacks:   # SKILL.md: one empty result is not an answer
                    pushbacks += 1
                    note = ("You replied DONE, but the query returned no rows or failed: one empty "
                            "result is not an answer. Re-check the terms, edge directions and label "
                            "filters against the evidence, or look one up.")
                    log("CHECK", "done refused: empty")
                    continue
                done = True
                log("CHECK", "done")
                break
            fmt_errors += 1
            log("CHECK", "unparseable", reply=reply[:400])
            if rows > 0:
                break
            note = "Reply with DONE, one ```sparql block, or one lookup line."

        # the latest query that returned rows; the latest one if none did
        final = ""
        if attempts:
            with_rows = [a[0] for a in attempts if a[2] > 0]
            final = attempts[-1][0] if attempts[-1][2] > 0 or not with_rows else with_rows[-1]
        override = bool(done and attempts and final != attempts[-1][0])
        if self._transport_failures:
            raise EndpointUnavailable(f"{self._transport_failures} tool call(s) failed on the endpoint "
                                      f"(network/timeout/gateway); episode discarded; "
                                      f"last: {self._transport_last}")
        injected: list[str] = []
        if final:
            final, injected = self.kgq.inject_prefixes(final, self.kgq.KG(self.endpoint).prefixes)
        return {
            "question": question,
            "sparql": final,
            "validation": validate_sparql(final) if final else {"ok": False, "issues": ["no query"],
                                                                 "unknown_iris": []},
            "steps": n_llm, "tool_calls": dict(calls), "format_errors": fmt_errors,
            "forced_final": not done, "prefixes_injected": injected,
            "method": "guided", "gate_pushbacks": pushbacks, "fallbacks": fallbacks, "checks": checks,
            "free_refusals": free_refusals, "final_override": override,
            "partial_observations": self._partial_served, "slow_queries": self._slow_queries,
            "slow_retry_seconds": round(self._slow_retry_seconds, 1),
            "usage": {"input_tokens": usage.get("input_tokens", 0),
                      "output_tokens": usage.get("output_tokens", 0),
                      **{k: v for k, v in usage.items() if k not in ("input_tokens", "output_tokens")}},
            "trace": trace,
        }
