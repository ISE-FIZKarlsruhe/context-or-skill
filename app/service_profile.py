"""
service_profile.py — the evaluated settings as the service's defaults.

With SERVICE_PROFILE=evaluated, which the Docker image sets (so the compose service and the MCP
server it runs have it), the REST service (app/main.py) and the MCP server (app/mcp_server.py)
fill every unset variable with the value the cross-KG study evaluated on the MatWerk KG
(scripts/crosskg/run.sh with kg_env.sh matwerk), before anything reads the settings:

    the v2 prompt (PROMPT_STYLE=v2) without a LIMIT instruction (DEFAULT_LIMIT=0)
    the local all-mpnet-base-v2 embedder (EMBED_PROVIDER=local)
    an index built as the evaluated one was, from the ontology elements and the 22 published
    queries (data/crosskg/matwerk/pool.json), in the service's own directory data/service/index
    (scripts/rebuild_indexes.sh; the evaluation's data/crosskg/matwerk/index is never written)
    the maintainers' patterns (ODP_CATALOG_PATH), retrieved by question similarity
    greedy, seeded decoding with a 32k context and at most 4,096 output tokens, reasoning off
    (gpt-oss, which cannot turn it off: its lowest effort, as evaluated; app/rag.py)

A variable that is set (e.g. in .env) wins, and an INDEX_DIR of your own keeps the embedder that
built it (EMBED_PROVIDER, else LLM_PROVIDER, as before that setting existed). `report()` lists where
the effective settings differ from this profile, and /health shows it. Without
SERVICE_PROFILE=evaluated nothing is filled in: a locally started `uvicorn app.main:app` keeps the
library defaults, and so do scripts that import app.* (the evaluation scripts set their own values).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROFILE: dict[str, str] = {
    "PROMPT_STYLE": "v2",
    "DEFAULT_LIMIT": "0",
    "EMBED_PROVIDER": "local",
    "INDEX_DIR": str(ROOT / "data" / "service" / "index"),
    "EXAMPLES_PATH": str(ROOT / "data" / "crosskg" / "matwerk" / "pool.json"),
    "ONTOLOGY_TERMS_PATH": str(ROOT / "data" / "ontology" / "ontology_terms.json"),
    "ODP_CATALOG_PATH": str(ROOT / "data" / "patterns" / "matwerk_maintainer_patterns.json"),
    "OLLAMA_NUM_CTX": "32768",
    "OLLAMA_NUM_PREDICT": "4096",
    "OLLAMA_TEMPERATURE": "0",
    "OLLAMA_SEED": "42",
    "OLLAMA_THINK": "false",
    "KGQ_CACHE_DIR": str(ROOT / "data" / "kgq_cache"),
}


def enabled() -> bool:
    """The profile applies only with SERVICE_PROFILE=evaluated (set in the Docker image)."""
    return os.getenv("SERVICE_PROFILE", "").strip().lower() == "evaluated"


def _same(k: str, a: str, b: str) -> bool:
    if k.endswith(("_PATH", "_DIR")):
        try:
            return Path(a).resolve() == Path(b).resolve()
        except OSError:
            return a == b
    return a.strip().lower() == b.strip().lower()


def apply() -> None:
    """Fill every unset profile variable with the evaluated value (idempotent); nothing unless
    the profile is enabled."""
    if not enabled():
        return
    index = os.environ.get("INDEX_DIR")
    own_index = bool(index) and not _same("INDEX_DIR", index, PROFILE["INDEX_DIR"])
    for k, v in PROFILE.items():
        if k == "EMBED_PROVIDER" and own_index:
            continue          # e.g. an earlier .env's index, built with Ollama's embedder
        os.environ.setdefault(k, v)


def report() -> dict:
    """Whether the profile is on, the effective settings that differ from it, and missing files."""
    diff = {k: {"evaluated": v, "effective": os.environ.get(k) or "(unset: the library default)"}
            for k, v in PROFILE.items() if not _same(k, os.environ.get(k, ""), v)}
    missing = [k for k in ("INDEX_DIR", "EXAMPLES_PATH", "ONTOLOGY_TERMS_PATH", "ODP_CATALOG_PATH")
               if not os.environ.get(k) or not Path(os.environ[k]).exists()]
    index = Path(os.environ.get("INDEX_DIR") or "")
    if os.environ.get("INDEX_DIR") and index.is_dir() and not (index / "examples.faiss").exists():
        missing.append("INDEX_DIR/examples.faiss")
    return {"enabled": enabled(), "matches_evaluation": enabled() and not diff and not missing,
            "differences": diff, "missing": missing}


apply()
