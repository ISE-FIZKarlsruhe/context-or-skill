---
title: Explore the records
hide:
  - toc
---

<p class="kicker">Results</p>

# Explore the records

<p class="lead">Every record of the study, question by question: the value F1 of each model in each configuration,
the predicted query beside the gold query, and the episodes of the two agents, reply by reply.</p>

The study made 4,032 records: the 56 questions in eight configurations for eight models, the seven open-weight
models and Claude Opus 5.5. Claude Fable 5.2 adds 448 records, made after the paper on the same questions and
configurations; they enter no number of the paper. The means are those of the [Accuracy](results.md) page: a query
that fails scores 0, and the view of the open models averages the seven models question by question.

The matrix
:   A row per question, grouped by complexity class, and a column per configuration, from S0 (zero-shot) to the
    skill-guided agent (A2). The header of a column gives its mean value F1, and the row of a class the mean of
    its questions.

Colour
:   The value F1 of a record, on the blue scale of the site's figures from 0 to 100. A number gives the value F1 of
    a partial answer; a cross marks a query that failed with a syntax or execution error. In the view of the open
    models a cell is the mean of seven records, and a line along its foot gives the share of the models whose
    query failed.

A record
:   Hover over a cell, or reach it with the arrow keys, for its numbers; click it or press Enter to open the
    record: the question and its gold answer, the gold and predicted queries, value F1 and row F1, seconds and
    tokens, and for the LLM-guided agent (A1) and the skill-guided agent (A2) the episode. The arrows of the panel
    move to the next question or configuration, and the address of the page names the open record.

<div id="ex" class="ex">
<p class="ex-muted">Loading the records …</p>
<noscript><p>The explorer needs JavaScript. The records are in <code>results/crosskg_v2/matwerk/test/</code> of the repository.</p></noscript>
</div>

## Compare two configurations or two models

Two configurations for the model chosen above the matrix, or two models in one configuration, question by
question. A bar runs from the centre line towards the side with the higher value F1, and its length is the
difference. The counts give the questions on which each side is higher and the ties; the filter of the matrix
applies here as well. Click a value to open its record.

<div id="ex-compare" class="ex"></div>

## How the agents act

Both agents answer with one action per reply: they search the labels of the graph (`SEARCH`), profile a class
(`CLASS`), look for the paths between two classes or a class and an entity (`PATHS`), list the triples around an
entity (`DESCRIBE`), run a draft (`RUN`) and give the final query (`FINAL`). The LLM-guided agent (A1) chooses every
action itself. The skill-guided agent (A2) follows the method of the `sparql-kg-qa` skill: after each observation
the program names the next step, and it sends back, once each, a final query that was never run, one that returned
nothing, and a `RUN` or final query that came before any term was grounded. An episode has at most ten action
replies; after the tenth the model is asked once for its final query ([Method](method.md#the-agents)).

The charts count replies by their action, for the model chosen above the matrix or for the seven open models
together. A reply in which the program found no action counts as *no action*; a `FINAL` without its query counts as
a `FINAL`, which the [Method](method.md#a1-and-a2-side-by-side) page counts among the unreadable replies. The
[Accuracy](results.md) page counts the model's own `RUN` calls, 1.3 per episode for A1 and 2.5 for A2; here a `RUN`
in the reply after the limit counts as well, although the program does not run it: it takes its query as the answer.

<div id="ex-flow" class="ex"></div>

## What the records hold

Source
:   `eval_raw.json` and, for the episodes, `agent_traces.jsonl` of each model in `results/crosskg_v2/matwerk/test/`;
    those of Claude Fable 5.2, run after the paper, in `results/fable52/matwerk/test/`.
    `scripts/build_site_explorer.py` writes the files this page reads to `docs/assets/data/explore/`.

Seconds and tokens
:   The seconds of a record include the LLM and the endpoint; a query that timed out is charged 120 seconds, as on
    the Accuracy page. Tokens are the input and output tokens of all calls of a record; US cents are given for the
    models behind an API.

Rows
:   The records keep whether a predicted query returned rows, not how many. For an agent, the number of rows comes
    from the last reply that ran the final query, if one did: a `RUN` of the model or, with the skill-guided agent,
    the program's run of a final query the model had not run. Two queries count as the same when they differ only
    in comments, `PREFIX` declarations and white space. The reply after the limit is never run.

Episodes
:   The records keep the first 400 characters of each observation and the first 200 of each argument, and the page
    shows them as kept. Tokens and seconds are recorded for an episode, not for each reply; a `RUN` reply shows the
    seconds of its query.

E-mail addresses
:   Values, answers, queries and observations show only the domain of an e-mail address.

Claude Fable 5.2
:   Run on 1 December 2026, after the paper, on the same questions and configurations. Its agents ran with a later
    fix of the `SEARCH` action, so its episodes are not strictly comparable with those of the paper
    ([Models](models.md#claude-fable-52-added-after-the-paper)).
