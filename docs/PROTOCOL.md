# EcoAgent evaluation protocol 5

The experiment compares six fixed inference strategies with a live adaptive policy on the same questions. Its target is at least 30% lower mean net energy than the direct large model, with at most two percentage points of exact-match loss. A separate ten-run check flags energy variation at or above 10%. A target can be missed even when an adaptive policy answers more questions correctly.

## Route selection

| Dashboard route | Model | Evidence |
|---|---|---|
| Small LLM | Qwen3 0.6B | Prompt and any supplied passage |
| Large LLM | Qwen3 4B Instruct 2507 | Prompt and any supplied passage |
| Retrieval | 0.6B | Hybrid FAISS and BM25 search or a supplied passage |
| 4B + RAG | 4B | Same retrieval settings |
| Compression | 0.6B | Extractive sentence selection after retrieval |
| 4B + compact RAG | 4B | Same compression rules |

Both Q4_K_M models stay resident. Each call starts with a fresh sequence, greedy decoding and a 4,096-token context. The analyzer identifies choice questions, reasoning cues, document needs and input length. Python compares lexical BM25 scores with normalized inner products from a FAISS index of BGE Small English vectors. The encoder uses a separate CPU worker. Queries and documents share the same vector space. No generative model call is needed for analysis. Fixed retrieval calls fall back to the original question if nothing matches. A fixed compression trial can save zero tokens. On questions without documents these strategies can therefore produce equivalent answers.

The adaptive selector discards candidates above the input or output allowance, over forecast energy, time or CO₂ budgets, or missing required evidence. Compression requires a passage of at least 48 tokens, at least 12 tokens saved and positive mean net savings from paired successful training calls on that model. Search and compression costs in fixed calls are part of those measurements. Adaptive planning also pays for preparing candidates it does not use.

The router chooses the lowest predicted energy among candidates meeting the quality threshold. If all eligible options fall short, it chooses the highest quality forecast and explains the fallback. If no option fits, it rejects the request. The verifier checks uncertainty, empty or repeated text and answer format. A weak completed small-model answer can trigger one 4B retry using the matching strategy. The remaining time, token, energy and carbon allowances cover both attempts. Fixed policies never retry.

## Data and scoring

The public suite uses 300 accepted questions from each of [GSM8K](https://huggingface.co/datasets/openai/gsm8k), [MMLU](https://huggingface.co/datasets/cais/mmlu) and [HotpotQA](https://huggingface.co/datasets/hotpotqa/hotpot_qa). The source splits are GSM8K train, MMLU all validation and HotpotQA distractor train. The importer reads rows in source order, skips invalid and duplicate prompts and checks the resulting fingerprints against [the manifest](../config/datasets.json). These are convenience samples. The scores do not represent the official benchmark leaderboards. Public questions may have appeared in model training.

Each source is shuffled with seed 42 by default and divided into 180 training, 60 validation and 60 held-out items. Combined, the sets have 540, 180 and 180 distinct prompts. HotpotQA retrieval is restricted to the candidate paragraphs attached to each question, truncated at 1,400 characters per document. Supporting-fact annotations and answers stay outside the model input. GSM8K and MMLU have no retrieval corpus. The smaller local suite instead uses ten calibration, thirty development and forty test items with the bundled fictional records.

Every question runs under all six fixed policies. A full single pass produces 5,400 fixed records. Adaptive evaluation adds 180 live requests, with any retries included in the same record. Within the fixed stage, a seeded shuffle controls question order and route order for each item. Adaptive inference follows the fixed stage, so drift in system load can affect the comparison. Additional test passes repeat all seven strategies. The optional repeat sample separately interleaves all seven policies on nine held-out questions for three passes.

The benchmark applies a single-letter grammar to choice questions and a numeric grammar to short-answer arithmetic. The latter restricts reasoning space and can reduce accuracy on multi-step problems. The optional `--reasoning` mode allows working and asks for the final number on its own line. Use the same settings across all compared strategies. Interactive requests have no answer grammar.

Scoring normalizes Unicode, case, whitespace and terminal punctuation. A valid choice label can be followed by its matching option. Arithmetic permits a standalone numeric final line. Explanatory text, alternate spellings or different number formatting can lose credit. A limited, cancelled or rejected generation receives zero credit. Each dataset and strategy retains its own denominator.

## Training and validation

The Python learner fits a separate scikit-learn logistic regression for each strategy using task type, difficulty, length, evidence availability, prompt tokens, expected answer length and tokens removed. If the labels contain only one class, a smoothed constant probability replaces logistic regression. Limited generations count as failures. Ridge regressions estimate log-transformed time and energy using measured calls. The final estimate blends 90% fitted cost and 10% model-level cost. Untrained routes start with [rule-based priors](../ecoagent/routing.py). Only numeric coefficients are saved. Applying an approved version rechecks the measurements and the validation gate.

Validation replays fixed responses at a range of quality thresholds. The candidate maximizes exact match, breaking ties by lower energy and then proximity to the configured threshold. Approval requires comparable readings and either improved accuracy or equal accuracy with lower energy. The selected profile and threshold are hashed and frozen before live adaptive testing. Training, validation and test roles do not change when test answers arrive. Local ratings never enter benchmark training. The dashboard only activates an approved version on request.

The learning curve varies the number of training questions while keeping the validation set and configured threshold fixed. The threshold curve shown for the held-out set is descriptive. It never tunes the router. The replay comparison includes seeded random selection, the rules and the cheapest measured correct strategy for each question. When all answers fail, the oracle picks the cheapest measured attempt and receives zero credit. The ablations separately remove retrieval, compression, verification and learned routing. Replay rows reuse fixed generations, cannot recreate every partial retry and omit adaptive planning overhead. Only measured policies enter the Pareto frontier.

## Measurement and uncertainty

- CPU energy comes from the package 0 counter, via Windows RAPL or Linux powercap. NVIDIA energy uses NVML device 0. On systems with multiple GPUs check that this is the inference device.
- Idle sampling waits 4.5 seconds then records nine windows of roughly 600 ms. The median watts for each channel are saved. The CLI and lab sample before loading weights. A resumed run uses the recorded baseline.
- GPU power samples are integrated with the trapezoidal rule. For windows of at least one second the cumulative counter is preferred if available and consistent within 25% of the integral, or when the integral is unavailable. Short windows are flagged below 100 ms for instantaneous power and below one second for averaged power.
- Net energy is the sum of each channel's gross joules less its idle watts multiplied by elapsed seconds. Each channel has a floor of zero. The log flags values below idle. A missing channel leaves combined energy and CO₂ unavailable. A repeated sample records mean and sample standard deviation within each question and route.
- A single timer covers planning, model calls, verification and retries. Model loading, index building, the idle probe, prior calibration, browser transport and database writes are outside the query interval. Local model-server requests, query embedding, search and tokenization are included. The figures measure package and GPU activity on a shared device. They exclude losses at the wall socket, the display and embodied emissions.
- Estimated CO₂ in milligrams is `net joules × intensity / 3,600`. The adjustable default of 675 g CO₂/kWh uses the weighted Indian grid average in [CEA database version 22, Table S](https://cea.nic.in/api/cdm-report-version/view-pdf/en/82). At this factor 360 J corresponds to 67.5 mg CO₂. It is an assumed grid factor, independent of the live power measurement.
- The Pareto frontier excludes any policy with missing combined energy or rejected items. A point is dominated if another uses no more energy and has at least equal accuracy with a strict improvement in one dimension. Joules per correct answer divide total measured energy by the number correct.
- The report includes mean and sample standard deviation of energy, latency median and 95th percentile, tokens, route agreement with the oracle and planning time. Paired bootstrap intervals average passes by question before 5,000 seeded question-level draws. They capture variation in question composition and exclude meter calibration uncertainty.

[Python benchmark results](RESULTS.md) · [Protocol 4 archive](RESULTS-v4.md) · [Reproduction commands](../README.md)
