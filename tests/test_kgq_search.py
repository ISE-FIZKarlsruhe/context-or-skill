"""kgq SEARCH on a Virtuoso-like endpoint: a grouped count over a single IRI in VALUES answers
with one row of count 0 instead of no row. An entity that was the only match for a text used to
be listed as a class with 0 instances (found after the cross-KG runs; see the paper's threats)."""
import argparse
import contextlib
import importlib.util
import io
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KGQ = ROOT / ".claude" / "skills" / "sparql-kg-qa" / "scripts" / "kgq.py"

PERSON = "https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0000004"
ENTITY = "https://nfdi.fiz-karlsruhe.de/matwerk/msekg/17451394578446"
EMAIL_CLASS = "http://purl.obolibrary.org/obo/IAO_0000429"
DENOTED_BY = "http://purl.obolibrary.org/obo/IAO_0000235"


def _b(**kw):
    return {k: {"type": "uri" if str(v).startswith("http") else "literal", "value": str(v)}
            for k, v in kw.items() if v is not None}


@pytest.fixture
def kgq(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("kgq_under_test", KGQ)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "CACHE", str(tmp_path))
    return mod


def _fake_endpoint(hits, n_inst, n_use, types, inc):
    """hits: [(iri, label)]; n_inst/n_use/inc: {iri: n}; types: {iri: [class]}."""

    def grouped(query, counts, extra=None):
        values = query.split("VALUES ?x {", 1)[1].split("}", 1)[0]
        xs = re.findall(r"<([^>]+)>", values)
        rows = [_b(x=x, n=counts[x], **(extra(x) if extra else {})) for x in xs if counts.get(x)]
        if len(xs) == 1 and not rows:                     # the Virtuoso quirk
            rows = [_b(x=xs[0], n=0)]
        return rows

    def select(endpoint, query, timeout=60):
        if "CONTAINS(LCASE" in query:
            return ["x", "l"], [_b(x=x, l=l) for x, l in hits]
        if "?s a ?x } GROUP BY ?x" in query:
            return ["x", "n"], grouped(query, n_inst)
        if "?s ?x ?o } GROUP BY ?x" in query:
            return ["x", "n"], grouped(query, n_use)
        if "?y ?p ?x" in query:
            return ["x", "n", "e"], grouped(query, inc, lambda x: {"e": f"{DENOTED_BY} http://ex.org/y"})
        if re.search(r"\?x a \?t \}", query):
            return ["x", "t"], [_b(x=x, t=t) for x, ts in types.items() for t in ts]
        return [], []                                     # labels and anything else

    return select


def _search(kgq, text):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        kgq.cmd_search(argparse.Namespace(endpoint="http://fake.example/sparql", text=[text], limit=10))
    return out.getvalue()


def test_single_matching_entity_is_an_entity_not_a_class(kgq, monkeypatch):
    monkeypatch.setattr(kgq, "select", _fake_endpoint(
        hits=[(ENTITY, "Prof. Dr.-Ing. Stephan Wulfinghoff")],
        n_inst={}, n_use={}, types={ENTITY: [PERSON]}, inc={}))
    out = _search(kgq, "Stephan Wulfinghoff")
    assert "ENTITIES" in out, out
    assert "CLASSES" not in out and "PROPERTIES" not in out, out


def test_single_matching_class_with_instances_is_a_class(kgq, monkeypatch):
    monkeypatch.setattr(kgq, "select", _fake_endpoint(
        hits=[(EMAIL_CLASS, "email address")],
        n_inst={EMAIL_CLASS: 97}, n_use={}, types={}, inc={}))
    out = _search(kgq, "email address")
    assert "CLASSES" in out and "97" in out, out
    assert "ENTITIES" not in out, out


def test_entity_with_incoming_links_keeps_them(kgq, monkeypatch):
    other = "https://nfdi.fiz-karlsruhe.de/matwerk/msekg/1"
    monkeypatch.setattr(kgq, "select", _fake_endpoint(
        hits=[(ENTITY, "Prof. Dr.-Ing. Stephan Wulfinghoff"), (other, "Wulfinghoff group")],
        n_inst={}, n_use={}, types={ENTITY: [PERSON], other: [PERSON]}, inc={ENTITY: 3}))
    out = _search(kgq, "Wulfinghoff")
    assert "ENTITIES" in out and "CLASSES" not in out, out
    assert "(+2 more)" in out, out                        # 3 incoming links on the first entity
