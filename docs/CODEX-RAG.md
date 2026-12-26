# Codex code retrieval and measured token use

Three read-only tasks used **522,969 tokens in Standard** and **45,788 with Code RAG**. The difference was **477,181 tokens (91.2%)**. The six calls together consumed 568,757 reported tokens. All were launched through EcoAgent on 26 December 2026 with the installed Codex CLI 0.179.0.

| Task | Excerpts | Standard | Code RAG | Fewer tokens | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| Net energy and carbon | 2 | 157,182 | 15,268 | 141,914 | 90.3% |
| Two-attempt budget checks | 2 | 194,216 | 15,079 | 179,137 | 92.2% |
| Retry limits | 4 | 171,571 | 15,441 | 156,130 | 91.0% |

| Reported or derived count | Standard | Code RAG | Difference |
| --- | ---: | ---: | ---: |
| Input | 520,877 | 44,916 | 475,961 |
| Cached input | 488,385 | 34,176 | 454,209 |
| Uncached input | 32,492 | 10,740 | 21,752 |
| Output | 2,092 | 872 | 1,220 |
| Total input + output | 522,969 | 45,788 | 477,181 |

Most of the difference came from cached input. Uncached input fell **66.9%**. These are provider-reported usage counts, with uncached input derived by subtraction. Token savings alone cannot establish a reduction in billing or energy use.

## What the tests covered

Each task named existing Python functions. The same task ran once in each mode, with Standard first. Standard sent the original text unchanged. Code RAG supplied the selected source excerpts, allowed further inspection and used the same CLI settings. Each call started a fresh session. Provider caching, tool choices and generated output can vary across runs. Broader debugging or editing tasks may see smaller savings or use more tokens.

The six answers were reviewed against the source. Both versions of each answer covered the main checks below. This was a manual spot check on three tasks, with no independent accuracy benchmark.

| Source | Main checks |
| --- | --- |
| [Energy](../ecoagent/energy.py) | Subtract idle power times elapsed seconds per channel, clamp negatives to zero, preserve unavailable readings, convert joules using intensity divided by 3,600. |
| [Routing](../ecoagent/routing.py) | Require both attempts. Check combined output, inputs plus outputs, joules, carbon and latency. Equality is allowed. |
| [Agent](../ecoagent/agent.py) | Reserve space for the retry before generation. Check measured consumption plus the candidate forecast before permitting a second attempt. |

To repeat the measurements, run the following commands in the EcoAgent checkout. Each command can use two Codex requests.

```powershell
.\ecoagent.cmd codex --compare "In ecoagent/energy.py, how do corrected and carbon compute net channel energy and carbon? Include missing inputs, negative values and the formulas. Answer in at most 75 words."
.\ecoagent.cmd codex --compare "How does affordable_pair in ecoagent/routing.py decide whether both attempts fit the budget? List the conditions and which quantities are combined. Use at most 60 words."
.\ecoagent.cmd codex --compare "How do probe_limit and retry_allowed in ecoagent/agent.py protect the second attempt's budget? Explain their different checks in at most 90 words."
```

## Reading the dashboard

- **Token usage** includes all measured runs, including both sides of each comparison and earlier standalone tasks. **Token savings** compares only completed pairs. Use the selector for individual results.
- The numerator is the sum of Standard totals minus the sum of RAG totals. Divide by the sum of Standard totals for the percentage. A zero denominator has no percentage. Negative savings appear as additional tokens. Cached tokens are already in input, and reasoning is already in output.
- Each pair uses a unique ID. Missing or partial turn counts, cancellation, errors or detected changes to indexed files exclude the pair from savings. The first run must finish with complete counters before the second starts. Individual tracked counts remain in history. If retrieval finds nothing, neither mode that needs excerpts calls Codex.
- **Export CSV** includes the run ID, mode, pair ID, excerpt count, context characters and pairing status. Filter to `paired=1` and `comparison_size=2`, group by `pair_id` and subtract the RAG row's `total_tokens` from the Standard row's total. Standalone Phase 1 rows have empty pairing fields. [Three-run comparisons](CODEX-OPTIMIZATION.md) have their own panel.
- Review both answers in the current session. The usage database excludes the text of prompts, excerpts and answers. A reload clears the displayed response. Use `.\ecoagent.cmd codex-usage` to read the same counters and paired comparisons as JSON.

## How retrieval works

1. **Scope.** The dashboard searches the EcoAgent checkout. In a terminal, use `--cd` to choose a trusted Git working directory or subfolder. Git supplies tracked paths and non-ignored new files. EcoAgent reads current file contents, including uncommitted changes.
2. **Incremental indexing.** Content digests identify files that need parsing again. Deleted entries are removed. Python syntax trees supply function, class and method boundaries. Other supported languages use declaration patterns and line windows. A local SQLite cache under `storage/code-index` holds digests, symbols, line ranges and term counts. These can reveal source vocabulary. Keep the cache private. Override the folder with `ECO_CODE_INDEX`.
3. **Ranking.** File and identifier matches complement BM25. Named definitions get priority alongside up to two short called helpers. For broader searches, an available local BGE encoder and FAISS rerank up to 18 candidates. Terminal search can start the CPU encoder without loading Qwen. Lexical search remains available when the encoder is absent. Preview identifies the method used.
4. **Context.** Up to five distinct excerpts with relative file names and line ranges fit within 5,600 characters of evidence. The cap applies before JSON escaping and prompt instructions. Characters are not a token estimate. The CLI's completed-turn events provide the measurements.
5. **Limits and privacy.** Search accepts up to 3,000 eligible files, 24 MiB and 25,000 chunks, with 384 KiB per file. It excludes hidden paths, links outside the selected directory, generated and dependency folders, binary data, common secret filenames and likely credentials. Detection is heuristic. Review the local preview and keep sensitive material outside the workspace. Running a task refreshes the index. Codex can read additional files under its own sandbox and send content to the configured provider. Index exclusions only govern automatic retrieval.

