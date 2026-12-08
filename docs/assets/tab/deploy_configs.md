<div class="tab-compact tab-text" markdown>

| configuration | what the model gets | Qwen3.5 27B | seconds | open models (mean) | seconds | Claude Opus 5.5 | seconds |
|---|---|---|---|---|---|---|---|
| **S0** zero-shot | the question only | 0.0 | 12 | 0.0 | 4 | 22.2 | 17 |
| **S1** ontology elements | 10 ontology elements | 1.2 | 10 | 1.0 | 6 | 29.0 | 12 |
| **S2** SPARQL query examples | 3 SPARQL query examples | 50.4 | 9 | 25.1 | 7 | 54.2 | 7 |
| **S3** patterns | 3 patterns | 36.2 | 8 | 25.6 | 6 | 53.2 | 6 |
| **S4** S1 + S2 | S1 + S2 | 37.9 | 11 | 18.9 | 10 | 52.5 | 6 |
| **S5** S1 + S2 + S3 | S1 + S2 + S3 | 32.3 | 11 | 23.4 | 10 | 58.7 | 6 |
| **A1** LLM-guided agent | S5 and a schema overview; the model chooses its actions | 81.4 | 28 | 44.1 | 30 | 76.1 | 13 |
| **A2** skill-guided agent | the same, following the skill's method, with next-step coaching and final-answer checks | 80.3 | 37 | 49.6 | 56 | 69.5 | 14 |

</div>
