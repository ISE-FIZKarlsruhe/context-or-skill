"""
configs.py — the eight evaluated configurations, as the service runs them.

The cross-KG study (scripts/crosskg, scripts/eval_odp_ablation.py: CONFIGS s0-s5, AGENT_CONFIGS a1/a2)
compares six single passes and two agents. The REST endpoint /ask and the MCP tools `ask` and
`generate_sparql` run the same settings through `config`:

    S0 zero-shot · S1 ontology elements · S2 SPARQL query examples · S3 patterns ·
    S4 = S1 + S2 · S5 = S1 + S2 + S3 · A1 LLM-guided agent · A2 skill-guided agent

Every single pass is one LLM call without properties read from the live graph and without a
correction round; the agents get the context of S5 and the five kgq actions (at most ten replies).
tests/test_service.py checks that these settings equal the evaluation's.
"""
from __future__ import annotations

# the retrieval of the patterns: the three most similar to the question (all configurations that use them)
_PATTERNS = dict(use_odp=True, odp_retrieval="semantic", top_k_odp=3)
_NO_PATTERNS = dict(use_odp=False, odp_retrieval="class", top_k_odp=0)
_COMMON = dict(use_live_props=False, use_correction=False)

SINGLE_PASS: dict[str, dict] = {
    "S0": dict(top_k_terms=0, top_k_examples=0, use_examples=False, **_NO_PATTERNS, **_COMMON),
    "S1": dict(top_k_terms=10, top_k_examples=0, use_examples=False, **_NO_PATTERNS, **_COMMON),
    "S2": dict(top_k_terms=0, top_k_examples=3, use_examples=True, **_NO_PATTERNS, **_COMMON),
    "S3": dict(top_k_terms=0, top_k_examples=0, use_examples=False, **_PATTERNS, **_COMMON),
    "S4": dict(top_k_terms=10, top_k_examples=3, use_examples=True, **_NO_PATTERNS, **_COMMON),
    "S5": dict(top_k_terms=10, top_k_examples=3, use_examples=True, **_PATTERNS, **_COMMON),
}

_AGENT_CONTEXT = ("terms", "examples", "odps")           # the retrieved context of S5
AGENTS: dict[str, dict] = {
    "A1": dict(tools="all", context=_AGENT_CONTEXT, method="free", tolerant=True,
               odp_retrieval="semantic", top_k_odp=3, max_steps=10),
    "A2": dict(tools="all", context=_AGENT_CONTEXT, method="skill", tolerant=None,
               odp_retrieval="semantic", top_k_odp=3, max_steps=10),
}

NAMES = {
    "S0": "zero-shot", "S1": "ontology elements", "S2": "SPARQL query examples", "S3": "patterns",
    "S4": "ontology elements + SPARQL query examples", "S5": "ontology elements + SPARQL query examples + patterns",
    "A1": "LLM-guided agent", "A2": "skill-guided agent",
    "custom": "the request's own flags (use_examples, use_live_props, use_odp, use_correction, top_k_*)",
}
CONFIGS = tuple(SINGLE_PASS) + tuple(AGENTS)


def normalize(config: str | None) -> str | None:
    """'s2' -> 'S2', 'Custom' -> 'custom'; None stays None; anything else raises ValueError."""
    if config is None:
        return None
    c = config.strip()
    if c.lower() == "custom":
        return "custom"
    if c.upper() in CONFIGS:
        return c.upper()
    raise ValueError(f"unknown config {config!r}: use one of {', '.join(CONFIGS)} or 'custom'")
