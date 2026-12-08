---
title: Benchmark
---

<p class="kicker">Study</p>

# Benchmark

<p class="lead">56 test questions with gold queries on the pinned MatWerk KG release v2.2.1, derived from the
maintainers' 22 published SPARQL queries, each with a complexity class computed from its gold query.</p>

## From published queries to questions

The maintainers publish [22 worked SPARQL queries](https://nfdi.fiz-karlsruhe.de/matwerk/general_queries/). Most
of them list all entities of one type with their attributes: *What are the people present in the MatWerk KG? What
are the email addresses and ORCID IDs of these people?* Users of a question-answering service ask about one
entity, a condition or an aggregate instead. We therefore reformulated 21 of the 22 queries into one to four
competency questions each, with a single information need and none of the "list all" kind:

- *What is the email address of Stephan Wulfinghoff?*
- *Which software tools in the MatWerk KG are written in Fortran?*
- *Which organisation provides the most services?*

Each gold query is derived from its source query and verified on the pinned snapshot of release v2.2.1, where it
returns between one and nine rows. Of 58 drafted questions, two with long answer lists were dropped. The remaining
published query (gq15) asks for metadata entries that are not in release v2.2.1.

--8<-- "docs/assets/fig/per_query.html"

## Complexity classes

Every question gets a class from its gold query by a fixed rule:

aggregation
:   the query counts, groups, or orders and cuts the result (11 questions);

one-hop, two-hop, multi-hop
:   otherwise, by the number of non-type edges on the path from the node the label filter constrains, through the
    entity the question names, to the answer: one edge (4), two edges (16; typically a value on an intermediate
    node, such as the e-mail address), three to five edges (25; for example the contact person of a data portal).

The rule is implemented in `scripts/crosskg/cq_complexity.py`; the benchmark stores the class and the edge count
with each question.

--8<-- "docs/assets/fig/classes_count.html"

--8<-- "docs/assets/fig/answer_sizes.html"

## Development questions

The 22 competency questions of our earlier benchmark, drawn from those collected for the MatWerk Ontology and
supplemented, served as development questions. The single-pass prompt's rules and the agents' program were
written on them, never on the test questions; they are not part of any result on this site.

## The example pool and its overlap with the questions

The SPARQL query examples a deployment can offer are the maintainers' 22 published queries. We use them in the
form we repaired for release v2.2.1: 14 differ from the published text, 11 of them because the published query
returns a wrong answer set or none on v2.2.1, and 10 carry comments of ours on the modelling, written during that
repair and before the test questions.

Since the questions derive from these queries, retrieval places a question's own source query among its three
examples for 49 of the 56 questions, and first for 40. This mirrors a deployment, whose users ask about the entity
types its catalogue documents, but it favours the examples: the source query shows the path, though for a list of
all entities, and the model must still add the entity, filter or aggregate the question asks for. The results
report both groups separately ([Accuracy](results.md#single-pass-or-exploration)).

## Gold queries and graph releases

Releases re-model the graph. When v2.2.1 appeared, 31 of the 44 gold queries of our earlier benchmark broke: 15 ran
and returned nothing, and 16 returned a wrong answer set. A stale query does not fail visibly. The repository
therefore stores with every gold query its release (`kg_release`) and the size of its answer (`gold_rows`), and
`scripts/check_gold.py` runs the gold queries again and reports every count that changed. Without arguments it
checks the 44 gold queries of the earlier benchmark;
`python scripts/check_gold.py data/benchmark/matwerk-cq-v2.2.1.json` checks the 56 test questions. It queries the
live endpoint unless `SPARQL_ENDPOINT` names another, such as `http://localhost:8890/sparql` for the pinned
snapshot. The repair for v2.2.1 is documented query by query in `data/benchmark/GOLD_REPAIR_v2.2.1.md`;
`scripts/apply_gold_repair.py` rebuilds the earlier benchmark's files from its machine-readable form,
`data/benchmark/gold_repair_v2.2.1.json`.

## Files

<div class="paths" markdown>

| file | content |
|---|---|
| `data/benchmark/matwerk-cq-v2.2.1.json` | the 56 questions: `id`, `question`, `category`, `hops`, `gold_sparql`, `gold_rows`, `answers_preview` (up to five gold answer values), `kg_release`, `source_id` |
| `data/benchmark/matwerk-published-queries-v2.2.1.json` | the 22 published queries in their repaired form |
| `data/crosskg/matwerk/test.json`, `pool.json`, `dev.json` | the inputs of the evaluation, as `scripts/crosskg/prepare_matwerk.py` builds them |
| `data/patterns/matwerk_maintainer_patterns.json` | the maintainers' patterns, converted, with instance counts and attribute coverage |

</div>

## All 56 questions

??? info "The questions, their class, edge count, answer size and source query"

    <div class="wide-table" markdown>

    --8<-- "docs/assets/tab/questions.md"

    </div>
