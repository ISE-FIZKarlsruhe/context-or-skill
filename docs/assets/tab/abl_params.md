| parameter | value | in the code |
|---|---|---|
| resamples of the permutation test and of the bootstrap | 10,000 | `REPS`, matwerk_tables.py |
| random seed of each test and each interval | 0 (test), 0 (interval), numpy's `default_rng` | `perm_test`, `boot_ci` |
| confidence interval | 95%: the 2.5th and 97.5th percentiles of the resampled means | `boot_ci` |
| a model's cell enters a test if it holds at least | 90% of the questions (51 of 56) | `MIN_SHARE` |
| models in the means and tests | the 7 open models; Claude Opus 5.5 and any other model per model only | `OPEN`, `API` |
| a question depends on an action if removing it costs at least | 20 points of value F1 (open-model mean) | `DEPENDS`, action_tables.py |
| significance level, after Holm's correction | 0.05 | the bold Δ of the tables |
| variant tests corrected together | 7 variants × 2 agents = 14 in the default run (every variant test present, both agents) | `variant_tests` |
| contrasts of A2's aids corrected together | 8 | `CONTRASTS`, action_tables.py |
| replies per episode | 10 with an action, then one asked for the final query | `MAX_STEPS`, run.sh |
| a refused action | spends a reply; counted in `blocked_actions`, not in `tool_calls` | app/agent.py |
| a predicted query that timed out after more than 120 s | charged 120 seconds | `load`, action_tables.py |
| records left out | errors, and questions whose gold query returns nothing (`gold_rows` = 0) | `load` |
| association of an action with value F1 (Figure 2) | shown where both groups have at least 5 episodes | `table_association`, action_tables.py |
