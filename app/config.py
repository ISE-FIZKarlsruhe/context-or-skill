from functools import lru_cache
from pydantic import BaseModel
import os


class Settings(BaseModel):
    # "ollama" | "openai" | "gemini" | "anthropic" | "huggingface"
    llm_provider: str = os.getenv("LLM_PROVIDER", "ollama")

    # Ollama (local); the default model is the best open model of the evaluation (Qwen3.5 27B)
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
    gen_model: str = os.getenv("GEN_MODEL", "qwen3.5:27b")
    embed_model: str = os.getenv("EMBED_MODEL", "nomic-embed-text")

    # Embedder of the retrieval indexes: "local" (sentence-transformers all-mpnet-base-v2, as
    # evaluated) | "ollama" (EMBED_MODEL) | "openai" | "huggingface"; empty = follow LLM_PROVIDER
    # ("local" there also selects the local embedder), as before this setting existed.
    embed_provider: str = os.getenv("EMBED_PROVIDER", "")

    # The configuration /ask and the MCP tools run when a request names none (app/configs.py):
    # S0-S5 (single pass) or A1/A2 (agents). A1 with Qwen3.5 27B was the best open combination.
    default_config: str = os.getenv("DEFAULT_CONFIG", "A1")

    # OpenAI
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_gen_model: str = os.getenv("OPENAI_GEN_MODEL", "gpt-4o")
    openai_embed_model: str = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")

    # Google Gemini
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_gen_model: str = os.getenv("GEMINI_GEN_MODEL", "gemini-2.0-flash")
    gemini_embed_model: str = os.getenv("GEMINI_EMBED_MODEL", "text-embedding-004")

    # Anthropic Claude
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_gen_model: str = os.getenv("ANTHROPIC_GEN_MODEL", "claude-sonnet-4-6")

    # HuggingFace
    hf_api_key: str = os.getenv("HF_API_KEY", "")
    hf_gen_model: str = os.getenv("HF_GEN_MODEL", "mistralai/Mistral-7B-Instruct-v0.2")
    hf_embed_model: str = os.getenv("HF_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    mwo_ttl_url: str = os.getenv("MWO_TTL_URL", "https://ise-fizkarlsruhe.github.io/mwo/ontology.ttl")
    sparql_endpoint: str = os.getenv("SPARQL_ENDPOINT", "https://nfdi.fiz-karlsruhe.de/matwerk/sparql")
    index_dir: str = os.getenv("INDEX_DIR", "/app/data/index")
    examples_path: str = os.getenv("EXAMPLES_PATH", "/app/data/examples/examples.json")

    ontology_ttl_path: str = os.getenv("ONTOLOGY_TTL_PATH", "/app/data/ontology/ontology.ttl")
    ontology_terms_path: str = os.getenv("ONTOLOGY_TERMS_PATH", "/app/data/ontology/ontology_terms.json")

    default_limit: int = int(os.getenv("DEFAULT_LIMIT", "50"))
    allow_remote_ttl: bool = os.getenv("ALLOW_REMOTE_TTL", "true").lower() == "true"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()