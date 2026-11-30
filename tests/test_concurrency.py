"""The service runs requests in a thread pool: what agents and requests share must stay apart."""
import json
import sys
import threading
import time
import types

import numpy as np
import pytest


# ── kgq output: every agent captures its own ────────────────────────────────
def test_concurrent_agents_capture_only_their_own_kgq_output():
    from app.agent import KGAgent
    agents = [KGAgent(endpoint="http://kg.example/sparql") for _ in range(2)]
    for ag in agents:
        # a kgq command (defined in the agent's kgq copy, so it uses that copy's print) that prints
        # slowly, so that the two calls overlap
        exec("def cmd_echo(args):\n"
             "    for i in range(6):\n"
             "        print(args.text + str(i))\n"
             "        time.sleep(0.01)\n", ag.kgq.__dict__)
    stdout = sys.stdout
    out = {}

    def run(ag, text):
        out[text] = ag._kgq_once(ag.kgq.cmd_echo, text=text)

    threads = [threading.Thread(target=run, args=(ag, t)) for ag, t in zip(agents, "AB")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert out["A"].split() == [f"A{i}" for i in range(6)]
    assert out["B"].split() == [f"B{i}" for i in range(6)]
    assert sys.stdout is stdout                  # the process's stdout is never swapped


# ── kgq cache: concurrent writes in one process ─────────────────────────────
def test_concurrent_cache_writes_keep_the_cache(tmp_path):
    from app.agent import load_kgq
    mods = [load_kgq(tmp_path) for _ in range(2)]
    seed = {f"s{i}": "x" * 40 for i in range(2000)}
    mods[0]._save("labels.json", seed)
    errors = []

    def write(mod, tag):
        try:
            for i in range(40):
                mod._merge_save("labels.json", {f"{tag}{i}": "y"})
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))

    threads = [threading.Thread(target=write, args=(m, t)) for m, t in zip(mods, "AB")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    with open(tmp_path / "labels.json", encoding="utf-8") as f:
        final = json.load(f)
    assert set(seed) <= set(final)               # a failed read never drops the cache
    assert not list(tmp_path.glob("*.tmp"))


# ── the embedder model is loaded once ───────────────────────────────────────
def test_local_embedder_loads_its_model_once(monkeypatch):
    from app.ontology_index import LocalEmbedder
    built = []

    class FakeST:
        def __init__(self, name):
            time.sleep(0.05)
            built.append(name)

    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        types.SimpleNamespace(SentenceTransformer=FakeST))
    monkeypatch.setattr(LocalEmbedder, "_loaded", {})
    threads = [threading.Thread(target=LocalEmbedder, args=("fake-model",)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert built == ["fake-model"]


# ── the pattern catalog is embedded once per process ────────────────────────
def test_pattern_matrix_is_reused_across_retrievers(monkeypatch, tmp_path):
    import app.patterns
    import app.retriever as retr
    calls = []

    class FakeEmbedder:
        name = "fake:embedder"

        def embed(self, texts):
            calls.append(len(texts))
            return np.array([[float(len(t)), 1.0, 0.5] for t in texts], dtype="float32")

    pats = [{"pattern_name": f"p{i}", "class_label": "c", "description": "d" * i} for i in range(3)]
    monkeypatch.setattr(app.patterns, "all_patterns", lambda: pats)
    monkeypatch.setattr(retr, "get_settings", lambda: types.SimpleNamespace(index_dir=str(tmp_path)))
    monkeypatch.setattr(retr, "get_embedder", lambda s: FakeEmbedder())
    monkeypatch.setattr(retr, "_PATTERN_MATS", {})
    first = retr.Retriever().search_patterns("q", k=2)
    second = retr.Retriever().search_patterns("q", k=2)
    assert first == second and len(first) == 2
    assert calls.count(3) == 1                   # the catalog once; each question once
    first[0]["pattern_name"] = "changed"         # results are copies
    assert retr.Retriever().search_patterns("q", k=2)[0]["pattern_name"] != "changed"
