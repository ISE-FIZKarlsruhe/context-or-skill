---
title: Time, tokens and cost
---

<p class="kicker">Results</p>

# Time, tokens and cost

<p class="lead">A single pass answers in 4 to 10 seconds per question on one GPU. The agents take 30 (A1) and 56
(A2) seconds and process 15 to 21 times the tokens of the single pass with the same context, because every reply
re-reads the growing episode. Exploring buys accuracy with time, not with larger hardware: the best open
configuration runs on one A100 GPU.</p>

## How time and tokens were measured

Open models
:   served by Ollama on one NVIDIA A100 80 GB GPU, in the default quantisation of their Ollama tags, decoding
    greedily (temperature 0, seed 42).

Claude Opus 5.5
:   called over the Anthropic API with adaptive thinking at medium effort, and with prompt caching.

Seconds
:   wall-clock time per question: the LLM calls, the agents' tool calls on the endpoint, and the scorer's queries.
    All queries ran on a local copy of release v2.2.1 (the pinned snapshot), not on the public endpoint.

Tokens
:   input and output tokens as the model server reports them, summed over all calls for a question.

## Seconds per question

--8<-- "docs/assets/fig/seconds.html"

The single passes take 4 to 7 seconds per question on average, S4 and S5 about 10. Most of the difference comes
from one model, gpt-oss 120B, which averages 33 seconds with S4 (median 14; one question took 259 seconds) and 25
with S5, against 9 with S2; without it, the single passes average 4 to 8 seconds, S4 and S5 included. The
LLM-guided agent takes 3 times as long as S5, the skill-guided one 6 times, as it profiles more classes and runs
more drafts (1.9 times A1).

## Accuracy against time

--8<-- "docs/assets/fig/f1_seconds.html"

The agents sit apart from the single passes on both axes. Within the open models, size does not decide: Qwen3.5 27B
gives the best answers (81.4 with A1 in 28 seconds); gpt-oss 120B, a mixture of experts with 5.1B of its 117B
parameters active per token, stays behind it (50.6 and 52.4); and OLMo 3.1 32B reaches at most 15.2.

## Per model

--8<-- "docs/assets/fig/model_seconds.html"

Most open models need 17 to 50 seconds per agent episode. Gemma 4 12B (107 seconds) and OLMo 3.1 32B
(98 seconds) are the slow cases, both with the skill-guided agent. Claude Opus 5.5, served over its API, is the
fastest agent (13 and 14 seconds).

## Tokens per question

--8<-- "docs/assets/fig/tokens.html"

Zero-shot, a question costs 0.7k tokens; the full context of S5 4.6k. An agent sends the whole episode again
with every reply, so its input grows with every step: 67k tokens per question for A1 and 97k for A2. For an
open model on its own GPU this is time; over an API it is also money.

## Episode length

--8<-- "docs/assets/fig/steps.html"

## What a question costs with Claude Opus 5.5

--8<-- "docs/assets/fig/opus_cost.html"

At the list prices of November 2026 (USD 4 per million input tokens, 20 per million output tokens; cached input
read at 0.20 and written at 5 per million), a question costs 1.6 to 3.4 cents in a single pass and 7.8 (A1) and
8.9 (A2) cents with an agent: about USD 78 per thousand questions with A1, Claude Opus 5.5's best configuration.
The open models cost GPU time only, and every question stays on the consortium's infrastructure.

Claude Fable 5.2, run after the paper, costs twice as much per token except for cache reads (USD 8 per million input
and 40 per million output tokens; cached input written at 10 per million and read at 0.20, as for Claude Opus 5.5):
4.5 to 6.7 cents per question in a single pass, and 14.1 (A1) and 18.2 (A2) cents with an agent. Its 448 records
cost USD 35.81, against USD 17.43 for Claude Opus 5.5 ([Models](models.md#claude-fable-52-added-after-the-paper)).

!!! abstract "For a deployment"
    One A100 GPU suffices. The single pass answers in 4 to 10 seconds and the agents in 30 to 56 seconds per
    question on average; Qwen3.5 27B with the LLM-guided agent answers best of the open models in 28 seconds. For a
    fast mode, the same model's single pass with SPARQL query examples (S2) reaches 50.4 value F1 in 8.7 seconds.
