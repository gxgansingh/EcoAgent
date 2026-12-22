# EcoAgent experiment report

**18 December 2026 · Protocol 3 · Local laptop pilot**

On 40 test questions, calibrated EcoAgent scored **77.5% exact match** at **32.98 J per query**. The fixed 4B model scored **50.0%** at **47.38 J**. EcoAgent used **30.4% less measured CPU-plus-GPU energy** per scored query. Fixed retrieval reached **60%** at **4.35 J**. The choice between retrieval and adaptive routing depends on how much accuracy the application needs.

These are results for the included English questions, weights, prompts, scorer and laptop. They cannot establish that a router saves the same amount on other workloads. The 30.4% figure excludes calibration. Spreading the full 393.36 J calibration cost over just the 120 adaptive attempts increases their cost to 36.25 J each and reduces savings against the fixed 4B model to **23.5%**. Both comparisons exclude cold start.

![Measured Pareto comparison](benchmarks.png)

## Experiment design

Both runs used the same 40 questions, three shuffled passes, five policies and seed 42. Each experiment produced 600 test records. Each policy answered 120 prompts drawn from 40 distinct items. The calibrated run included 40 additional training calls over ten different questions. Only those calibration results trained its profile. Both experiments ran on the same Intel Core i5-13450HX and NVIDIA GeForce RTX 4050 Laptop GPU, using Vulkan and the two Q4_K_M Qwen3 models.

The total token limit was 1,024 including the prompt, with an output cap of 128. Predicted consumption had to fit 250 J, 40 mg CO₂e and 5,000 ms. The soft quality target was 75%. The carbon values assume 500 g CO₂e/kWh. This factor is illustrative and does not represent a verified local grid reading.

## Main comparison with calibration

| Policy | Correct | Exact match | CPU J | GPU J | Combined J | CO₂e mg | Latency ms | Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| EcoAgent | 93/120 | 77.5% | 8.28 | 24.70 | 32.98 | 4.58 | 321.1 | 73.3 |
| Retrieval + 0.6B | 72/120 | 60.0% | 1.28 | 3.07 | 4.35 | 0.60 | 41.1 | 69.9 |
| Fixed 4B | 60/120 | 50.0% | 12.00 | 35.38 | 47.38 | 6.58 | 466.1 | 80.9 |
| Compression + 0.6B | 51/120 | 42.5% | 1.41 | 3.34 | 4.74 | 0.66 | 45.0 | 60.4 |
| Fixed 0.6B | 48/120 | 40.0% | 1.34 | 3.38 | 4.73 | 0.66 | 44.6 | 66.6 |

Energy, latency, carbon and token columns are arithmetic means per submitted question. Totals use unrounded values. The nondominated policies are **retrieval** and **EcoAgent**. Relative to retrieval, EcoAgent gained 17.5 percentage points for approximately 7.6 times the energy per query. Compression reduced the adaptive input by 31.4 tokens on average on the 24 attempts where it ran. The fixed compression policy saw no separate passage on 96 of its 120 attempts.

Against the fixed 4B baseline, a paired bootstrap over 40 distinct questions gave 95% intervals of **15 to 42.5 percentage points** for the exact-match improvement and **11.4% to 55.5%** for energy savings. This calculation captures variation in the mix of sampled questions. It cannot account for systematic sensor lag or dataset selection.

## What calibration changed

| Adaptive policy | Direct 0.6B | Direct 4B | Retrieval | Compression | Exact match | J/query |
|---|---:|---:|---:|---:|---:|---:|
| Prior estimates only | 48 | 24 | 24 | 24 | 65.0% | 30.38 |
| After calibration | 0 | 72 | 24 | 24 | 77.5% | 32.98 |

Calibration raised quality by 12.5 percentage points and raised mean test energy by 2.60 J. It shifted direct queries to the 4B model. The smaller model still handled retrieval and compression. The two experiments ran sequentially, so clock speed, temperature and background workload can contribute to energy differences.

## Error analysis

| Task | EcoAgent | Fixed 4B | Retrieval |
|---|---:|---:|---:|
| QA including local facts and supplied documents | 66/72 | 33/72 | 51/72 |
| Multiple choice | 24/24 | 24/24 | 21/24 |
| Reasoning | 3/24 | 3/24 | 0/24 |

The QA advantage includes privileged access to evidence for eight fictional knowledge questions. A direct model cannot reliably know those facts. Model size alone does not explain the difference. The scorer also penalizes responses that contain extra prose. For example, test-17 produced the correct multiplication expression ending in 448, while the scorer accepted a bare numeric result. In test-34 the compressed route gave Agra instead of Jaipur.

An exploratory check in `node scripts/sensitivity.js` compared the last number in each completed reasoning response with the answer. The matching count was 18/24 for EcoAgent and the 4B model and 12/24 for each of the three small-model baselines. This permissive check can accept accidental matches. The primary results above retain the original exact-match labels.

Both EcoAgent and the 4B baseline hit the 128-token output cap six times, on test-23 and test-24 across three passes. They received zero credit on those attempts. All 600 calibrated test rows had usable readings from both channels. No scored request exceeded its total token, latency, energy or carbon allowance in that experiment. Short windows affected **84/120** adaptive attempts and **111/120** retrieval attempts. Their sampled GPU energy is especially sensitive to sensor refresh timing. The CPU and GPU meters also include unrelated activity.

## Evidence and replication

- [Calibrated report](../storage/benchmarks/v3/20261217T211337312Z/report.json) · [CSV](../storage/benchmarks/v3/20261217T211337312Z/GreenAgentBench.csv) · [Full query log](../storage/benchmarks/v3/20261217T211337312Z/GreenAgentBench.jsonl) · [Calibration log](../storage/benchmarks/v3/20261217T211337312Z/calibration.jsonl)
- [Uncalibrated report](../storage/benchmarks/v3/20261217T211148659Z/report.json) · [CSV](../storage/benchmarks/v3/20261217T211148659Z/GreenAgentBench.csv) · [Full query log](../storage/benchmarks/v3/20261217T211148659Z/GreenAgentBench.jsonl)
- [Method and limitations](PROTOCOL.md) · [Setup and reproduction](../README.md)

To confirm that the summaries follow from the logs, run `npm.cmd run audit:results`. To generate a new pair of experiments on the running server, run `npm.cmd run compare`. Preserve the original experiment IDs when comparing new results.
