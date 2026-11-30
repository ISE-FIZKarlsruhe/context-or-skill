from __future__ import annotations

import json
import logging
import os
import re
import time
import httpx

logger = logging.getLogger(__name__)

from .config import get_settings
from .prompts import (
    system_prompt,
    CORRECTION_SYSTEM_PROMPT,
    RESULTS_PROMPT,
    build_generation_prompt,
    build_correction_prompt,
)
from .retriever import Retriever
from .validator import validate_sparql
from .sparql import execute_sparql, discover_properties_for_classes
from .patterns import lookup_patterns_for_classes


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.S | re.I)   # inlined reasoning (OLLAMA_THINK)

_RETRYABLE_STATUS = {429, 500, 502, 503, 529}
_MAX_RETRIES = 5
_BASE_DELAY = 10.0       # seconds (increased to avoid 429 rate-limits)
_MAX_DELAY  = 120.0      # cap for exponential back-off

# Per-request LLM timeout (seconds). Configurable via LLM_TIMEOUT so slow local
# models on CPU can be given more time (or none). LLM_TIMEOUT=none|0 -> no limit.
_LLM_TIMEOUT_ENV = os.getenv("LLM_TIMEOUT", "300").strip().lower()
_LLM_TIMEOUT = None if _LLM_TIMEOUT_ENV in ("none", "0", "") else float(_LLM_TIMEOUT_ENV)


def _post_with_retry(
    client: httpx.Client,
    url: str,
    *,
    headers: dict | None = None,
    json: dict | None = None,
    max_retries: int = _MAX_RETRIES,
) -> httpx.Response:
    """POST with exponential back-off on rate-limit / transient errors."""
    for attempt in range(max_retries + 1):
        r = client.post(url, headers=headers, json=json)
        if r.status_code not in _RETRYABLE_STATUS or attempt == max_retries:
            return r
        # An exhausted account is not a rate limit: waiting will not help.
        if r.status_code == 429 and "insufficient_quota" in r.text:
            return r
        # Respect Retry-After header if the server sends one
        retry_after = r.headers.get("retry-after")
        if retry_after:
            delay = min(float(retry_after), _MAX_DELAY)
        else:
            delay = min(_BASE_DELAY * (2 ** attempt), _MAX_DELAY)
        logger.warning(
            "Retryable %s from %s — attempt %d/%d, sleeping %.1fs",
            r.status_code, url, attempt + 1, max_retries, delay,
        )
        time.sleep(delay)
    return r  # unreachable, but keeps type-checkers happy


_FENCED = re.compile(r"```[ \t]*(?:sparql|SPARQL|rq)?[ \t]*\n(.*?)```", re.S)
_QUERY_START = re.compile(r"^[ \t]*(PREFIX|BASE|SELECT|ASK|CONSTRUCT|DESCRIBE)\b", re.I | re.M)


def strip_sparql_fences(text: str) -> str:
    """The query in a reply: a fenced block anywhere in it (the first that contains a query),
    else the text from the first line that starts a query (PREFIX/SELECT/...), so a sentence a
    model writes before its query does not make the query unparseable."""
    text = (text or "").strip()
    for block in _FENCED.findall(text):
        if _QUERY_START.search(block):
            return block.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    m = _QUERY_START.search(text)
    if m and m.start() > 0:
        text = text[m.start():].strip()
    # a closing fence whose opening one the model never wrote (it began with the query), and
    # whatever follows it, is not part of the query (cross-KG run: 50 single-pass queries kept such
    # a fence, 40 of which failed with "syntax error at '`'")
    return re.split(r"(?m)^[ \t]*```", text, maxsplit=1)[0].strip()


# ── prompt log: the exact prompts and replies of chosen questions, for the paper's examples ──
# The evaluation runner sets PROMPT_CONTEXT ({"llm", "config", "question_id"}) before each record;
# with PROMPT_LOG=<file> every LLM call of the questions in PROMPT_LOG_IDS (all if unset) is
# appended there as one JSON line (scripts/crosskg/prompt_examples.py renders them).
PROMPT_CONTEXT: dict = {}


def _log_prompt(system: str, messages: list[dict], reply: str, fmt) -> None:
    path = os.getenv("PROMPT_LOG")
    if not path or not PROMPT_CONTEXT:
        return
    ids = {x.strip() for x in os.getenv("PROMPT_LOG_IDS", "").split(",") if x.strip()}
    if ids and PROMPT_CONTEXT.get("question_id") not in ids:
        return
    n = PROMPT_CONTEXT.get("_calls", 0)
    PROMPT_CONTEXT["_calls"] = n + 1
    rec = {k: v for k, v in PROMPT_CONTEXT.items() if not k.startswith("_")}
    rec.update({"call": n, "system": system, "messages": messages, "reply": reply,
                "json_schema": fmt is not None})
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class Generator:
    def __init__(self):
        self.settings = get_settings()
        # token usage of the most recent chat() call, normalised to
        # {"input_tokens": int, "output_tokens": int}; {} if unavailable.
        self.last_usage: dict = {}
        # True during a ReAct episode (app/agent.py): ANTHROPIC_CACHE=conversation caches its turns
        self.cache_conversation = False

    def chat(
        self,
        system: str,
        prompt: str,
        provider: str | None = None,
        model: str | None = None,
    ) -> str:
        return self.chat_messages(system, [{"role": "user", "content": prompt}], provider, model)

    def chat_messages(
        self,
        system: str,
        messages: list[dict],
        provider: str | None = None,
        model: str | None = None,
        fmt: dict | None = None,
    ) -> str:
        """Multi-turn chat: `messages` alternate user/assistant, starting with user. `fmt` is a
        JSON schema the reply must follow: Ollama enforces it (structured outputs); the other
        providers rely on the prompt's own instruction, so callers parse leniently."""
        p = provider or self.settings.llm_provider
        if p == "openai":
            reply = self._chat_openai(system, messages, model)
        elif p == "gemini":
            reply = self._chat_gemini(system, messages, model)
        elif p == "anthropic":
            reply = self._chat_anthropic(system, messages, model)
        elif p == "huggingface":
            reply = self._chat_huggingface(system, messages, model)
        else:
            reply = self._chat_ollama(system, messages, model, fmt)
        _log_prompt(system, messages, reply, fmt)
        return reply

    def _chat_ollama(self, system: str, messages: list[dict], model: str | None = None,
                     fmt: dict | None = None) -> str:
        m = model or self.settings.gen_model
        payload = {
            "model": m,
            "stream": False,
            "messages": [{"role": "system", "content": system}, *messages],
        }
        # Cap inference threads (OLLAMA_NUM_THREAD) — on many-core boxes ollama's
        # default (= all cores) thrashes and collapses throughput. OLLAMA_NUM_CTX
        # raises the context window: ollama's default silently truncates long
        # prompts (multi-step agent transcripts need ~16-32k tokens).
        options = {}
        _nt = os.getenv("OLLAMA_NUM_THREAD")
        if _nt:
            options["num_thread"] = int(_nt)
        _nc = os.getenv("OLLAMA_NUM_CTX")
        if _nc:
            options["num_ctx"] = int(_nc)
        # Decoding: OLLAMA_TEMPERATURE / OLLAMA_SEED (unset = the model's own sampling defaults and
        # a random seed, as in every run before the cross-KG study, which decodes greedily).
        _temp = os.getenv("OLLAMA_TEMPERATURE", "").strip()
        if _temp:
            options["temperature"] = float(_temp)
        _seed = os.getenv("OLLAMA_SEED", "").strip()
        if _seed:
            options["seed"] = int(_seed)
        # Structured outputs (Ollama >= 0.5) constrain the reply to the schema `fmt`;
        # OLLAMA_FORMAT=json falls back to plain JSON mode, =off disables both. A server
        # that rejects the field (HTTP 400) is asked again without it. The JSON steps are
        # short, so they are capped: a runaway list cannot stall a run.
        mode = os.getenv("OLLAMA_FORMAT", "schema").lower()
        if fmt is not None and mode != "off":
            payload["format"] = fmt if mode == "schema" else "json"
            options["num_predict"] = int(os.getenv("OLLAMA_JSON_NUM_PREDICT", "512"))
        else:
            # Every other reply gets the output budget of an Anthropic call (max_tokens 4096),
            # so a model that writes on until its context is full (phi3.5: ~12k tokens a reply)
            # cannot stall a run; a reasoning model's thinking counts towards it. -1 = no cap.
            cap = int(os.getenv("OLLAMA_NUM_PREDICT", "4096"))
            if cap >= 0:
                options["num_predict"] = cap
        if options:
            payload["options"] = options
        # OLLAMA_THINK sets the reasoning mode of models that have one: "false" turns it off
        # (Qwen3.5, Gemma 4), "low"/"medium"/"high" set gpt-oss's effort, "true" turns it on.
        # Unset = the server's default (all runs before the cross-KG study). The reasoning goes to
        # message.thinking, not into the reply; its tokens still count towards num_predict.
        think = os.getenv("OLLAMA_THINK", "").strip().lower()
        if think == "false" and m.lower().startswith("gpt-oss"):
            think = "low"             # gpt-oss cannot turn reasoning off: its lowest effort, as the
                                      # cross-KG runs set it (scripts/crosskg/run.sh think_for)
        if think:
            payload["think"] = {"true": True, "false": False}.get(think, think)
        with httpx.Client(timeout=_LLM_TIMEOUT) as client:
            url = f"{self.settings.ollama_base_url.rstrip('/')}/api/chat"
            try:
                r = client.post(url, json=payload)
                if r.status_code == 400 and "think" in payload and "think" in r.text.lower():
                    payload.pop("think")              # a model without a reasoning mode
                    r = client.post(url, json=payload)
                if r.status_code == 400 and "format" in payload:
                    payload.pop("format")
                    r = client.post(url, json=payload)
                # A 500 whose message says Ollama could not parse the model's output (gpt-oss
                # writing a tool call in its own channel with no tool defined, invalid JSON) is the
                # model's reply, not an outage: after two tries it counts as an unreadable reply
                # (""), as a reply in a broken format would. Any other 500 is still an error.
                for _ in range(2):
                    if r.status_code != 500:
                        break
                    time.sleep(2)
                    r = client.post(url, json=payload)
                if r.status_code == 500 and re.search(r"pars|tool|unexpected|invalid", r.text, re.I):
                    logger.warning("Ollama 500 on model output (%s): %s", m, r.text[:200])
                    self.last_usage = {"input_tokens": 0, "output_tokens": 0, "unreadable_replies": 1}
                    return ""
                r.raise_for_status()
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    raise RuntimeError(
                        f"Ollama model '{m}' not found. "
                        f"Pull it: docker compose exec ollama ollama pull {m}"
                    ) from e
                raise
        data = r.json()
        self.last_usage = {"input_tokens": int(data.get("prompt_eval_count", 0) or 0),
                           "output_tokens": int(data.get("eval_count", 0) or 0)}
        msg = data.get("message") or {}
        content = msg.get("content") or ""
        if think:          # a server that still inlines the reasoning: keep the answer only
            content = _THINK_BLOCK.sub("", content)
        if not content.strip() and msg.get("tool_calls"):
            # gpt-oss answers a text protocol with a native tool call; Ollama returns it in
            # message.tool_calls with an empty content. Hand it on as text, which the agents'
            # tolerant parser reads ({"tool": ..., "arguments": ...}).
            calls = []
            for c in msg["tool_calls"]:
                fn = c.get("function") or {}
                calls.append(json.dumps({"tool": fn.get("name", ""), "arguments": fn.get("arguments", {})},
                                        ensure_ascii=False))
            content = "\n".join(calls)
            self.last_usage["native_tool_calls"] = len(calls)
        return content.strip()

    def _chat_openai(self, system: str, messages: list[dict], model: str | None = None) -> str:
        """Chat Completions. Current reasoning models take max_completion_tokens (not max_tokens)
        and reasoning_effort, and reject temperature, so none is sent. OPENAI_REASONING_EFFORT
        sets the effort (unset = the model's default); OPENAI_MAX_COMPLETION_TOKENS the output
        cap (default 16000; reasoning tokens count towards it). A parameter the model rejects
        (HTTP 400 naming it) is dropped and the request repeated."""
        m = model or self.settings.openai_gen_model
        payload: dict = {"model": m, "messages": [{"role": "system", "content": system}, *messages]}
        cap = int(os.getenv("OPENAI_MAX_COMPLETION_TOKENS", "16000"))
        if cap > 0:
            payload["max_completion_tokens"] = cap
        effort = os.getenv("OPENAI_REASONING_EFFORT", "").strip()
        if effort:
            payload["reasoning_effort"] = effort
        url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        with httpx.Client(timeout=_LLM_TIMEOUT) as client:
            for _ in range(3):
                r = _post_with_retry(client, url, json=payload,
                                     headers={"Authorization": f"Bearer {self.settings.openai_api_key}"})
                if r.status_code != 400:
                    break
                body = r.text.lower()
                rejected = [k for k in ("reasoning_effort", "max_completion_tokens") if k in payload and k in body]
                if not rejected:
                    break
                for k in rejected:
                    payload.pop(k)
            if not r.is_success:
                raise RuntimeError(f"OpenAI API error {r.status_code} for model '{m}': {r.text[:500]}")
        data = r.json()
        u = data.get("usage", {}) or {}
        details_in = u.get("prompt_tokens_details") or {}
        details_out = u.get("completion_tokens_details") or {}
        self.last_usage = {"input_tokens": int(u.get("prompt_tokens", 0) or 0),
                           "output_tokens": int(u.get("completion_tokens", 0) or 0),
                           "cache_read_tokens": int(details_in.get("cached_tokens", 0) or 0),
                           "reasoning_tokens": int(details_out.get("reasoning_tokens", 0) or 0)}
        msg = data["choices"][0]["message"]
        if not msg.get("content") and msg.get("refusal"):
            self.last_usage["refusals"] = 1
            return ""
        return (msg.get("content") or "").strip()

    def _chat_gemini(self, system: str, messages: list[dict], model: str | None = None) -> str:
        m = model or self.settings.gemini_gen_model
        with httpx.Client(timeout=_LLM_TIMEOUT) as client:
            r = _post_with_retry(
                client,
                "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.gemini_api_key}"},
                json={
                    "model": m,
                    "messages": [{"role": "system", "content": system}, *messages],
                },
            )
            r.raise_for_status()
        data = r.json()
        u = data.get("usage", {}) or {}
        self.last_usage = {"input_tokens": int(u.get("prompt_tokens", 0) or 0),
                           "output_tokens": int(u.get("completion_tokens", 0) or 0)}
        return data["choices"][0]["message"]["content"].strip()

    def _chat_anthropic(self, system: str, messages: list[dict], model: str | None = None) -> str:
        """Messages API through the official SDK. Current models (Claude Opus 5.5) always think:
        the reply is the text blocks (thinking blocks come first and are skipped), thinking
        counts towards max_tokens (ANTHROPIC_MAX_TOKENS, default 16000), sampling parameters
        are not accepted, and the depth is set by ANTHROPIC_EFFORT (output_config.effort; unset
        = the model's default, medium on Opus 5.5; never sent to models without effort, such as
        Haiku 4.5). Prompt caching (the answers do not change): ANTHROPIC_CACHE=1 caches every
        call; =conversation only the turns of a ReAct episode (cache_conversation, set by
        app/agent.py), the one place where a later call re-sends the prompt as its prefix: a
        single-pass prompt or a workflow step is sent once, and writing it to the cache costs
        1.25x the input price for nothing. A refusal (stop_reason "refusal") is an empty reply, counted
        in last_usage["refusals"]; no fallback model is used, so every answer is the named model's.
        """
        import anthropic

        m = model or self.settings.anthropic_gen_model
        if getattr(self, "_anthropic", None) is None:
            self._anthropic = anthropic.Anthropic(
                api_key=self.settings.anthropic_api_key or None,
                max_retries=int(os.getenv("ANTHROPIC_MAX_RETRIES", "6")),
                timeout=_LLM_TIMEOUT or 600.0)
        kwargs: dict = {"model": m, "max_tokens": int(os.getenv("ANTHROPIC_MAX_TOKENS", "16000")),
                        "system": system, "messages": messages}
        effort = os.getenv("ANTHROPIC_EFFORT", "").strip()
        if effort:
            kwargs["output_config"] = {"effort": effort}
        cache = os.getenv("ANTHROPIC_CACHE", "0").strip().lower()
        if cache == "1" or (cache == "conversation" and getattr(self, "cache_conversation", False)):
            kwargs["cache_control"] = {"type": "ephemeral"}
        try:
            resp = self._anthropic.messages.create(**kwargs)
        except anthropic.APIStatusError as e:
            raise RuntimeError(f"Anthropic API error {e.status_code} for model '{m}': {e.message}") from e
        u = resp.usage
        cache_read = int(getattr(u, "cache_read_input_tokens", 0) or 0)
        cache_write = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
        self.last_usage = {"input_tokens": int(u.input_tokens or 0) + cache_read + cache_write,
                           "output_tokens": int(u.output_tokens or 0),
                           "cache_read_tokens": cache_read, "cache_write_tokens": cache_write}
        if resp.stop_reason == "refusal":
            self.last_usage["refusals"] = 1
            return ""
        return "".join(b.text for b in resp.content if b.type == "text").strip()

    def _chat_huggingface(self, system: str, messages: list[dict], model: str | None = None) -> str:
        m = model or self.settings.hf_gen_model
        # Use the HF Inference Providers unified router (OpenAI-compatible, 2025+).
        # Falls back to the legacy per-model endpoint if the router returns 404.
        with httpx.Client(timeout=_LLM_TIMEOUT) as client:
            r = _post_with_retry(
                client,
                "https://router.huggingface.co/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.hf_api_key}"},
                json={
                    "model": m,
                    "messages": [{"role": "system", "content": system}, *messages],
                    "stream": False,
                    "max_tokens": 2048,
                },
            )
            if r.status_code == 404:
                # Legacy fallback for models not yet on the router
                r = _post_with_retry(
                    client,
                    f"https://api-inference.huggingface.co/models/{m}/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.hf_api_key}"},
                    json={
                        "model": m,
                        "messages": [{"role": "system", "content": system}, *messages],
                        "stream": False,
                    },
                )
            if not r.is_success:
                raise RuntimeError(
                    f"HuggingFace API error {r.status_code} for model '{m}': {r.text[:400]}"
                )
        data = r.json()
        u = data.get("usage", {}) or {}
        self.last_usage = {"input_tokens": int(u.get("prompt_tokens", 0) or 0),
                           "output_tokens": int(u.get("completion_tokens", 0) or 0)}
        return data["choices"][0]["message"]["content"].strip()


def summarize_results(generator, question: str, sparql: str, results: dict,
                      provider: str | None = None, model: str | None = None
                      ) -> tuple[str | None, str | None]:
    """The natural-language answer from a query's results: (answer, error). The prompt gets at most
    SUMMARY_MAX_ROWS rows (default 50) and the total, since a query without LIMIT can return
    thousands; the response keeps every row. A failed call (timeout, provider error, context
    length) is reported instead of failing the request, so the query and its rows are kept."""
    cap = int(os.getenv("SUMMARY_MAX_ROWS", "50"))
    payload: dict = {"question": question, "sparql": sparql, "results": results}
    rows = ((results or {}).get("results") or {}).get("bindings")
    if isinstance(rows, list) and 0 <= cap < len(rows):
        payload["results"] = {**results, "results": {**results["results"], "bindings": rows[:cap]}}
        payload["rows_total"], payload["rows_shown"] = len(rows), cap
    try:
        return generator.chat(RESULTS_PROMPT, json.dumps(payload, ensure_ascii=False), provider, model), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"[:300]


class RAGPipeline:
    """
    Retrieve → Generate → Validate → Self-Correct pipeline.

    On each call:
    1. Retrieve relevant MWO ontology terms (FAISS semantic search).
    2. Proactively discover real predicates from the live KG for the
       retrieved classes — feeds ground-truth IRIs to the LLM before it
       generates, preventing hallucinated namespaces like mowl/core#.
    3. Generate SPARQL with the configured LLM.
    4. Validate: check read-only, forbidden keywords, unknown IRIs/namespaces.
    5. If validation fails due to unknown IRIs, run up to MAX_CORRECTION_ATTEMPTS
       self-correction passes:
         a. Semantically search for correct ontology terms that match the
            unknown local names (e.g. "worksAt" → finds real MWO predicate).
         b. Re-discover properties with the expanded term set.
         c. Send a correction prompt to the LLM with the error, the bad IRIs,
            and the correct candidates — ask it to rewrite.
         d. Re-validate.
    6. If execute=True and validation passes, run against the endpoint and
       generate a natural-language summary.
    """

    MAX_CORRECTION_ATTEMPTS = 2

    def __init__(self):
        self.settings = get_settings()
        self.retriever = Retriever()
        self.generator = Generator()

    # ── helpers ───────────────────────────────────────────────────────────────

    def _discover(self, terms: list[dict]) -> list[dict]:
        """Fetch real predicates for class-type terms from the live KG."""
        class_iris = [t["iri"] for t in terms if t.get("kind") == "class"]
        if not class_iris:
            return []
        return discover_properties_for_classes(
            self.settings.sparql_endpoint, class_iris
        )

    def _correction_terms(self, unknown_iris: list[str], base_terms: list[dict]) -> list[dict]:
        """
        For each unknown IRI, extract the local name and search the ontology
        index for semantically similar terms.  Merge with base_terms, dedup by IRI.
        """
        seen = {t["iri"] for t in base_terms}
        extra: list[dict] = []
        for raw in unknown_iris:
            # strip prefix notation like "core: <https://...#>"
            clean = raw.split("<")[-1].rstrip(">").rstrip("#/")
            local = clean.split("#")[-1].split("/")[-1]
            if not local:
                continue
            for t in self.retriever.search_terms(local, k=5):
                if t["iri"] not in seen:
                    seen.add(t["iri"])
                    extra.append(t)
        return base_terms + extra

    # ── ODP selection (class-gated / semantic / hybrid) ─────────────────────────
    def _select_odps(
        self,
        question: str,
        terms: list[dict],
        top_k_terms: int,
        mode: str,
        top_k_odp: int,
    ) -> list[dict]:
        """Choose which ODP patterns to inject.

        mode="class"    : legacy — every pattern whose anchor class is among the
                          retrieved classes (optionally capped to the top_k_odp
                          most-covered patterns).
        mode="semantic" : patterns ranked by question similarity (like examples),
                          keyed on pattern_name/class/nl_synonyms/description;
                          top_k_odp results (default 3).
        mode="hybrid"   : semantic top-k unioned with the class-gated set
                          (deduplicated by id, semantic ranked first).
        """
        mode = (mode or "class").lower()

        def _class_gated() -> list[dict]:
            # ODP selection needs class IRIs; if no terms are shown (e.g. an
            # ODP-only ablation with top_k_terms=0), retrieve a small class set
            # just for pattern lookup so the ODP block is not silently empty.
            lookup_terms = terms if top_k_terms >= 10 else self.retriever.search_terms(question, k=10)
            class_iris = {t["iri"] for t in lookup_terms if t.get("kind") == "class"}
            pats = lookup_patterns_for_classes(class_iris)
            if top_k_odp and top_k_odp > 0:
                pats = sorted(pats, key=lambda p: p.get("frequency", 0.0), reverse=True)[:top_k_odp]
            return pats

        if mode == "class":
            return _class_gated()

        k = top_k_odp if (top_k_odp and top_k_odp > 0) else 3
        if mode == "semantic":
            return self.retriever.search_patterns(question, k=k)

        if mode == "hybrid":
            semantic = self.retriever.search_patterns(question, k=k)
            gated = _class_gated()
            seen: set[str] = set()
            merged: list[dict] = []
            for p in semantic + gated:  # semantic first: highest intent relevance
                if p["id"] not in seen:
                    seen.add(p["id"])
                    merged.append(p)
            return merged

        # unknown mode → safe default
        return _class_gated()

    # ── main entry point ───────────────────────────────────────────────────────

    def answer(
        self,
        question: str,
        execute: bool = False,
        top_k_terms: int = 10,
        top_k_examples: int = 3,
        provider: str | None = None,
        model: str | None = None,
        use_examples: bool = True,
        use_live_props: bool = True,
        use_odp: bool = True,
        use_correction: bool = True,
        exclude_example_ids: list[str] | None = None,
        odp_retrieval: str = "class",
        top_k_odp: int = 0,
        gate_on_iris: bool = True,
    ) -> dict:
        """`gate_on_iris`: execute only a query whose IRIs all occur in the retrieved context
        (the earlier pipeline). False runs any read-only query as written, as the evaluated
        configurations S0-S5 do (app/configs.py); the IRI check is still reported."""
        settings = self.settings

        # ── Stage 1: retrieve ─────────────────────────────────────────────────
        terms    = self.retriever.search_terms(question, k=top_k_terms)
        examples = (
            self.retriever.search_examples(question, k=top_k_examples, exclude_ids=exclude_example_ids)
            if use_examples else []
        )

        # ── Stage 2: proactive property discovery ─────────────────────────────
        # Query the live KG for real predicates used by instances of the
        # retrieved classes.  Gives the LLM ground-truth IRIs before generation.
        discovered_props = self._discover(terms) if use_live_props else []

        # ── Stage 2b: ODP lookup ──────────────────────────────────────────────
        # Match retrieved class IRIs against the empirical ODP catalog.
        # ODPs encode multi-hop BFO reification chains (e.g. person affiliation)
        # that no LLM can guess from the ontology schema alone.
        if use_odp:
            odp_patterns = self._select_odps(
                question, terms, top_k_terms, odp_retrieval, top_k_odp
            )
        else:
            odp_patterns = []

        # ── Stage 3: initial generation ───────────────────────────────────────
        allowed_iris = {t["iri"] for t in terms}
        # Also allow discovered property IRIs and ODP class/chain/terminal IRIs
        allowed_iris |= {p["iri"] for p in discovered_props}
        for odp in odp_patterns:
            if odp.get("class_iri"):
                allowed_iris.add(odp["class_iri"])
            for step in odp.get("chain", []):
                allowed_iris.add(step["pred"])
            if odp.get("terminal_class"):
                allowed_iris.add(odp["terminal_class"])

        prompt = build_generation_prompt(
            question, terms, examples, settings.default_limit, discovered_props, odp_patterns
        )
        sparql     = strip_sparql_fences(self.generator.chat(
            system_prompt(settings.default_limit), prompt, provider, model))
        validation = validate_sparql(sparql, allowed_iris=allowed_iris)

        # ── Stage 4: self-correction loop ─────────────────────────────────────
        correction_log: list[dict] = []
        max_attempts = self.MAX_CORRECTION_ATTEMPTS if use_correction else 0

        for attempt in range(max_attempts):
            if validation["ok"]:
                break

            unknown = validation.get("unknown_iris", [])
            # Only loop when the failure is specifically about unknown IRIs;
            # structural errors (non-read-only, forbidden keyword) can't be
            # fixed by adding more ontology context.
            if not unknown:
                break

            correction_log.append({"attempt": attempt + 1, "unknown_iris": unknown})

            # Find correct ontology terms for the hallucinated local names
            expanded_terms   = self._correction_terms(unknown, terms)
            expanded_allowed = {t["iri"] for t in expanded_terms} | {p["iri"] for p in discovered_props}

            # Re-discover with expanded class set
            extra_props = self._discover(expanded_terms)
            all_props   = {p["iri"]: p for p in discovered_props + extra_props}

            # Expand ODP patterns to cover any new classes found during correction
            expanded_class_iris = {t["iri"] for t in expanded_terms if t.get("kind") == "class"}
            expanded_odps = lookup_patterns_for_classes(expanded_class_iris)
            for odp in expanded_odps:
                for step in odp.get("chain", []):
                    expanded_allowed.add(step["pred"])
                if odp.get("terminal_class"):
                    expanded_allowed.add(odp["terminal_class"])

            correction_prompt = build_correction_prompt(
                question=question,
                failed_query=sparql,
                issues=validation["issues"],
                unknown_iris=unknown,
                correction_terms=expanded_terms,
                discovered_props=list(all_props.values()),
                default_limit=settings.default_limit,
                odp_patterns=expanded_odps,
            )
            sparql     = strip_sparql_fences(
                self.generator.chat(CORRECTION_SYSTEM_PROMPT, correction_prompt, provider, model)
            )
            validation = validate_sparql(sparql, allowed_iris=expanded_allowed)

            # Update terms/allowed for possible further iterations
            terms        = expanded_terms
            allowed_iris = expanded_allowed

        # ── Stage 5: optional execution + NL answer ───────────────────────────
        results = None
        answer  = None
        answer_error = None
        execution_error = None
        if not gate_on_iris:
            # The evaluated single pass runs its query as written, so `validation` is the check it
            # is held to (read-only); the check against the retrieved context is reported beside it.
            context_check = validation
            validation = {**validate_sparql(sparql), "in_context": context_check["ok"],
                          "context_unknown_iris": context_check.get("unknown_iris", [])}
        if execute and validation["ok"]:
            # A refused or failed execution (e.g. the endpoint's cost estimator, a timeout) is
            # part of the answer, not a server error: keep the SPARQL and validation.
            try:
                results = execute_sparql(settings.sparql_endpoint, sparql)
            except Exception as e:  # noqa: BLE001
                execution_error = str(e)[:500]
            if results is not None:
                answer, answer_error = summarize_results(self.generator, question, sparql, results,
                                                         provider, model)

        return {
            "question":          question,
            "retrieved_terms":   terms,
            "retrieved_examples": examples,
            "sparql":            sparql,
            "validation":        validation,
            "results":           results,
            "answer":            answer,
            "answer_error":      answer_error,
            "execution_error":   execution_error,
            "correction_log":    correction_log,  # visible in Swagger for debugging
        }
