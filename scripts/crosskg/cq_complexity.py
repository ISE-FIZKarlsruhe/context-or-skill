"""
cq_complexity.py — the complexity class of a competency question, from its gold query.

    aggregation  the query counts, groups, or orders and cuts (COUNT, GROUP BY, ORDER BY + LIMIT)
    one-hop      the answer is one edge from the entity the question names
    two-hop      two edges (typically the value sits on an intermediate value node)
    multi-hop    three or more edges, e.g. a name on a value node and the answer on another entity

The entity the question names is the node whose label (or value) the query filters on; the answer
is a projected variable (for a count, the counted variable). Hops are counted over the query's
non-type edges; a question without such a filter counts from the nearest node of the pattern.
"""
from __future__ import annotations

import collections
import re

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


def _triples(query: str):
    from rdflib.plugins.sparql import prepareQuery
    alg = prepareQuery(query).algebra
    out = []

    def walk(node):
        if isinstance(node, dict):
            if "triples" in node:
                out.extend(dict.__getitem__(node, "triples") or [])
            for v in dict.values(node):
                walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)
    walk(alg)
    return out


def complexity(query: str) -> dict:
    try:
        return _complexity(query)
    except Exception:                       # a query rdflib cannot parse: no class
        return {"category": "unknown", "hops": None, "aggregate": None}


def _complexity(query: str) -> dict:
    body = re.sub(r"(?im)^\s*PREFIX\s+[\w-]*\s*:\s*<[^>]*>\s*", "", query)
    aggregate = bool(re.search(r"\bCOUNT\s*\(|\bGROUP\s+BY\b|\bORDER\s+BY\b[^}]*\bLIMIT\b", body, re.I))
    triples = [(str(t[0]), str(t[1]), str(t[2])) for t in _triples(query)
               if len(t) == 3 and str(t[1]) != RDF_TYPE]
    # filtered variables: the label/value of the named entity
    filt = set()
    for f in re.findall(r"FILTER\s*\((.*?)\)\s*(?=[?}]|FILTER|$)", body, re.S | re.I):
        if '"' in f or "'" in f:
            filt |= {"?" + v for v in re.findall(r"\?(\w+)", f)}
    # rdflib prints variables without '?'; normalise both sides
    norm = lambda x: x if x.startswith("?") else ("?" + x if re.fullmatch(r"\w+", x) else x)  # noqa: E731
    adj2 = collections.defaultdict(set)
    for s, _, o in triples:
        adj2[norm(s)].add(norm(o))
        adj2[norm(o)].add(norm(s))
    anchors = {norm(s) for s, _, o in triples if norm(o) in filt}
    m = re.search(r"SELECT\s+(?:DISTINCT\s+)?(.*?)\s+WHERE", body, re.S | re.I)
    head = m.group(1) if m else ""
    counted = re.findall(r"COUNT\s*\(\s*(?:DISTINCT\s+)?(\?\w+)", head, re.I)
    answers = set(counted) or {v for v in re.findall(r"\?\w+", re.sub(r"\(.*?\bAS\b\s*\?\w+\)", "", head))}
    for alias, _inner in re.findall(r"\(\s*STR\s*\(\s*(\?\w+)\s*\)\s+AS\s+(\?\w+)\s*\)", head, re.I):
        answers.add(alias)
    hops = 0
    starts = anchors or set(list(adj2)[:1])
    for a in starts:
        dist, frontier = {a: 0}, [a]
        while frontier:
            nxt = []
            for u in frontier:
                for v in adj2[u]:
                    if v not in dist:
                        dist[v] = dist[u] + 1
                        nxt.append(v)
            frontier = nxt
        found = [dist[x] for x in answers if x in dist]
        if found:
            hops = max(hops, min(found))
    if aggregate:
        cat = "aggregation"
    elif hops <= 1:
        cat = "one-hop"
    elif hops == 2:
        cat = "two-hop"
    else:
        cat = "multi-hop"
    return {"category": cat, "hops": hops, "aggregate": aggregate}
