# Phase 7 · Checked coding with Qwen

Phase 7 used **369,376 Codex tokens**, saving **944,163 (71.9%)** against the same 96 tasks on Codex alone. Qwen completed **69/96** locally. Phase 7 passed **93/96 (96.9%)** and Codex alone passed **92/96 (95.8%)**.

| Policy | Tasks passing all cases | Codex calls | Codex tokens | Saved vs Codex | Qwen tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex alone | 92/96 (95.8%) | 96 | 1,313,539 | — | 0 |
| Phase 6 verified | 92/96 (95.8%) | 96 | 1,313,539 | 0% | 0 |
| Initial coding pilot | 90/96 (93.8%) | 21 | 287,390 | 78.1% | 22,211 |
| Phase 7 with coverage checks | 93/96 (96.9%) | 27 | 369,376 | 71.9% | 21,217 |

The tasks represent self-contained development work on EcoAgent. They include metering, pagination, cache expiry, log cleanup, report queries, joins and window functions. The workloads use synthetic test inputs. This comparison does not establish accuracy for repository edits, tool use or arbitrary production workloads.

## Where Qwen helped

| Task type | Codex passed | Phase 7 passed | Local answers | Codex only | Phase 7 Codex | Saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Python · Resource metrics | 16/16 | 16/16 | 13/16 | 218,201 | 40,925 | 81.2% |
| Python · Data handling | 18/20 | 18/20 | 14/20 | 272,363 | 81,807 | 70.0% |
| Python · Logic and fixes | 12/12 | 12/12 | 6/12 | 163,114 | 81,799 | 49.9% |
| SQLite · Filters | 15/16 | 15/16 | 13/16 | 219,481 | 41,063 | 81.3% |
| SQLite · Aggregates | 16/16 | 16/16 | 12/16 | 219,747 | 54,899 | 75.0% |
| SQLite · Joins and analytics | 15/16 | 16/16 | 11/16 | 220,633 | 68,883 | 68.8% |
| All Python | 46/48 | 46/48 | 33/48 | 653,678 | 204,531 | 68.7% |
| All SQLite | 46/48 | 47/48 | 36/48 | 659,861 | 164,845 | 75.0% |

| Local model | Attempts | Accepted | Passed all cases | Input tokens | Output tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 0.6B | 47 | 9 | 9 | 6,086 | 1,074 |
| Qwen3 4B | 81 | 60 | 60 | 11,716 | 2,341 |

Of the 69 locally accepted answers, 69 passed the complete suite. The coverage checks routed 6 tasks directly to Codex. Another 21 went to Codex after local attempts. Local token counts include discarded attempts. Static checks generated no answers.

## Accuracy and revision history

| Paired outcome | Tasks |
| --- | --- |
| Only Phase 7 passed | Savings ledger, Latest local success |
| Only the Codex control passed | Nearest hits |
| Both failed | Oldest pending, Failures in window |

The initial pilot exposed local failures on **Retry policy**, **Branch label** and **Newest per source**. All three passed the four routing examples. The revised policy checks whether each input in a multi-input Boolean decision independently changes the result in the examples. For a consistent prefix or suffix removal with an unchanged example, it also checks for a repeated occurrence. For grouped earliest or latest timestamps, the examples must include a tie at the selected end within a group. Insufficient coverage sends the task directly to Codex. This rule uses the supplied examples, without task names or reference code.

The new checks changed six routes, including three that had already passed. All six passed on recheck. They covered GPU admission, cache expiry, retry policy, the profiling switch, branch labels and the newest record per source. The revised comparison retains the other 90 decisions and their original measurements. The pilot informed the revision, so the result describes a **re-evaluation on the same tasks**. An independent test set is needed to assess generalization.

All three remaining Phase 7 misses came from Codex. The controls also missed the two Python tasks. On SQLite, the independent Codex fallback failed the nearest-hits query that the control passed. Qwen passed two other SQLite tasks that the control missed. The one-task advantage in the total is small.

## Evaluation method

- All 96 prompts were distinct from the previous routing suites. The [Python tasks](../data/coding-python.json) have explicit expected outputs. The [SQLite tasks](../data/coding-sql.json) have reference queries over synthetic versions of five application tables. See the [fixture generator](../ecoagent/coding_study.py).
- Models received the task and the parameter names and types or table definitions. No examples, reference queries, stored answers or usage rows were supplied. The study ran the installed Codex CLI in read-only mode in a temporary Git project. Both Qwen3 models ran locally with greedy decoding.
- Each task had four routing cases and at least four reserved cases. Across the suite there were 384 routing cases and 403 reserved cases. A task passes only if all cases match. The checker compares values, row order and Boolean types. Floating-point comparisons allow a relative tolerance of 1e-10 and absolute tolerance of 1e-9.
- The Python checker supports a bounded subset of expressions. SQL runs in isolated memory databases with query restrictions. Unsupported syntax, incorrect answers and validation limits all count as misses. Only metrics are retained, so the exact reasons for individual provider misses cannot be reconstructed.
- The Phase 6 capability check selected direct Codex on all 96 prompts without changing them. The two controls therefore share one measured call per task. Every Phase 7 provider result comes from a separate invocation. Independent Codex responses can differ even on the same task.

## Token accounting and latency

| Policy | Input | Cached portion of input | Output | Total |
| --- | ---: | ---: | ---: | ---: |
| Codex alone and Phase 6, shared | 1,306,082 | 1,093,760 | 7,457 | 1,313,539 |
| Phase 7 | 367,332 | 304,896 | 2,044 | 369,376 |

The experiment used **1,682,915 Codex tokens across 123 distinct calls**. These included 96 shared controls, 21 pilot fallbacks and six new calls after the coverage rules changed. The saving of 944,163 tokens compares the two deployment policies. Running the experiment consumed both sides. Input includes provider-cached tokens. Output includes reasoning. Qwen and Codex have different tokenizers. Token counts alone cannot establish price, carbon or energy savings.

Median measured route time was 0.94 seconds, including retries and provider fallback where needed. The median Codex control call took 6.46 seconds. Qwen was already loaded. Route time excludes the separate control and final scoring.

## Inspect or repeat

[Phase 7 CSV](CODEX-CODING.csv) · [Pilot CSV](CODEX-CODING-PILOT.csv) · [Previous 72-task study](CODEX-VERIFIED.md)

Choose **Codex CLI → Task routing → Coding**. Expand **Results by task type** for the model breakdown and **Study decisions** for individual routes. The CSV revision column distinguishes retained measurements from new calls. The published report is separate from local usage and adaptive training.

Run `.\ecoagent.cmd codex-route-bench --coding` for a fresh 96-task study. It uses 96–192 provider calls. Resume a stopped study with `--coding --resume <batch>`. Export a study with `.\ecoagent.cmd codex-routes --study <batch>`.
