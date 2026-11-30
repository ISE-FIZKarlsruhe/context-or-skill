#!/usr/bin/env python3
"""
gold_hops.py — hop depth of a gold SPARQL query, computed from its graph pattern.

Definition (used for the `hop_depth` field of data/benchmark/*.json from KG release
v2.2.1 on): build the query's join graph — one edge per triple pattern whose
predicate is not rdf:type (labels and value properties count; a property path counts
as one edge) — and take the largest shortest-path distance from the ANCHOR, the
subject of the query's first rdf:type pattern, to any variable or constant the
pattern mentions. A query with no edge beyond the type test (e.g. COUNT of a class)
has depth 1.

    ?person a :Person ; rdfs:label ?l .                      -> 1
    ?person :memberOf ?org . ?org rdfs:label ?orgLabel .     -> 2
    ?f :outputOf ?proc . ?proc :hasParticipant ?org .
       ?org rdfs:label ?orgLabel .                           -> 3

Usage: python scripts/gold_hops.py data/benchmark/matwerk-kg.json  (prints id -> depth)
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict, deque

from rdflib import RDF, Variable
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.parserutils import CompValue


def _triples(node, out):
    """All triple patterns of a query algebra, in syntactic order."""
    if isinstance(node, CompValue):
        if node.name == "BGP":
            out.extend(node.get("triples") or [])
        for v in node.values():
            _triples(v, out)
    elif isinstance(node, (list, tuple)):
        for v in node:
            _triples(v, out)
    return out


def _expand_prefixes(sparql: str) -> str:
    """Write prefixed names out as <IRI>s. rdflib keeps one prefix per namespace, so a
    query declaring two prefixes for the same IRI (ro: and obi: for obo/) fails to parse."""
    decl = re.compile(r"(?im)^\s*PREFIX\s+([A-Za-z][\w-]*)?:\s*<([^>]*)>\s*$")
    ns = {p or "": iri for p, iri in decl.findall(sparql)}
    body = decl.sub("", sparql)
    # leave IRIs and string literals alone
    parts = re.split(r"(<[^<>\s]*>|\"[^\"\n]*\"|'[^'\n]*')", body)
    for i in range(0, len(parts), 2):
        # the local name may be empty: the example set binds prefixes to whole class
        # IRIs and writes `?x a nfdicore_dataset: .`
        parts[i] = re.sub(r"(?<![\w:#?<-])([A-Za-z][\w-]*)?:([A-Za-z0-9_][\w-]*(?:\.[\w-]+)*)?",
                          lambda m: f"<{ns[m.group(1) or '']}{m.group(2) or ''}>"
                          if (m.group(1) or "") in ns else m.group(0), parts[i])
    return "".join(parts)


_FIRST_TYPED = re.compile(r"(\?\w+)\s+(?:a|<http://www\.w3\.org/1999/02/22-rdf-syntax-ns#type>)\s")


def hop_depth(sparql: str) -> int:
    expanded = _expand_prefixes(sparql)
    triples = _triples(prepareQuery(expanded).algebra, [])
    # The anchor is the first typed variable IN THE QUERY TEXT: rdflib's algebra re-sorts the
    # triples of each BGP, so their order there is not the author's.
    m = _FIRST_TYPED.search(expanded[expanded.find("{"):])
    typed = [s for s, p, _ in triples if p == RDF.type]
    if not (m or typed):
        return 1
    anchor = Variable(m.group(1)[1:]) if m else typed[0]
    graph = defaultdict(set)
    for s, p, o in triples:
        if p == RDF.type:
            continue
        graph[s].add(o)
        graph[o].add(s)
    dist, todo = {anchor: 0}, deque([anchor])
    while todo:
        n = todo.popleft()
        for m in graph[n]:
            if m not in dist:
                dist[m] = dist[n] + 1
                todo.append(m)
    return max(1, max(dist.values()))


if __name__ == "__main__":
    for path in sys.argv[1:]:
        for q in json.load(open(path, encoding="utf-8")):
            gold = q.get("gold_sparql") or q.get("sparql") or ""
            print(f"{q['id'][:60]:60} {hop_depth(gold) if gold else '-'}")
