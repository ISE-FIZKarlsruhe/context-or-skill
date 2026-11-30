from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, asdict
from typing import Optional

import httpx
import numpy as np
from rdflib import Graph, RDF, RDFS, OWL, URIRef
from rdflib.namespace import SKOS

from .config import get_settings


IAO_DEFINITION = URIRef("http://purl.obolibrary.org/obo/IAO_0000115")
IAO_ALT_LABEL = URIRef("http://purl.obolibrary.org/obo/IAO_0000118")


@dataclass
class TermDoc:
    iri: str
    curie: str
    kind: str
    label: str
    definition: str
    alt_labels: list[str]
    domains: list[str]
    ranges: list[str]
    subclass_of: list[str]
    subproperty_of: list[str]
    text: str


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = f"ollama:{model}"

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = []
        with httpx.Client(timeout=120.0) as client:
            for text in texts:
                try:
                    r = client.post(
                        f"{self.base_url}/api/embed",
                        json={"model": self.model, "input": text},
                    )
                    r.raise_for_status()
                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 404:
                        raise RuntimeError(
                            f"Ollama embed model '{self.model}' not found. "
                            f"Pull it first: docker compose exec ollama ollama pull {self.model}"
                        ) from e
                    raise
                data = r.json()
                vectors.append(data["embeddings"][0])

        arr = np.array(vectors, dtype="float32")
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms


class OpenAIEmbedder:
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model
        self.name = f"openai:{model}"

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = []
        with httpx.Client(timeout=120.0) as client:
            for text in texts:
                r = client.post(
                    "https://api.openai.com/v1/embeddings",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model, "input": text},
                )
                r.raise_for_status()
                vectors.append(r.json()["data"][0]["embedding"])

        arr = np.array(vectors, dtype="float32")
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms


class HuggingFaceEmbedder:
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model
        self.name = f"huggingface:{model}"

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = []
        with httpx.Client(timeout=120.0) as client:
            for text in texts:
                r = client.post(
                    f"https://api-inference.huggingface.co/pipeline/feature-extraction/{self.model}",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"inputs": text, "options": {"wait_for_model": True}},
                )
                r.raise_for_status()
                result = r.json()
                # feature-extraction returns nested list for sentence-transformers;
                # mean-pool if we get a 2-D list (token-level vectors)
                if isinstance(result[0], list):
                    vec = np.mean(result, axis=0)
                else:
                    vec = result
                vectors.append(vec)

        arr = np.array(vectors, dtype="float32")
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms


class LocalEmbedder:
    """Sentence-transformers embedder — no server required, runs fully offline."""

    MODEL = "sentence-transformers/all-mpnet-base-v2"  # 768-dim, matches Ollama defaults
    _loaded: dict = {}          # one model per process: loading it takes seconds and ~0.5 GB
    # Loads run one at a time: transformers patches torch while it builds a model, and two loads
    # at once (the first requests a fresh service receives) can leave that patch in place and
    # fail. Encoding with the loaded model is safe from several threads.
    _load_lock = threading.Lock()

    def __init__(self, model: str | None = None):
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import]
        except ImportError:
            raise RuntimeError(
                "sentence-transformers not installed. "
                "Run: pip install sentence-transformers"
            )
        name = model or self.MODEL
        if name not in LocalEmbedder._loaded:
            with LocalEmbedder._load_lock:
                if name not in LocalEmbedder._loaded:
                    LocalEmbedder._loaded[name] = SentenceTransformer(name)
        self._model = LocalEmbedder._loaded[name]
        self.name = f"local:{name}"

    def embed(self, texts: list[str]) -> np.ndarray:
        arr = self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return np.array(arr, dtype="float32")


def embed_provider(settings=None) -> str:
    """The embedder's provider: EMBED_PROVIDER, else (as before that setting) LLM_PROVIDER."""
    if settings is None:
        settings = get_settings()
    return (getattr(settings, "embed_provider", "") or settings.llm_provider or "ollama").lower()


def get_embedder(settings=None):
    if settings is None:
        settings = get_settings()
    provider = embed_provider(settings)
    if provider == "openai":
        return OpenAIEmbedder(settings.openai_api_key, settings.openai_embed_model)
    if provider == "huggingface":
        return HuggingFaceEmbedder(settings.hf_api_key, settings.hf_embed_model)
    if provider == "local":
        return LocalEmbedder()
    # ollama (default) — verify Ollama is reachable AND the model is pulled
    try:
        import httpx as _httpx
        tags_r = _httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=3.0)
        tags_r.raise_for_status()
        available = [m.get("name", "") for m in tags_r.json().get("models", [])]
        model = settings.embed_model
        # Match by base name (e.g. "nomic-embed-text" matches "nomic-embed-text:latest")
        base = model.split(":")[0]
        if not any(base in a for a in available):
            raise RuntimeError(
                f"Ollama embed model '{model}' is not pulled. "
                f"Available: {available}. Pull it with: ollama pull {model}"
            )
        return OllamaEmbedder(settings.ollama_base_url, model)
    except Exception as _e:
        import warnings
        warnings.warn(
            f"Ollama embedder unavailable ({_e}). "
            "Falling back to local sentence-transformers embedder.",
            stacklevel=2,
        )
        return LocalEmbedder()


def _first_literal(g: Graph, s, predicates: list[URIRef]) -> str:
    for p in predicates:
        vals = list(g.objects(s, p))
        if vals:
            return str(vals[0])
    return ""


def _all_literals(g: Graph, s, predicates: list[URIRef]) -> list[str]:
    out = []
    seen = set()
    for p in predicates:
        for o in g.objects(s, p):
            v = str(o).strip()
            if v and v not in seen:
                out.append(v)
                seen.add(v)
    return out


def _all_uris(g: Graph, s, p: URIRef) -> list[str]:
    out = []
    seen = set()
    for o in g.objects(s, p):
        if isinstance(o, URIRef):
            v = g.namespace_manager.normalizeUri(o)
            if v not in seen:
                out.append(v)
                seen.add(v)
    return out


def fetch_ttl(url: str) -> str:
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        r = client.get(url)
        r.raise_for_status()
        return r.text


def extract_term_docs(ttl_text: str) -> list[TermDoc]:
    g = Graph()
    g.parse(data=ttl_text, format="turtle")

    terms = []
    candidates = set(g.subjects(RDF.type, OWL.Class)) | set(g.subjects(RDF.type, RDFS.Class))
    candidates |= set(g.subjects(RDF.type, OWL.ObjectProperty))
    candidates |= set(g.subjects(RDF.type, OWL.DatatypeProperty))
    candidates |= set(g.subjects(RDF.type, OWL.AnnotationProperty))
    candidates |= set(g.subjects(RDF.type, RDF.Property))

    for s in candidates:
        kinds = set(g.objects(s, RDF.type))
        if OWL.ObjectProperty in kinds:
            kind = "object_property"
        elif OWL.DatatypeProperty in kinds:
            kind = "datatype_property"
        elif OWL.AnnotationProperty in kinds:
            kind = "annotation_property"
        elif RDF.Property in kinds:
            kind = "property"
        else:
            kind = "class"

        label = _first_literal(g, s, [RDFS.label]) or g.namespace_manager.normalizeUri(s)
        definition = _first_literal(g, s, [IAO_DEFINITION, SKOS.definition, RDFS.comment])
        alt_labels = _all_literals(g, s, [SKOS.altLabel, IAO_ALT_LABEL])

        domains = _all_uris(g, s, RDFS.domain)
        ranges = _all_uris(g, s, RDFS.range)
        subclass_of = _all_uris(g, s, RDFS.subClassOf)
        subproperty_of = _all_uris(g, s, RDFS.subPropertyOf)

        curie = g.namespace_manager.normalizeUri(s)

        text = "\n".join([
            f"label: {label}",
            f"kind: {kind}",
            f"curie: {curie}",
            f"definition: {definition}",
            f"alt_labels: {', '.join(alt_labels) if alt_labels else ''}",
            f"domains: {', '.join(domains) if domains else ''}",
            f"ranges: {', '.join(ranges) if ranges else ''}",
            f"subclass_of: {', '.join(subclass_of) if subclass_of else ''}",
            f"subproperty_of: {', '.join(subproperty_of) if subproperty_of else ''}",
        ])

        terms.append(
            TermDoc(
                iri=str(s),
                curie=curie,
                kind=kind,
                label=label,
                definition=definition,
                alt_labels=alt_labels,
                domains=domains,
                ranges=ranges,
                subclass_of=subclass_of,
                subproperty_of=subproperty_of,
                text=text,
            )
        )

    terms.sort(key=lambda x: (x.kind, x.label.lower(), x.iri))
    return terms


def load_examples(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, list)
    return data


def load_or_build_terms() -> list[dict]:
    settings = get_settings()

    if os.path.exists(settings.ontology_terms_path):
        with open(settings.ontology_terms_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert isinstance(data, list)
        return data

    if os.path.exists(settings.ontology_ttl_path):
        with open(settings.ontology_ttl_path, "r", encoding="utf-8") as f:
            ttl_text = f.read()
        return [asdict(t) for t in extract_term_docs(ttl_text)]

    if settings.allow_remote_ttl:
        ttl_text = fetch_ttl(settings.mwo_ttl_url)
        return [asdict(t) for t in extract_term_docs(ttl_text)]

    return []


def build_index_files() -> dict[str, int]:
    settings = get_settings()
    os.makedirs(settings.index_dir, exist_ok=True)

    terms = load_or_build_terms()
    examples = load_examples(settings.examples_path)

    embedder = get_embedder(settings)

    term_texts = [t.get("embedding_text") or t.get("text") or "" for t in terms]
    ex_texts = [
        e.get("embedding_text") or f"question: {e['question']}\nsparql: {e['sparql']}"
        for e in examples
    ]

    term_vectors = embedder.embed(term_texts) if term_texts else np.zeros((0, 768), dtype="float32")
    ex_vectors = embedder.embed(ex_texts) if ex_texts else np.zeros((0, 768), dtype="float32")

    import faiss

    if len(term_vectors) > 0:
        term_index = faiss.IndexFlatIP(term_vectors.shape[1])
        term_index.add(term_vectors)
        faiss.write_index(term_index, os.path.join(settings.index_dir, "ontology.faiss"))

    if len(ex_vectors) > 0:
        ex_index = faiss.IndexFlatIP(ex_vectors.shape[1])
        ex_index.add(ex_vectors)
        faiss.write_index(ex_index, os.path.join(settings.index_dir, "examples.faiss"))

    with open(os.path.join(settings.index_dir, "ontology_docs.json"), "w", encoding="utf-8") as f:
        json.dump(terms, f, ensure_ascii=False, indent=2)

    with open(os.path.join(settings.index_dir, "example_docs.json"), "w", encoding="utf-8") as f:
        json.dump(examples, f, ensure_ascii=False, indent=2)

    # which embedder built the index: a retriever that embeds questions with another model would
    # search it with incomparable vectors, silently (app/retriever.py checks this file)
    write_index_meta(settings.index_dir, {
        "embedder": getattr(embedder, "name", type(embedder).__name__),
        "dim": int(term_vectors.shape[1] if len(term_vectors) else (ex_vectors.shape[1] if len(ex_vectors) else 0)),
        "ontology_terms": len(terms), "examples": len(examples),
        "ontology_terms_path": settings.ontology_terms_path if os.path.exists(settings.ontology_terms_path) else "",
        "examples_path": settings.examples_path,
    })
    return {"ontology_terms": len(terms), "examples": len(examples)}


INDEX_META = "index_meta.json"


def write_index_meta(index_dir: str, meta: dict) -> None:
    import datetime as _dt
    meta = {**meta, "built": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}
    with open(os.path.join(index_dir, INDEX_META), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def read_index_meta(index_dir: str) -> dict | None:
    p = os.path.join(index_dir, INDEX_META)
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)