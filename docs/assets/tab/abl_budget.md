| measure | A1 | A2 | how it is computed |
|---|---:|---:|---|
| episodes of the open models | 392 | 392 | every model × question |
| reach the reply limit | 44% (171) | 55% (215) | 11 replies: ten with an action and the one asked for after the tenth (`steps` > 10) |
| value F1 at the limit / before it | 25.2 / 58.7 | 31.2 / 71.9 | mean value F1 of the two groups of episodes |
| replies the parser cannot read, per episode | 0.89 | 0.92 | `format_errors`; each spends a reply |
| SEARCH right after SEARCH, per episode | 1.56 | 0.31 | consecutive actions in the episode's trace |
| DESCRIBE right after DESCRIBE, per episode | 0.31 | 0.06 | consecutive actions in the episode's trace |
| the model never calls RUN | 43% (167) | 15% (57) | no RUN call of the model's own (A2's runs of an unrun final query do not count) |
| the final query is not one that ran | 69% (271) | 34% (132) | its text (whitespace, PREFIX declarations and # comments aside) matches no RUN that ran, the model's own or A2's run of an unrun final query; the query of the reply after the limit never counts as run |
| value F1 of those / of the others | 32.1 / 70.8 | 20.5 / 64.4 | mean value F1 of the two groups of episodes |
| over-answer | 15% (60) | 21% (82) | value recall 100 and value precision below 100: every gold value, and more |
| at most this gain if they answered exactly | +9.2 | +11.0 | Σ (100 − value F1) of those episodes ÷ all episodes |
| the 8 questions whose gold walks four or more edges | 35.3 | 35.0 | open-model mean on the questions with `hops` ≥ 4 in the benchmark |
| the 7 questions without their source query among the examples / the others | 30.2 / 46.0 | 34.5 / 51.7 | open-model mean; the source query is not among the three retrieved SPARQL query examples |
