# Archived inference benchmark

**Protocol 4 · 22 December 2026 · Local Windows laptop**

These records predate the Python migration. The current dashboard reads and audits them. New protocol 5 measurements belong to separate experiments.

EcoAgent answered **61 of 180** held-out questions correctly at **22.19 net J per query**. Direct 4B answered 48 correctly at 19.33 J. That is a 7.2 percentage point accuracy gain and a 14.8% increase in energy. The target of at least 30% lower energy with at most two percentage points of accuracy loss was missed.

**Fixed 4B retrieval matched the adaptive accuracy and used 19.38 J per query.** The adaptive policy chose 4B for every prompt, using retrieval on 60. It never used the 0.6B model, compression or a retry in this test. Every additional correct answer relative to direct 4B came from HotpotQA. For this workload, fixed 4B retrieval was the lowest-energy option at the highest observed accuracy. The initial repeatability check exceeded its limit, so the energy differences are exploratory.

[Original measurements and logs](../storage/benchmarks/v4/20261222T171559097Z/) · [Current evaluation method](PROTOCOL.md)

## Measured policies

All seven policies saw the same 180 questions, 60 per dataset. Net energy excludes idle power. The energy standard deviation describes differences across questions.

| Policy | Correct | Exact match | Net J ± SD | J / correct | CO₂ mg | Median / p95 ms | Mean tokens | Pareto |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|
| EcoAgent | 61 | 33.9% | 22.19 ± 17.13 | 65.48 | 4.16 | 188 / 622 | 146.2 | No |
| 0.6B direct | 27 | 15.0% | 6.23 ± 5.18 | 41.52 | 1.17 | 63 / 171 | 88.3 | No |
| 4B direct | 48 | 26.7% | 19.33 ± 14.72 | 72.48 | 3.62 | 194 / 592 | 87.1 | No |
| 0.6B with RAG | 32 | 17.8% | 6.22 ± 4.30 | 35.00 | 1.17 | 64 / 191 | 148.0 | Yes |
| 4B with RAG | 61 | 33.9% | 19.38 ± 15.93 | 57.18 | 3.63 | 197 / 609 | 146.2 | Yes |
| 0.6B with compact RAG | 31 | 17.2% | 6.01 ± 4.72 | 34.92 | 1.13 | 58 / 183 | 118.7 | Yes |
| 4B with compact RAG | 56 | 31.1% | 19.17 ± 15.24 | 61.60 | 3.59 | 188 / 636 | 117.4 | Yes |

## Dataset breakdown

Each cell gives the number correct out of 60 followed by mean net joules. The 24-token short-answer protocol forced a numeric response on arithmetic. No policy solved a held-out GSM8K problem under this restriction. This limits what the experiment says about reasoning. The optional longer reasoning mode is outside this result.

| Dataset | EcoAgent | 0.6B | 4B | 0.6B RAG | 4B RAG | 0.6B compact | 4B compact |
|---|---:|---:|---:|---:|---:|---:|---:|
| GSM8K | 0 / 27.52 | 0 / 9.12 | 0 / 23.94 | 0 / 8.75 | 0 / 23.58 | 0 / 8.82 | 0 / 22.88 |
| MMLU | 41 / 7.66 | 18 / 3.19 | 41 / 6.65 | 18 / 3.31 | 41 / 6.34 | 18 / 3.01 | 41 / 6.67 |
| HotpotQA | 20 / 31.39 | 9 / 6.38 | 7 / 27.39 | 14 / 6.61 | 20 / 28.21 | 13 / 6.21 | 15 / 27.95 |

## Fitting and replay

The 540 training and 180 validation items produced 4,320 measurements at a total net cost of 49.80 kJ. These costs are separate from the held-out comparison. On validation, the candidate improved exact match from 19.4% to 39.4% at the selected 75% threshold. Mean energy in that replay rose from 9.36 to 16.93 J. The quality-first validation rule accepted the candidate. It does not guarantee savings.

The replays below reuse held-out fixed calls. They omit live planning overhead and may differ from a live execution. The dashboard plots the threshold sweep and learning curve and the JSON report retains every point.

| Replay | Exact match | Net J / query |
|---|---:|---:|
| Full routing policy | 33.9% | 19.60 |
| Without retrieval | 27.8% | 12.32 |
| Without compression | 33.9% | 19.60 |
| Without verification | 33.9% | 19.60 |
| Without learning | 17.2% | 10.81 |
| Rules | 17.2% | 10.81 |
| Seeded random | 20.6% | 14.06 |
| Cheapest correct oracle | 40.0% | 5.40 |

## Reliability

Mean adaptive planning time was 1.34 ms. Mean gross energy was 25.53 J. Of 180 adaptive requests, 44 had short measurement windows, 36 reached a limit and none were rejected. The paired 95% bootstrap interval for the accuracy difference versus direct 4B was +3.3 to +11.7 percentage points. Energy use was 5.7% to 24.9% higher over the corresponding interval. These intervals exclude hardware measurement error.

Idle readings were 10.14 W for the CPU package and 2.48 W for the GPU. The initial ten-run coefficient of variation was **14.7%**, above the 10% limit. The main adaptive phase resumed from the fixed-policy checkpoint after reloading both models and used the original idle readings. Device load, clock changes, short samples and grouping adaptive calls after fixed calls can all affect energy. No external wall meter was available. The reported CO₂ values use a configurable 675 g CO₂/kWh grid assumption.

A separate repeat study recorded **189 additional calls** across nine questions, seven policies and three passes. The second ten-run probe had 6.2% variation. Across the 63 repeated question-policy combinations, median variation was 21.0%, and 50 exceeded 10%. The 6.2% probe therefore does not establish stability on short queries. [Inspect the three-pass sample](../storage/benchmarks/v4/20261222T171559097Z/repeat-sample.json).

## Reproduce and audit

Use the [setup instructions](../README.md), then run `python -m ecoagent datasets` and `python -m ecoagent audit`. The audit checks hashes, split membership, repeated trials, token and energy totals, reference scores, the archived router fingerprint and the rebuilt summary. Without downloaded data it can still verify the saved measurements and rebuild the table.

The [saved run plan](../storage/benchmarks/v4/20261222T171559097Z/plan.json) records device and software versions, hashes, idle readings and the complete probe series. [The report](../storage/benchmarks/v4/20261222T171559097Z/report.json) includes paired intervals, thresholds, router profiles, per-task results and all comparison metrics. The original protocol 3 results use gross energy and a different workload. Keep them separate from this evaluation.
