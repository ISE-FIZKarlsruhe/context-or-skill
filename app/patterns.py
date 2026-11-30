"""
ODP (Ontology Design Pattern) catalog loader and RAG injector.

Loads the empirical ODP catalog from data/patterns/odps.json and provides
two services to the RAG pipeline:

1. lookup_patterns_for_classes(class_iris) → returns patterns whose
   class_iri is in the retrieved set — deterministic, O(1) per class.

2. format_odp_block(patterns) → returns a formatted prompt section that
   shows the LLM the correct multi-hop chains to use, with SPARQL templates.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_DEFAULT_CATALOG = Path(__file__).parent.parent / "data" / "patterns" / "odps.json"


def _effective_catalog_path(override: str | None) -> str:
    """Return the catalog path to use, preferring (in order):
    1. explicit override argument
    2. ODP_CATALOG_PATH environment variable
    3. built-in default (data/patterns/odps.json)
    """
    import os
    return override or os.environ.get("ODP_CATALOG_PATH") or str(_DEFAULT_CATALOG)


@lru_cache(maxsize=4)
def _load_catalog(path: str) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def all_patterns(catalog_path: str | None = None) -> list[dict[str, Any]]:
    """Return the full ODP catalog (used for semantic pattern retrieval)."""
    return _load_catalog(_effective_catalog_path(catalog_path))


def pattern_retrieval_text(p: dict[str, Any]) -> str:
    """Build the text that represents an ODP for semantic (question-similarity)
    retrieval — mirrors how examples are embedded. Combines the human-facing
    signals: pattern name, anchor class, NL synonyms (the strongest intent cue),
    and the prose description.
    """
    syn = "; ".join(p.get("nl_synonyms") or [])
    parts = [
        p.get("pattern_name", ""),
        p.get("class_label", ""),
        syn,
        p.get("description", ""),
    ]
    return ". ".join(s for s in parts if s).strip()


def lookup_patterns_for_classes(
    class_iris: set[str],
    catalog_path: str | None = None,
    min_frequency: float = 0.0,
) -> list[dict[str, Any]]:
    """
    Return all ODP patterns whose class_iri is in class_iris.

    Parameters
    ----------
    class_iris : set of full IRI strings of the retrieved ontology classes
    catalog_path : override default catalog location
    min_frequency : filter to patterns with frequency >= this value (0 = all)
    """
    catalog = _load_catalog(_effective_catalog_path(catalog_path))
    matched = []
    seen_ids: set[str] = set()
    for p in catalog:
        if p["class_iri"] in class_iris and p["id"] not in seen_ids:
            if p.get("frequency", 1.0) >= min_frequency:
                seen_ids.add(p["id"])
                matched.append(p)
    return matched


def format_odp_block(patterns: list[dict[str, Any]]) -> str:
    """
    Format ODP patterns into a concise prompt block for inclusion in the
    generation or correction prompt.

    The block explains the multi-hop chains so the LLM does not need to
    guess how BFO reification works.
    """
    if not patterns:
        return ""

    lines = [
        "Empirical graph patterns (ODPs) for retrieved classes — use these chains, do NOT invent direct predicates:",
    ]
    for p in patterns:
        freq = p.get("frequency_pct", "")
        freq_note = f" [{freq} of instances]" if freq else ""
        lines.append(f"\n  Pattern: {p['pattern_name']}{freq_note}")
        # Show chain
        chain = p.get("chain", [])
        if chain:
            chain_parts = []
            for step in chain:
                arrow = "←" if step.get("inv") else "→"
                chain_parts.append(f"{arrow} [{step['label']}]")
            lines.append(f"  Chain:   {p['class_label']} " + " ".join(chain_parts))
        # Show SPARQL template (trimmed)
        tmpl = p.get("sparql_template", "").strip()
        if tmpl:
            lines.append("  SPARQL template:")
            for tline in tmpl.splitlines():
                lines.append(f"    {tline}")

    return "\n".join(lines)
