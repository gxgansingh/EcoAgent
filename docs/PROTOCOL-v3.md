# Measurement and evaluation protocol

## Research question

On a single consumer laptop, how does selecting a route for each prompt change exact-match accuracy and operational energy per submitted query relative to four fixed policies? A second experiment removes calibration while keeping the evaluation order and resource limits the same.

## Pipeline

```mermaid
flowchart LR
    Q[Question and optional passage] --> A[Task analysis]
    A --> R[Candidate prompts]
    K[Local documents] -->|BM25| R
    R --> B[Tokenization and budget checks]
    B -->|No feasible candidate| X[Reject and log]
    B -->|Direct or contextual| S[Qwen3 0.6B]
    B -->|Larger model| L[Qwen3 4B]
    S --> M[Stop checks and metering]
    L --> M
    M --> O[Answer and query log]
    O -->|Lab feedback or calibration only| P[Task and cost statistics]
    P --> B
```

Both quantized Q4_K_M models are loaded together, warmed up and retained in memory. Generation uses a 4,096-token context, greedy decoding, seed 42 and a fresh sequence history for each call. Qwen3 0.6B receives an empty thinking prefix for non-thinking mode. The benchmark asks for concise output. Interactive answers can be longer.

### Strategies

| Policy | Input transformation | Model |
|---|---|---|
| Small | Keep the full prompt and any supplied passage | 0.6B |
| Large | Keep the full prompt and any supplied passage | 4B |
| Retrieval | Search local passages using Okapi BM25 with k1 1.2 and b 0.75. Include up to two passages covering at least half the unique query terms after stop-word removal. A supplied passage takes precedence | 0.6B |
| Compression | Split the supplied passage into sentences, deduplicate, rank by BM25, retain the best 35% rounded up with at least two sentences where available, then restore original order | 0.6B |
| EcoAgent | Evaluate all four candidates. Exclude retrieval without a match and compression without token savings | Selected per query |

The question is preserved. Compression only applies to separate context. For the fixed retrieval or compression baselines, when the transformation has no effect the 0.6B model still answers. No reference answer is inserted by the evaluation harness. Retrieval questions intentionally have evidence in the local collection. This makes access to evidence part of the treatment being compared.

### Selection and feedback

A rule-based analyzer checks choice markers, supplied context, overlap with local documents, mathematical symbols and reasoning verbs. The planner uses actual model tokenizers for input size. For each candidate it computes

```text
remaining = min(output limit, total token limit − input, context size − input)
time estimate in ms = 12 + input × prefill coefficient + expected output × decode coefficient
energy estimate in J = time estimate in ms × assumed W / 1000
carbon estimate in mg = energy estimate in J × grid factor in g/kWh / 3600
quality estimate = (4 × task prior + correct outcomes) / (4 + labeled outcomes)
```

The initial small and large prefill coefficients are 0.14 and 0.55 ms per token. Decode coefficients are 5 and 22 ms per token, with assumed starting powers of 66 and 85 W. These are tunable heuristics. Expected output is capped by the remaining allowance and starts at 2 tokens for choices, 8 for other benchmark responses and 64 or 128 for ordinary or complex lab responses. Measured-to-predicted time and energy ratios are clipped to [0.2, 8] and averaged with four unit-weight prior observations per model. Missing energy never updates the energy estimate.

A route needs at least one output token and must fit the three predicted physical budgets. Among eligible routes meeting the quality target, the lowest predicted energy wins. If none reaches the target, the best estimated quality among feasible routes wins. If no route is feasible, no generation starts. Quality is a soft target based on the priors in `src/policy.js`. It cannot guarantee answer correctness.

The generated token count is bounded. The other limits use admission estimates plus elapsed time and hardware checks at token boundaries, throttled to approximately 8 ms. Prefill, one token, OS scheduling and delayed sensors can cause overshoot. The final log includes measured violations. A request stopped at the output cap is marked limited even when the displayed text looks complete. Missing channels permit only lower-bound checks during generation and prevent verification of combined consumption.

Lab history updates costs on completed requests and updates quality only when the user supplies feedback. Replacing or removing feedback rebuilds the statistics. The evaluation never reads lab history. Calibration queries are run through each fixed policy, grouped using the same adaptive task analyzer after the timed call, then the profile is frozen for all test passes. Calibration energy is logged separately and excluded from per-test averages.

## Hardware accounting

The timed region covers analysis, retrieval where applicable, tokenization, route choice, history reset, generation, stop checks and response detokenization. Model loading, Vulkan initialization, warm-up, corpus file loading, scoring, database writes, export and network round trips are outside the region. Lab streaming has additional output overhead. Only one request runs at once in the server.

| Channel | Method | Important limitation |
|---|---|---|
| CPU | Windows PDH Energy Meter RAPL_Package0_PKG counter delta in picowatt-hours multiplied by 3.6 × 10⁻⁹ J per pWh. On Linux use the readable package-0 powercap counter in microjoules with range wrap handling | Package-wide, including other processes and integrated components. Do not add core counters again |
| GPU | NVIDIA NVML instantaneous power, field 186, device zero. Trapezoidal integration of sampled watts over monotonic time, targeting 12 ms intervals plus checks. Fall back to the averaged power API when necessary | Sensor refresh can be slower than polling. Intervals under 100 ms, or under one second for averaged power, are flagged |
| Combined | CPU J + GPU J when both readings are usable | Excludes external DRAM where separately metered, screen, storage, charging and power supply losses. Includes idle and background work |
| Carbon | Combined J × grid factor / 3600, in mg CO₂e | The 500 g CO₂e/kWh default is a scenario. No grid service is queried. Embodied emissions are outside scope |

Hardware references include [Microsoft's Energy Meter Interface](https://learn.microsoft.com/en-us/windows-hardware/drivers/powermeter/energy-meter-interface), [NVIDIA's field identifiers](https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlFieldValueEnums.html) and [NVML device queries](https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceQueries.html). The Windows CPU path and instantaneous GPU path were exercised on this laptop. The Linux and fallback paths require separate hardware validation. A sample count counts polls, not independent sensor refreshes.

## Benchmark design

The built-in data are original, small English examples. The 30-item development split exposed scoring issues in an early pilot. The final 40-item set contains eight general questions, eight fictional knowledge lookups, eight supplied passages, eight arithmetic or reasoning tasks and eight multiple-choice tasks. The 24 general, retrieval and passage items share the QA category. Ten different calibration items are available. Development data never enter the final score.

Every test question is submitted to all five policies. A seeded shuffle randomizes item order and policy order within each item per pass. The test shuffle restarts at the configured seed after calibration. Protocol 3 fixes the calibration task grouping and uses the same benchmark answer instructions across routes for each question. Earlier pilot logs are excluded from the dashboard and the portable archive.

Exact match normalizes Unicode, case, whitespace and final punctuation. Multiple choice permits a letter alone or the letter followed by its matching option. Reasoning accepts a standalone numeric final line. The reference aliases are in the dataset. Other explanations can fail even when factually correct. Limited, cancelled or rejected answers receive zero credit.

Accuracy is correct attempts divided by all attempts. Cost is mean combined joules per attempt. An eligible policy is Pareto-efficient if no other eligible policy has equal or higher accuracy and equal or lower cost with at least one strict improvement. Policies with rejected requests or missing combined readings are excluded. The plotted frontier compares five discrete policies at a single budget setting.

The 95% paired bootstrap intervals use 5,000 seeded draws. For each distinct question, first average its repeated observations for each policy. Resample questions with replacement using the same draws for EcoAgent and each comparator. Report the 2.5th and 97.5th percentiles of the difference in accuracy and the relative reduction in mean energy. These intervals reflect question composition. They do not correct sensor bias, calibration uncertainty or the convenience sampling of tasks.

For a stronger study, freeze a larger externally sourced test set, pre-register scoring rules, compare multiple seeds and power modes, and check aggregate energy against an external meter. Log background processes and idle power separately. Avoid inferring population-level performance from this pilot.
