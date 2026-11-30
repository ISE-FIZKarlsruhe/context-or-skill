#!/usr/bin/env python3
"""
fetch_ontology_graphs.py — Dump the ontology graphs the live endpoint SERVES into
one Turtle file, so the term index matches the deployed KG exactly.

The MatWerk KG store loads its ontologies as named graphs next to the data
(e.g. .../matwerk/mwo/3.0.2, .../ontology/nfdicore-extension/3.0.5,
.../matwerk/bfo-2020-without-some-all-times). Building the FAISS term index from
those graphs — instead of a separately downloaded MWO release — keeps retrieval
in step with the classes and properties the instances actually use (v2.2.1 moved
publications to IAO_0000311, data collections to IAO_0001000, ...).

Usage:
    python scripts/fetch_ontology_graphs.py                       # auto-detect graphs
    python scripts/fetch_ontology_graphs.py --graph <IRI> --graph <IRI> --out data/ontology/ontology.ttl
Then rebuild the terms + FAISS index (scripts/rebuild_indexes.sh does all three steps).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENDPOINT = "https://nfdi.fiz-karlsruhe.de/matwerk/sparql"
# Named graphs that hold ontologies rather than instance data.
# live store: one graph per ontology (mwo/3.0.2, nfdicore-extension/3.0.5, bfo-2020-...);
# pinned snapshot (kg_snapshot.py fetch): all of them in one graph .../matwerk/ontologies
ONTOLOGY_GRAPH = re.compile(r"/(mwo|nfdicore[\w-]*|bfo[\w-]*|pmd[\w-]*|ontologies)(/|$)", re.IGNORECASE)


def _get(endpoint: str, query: str, accept: str) -> httpx.Response:
    with httpx.Client(timeout=300.0, follow_redirects=True) as client:
        r = client.get(endpoint, params={"query": query}, headers={"Accept": accept})
        r.raise_for_status()
        return r


def list_graphs(endpoint: str) -> list[str]:
    q = "SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }"
    data = _get(endpoint, q, "application/sparql-results+json").json()
    return [b["g"]["value"] for b in data["results"]["bindings"]]


def _term(b: dict):
    from rdflib import BNode, Literal, URIRef
    if b["type"] == "uri":
        return URIRef(b["value"])
    if b["type"] == "bnode":
        return BNode(b["value"])
    return Literal(b["value"], lang=b.get("xml:lang"),
                   datatype=URIRef(b["datatype"]) if b.get("datatype") else None)


def graph_triples(endpoint: str, graph: str, page: int = 10000):
    """All triples of one named graph, via paged SELECT.

    Not CONSTRUCT: the MatWerk KG endpoint answers `CONSTRUCT ... GRAPH <g>` with the
    same document for every <g>, while SELECT over the same graph is correct.
    """
    from rdflib import Graph
    g, offset = Graph(), 0
    while True:
        q = ("SELECT ?s ?p ?o WHERE { GRAPH <%s> { ?s ?p ?o } } ORDER BY ?s ?p ?o LIMIT %d OFFSET %d"
             % (graph, page, offset))
        rows = _get(endpoint, q, "application/sparql-results+json").json()["results"]["bindings"]
        for b in rows:
            g.add((_term(b["s"]), _term(b["p"]), _term(b["o"])))
        if len(rows) < page:
            return g
        offset += page


def main() -> int:
    ap = argparse.ArgumentParser(description="Dump the endpoint's ontology graphs to Turtle.")
    ap.add_argument("--endpoint", default=os.getenv("SPARQL_ENDPOINT", DEFAULT_ENDPOINT))
    ap.add_argument("--graph", action="append", default=[], help="graph IRI (repeatable); default: auto-detect")
    ap.add_argument("--out", default="data/ontology/ontology.ttl")
    args = ap.parse_args()

    graphs = args.graph or [g for g in list_graphs(args.endpoint) if ONTOLOGY_GRAPH.search(g)]
    if not graphs:
        sys.exit("no ontology graphs found - pass --graph <IRI>")
    out = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    from rdflib import Graph
    merged = Graph()
    for g in graphs:
        part = graph_triples(args.endpoint, g)
        print(f"  {g}: {len(part):,} triples")
        merged += part
    merged.serialize(destination=str(out), format="turtle")
    (out.parent / "ontology_graphs.json").write_text(
        json.dumps({"endpoint": args.endpoint, "graphs": graphs}, indent=2), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB) from {len(graphs)} graphs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
