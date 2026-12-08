<div class="tab-compact tab-text" markdown>

| model | developer | parameters | reasoning | best configuration | value F1 | seconds |
|---|---|---|---|---|---:|---:|
| Ministral 3 8B (`ministral-3:8b`) | Mistral AI | 8B | no reasoning mode | A2 (skill-guided agent) | 62.5 | 39 |
| Qwen3.5 9B (`qwen3.5:9b`) | Alibaba | 9B | off | A1 (LLM-guided agent) | 32.5 | 17 |
| Gemma 4 12B (`gemma4:12b`) | Google | 12B | off | A2 (skill-guided agent) | 69.7 | 107 |
| gpt-oss 20B (`gpt-oss:20b`) | OpenAI | 21B (3.6B active, mixture of experts) | lowest effort (cannot be off) | A2 (skill-guided agent) | 44.2 | 37 |
| Qwen3.5 27B (`qwen3.5:27b`) | Alibaba | 27B | off | A1 (LLM-guided agent) | 81.4 | 28 |
| OLMo 3.1 32B (`olmo-3.1:32b-instruct`) | Ai2 | 32B | no reasoning mode | A2 (skill-guided agent) | 15.2 | 98 |
| gpt-oss 120B (`gpt-oss:120b`) | OpenAI | 117B (5.1B active, mixture of experts) | lowest effort (cannot be off) | A2 (skill-guided agent) | 52.4 | 43 |
| Claude Opus 5.5 (`claude-opus-5-5`) | Anthropic | not disclosed | adaptive thinking, medium effort | A1 (LLM-guided agent) | 76.1 | 13 |

</div>
