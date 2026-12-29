# Qwen and Codex routing

On 27 December 2026, the revised router used **88,548 fewer Codex tokens (66.6%)** across nine coding questions. Both Codex alone and the revised router matched all nine references. Six tasks finished locally. Qwen consumed 1,272 input and 18 output tokens, including retries.

## Results

| Study | Codex only | Routed Codex | Reduction | Codex accuracy | Routed accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial | 132,988 | 29,793 | 77.6% | 9/9 | 8/9 |
| With Python trace verification | 133,012 | 44,464 | 66.6% | 9/9 | 9/9 |

The initial 4B answer was `solar` for the first item of a sorted list whose correct first item was `hydro`. Token confidence was high despite the error. The revised router checks a limited set of Python sequence operations against literal values and escalates disagreements. On the repeat, Codex answered that task correctly. The additional provider call reduced savings.

The same nine tasks were used to diagnose the error and retest the change. This is a regression check on short answers. It cannot establish performance on unseen tasks, longer explanations or repository edits.

### Revised study by task

| Task | Model path | Baseline Codex | Routed Codex | Local input + output |
| --- | --- | ---: | ---: | ---: |
| HTTP constant | 0.6B | 14,649 | 0 | 88 |
| Python built-in | 0.6B | 14,660 | 0 | 97 |
| Package filename | 0.6B → 4B | 14,684 | 0 | 174 |
| Energy flag | 4B | 14,957 | 0 | 400 |
| Output budget | 4B | 14,886 | 0 | 323 |
| Sequence trace | 4B | 14,681 | 0 | 107 |
| String trace | 4B → Codex | 14,680 | 14,682 | 101 |
| Cross-file check | Codex | 15,120 | 15,097 | 0 |
| Closure debugging | Codex | 14,695 | 14,685 | 0 |
| **Total** | **2 small, 4 large, 3 Codex** | **133,012** | **44,464** | **1,290** |

The baseline and routed path used 177,476 Codex tokens together. Running both studies consumed 340,257 Codex tokens in 23 real calls. The savings figure compares the two policies. It does not subtract tokens from account usage.

| Final study counters | Codex only | Routed Codex |
| --- | ---: | ---: |
| Input | 132,863 | 44,423 |
| Provider-cached input, included above | 102,528 | 34,176 |
| Uncached input | 30,335 | 10,247 |
| Output | 149 | 41 |
| Total | 133,012 | 44,464 |

Provider usage comes from completed turns in the installed Codex CLI 0.179.0. The local backend counts Qwen prompt token IDs and generated tokens from llama.cpp. Counts exclude model warm-up and the BGE retrieval encoder. The tokenizers differ, so the dashboard reports their usage separately. Token differences alone do not establish cost, carbon or energy savings.

## How the router decides

- **Qwen3 0.6B** handles short, self-contained questions and single arithmetic operations.
- **Qwen3 4B Instruct** handles more substantial explanations, code traces, focused source questions and small-model retries.
- **Codex CLI** handles tools, edits, debugging, cross-file tasks, missing evidence, larger contexts and unresolved local attempts. Automatic mode can also use Codex when a local model is unavailable. Local-only mode never starts Codex.
- **Checks** cover empty or uncertain output, truncation, repetition, short answer formats, grounding of requested identifiers, simple arithmetic and selected Python traces. The trace check reads syntax trees without executing the submitted program. It supports literal sequences, assignments, indexing and selected built-ins. Unsupported expressions receive no static result. Token confidence is a heuristic. The retry thresholds are 0.60 for 0.6B and 0.40 for 4B.
- **Limits** allow one attempt per model. Local models have a 4,096-token context and output caps of 128 and 384 tokens respectively. The lab's resource budgets remain separate from this Codex routing mode.

## Reproducing the comparison

Run the following from a configured EcoAgent installation with Git, both local Qwen models and a signed-in Codex CLI. It starts nine fresh provider baselines and up to nine additional provider calls. The dashboard can stay closed.

```powershell
.\ecoagent.cmd codex-route-bench
```

The [task set](../data/codex-routing.json) contains nine questions and references. A temporary Git checkout contains only the three source files used for retrieval. The answer key stays outside that checkout. Both paths receive the same prepared task and excerpts, with each model's own system instructions. Codex uses independent, ephemeral, read-only calls. The local answer cache is bypassed. The router never receives the baseline answer as evidence.

The scorer compares the whole response after trimming surrounding whitespace and optional single backticks. Matching preserves case and interior whitespace. The reference is never added to the inference prompt. Unscored tasks are excluded from accuracy. Missing provider counters, cancellations and detected changes to indexed sources exclude the comparison. Recorded provider calls still appear in usage history.

Open **Codex CLI → Task routing** to switch between studies and all tasks. Expand a model path to inspect its initial decision and retry reasons. The [recorded metrics](CODEX-ROUTING.csv) preserve both studies without prompts, answers or local paths. A fresh installation starts with empty live history.

For a custom comparison, use **Route → Compare routing** and supply an optional reference. Export **Routing CSV** or run `.\ecoagent.cmd codex-routes`. Group completed comparisons by `batch` for a study. Divide the difference between summed baseline and routed provider tokens by the baseline sum. The usage database links each side to its provider call. A locally completed task has no routed provider ID.
