from pydantic import BaseModel, Field
from typing import Any


# the fields of the earlier interface: a request that sets any of them (and no config) runs "custom"
LEGACY_FLAGS = frozenset({"use_examples", "use_live_props", "use_odp", "use_correction",
                          "top_k_terms", "top_k_examples", "limit"})


class AskRequest(BaseModel):
    question: str
    # One of the evaluated configurations (app/configs.py): S0-S5 (single pass) or A1/A2 (agents);
    # "custom" runs the fields below. Unset: the service default (DEFAULT_CONFIG), or "custom" when
    # the request sets one of the fields below (requests of the earlier interface keep working).
    config: str | None = None
    # Run the final query and summarise its rows (a single pass runs it as written if read-only).
    # Unset: yes for S0-S5, A1 and A2; no for "custom" (the earlier interface's default).
    execute: bool | None = None
    # Agents only: include the episode's actions and observations in the response.
    include_trace: bool = False
    # Format "provider|model" — e.g. "openai|gpt-4o" or "ollama|qwen3.5:27b"
    model: str | None = None
    # config "custom" only (the named configurations fix their own retrieval):
    top_k_terms: int = 10
    top_k_examples: int = 3
    limit: int | None = None
    use_examples: bool = True
    use_live_props: bool = True
    use_odp: bool = True
    use_correction: bool = True
    # Leave-one-out: example IDs to exclude from few-shot retrieval (for evaluating
    # the example corpus itself without leaking each question's own gold query).
    exclude_example_ids: list[str] | None = None


class IndexResponse(BaseModel):
    ontology_terms: int
    examples: int
    status: str


class AskResponse(BaseModel):
    question: str
    retrieved_terms: list[dict[str, Any]]
    retrieved_examples: list[dict[str, Any]]
    sparql: str
    validation: dict[str, Any]
    results: dict[str, Any] | None = None
    answer: str | None = None
    # the summary call failed (the query and its results are still returned)
    answer_error: str | None = None
    execution_error: str | None = None
    correction_log: list[dict[str, Any]] | None = None
    config: str | None = None
    # agents: steps, tool calls, unreadable replies, the program's send-backs (and the trace on request)
    agent: dict[str, Any] | None = Field(default=None)
