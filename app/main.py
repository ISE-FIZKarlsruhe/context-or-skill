import importlib.util
import json
import os

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from . import service_profile  # noqa: F401  (the evaluated defaults, before the settings load)
from . import configs, service
from .config import get_settings
from .models import LEGACY_FLAGS, AskRequest, AskResponse, IndexResponse
from .ontology_index import build_index_files, embed_provider, read_index_meta

app = FastAPI(title="MatWerk Knowledge Graph — NL→SPARQL RAG", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health(response: Response) -> dict:
    """Status, the default configuration, the index, and how far the effective settings are from
    the evaluated ones (app/service_profile.py). HTTP 503 ("error") when no request can succeed:
    the embedder is not installed (an image built before it was added), the index was built with
    another embedder, or DEFAULT_CONFIG is not a configuration. "degraded" (HTTP 200): an index or
    data file is missing, so retrieval returns nothing (run scripts/rebuild_indexes.sh)."""
    settings = get_settings()
    embedder = embed_provider(settings)
    problems = []
    if embedder == "local" and importlib.util.find_spec("sentence_transformers") is None:
        problems.append("EMBED_PROVIDER=local, but sentence-transformers is not installed: rebuild "
                        "the image (docker compose up -d --build)")
    meta = read_index_meta(settings.index_dir)
    if meta and not str(meta.get("embedder", "")).startswith(embedder + ":"):
        problems.append(f"the index was built with {meta.get('embedder')}, but questions are embedded "
                        f"with {embedder}: rebuild it or set EMBED_PROVIDER")
    try:
        configs.normalize(settings.default_config or "A1")
    except ValueError:
        problems.append(f"DEFAULT_CONFIG={settings.default_config!r} is not a configuration")
    index_files = any(os.path.exists(os.path.join(settings.index_dir, f))
                      for f in ("ontology.faiss", "examples.faiss"))
    profile = service_profile.report()
    if problems:
        response.status_code = 503
    return {
        "status": "error" if problems else ("degraded" if profile["missing"] or not index_files else "ok"),
        "problems": problems,
        "provider": settings.llm_provider,
        "model": settings.gen_model,
        "default_config": settings.default_config,
        "embedder": embedder,
        "index_dir": settings.index_dir,
        # the index's record of how it was built; an index without one cannot be checked
        "index": meta or ("unverified: no index_meta.json" if index_files else "missing"),
        "profile": profile,
    }


@app.get("/configs")
def list_configs() -> dict:
    """The configurations /ask accepts (app/configs.py) and the service default."""
    return {"default": get_settings().default_config,
            "configs": [{"id": c, "name": configs.NAMES[c]} for c in configs.CONFIGS + ("custom",)]}


@app.post("/index/rebuild", response_model=IndexResponse)
def rebuild_index() -> IndexResponse:
    try:
        stats = build_index_files()
        return IndexResponse(status="ok", **stats)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    try:
        # model field encodes "provider|modelname" (e.g. "openai|gpt-4o")
        # Reject obviously invalid values (e.g. "[object Object]" from broken JS)
        VALID_PROVIDERS = {"ollama", "openai", "gemini", "anthropic", "huggingface"}
        provider, model = None, None
        if req.model and "|" in req.model:
            p, m = req.model.split("|", 1)
            if p in VALID_PROVIDERS and m.strip():
                provider, model = p, m.strip()
        # plain model name without provider prefix — keep as-is
        try:
            config = service.resolve_config(req.config, bool(req.model_fields_set & LEGACY_FLAGS))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        out = service.answer(
            req.question, config,
            execute=req.execute,
            provider=provider,
            model=model,
            legacy=dict(top_k_terms=req.top_k_terms, top_k_examples=req.top_k_examples,
                        use_examples=req.use_examples, use_live_props=req.use_live_props,
                        use_odp=req.use_odp, use_correction=req.use_correction),
            exclude_example_ids=req.exclude_example_ids,
            include_trace=req.include_trace,
        )
        return AskResponse(**out)
    except HTTPException:
        raise
    except service.ServiceUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _key_set(key: str | None) -> bool:
    """An API key is set: not empty, and not a placeholder of .env.example ('sk-...', 'AIza...')."""
    k = (key or "").strip()
    return bool(k) and not k.endswith("...")


@app.get("/models")
def list_models():
    """List all available models across all configured providers (for UI dropdowns)."""
    settings = get_settings()
    models = []

    # Ollama — list every pulled model
    ollama_ok = False
    try:
        with httpx.Client(timeout=5.0) as client:
            r = client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            if r.status_code == 200:
                ollama_ok = True
                for m in r.json().get("models", []):
                    models.append({
                        "provider": "ollama",
                        "model": m["name"],
                        "active": settings.llm_provider == "ollama" and m["name"].split(":")[0] == settings.gen_model.split(":")[0],
                        "available": True,
                    })
    except Exception:
        pass

    if not ollama_ok:
        models.append({
            "provider": "ollama",
            "model": settings.gen_model,
            "active": settings.llm_provider == "ollama",
            "available": False,
        })

    # Cloud providers — show configured model; available = an API key is set (not the template's placeholder)
    cloud = [
        ("openai",      settings.openai_gen_model,    _key_set(settings.openai_api_key)),
        ("gemini",      settings.gemini_gen_model,     _key_set(settings.gemini_api_key)),
        ("anthropic",   settings.anthropic_gen_model,  _key_set(settings.anthropic_api_key)),
        ("huggingface", settings.hf_gen_model,         _key_set(settings.hf_api_key)),
    ]
    for provider, model, has_key in cloud:
        models.append({
            "provider": provider,
            "model": model,
            "active": settings.llm_provider == provider,
            "available": has_key,
        })

    return {"active_provider": settings.llm_provider, "models": models}


@app.get("/examples")
def list_examples():
    settings = get_settings()
    if not os.path.exists(settings.examples_path):
        return {"examples": []}
    with open(settings.examples_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {
        "examples": [
            {"id": item.get("id"), "question": item.get("question", ""), "sparql": item.get("sparql", "")}
            for item in data
        ]
    }