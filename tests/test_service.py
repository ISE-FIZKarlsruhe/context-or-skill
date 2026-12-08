"""The service runs the evaluated configurations (app/configs.py, app/service.py)."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent

from app import configs  # noqa: E402


# ── the configurations equal the evaluation's ───────────────────────────────
def _evaluation_configs() -> dict:
    """CONFIGS s0-s5 and AGENT_CONFIGS a1/a2 of scripts/eval_odp_ablation.py (in a subprocess:
    importing it sets environment variables for an evaluation run)."""
    code = (
        "import json, sys; sys.path.insert(0, 'scripts'); import eval_odp_ablation as ev; "
        "print(json.dumps({'sp': {k: ev.CONFIGS[k] for k in ['s0','s1','s2','s3','s4','s5']}, "
        "'ag': {k: ev.AGENT_CONFIGS[k] for k in ['a1','a2']}}, default=list))"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("PROMPT_STYLE", "ODP_CATALOG_PATH")}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_single_pass_settings_equal_the_evaluation():
    ev = _evaluation_configs()["sp"]
    for c, mine in configs.SINGLE_PASS.items():
        theirs = ev[c.lower()]
        for k, v in mine.items():
            assert theirs.get(k) == v, (c, k, theirs.get(k), v)


def test_agent_settings_equal_the_evaluation():
    ev = _evaluation_configs()["ag"]
    for c, mine in configs.AGENTS.items():
        theirs = ev[c.lower()]
        assert theirs["tools"] == mine["tools"]
        assert list(theirs["context"]) == list(mine["context"])
        assert theirs.get("method", "free") == mine["method"]
        assert theirs.get("tolerant") == mine["tolerant"]
        assert theirs["retrieval"] == {"odp_retrieval": mine["odp_retrieval"], "top_k_odp": mine["top_k_odp"]}
        assert mine["max_steps"] == 10              # scripts/crosskg/run.sh MAX_STEPS


def test_normalize():
    assert configs.normalize("s2") == "S2" and configs.normalize(" a1 ") == "A1"
    assert configs.normalize("Custom") == "custom" and configs.normalize(None) is None
    with pytest.raises(ValueError):
        configs.normalize("S9")


# ── /ask routes a request to the configuration ──────────────────────────────
class _FakePipeline:
    calls: list = []
    chat = staticmethod(lambda *a, **kw: "the answer")     # the summary call

    def __init__(self):
        self.retriever = SimpleNamespace(search_terms=lambda q, k=10: [{"iri": "t", "k": k}],
                                         search_examples=lambda q, k=3, exclude_ids=None: [{"id": "e", "k": k}])
        self.generator = SimpleNamespace(chat=_FakePipeline.chat)

    def answer(self, question, **kw):
        _FakePipeline.calls.append(kw)
        return {"question": question, "retrieved_terms": [], "retrieved_examples": [],
                "sparql": "SELECT * WHERE { ?s ?p ?o }", "validation": {"ok": True, "issues": [],
                "unknown_iris": []}, "results": None, "answer": None, "execution_error": None,
                "correction_log": []}


class _FakeAgent:
    calls: list = []
    inits: list = []
    fail = False                                            # raise as an endpoint outage does

    def __init__(self, endpoint=None, pipeline=None, **kw):
        self.pipeline = pipeline
        _FakeAgent.inits.append(kw)

    def answer(self, question, **kw):
        _FakeAgent.calls.append(kw)
        if _FakeAgent.fail:
            from app.agent import EndpointUnavailable
            raise EndpointUnavailable("1 tool call(s) failed on the endpoint")
        return {"question": question, "sparql": "SELECT ?e WHERE { ?p <http://ex.org/e> ?e }",
                "validation": {"ok": True, "issues": [], "unknown_iris": []}, "steps": 4,
                "tool_calls": {"SEARCH": 1, "RUN": 1}, "format_errors": 0, "forced_final": False,
                "trace": [{"action": "SEARCH"}]}


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient
    import app.agent
    import app.main
    import app.service
    _FakePipeline.calls.clear()
    _FakeAgent.calls.clear()
    _FakeAgent.inits.clear()
    monkeypatch.setattr(_FakeAgent, "fail", False)
    monkeypatch.setattr(_FakePipeline, "chat", staticmethod(lambda *a, **kw: "the answer"))
    monkeypatch.setattr(app.service, "RAGPipeline", _FakePipeline)
    monkeypatch.setattr(app.agent, "KGAgent", _FakeAgent)
    monkeypatch.setattr(app.service, "execute_sparql",
                        lambda ep, q: {"head": {"vars": ["e"]}, "results": {"bindings": []}})
    monkeypatch.setattr(app.service, "get_settings",
                        lambda: SimpleNamespace(default_config="S2", sparql_endpoint="http://kg.example/sparql"))
    return TestClient(app.main.app)


@pytest.mark.parametrize("config", list(configs.SINGLE_PASS))
def test_single_pass_runs_its_settings(client, config):
    r = client.post("/ask", json={"question": "q", "config": config.lower()})
    assert r.status_code == 200, r.text
    assert r.json()["config"] == config
    kw = _FakePipeline.calls[-1]
    assert kw["gate_on_iris"] is False and kw["execute"] is True
    for k, v in configs.SINGLE_PASS[config].items():
        assert kw[k] == v, (k, kw[k], v)


@pytest.mark.parametrize("config,method", [("A1", "free"), ("A2", "skill")])
def test_agent_runs_with_the_context_of_s5(client, config, method):
    r = client.post("/ask", json={"question": "q", "config": config, "include_trace": True})
    assert r.status_code == 200, r.text
    body = r.json()
    kw = _FakeAgent.calls[-1]
    assert kw["method"] == method and kw["max_steps"] == 10 and kw["tools"] == "all"
    assert tuple(kw["context"]) == ("terms", "examples", "odps")
    assert kw["odp_retrieval"] == "semantic" and kw["top_k_odp"] == 3
    assert body["config"] == config and body["sparql"].startswith("SELECT")
    assert body["results"] is not None and body["answer"] == "the answer"
    assert body["agent"]["steps"] == 4 and body["agent"]["trace"]
    assert body["retrieved_terms"][0]["k"] == 10 and body["retrieved_examples"][0]["k"] == 3
    # as in every evaluated A1/A2 run (scripts/crosskg/run.sh --lenient-skips)
    assert _FakeAgent.inits[-1].get("lenient_skips") is True


def test_endpoint_outage_during_an_episode_is_503(client):
    _FakeAgent.fail = True
    r = client.post("/ask", json={"question": "q", "config": "A1"})
    assert r.status_code == 503 and "endpoint" in r.json()["detail"]


def test_a_failed_summary_keeps_the_query_and_rows(client, monkeypatch):
    def boom(*a, **kw):
        raise TimeoutError("timed out")
    monkeypatch.setattr(_FakePipeline, "chat", staticmethod(boom))
    r = client.post("/ask", json={"question": "q", "config": "A1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sparql"] and body["results"] is not None
    assert body["answer"] is None and "timed out" in body["answer_error"]


def test_the_summary_sees_at_most_50_rows(client, monkeypatch):
    import app.service
    seen = []
    monkeypatch.setattr(_FakePipeline, "chat", staticmethod(lambda s, user, *a: seen.append(json.loads(user)) or "ok"))
    rows = [{"e": {"type": "literal", "value": str(i)}} for i in range(120)]
    monkeypatch.setattr(app.service, "execute_sparql",
                        lambda ep, q: {"head": {"vars": ["e"]}, "results": {"bindings": rows}})
    body = client.post("/ask", json={"question": "q", "config": "A2"}).json()
    assert len(body["results"]["results"]["bindings"]) == 120          # the response keeps all
    assert len(seen[-1]["results"]["results"]["bindings"]) == 50
    assert seen[-1]["rows_total"] == 120 and seen[-1]["rows_shown"] == 50


def test_no_config_runs_the_default(client):
    r = client.post("/ask", json={"question": "q"})
    assert r.status_code == 200 and r.json()["config"] == "S2"
    assert _FakePipeline.calls[-1]["execute"] is True     # a named configuration executes


def test_earlier_flags_run_custom(client):
    r = client.post("/ask", json={"question": "q", "use_odp": False, "top_k_terms": 5})
    assert r.status_code == 200 and r.json()["config"] == "custom"
    kw = _FakePipeline.calls[-1]
    assert kw["use_odp"] is False and kw["use_live_props"] is True and kw["top_k_terms"] == 5
    assert "gate_on_iris" not in kw                       # the earlier pipeline's gating
    assert kw["execute"] is False                         # the earlier default


@pytest.mark.parametrize("field", [{"top_k_terms": 5}, {"top_k_examples": 2}, {"limit": 10}])
def test_earlier_k_fields_run_custom(client, field):
    r = client.post("/ask", json={"question": "q", "execute": True, **field})
    assert r.status_code == 200 and r.json()["config"] == "custom"
    assert _FakePipeline.calls[-1]["execute"] is True


def test_unknown_config_is_rejected(client):
    assert client.post("/ask", json={"question": "q", "config": "S9"}).status_code == 422


def test_a_bad_default_config_is_a_server_error(client, monkeypatch):
    import app.service
    monkeypatch.setattr(app.service, "get_settings",
                        lambda: SimpleNamespace(default_config="S9", sparql_endpoint="http://kg.example/sparql"))
    r = client.post("/ask", json={"question": "q"})
    assert r.status_code == 500 and "DEFAULT_CONFIG" in r.json()["detail"]


def test_configs_endpoint(client):
    body = client.get("/configs").json()
    assert [c["id"] for c in body["configs"]] == list(configs.CONFIGS) + ["custom"]


# ── a single pass executes its query as written (read-only) ─────────────────
def _pipeline(monkeypatch, executed):
    import app.rag as rag
    pipe = object.__new__(rag.RAGPipeline)
    pipe.settings = SimpleNamespace(default_limit=0, sparql_endpoint="http://kg.example/sparql")
    known = {"iri": "http://known.example/C", "kind": "class", "label": "c", "curie": "k:C",
             "definition": "", "score": 1.0}
    pipe.retriever = SimpleNamespace(search_terms=lambda q, k=10: [known] if k else [],
                                     search_examples=lambda q, k=3, exclude_ids=None: [])
    replies = iter(["SELECT ?x WHERE { ?x a <http://other.example/D> }", "summary"])
    pipe.generator = SimpleNamespace(chat=lambda *a, **kw: next(replies), last_usage={})
    monkeypatch.setattr(rag, "execute_sparql", lambda ep, q: executed.append(q) or {"results": {"bindings": []}})
    return pipe


@pytest.mark.parametrize("gate,runs", [(False, True), (True, False)])
def test_gate_on_iris(monkeypatch, gate, runs):
    executed: list = []
    pipe = _pipeline(monkeypatch, executed)
    out = pipe.answer("q", execute=True, top_k_terms=10, use_examples=False, use_live_props=False,
                      use_odp=False, use_correction=False, gate_on_iris=gate)
    v = out["validation"]
    assert bool(executed) is runs and v["ok"] is runs  # `ok`: the check the query was run under
    if gate:
        assert v["unknown_iris"]                       # the earlier pipeline: the context check
    else:                                              # S0-S5: read-only check; context beside it
        assert v["in_context"] is False and v["context_unknown_iris"]


def test_a_write_query_is_never_executed(monkeypatch):
    import app.rag as rag
    executed: list = []
    pipe = _pipeline(monkeypatch, executed)
    pipe.generator = SimpleNamespace(chat=lambda *a, **kw: "DELETE WHERE { ?s ?p ?o }", last_usage={})
    pipe.answer("q", execute=True, top_k_terms=0, use_examples=False, use_live_props=False,
                use_odp=False, use_correction=False, gate_on_iris=False)
    assert not executed


# ── an index refuses another embedder ───────────────────────────────────────
def test_index_embedder_mismatch(monkeypatch, tmp_path):
    import app.retriever as retr
    from app.ontology_index import write_index_meta
    monkeypatch.setattr(retr, "get_settings", lambda: SimpleNamespace(index_dir=str(tmp_path)))
    monkeypatch.setattr(retr, "get_embedder", lambda s: SimpleNamespace(name="local:all-mpnet-base-v2"))
    retr.Retriever()                                    # no record: an older index, not checked
    write_index_meta(str(tmp_path), {"embedder": "local:all-mpnet-base-v2"})
    retr.Retriever()                                    # the same embedder
    write_index_meta(str(tmp_path), {"embedder": "ollama:nomic-embed-text"})
    with pytest.raises(retr.IndexEmbedderMismatch):
        retr.Retriever()


def test_service_profile_fills_only_unset(monkeypatch):
    from app import service_profile
    monkeypatch.setenv("SERVICE_PROFILE", "evaluated")
    monkeypatch.setenv("DEFAULT_LIMIT", "50")
    for k in ("PROMPT_STYLE", "INDEX_DIR", "EMBED_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    service_profile.apply()
    assert os.environ["DEFAULT_LIMIT"] == "50" and os.environ["PROMPT_STYLE"] == "v2"
    assert os.environ["EMBED_PROVIDER"] == "local"
    rep = service_profile.report()
    assert rep["enabled"] and rep["differences"]["DEFAULT_LIMIT"] == {"evaluated": "0", "effective": "50"}
    assert not rep["matches_evaluation"]
    # the service's own index, never the evaluation's
    assert "crosskg" not in service_profile.PROFILE["INDEX_DIR"]


def test_service_profile_is_off_without_the_switch(monkeypatch):
    """Older drivers start `uvicorn app.main:app` locally: they keep the library defaults."""
    from app import service_profile
    monkeypatch.delenv("SERVICE_PROFILE", raising=False)
    for k in service_profile.PROFILE:
        monkeypatch.delenv(k, raising=False)
    service_profile.apply()
    assert not any(k in os.environ for k in service_profile.PROFILE)
    rep = service_profile.report()
    assert rep["enabled"] is False and rep["matches_evaluation"] is False


def test_an_index_of_your_own_keeps_its_embedder(monkeypatch, tmp_path):
    """An earlier .env's INDEX_DIR (an index built with Ollama's embedder): no EMBED_PROVIDER."""
    from app import service_profile
    monkeypatch.setenv("SERVICE_PROFILE", "evaluated")
    monkeypatch.setenv("INDEX_DIR", str(tmp_path))
    monkeypatch.delenv("EMBED_PROVIDER", raising=False)
    service_profile.apply()
    assert "EMBED_PROVIDER" not in os.environ


def test_health(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import app.main
    s = SimpleNamespace(llm_provider="ollama", gen_model="qwen3.5:27b", default_config="A1",
                        embed_provider="local", index_dir=str(tmp_path))
    monkeypatch.setattr(app.main, "get_settings", lambda: s)
    monkeypatch.setattr(app.main.importlib.util, "find_spec", lambda name: object())
    body = TestClient(app.main.app).get("/health").json()
    assert body["status"] == "degraded" and body["index"] == "missing"     # no index yet
    # an image built before the embedder was added: no request can succeed
    monkeypatch.setattr(app.main.importlib.util, "find_spec", lambda name: None)
    r = TestClient(app.main.app).get("/health")
    assert r.status_code == 503 and r.json()["status"] == "error"


def test_models_ignore_the_templates_placeholder_keys(monkeypatch):
    """.env.example's 'sk-...' and 'AIza...' are no API keys: those providers are not offered."""
    from fastapi.testclient import TestClient
    import app.main
    s = SimpleNamespace(llm_provider="ollama", gen_model="qwen3.5:27b", ollama_base_url="http://127.0.0.1:9",
                        openai_api_key="sk-...", openai_gen_model="gpt-4o", gemini_api_key="AIza...",
                        gemini_gen_model="gemini-2.0-flash", anthropic_api_key="sk-ant-a-real-looking-key",
                        anthropic_gen_model="claude-opus-5-5", hf_api_key="", hf_gen_model="m")
    monkeypatch.setattr(app.main, "get_settings", lambda: s)
    avail = {m["provider"]: m["available"] for m in TestClient(app.main.app).get("/models").json()["models"]}
    assert avail == {"ollama": False, "openai": False, "gemini": False, "anthropic": True, "huggingface": False}
