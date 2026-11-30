from __future__ import annotations

import hashlib
import json
import os
import threading

import numpy as np
import faiss

from .config import get_settings
from .ontology_index import get_embedder, read_index_meta

# the embedded pattern catalog, per (embedder, catalog texts): see Retriever._ensure_pattern_index
_PATTERN_MATS: dict[tuple, np.ndarray] = {}
_PATTERN_LOCK = threading.Lock()


class IndexEmbedderMismatch(RuntimeError):
    """The index was built with another embedder than the one that embeds the questions."""


class Retriever:
    def __init__(self):
        settings = get_settings()
        self.settings = settings
        self.embedder = get_embedder(settings)
        # An index records the embedder that built it (index_meta.json, written by
        # build_index_files); searching it with another model's vectors returns wrong neighbours
        # without any error, so refuse. Indexes built before the record existed are not checked.
        meta = read_index_meta(settings.index_dir) or {}
        built, used = meta.get("embedder"), getattr(self.embedder, "name", None)
        if built and used and built != used:
            raise IndexEmbedderMismatch(
                f"the index in {settings.index_dir} was built with {built}, but questions are embedded "
                f"with {used}: rebuild it (POST /index/rebuild or scripts/rebuild_indexes.sh) or set "
                f"EMBED_PROVIDER to the embedder that built it")

        ontology_docs = os.path.join(settings.index_dir, "ontology_docs.json")
        example_docs = os.path.join(settings.index_dir, "example_docs.json")
        self.ontology_docs = json.load(open(ontology_docs, "r", encoding="utf-8")) if os.path.exists(ontology_docs) else []
        self.example_docs = json.load(open(example_docs, "r", encoding="utf-8")) if os.path.exists(example_docs) else []
        self.ontology_index = faiss.read_index(os.path.join(settings.index_dir, "ontology.faiss")) if os.path.exists(os.path.join(settings.index_dir, "ontology.faiss")) else None
        self.example_index = faiss.read_index(os.path.join(settings.index_dir, "examples.faiss")) if os.path.exists(os.path.join(settings.index_dir, "examples.faiss")) else None

    def _query(self, text: str) -> np.ndarray:
        return self.embedder.embed([text])

    def search_terms(self, text: str, k: int = 10) -> list[dict]:
        if k <= 0 or not self.ontology_index or not self.ontology_docs:
            return []
        q = self._query(text)
        scores, idx = self.ontology_index.search(q, min(k, len(self.ontology_docs)))
        out = []
        for score, i in zip(scores[0], idx[0]):
            if i < 0:
                continue
            doc = dict(self.ontology_docs[i])
            doc["score"] = float(score)
            out.append(doc)
        return out

    def search_examples(self, text: str, k: int = 3, exclude_ids: list[str] | None = None) -> list[dict]:
        if k <= 0 or not self.example_index or not self.example_docs:
            return []
        exclude = set(exclude_ids or [])
        # Over-fetch so that excluded (leave-one-out) docs can be dropped while
        # still returning k results.
        fetch = min(k + len(exclude) + 1, len(self.example_docs))
        q = self._query(text)
        scores, idx = self.example_index.search(q, fetch)
        out = []
        for score, i in zip(scores[0], idx[0]):
            if i < 0:
                continue
            doc = dict(self.example_docs[i])
            if doc.get("id") in exclude:
                continue
            doc["score"] = float(score)
            out.append(doc)
            if len(out) >= k:
                break
        return out

    # ── semantic ODP retrieval (patterns treated like examples) ───────────────
    def _ensure_pattern_index(self) -> None:
        """Lazily embed the ODP catalog once, in the SAME vector space as queries
        (uses self.embedder), so dimensions always match regardless of which
        embedder built the FAISS indexes. Cached on the instance, and the matrix per
        process (keyed by embedder and catalog texts): the service builds a Retriever
        per request and would otherwise re-embed the catalog for every question."""
        if getattr(self, "_pattern_built", False):
            return
        from .patterns import all_patterns, pattern_retrieval_text
        docs = all_patterns()
        texts = [pattern_retrieval_text(p) for p in docs]
        if not texts:
            self._pattern_docs, self._pattern_mat = [], None
            self._pattern_built = True
            return
        key = (getattr(self.embedder, "name", None) or type(self.embedder).__name__,
               hashlib.sha1("\x1e".join(texts).encode("utf-8")).hexdigest())
        with _PATTERN_LOCK:
            mat = _PATTERN_MATS.get(key)
            if mat is None:
                mat = np.asarray(self.embedder.embed(texts), dtype="float32")
                norms = np.linalg.norm(mat, axis=1, keepdims=True)
                norms[norms == 0] = 1.0
                mat = mat / norms  # L2-normalized for cosine similarity
                mat.setflags(write=False)
                _PATTERN_MATS[key] = mat
        self._pattern_docs = docs
        self._pattern_mat = mat
        self._pattern_built = True

    def search_patterns(self, text: str, k: int = 3) -> list[dict]:
        """Return the top-k ODP patterns by cosine similarity to the question —
        the semantic analogue of search_examples, keyed on each pattern's
        pattern_name/class/nl_synonyms/description."""
        if k is None or k <= 0:
            return []
        self._ensure_pattern_index()
        if not self._pattern_docs or self._pattern_mat is None:
            return []
        q = np.asarray(self._query(text), dtype="float32").reshape(1, -1)
        q = q / (np.linalg.norm(q) + 1e-9)
        sims = (self._pattern_mat @ q.T).ravel()
        order = np.argsort(-sims)[:k]
        out = []
        for i in order:
            doc = dict(self._pattern_docs[int(i)])
            doc["score"] = float(sims[int(i)])
            out.append(doc)
        return out
