---
name: sparql-kg-qa
description: Use when a natural-language question has to be answered from a knowledge graph behind a SPARQL endpoint, when given a SPARQL endpoint URL to explore, or when writing or debugging SPARQL for an RDF graph whose schema you do not already know.
---

# Answering questions over a SPARQL knowledge graph

## Overview
The live graph, not your memory of an ontology, decides which classes, properties and paths exist. Ground every term in the endpoint, find the path the instances actually use, run the query, and let the result counts tell you whether it is right.

Tool: `python <this skill's base directory>/scripts/kgq.py <command>` (Python 3.8+, standard library only). Every command prints compact text; `-h` lists its options.

## Workflow
1. `kgq.py connect <URL>` remembers the endpoint and prints the named graphs, the most-used classes and properties with labels and counts, and the prefixes that `run` declares for you.
2. `kgq.py search <word> [<word> ...]` maps each concept and named entity in the question to classes, properties and entities. One search per argument; quote multi-word names. Search synonyms too (author: creator, contributor; city: place, location). A class flagged `!obsolete` or with 0 instances is not the one the data uses.
3. `kgq.py class <CLASS>` profiles the anchor class: every outgoing predicate with the type of node it reaches, the literal values one hop further (names, URLs and e-mails often sit on an intermediate node), and incoming links.
4. `kgq.py paths <A> <B>` shows how instances of two classes, or a class and one entity, actually connect: direction, intermediate node type, how many instances. Add `--hops 3` when 1-2 hops find nothing.
5. Write the query to a file and `kgq.py run q.rq`. Read its warnings before you trust the rows:
   - EMPTY: a term, an edge direction or a label filter is wrong. Re-check with `search` / `class` / `paths`; one empty result is not an answer.
   - duplicates or rows far above every column's distinct count: add DISTINCT; tie each OPTIONAL to its own node type, or the OPTIONALs multiply.
   - LIMIT or server cap reached: the answer is cut off.
   - a column never bound: its OPTIONAL never matches; the value lives somewhere else (`class` shows where).
   - compare the row count with the instance count `class` reported (12 projects should not give 900 rows).
6. `kgq.py describe <IRI>` shows every triple around one entity when a join or filter misbehaves.

## The final query
- SELECT the variables that answer the question and no unrelated columns; for "how many", one COUNT(DISTINCT ...).
- DISTINCT, and no LIMIT when the question asks for all of something.
- Match a named entity case-insensitively on the label text you saw in `search`: `FILTER(CONTAINS(LCASE(STR(?name)), "acme institute"))`.
- Declare every prefix: `kgq.py run --final q.rq` prints the self-contained query.

## Answer format
End with the final query in one ```sparql block, then the answer in a sentence or a short list. Name any assumption, for example which of several matching entities you chose.

## Common mistakes
| Mistake | Fix |
|---|---|
| Writing a predicate you expect (`worksAt`, `hasAuthor`) | `search` and `class`: use what the data has |
| Following the ontology's intended path when the data uses another | `paths` shows what instances really do |
| Trusting a non-empty result | check row and distinct counts against `class` |
| Reading a name with `rdfs:label` on the entity itself | `class` shows whether names hang off an intermediate node |
| COUNT without DISTINCT | the store may hold the same triple in several graphs |
