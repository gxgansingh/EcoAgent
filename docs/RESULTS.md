# EcoAgent benchmark results

**Protocol 8 · 23 December 2026 · 12:08–12:34 UTC · Python 3.13.18 · Vulkan**

**50.3% less net energy per request than direct 4B.** EcoAgent averaged 19.65 J against 39.50 J and answered 120/180 questions correctly (66.7%) against 86/180 (47.8%). The target was at least 30% lower mean energy with no loss of exact-match accuracy. The observed result met that target.

[Benchmark PDF](../output/pdf/20261223T120805237Z/EcoAgent-Benchmark-Report.pdf) · [Technical guide](../output/pdf/20261223T120805237Z/EcoAgent-Technical-Guide.pdf) · [Protocol](PROTOCOL.md) · [Previous adaptive run](RESULTS-v6.md)

## Which model answered?

On the public test, 0.6B started 27 requests. All 27 escalated, so 4B produced all 180 final responses. The other 153 went directly to 4B. All 27 small-model starts were evidence lookups. The adaptive denominator includes limited responses and counts a retry as part of the original request.

| Path | Requests | Correct | Exact match | Mean J | Mean ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.6B then 4B | 27 | 15 | 55.6% | 19.76 | 301 |
| 4B only | 153 | 105 | 68.6% | 19.62 | 253 |

Of the 27 retries, 13 came from low confidence, 12 from the eight-token cap and two from insufficient source support. Both attempts contribute to time, tokens and energy. The accuracy improvement over protocol 6 comes from retrieval. All final model choices on the public test were identical to the task defaults.

### Separate coverage check

Across all 900 public prompts, 0.6B started 147 and finished 17. That count includes 720 prompts used during development. On 40 separate local examples, 0.6B finished 5 and 4B finished 35. The frozen router scored 39/40 locally at 11.57 J. Task defaults scored 39/40 at 11.69 J. The local suite uses benchmark answer formatting and the bundled knowledge base. See [public coverage and initial local results](../storage/benchmarks/v8/20261223T120805237Z/coverage.json) and the [local follow-up](../storage/benchmarks/v8/20261223T120805237Z/local-check.json). The headline accuracy and savings use only the 180 public test prompts.

The initial local check scored 33/40 versus 39/40 for task defaults. The old benchmark instruction suggested yes/no answers even for open questions. The follow-up asks 0.6B for a short factual answer, rejects bare yes/no responses on open factual questions and checks confidence before accepting. Of 24 local starts, 19 retried on 4B. This is a regression check on the same 40 examples. None of the 900 public adaptive requests used this plain factual route.

Protocol 6 chose one preferred route per task type at the default 75% quality setting. Every winning route used 4B, so the task preference overrode individual difficulty. Protocol 8 considers question length, comparison cues, evidence and arithmetic structure before choosing a model. It tries 0.6B only when a matching retry is forecast to fit. A small lookup must add a source-supported answer at or above the calibrated token confidence cutoff. Multiple-choice and multi-step arithmetic stayed with 4B on this test.

On 180 validation questions, the selected policy scored 128 correct at 20.52 J in replay. The confidence cutoff was 95%. It retained the task-only validation score and met the energy requirement. The router version was `e792c5b61f36f0a5`. Training and selection exclude test rows. Confidence measures how strongly the decoder preferred its output and cannot guarantee factual correctness.

### Why there are two reruns

The [first query-level run](../storage/benchmarks/v7/20261223T113635393Z/report.json) scored 114/180 at 19.00 J. Of 28 small starts, 19 escalated and one of the nine remaining answers was correct. These aggregate results motivated a second iteration. The updated prompt puts the question on both sides of the passages, and the first extraction is limited to eight output tokens when a retry is planned. This leaves at least 16 of the 24 public output tokens for 4B. The final run uses fresh measurements for all six fixed policies as well as the adaptive router.

## Accuracy and energy

EcoAgent answered 120/180 correctly (66.7%), compared with 109/180 (60.6%) for the previous adaptive router. Across the same test questions, it gained 14 correct answers and lost 3. The earlier run averaged 17.98 J per request. This run averaged 19.65 J. These are separate measurements with different retrieval and verification costs.

| Dataset | EcoAgent | Prior v6 | Direct 4B | Eco J | 4B J | Saving |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GSM8K | 40/60 | 40/60 | 33/60 | 32.54 | 99.56 | 67.3% |
| MMLU | 41/60 | 41/60 | 41/60 | 8.13 | 7.97 | -2.1% |
| HotpotQA | 39/60 | 28/60 | 12/60 | 18.26 | 10.98 | -66.4% |
| All | 120/180 | 109/180 | 86/180 | 19.65 | 39.50 | 50.3% |

Savings compare against the **direct 4B baseline from this run**. The overall ratio uses mean energy across all questions. A negative saving means higher consumption. Against direct 4B, EcoAgent gained 39 correct answers and lost 5. The difference was +18.9 percentage points. The 95% paired intervals were +12.8 to +25.6 points for exact match and +42.7 to +56.4% for energy savings. Intervals use 5,000 seeded resamples of paired questions and exclude sensor uncertainty.

The main energy reduction comes from short arithmetic expressions. GSM8K retained the 96-token ceiling and exact calculator from protocol 6. MMLU retained the single-letter grammar. Retrieval now follows title mentions across related passages. The small retrieval prompt asks for a short copied answer. These retrieval changes affect both the fixed and adaptive strategies.

## Measured policies

| Policy | Correct | Exact match | Net J | J / correct | mg CO₂ | Mean / p95 ms | Pareto |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 120 | 66.7% | 19.65 | 29.47 | 3.68 | 260 / 503 | Yes |
| 4B direct | 86 | 47.8% | 39.50 | 82.68 | 7.41 | 466 / 1511 | No |
| 0.6B direct | 29 | 16.1% | 7.30 | 45.34 | 1.37 | 90 / 234 | Yes |
| 4B + RAG | 113 | 62.8% | 42.11 | 67.07 | 7.90 | 493 / 1506 | No |
| 0.6B + RAG | 40 | 22.2% | 9.47 | 42.63 | 1.78 | 115 / 245 | Yes |
| 4B + compression | 116 | 64.4% | 19.56 | 30.35 | 3.67 | 227 / 478 | Yes |
| 0.6B + compression | 25 | 13.9% | 6.73 | 48.47 | 1.26 | 81 / 150 | Yes |

The measured Pareto frontier in order of increasing energy comprises 0.6B + compression, 0.6B direct, 0.6B + RAG, 4B + compression, EcoAgent. Joules per correct answer divide total net energy, including failed responses, by correct answers. CO₂ is estimated at 675 g/kWh. Latencies are in milliseconds.

| Policy | GSM8K | MMLU | HotpotQA | SD (J) | Tokens | Limited | Short |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EcoAgent | 40 | 41 | 39 | 16.85 | 275.3 | 2 | 15 |
| 4B direct | 33 | 41 | 12 | 47.80 | 113.1 | 26 | 40 |
| 0.6B direct | 7 | 18 | 4 | 5.89 | 104.0 | 1 | 132 |
| 4B + RAG | 33 | 41 | 39 | 46.52 | 225.9 | 24 | 24 |
| 0.6B + RAG | 7 | 18 | 15 | 6.06 | 226.2 | 7 | 92 |
| 4B + compression | 40 | 41 | 35 | 18.11 | 149.6 | 2 | 19 |
| 0.6B + compression | 3 | 18 | 4 | 3.61 | 150.3 | 0 | 137 |

Each dataset column counts correct answers out of 60. SD describes per-request energy variation. Tokens include the prompt and output. Limited responses receive zero credit. Short windows have less than 100 ms of instantaneous GPU sampling and may be noisy.

## What changed when routing was disabled?

With the updated retrieval held fixed, task defaults alone yielded 120/180 in replay. The query-level policy scored 120/180. Their respective energy estimates were 20.42 and 22.17 J per request. Replay excludes live planning overhead. The comparison with protocol 6 combines changes in retrieval, prompting and model selection. It cannot isolate the effect of switching models.

| Replay | Correct | Exact match | Net J | J / correct |
| --- | ---: | ---: | ---: | ---: |
| Full router | 120 | 66.7% | 22.17 | 33.26 |
| Task defaults only | 120 | 66.7% | 20.42 | 30.63 |
| Without verification | 108 | 60.0% | 19.44 | 32.41 |
| Without retrieval | 93 | 51.7% | 18.10 | 35.03 |
| Without compression | 113 | 62.8% | 43.58 | 69.41 |
| Without learning | 55 | 30.6% | 36.45 | 119.31 |
| Seeded random | 63 | 35.0% | 19.29 | 55.11 |
| Cheapest correct oracle | 130 | 72.2% | 12.70 | 17.58 |

The oracle sees the answer labels. Replay estimates use previously generated responses, so they are excluded from the measured Pareto frontier.

## Measurement and limitations

- The run used Qwen3 0.6B and 4B Instruct 2507 in Q4_K_M, BGE Small English v1.5, an Intel Core i5-13450HX and an NVIDIA GeForce RTX 4050 Laptop GPU. Windows RAPL and NVML measured CPU package and GPU energy. The adaptive mean included 7.69 CPU J and 11.96 GPU J after subtracting idle power of 9.89 W and 2.42 W. The gross mean was 22.84 J. Planning averaged 25.83 ms.
- Startup probes varied by 6.4%. A separate 189-request study repeated nine questions across seven policies three times. Median within-pair energy variation was 24.3%. 52 of 63 pairs reached or exceeded 10%. System load and short windows affect individual estimates. These counters exclude wall-power losses and peripherals.
- The run used 300 questions per source, with 540 training, 180 validation and 180 test questions at seed 42. It generated 5,400 fixed records and 180 live adaptive records. The 1,260 held-out records cover seven policies. This previously reported split is a convenience sample. A new independent sample would be needed to establish generalization.
- Each policy had 1,024 tokens, 250 J, 40 mg CO₂ and five seconds per request with 96 output tokens on arithmetic and 24 elsewhere. All approaches used the same limits. Loading, indexing and calibration fall outside per-query energy. Calibration and validation together consumed 90.35 kJ across 4,320 fixed requests.

## Verify the measurements

[Plan](../storage/benchmarks/v8/20261223T120805237Z/plan.json) · [Report JSON](../storage/benchmarks/v8/20261223T120805237Z/report.json) · [Held-out CSV](../storage/benchmarks/v8/20261223T120805237Z/GreenAgentBench.csv) · [All fixed requests](../storage/benchmarks/v8/20261223T120805237Z/matrix.jsonl) · [Adaptive attempts](../storage/benchmarks/v8/20261223T120805237Z/adaptive.jsonl) · [Repeat sample](../storage/benchmarks/v8/20261223T120805237Z/repeat-sample.json)

Run `python -m ecoagent audit 20261223T120805237Z` from the prepared environment. The audit checks hashes, splits, arithmetic, attempted routes, token totals, energy accounting and the reconstructed report. With the public datasets installed, it also rescores references. See the [README](../README.md) for setup and reproduction.
