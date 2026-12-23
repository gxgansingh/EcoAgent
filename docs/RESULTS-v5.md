# Python inference benchmark

**Protocol 5 · 22 December 2026, 22:31 to 22:50 UTC · Python 3.13.18 · Windows 11 · Vulkan**

EcoAgent answered 60 of 180 held-out questions correctly (33.3%). Direct 4B answered 48 (26.7%). EcoAgent used 15.73 net J per query, 0.9% more than direct 4B at 15.60 J. The exact-match difference was +6.7 percentage points. **EcoAgent missed the target of 30% lower energy with at most two percentage points of accuracy loss versus direct 4B.**

4B + RAG scored highest with 61 correct answers at 16.75 J per query. EcoAgent answered one fewer correctly and used 1.02 J less per query on average. The ten-probe energy coefficient of variation was 12.8%, above the 10% threshold. Treat energy comparisons as exploratory.

**Energy per correct answer fell by 19.3%**, from 58.50 J for direct 4B to 47.20 J for EcoAgent. This ratio divides all the measured energy by the number of correct answers. It improved because EcoAgent answered more questions correctly. The project target uses energy per query.

[Benchmark report](../output/pdf/20261222T223111089Z/EcoAgent-Benchmark-Report.pdf) · [Technical guide](../output/pdf/20261222T223111089Z/EcoAgent-Technical-Guide.pdf) · [Evaluation protocol](PROTOCOL.md) · [Archived protocol 4 results](RESULTS-v4.md)

## What was measured

Each of GSM8K, MMLU and HotpotQA contributed 300 questions. The seeded split used 540 for training, 180 for validation and 180 for held-out testing. The six fixed policies each answered all 900 questions. EcoAgent ran live on the 180 held-out questions after training and validation. The seven policies therefore share the same test denominator. These convenience samples do not represent official leaderboard results.

| Phase | Distinct questions | Measured requests | Net energy |
|---|---:|---:|---:|
| Training | 540 | 3,240 | 41.23 kJ |
| Validation | 180 | 1,080 | 12.84 kJ |
| Test, six fixed policies | 180 | 1,080 | 12.36 kJ |
| Test, adaptive policy on the same questions | 180 | 180 | 2.83 kJ |
| Main run | 900 | 5,580 | 69.27 kJ |

The main run took 19 minutes and 10 seconds from the first probe to the saved report. All 5,580 requests had both CPU and GPU readings. Across the measured request windows, gross energy was 90.92 kJ. Net energy was 19.24 Wh, corresponding to an estimated 12.99 g CO₂. These totals exclude setup, probes, fitting, index building, gaps and the separate repeat study.

## Held-out results

| Policy | Correct / 180 | Exact match | Mean net J ± SD | J / correct | CO₂ mg | Median / p95 ms | Mean tokens | Pareto |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 60 | 33.3% | 15.73 ± 9.97 | 47.20 | 2.95 | 192 / 496 | 140.7 | Yes |
| 0.6B direct | 27 | 15.0% | 6.18 ± 3.78 | 41.22 | 1.16 | 78 / 168 | 88.4 | Yes |
| 4B direct | 48 | 26.7% | 15.60 ± 10.70 | 58.50 | 2.92 | 185 / 462 | 87.2 | Yes |
| 0.6B + RAG | 33 | 18.3% | 6.75 ± 3.57 | 36.82 | 1.27 | 83 / 173 | 150.0 | Yes |
| 4B + RAG | 61 | 33.9% | 16.75 ± 11.59 | 49.43 | 3.14 | 197 / 504 | 148.1 | Yes |
| 0.6B + compact RAG | 30 | 16.7% | 6.56 ± 3.65 | 39.35 | 1.23 | 80 / 184 | 118.8 | Yes |
| 4B + compact RAG | 55 | 30.6% | 16.82 ± 11.72 | 55.05 | 3.15 | 188 / 477 | 117.5 | No |

Standard deviation describes variation across questions. Joules per correct answer includes the energy of failures. The measured Pareto frontier, ordered by mean net energy, comprises 0.6B direct, 0.6B + compact RAG, 0.6B + RAG, 4B direct, EcoAgent, 4B + RAG. Small differences in energy can change the ordering.

### Dataset results

Each cell shows correct answers out of 60 and mean net energy per query.

| Policy | GSM8K | MMLU | HotpotQA |
| --- | ---: | ---: | ---: |
| EcoAgent | 0 / 19.58 J | 41 / 8.33 J | 19 / 19.29 J |
| 0.6B direct | 0 / 8.66 J | 18 / 3.69 J | 9 / 6.20 J |
| 4B direct | 0 / 19.50 J | 41 / 6.59 J | 7 / 20.71 J |
| 0.6B + RAG | 0 / 8.01 J | 18 / 4.14 J | 15 / 8.10 J |
| 4B + RAG | 0 / 19.61 J | 41 / 7.14 J | 20 / 23.50 J |
| 0.6B + compact RAG | 0 / 8.28 J | 18 / 3.86 J | 12 / 7.54 J |
| 4B + compact RAG | 0 / 19.83 J | 41 / 7.06 J | 14 / 23.58 J |

On HotpotQA, EcoAgent answered 14 questions that direct 4B missed and missed 2 that direct 4B answered correctly. Both policies solved 41 MMLU questions. All seven policies scored zero on the 60 GSM8K questions. Numeric-only answers and a 24-token output cap restrict arithmetic reasoning. A response that reaches a limit scores zero even if part of it is correct. Of the 36 adaptive requests that hit the output limit, 14 were GSM8K and 22 were HotpotQA.

### Routing and verification

EcoAgent used direct 4B for all 60 MMLU questions and 49 GSM8K questions. It used direct 0.6B for the other 11 GSM8K questions. All 60 HotpotQA requests used 4B with retrieval, including 10 with compression. EcoAgent and fixed 4B with retrieval differed in correctness on one question, where the compact route missed the answer. No request was retried or rejected.

Mean planning time was 22.77 ms. The selected route agreed with the lowest-energy correct oracle on 14.4% of test prompts, including the cheapest attempt when all failed.

On validation, rules scored 19.4% at 10.86 J and the candidate scored 40.0% at 16.34 J per request. The validation gate accepted the candidate. The test used a 75% quality threshold. Selection used validation scores only. The benchmark left the interactive router unchanged.

### Measurement quality

| Policy | CPU J | GPU J | Gross J | Mean ms | Short | Below idle | Limited | Rejected | Retries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 5.65 | 10.08 | 21.09 | 233.5 | 21 | 0 | 36 | 0 | 0 |
| 0.6B direct | 2.12 | 4.06 | 8.16 | 86.1 | 130 | 0 | 16 | 0 | 0 |
| 4B direct | 4.79 | 10.81 | 20.92 | 232.0 | 20 | 0 | 42 | 0 | 0 |
| 0.6B + RAG | 2.59 | 4.16 | 8.90 | 93.8 | 114 | 0 | 13 | 0 | 0 |
| 4B + RAG | 5.88 | 10.88 | 22.30 | 242.2 | 22 | 0 | 36 | 0 | 0 |
| 0.6B + compact RAG | 2.39 | 4.17 | 8.63 | 90.2 | 123 | 0 | 13 | 0 | 0 |
| 4B + compact RAG | 5.72 | 11.10 | 22.32 | 239.9 | 24 | 0 | 38 | 0 | 0 |

The CPU and GPU columns are mean net joules per query. Gross joules include idle power. Columns from Short to Retries are counts. A short window is below 100 ms on this device. Below idle means at least one component fell below its estimated baseline and was clamped to zero.

The test used an Intel Core i5-13450HX with Windows RAPL package 0 and a GeForce RTX 4050 Laptop GPU with NVIDIA NVML. Median idle power was 17.28 W for the CPU and 5.65 W for the GPU. The CO₂ estimates assume a grid intensity of 675 g CO₂/kWh. They exclude the display, wall-socket losses and embodied emissions.

**Paired 95% bootstrap intervals against direct 4B** were +2.8 to +11.1 percentage points for accuracy and -10.2 to +7.8% for energy savings. Negative savings indicate higher consumption. The 5,000 paired draws resample questions. They exclude sensor error, system load and drift between the fixed and adaptive phases.

The ten-probe energy coefficient of variation was 12.8%, above the 10% threshold. Treat energy comparisons as exploratory. A separate [repeat study](../storage/benchmarks/v5/20261222T223111089Z/repeat-sample.json) recorded 189 additional calls. Its ten-probe variation was 5.2%. Across three passes on nine held-out questions and seven policies, the median within-pair energy variation was 22.7%. Of 63 question-policy pairs, 53 reached or exceeded 10%. These measurements stay outside the main scores.

## Replays and ablations

| Replay | Exact match | Mean J | J / correct |
| --- | ---: | ---: | ---: |
| Full policy | 33.3% | 15.90 | 47.71 |
| Without retrieval | 28.3% | 10.52 | 37.13 |
| Without compression | 33.9% | 15.86 | 46.81 |
| Without verification | 33.3% | 15.90 | 47.71 |
| Without learning | 16.7% | 10.11 | 60.64 |
| Rules only | 16.7% | 10.11 | 60.64 |
| Seeded random | 20.0% | 12.04 | 60.18 |
| Cheapest correct oracle | 40.0% | 5.77 | 14.42 |

These estimates reuse stored fixed answers and exclude adaptive planning overhead. The oracle has access to correctness labels. It gives a retrospective reference point and cannot be deployed as a router.

## Inspect and reproduce

The [plan](../storage/benchmarks/v5/20261222T223111089Z/plan.json) contains hardware, hashes, idle measurements and probe values. The [JSON report](../storage/benchmarks/v5/20261222T223111089Z/report.json) contains the fitted profiles, validation sweep, learning curve, per-dataset scores and confidence intervals. Download the [held-out CSV](../storage/benchmarks/v5/20261222T223111089Z/GreenAgentBench.csv), [fixed-policy log](../storage/benchmarks/v5/20261222T223111089Z/matrix.jsonl), [adaptive log](../storage/benchmarks/v5/20261222T223111089Z/adaptive.jsonl) or [training and validation log](../storage/benchmarks/v5/20261222T223111089Z/calibration.jsonl).

Run `python -m ecoagent audit 20261222T223111089Z` in the project environment to verify the saved experiment. The audit also rescores references when the public datasets are installed. The [README](../README.md) gives reproduction commands. The earlier versions remain available separately in the dashboard.
