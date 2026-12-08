The sections *How the full agents use the actions* and *What to build next* are computed from the paper's records (`results/crosskg_v2`: 7 open models, 784 episodes of the two full agents). The results of the ablation are computed from `results/action_ablation`: 7707 episodes of 7 models (Ministral 3 8B, Qwen3.5 9B, Gemma 4 12B, gpt-oss 20B, Qwen3.5 27B, OLMo 3.1 32B, gpt-oss 120B) in 20 configurations. Cells with fewer than 90% of the 56 questions enter no mean and no test yet: Qwen3.5 9B in `a1_nodescribe` (0); OLMo 3.1 32B in `a2_nosearch` (29); Qwen3.5 9B in `a2_noclass` (48); Qwen3.5 9B in `a2_nodescribe` (19).

??? info "Questions per model and configuration"

    | configuration | Ministral 3 8B | Qwen3.5 9B | Gemma 4 12B | gpt-oss 20B | Qwen3.5 27B | OLMo 3.1 32B | gpt-oss 120B |
    |---|---:|---:|---:|---:|---:|---:|---:|
    | A1 (`a1`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 without SEARCH (`a1_nosearch`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 without CLASS (`a1_noclass`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 without PATHS (`a1_nopaths`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 without DESCRIBE (`a1_nodescribe`) | 56 | – | 56 | 56 | 56 | 56 | 56 |
    | A1 without RUN (`a1_norun`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 without CLASS and PATHS (`a1_noclasspaths`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 RUN alone (`a1_runonly`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A1 with A2's observations (`a1_obs`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2 (`a2`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2 without SEARCH (`a2_nosearch`) | 56 | 56 | 56 | 56 | 56 | *29* | 56 |
    | A2 without CLASS (`a2_noclass`) | 56 | *48* | 56 | 56 | 56 | 56 | 56 |
    | A2 without PATHS (`a2_nopaths`) | 56 | 52 | 55 | 56 | 56 | 56 | 56 |
    | A2 without DESCRIBE (`a2_nodescribe`) | 56 | *19* | 56 | 56 | 56 | 56 | 56 |
    | A2 without RUN (`a2_norun`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2 without CLASS and PATHS (`a2_noclasspaths`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2 RUN alone (`a2_runonly`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2, written method and observations (`a2_method`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2 without the coach (`a2_nocoach`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |
    | A2 without the checks (`a2_nochecks`) | 56 | 56 | 56 | 56 | 56 | 56 | 56 |

    In italics: fewer than 90% of the questions.
