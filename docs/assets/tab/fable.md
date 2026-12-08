<div class="tab-compact" markdown>

| configuration | Claude Fable 5.2 [95% CI] | Claude Opus 5.5 | Δ (Fable − Opus) | p (paired) | open models (mean) | seconds (Fable / Opus) | US cents (Fable / Opus) |
|---|---|---|---|---|---|---|---|
| S0 zero-shot | **36.0** [25–47] | 22.2 | +13.8 | 0.013 | 0.0 | 34.9 / 16.9 | 5.2 / 1.6 |
| S1 ontology elements | 26.3 [16–37] | **29.0** | −2.7 | 0.599 | 1.0 | 21.8 / 11.9 | 4.9 / 2.1 |
| S2 SPARQL query examples | **67.1** [58–76] | 54.2 | +12.9 | <0.001 | 25.1 | 9.8 / 6.9 | 4.8 / 2.3 |
| S3 patterns | **62.9** [53–73] | 53.2 | +9.6 | 0.027 | 25.6 | 7.4 / 5.9 | 4.5 / 2.2 |
| S4 S1 + S2 | **72.5** [64–81] | 52.5 | +19.9 | <0.001 | 18.9 | 7.7 / 5.5 | 5.6 / 2.8 |
| S5 S1 + S2 + S3 | **76.3** [68–84] | 58.7 | +17.6 | <0.001 | 23.4 | 5.9 / 6.2 | 6.7 / 3.4 |
| A1 LLM-guided agent | **84.5** [79–90] | 76.1 | +8.4 | 0.001 | 44.1 | 12.6 / 12.6 | 14.1 / 7.8 |
| A2 skill-guided agent | **77.3** [71–83] | 69.5 | +7.8 | 0.010 | 49.6 | 16.9 / 13.8 | 18.2 / 8.9 |

</div>

The whole run (448 records) cost US$ 35.81 with Claude Fable 5.2 and US$ 17.43 with Claude Opus 5.5, at the list prices of each.
