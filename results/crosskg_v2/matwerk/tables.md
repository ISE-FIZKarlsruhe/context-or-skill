# MatWerk KG v2.2.1: results of the evaluation

Configurations: S0 zero-shot; S1 ontology elements; S2 SPARQL query examples; S3 patterns; S4 S1 + S2; S5 S1 + S2 + S3; A1 LLM-guided agent; A2 skill-guided agent. The agents receive the retrieved context of S5.

## 1. Value F1 (%) on the 56 questions

Per model and configuration; each model's best configuration in bold; a count in parentheses is the number of questions of an incomplete cell. Open mean: per-question mean over the seven open models on the questions all of them have, its bootstrap 95% CI, seconds and tokens per question, and the mean per complexity class (number of questions).

| model | S0 | S1 | S2 | S3 | S4 | S5 | A1 | A2 |
|---|---|---|---|---|---|---|---|---|
| Ministral 3 8B | 0.0 | 0.0 | 5.4 | 16.4 | 9.6 | 10.4 | 41.9 | **62.5** |
| Qwen3.5 9B | 0.0 | 0.0 | 5.8 | 19.6 | 2.0 | 7.3 | **32.5** | 22.9 |
| Gemma 4 12B | 0.0 | 0.0 | 29.2 | 31.1 | 24.4 | 42.0 | 64.0 | **69.7** |
| gpt-oss 20B | 0.0 | 0.0 | 36.3 | 32.5 | 29.0 | 30.5 | 32.4 | **44.2** |
| Qwen3.5 27B | 0.0 | 1.2 | 50.4 | 36.2 | 37.9 | 32.3 | **81.4** | 80.3 |
| OLMo 3.1 32B | 0.0 | 1.2 | 1.9 | 6.5 | 1.7 | 4.4 | 5.7 | **15.2** |
| gpt-oss 120B | 0.0 | 4.5 | 46.9 | 36.9 | 27.4 | 37.2 | 50.6 | **52.4** |
| **open mean** | 0.0 | 1.0 | 25.1 | 25.6 | 18.9 | 23.4 | 44.1 | **49.6** |
| 95% CI | 0–0 | 0–2 | 20–31 | 19–33 | 14–24 | 18–29 | 38–50 | 44–56 |
| seconds | 4.3 | 6.2 | 7.0 | 6.1 | 10 | 10 | 30 | 56 |
| tokens | 0.7k | 1.6k | 2.3k | 2.3k | 3.1k | 4.6k | 67k | 97k |
| row F1 | 0.0 | 0.5 | 19.0 | 23.7 | 15.4 | 19.2 | 39.6 | 41.2 |
| one-hop (4) | 0.0 | 0.0 | 34.5 | 32.1 | 31.0 | 32.7 | 64.3 | 66.7 |
| two-hop (16) | 0.0 | 0.9 | 28.5 | 25.1 | 25.8 | 23.1 | 41.2 | 51.3 |
| multi-hop (25) | 0.0 | 0.0 | 20.6 | 19.2 | 10.8 | 16.3 | 39.5 | 43.2 |
| aggregation (11) | 0.0 | 3.7 | 26.8 | 38.5 | 22.9 | 36.8 | 51.2 | 55.3 |
| Claude Opus 5.5 | 22.2 | 29.0 | 54.2 | 53.2 | 52.5 | 58.7 | **76.1** | 69.5 |

## 2. Paired tests (open models, 56 questions)

Sign-flip permutation test over questions on the per-question mean over the open models (10,000 resamples, two-sided); Δ in F1 points, uncorrected p, and Holm's adjusted p over the 10 value-F1 tests († p < 0.05 uncorrected, not significant after Holm).

| contrast | Δ value F1 | p | Holm p | Δ row F1 | p |
|---|---|---|---|---|---|
| S1 vs S0: ontology elements | +1.0 | 0.133 | 0.385 | +0.5 | 0.253 |
| S2 vs S0: SPARQL query examples | +25.1 | <0.001 | <0.001 | +19.0 | <0.001 |
| S3 vs S0: patterns | +25.6 | <0.001 | <0.001 | +23.7 | <0.001 |
| S3 vs S2: patterns vs examples | +0.5 | 0.906 | 0.906 | +4.8 | 0.265 |
| S4 vs S2: elements added to examples | −6.2 | 0.002 | 0.008 | −3.6 | 0.044 |
| S5 vs S4: patterns added | +4.6 | 0.128 | 0.385 | +3.8 | 0.167 |
| A1 vs S5: LLM-guided agent, same context | +20.6 | <0.001 | <0.001 | +20.4 | <0.001 |
| A2 vs S5: skill-guided agent, same context | +26.2 | <0.001 | <0.001 | +22.0 | <0.001 |
| A2 vs S3: against the best single pass | +24.0 | <0.001 | <0.001 | +17.5 | <0.001 |
| A2 vs A1: skill- vs LLM-guided | +5.5 | 0.025† | 0.099 | +1.6 | 0.511 |

## 3. Questions whose source query is among the retrieved examples

Retrieval places a question's own source query among its three SPARQL query examples for 49 of the 56 questions; open-model means on each group.

| group | S0 | S1 | S2 | S3 | S4 | S5 | A1 | A2 |
|---|---|---|---|---|---|---|---|---|
| source query retrieved (49) | 0.0 | 1.1 | 28.6 | 28.4 | 21.3 | 25.3 | 46.0 | 51.7 |
| not retrieved (7) | 0.0 | 0.0 | 0.8 | 6.1 | 2.0 | 10.2 | 30.2 | 34.5 |
