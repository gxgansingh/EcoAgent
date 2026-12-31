# Phase 8 · Local coding repair

On **120 new coding tasks**, Phase 8 passed **116/120 (96.7%)** and used **109,432 Codex tokens**. It saved **259,242 (70.3%)** versus Phase 7 and **1,685,238 (93.9%)** versus Codex alone. Qwen completed **112/120** locally, up from **93/120** on the same tasks.

| Policy | Passed all cases | Local answers | Provider calls | Codex tokens | Qwen tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex alone | 115/120 (95.8%) | 0 | 120 | 1,794,670 | 0 |
| Phase 7 | 115/120 (95.8%) | 93 | 27 | 368,674 | 25,954 |
| Phase 8 | 116/120 (96.7%) | 112 | 8 | 109,432 | 30,877 |

[Task-level counters](CODEX-REPAIR.csv) · [Historical regression checks](CODEX-REPAIR-REGRESSIONS.csv) · [Earlier 96-task study](CODEX-CODING.md)

## Three previous failures

I reproduced the local drafts with the original inputs and checked the fixes against both the routing and reserved cases. The earlier log retained counters but no provider responses, so the original provider failure mechanisms are unknown.

| Task | Reproduced problem | Phase 8 result |
| --- | --- | --- |
| Oldest pending | The local answer returned a Boolean or a missing value instead of selecting the first item. | Qwen 4B revised the expression to preserve zero and handle an empty queue. |
| Failures in window | The checker rejected a valid sum over a filtered generator. | The extended interpreter verified the original Qwen 4B expression. |
| Nearest hits | The SQL draft omitted the semantic category filter. | Qwen 4B matched the task word to the category column and corrected the query. |

All three passed on Qwen with **zero provider calls**. These checks are excluded from the 120-task scores and savings.

## Results by task type

The first three score columns show tasks that passed every test. The last three columns count Codex input and output tokens.

| Workload | Codex passed | Phase 7 passed | Phase 8 passed | Local answers 7 → 8 | Control tokens | Phase 7 tokens | Phase 8 tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python · Commerce | 20/20 | 20/20 | 20/20 | 19 → 19 | 272,370 | 13,632 | 13,632 |
| Python · Text processing | 19/20 | 19/20 | 19/20 | 17 → 18 | 272,598 | 40,951 | 27,339 |
| Python · Collections | 18/20 | 17/20 | 18/20 | 6 → 18 | 427,969 | 190,688 | 27,272 |
| SQLite · Catalog filters | 20/20 | 20/20 | 20/20 | 20 → 20 | 273,063 | 0 | 0 |
| SQLite · Aggregation | 20/20 | 20/20 | 20/20 | 15 → 19 | 273,701 | 68,445 | 13,674 |
| SQLite · Joins and analytics | 18/20 | 19/20 | 19/20 | 16 → 18 | 274,969 | 54,958 | 27,515 |
| All Python | 57/60 | 56/60 | 57/60 | 42 → 55 | 972,937 | 245,271 | 68,243 |
| All SQLite | 58/60 | 59/60 | 59/60 | 51 → 57 | 821,733 | 123,403 | 41,189 |

## Local work and failures

| Phase 8 model | Attempts | Selected | Passed all cases | Input tokens | Output tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 0.6B | 75 | 9 | 9 | 8,508 | 1,622 |
| Qwen3 4B | 135 | 103 | 102 | 17,641 | 3,106 |

Phase 8 accepted 19 additional local answers. Of these, 12 passed the extended checker and 7 needed a revised draft. Qwen 4B generated 24 revision drafts. Qwen token use rose from 25,954 to 30,877, including rejected candidates. Of the 112 answers accepted locally, 111 passed every case (99.1%).

Phase 8 retained every task Phase 7 passed. The one additional pass was a distinct-product count. The region allowlist was the only local miss. The other three misses came from Codex fallbacks. The one-task gain is limited evidence about accuracy outside this suite.

| Paired result | Task names |
| --- | --- |
| Phase 8 passed and Phase 7 failed | Basket diversity |
| Phase 7 passed and Phase 8 failed | None |
| Phase 8 passed and Codex alone failed | ASCII product slug, Open stock turnover |
| Codex alone passed and Phase 8 failed | Region allowlist |
| All Phase 8 misses | Region allowlist, Peak magnitude, Ordering check, Running shop volume |

## How the comparison was run

1. The [60 Python tasks](../data/repair-python.json) and [60 SQL tasks](../data/repair-sql.json) were authored for this study. The runner rejects normalized prompt repeats across previous routing suites. These are newly authored application tasks with synthetic inputs. They cover commerce, processing text and collections, inventory, sales, deliveries and reporting. They do not test editing an entire repository or production traffic.
2. The routing policy, task inputs, expected results, reserved cases and configured model pins were frozen before the first study call. The two local Qwen models ran with greedy decoding. No study outcomes were used for training or prompt selection during the run.
3. The checker used 724 routing examples. Another 724 cases were reserved for final scoring. Public and reserved inputs are disjoint within each task. Models received the task and its variable names and types or table definitions. Local repair can identify a column matching a word in the task. Fixtures and expected answers stay outside model prompts.
4. Phase 7 used its existing selection, coverage rules and draft acceptance checks. Phase 8 reused those attempts and tried a bounded expression checker and at most two local revisions on unresolved drafts. A coverage failure still went directly to Codex. All three policies were scored using the same extended test runner after selection. Outputs require the requested type, values and row order with numeric tolerance.
5. Each control was a fresh installed Codex CLI call in an empty read-only Git project. A separate provider response was measured whenever Phase 7 required one. When both policies needed an identical fallback for the same task, they shared that call. The independent control was never used as a fallback.

## Accounting

| Policy | Input | Cached input included | Output | Total |
| --- | ---: | ---: | ---: | ---: |
| Codex alone | 1,785,236 | 1,529,421 | 9,434 | 1,794,670 |
| Phase 7 | 366,620 | 323,712 | 2,054 | 368,674 |
| Phase 8 | 108,643 | 97,408 | 789 | 109,432 |

The experiment consumed **2,163,344 Codex tokens across 147 distinct calls**, including the controls. Adding the three policy totals would double-count shared fallbacks. The task CSV was reconciled to completed, read-only calls with full turn counters. Cached input and reasoning output count once. Local tokens use a different tokenizer. Token savings alone do not establish energy, price or carbon savings.

### Sensitivity to unusually large calls

The largest control was **Pack labels**, at 169,238 tokens, including 153,933 cached input tokens. The median control used 13,643 tokens. The published total includes every completed task. Removing just the largest control and both corresponding routes leaves 93.3% fewer Codex tokens than the control and 70.3% fewer than Phase 7 across the other 119 tasks.

Counting only uncached input plus all output gives 265,249 tokens for the control, 44,962 for Phase 7 and 12,024 for Phase 8. These secondary counts illustrate the effect of provider caching. They are not billing estimates.

Median Phase 8 routing time was 0.63 s. The median Codex control took 5.64 s. Routing time covers local attempts and any Phase 8 fallback. It excludes model startup, waiting for GPU access, separate controls and final scoring. Provider latency varies.

Passing test cases cannot prove general correctness. Unsupported syntax and work-limit failures also count as misses. This is one paired run on self-contained expressions and read-only queries. Performance can differ on other workloads or CLI configurations.

## Reproduce

Open **Codex CLI → Task routing → Phase 8** for the measured results. Expand **Results by task type** and **Study decisions** for local attempts, retries and individual paths. The checked-in CSV works without a local history database.

- Run `.\.venv\Scripts\python.exe -m tests.repair_regressions` for the three old problems without provider calls.
- Run `.\ecoagent.cmd codex-route-bench --repair` to repeat the full paired study with 120–240 real Codex calls.
- Resume an interruption with `--repair --resume <batch>`. Export the metrics with `.\ecoagent.cmd codex-routes --study <batch>`.

The study fingerprint is `d1337202343354d735270f64eea29b513e59f9dbfac45f44599a9b52410c06c4`.
