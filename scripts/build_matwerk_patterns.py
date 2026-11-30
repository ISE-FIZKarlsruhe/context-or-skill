#!/usr/bin/env python3
"""
build_matwerk_patterns.py — the MatWerk template catalog from the KG maintainers' published
modelling patterns (the `docs/patterns` pages of the NFDI-MatWerk KG repository), not mined and not
written by us.

Each pattern page describes one workbook tab: the entity class, every column with its property,
and one real row as an instance graph (`pattern.ttl`). For every edge of that example entity this
script writes one path of the template, with the value-node class the row uses, and checks it on
the served graph (the pinned snapshot):
  * a literal on the entity          -> ?e <p> ?value
  * an external IRI (ORCID iD, ...)  -> ?e <p> ?value              (the IRI is the value)
  * a node of class T                -> ?e <p> ?n . ?n a <T> ; rdfs:label ?value
    plus, where the served nodes of class T hold their value in another property (the URL of a
    link or website node, the dates of a time span), that property as well:
                                        ?n <has url> ?value
  * coverage = share of the class's instances on the served graph that have the path; paths no
    instance has are left out.
The pattern's competency questions, column names and intent become the text the template is
retrieved by (question similarity, app/retriever.py); the class anchors the class-gated part.

    python scripts/build_matwerk_patterns.py --docs <matwerk repo>/docs/patterns \
        [--endpoint http://localhost:8890/sparql] [--out data/patterns/matwerk_maintainer_patterns.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS

PREFIXES = {
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "obo": "http://purl.obolibrary.org/obo/",
    "nfdi": "https://nfdi.fiz-karlsruhe.de/ontology/",
    "mwo": "http://purls.helmholtz-metadaten.de/mwo/",
    "pmdco": "https://w3id.org/pmd/co/",
    "swo": "http://www.ebi.ac.uk/swo/",
}
KG_NS = ("https://nfdi.fiz-karlsruhe.de/",)     # the KG's own IRIs (entities, value nodes, individuals)
# properties that describe a node rather than hold its value (taxonomy, labels, OWL/RDF machinery)
META_NS = ("http://www.w3.org/2000/01/rdf-schema#", "http://www.w3.org/2004/02/skos/core#",
           "http://www.w3.org/2002/07/owl#", "http://www.w3.org/1999/02/22-rdf-syntax-ns#")
TYPE_SKIP = {str(OWL.NamedIndividual), str(OWL.Thing)}


def curie(iri: str) -> str:
    best = max(((p, ns) for p, ns in PREFIXES.items() if iri.startswith(ns)),
               key=lambda x: len(x[1]), default=None)
    if best and re.fullmatch(r"[A-Za-z0-9_.-]+", iri[len(best[1]):]):
        return f"{best[0]}:{iri[len(best[1]):]}"
    return f"<{iri}>"


def sparql(endpoint: str, query: str, timeout: int = 120) -> list[dict]:
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(endpoint, data=data, headers={
        "Accept": "application/sparql-results+json",
        "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))["results"]["bindings"]


def camel(text: str, used: set[str]) -> str:
    words = re.findall(r"[A-Za-z0-9]+", text) or ["value"]
    name = words[0].lower() + "".join(w[:1].upper() + w[1:].lower() for w in words[1:])
    if name[0].isdigit():
        name = "v" + name
    base, i = name[:30], 2
    name = base
    while name in used:
        name, i = f"{base}{i}", i + 1
    used.add(name)
    return name


def page_fields(md: str) -> dict:
    """Class CURIE, intent, competency questions and column names from pattern.md."""
    m = re.search(r"typed `([^`]+)`", md)
    cls = m.group(1) if m else ""
    intent = (re.search(r"\*\*Intent\*\* \| (.*?) \|", md) or [None, ""])[1]
    cqs = re.findall(r"^\d+\. (.+)$", md.split("## Competency questions", 1)[-1].split("##", 1)[0], re.M)
    cols = []
    in_cols = False
    for line in md.splitlines():
        if line.startswith("| Column |"):
            in_cols = True
            continue
        if in_cols:
            if not line.startswith("|"):
                break
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells and not set(cells[0]) <= {"-"}:
                cols.append({"column": cells[0].rstrip("*"), "property": cells[2].strip("`"),
                             "meaning": cells[3] if len(cells) > 3 else ""})
    return {"class_curie": cls, "intent": intent.strip(), "cqs": [c.strip() for c in cqs], "columns": cols}


def expand(c: str, g: Graph) -> str:
    if c.startswith("<"):
        return c[1:-1]
    p, _, local = c.partition(":")
    for pre, ns in g.namespaces():
        if pre == p:
            return str(ns) + local
    return PREFIXES.get(p, "") + local


def build(docs: Path, endpoint: str) -> list[dict]:
    out = []
    # labels of every term: all patterns' modules, then the served ontologies (cached)
    allbox = Graph()
    for m in docs.glob("*/module.ttl"):
        allbox.parse(m, format="turtle")
    served: dict[str, str] = {}

    def served_label(iri: str) -> str:
        if iri not in served:
            rows = sparql(endpoint, f"SELECT ?l WHERE {{ <{iri}> <{RDFS.label}> ?l }}")
            pick = sorted(rows, key=lambda b: ({"en": 0, None: 1}.get(b["l"].get("xml:lang"), 2), len(b["l"]["value"])))
            served[iri] = pick[0]["l"]["value"] if pick else ""
        return served[iri]

    for folder in sorted(p for p in docs.iterdir() if (p / "pattern.ttl").exists()):
        md = (folder / "pattern.md").read_text(encoding="utf-8")
        f = page_fields(md)
        g = Graph().parse(folder / "pattern.ttl", format="turtle")
        tbox = Graph()
        if (folder / "module.ttl").exists():
            tbox.parse(folder / "module.ttl", format="turtle")
        def label(iri: str) -> str:
            labs = [x for gr in (tbox, allbox, g) for x in gr.objects(URIRef(iri), RDFS.label)]
            rank = lambda x: ({"en": 0, None: 1}.get(getattr(x, "language", None), 2), len(str(x)))  # noqa: E731
            return str(min(labs, key=rank)) if labs else served_label(iri)
        cls = expand(f["class_curie"], g) if f["class_curie"] else ""
        subjects = [s for s in set(g.subjects(RDF.type, URIRef(cls)))] if cls else []
        if not subjects:
            print(f"[skip] {folder.name}: no example entity typed {f['class_curie']}", file=sys.stderr)
            continue
        ent = max(subjects, key=lambda s: len(list(g.predicate_objects(s))))
        total = int(sparql(endpoint, f"SELECT (COUNT(DISTINCT ?e) AS ?n) WHERE {{ ?e a <{cls}> }}")[0]["n"]["value"])
        if total == 0:
            print(f"[skip] {folder.name}: no instances of {f['class_curie']} on the served graph", file=sys.stderr)
            continue
        cls_label = label(cls) or folder.name
        used = {"e"}
        evar = camel(cls_label, used)
        paths, seen = [], set()
        for p, o in g.predicate_objects(ent):
            if p == RDF.type:
                continue
            p_s = str(p)
            if isinstance(o, Literal) or p == RDFS.label:
                key = (p_s, "literal")
                if key in seen:
                    continue
                seen.add(key)
                cand = [(f"?{evar} {curie(p_s)} ?{{v}} .", f"?e <{p_s}> ?v", label(p_s) or curie(p_s))]
            elif not any(str(o).startswith(ns) for ns in KG_NS):
                key = (p_s, "iri")
                if key in seen:
                    continue
                seen.add(key)
                otypes = [str(t) for t in g.objects(o, RDF.type) if str(t) not in TYPE_SKIP]
                oname = (label(otypes[0]) if otypes else "") or label(p_s) or curie(p_s).split(":")[-1]
                cand = [(f"?{evar} {curie(p_s)} ?{{v}} .", f"?e <{p_s}> ?v", oname)]
            else:
                types = [str(t) for t in g.objects(o, RDF.type) if str(t) not in TYPE_SKIP]
                if not types:
                    continue
                t = types[0]
                key = (p_s, t)
                if key in seen:
                    continue
                seen.add(key)
                node_cond = f" ?n a <{t}> ." if t else ""
                name = label(t) or label(p_s) or "value"
                cand = []
                tvar = None
                tcls = f" a {curie(t)} ;" if t else ""
                # where the served nodes keep their value in another property (URL, dates, ...)
                extra = sparql(endpoint, (
                    f"SELECT ?q (COUNT(DISTINCT ?n) AS ?k) (SAMPLE(?x) AS ?ex) WHERE {{ "
                    f"?e a <{cls}> ; <{p_s}> ?n .{node_cond} ?n ?q ?x . "
                    f"FILTER(?q NOT IN (<{RDF.type}>, <{RDFS.label}>)) FILTER(isLiteral(?x) || "
                    f"!STRSTARTS(STR(?x), \"{KG_NS[0]}\")) }} GROUP BY ?q ORDER BY DESC(?k)"))
                n_nodes = int(sparql(endpoint, f"SELECT (COUNT(DISTINCT ?n) AS ?k) WHERE {{ ?e a <{cls}> ; <{p_s}> ?n .{node_cond} }}")[0]["k"]["value"])
                for b in extra:
                    k = int(b["k"]["value"])
                    q = b["q"]["value"]
                    if not n_nodes or k / n_nodes < 0.3 or q.startswith(META_NS) or "@" in q:
                        continue
                    same = int(sparql(endpoint, (
                        f"SELECT (COUNT(DISTINCT ?n) AS ?k) WHERE {{ ?e a <{cls}> ; <{p_s}> ?n .{node_cond} "
                        f"?n <{q}> ?x ; <{RDFS.label}> ?l . FILTER(STR(?x) = STR(?l)) }}"))[0]["k"]["value"])
                    if same >= 0.5 * k:          # the same text as the label: nothing new
                        continue
                    if True:
                        cand.append((f"?{evar} {curie(p_s)} ?{{n}} . ?{{n}}{tcls} {curie(q)} ?{{v}} .",
                                     f"?e <{p_s}> ?n .{node_cond} ?n <{q}> ?v", f"{name}: {label(q) or curie(q)}"))
                cand.insert(0, (f"?{evar} {curie(p_s)} ?{{n}} . ?{{n}}{tcls} rdfs:label ?{{v}} .",
                                f"?e <{p_s}> ?n .{node_cond} ?n <{RDFS.label}> ?v", name))
            for text, probe, name in cand:
                k = int(sparql(endpoint, f"SELECT (COUNT(DISTINCT ?e) AS ?k) WHERE {{ ?e a <{cls}> . {probe} }}")[0]["k"]["value"])
                if k == 0:
                    continue
                nvar = camel(name.split(":")[0], used) if "{n}" in text else None
                vvar = camel(name + (" value" if "{n}" in text else ""), used)
                line = text.replace("{n}", nvar or "").replace("{v}", vvar)
                paths.append({"name": name, "property": p_s, "template": line,
                              "coverage": round(100 * k / total, 1)})
        if not paths:
            continue
        paths.sort(key=lambda x: (-x["coverage"], x["name"]))
        body = [f"?{evar} a {curie(cls)} ."]
        body += [f"{x['template']}  # {x['name']} ({x['coverage']:g}%)" for x in paths]
        cols = [c["column"] for c in f["columns"]]
        out.append({
            "id": f"mwp_{folder.name}",
            "source": f"NFDI-MatWerk KG docs/patterns/{folder.name}",
            "class_iri": cls, "class_label": cls_label,
            "pattern_name": f"{folder.name} pattern: how a {cls_label} is described",
            "description": f["intent"],
            "nl_synonyms": f["cqs"] + cols + [x["name"] for x in paths],
            "competency_questions": f["cqs"],
            "columns": f["columns"],
            "paths": paths,
            "sparql_template": "\n".join(body),
            "total_instances": total,
            "frequency_pct": "",
            "hops": max(x["template"].count(" . ") for x in paths) + 1,
        })
        print(f"[ok] {folder.name}: {cls_label} ({total} instances), {len(paths)} paths", file=sys.stderr)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--docs", type=Path, required=True)
    ap.add_argument("--endpoint", default="http://localhost:8890/sparql")
    ap.add_argument("--out", type=Path, default=Path("data/patterns/matwerk_maintainer_patterns.json"))
    a = ap.parse_args()
    pats = build(a.docs, a.endpoint)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(pats, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(pats)} patterns -> {a.out}")


if __name__ == "__main__":
    main()
