"""
service.py — answer a question with one of the evaluated configurations (app/configs.py).

The REST endpoint /ask and the MCP tools `ask` and `generate_sparql` call `answer`. A single pass
(S0-S5) runs RAGPipeline with the evaluated settings and executes its query as written when it is
read-only; an agent (A1, A2) runs KGAgent with the context of S5, exactly as the evaluation does
(scripts/eval_odp_ablation.py run by scripts/crosskg/run.sh, with --lenient-skips), and its final
query is executed for the answer. "custom" keeps the earlier interface: the request's own flags.
"""
from __future__ import annotations

from . import configs
from .config import get_settings
from .rag import RAGPipeline, summarize_results
from .sparql import execute_sparql
from .validator import validate_sparql

# the agent fields a response carries (the full trace only on request)
_AGENT_FIELDS = ("steps", "tool_calls", "format_errors", "forced_final", "gate_pushbacks", "gates",
                 "prefixes_injected")


class ServiceUnavailable(RuntimeError):
    """The SPARQL endpoint failed during an agent episode, after the retries (HTTP 503)."""


def resolve_config(config: str | None, legacy_flags_set: bool = False) -> str:
    """The configuration a request runs: its own (ValueError if unknown), else "custom" when it
    sets fields of the earlier interface (app/models.py LEGACY_FLAGS), else the service default."""
    c = configs.normalize(config)
    if c is not None:
        return c
    if legacy_flags_set:
        return "custom"
    default = get_settings().default_config or "A1"
    try:
        return configs.normalize(default) or "A1"
    except ValueError:            # the server's setting, not the request: not a client error
        raise RuntimeError(f"DEFAULT_CONFIG={default!r} is not a configuration: use one of "
                           f"{', '.join(configs.CONFIGS)} or 'custom'") from None


def answer(question: str, config: str, *, execute: bool | None = None, provider: str | None = None,
           model: str | None = None, legacy: dict | None = None,
           exclude_example_ids: list[str] | None = None, include_trace: bool = False) -> dict:
    """Answer `question` with configuration `config` (a value of resolve_config). `execute` unset:
    the named configurations execute their final query, "custom" does not (the earlier default)."""
    if execute is None:
        execute = config != "custom"
    if config == "custom":
        out = RAGPipeline().answer(question=question, execute=execute, provider=provider, model=model,
                                   exclude_example_ids=exclude_example_ids, **(legacy or {}))
        return {**out, "config": "custom"}
    if config in configs.SINGLE_PASS:
        out = RAGPipeline().answer(question=question, execute=execute, provider=provider, model=model,
                                   exclude_example_ids=exclude_example_ids, gate_on_iris=False,
                                   **configs.SINGLE_PASS[config])
        return {**out, "config": config}
    if config in configs.AGENTS:
        return _answer_agent(question, config, execute=execute, provider=provider, model=model,
                             exclude_example_ids=exclude_example_ids, include_trace=include_trace)
    raise ValueError(f"unknown config {config!r}")


def _answer_agent(question: str, config: str, *, execute: bool, provider: str | None,
                  model: str | None, exclude_example_ids: list[str] | None,
                  include_trace: bool) -> dict:
    from .agent import EndpointUnavailable, KGAgent   # imports the skill's kgq tool (.claude/skills)

    settings = get_settings()
    a = configs.AGENTS[config]
    pipe = RAGPipeline()
    # one per request (it holds the episode's state); lenient_skips as in every evaluated A1/A2 run:
    # a query the store accepted but could not finish in time is the model's failure, shown to it
    # as a timeout, not an outage that discards the episode
    agent = KGAgent(endpoint=settings.sparql_endpoint, pipeline=pipe, lenient_skips=True)
    try:
        resp = agent.answer(question=question, provider=provider, model=model, tools=a["tools"],
                            context=a["context"], max_steps=a["max_steps"],
                            exclude_example_ids=exclude_example_ids, method=a["method"],
                            tolerant=a["tolerant"], odp_retrieval=a["odp_retrieval"],
                            top_k_odp=a["top_k_odp"])
    except EndpointUnavailable as e:
        raise ServiceUnavailable(f"the SPARQL endpoint failed during the agent's episode: {e}") from e
    sparql = resp.get("sparql") or ""
    validation = resp.get("validation") or validate_sparql(sparql)
    results = text = answer_error = error = None
    if execute and sparql and validate_sparql(sparql)["ok"]:          # read-only
        try:
            results = execute_sparql(settings.sparql_endpoint, sparql)
        except Exception as e:  # noqa: BLE001  (a refused or failed execution is part of the answer)
            error = str(e)[:500]
        if results is not None:
            text, answer_error = summarize_results(pipe.generator, question, sparql, results,
                                                   provider, model)
    agent_info = {k: resp[k] for k in _AGENT_FIELDS if k in resp}
    if include_trace:
        agent_info["trace"] = resp.get("trace")
    return {
        "question": question,
        # the context of the agent's task: the retrieval of S5
        "retrieved_terms": pipe.retriever.search_terms(question, k=configs.SINGLE_PASS["S5"]["top_k_terms"]),
        "retrieved_examples": pipe.retriever.search_examples(
            question, k=configs.SINGLE_PASS["S5"]["top_k_examples"], exclude_ids=exclude_example_ids),
        "sparql": sparql,
        "validation": validation,
        "results": results,
        "answer": text,
        "answer_error": answer_error,
        "execution_error": error if sparql else "the agent gave no query",
        "correction_log": [],
        "config": config,
        "agent": agent_info,
    }
