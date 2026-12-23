# Optimized Python benchmark

**Protocol 6 · 23 December 2026   /   09:53 to 10:19 UTC · Python 3.13.18 · Vulkan**

EcoAgent met the target. It used 17.98 net J per query, 52.8% less than the direct 4B model at 38.09 J. It answered 109 of 180 questions correctly (60.6%), compared with 86 (47.8%) for direct 4B. Across the same 180 questions, EcoAgent gained 29 correct answers and lost 6 against direct 4B. The difference was +12.8 percentage points.

The target requires at least 30% less net energy per query with no decrease in exact match. The paired 95% bootstrap interval was +46.5 to +57.9% for energy savings and +6.7 to +18.9 percentage points for the accuracy difference. These intervals reflect variation across questions and exclude meter error.

**On GSM8K, EcoAgent answered 40 of 60 correctly and direct 4B answered 33. Both had scored zero under the earlier 24-token numeric-only protocol.** EcoAgent averaged 17.1 generated tokens and 32.94 J per arithmetic question. Direct 4B averaged 70.9 tokens and 96.99 J. Both had the same 96-token ceiling.

[Benchmark PDF](../output/pdf/20261223T095347005Z/EcoAgent-Benchmark-Report.pdf) · [Technical guide](../output/pdf/20261223T095347005Z/EcoAgent-Technical-Guide.pdf) · [Protocol](PROTOCOL.md) · [Earlier Python run](RESULTS-v5.md)

## What changed

The comparison uses the current direct 4B run with worked arithmetic. The previous numeric-only run measured 15.60 J per query for direct 4B. The answer format and output limits changed, so savings across protocols are not comparable.

The direct and retrieval routes now request concise equations and a final number. Compression routes ask the model for one expression. A bounded four-operation parser evaluates it using exact fractions. Raw predictions are logged. Incomplete, invalid and truncated arithmetic outputs receive no credit. The scoring process never looks for a reference number inside the working.

The prompt comparison used 35 arithmetic questions from the training split. Compact 4B answered 23 correctly, concise direct 4B answered 21 and the longer worked prompt answered 16. The main run uses the stronger direct prompt. The training comparison is separate from all held-out results.

The router compares feasible task preferences on validation. It first prioritizes retaining direct-model accuracy and then looks for at least 30% energy savings with a 10-point planning margin when possible. On validation, rules scored 34.4% at 36.35 J per request. The candidate scored 66.7% at 17.55 J. The gate approved the candidate. The profile was frozen before live test inference. Held-out labels never enter the fitting or selection code.

## Primary comparison

| Dataset | EcoAgent | Direct 4B | Difference | EcoAgent J | Direct J | Savings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GSM8K | 40/60 | 33/60 | +7 | 32.94 | 96.99 | 66.0% |
| MMLU | 41/60 | 41/60 | +0 | 8.35 | 7.63 | -9.4% |
| HotpotQA | 28/60 | 12/60 | +16 | 12.65 | 9.66 | -31.0% |

A negative saving means higher energy use. The overall comparison uses the ratio of the two mean energies. The savings came from shorter arithmetic generation. Retrieval cost more energy on HotpotQA and produced 16 additional correct answers. Fixed 4B with compression also used the calculator. It scored 105/180 at 18.47 J per query. EcoAgent saved 2.6% against that policy, with a 95% interval of -2.6% to +7.6%. This smaller difference is inconclusive.

| Policy | Correct / 180 | Exact match | Net J ± SD | J / correct | CO₂ mg | Mean / p95 ms | Mean tokens | Pareto |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 109 | 60.6% | 17.98 ± 16.46 | 29.69 | 3.37 | 238 / 498 | 166.1 | Yes |
| 4B direct | 86 | 47.8% | 38.09 ± 46.79 | 79.73 | 7.14 | 472 / 1538 | 113.1 | No |
| 0.6B direct | 29 | 16.1% | 7.00 ± 5.92 | 43.45 | 1.31 | 91 / 231 | 104.0 | Yes |
| 4B + RAG | 102 | 56.7% | 39.24 ± 45.88 | 69.24 | 7.36 | 487 / 1533 | 178.0 | No |
| 0.6B + RAG | 29 | 16.1% | 7.91 ± 5.79 | 49.11 | 1.48 | 101 / 250 | 169.4 | No |
| 4B + compression | 105 | 58.3% | 18.47 ± 17.83 | 31.66 | 3.46 | 224 / 482 | 133.9 | No |
| 0.6B + compression | 25 | 13.9% | 6.44 ± 3.86 | 46.37 | 1.21 | 81 / 156 | 134.7 | Yes |

The measured Pareto frontier in order of increasing energy comprises 0.6B + compression, 0.6B direct, EcoAgent. The standard deviation describes per-question variation. Joules per correct answer divides total energy, including failures, by correct answers. Exact match and the project target use all 180 questions.

## Correct answers and generation limits

| Policy | GSM8K / 60 | MMLU / 60 | HotpotQA / 60 | Math tokens out | Math limited |
| --- | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 40 | 41 | 28 | 17.1 | 2 |
| 4B direct | 33 | 41 | 12 | 70.9 | 24 |
| 0.6B direct | 7 | 18 | 4 | 35.2 | 1 |
| 4B + RAG | 33 | 41 | 28 | 70.9 | 24 |
| 0.6B + RAG | 7 | 18 | 4 | 35.2 | 1 |
| 4B + compression | 40 | 41 | 24 | 17.1 | 2 |
| 0.6B + compression | 3 | 18 | 4 | 9.3 | 0 |

The last two columns give mean generated tokens and the number of limited arithmetic outputs. Each policy had 96 output tokens on GSM8K, 24 on other questions, 1,024 total tokens, 250 J, 40 mg CO₂ and 5 seconds per request. All policies used the same Q4_K_M model files, decoding settings and dataset fingerprints.

### Adaptive routing

EcoAgent used 4B on every test question. It chose a calculator expression for all 60 GSM8K questions, direct inference for all 60 MMLU questions and retrieval for all 60 HotpotQA questions. Mean planning time was 23.05 ms. Prediction, retrieval, tokenization, calculation and retry costs are included.

## Measurements and uncertainty

The study used 300 questions each from GSM8K, MMLU and HotpotQA. Seed 42 assigned 540 to training, 180 to validation and 180 to testing. These are convenience samples. The test questions were used in an earlier published run. All six fixed policies ran on all 900 questions. The adaptive policy ran live on the same 180 test items. The main run took 26 minutes and 1 second from the initial probe to the saved report.

| Stage | Questions | Requests | Net energy |
| --- | ---: | ---: | ---: |
| Training | 540 | 3,240 | 65.04 kJ |
| Validation | 180 | 1,080 | 21.11 kJ |
| Test, six fixed policies | 180 | 1,080 | 21.09 kJ |
| Test, adaptive policy | 180 | 180 | 3.24 kJ |
| Total, unique questions | 900 | 5,580 | 110.48 kJ |

Measured query windows used 129.39 kJ gross and 110.48 kJ net (30.69 Wh). Estimated emissions were 20.71 g CO₂ at 675 g CO₂/kWh. These values exclude setup, model loading, per-question index construction, idle gaps, fitting, probes and the separate repeat study. They cover the CPU package and GPU, excluding wall-socket losses and the display.

| Policy | CPU J | GPU J | Gross J | Median ms | Short | Limited | Rejected | Retries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 6.17 | 11.81 | 21.25 | 183 | 17 | 2 | 0 | 0 |
| 4B direct | 7.04 | 31.05 | 44.59 | 135 | 29 | 26 | 0 | 0 |
| 0.6B direct | 1.95 | 5.05 | 8.25 | 68 | 131 | 1 | 0 | 0 |
| 4B + RAG | 8.22 | 31.01 | 45.94 | 174 | 22 | 24 | 0 | 0 |
| 0.6B + RAG | 2.42 | 5.49 | 9.31 | 80 | 117 | 1 | 0 | 0 |
| 4B + compression | 5.81 | 12.66 | 21.55 | 159 | 21 | 2 | 0 | 0 |
| 0.6B + compression | 2.03 | 4.41 | 7.56 | 72 | 136 | 0 | 0 | 0 |

All 5,580 main requests had both meter readings. The CPU and GPU columns are net mean joules, after subtracting idle readings of 11.44 W and 2.32 W respectively. The last four columns count requests. Short windows are under 100 ms. Windows RAPL measured package 0 of an Intel Core i5-13450HX, and NVIDIA NVML measured the RTX 4050 Laptop GPU.

The initial ten-probe coefficient of variation was 3.2%. In the separate three-pass study, median variation was 26.4% across 63 question-policy pairs. 48 pairs reached or exceeded 10%. The [repeat study](../storage/benchmarks/v6/20261223T095347005Z/repeat-sample.json) made 189 additional calls on nine questions, with three passes across seven policies. Its probe variation was 3.6%. The repeat calls do not contribute to the main scores. Short readings, background load and running the adaptive phase last can affect the estimates. The bootstrap resamples paired questions 5,000 times and does not account for these effects.

## Replay estimates

| Replay | Exact match | Net J | J / correct |
| --- | ---: | ---: | ---: |
| Full policy | 60.6% | 18.51 | 30.57 |
| Without retrieval | 51.7% | 17.20 | 33.30 |
| Without compression | 56.7% | 39.40 | 69.53 |
| Without verification | 60.6% | 18.51 | 30.57 |
| Without learning | 30.6% | 35.54 | 116.32 |
| Rules | 30.6% | 35.54 | 116.32 |
| Seeded random | 29.4% | 17.40 | 59.10 |
| Cheapest correct oracle | 66.7% | 12.04 | 18.06 |

Replays reuse fixed generations and omit live planning overhead. The oracle has access to labels. Only measured policies enter the frontier.

## Audit and reproduction

[Run plan](../storage/benchmarks/v6/20261223T095347005Z/plan.json) · [Report JSON](../storage/benchmarks/v6/20261223T095347005Z/report.json) · [Held-out CSV](../storage/benchmarks/v6/20261223T095347005Z/GreenAgentBench.csv) · [Fixed calls](../storage/benchmarks/v6/20261223T095347005Z/matrix.jsonl) · [Adaptive calls](../storage/benchmarks/v6/20261223T095347005Z/adaptive.jsonl)

Use `python -m ecoagent audit 20261223T095347005Z` to rebuild the report and verify stored arithmetic, splits, hashes, reference scores and resource totals. Install the public datasets first for reference rescoring. The [README](../README.md) includes the full launch and measurement commands.
