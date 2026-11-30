from __future__ import annotations

import re

READ_ONLY_PREFIX = re.compile(
    r"^\s*(prefix\s+[^\n]+\n\s*)*(select|ask)\b", re.IGNORECASE | re.MULTILINE
)
FORBIDDEN = re.compile(
    r"\b(insert|delete|load|clear|create|drop|copy|move|add|service|with)\b",
    re.IGNORECASE,
)
# Comments, string literals, <IRIs> and ?/$ variables can contain those words without being
# update operations (e.g. ?service, "Data Service", <.../create>): blank them before matching.
_NON_KEYWORD = re.compile(r"#[^\n]*|\"\"\"[\s\S]*?\"\"\"|'''[\s\S]*?'''|\"(?:[^\"\\\n]|\\.)*\"|"
                          r"'(?:[^'\\\n]|\\.)*'|<[^<>\s]*>|[?$][A-Za-z_][\w]*")


def _keywords_only(sparql: str) -> str:
    return _NON_KEYWORD.sub(" ", sparql)
_PREFIX_DECL = re.compile(r"PREFIX\s+(\w*):\s*<([^>]+)>", re.IGNORECASE)

# Standard W3C / semantic-web namespaces — always safe
_STANDARD_NS: frozenset[str] = frozenset({
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "http://www.w3.org/2000/01/rdf-schema#",
    "http://www.w3.org/2002/07/owl#",
    "http://www.w3.org/2001/XMLSchema#",
    "http://www.w3.org/2004/02/skos/core#",
    "http://www.w3.org/ns/shacl#",
    "http://purl.org/dc/elements/1.1/",
    "http://purl.org/dc/terms/",
    "http://xmlns.com/foaf/0.1/",
    "http://schema.org/",
    "http://purl.obolibrary.org/obo/",
    # NFDI core ontology — used throughout the MatWerk KG as instance classes/properties
    "https://nfdi.fiz-karlsruhe.de/ontology/",
})


def _is_standard(iri: str) -> bool:
    return any(iri == ns or iri.startswith(ns) for ns in _STANDARD_NS)


def _namespace_roots(iris: set[str]) -> set[str]:
    """Derive namespace prefixes from a set of full IRIs."""
    roots: set[str] = set()
    for iri in iris:
        if "#" in iri:
            roots.add(iri.rsplit("#", 1)[0] + "#")
        elif "/" in iri:
            roots.add(iri.rsplit("/", 1)[0] + "/")
    return roots


def validate_sparql(sparql: str, allowed_iris: set[str] | None = None) -> dict:
    issues: list[str] = []
    unknown_iris: list[str] = []

    keywords = _keywords_only(sparql)
    if not READ_ONLY_PREFIX.search(sparql):
        issues.append("query is not a read-only SELECT/ASK query")
    if FORBIDDEN.search(keywords):
        issues.append("query uses a forbidden SPARQL keyword")
    if re.search(r"\b(CONSTRUCT|DESCRIBE)\b", keywords, re.IGNORECASE):
        issues.append("only SELECT and ASK are allowed")

    if allowed_iris:
        allowed_ns = _namespace_roots(allowed_iris)

        def _is_allowed(iri: str) -> bool:
            if _is_standard(iri):
                return True
            if iri in allowed_iris:
                return True
            # Accept any IRI whose namespace root appears in allowed terms
            return any(iri.startswith(ns) for ns in allowed_ns)

        # 1. Check bare <IRI> references (these are explicit full IRIs)
        for iri in set(re.findall(r"<([^>]+)>", sparql)):
            if not _is_allowed(iri):
                unknown_iris.append(iri)

        # 2. Check PREFIX namespace declarations — this is the key improvement.
        #    A query like: PREFIX core: <https://w3id.org/mowl/core#>
        #    introduces a namespace that may not belong to MWO at all.
        for prefix_name, ns_iri in _PREFIX_DECL.findall(sparql):
            if not _is_allowed(ns_iri) and not _is_allowed(ns_iri.rstrip("#/")):
                unknown_iris.append(f"{prefix_name}: <{ns_iri}>")

        if unknown_iris:
            unknown_iris = sorted(set(unknown_iris))
            issues.append(
                f"query uses namespaces/IRIs not in the retrieved ontology context: "
                f"{unknown_iris[:10]}"
            )

    return {"ok": len(issues) == 0, "issues": issues, "unknown_iris": unknown_iris}
