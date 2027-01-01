# Phase 9 · Checked Python and SQLite routing

**Phase 9 passed 139 of 144 tasks (96.5%), matching the independent Codex control.** It kept every Phase 8 pass and added two. It saved **436,994 Codex tokens (51.6%)** against Phase 8 and **1,557,153 (79.1%)** against Codex alone on the same tasks.

| Policy | Passed all cases | Local answers | Codex calls | Codex tokens | Qwen tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex alone | 139/144 (96.5%) | 0 | 144 | 1,967,604 | 0 |
| Phase 8 | 137/144 (95.1%) | 82 | 62 | 847,445 | 59,422 |
| Phase 9 | 139/144 (96.5%) | 114 | 30 | 410,451 | 66,775 |

[Per-task results](CODEX-REFINE.csv) · [Four earlier failures](CODEX-REFINE-REGRESSIONS.csv) · [Previous 120-task study](CODEX-REPAIR.md)

The largest gain came from telemetry. Phase 9 handled 23 of 24 tasks locally, up from two. Across all groups, 23 additional answers passed the bounded checker without another generation and nine required a targeted Qwen revision. Qwen use rose by 7,353 tokens (12.4%). The local and provider models use different tokenizers. The study measures provider token savings. Energy, carbon and monetary savings were outside its scope.

## Four Phase 8 regressions

The original four misses passed separately with Qwen 4B and **zero provider calls**. Each passed six routing and six reserved cases. All 48 checks are excluded from the new benchmark.

| Original task | Reproduced local problem | Phase 9 behavior |
| --- | --- | --- |
| 40 · Region allowlist | A substring could qualify a longer region name. | Check whole normalized labels against an explicit set of options from the draft and prompt. |
| 52 · Peak magnitude | The checker rejected a valid generator with an empty-input default. | Verify the bounded generator and default in the expression interpreter. |
| 57 · Ordering check | The checker could not iterate over adjacent indices. | Allow a bounded range inside the single comprehension. |
| 117 · Running shop volume | Grouping by receipt lost the running total within each shop. | Give Qwen a row-preserving window-function hint and verify the resulting query. |

The original history contains counters and outcomes. It does not contain provider answer text. The diagnoses describe local reproductions.

## Results by task type

The first three scores count tasks that passed all twelve examples. The token columns include only Codex input and output.

| Workload | Codex | Phase 8 | Phase 9 | Local answers 8 → 9 | Control tokens | Phase 8 tokens | Phase 9 tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python · Scheduling | 23/24 | 22/24 | 22/24 | 16 → 17 | 327,309 | 109,154 | 95,456 |
| Python · Logs and paths | 23/24 | 22/24 | 22/24 | 14 → 19 | 327,009 | 136,432 | 68,317 |
| Python · Telemetry | 23/24 | 23/24 | 24/24 | 2 → 23 | 327,099 | 300,073 | 13,613 |
| SQLite · Queues | 24/24 | 24/24 | 24/24 | 23 → 23 | 327,768 | 13,655 | 13,655 |
| SQLite · Service metrics | 24/24 | 23/24 | 23/24 | 21 → 21 | 329,042 | 41,305 | 41,305 |
| SQLite · Analytics | 22/24 | 23/24 | 24/24 | 6 → 11 | 329,377 | 246,826 | 178,105 |
| All Python | 69/72 | 67/72 | 68/72 | 32 → 59 | 981,417 | 545,659 | 177,386 |
| All SQLite | 70/72 | 70/72 | 71/72 | 50 → 55 | 986,187 | 301,786 | 233,065 |

| Phase 9 local model | Attempts | Selected | Passed all cases | Input | Output |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 0.6B | 90 | 4 | 3 | 10,054 | 1,970 |
| Qwen3 4B | 319 | 110 | 109 | 45,992 | 8,759 |

Of 114 local answers, 112 passed (98.2%). Of 30 Codex handoffs, 27 passed. On 14 tasks the handoff used more tokens than the independent control, by at most 76 tokens. Those differences are included in the totals. The 4B model produced 39 targeted revisions beyond the Phase 8 attempts, including revisions that still required a handoff.

## Accuracy and remaining errors

Phase 9 gained **Negative positions** through sequence verification and **Kind volume** through a revised window query. No Phase 8 pass was lost. Compared with direct Codex, Phase 9 gained those two tasks and **Above peer average**. Direct Codex alone passed **Allocation pressure**, **Incident trailer** and **State counters**. Both missed **Quarter label** and **Proxy rewrite**.

| New miss | Final route | What the post-run local replay showed |
| --- | --- | --- |
| 8 · Allocation pressure | Qwen 0.6B | The expression omitted rounding. The six routing examples already had at most one decimal place, so the first repeating decimal exposed the error. |
| 20 · Quarter label | Codex | The last local draft subtracted only one hour. It returned 89 for minute 1,380, where the quarter should have reset to 1. |
| 28 · Incident trailer | Codex | The local draft left trailing whitespace and stripped final delimiters that represented empty fields. |
| 36 · Proxy rewrite | Codex | The local draft dropped the leading slash for nonempty paths. |
| 104 · State counters | Qwen 4B | Filtering rows before grouping omitted states with zero qualifying tickets. |

The three rejected local drafts explain why routing escalated. The provider answers also failed validation, but their exact failure modes cannot be reconstructed from the saved counters. The replay did not change any score. An unsupported expression or a query exceeding the work limit also counts as a miss. The equal totals against Codex conceal different errors. One paired run cannot establish equivalent accuracy on other projects.

## Protocol

1. The [72 Python expressions](../data/refine-python.json) and [72 SQLite queries](../data/refine-sql.json) are newly authored operations and service desk tasks with synthetic fixtures. The runner rejects repeated normalized prompts from this suite and previous routing, calibration and coding suites. Related tasks share patterns. The benchmark tests self-contained coding requests and leaves repository-wide edits and production workloads unevaluated.
2. The study froze the tasks, expected values, model configuration and routing and checker source hashes before measuring the first task. It used 864 routing examples and 864 separate scoring cases. A task had to pass all twelve checks, with numeric tolerance and ordered SQL outputs. Reserved cases became available only to the final scorer. Study outcomes do not train the router.
3. Phase 8 retained its original selection, checks and retry policy. Phase 9 reused the same drafts, checked categorical membership and bounded sequences, and could request one further 4B revision. Coverage failures still went to Codex. The same final checker scored all three policies. The model prompts contained the request and type or schema description. Fixtures and expected outputs stayed local.
4. The installed Codex CLI ran each control in a fresh, read-only temporary Git project. A handoff was independent of the control. A task needing a handoff under both policies used one shared response for that handoff. Up to two provider calls ran concurrently. Local model access was serialized.
5. The earlier Phase 8 report used a different workload. Here the Phase 8 comparison is a fresh measurement on the 144 new tasks. The two studies' aggregate savings percentages are workload-dependent.

## Accounting and timing

| Policy | Input | Cached input included | Output | Total | Uncached input + output |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex alone | 1,955,660 | 1,670,016 | 11,944 | 1,967,604 | 297,588 |
| Phase 8 | 841,421 | 731,392 | 6,024 | 847,445 | 116,053 |
| Phase 9 | 407,118 | 355,200 | 3,333 | 410,451 | 55,251 |

The entire experiment consumed **2,815,049 Codex tokens across 206 distinct calls**. This includes 144 independent controls and 62 handoffs. All 30 Phase 9 handoffs were shared with Phase 8. Adding all three policy totals would count those calls twice. Each recorded call ID was checked against completed read-only CLI usage, with input plus output equal to the recorded total. Cached input is included once.

Excluding cached input, Phase 9 used 52.4% fewer provider tokens than Phase 8 and 81.4% fewer than direct Codex. The largest control used 13,850 tokens for **Worker minutes**, near the median of 13,655. Excluding that task and both paired routes would give savings of 52.4% versus Phase 8 and 79.7% versus Codex. The reported totals include all tasks.

Median Phase 9 route time was **4.42 seconds**, compared with **6.65 seconds** for the independent Codex call. Route time includes Qwen attempts and any Phase 9 handoff. It excludes model startup, waiting for the local engine, control calls and final scoring. Network latency and provider caching can vary.

## Reproduction

Open **Codex CLI → Task routing → Phase 9**. Expand **Results by task type** for the earlier regressions and **Study decisions** for individual paths. The published CSV also works with an empty local history.

- Replay the four historical misses without Codex using `.\.venv\Scripts\python.exe -m tests.refine_regressions`.
- Run a new paired study with `.\ecoagent.cmd codex-route-bench --refine`. A full run uses 144–288 actual Codex calls.
- Continue with `.\ecoagent.cmd codex-route-bench --refine --resume <batch>`. Export with `.\ecoagent.cmd codex-routes --study <batch>`.

The study fingerprint is `c6854bc9515fa82f3c4313a52a6b0bb3e8fff7e1b67d69c8c627190001ce247c`.
