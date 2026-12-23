# EcoAgent evaluation protocol 6

The public evaluation compares six fixed strategies with a live adaptive policy on identical held-out questions. To pass, EcoAgent must use **at least 30% less mean net energy per query with no loss of exact-match accuracy** relative to the concurrent direct 4B run. The decision uses unrounded point estimates. Paired intervals and a separate ten-probe check describe uncertainty. The local smoke suite and archived experiments retain their original two-point tolerance.

Protocol 5 used a 24-token numeric-only answer for GSM8K. Protocol 6 tests worked solutions and compact arithmetic on the same seeded split. That changes the cost and accuracy of the direct baseline. Savings compare policies within the new run. The earlier results are historical context. This split has been reported before and is not a fresh independent test sample.

## Route selection

| Dashboard route | Model | Evidence |
|---|---|---|
| Small LLM | Qwen3 0.6B | Prompt and any supplied passage |
| Large LLM | Qwen3 4B Instruct 2507 | Prompt and any supplied passage |
| Retrieval | 0.6B | Hybrid FAISS and BM25 search or a supplied passage |
| 4B + RAG | 4B | Same retrieval settings |
| Compression | 0.6B | Extractive sentence selection or a calculator expression for arithmetic |
| 4B + compression | 4B | Same compression rules |

Both Q4_K_M models stay resident. Each call starts with a fresh sequence, greedy decoding and a 4,096-token context. The analyzer identifies choice questions, reasoning cues, document needs and input length. Python compares lexical BM25 scores with normalized inner products from a FAISS index of BGE Small English vectors. The encoder uses a separate CPU worker. Queries and documents share the same vector space. No generative model call is needed for analysis. Fixed retrieval calls fall back to the original question if nothing matches. A fixed compression trial can save zero tokens. On questions without documents these strategies can therefore produce equivalent answers.

The adaptive selector discards candidates above the input or output allowance, over forecast energy, time or CO₂ budgets, or missing required evidence. Text compression requires a passage of at least 48 tokens, at least 12 tokens saved and positive mean net savings from paired completed training calls on that model. Arithmetic compression requires positive paired net savings against the same model's direct route. The measured interval includes planning, retrieval, decoding, arithmetic evaluation, verification and retries.

At the validated threshold the router takes its preferred task route if it passes all resource checks. With a different threshold or a blocked preference, it chooses the cheapest forecast route meeting the quality target, falling back to the highest forecast quality within budget. It rejects requests with no feasible option. The verifier checks uncertainty, empty or repeated text and answer format. A weak completed small-model answer can trigger one 4B retry using the matching strategy. The remaining time, token, energy and carbon allowances cover both attempts. Fixed policies never retry.

## Data and scoring

The public suite uses 300 accepted questions from each of [GSM8K](https://huggingface.co/datasets/openai/gsm8k), [MMLU](https://huggingface.co/datasets/cais/mmlu) and [HotpotQA](https://huggingface.co/datasets/hotpotqa/hotpot_qa). The source splits are GSM8K train, MMLU all validation and HotpotQA distractor train. The importer reads rows in source order, skips invalid and duplicate prompts and checks the resulting fingerprints against [the manifest](../config/datasets.json). These are convenience samples. The scores do not represent the official benchmark leaderboards. Public questions may have appeared in model training.

Each source is shuffled with seed 42 by default and divided into 180 training, 60 validation and 60 held-out items. Combined, the sets have 540, 180 and 180 distinct prompts. HotpotQA retrieval is restricted to the candidate paragraphs attached to each question, truncated at 1,400 characters per document. Supporting-fact annotations and answers stay outside the model input. GSM8K and MMLU have no retrieval corpus. The smaller local suite instead uses ten calibration, thirty development and forty test items with the bundled fictional records.

Every question runs under all six fixed policies. A full single pass produces 5,400 fixed records. Adaptive evaluation adds 180 live requests, with any retries included in the same record. Within the fixed stage, a seeded shuffle controls question order and route order for each item. Adaptive inference follows the fixed stage, so drift in system load can affect the comparison. Additional test passes repeat all seven strategies. The optional repeat sample separately interleaves all seven policies on nine held-out questions for three passes.

Each public policy receives the same per-task output ceiling. The default is 96 tokens for arithmetic and the smaller of 24 or the configured maximum for other questions. MMLU keeps its single-letter grammar. HotpotQA asks for a short answer and includes headings with retrieved text. There is no access to supporting-fact annotations.

For GSM8K the direct and retrieval routes request concise equations followed by a numeric final line. The compression routes produce one calculator expression using numbers, parentheses and four arithmetic operators. A bounded Python parser uses exact fractions and rejects malformed text, division by zero and answers that cannot be represented exactly within 16 decimal places. It executes no generated code. The raw generation remains in the attempt log. A number is accepted only after a completed generation. No route searches intermediate steps for a matching number.

Scoring normalizes Unicode, case, whitespace and terminal punctuation. A valid choice label can be followed by its matching option. Public arithmetic canonicalizes a standalone final number, including a boxed number or explicit answer label, before comparing it with the reference. A limited, cancelled or rejected generation receives zero credit. Each dataset and strategy retains its own denominator.

## Training and validation

The Python learner fits a separate scikit-learn logistic regression for each strategy using task type, difficulty, length, evidence availability, prompt tokens, expected answer length and tokens removed. If the labels contain only one class, a smoothed constant probability replaces logistic regression. Limited generations count as failures. Ridge regressions estimate log-transformed time and energy using measured calls. The final estimate blends 90% fitted cost and 10% model-level cost. Untrained routes start with [rule-based priors](../ecoagent/routing.py). Only numeric coefficients are saved. Applying an approved version rechecks the measurements and the validation gate.

Public validation replays feasible routes separately for arithmetic, multiple choice, evidence-backed questions and other questions. It compares combinations of these preferences against direct 4B on validation. It first prioritizes no accuracy loss, then the 30% savings target, then a 10-point margin for live planning. Within the best available tier it maximizes correct answers and breaks ties by energy. This is a selection rule. Only live held-out measurements determine the outcome.

Approval also requires comparable validation readings and either higher accuracy than rules or equal accuracy with less energy. The profile and quality threshold are frozen and hashed before live adaptive testing. Local ratings never enter benchmark training. Use **Use this router** in the dashboard to activate an approved version. With a trained profile the lab recognizes arithmetic requests from numeric cues. A manually selected compression route can also use the calculator on a numeric request.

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

[Python benchmark results](RESULTS.md) · [Protocol 5 archive](RESULTS-v5.md) · [Protocol 4 archive](RESULTS-v4.md) · [Reproduction commands](../README.md)
