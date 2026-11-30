"""
MatWerk Knowledge Graph MCP Server
================================
Exposes the MSE/MWO knowledge graph as MCP tools so any MCP-compatible
AI assistant (Claude Code, Claude Desktop, Cursor, …) can query it in
natural language — no SPARQL knowledge required.

Tool overview
-------------
High-level (needs an LLM; `config` = one of the evaluated configurations, app/configs.py:
S0-S5 single pass, A1 LLM-guided agent, A2 skill-guided agent; default DEFAULT_CONFIG):
  ask                – NL→SPARQL→execute→answer
  generate_sparql    – NL→SPARQL without executing the final query

Graph exploration (direct SPARQL, no LLM needed):
  sparql_query           – Execute any SPARQL; returns formatted table
  search_by_label        – Find graph nodes by rdfs:label keyword
  get_resource           – All properties of a specific IRI
  list_instances         – All instances of an ontology class
  explore_class_hierarchy– Traverse rdfs:subClassOf tree with depth limit
  list_top_classes       – Top-level MWO classes in the graph

RAG internals (for debugging / advanced use):
  search_ontology_terms  – Semantic search over MWO term index
  search_examples        – Find similar NL↔SPARQL example pairs
  list_examples          – List all NL↔SPARQL examples in the corpus
  rebuild_index          – Rebuild FAISS retrieval index
"""

import json
import os
import textwrap

from anyio import to_thread
from mcp.server.fastmcp import FastMCP

from . import service_profile  # noqa: F401  (the evaluated defaults, before the settings load)
from . import service
from .ontology_index import build_index_files
from .retriever import Retriever
from .sparql import execute_sparql, format_sparql_results
from .config import get_settings

mcp = FastMCP("matwerk-kg")

# ── Helpers ────────────────────────────────────────────────────────────────────

def _sparql(query: str) -> str:
    """Execute a SPARQL query against the MSE endpoint and return a formatted table."""
    settings = get_settings()
    try:
        results = execute_sparql(settings.sparql_endpoint, textwrap.dedent(query).strip())
        return format_sparql_results(results)
    except Exception as e:
        return f"Error: {e}"


# ── High-level RAG tools ───────────────────────────────────────────────────────

# ask and generate_sparql run in a worker thread: an agent episode takes half a minute or more, and
# meanwhile the server keeps answering (pings, cancellations, other calls). Allow the client a long
# tool timeout for the agents (A1 about half a minute, A2 about a minute, at most a few minutes).

@mcp.tool()
async def ask(question: str, config: str | None = None, execute: bool = True) -> dict:
    """Answer a natural-language question about the MatWerk knowledge graph end-to-end.

    `config` selects one of the evaluated configurations (default: the service's DEFAULT_CONFIG):
      S0 zero-shot · S1 ontology elements · S2 SPARQL query examples · S3 patterns ·
      S4 = S1 + S2 · S5 = S1 + S2 + S3  (one LLM call each, seconds)
      A1 LLM-guided agent · A2 skill-guided agent  (explore the endpoint, about half a minute
      to a minute)
    The final query is executed if it is read-only (execute=True) and its rows are summarised.

    Returns the configuration, sparql, validation, results (if executed), the retrieved context
    and a natural-language answer; for an agent also its steps and tool calls.
    """
    return await to_thread.run_sync(
        lambda: service.answer(question, service.resolve_config(config), execute=execute))


@mcp.tool()
async def generate_sparql(question: str, config: str | None = None) -> dict:
    """Generate a read-only SPARQL query for a natural-language question, without executing it.

    `config` as for `ask` (an agent runs queries while it explores the endpoint, but its final
    query is not executed). Returns the configuration, the SPARQL, the retrieved ontology
    elements and SPARQL query examples, and the validation result.
    """
    out = await to_thread.run_sync(
        lambda: service.answer(question, service.resolve_config(config), execute=False))
    return {k: out.get(k) for k in ["config", "retrieved_terms", "retrieved_examples", "sparql", "validation"]}


# ── Direct graph exploration tools (adopted from mem-mcp pattern) ──────────────

@mcp.tool()
def sparql_query(query: str) -> str:
    """Execute a SPARQL SELECT or ASK query directly against the MatWerk knowledge graph.

    Results are returned as a pipe-delimited table — easy to read and reason over.
    Long IRIs are shortened to their local name for readability.

    Use this when you already know the SPARQL syntax, or when generate_sparql
    produced a query you want to run directly.

    Example:
        SELECT ?org ?label WHERE {
          ?org a <https://purls.helmholtz-metadaten.de/mwo/MSE_0000070> .
          OPTIONAL { ?org rdfs:label ?label }
        } LIMIT 20
    """
    return _sparql(query)


@mcp.tool()
def search_by_label(keyword: str, limit: int = 20) -> str:
    """Find MatWerk knowledge graph resources whose rdfs:label contains a keyword.

    Returns a table of matching IRIs and their labels. Use this to resolve a
    human-readable name (e.g. "aluminium", "TU Berlin", "tensile test") to a
    graph IRI before running more specific queries.

    Tip: use the returned IRI with get_resource() or list_instances() for deeper inspection.
    """
    query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?resource ?label ?type WHERE {{
          ?resource rdfs:label ?label .
          FILTER(CONTAINS(LCASE(STR(?label)), LCASE("{keyword}")))
          OPTIONAL {{ ?resource a ?type }}
        }} LIMIT {limit}
    """
    return _sparql(query)


@mcp.tool()
def get_resource(iri: str) -> str:
    """Return all RDF properties and values for a specific IRI in the MatWerk knowledge graph.

    Use this to inspect any node — an organization, material, process, project, etc.
    Pass the full IRI (e.g. from a previous search_by_label or list_instances result).

    Returns a table of predicate | value pairs.
    """
    query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?predicate ?value WHERE {{
          <{iri}> ?predicate ?value .
        }} ORDER BY ?predicate LIMIT 100
    """
    return _sparql(query)


@mcp.tool()
def list_instances(class_iri: str, limit: int = 50) -> str:
    """List all instances of a given MWO ontology class in the MatWerk knowledge graph.

    Pass the full class IRI (e.g. from list_top_classes or search_by_label).
    Returns a table of instance IRIs and their rdfs:labels.

    Example class IRIs:
      https://purls.helmholtz-metadaten.de/mwo/MSE_0000070  (Organization)
      https://purls.helmholtz-metadaten.de/mwo/MSE_0000227  (Material)
      https://purls.helmholtz-metadaten.de/mwo/MSE_0000189  (Project)
    """
    query = f"""
        PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?instance ?label WHERE {{
          ?instance rdf:type <{class_iri}> .
          OPTIONAL {{ ?instance rdfs:label ?label }}
        }} ORDER BY ?label LIMIT {limit}
    """
    return _sparql(query)


@mcp.tool()
def explore_class_hierarchy(root_iri: str = "", depth: int = 2) -> str:
    """Traverse the MWO ontology class hierarchy using rdfs:subClassOf.

    Returns parent→child class relationships up to the given depth (1–5).
    If root_iri is empty, starts from owl:Thing and shows top-level classes.

    Use this to understand what classes exist in the MatWerk knowledge graph before
    constructing queries. Combine with list_instances() to count or list members.

    Tip: start with depth=2 and drill down with get_resource() or list_instances().
    """
    depth = max(1, min(depth, 5))

    if root_iri:
        filter_clause = f"FILTER(?parent = <{root_iri}> || ?class = <{root_iri}>)"
    else:
        filter_clause = ""

    # Build UNION for each depth level (pattern from mem-mcp)
    levels = []
    for d in range(1, depth + 1):
        chain = " ".join(f"?c{i} rdfs:subClassOf ?c{i+1} ." for i in range(d - 1))
        if d == 1:
            levels.append("{ ?class rdfs:subClassOf ?parent . }")
        else:
            intermediates = " ".join(f"?c{i}" for i in range(1, d))
            levels.append(
                f"{{ ?class rdfs:subClassOf ?c1 . "
                + chain
                + f" ?c{d-1} rdfs:subClassOf ?parent . "
                + f"BIND(?c1 AS ?class) }}"
            )

    union = "\n      UNION\n      ".join(levels)

    query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX owl:  <http://www.w3.org/2002/07/owl#>
        SELECT DISTINCT ?parent ?parentLabel ?class ?classLabel WHERE {{
          {{
            {union}
          }}
          {filter_clause}
          OPTIONAL {{ ?parent rdfs:label ?parentLabel }}
          OPTIONAL {{ ?class  rdfs:label ?classLabel  }}
          FILTER(!isBlank(?parent) && !isBlank(?class))
        }} ORDER BY ?parent ?class LIMIT 200
    """
    return _sparql(query)


@mcp.tool()
def list_top_classes(limit: int = 30) -> str:
    """List the top-level MWO ontology classes that have instances in the MatWerk knowledge graph.

    Returns class IRIs, their labels, and instance counts. A great starting point
    before exploring specific parts of the graph with list_instances() or
    explore_class_hierarchy().
    """
    query = f"""
        PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX owl:  <http://www.w3.org/2002/07/owl#>
        SELECT ?class ?label (COUNT(?instance) AS ?count) WHERE {{
          ?instance rdf:type ?class .
          FILTER(!isBlank(?class))
          OPTIONAL {{ ?class rdfs:label ?label }}
        }} GROUP BY ?class ?label
          ORDER BY DESC(?count)
          LIMIT {limit}
    """
    return _sparql(query)


# ── RAG internals ──────────────────────────────────────────────────────────────

@mcp.tool()
def search_ontology_terms(question: str, k: int = 10) -> list[dict]:
    """Retrieve the MWO ontology classes and properties most semantically relevant
    to a natural-language question.

    Useful for understanding which ontology terms the RAG pipeline would use
    when generating a SPARQL query for this question.
    """
    return Retriever().search_terms(question, k=k)


@mcp.tool()
def search_examples(question: str, k: int = 3) -> list[dict]:
    """Retrieve the most similar validated NL↔SPARQL example pairs for a question.

    Useful for understanding how similar questions have been answered before,
    and for verifying the few-shot examples used during SPARQL generation.
    """
    return Retriever().search_examples(question, k=k)


@mcp.tool()
def list_examples() -> list[dict]:
    """List all NL↔SPARQL example pairs in the training corpus.

    Useful for understanding what kinds of questions the system handles well
    and as inspiration for phrasing new questions.
    """
    settings = get_settings()
    if not os.path.exists(settings.examples_path):
        return []
    with open(settings.examples_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return [
        {"id": item.get("id"), "question": item.get("question", ""), "sparql": item.get("sparql", "")}
        for item in data
    ]


@mcp.tool()
def rebuild_index() -> dict:
    """Rebuild the ontology/example FAISS retrieval index.

    Run this after updating the MWO ontology TTL file or adding new
    NL↔SPARQL examples to the corpus.
    """
    return build_index_files()


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
