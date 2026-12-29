# Adaptive Qwen and Codex routing

On 40 held-out short-answer tasks, adaptive routing used **265,100 fewer Codex tokens (44.8%)** than Codex alone. It answered **38/40 correctly (95%)**. Codex alone answered all 40 correctly. Both adaptive misses were local source lookups.

## What changed

| Policy | Exact matches | Codex tokens | Saved vs Codex | Qwen tokens | Codex calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex only | 40/40 (100%) | 591,282 | — | 0 | 40 |
| Fixed routing, Phase 4 | 23/40 (57.5%) | 120,841 | 79.6% | 4,927 | 8 |
| Adaptive routing, Phase 5 | 38/40 (95%) | 326,182 | 44.8% | 3,057 | 22 |

Adaptive routing changed 22 initial decisions. It gained 15 correct answers over fixed routing (+37.5 percentage points) at the cost of 205,341 additional Codex tokens. The comparison uses the same 40 tasks throughout. The [earlier nine-question study](CODEX-ROUTING.md) used a different task mix.

| Final answers by model | Qwen 0.6B | Qwen 4B | Codex | Escalated tasks |
| --- | ---: | ---: | ---: | ---: |
| Fixed | 10 | 22 | 8 | 8 |
| Adaptive | 0 | 18 | 22 | 2 |

The 0.6B model completed 10 tasks under the fixed policy. It fell below the reliability threshold in every calibrated group, so the adaptive policy skipped it for these tasks. The 4B model started all eight short facts, six checked Python traces and six source lookups. Two checked traces escalated to Codex. Adaptive routing sent language basics and unchecked Python traces directly to Codex because both local models had weak calibration results.

## Results by task type

| Task type | Codex | Fixed | Adaptive | Codex only tokens | Fixed Codex tokens | Adaptive Codex tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Short facts | 8/8 | 5/8 | 8/8 | 117,217 | 0 | 0 |
| Language basics | 8/8 | 2/8 | 8/8 | 117,238 | 0 | 117,238 |
| Checked Python | 6/6 | 6/6 | 6/6 | 88,096 | 29,377 | 29,377 |
| Other Python | 6/6 | 0/6 | 6/6 | 88,094 | 0 | 88,103 |
| Source lookups | 6/6 | 4/6 | 4/6 | 89,149 | 0 | 0 |
| Tool or debugging tasks | 6/6 | 6/6 | 6/6 | 91,488 | 91,464 | 91,464 |

The two misses were the original CPU energy key in `corrected` (task 29, `grossCpuJ`) and the difficulty label for a non-hard choice in `analyze` (task 31, `moderate`). The 4B model had passed 8/8 prior source lookups. Its runtime checks accepted both answers, but neither matched the reference. A term appearing in a retrieved excerpt does not prove that it answers the question. No changes were made to the routing decisions after seeing these outcomes.

## Historical performance

The router keeps the existing capability, privacy and context checks. Edits, debugging and cross-file tasks still require Codex. Sensitive prompts cannot be forwarded automatically. Local-only mode remains available. Adaptive routing is opt-in.

For each task type and local model, one success requires an accepted response and an exact match. A generation rejected by the verifier counts as an unsuccessful attempt for that model. The next model earns credit only for its own answer. Missing models, context failures, unscored requests and the held-out benchmark contribute no training observations.

Each estimate uses up to 30 local attempts per model and task type. Recent completed comparisons take priority, with remaining slots filled by the latest local calibration. Original nine-task benchmark repetitions count once per question, using the latest result. Two questions required Codex and supplied no local experience. This run used seven prior tasks, 30 separate calibration tasks and no custom comparisons.

| Frozen history | 0.6B passed | 0.6B estimate | 4B passed | 4B estimate |
| --- | ---: | ---: | ---: | ---: |
| Short facts | 2/7 | 33.3% | 6/6 | 87.5% |
| Language basics | 4/8 | 50.0% | 5/7 | 66.7% |
| Checked Python | 1/6 | 25.0% | 6/8 | 70.0% |
| Other Python | 1/6 | 25.0% | 3/6 | 50.0% |
| Source lookups | 4/6 | 62.5% | 8/8 | 90.0% |

The estimate is `(successes + 1) / (attempts + 2)`. With fewer than five observations per model, the router relies on the existing rules or tries a larger model when the smaller model has performed poorly. From five observations onward, the target is 80%. Simple tasks can start on 0.6B when it meets the target. Source questions keep a 4B minimum. Arithmetic and supported literal Python traces retain local verification even when estimates are low. Other weak categories go to Codex. The threshold helps choose a model. Actual accuracy can differ.

## Measurement protocol

The study began on 29 December 2026 at 21:02 UTC. The installed Codex CLI 0.179.0 ran ephemeral, read-only sessions. Both Qwen3 models ran locally through llama.cpp. The [40 questions](../data/codex-holdout.json) were held out from EcoAgent's routing history and [local calibration](../data/codex-calibration.json). This makes no claim about what the underlying models saw during pretraining.

1. Freeze the history and thresholds in SQLite before the first question. The scorer keeps the answer key outside the temporary Git checkout, which contains only `routing.py`, `energy.py` and `agent.py`.
2. Prepare one prompt and the same retrieved evidence for each policy. Run a fresh Codex-only baseline. The policies receive neither its answer nor the reference.
3. Evaluate both routing policies. When both need the identical model call for one question, share that observation once. A routed Codex call always starts independently from the baseline. No answers are shared across questions. The semantic answer cache is bypassed.
4. Compare the entire answer to its reference, preserving case, punctuation and interior spaces. Strip surrounding whitespace and optional single backticks. Exclude interrupted or incomplete comparisons. All 40 tasks completed.
5. Compute savings from summed input plus output tokens. Provider-cached input stays within input. The [per-task CSV](CODEX-ADAPTIVE.csv) contains the counts, decisions, retries and scores. Each provider total was checked against its completed CLI usage record.

| Counters | Codex alone | Fixed | Adaptive |
| --- | ---: | ---: | ---: |
| Codex input | 590,719 | 120,661 | 325,803 |
| Cached input included above | 455,168 | 91,136 | 253,696 |
| Codex output | 563 | 180 | 379 |
| Qwen input | 0 | 4,852 | 3,014 |
| Qwen output | 0 | 75 | 43 |

All eight fixed-policy provider calls were shared with adaptive routing. The benchmark itself consumed **917,464 Codex tokens across 62 distinct calls**. Savings compare the policies for serving one workload. The local calibration used 10,376 Qwen tokens separately. Counts exclude local warm-up and retrieval embeddings. Different tokenizers, provider caching and per-session overhead limit how directly these figures translate to cost. No cloud energy or carbon reduction was measured.

## Reproduce and inspect

From a configured EcoAgent installation with Git, Qwen and a signed-in Codex CLI, run the local calibration and then the benchmark. The latter starts 40–80 real provider calls. A new database has no previous fixed-policy history, so its estimates can differ.

```powershell
.\ecoagent.cmd codex-calibrate
.\ecoagent.cmd codex-route-bench --adaptive
```

Use `--adaptive --resume <batch>` on the benchmark command to continue an interrupted study with its original history. In **Codex CLI → Task routing**, choose a held-out study, expand **Results by task type** and review the frozen estimates and individual model paths. Use **All routed tasks** to inspect the current learning profile. Compare new tasks with a reference using **Compare routing** or **Compare adaptive** to supply more scored local attempts.

This small, manually authored test emphasizes short answers, code tracing and targeted source lookups. It does not evaluate long-form explanations, repository edits or production workloads. Future policy changes should be tested on new questions.
