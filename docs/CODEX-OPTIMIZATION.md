# Codex prompt compression and semantic caching

On 26 December 2026, nine fresh read-only calls through the installed Codex CLI 0.179.0 used **277,495 tokens**. Across these comparisons, Optimized used **2,668 fewer tokens than Code RAG (5.3%)** and **132,753 fewer than Standard (73.7%)**. Most of the difference from Standard came from supplying relevant code for the first task. Two additional local lookups returned answers without invoking Codex.

## What was measured

These are three comparisons of **two distinct tasks**, including a repeat after correcting how pasted code is handled. Each row used the same task in Standard, Code RAG and Optimized, in that order. All three started independent ephemeral processes with the same CLI settings and an unchanged indexed workspace within that comparison. The dashboard retains the initial result.

| Task | Standard | Code RAG | Optimized | Fewer than RAG | Difference from Standard |
| --- | ---: | ---: | ---: | ---: | ---: |
| Budget checks in `affordable_pair` | 148,374 | 15,109 | 15,083 | 26 | 133,291 fewer |
| Pasted `choose` function, initial trial | 15,859 | 17,464 | 16,487 | 977 | 628 more |
| Pasted `choose` function, after correction | 15,878 | 17,453 | 15,788 | 1,665 | 90 fewer |
| **Total** | **180,111** | **50,026** | **47,358** | **2,668** | **132,753 fewer** |

| Token counts | Standard | Code RAG | Optimized |
| --- | ---: | ---: | ---: |
| Input | 178,640 | 49,088 | 46,463 |
| Cached input, included above | 157,563 | 34,176 | 34,176 |
| Uncached input | 21,077 | 14,912 | 12,287 |
| Output | 1,471 | 938 | 895 |

- The optimized requests contained 11,064 characters versus 21,188 with RAG. A 47.8% reduction in request characters translated to 2,625 fewer reported input tokens. Codex adds its own context and may use tools. There were also 43 fewer output tokens.
- In the initial pasted-code trial, duplicate excerpts were removed but two additional helpers remained. The corrected policy honors an explicit instruction to use only supplied code. On the repeat, Standard and Optimized each received 15,483 input tokens. Their 90-token difference came entirely from output length.
- The spot check against [routing.py](../ecoagent/routing.py) covered the five combined limits, equality at the budget boundary, energy and quality ordering, fallback, and selection of a compatible large-model retry. The answers covered these core points. Selecting a retry candidate alone does not deduct a budget.
- These tasks are a small diagnostic sample. Generated output, tool use and provider caching vary. The totals do not establish accuracy, cost or energy savings across other workloads.

## Answer reuse

The first optimized answer used 15,083 tokens. Its exact repeat and a paraphrase beginning with “Describe how” both returned that answer locally. The paraphrase had a BGE cosine similarity of 0.991. Each lookup added **zero Codex requests and zero new provider tokens**. The original run is a reference. A hypothetical fresh repeat has unknown usage. Neither hit enters the three-run sums.

- **Compression** removes polite framing and adjacent identical instructions from eligible questions. It preserves structured and literal text, avoids duplicating pasted excerpts and shortens the retrieval instructions. Preview shows the resulting task and request size locally.
- **Admission** requires an informational, read-only question with retrieved evidence. Write requests, tool-dependent responses, incomplete runs, likely sensitive text, time-dependent queries and explicitly fresh requests bypass reuse. These checks are heuristic. Use `--fresh` when a fresh answer is essential.
- **Matching** binds entries to the working directory, indexed source digest, selected evidence, CLI executable and configuration metadata. Exact repeats use a prompt fingerprint. A semantic match requires a compatible ordered question after limited wording normalization and a cosine score of at least 0.90. Different numbers, negation, identifiers or output instructions block reuse. If the encoder is unavailable, only exact reuse is possible.
- **Storage** uses `storage/codex.sqlite.answers` next to the metrics database, with at most 128 entries. Entries expire after 24 hours and are pruned on cache access. On Windows, the answer and embedding are protected with the current account's Data Protection API. Other platforms use a user-only local file without payload encryption. The metrics database and CSV exclude prompt and answer text. Keep the cache private and use **Clear saved answers** or `.\ecoagent.cmd codex-cache-clear` to clear all answer entries while preserving usage history.

## Reproduce and audit

Use the following commands in a trusted EcoAgent checkout. Each comparison starts three provider calls. Optimized repeats may call the provider if no eligible entry matches.

```powershell
$task = "Could you please explain how affordable_pair in ecoagent/routing.py checks whether both attempts fit the budget? Include the five limits and state whether equality is allowed. Keep the answer under 65 words. Thank you."
.\ecoagent.cmd codex --preview "$task"
.\ecoagent.cmd codex --compare-optimized "$task"
.\ecoagent.cmd codex --optimize "$task"
.\ecoagent.cmd codex --optimize "Describe how affordable_pair in ecoagent/routing.py checks whether both attempts fit the budget? Include the five limits and state whether equality is allowed. Keep the answer under 65 words."

$source = Get-Content -Raw -Encoding utf8 ecoagent/routing.py
$start = $source.IndexOf("def choose(")
$code = $source.Substring($start, $source.IndexOf("def plan(") - $start).Trim()
$question = "Review this excerpt of choose in ecoagent/routing.py. Based only on this code, how does the function rank eligible candidates, select a fallback and reserve a retry for the small model? Reply in at most 90 words."
"$question`n`n$code" | .\ecoagent.cmd codex --compare-optimized -
```

The pasted-code command reproduces the corrected policy. For the dashboard totals, filter the run CSV to `comparison_size=3` and `paired=1`. Group by `pair_id`. Sum `total_tokens` for each mode, then divide the difference by the corresponding baseline sum. Failed, partial, cancelled and changed-workspace comparisons are omitted. The usage panel includes all actual measured calls. Local hits appear separately in `codex-usage` under `optimization.cache`.
