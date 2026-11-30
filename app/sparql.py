from __future__ import annotations

import re
import time

import httpx

# Standard prefixes injected into every outgoing query for prefixes that are
# used but not explicitly declared.  This fixes endpoints (e.g. sparql.dblp.org,
# query.wikidata.org) that reject queries with undeclared prefix shortcuts.
_STANDARD_PREFIXES: dict[str, str] = {
    "dblp":     "https://dblp.org/rdf/schema#",
    "obo":      "http://purl.obolibrary.org/obo/",
    "nfdi":     "https://nfdi.fiz-karlsruhe.de/ontology/",
    "mwo":      "http://purls.helmholtz-metadaten.de/mwo/",
    "rdf":      "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs":     "http://www.w3.org/2000/01/rdf-schema#",
    "owl":      "http://www.w3.org/2002/07/owl#",
    "xsd":      "http://www.w3.org/2001/XMLSchema#",
    "skos":     "http://www.w3.org/2004/02/skos/core#",
    "foaf":     "http://xmlns.com/foaf/0.1/",
    "dct":      "http://purl.org/dc/terms/",
    "dcterms":  "http://purl.org/dc/terms/",
    "dc":       "http://purl.org/dc/elements/1.1/",
    "schema":   "http://schema.org/",
    "dbo":      "http://dbpedia.org/ontology/",
    "dbp":      "http://dbpedia.org/property/",
    "dbr":      "http://dbpedia.org/resource/",
    "wd":       "http://www.wikidata.org/entity/",
    "wdt":      "http://www.wikidata.org/prop/direct/",
    "p":        "http://www.wikidata.org/prop/",
    "ps":       "http://www.wikidata.org/prop/statement/",
    "pq":       "http://www.wikidata.org/prop/qualifier/",
    "wikibase": "http://wikiba.se/ontology#",
    "bd":       "http://www.bigdata.com/rdf#",
    "dblp":     "https://dblp.org/rdf/schema#",
    "litre":    "https://dblp.org/rdf/schema#",
    # ORKG (SciQA's gold queries use these without declaring them)
    "orkgp":    "http://orkg.org/orkg/predicate/",
    "orkgc":    "http://orkg.org/orkg/class/",
    "orkgr":    "http://orkg.org/orkg/resource/",
}

# Regex: find every prefix shortcut actually used in the query body
_PREFIX_USE_RE = re.compile(r'\b([a-zA-Z][a-zA-Z0-9_-]*):[A-Za-z_]')
# Regex: find PREFIX declarations already present
_PREFIX_DECL_RE = re.compile(r'(?i)PREFIX\s+([a-zA-Z][a-zA-Z0-9_-]*):', re.MULTILINE)


def _inject_prefixes(query: str) -> str:
    """Prepend missing PREFIX declarations for any shortcuts used in the query."""
    declared = set(_PREFIX_DECL_RE.findall(query))
    used = set(_PREFIX_USE_RE.findall(query))
    missing = used - declared
    injections = [
        f"PREFIX {pfx}: <{_STANDARD_PREFIXES[pfx]}>"
        for pfx in sorted(missing)
        if pfx in _STANDARD_PREFIXES
    ]
    if not injections:
        return query
    return "\n".join(injections) + "\n" + query


def execute_sparql(endpoint: str, query: str) -> dict:
    query = _inject_prefixes(query)
    headers = {
        "Accept": "application/sparql-results+json",
        "User-Agent": "context-or-skill/1.0 (SPARQL pipeline; mailto:research@example.org)",
    }
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        # Try GET first; fall back to POST if the query string would be too long.
        # POST sends the query as the raw body (SPARQL 1.1 Protocol "query via POST
        # directly"): the MatWerk KG endpoint mishandles form-encoded POST bodies
        # (it errors, or silently runs a default query). Form encoding is kept as a
        # fallback for endpoints that reject the direct media type.
        if len(query) > 2000:
            r = client.post(
                endpoint,
                content=query.encode("utf-8"),
                headers={**headers, "Content-Type": "application/sparql-query"},
            )
            if r.status_code in (400, 405, 406, 415):
                r = client.post(
                    endpoint,
                    data={"query": query},
                    headers={**headers, "Content-Type": "application/x-www-form-urlencoded"},
                )
        else:
            r = client.get(endpoint, params={"query": query}, headers=headers)
        r.raise_for_status()
    # Virtuoso's "anytime" queries: past MaxQueryExecutionTime it answers HTTP 200 with the
    # rows found so far and flags them only in these headers. A truncated answer would be
    # scored (or cached as gold) as if complete: refuse it like a cost-estimator refusal.
    state, msg = r.headers.get("X-SQL-State", ""), r.headers.get("X-SQL-Message", "")
    if state == "S1TAT" or "incomplete" in msg.lower():
        raise RuntimeError(f"SPARQL endpoint returned incomplete results ({state}): {msg[:200]}")
    body = r.text.strip()
    if not body:
        return {"results": {"bindings": []}, "head": {"vars": []}}
    try:
        data = r.json()
    except Exception:
        # Some endpoints return XML even when JSON was requested — treat as empty
        return {"results": {"bindings": []}, "head": {"vars": []}}
    # Virtuoso (behind the MatWerk KG proxy) reports refused queries — e.g. the cost
    # estimator's "estimated execution time exceeds the limit" — as HTTP 200 with an
    # {"error": ...} body. Raise, so callers do not mistake it for an empty answer.
    if isinstance(data, dict) and "error" in data and "results" not in data and "boolean" not in data:
        raise RuntimeError(f"SPARQL endpoint error: {str(data['error'])[:300]}")
    return data


def discover_properties_for_classes(
    endpoint: str,
    class_iris: list[str],
    limit: int = 40,
    timeout: float = 8.0,
) -> list[dict]:
    """Query the live KG to find predicates actually used by instances of the given classes.

    This is called *before* generation so the LLM gets real, grounded property IRIs
    rather than having to guess — the primary defence against hallucinated predicates.
    Returns an empty list on timeout or any error (fail-open).
    """
    if not class_iris:
        return []

    values = " ".join(f"<{iri}>" for iri in class_iris[:6])
    query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?predicate (SAMPLE(?lbl) AS ?label) WHERE {{
          VALUES ?class {{ {values} }}
          ?instance a ?class .
          ?instance ?predicate ?obj .
          FILTER(isURI(?predicate))
          OPTIONAL {{ ?predicate rdfs:label ?lbl }}
        }} GROUP BY ?predicate LIMIT {limit}
    """
    try:
        headers = {
            "Accept": "application/sparql-results+json",
            "User-Agent": "context-or-skill/1.0 (SPARQL pipeline; mailto:research@example.org)",
        }
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(endpoint, params={"query": _inject_prefixes(query.strip())}, headers=headers)
            r.raise_for_status()
        results = r.json()
        props = []
        for b in results.get("results", {}).get("bindings", []):
            iri = b.get("predicate", {}).get("value", "")
            if not iri:
                continue
            label = b.get("label", {}).get("value", "")
            if not label:
                label = iri.split("#")[-1].split("/")[-1]
            props.append({"iri": iri, "label": label})
        return props
    except Exception:
        return []


def format_sparql_results(results: dict) -> str:
    """Format SPARQL JSON results as a pipe-delimited table — much easier for LLMs to read."""
    if not results:
        return "No results."

    # ASK query
    if "boolean" in results:
        return f"Result: {results['boolean']}"

    bindings = results.get("results", {}).get("bindings", [])
    variables = results.get("head", {}).get("vars", [])

    if not bindings:
        return "No results."

    def cell(binding: dict, var: str) -> str:
        b = binding.get(var)
        if not b:
            return ""
        v = b.get("value", "")
        # Shorten long IRIs to the local name for readability
        if b.get("type") == "uri" and len(v) > 60:
            v = v.split("/")[-1].split("#")[-1] or v
        return v

    header = " | ".join(variables)
    sep    = "-+-".join("-" * len(v) for v in variables)
    rows   = [" | ".join(cell(row, v) for v in variables) for row in bindings]
    return "\n".join([header, sep, *rows])


_GATEWAY = {502, 503, 504}


def run_query(endpoint: str, query: str, tries: int = 3):
    """(bindings, None, "") on success, else (None, kind, message).

    kind "transport": the endpoint was unreachable, timed out or answered with a gateway error —
    not the query's fault; retried here, and the record is marked as an error (so --resume
    re-runs it). kind "query": the endpoint rejected the query itself (syntax error, a
    cost-estimator refusal returned as an {"error"} body, ...) — a property of the query.
    A query that times out is decided only afterwards, on an idle endpoint (a busy endpoint must
    not be blamed on the model): scripts/crosskg/rescore.py --timeouts.
    """
    last = ""
    for attempt in range(tries):
        try:
            return execute_sparql(endpoint, query).get("results", {}).get("bindings", []), None, ""
        except httpx.HTTPStatusError as e:
            if e.response.status_code not in _GATEWAY:
                return None, "query", f"HTTP {e.response.status_code}: {e.response.text[:200]}"
            last = f"HTTP {e.response.status_code}"
        except (httpx.TransportError, OSError) as e:          # connect/read timeouts, resets
            last = f"{type(e).__name__}: {e}"
        except Exception as e:                                # noqa: BLE001 — {"error"} refusals
            return None, "query", str(e)[:300]
        time.sleep(10 * (attempt + 1))
    return None, "transport", last


def endpoint_up(endpoint: str) -> bool:
    """The endpoint answers a trivial query (ASK {}) within 20 s."""
    try:
        r = httpx.get(endpoint, params={"query": "ASK {}"}, headers={"Accept": "application/sparql-results+json"},
                      timeout=20.0, follow_redirects=True)
        return r.status_code == 200 and bool(r.json().get("boolean"))
    except Exception:                                         # noqa: BLE001
        return False
