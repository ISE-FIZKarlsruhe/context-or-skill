#!/usr/bin/env python3
"""
query_text.py — what prepare_matwerk.py derives from a SPARQL query: its classes, properties,
variables and pattern depth (`structure`), the labels of its IRIs on the endpoint (`labels`), and
the text that retrieval embeds for an example (`embedding_text`: the question, the labels of the
classes and properties its query uses, and its variables).
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.sparql import run_query  # noqa: E402

PREFIXES = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
}
RDF_TYPE = PREFIXES["rdf"] + "type"

_IRI = re.compile(r"<([^<>\s]+)>")
_VAR = re.compile(r"[?$]([A-Za-z_]\w*)")


# ── query structure, for the pool's embedding text and hop counts ─────────────
def structure(query: str) -> dict:
    """Classes, predicates, variables and number of triple patterns of a query (rdflib's
    parser; a regex fallback if it cannot parse the query)."""
    try:
        from rdflib.plugins.sparql import prepareQuery
        from rdflib.term import URIRef, Variable
        alg = prepareQuery(query).algebra
        triples = []

        def walk(node):              # rdflib's CompValue is a dict whose .get/[] resolve values
            if isinstance(node, dict):
                if "triples" in node:
                    triples.extend(dict.__getitem__(node, "triples") or [])
                for v in dict.values(node):
                    walk(v)
            elif isinstance(node, (list, tuple)):
                for v in node:
                    walk(v)
        walk(alg)
        cls = [str(o) for s, p, o in triples if str(p) == RDF_TYPE and isinstance(o, URIRef)]
        prd = [str(p) for s, p, o in triples if isinstance(p, URIRef) and str(p) != RDF_TYPE]
        var = sorted({str(t) for tr in triples for t in tr if isinstance(t, Variable)})
        return {"classes": list(dict.fromkeys(cls)), "predicates": list(dict.fromkeys(prd)),
                "variables": var, "patterns": len(triples), "depth": _depth(triples)}
    except Exception:
        body = re.sub(r"(?im)^\s*PREFIX\s+[\w-]*\s*:\s*<[^>]*>\s*", "", query)
        iris = list(dict.fromkeys(_IRI.findall(body)))
        return {"classes": [], "predicates": iris, "variables": sorted(set(_VAR.findall(body))),
                "patterns": body.count(" .") + 1, "depth": None}


def _depth(triples) -> int:
    """Longest shortest path between two nodes of the query's graph pattern, over its non-type
    edges (a label is one hop): how long the chain is that the query walks."""
    adj = collections.defaultdict(set)
    for s, p, o in triples:
        if str(p) != RDF_TYPE:
            adj[str(s)].add(str(o))
            adj[str(o)].add(str(s))
    best = 0
    for start in adj:
        dist, frontier = {start: 0}, [start]
        while frontier:
            nxt = []
            for u in frontier:
                for v in adj[u]:
                    if v not in dist:
                        dist[v] = dist[u] + 1
                        nxt.append(v)
            frontier = nxt
        best = max(best, max(dist.values()))
    return best


def labels(endpoint: str, iris: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for i in range(0, len(iris), 50):
        vals = " ".join(f"<{x}>" for x in iris[i:i + 50])
        q = (f"SELECT ?x (SAMPLE(?l) AS ?label) WHERE {{ VALUES ?x {{ {vals} }} "
             f"?x <{PREFIXES['rdfs']}label> ?l FILTER(LANG(?l) = '' || LANGMATCHES(LANG(?l), 'en')) }} GROUP BY ?x")
        got, kind, _ = run_query(endpoint, q)
        for b in got or []:
            out[b["x"]["value"]] = b["label"]["value"]
    return out


def local(iri: str) -> str:
    return re.split(r"[#/]", iri.rstrip("/#"))[-1]


def embedding_text(rec: dict, st: dict, lab: dict) -> str:
    def name(iri):
        return f"{lab.get(iri, '')} {local(iri)}".strip()
    return "\n".join([
        f"question: {rec['question']}",
        "classes: " + (", ".join(name(c) for c in st["classes"]) or "none"),
        "properties: " + (", ".join(name(p) for p in st["predicates"]) or "none"),
        "variables: " + ", ".join(f"?{v}" for v in st["variables"]),
    ])
