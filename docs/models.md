---
title: Models
---

<p class="kicker">Results</p>

# Models

<p class="lead">Seven open-weight models that the consortium can host itself, from 8B to 117B parameters, and
Claude Opus 5.5 as a reference. Every open model does best with an agent, but which agent, and which single pass,
differs from model to model. Claude Fable 5.2, run after the paper, is reported
<a href="#claude-fable-52-added-after-the-paper">apart</a>.</p>

<p class="tablecap"><b>Table 1.</b> The models and their best configuration, with its value F1 and seconds per
question. The open models run through Ollama on one A100 GPU, with reasoning switched off where the model allows it;
Claude Opus 5.5 runs over its API.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/models.md"

</div>

--8<-- "docs/assets/fig/profiles.html"

## Model by model

Ministral 3 8B
:   The smallest model and among the weakest in a single pass (best: the patterns, S3, 16.4). The skill gives it
    the largest gain of any model: the skill-guided agent reaches 62.5 against 41.9 for the LLM-guided one, at 39
    seconds per question.

Qwen3.5 9B
:   Best with the LLM-guided agent (32.5), and the open model that loses most with the skill (−9.6; Qwen3.5 27B is
    nearly level, −1.1). Guided by the skill it calls `RUN` far more often (it never calls `RUN` in 14% of the
    episodes, against 82%), and 43% of its episodes end without writing `FINAL`, against 7%; the program then takes
    the query of its last reply as the answer, without running it. Those episodes are not where it loses: on their
    24 questions it scores 26.5 with the skill against 32.5 with the LLM-guided agent, on the other 32 questions
    20.2 against 32.4.

Gemma 4 12B
:   The only open model whose best single pass is the full context (S5, 42.0). With the skill it reaches 69.7, the
    best result of any open model after Qwen3.5 27B, but its skill-guided episodes take 107 seconds per question.

gpt-oss 20B
:   Its reasoning cannot be switched off, and about half of its agent replies hold no action the parser can read
    (48% with A1, 56% with A2), mostly tool calls in its own syntax. The SPARQL query examples are its best single
    pass (S2, 36.3); the skill lifts its agent from 32.4 to 44.2.

Qwen3.5 27B
:   The best open model in both modes: 50.4 with SPARQL query examples in 8.7 seconds (S2), and 81.4 with the
    LLM-guided agent in 28 seconds (A1), on par with Claude Opus 5.5 and ahead of it on row F1 (72.6 against 46.4).
    It steers itself as well as the skill steers it (A2: 80.3). The service runs it by default.

OLMo 3.1 32B
:   The weakest model in every configuration with SPARQL query examples or patterns (S2 to A2): at most 6.5 in a
    single pass (S3) and 15.2 with the skill-guided agent, which helps it by 9.5 points.

gpt-oss 120B
:   The largest open model is strong in a single pass with examples (S2, 46.9), but of all open models its best
    agent adds the least to its best single pass (A2 52.4, +5.5; A1 50.6), and it stays behind Qwen3.5 27B.

Claude Opus 5.5
:   The only model that answers anything zero-shot (22.2), with generic queries such as a filter on any predicate
    for an `@`. It gains from every kind of context (S5: 58.7) and from exploring (A1: 76.1), needs the fewest
    replies per episode (3.7 with A1, against 5 to 10 for the open models), and does better without the skill
    (A2: 69.5; p = 0.014). With A1, a question costs 7.8 US cents and 13 seconds.

--8<-- "docs/assets/fig/agents.html"

## Claude Fable 5.2, added after the paper

On 1 December 2026, after the paper, Claude Fable 5.2 answered the same 56 questions in all eight configurations,
with the same prompts, retrieval and scoring as Claude Opus 5.5, at effort `medium`. Its records are kept apart in
`results/fable52/` and enter none of the means, tests or tables of the paper. One difference concerns the agents:
the endpoint tool's `SEARCH` was corrected on 28 November 2026, so the agents of Claude Fable 5.2 searched with
the corrected version, those of the paper's records with the earlier one.

--8<-- "docs/assets/fig/fable.html"

<p class="tablecap"><b>Table 2.</b> Claude Fable 5.2 against Claude Opus 5.5 per configuration: the value F1 of
both models (the higher in bold), with the bootstrap 95% confidence interval of Claude Fable 5.2; the difference
and its paired sign-flip p (uncorrected); the open models' mean; and the seconds and US cents per question of both
models (Fable / Opus), the cents at each model's list prices.</p>

<div class="wide-table" markdown>

--8<-- "docs/assets/tab/fable.md"

</div>

- **Ahead in seven of eight configurations.** Claude Fable 5.2 answers better than Claude Opus 5.5 everywhere
  except with ontology elements alone (S1, 26.3 against 29.0), and already zero-shot (36.0 against 22.2).
- **Context alone goes further.** Its single pass with all three kinds of context (S5, 76.3) reaches what Claude
  Opus 5.5 reaches only by exploring (A1, 76.1).
- **Exploring still pays, the skill does not.** The LLM-guided agent adds 8.3 points to S5 (p = 0.014) and gives
  the best result of the study, 84.5, in 3.0 replies per episode; Qwen3.5 27B with the same agent (81.4) lies
  inside its confidence interval. Following the skill costs 7.2 points against A1 (p < 0.001), as it does for
  Claude Opus 5.5.
- **Twice the price.** The 448 records cost US$ 35.81, against US$ 17.43 for Claude Opus 5.5; a question with A1
  costs 14.1 US cents.

## Choosing a model

!!! abstract "For a deployment"
    A mid-sized open model on one GPU suffices, and size is not decisive: Qwen3.5 27B answers best; gpt-oss 120B, a
    mixture of experts with 5.1B of its 117B parameters active per token, stays behind it; and OLMo 3.1 32B is the
    weakest model. Claude Opus 5.5 answers faster in its best configuration, but every question leaves the
    infrastructure. Whether a model should follow the skill is best decided per model, on development questions of
    the graph.

The service runs any model Ollama serves, and the providers OpenAI, Google Gemini, Anthropic and Hugging Face
through their APIs ([Deployment](deployment.md#models-and-providers)). To evaluate another model in all eight
configurations on the same questions, see [Reproduce](reproduce.md#evaluate-another-model).
