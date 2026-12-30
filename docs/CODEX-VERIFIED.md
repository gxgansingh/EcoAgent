# Verified routing on 72 held-out tasks

Phase 6 matched all **72/72** reference answers, as did Phase 5 and Codex alone. It used **578,228 fewer Codex tokens (54.1%)** than Codex alone and **179,559 fewer (26.8%)** than Phase 5. Each comparison uses the same new questions.

| Policy | Exact matches | Codex tokens | Saved vs Codex | Provider calls | Qwen tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex alone | 72/72 | 1,068,277 | — | 72 | 0 |
| Phase 5 adaptive | 72/72 | 669,608 | 37.3% | 45 | 6,751 |
| Phase 6 verified | 72/72 | 490,049 | 54.1% | 33 | 1,447 |

The two earlier failures were reproduced and fixed separately. The original Phase 5 policy also got all 18 new source questions right. This run shows improved token efficiency at equal measured accuracy. It cannot establish a general improvement in accuracy.

## Where the savings came from

| Task type | Exact matches per policy | Codex alone | Phase 5 Codex | Phase 6 Codex | Phase 6 saved vs Codex |
| --- | ---: | ---: | ---: | ---: | ---: |
| Source lookups | 18/18 | 272,035 | 78,553 | 60,680 | 77.7% |
| Python traces | 24/24 | 352,340 | 322,958 | 58,723 | 83.3% |
| Short facts | 12/12 | 175,790 | 0 | 102,549 | 41.7% |
| Language basics | 10/10 | 146,530 | 146,530 | 146,530 | 0% |
| Cross-file and debugging | 8/8 | 121,582 | 121,567 | 121,567 | 15 fewer tokens |

Phase 6 resolved 38 tasks without generating tokens. These included 14 source lookups, 20 Python traces and four HTTP reason phrases. Both Qwen models tried the remaining eight short facts. One passed both checks. The other seven escalated to Codex, which cost extra tokens in that category. Codex supplied 33 final answers overall.

The largest reduction came from Python traces. Phase 6 validated supported operations locally. Four traces used constructs outside the verifier and went to Codex. Four source questions also went to Codex when the structural check could not establish a unique answer.

## Accounting

| Counter | Codex only | Phase 5 | Phase 6 |
| --- | ---: | ---: | ---: |
| Codex input | 1,067,260 | 668,829 | 489,681 |
| Cached input included above | 835,072 | 513,408 | 376,704 |
| Codex output | 1,017 | 779 | 368 |
| Qwen input | 0 | 6,690 | 1,378 |
| Qwen output | 0 | 61 | 69 |

The benchmark consumed **1,870,123 actual Codex tokens across 126 distinct CLI calls**. The two routing policies shared 24 provider calls. The savings above compare the cost in tokens of serving this workload under each policy. Running the experiment itself consumed the baseline and the unique routed calls. Every provider count in the [study CSV](CODEX-VERIFIED.csv) was reconciled with a completed read-only CLI call. Qwen counts include retries and cross-checks, excluding warm-up and embedding work.

## Two earlier failures reproduced and fixed

The installed Qwen 4B model reproduced both errors. The original verifier accepted the answers because both terms were present in the retrieved text. These regressions are **outside** the 72-task score.

| Question from Phase 5 | Original 4B response | Verified result | Evidence |
| --- | --- | --- | --- |
| Which output key stores unadjusted CPU energy? | `cpuJ` | `grossCpuJ` | [energy.py, line 39](../ecoagent/energy.py#L39) copies the input field into a different destination key. |
| What difficulty applies to a choice when `hard` is false? | `simple` | `moderate` | [routing.py, line 76](../ecoagent/routing.py#L76) takes the second condition when `hard` is false and `choice` is true. |

Both questions passed in Verified, Automatic, Adaptive and Local only with provider access blocked. Tests also change field names, omit flags, duplicate filenames and edit source files to check that the answer depends on the current code. The [original 40-task study](CODEX-ADAPTIVE.md) retains its 38/40 result.

## How verification works

- **Source lookups.** The verifier uses the indexer's eligible Git files. It requires an unambiguous file and named top-level function. It can inspect dictionary fields, keyword updates, fully specified branches, parameter positions, counts and literal defaults. It returns the evidence line. An unresolved short lookup in Verified mode goes to Codex.
- **Python expressions.** A restricted syntax-tree reader handles flat literals, selected integer operations, indexing, slicing and a small set of pure operations. It rejects unsupported statements and oversized values. It never executes a submitted program. HTTP status questions can use exact reason phrases from the Python standard library.
- **Other tasks.** The existing history-based policy chooses a starting model. For short factual requests with a single-answer instruction routed locally, both Qwen answers must pass checks and agree. Disagreement or failure triggers Codex. Agreement can still be wrong. Edits, tool use and cross-file analysis retain the provider route. Local only blocks all provider calls.

## Protocol

The study started on 29 December 2026 at 21:46 UTC. It used the installed Codex CLI 0.179.0 and local Qwen3 0.6B and 4B Instruct models through llama.cpp. The [72 authored questions](../data/codex-verified.json) were distinct from the 30 calibration prompts and both previous task lists after normalizing case and whitespace. Several questions cover familiar structures, including different branches of the same functions. Held out means unseen by the EcoAgent routing study. Model pretraining exposure is unknown.

1. Freeze the same profile for both policies before the first question. It used the 30 local calibration tasks and seven earlier questions with local observations. The prior 40-task holdout and this study were excluded from learning.
2. Work in a temporary Git project containing only `agent.py`, `energy.py` and `routing.py`. Keep references outside the checkout. Prepare one prompt and the same relevant source excerpts. Run an independent read-only Codex baseline for each task. Neither router receives the baseline answer or reference.
3. Compare the original Phase 5 policy with Phase 6. Share identical model calls only within the same question. Always keep the Codex-only baseline separate. Bypass the saved-answer cache. Reject incomplete measurements and changed source snapshots.
4. Compare whole answers after trimming outer whitespace and optional single backticks. Case, punctuation and internal whitespace count. Compute token savings using the summed Codex input and output across the same tasks. Cached input is already included. Qwen token counts use a different tokenizer and are shown separately.

## Inspect and reproduce

The [per-task CSV](CODEX-VERIFIED.csv) includes all three policies, token counters, local attempts, escalation reasons and exact-match flags. It excludes prompt text, raw answers, working paths and provider identifiers. Open **Codex CLI → Task routing → Verified** to inspect the results. A new installation can display the published CSV without importing it into live history.

From a configured project with Git, the local models and a signed-in Codex CLI, use the commands below. Calibration replaces the previous local calibration. The benchmark starts **72–144 real provider calls**. A different profile or CLI configuration can change the results.

```powershell
.\ecoagent.cmd codex-calibrate
.\ecoagent.cmd codex-route-bench --verified
```

To resume, append `--resume <batch>` to the benchmark command. To export one run, use `.\ecoagent.cmd codex-routes --study <batch>`. Select **All routed tasks** for the full routing history.

These results cover short, exact-answer tasks. Many can be checked directly, which favors local verification. They do not establish accuracy for long explanations, project edits or arbitrary repositories. The experiment measured token counts. Charges, latency, energy and carbon depend on other factors. Future revisions need fresh evaluation questions.
