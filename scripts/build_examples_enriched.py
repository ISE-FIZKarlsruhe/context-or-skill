#!/usr/bin/env python3
"""
Build enriched examples.json from MatWerk general_queries.md.

Features:
- downloads the markdown file
- extracts ### question + ```sparql fenced block pairs
- extracts PREFIX declarations
- heuristically extracts candidate classes/properties/CURIEs
- builds embedding_text for RAG retrieval
- writes JSON ready for FAISS / vector indexing

Usage:
    python build_examples_enriched.py \
      --output data/examples/examples.json \
      --pretty
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib.request import Request, urlopen

DEFAULT_URL = (
    "https://raw.githubusercontent.com/ISE-FIZKarlsruhe/matwerk/main/docs/general_queries.md"
)

RDF_TYPE_ALIASES = {"a", "rdf:type"}


def fetch_text(url: str) -> str:
    req = Request(
        url,
        headers={"User-Agent": "python-matwerk-examples-builder/1.0"},
    )
    with urlopen(req) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset)


def slugify(text: str, max_words: int = 10) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    words = text.split()[:max_words]
    slug = "_".join(words)
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug or "example"


def normalize_query(query: str) -> str:
    query = query.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in query.split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def extract_examples(markdown: str, source_url: str) -> List[Dict[str, Any]]:
    pattern = re.compile(
        r"^###\s+(?P<question>.+?)\s*^\s*```sparql\s*\n(?P<query>.*?)^\s*```",
        re.MULTILINE | re.DOTALL,
    )

    examples: List[Dict[str, Any]] = []
    seen_ids: Dict[str, int] = {}

    for match in pattern.finditer(markdown):
        question = match.group("question").strip()
        sparql = normalize_query(match.group("query"))

        base_id = slugify(question)
        seen_ids[base_id] = seen_ids.get(base_id, 0) + 1
        example_id = base_id if seen_ids[base_id] == 1 else f"{base_id}_{seen_ids[base_id]}"

        enriched = enrich_example(question, sparql)

        examples.append(
            {
                "id": example_id,
                "question": question,
                "sparql": sparql,
                "source": {
                    "type": "matwerk_general_queries",
                    "url": source_url,
                },
                "metadata": {
                    "kind": "competency_question",
                    "tags": [],
                },
                **enriched,
            }
        )

    return examples


def extract_prefixes(query: str) -> Dict[str, str]:
    prefixes: Dict[str, str] = {}
    prefix_re = re.compile(
        r"^\s*PREFIX\s+([A-Za-z][\w\-]*):\s*<([^>]+)>\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    for m in prefix_re.finditer(query):
        prefixes[m.group(1)] = m.group(2)
    return prefixes


def strip_prefix_lines(query: str) -> str:
    return re.sub(
        r"^\s*PREFIX\s+[A-Za-z][\w\-]*:\s*<[^>]+>\s*$\n?",
        "",
        query,
        flags=re.IGNORECASE | re.MULTILINE,
    ).strip()


def remove_comments(query: str) -> str:
    lines = []
    for line in query.splitlines():
        # crude but effective for SPARQL comments
        no_comment = re.sub(r"#.*$", "", line)
        lines.append(no_comment)
    return "\n".join(lines)


def find_curies_and_iris(query: str) -> Tuple[List[str], List[str]]:
    # CURIE-like tokens prefix:LocalName, excluding PREFIX declarations
    body = strip_prefix_lines(query)
    body = remove_comments(body)

    curie_re = re.compile(r"\b([A-Za-z][\w\-]*:[A-Za-z_][\w.\-]*)\b")
    iri_re = re.compile(r"<([^>]+)>")

    curies = sorted(set(curie_re.findall(body)))
    iris = sorted(set(iri_re.findall(body)))
    return curies, iris


def extract_candidate_classes(query: str) -> List[str]:
    body = strip_prefix_lines(query)
    body = remove_comments(body)

    classes = set()

    # ?x a ex:Class .
    re_a = re.compile(
        r"(?:\?[A-Za-z_]\w*|<[^\>]+>|[A-Za-z][\w\-]*:[A-Za-z_][\w.\-]*)\s+"
        r"(?:a|rdf:type)\s+"
        r"([A-Za-z][\w\-]*:[A-Za-z_][\w.\-]*|<[^\>]+>)",
        re.IGNORECASE,
    )
    for m in re_a.finditer(body):
        classes.add(m.group(1))

    return sorted(classes)


def extract_candidate_properties(query: str) -> List[str]:
    body = strip_prefix_lines(query)
    body = remove_comments(body)

    properties = set()

    # subject predicate object .
    triple_re = re.compile(
        r"(?P<s>\?[A-Za-z_]\w*|<[^\>]+>|[A-Za-z][\w\-]*:[A-Za-z_][\w.\-]*)\s+"
        r"(?P<p>a|rdf:type|<[^\>]+>|[A-Za-z][\w\-]*:[A-Za-z_][\w.\-]*)\s+"
        r"(?P<o>[^.;\n]+)",
        re.IGNORECASE,
    )

    for m in triple_re.finditer(body):
        p = m.group("p").strip()
        if p not in RDF_TYPE_ALIASES:
            properties.add(p)

    return sorted(properties)


def extract_variables(query: str) -> List[str]:
    vars_found = sorted(set(re.findall(r"\?([A-Za-z_]\w*)", query)))
    return [f"?{v}" for v in vars_found]


def make_query_skeleton(query: str) -> str:
    q = strip_prefix_lines(query)
    q = remove_comments(q)

    # Replace quoted strings
    q = re.sub(r'"([^"\\]|\\.)*"', '"STR"', q)

    # Replace IRIs
    q = re.sub(r"<[^>]+>", "<IRI>", q)

    # Replace CURIE local parts but keep prefixes
    q = re.sub(r"\b([A-Za-z][\w\-]*):([A-Za-z_][\w.\-]*)\b", r"\1:TERM", q)

    # Normalize whitespace
    q = re.sub(r"[ \t]+", " ", q)
    q = re.sub(r"\n{2,}", "\n", q).strip()

    return q


def build_embedding_text(
    question: str,
    prefixes: Dict[str, str],
    classes: List[str],
    properties: List[str],
    curies: List[str],
    variables: List[str],
    query_skeleton: str,
) -> str:
    parts = [
        f"question: {question}",
        f"classes: {', '.join(classes) if classes else 'none'}",
        f"properties: {', '.join(properties) if properties else 'none'}",
        f"terms: {', '.join(curies[:30]) if curies else 'none'}",
        f"variables: {', '.join(variables) if variables else 'none'}",
        f"prefixes: {', '.join(sorted(prefixes.keys())) if prefixes else 'none'}",
        f"query_skeleton: {query_skeleton}",
    ]
    return "\n".join(parts)


def enrich_example(question: str, sparql: str) -> Dict[str, Any]:
    prefixes = extract_prefixes(sparql)
    curies, iris = find_curies_and_iris(sparql)
    classes = extract_candidate_classes(sparql)
    properties = extract_candidate_properties(sparql)
    variables = extract_variables(sparql)
    query_skeleton = make_query_skeleton(sparql)
    embedding_text = build_embedding_text(
        question=question,
        prefixes=prefixes,
        classes=classes,
        properties=properties,
        curies=curies,
        variables=variables,
        query_skeleton=query_skeleton,
    )

    return {
        "prefixes": prefixes,
        "candidate_classes": classes,
        "candidate_properties": properties,
        "candidate_terms": curies,
        "candidate_iris": iris,
        "variables": variables,
        "query_skeleton": query_skeleton,
        "embedding_text": embedding_text,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build enriched examples.json from MatWerk general_queries.md"
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="Raw markdown URL")
    parser.add_argument("--output", default="examples.json", help="Output JSON path")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON")
    args = parser.parse_args()

    try:
        markdown = fetch_text(args.url)
    except Exception as exc:
        print(f"ERROR: failed to download markdown from {args.url}\n{exc}", file=sys.stderr)
        return 1

    examples = extract_examples(markdown, args.url)
    if not examples:
        print("ERROR: no examples extracted; markdown format may have changed", file=sys.stderr)
        return 2

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)

    with out.open("w", encoding="utf-8") as f:
        if args.pretty:
            json.dump(examples, f, ensure_ascii=False, indent=2)
            f.write("\n")
        else:
            json.dump(examples, f, ensure_ascii=False)

    print(f"Wrote {len(examples)} enriched examples to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())