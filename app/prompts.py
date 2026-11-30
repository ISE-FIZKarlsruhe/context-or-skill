from __future__ import annotations

import os

# The schema the knowledge graph is grounded in, as the single-pass system prompt names it.
# Default: the MatWerk KG wording of every earlier run; the cross-KG runs set it per graph
# (scripts/crosskg/kg_env.sh), e.g. "the ORKG research-contribution schema (ORKG)".
KG_SCHEMA_NAME = os.getenv("KG_SCHEMA_NAME", "the MatWerk Ontology (MWO)")
KG_NAME = os.getenv("KG_NAME", "the MatWerk knowledge graph")

# ── Initial generation ────────────────────────────��────────────────────────────

SYSTEM_PROMPT = f"""\
You translate natural-language questions into SPARQL for a knowledge graph grounded
in {KG_SCHEMA_NAME}.

STRICT RULES — follow every one without exception:
1. Return a read-only SELECT or ASK query only. No CONSTRUCT, DESCRIBE, UPDATE, DELETE,
   INSERT, LOAD, CLEAR, CREATE, DROP, COPY, MOVE, ADD, or SERVICE.
2. Use ONLY the prefixes, classes, and properties listed in "Retrieved ontology context"
   and "Properties found in the live graph" below. Do NOT invent new namespaces or
   predicates that are not listed there.
3. Standard namespaces (rdfs:, rdf:, owl:, xsd:, skos:) are always allowed.
4. Prefer adapting a retrieved example over inventing new graph patterns.
5. When uncertain about a predicate, use rdfs:label with FILTER/CONTAINS as a fallback
   rather than guessing a property name.
6. Add LIMIT unless the query is ASK or already constrained.
7. Return raw SPARQL only — no markdown fences, no explanation.
"""

# Answer-shape rules shared by every EVALUATED method — the RGVC prompts when
# DEFAULT_LIMIT=0 (the evaluation default) and the tool-using agent (app/agent.py) — so a
# difference between methods is never a difference in output instructions. With
# DEFAULT_LIMIT > 0 (the interactive app) the original prompt and its LIMIT rule apply.
ANSWER_RULES = """\
The final query must:
- SELECT the variables that answer the question and no unrelated columns; for "how many",
  one COUNT(DISTINCT ...);
- use DISTINCT, and no LIMIT when the question asks for all of something;
- declare every prefix it uses."""


# SPARQL syntax rules of the cross-KG study (PROMPT_STYLE=v2), from the error analysis of its first
# run (6 open models x 3 graphs): 12-53% of single-pass queries did not parse (infix CONTAINS,
# LOWER, UNION between two SELECTs, ORDER BY an unaliased aggregate, '/' in prefixed names,
# undeclared prefixes, prose). Shared by the single pass and the agents (app/agent.py), so the
# methods differ in who controls the steps, not in the rules they are given.
SPARQL_RULES = """\
Write SPARQL 1.1 that a strict parser accepts:
- exactly one SELECT query; alternatives go inside WHERE as { ... } UNION { ... };
- functions take their arguments in parentheses: CONTAINS(a, "b"), REGEX(a, "b", "i"), LCASE(a),
  STR(a); there is no LOWER() and no infix CONTAINS;
- an aggregate needs GROUP BY over the other selected variables; to order by a count, name it:
  (COUNT(DISTINCT ?y) AS ?n) ... GROUP BY ?x ORDER BY DESC(?n);
- a prefixed name has no '/' in its local part; otherwise write the full IRI in <...>;
- read-only: no INSERT, DELETE, LOAD, CLEAR, CREATE, DROP or SERVICE."""

# The single-pass prompt of the cross-KG study (PROMPT_STYLE=v2, set by scripts/crosskg/run.sh):
# SPARQL_RULES, plus how to use the context and how to find a named entity (in the first run,
# named entities were looked up by exact label or by a made-up IRI copied from the examples'
# style; on dblp exact title/label matches reached F1 1-2, a CONTAINS on the label 18-22). Every
# rule is about SPARQL or about using the context; none names a class, property or entity of a
# graph. The entity example is a made-up name, not a placeholder: small models copied the
# placeholder text "lower-case words from the question" into their queries.
SYSTEM_PROMPT_V2 = f"""\
You write one SPARQL query that answers a question over {KG_NAME}, whose classes and
properties come from {KG_SCHEMA_NAME}.

Use the context the task gives you:
- Schema elements: classes and properties with their IRIs. Use these (and the standard rdf:,
  rdfs:, owl:, xsd:, skos: terms); do not invent predicates or namespaces.
- Example queries answer other questions over the same graph: copy their graph patterns and
  change only what this question changes. Entity IRIs in the examples belong to OTHER entities:
  never copy one, and never guess an entity IRI.
- Graph patterns show how instances of a class are described; values often sit on an
  intermediate node (?x <p> ?node . ?node rdfs:label ?value).

Find an entity the question names by its label, never by a guessed IRI. For a question about
"Jane Doe":
  ?x rdfs:label ?name . FILTER(CONTAINS(LCASE(STR(?name)), "jane doe"))
(where the context shows that names or titles sit on another property or node, filter on that one).

{SPARQL_RULES}
{ANSWER_RULES}
Return the query only: no explanation, no markdown fences."""


def system_prompt(default_limit: int) -> str:
    """SYSTEM_PROMPT, or (default_limit <= 0) its evaluation variant: rule 6 (add LIMIT)
    replaced by the shared ANSWER_RULES. PROMPT_STYLE=v2 selects the cross-KG prompt."""
    if os.getenv("PROMPT_STYLE", "").lower() == "v2":
        return SYSTEM_PROMPT_V2 + "\n"
    if default_limit > 0:
        return SYSTEM_PROMPT
    rules = [ln for ln in SYSTEM_PROMPT.splitlines() if not ln.startswith("6. Add LIMIT")]
    text = "\n".join(rules).replace("7. Return raw SPARQL", "6. Return raw SPARQL")
    return f"{text}\n{ANSWER_RULES}\n"


def _limit_line(default_limit: int) -> str:
    return (f"Add LIMIT {default_limit} unless the query is ASK or already has a limit.\n"
            if default_limit > 0 else "")


def _term_block(terms: list[dict]) -> str:
    lines = []
    for t in terms:
        line = (
            f"  [{t['kind']}] {t['label']}"
            f" | IRI: <{t['iri']}>"
            f" | curie: {t.get('curie', '')}"
        )
        if t.get("definition"):
            line += f" | def: {t['definition'][:120]}"
        lines.append(line)
    return "\n".join(lines) if lines else "  (none retrieved)"


_PATTERN_PREFIXES = {
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "obo": "http://purl.obolibrary.org/obo/",
    "nfdi": "https://nfdi.fiz-karlsruhe.de/ontology/",
    "mwo": "http://purls.helmholtz-metadaten.de/mwo/",
    "pmdco": "https://w3id.org/pmd/co/",
    "swo": "http://www.ebi.ac.uk/swo/",
}


def _odp_block(patterns: list[dict]) -> str:
    if not patterns:
        return ""
    if any(p.get("paths") for p in patterns):
        # the KG maintainers' modelling patterns (scripts/build_matwerk_patterns.py): one block
        # per entity type, every column as a triple pattern with its coverage on the graph
        used = {m for p in patterns for m in _PATTERN_PREFIXES
                if f"{m}:" in p.get("sparql_template", "")}
        lines = ["Graph patterns of the knowledge graph's maintainers: how an instance of each class is",
                 "described (one line per attribute; the share of instances that have it in brackets).",
                 "Values often sit on an intermediate node. Prefixes:"]
        lines += [f"  PREFIX {m}: <{_PATTERN_PREFIXES[m]}>" for m in sorted(used)]
        for p in patterns:
            lines.append(f"\n  [{p['class_label']}] {p['pattern_name']}")
            for tl in p.get("sparql_template", "").splitlines():
                lines.append(f"    {tl}")
        return "\n".join(lines)
    lines = [
        "Empirical graph patterns (ODPs) — CRITICAL: these are the paths the instances of these classes",
        "actually use in the live graph (often via an intermediate node). Use the exact paths below; do not",
        "invent predicates like 'worksAt' or 'affiliation':",
    ]
    for p in patterns:
        freq = p.get("frequency_pct", "")
        note = f" [{freq} of instances]" if freq and freq != "0.0%" else ""
        lines.append(f"\n  [{p['class_label']}] {p['pattern_name']}{note}")
        tmpl = p.get("sparql_template", "").strip()
        if tmpl:
            lines.append("  Template:")
            for tl in tmpl.splitlines():
                lines.append(f"    {tl}")
    return "\n".join(lines)


def _prop_block(props: list[dict]) -> str:
    if not props:
        return ""
    lines = ["Properties found in the live graph (REAL predicates — prefer these):"]
    for p in props[:30]:
        lines.append(f"  <{p['iri']}> ({p['label']})")
    return "\n".join(lines)


def _example_block(examples: list[dict]) -> str:
    if not examples:
        return ""
    parts = []
    for e in examples:
        parts.append(f"  Q: {e['question']}\n  SPARQL:\n{e['sparql']}")
    return "\n\n".join(parts)


def build_generation_prompt(
    question: str,
    ontology_terms: list[dict],
    examples: list[dict],
    default_limit: int,
    discovered_props: list[dict] | None = None,
    odp_patterns: list[dict] | None = None,
) -> str:
    prop_section = _prop_block(discovered_props or [])
    odp_section  = _odp_block(odp_patterns or [])
    if os.getenv("PROMPT_STYLE", "").lower() == "v2":
        # only the blocks this configuration has (S0 gets the question alone)
        parts = [f"Question:\n{question}"]
        if ontology_terms:
            parts.append("Schema elements (classes and properties of the graph, retrieved for this "
                         f"question):\n{_term_block(ontology_terms)}")
        if prop_section:
            parts.append(prop_section)
        if odp_section:
            parts.append(odp_section)
        if examples:
            parts.append("Example queries for other questions over the same graph (adapt their "
                         f"patterns; their entity IRIs are for other entities):\n{_example_block(examples)}")
        parts.append(f"Write one SPARQL query that answers the question.\n{_limit_line(default_limit)}"
                     "Return the query only.")
        return "\n\n".join(parts) + "\n"
    return f"""\
User question:
{question}

Retrieved ontology context (ONLY use IRIs from this list plus standard namespaces):
{_term_block(ontology_terms)}

{prop_section}

{odp_section}

Retrieved example queries (adapt these patterns instead of inventing new ones):
{_example_block(examples)}

Generate one SPARQL query that answers the user question.
{_limit_line(default_limit)}Return raw SPARQL only.
"""


# ── Self-correction ────────────────────────────────��────────────────────────���──

CORRECTION_SYSTEM_PROMPT = f"""\
You are fixing a SPARQL query that failed validation because it used namespaces or
predicates that do not exist in {KG_NAME}.

STRICT RULES:
1. Use ONLY the IRIs listed in "Available ontology terms" and "Properties found in the
   live graph". Do NOT re-use any IRI from "Hallucinated / unknown IRIs".
2. Standard namespaces (rdfs:, rdf:, owl:, xsd:, skos:) are always allowed.
3. If the needed relationship is not in the provided terms, express it with
   rdfs:label + FILTER/CONTAINS as a fallback — do not guess predicate names.
4. Return raw SPARQL only — no markdown fences, no explanation.
"""


def build_correction_prompt(
    question: str,
    failed_query: str,
    issues: list[str],
    unknown_iris: list[str],
    correction_terms: list[dict],
    discovered_props: list[dict],
    default_limit: int,
    odp_patterns: list[dict] | None = None,
) -> str:
    issues_text = "\n".join(f"  - {i}" for i in issues)
    unknown_text = "\n".join(f"  - {u}" for u in unknown_iris) or "  (none listed)"
    prop_section = _prop_block(discovered_props)
    odp_section  = _odp_block(odp_patterns or [])

    return f"""\
User question:
{question}

Your previous (invalid) query:
{failed_query}

Validation errors:
{issues_text}

Hallucinated / unknown IRIs (DO NOT use these):
{unknown_text}

Available ontology terms (ONLY use IRIs from this list plus standard namespaces):
{_term_block(correction_terms)}

{prop_section}

{odp_section}

Rewrite the SPARQL query to fix all validation errors.
{_limit_line(default_limit)}Return raw SPARQL only.
"""


# ── Results summarisation ────────────────────────────��─────────────────────────

RESULTS_PROMPT = """\
You are given a user question, the SPARQL query that was executed, and the JSON
response from the endpoint.
Summarise the results faithfully in plain English (3–6 sentences).
If there are zero bindings, say so clearly and suggest what the user might try instead.
"""
