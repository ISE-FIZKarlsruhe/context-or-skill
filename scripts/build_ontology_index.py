#!/usr/bin/env python3
"""
Build ontology_terms.json from an ontology TTL file.

Goal:
- parse MWO ontology.ttl / mwo.ttl with RDFLib
- extract classes and properties
- collect labels, comments/definitions, domains, ranges, superterms
- emit embedding-ready JSON for ontology-aware RAG

Usage:
    python scripts/build_ontology_index.py \
      --ttl data/ontology/ontology.ttl \
      --output data/ontology/ontology_terms.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Set

from rdflib import Graph, URIRef, RDF, RDFS, OWL, Namespace
from rdflib.namespace import SKOS

OBO = Namespace("http://purl.obolibrary.org/obo/")
IAO_0000115 = URIRef(OBO["IAO_0000115"])  # textual definition
IAO_0000118 = URIRef(OBO["IAO_0000118"])  # alternative label


CLASS_TYPES = {
    OWL.Class,
    RDFS.Class,
}

PROPERTY_TYPES = {
    RDF.Property,
    OWL.ObjectProperty,
    OWL.DatatypeProperty,
    OWL.AnnotationProperty,
}


def literal_values(g: Graph, s: URIRef, p: URIRef) -> List[str]:
    vals = []
    for o in g.objects(s, p):
        text = str(o).strip()
        if text:
            vals.append(text)
    # preserve order, remove duplicates
    out = []
    seen = set()
    for v in vals:
        if v not in seen:
            out.append(v)
            seen.add(v)
    return out


def uri_values(g: Graph, s: URIRef, p: URIRef) -> List[str]:
    vals = []
    for o in g.objects(s, p):
        if isinstance(o, URIRef):
            vals.append(str(o))
    out = []
    seen = set()
    for v in vals:
        if v not in seen:
            out.append(v)
            seen.add(v)
    return out


def local_name(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[-1]
    return iri.rstrip("/").rsplit("/", 1)[-1]


def best_label(g: Graph, term: URIRef) -> str:
    labels = literal_values(g, term, RDFS.label)
    if labels:
        return labels[0]
    return local_name(str(term))


def alt_labels(g: Graph, term: URIRef) -> List[str]:
    vals = []
    vals.extend(literal_values(g, term, SKOS.altLabel))
    vals.extend(literal_values(g, term, IAO_0000118))
    out = []
    seen = set()
    for v in vals:
        if v not in seen:
            out.append(v)
            seen.add(v)
    return out


def best_definition(g: Graph, term: URIRef) -> str:
    candidates = []
    candidates.extend(literal_values(g, term, IAO_0000115))
    candidates.extend(literal_values(g, term, SKOS.definition))
    candidates.extend(literal_values(g, term, RDFS.comment))
    return candidates[0] if candidates else ""


def compact_uri(g: Graph, iri: str) -> str:
    try:
        return g.namespace_manager.normalizeUri(URIRef(iri))
    except Exception:
        return iri


def detect_kind(g: Graph, term: URIRef) -> Optional[str]:
    types = set(g.objects(term, RDF.type))

    if any(t in CLASS_TYPES for t in types):
        return "class"

    if OWL.ObjectProperty in types:
        return "object_property"
    if OWL.DatatypeProperty in types:
        return "datatype_property"
    if OWL.AnnotationProperty in types:
        return "annotation_property"
    if RDF.Property in types:
        return "property"

    return None


def build_embedding_text(record: Dict) -> str:
    parts = [
        f"label: {record['label']}",
        f"kind: {record['kind']}",
        f"curie: {record['curie']}",
    ]

    if record.get("alt_labels"):
        parts.append("alt_labels: " + ", ".join(record["alt_labels"]))
    if record.get("definition"):
        parts.append("definition: " + record["definition"])
    if record.get("domains"):
        parts.append("domains: " + ", ".join(record["domains"]))
    if record.get("ranges"):
        parts.append("ranges: " + ", ".join(record["ranges"]))
    if record.get("subclass_of"):
        parts.append("subclass_of: " + ", ".join(record["subclass_of"]))
    if record.get("subproperty_of"):
        parts.append("subproperty_of: " + ", ".join(record["subproperty_of"]))

    return "\n".join(parts)


def collect_candidate_terms(g: Graph) -> Set[URIRef]:
    terms: Set[URIRef] = set()

    for s, _, o in g.triples((None, RDF.type, None)):
        if isinstance(s, URIRef):
            if o in CLASS_TYPES or o in PROPERTY_TYPES:
                terms.add(s)

    # also collect subjects that have label/comment/domain/range/subClassOf/subPropertyOf
    structural_preds = [
        RDFS.label,
        RDFS.comment,
        RDFS.domain,
        RDFS.range,
        RDFS.subClassOf,
        RDFS.subPropertyOf,
        IAO_0000115,
        SKOS.definition,
    ]
    for p in structural_preds:
        for s, _, _ in g.triples((None, p, None)):
            if isinstance(s, URIRef):
                terms.add(s)

    return terms


def build_records(g: Graph) -> List[Dict]:
    records = []

    for term in sorted(collect_candidate_terms(g), key=str):
        iri = str(term)
        kind = detect_kind(g, term)
        if kind is None:
            # skip anonymous / unsupported terms
            continue

        record = {
            "iri": iri,
            "curie": compact_uri(g, iri),
            "label": best_label(g, term),
            "alt_labels": alt_labels(g, term),
            "definition": best_definition(g, term),
            "kind": kind,
            "domains": [compact_uri(g, x) for x in uri_values(g, term, RDFS.domain)],
            "ranges": [compact_uri(g, x) for x in uri_values(g, term, RDFS.range)],
            "subclass_of": [compact_uri(g, x) for x in uri_values(g, term, RDFS.subClassOf)],
            "subproperty_of": [compact_uri(g, x) for x in uri_values(g, term, RDFS.subPropertyOf)],
        }
        record["embedding_text"] = build_embedding_text(record)
        records.append(record)

    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Build ontology_terms.json from TTL")
    parser.add_argument("--ttl", required=True, help="Path to ontology TTL file")
    parser.add_argument("--output", required=True, help="Path to output ontology_terms.json")
    args = parser.parse_args()

    ttl_path = Path(args.ttl)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    g = Graph()
    g.parse(ttl_path, format="turtle")

    records = build_records(g)

    with out_path.open("w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Wrote {len(records)} ontology records to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())