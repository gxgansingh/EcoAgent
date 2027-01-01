# EcoAgent

EcoAgent runs local Qwen models under token, energy, carbon and latency budgets. The Python backend serves the inference lab, benchmarks, run history and an optional Codex CLI dashboard on [127.0.0.1:4321](http://127.0.0.1:4321). The lab and benchmarks work offline after setup. Codex uses the provider and sign-in configured in your installed CLI.

## Codex CLI and code retrieval

Open [Codex CLI](http://127.0.0.1:4321/#codex) after starting the dashboard, or run a tracked task from PowerShell in the EcoAgent folder. Terminal tracking works with the dashboard closed. You can use the two interfaces independently.

```powershell
.\ecoagent.cmd codex "Explain how the router chooses a model"
.\ecoagent.cmd codex --preview "Explain affordable_pair in routing.py"
.\ecoagent.cmd codex --rag "Explain affordable_pair in routing.py"
.\ecoagent.cmd codex --optimize "Explain how affordable_pair checks both attempts in routing.py"
.\ecoagent.cmd codex --fresh "Explain how affordable_pair checks both attempts in routing.py"
.\ecoagent.cmd codex --route "Explain affordable_pair in routing.py"
.\ecoagent.cmd codex --verified "In ecoagent/energy.py, which result key in corrected stores the original unadjusted CPU joules? Reply with only the key."
.\ecoagent.cmd codex --local-only "What is 14 times 3?"
.\ecoagent.cmd codex --compare-route --expected "404" "Which HTTP status code means Not Found? Reply with only the integer."
.\ecoagent.cmd codex --compare "Explain affordable_pair in routing.py"
.\ecoagent.cmd codex --compare-optimized "Explain affordable_pair in routing.py"
.\ecoagent.cmd codex --cd "D:\Projects\EcoAgent" --json "Summarize the current Git diff"
.\ecoagent.cmd codex-usage
.\ecoagent.cmd codex-usage --csv | Set-Content -Encoding utf8 .\codex-usage.csv
.\ecoagent.cmd codex-routes | Set-Content -Encoding utf8 .\routing-usage.csv
```

| Dashboard action | CLI option | What happens |
| --- | --- | --- |
| Standard | Default | Codex receives the original task and explores the workspace as usual. |
| Preview context | `--preview` | Local search shows the selected files, symbols, line ranges and text. It makes no Codex request. |
| Code RAG | `--rag` | One Codex run receives the task with a compact set of matching excerpts. Codex can inspect more code if needed. |
| Optimized | `--optimize` | Compress the request and check for a reusable local answer. A miss starts one Codex call. |
| Optimized with reuse unchecked | `--fresh` | Compress the request without reading or saving answers. |
| Route → Automatic | `--route` | Choose a local Qwen model or Codex. Weak local answers can escalate to Codex. |
| Route → Adaptive | `--adaptive` | Choose the starting model using recent verified outcomes for this type of task. |
| Route → Compare adaptive | `--compare-adaptive` | Compare a fresh Codex call with adaptive routing. Add a reference to score the answers locally and update future routing. |
| Route → Verified | `--verified` | Check supported Python lookups and expressions locally. Cross-check short factual answers on both Qwen models. Codex handles unresolved requests. |
| Route → Compare verified | `--compare-verified` | Compare an independent Codex baseline with verified routing. Uses one or two provider calls. |
| Route → Coding | `--coding --checks FILE` | Test a Python expression or SQLite query locally. Gaps in coverage or failed Qwen answers can trigger one Codex call. |
| Route → Compare coding | `--compare-coding --checks FILE` | Compare checked routing with an independent read-only Codex call. Uses one or two provider calls. |
| Route → Phase 8 | `--repair --checks FILE` | Check the original drafts and ask Qwen 4B for up to two local revisions before a read-only Codex handoff. |
| Route → Compare Phase 8 | `--compare-repair --checks FILE` | Measure the repaired path against a fresh Codex control using the same prompt and tests. |
| Route → Phase 9 | `--refine --checks FILE` | Check exact allowlists and bounded Python sequences. Give Qwen one additional targeted revision on an unresolved Python or SQLite task. |
| Route → Compare Phase 9 | `--compare-refine --checks FILE` | Measure Phase 9 against an independent Codex call. Checks stay local. |
| Route → Local only | `--local-only` | Use Qwen only. Stops if verification fails or the task requires tools. |
| Route → Compare routing | `--compare-route` | A fresh Codex baseline and an independent routed attempt use one or two provider calls. Add a reference for local exact-match scoring. |
| Compare | `--compare` | Two fresh read-only runs use the same task and working directory. Both count toward account usage. |
| Compare with Include Optimized checked | `--compare-optimized` | Three fresh read-only calls measure Standard, Code RAG and Optimized. Eligible optimized answers can seed the local cache. |

Start with **Preview context** to inspect the excerpts and shortened task locally. Use **Optimized** for repeat questions about the codebase. Standard stays the default. The dashboard keeps [two-run retrieval results](docs/CODEX-RAG.md) separate from [three-run compression and cache results](docs/CODEX-OPTIMIZATION.md). Each panel shows the most recent 100 complete comparisons individually and weighted totals across all complete comparisons. A fresh installation starts with empty usage history.

Eligible optimized answers expire after 24 hours. The local cache is separate from usage history. Clear it with **Clear saved answers** or `.\ecoagent.cmd codex-cache-clear`. This clears saved answers across workspaces sharing the usage database. A cache hit uses zero new Codex tokens. It does not create a provider run.

- **Installation** — The Windows launcher uses the project's virtual environment and the installed `codex.exe` on PATH. Check `codex --version` and `codex login status` in the same terminal. If needed, run `codex login` and restart EcoAgent. The equivalent Python entry point is `python -m ecoagent codex`. No separate API key is stored in EcoAgent. Code search needs Git on PATH and a trusted Git working tree. For a ZIP extraction, use a trusted checkout or initialize the extracted folder as a repository with `git init` after reviewing its contents.
- **Permissions** — Dashboard tasks use the EcoAgent project and Codex's read-only sandbox. Terminal tasks use your current directory unless you supply `--cd`. To allow edits for a specific terminal task, use `.\ecoagent.cmd codex --write "Add a regression test for the router"`. This requests Codex's workspace-write mode. Keep credentials and private files outside the task context. The provider may receive your prompt, source code and tool results.
- **Input and output** — Use a quoted prompt or pipe text to `.\ecoagent.cmd codex -`. The limit is 24,000 characters. By default the answer goes to standard output and the counters go to standard error. Use `--json` for structured output. Preview returns `context` and `compression`. A local hit returns `cache` in place of `run`. Three-run results contain `baseline`, `rag`, the optimized result and two savings calculations. These objects can contain code and responses. Use **Stop Codex** or Ctrl+C to cancel. Each Codex invocation has a ten-minute timeout.
- **Accounting** — Each invocation starts a fresh [non-interactive Codex session](https://learn.chatgpt.com/docs/non-interactive-mode) using `codex exec --json --ephemeral`. EcoAgent adds the input and output counters from each completed turn. Cached input is part of input. Reasoning output is part of output. Missing counters stay blank. Partial results include only reported turns. A failed or cancelled task can consume resources before Codex reports usage.
- **History** — The tab refreshes every five seconds while visible and shows the most recent 100 runs. Totals and CSV exports include all tracked runs. Metrics live in `storage/codex.sqlite`. Set `ECO_CODEX_DB` to the same absolute file path for both processes to use a different location. EcoAgent excludes prompts, answers, raw events and working paths from this database.

Only calls launched through EcoAgent are tracked. Existing Codex sessions and direct `codex` commands stay separate. Token counts do not measure charges or cloud energy. The lab's local routing, cache, resource limits and training data remain separate.

## Automatic task routing

Open **Codex CLI → Route**. Use **Automatic** for short questions on Qwen 0.6B, focused code analysis on Qwen 4B and tool-dependent work on Codex. Failed checks or an unavailable local model can trigger a provider call. Select **Local only** to prevent that. Dashboard requests remain read-only. Terminal `--route --write` goes directly to Codex with workspace-write access.

The latest nine-task study used **44,464 routed Codex tokens** versus **133,012 for Codex alone**. Each matched 9/9 references. Qwen consumed 1,290 local tokens. The first study scored 8/9 before a verification change. The [report](docs/CODEX-ROUTING.md) covers both runs, the small sample and how to reproduce them.

Use **Routing CSV** for task-level counts and decisions. The ordinary Codex export includes provider calls only. Routing uses prompt compression and source retrieval when relevant. It bypasses saved answers so comparisons measure model selection. The optional `--expected` value is scored locally after both answers arrive. Avoid sensitive references in shell history.

## Adaptive task routing

On 40 held-out questions, the adaptive router matched **38/40 references** while using **44.8% fewer Codex tokens** than Codex alone. Codex matched 40/40, while fixed routing matched 23/40 and used 79.6% fewer Codex tokens. Both adaptive misses were local code lookups.

Use **Codex CLI → Route → Adaptive**. For a new installation, calibrate both Qwen models locally with 30 short tasks. Calibration uses no Codex tokens. New scored comparisons then update the local performance history. Select **Automatic** to keep using the original rules or **Local only** to block provider calls.

```powershell
.\ecoagent.cmd codex-calibrate
.\ecoagent.cmd codex --adaptive "What is the default port for SMTP?"
.\ecoagent.cmd codex --compare-adaptive --expected "25" "What is the default SMTP port? Reply with only the integer."
```

**Task routing** shows the live profile or the frozen history used by a selected study. Expand a model path to see why a task escalated. Each adaptive study compares Codex alone, fixed routing and adaptive routing. The [held-out report](docs/CODEX-ADAPTIVE.md) and [per-task measurements](docs/CODEX-ADAPTIVE.csv) include the recorded results. To run the 40-task test again, use `.\ecoagent.cmd codex-route-bench --adaptive`. This consumes **40–80 real Codex calls**. Resume an interrupted study with the printed batch ID and `--adaptive --resume <batch>`.

## Verified task routing

On 72 new tasks, Codex alone, Phase 5 and Phase 6 each scored **72/72**. Phase 6 used **490,049 Codex tokens**, down 54.1% from Codex alone and 26.8% from Phase 5 on the same questions. Static checks handled 38 tasks. Qwen finished one and Codex answered 33. These measurements cover short, exact-answer tasks.

Open **Codex CLI → Route → Verified**. The two source lookup regressions now return `grossCpuJ` and `moderate` directly from the current code. Exact source checks also apply to live Automatic, Adaptive and Local only requests. Local only continues to block all provider calls. Standard remains the default Codex mode.

```powershell
.\ecoagent.cmd codex --verified "In ecoagent/routing.py, which difficulty string does analyze assign to a choice when hard is false? Reply with only the word."
.\ecoagent.cmd codex --compare-verified --expected "moderate" "In ecoagent/routing.py, which difficulty string does analyze assign to a choice when hard is false? Reply with only the word."
```

The [72-task report](docs/CODEX-VERIFIED.md) compares Codex alone with the original Phase 5 policy and Phase 6 on the same questions. In **Task routing**, expand **Results by task type** and **Study decisions**. **Study CSV** contains all three policies. A fresh installation can display the [published counters](docs/CODEX-VERIFIED.csv) independently of its own usage and learning history. Choose **All routed tasks** for live totals and the original routing export.

Run `.\ecoagent.cmd codex-route-bench --verified` to repeat the study with your current profile. It uses **72–144 real Codex calls**. Use `--verified --resume <batch>` to continue an interrupted run. Export the counters with `.\ecoagent.cmd codex-routes --study <batch>`. The older nine-task and 40-task benchmarks retain their original policies for comparison.

## Phase 9 · Checked Python sequences and SQL analytics

Phase 9 passed **139/144 unseen tasks (96.5%)**, matching direct Codex. It retained all 137 Phase 8 passes and added two. Qwen handled **114 tasks** locally, up from 82. The four earlier failures passed their separate local replay with zero Codex calls.

| Same 144 tasks | Passed | Codex calls | Codex tokens | Qwen tokens |
| --- | ---: | ---: | ---: | ---: |
| Codex alone | 139 | 144 | 1,967,604 | 0 |
| Phase 8 | 137 | 62 | 847,445 | 59,422 |
| Phase 9 | 139 | 30 | 410,451 | 66,775 |

Phase 9 saved **436,994 Codex tokens (51.6%)** compared with Phase 8 and **1,557,153 (79.1%)** compared with direct Codex. Qwen token use increased by 12.4%. The two top-scoring policies missed different tasks. The full comparison used 206 real Codex calls and 2,815,049 provider tokens, including cached input.

Open **Codex CLI → Task routing → Phase 9** to explore the [results](docs/CODEX-REFINE.csv), the [four earlier regressions](docs/CODEX-REFINE-REGRESSIONS.csv) and the five new misses. The [study report](docs/CODEX-REFINE.md) covers task-level differences, cached inputs, timing and limitations.

To try a request, choose **Codex CLI → Route → Phase 9** and select **Python example** or **SQLite example**. The terminal accepts the same JSON checks as the earlier coding modes. Phase 9 verifies exact categories, bounded comprehensions with paired or indexed inputs, and extrema on empty sequences. It can prompt Qwen 4B once more with guidance about sequence operations or SQL windows. If the checks still fail, it hands off the original request to Codex in read-only mode.

```powershell
$checks = Join-Path $env:TEMP "ecoagent-peak.json"
'{"language":"python","cases":[[{"samples":[-8,3]},8],[{"samples":[]},0],[{"samples":[0]},0],[{"samples":[4,-6,10]},10]]}' | Set-Content -Encoding utf8 $checks
.\ecoagent.cmd codex --refine --checks $checks "Return the largest absolute sensor value or 0 for an empty list."
```

- Use `--compare-refine` to measure a second, independent Codex answer.
- Replay the four earlier failures locally with `.\.venv\Scripts\python.exe -m tests.refine_regressions`.
- Start a fresh paired run with `.\ecoagent.cmd codex-route-bench --refine`. A full run uses **144–288 real Codex calls**. Resume with `--refine --resume <batch>` and export with `.\ecoagent.cmd codex-routes --study <batch>`.

## Phase 8 · Local coding repair

On **120 new coding tasks**, Phase 8 passed **116/120 (96.7%)** and used **109,432 Codex tokens**. It saved **259,242 (70.3%)** versus Phase 7 and **1,685,238 (93.9%)** versus Codex alone. Qwen completed **112/120** locally, up from **93/120** on the same tasks. The three prior misses also passed separately on local Qwen.

Open **Codex CLI → Route → Phase 8** and choose **Python example** to try the queue regression. The first attempt uses the same model selection and coverage checks as Phase 7. The extended checker can verify single-loop comprehensions and common sequence operations. If the draft still fails, Qwen 4B gets up to two local revisions. For SQL, a local hint can match a category already mentioned in the task to a column. The provider receives only the original task and parameter types or schema. It never receives the discarded drafts or fixtures.

In the terminal, pass `--repair` or `--compare-repair` with the JSON checks below. The earlier `--coding` and `--compare-coding` modes remain available. The [Phase 8 report](docs/CODEX-REPAIR.md) includes the [three regressions](docs/CODEX-REPAIR-REGRESSIONS.csv) separately from the [120-task results](docs/CODEX-REPAIR.csv).

- Replay only the three old failures locally with `.\.venv\Scripts\python.exe -m tests.repair_regressions`. This command never invokes Codex.
- Start a fresh paired study with `.\ecoagent.cmd codex-route-bench --repair`. A full run uses **120–240 real Codex calls**. GPU work is serialized, with up to two provider calls in progress.
- Continue after interruption with `.\ecoagent.cmd codex-route-bench --repair --resume <batch>`. Completed tasks are retained. Export with `.\ecoagent.cmd codex-routes --study <batch>`.

## Checked coding with Qwen

Phase 7 used **369,376 Codex tokens**, saving **944,163 (71.9%)** against the same 96 tasks on Codex alone. Qwen completed **69/96** locally. Phase 7 passed **93/96 (96.9%)** and Codex alone passed **92/96 (95.8%)**. The revised policy reused unchanged pilot measurements and rechecked the six changed routes.

Open **Codex CLI → Route → Coding** and select **Python example** or **SQLite example**. Edit the task and its local checks, then choose **Test and route**. **Compare coding** runs the same checks on a fresh Codex answer. The dashboard shows the attempts, provider usage and check results. Choose **Task routing → Coding** to inspect the [96-task study](docs/CODEX-CODING.md) or [download the measured counters](docs/CODEX-CODING.csv).

For a terminal task, save 2–24 distinct examples as a JSON object. Each pair contains inputs followed by the expected output. This PowerShell example creates a temporary file.

```powershell
$checks = New-TemporaryFile
'{"language":"python","cases":[[{"capacity":8,"busy":5},3],[{"capacity":4,"busy":7},0],[{"capacity":0,"busy":0},0]]}' | Set-Content -LiteralPath $checks.FullName -Encoding utf8
.\ecoagent.cmd codex --coding --checks $checks.FullName "Implement free slots. Subtract busy from capacity and clamp at zero."
```

Use `--compare-coding` in place of `--coding` to measure savings. Both modes are read-only. Models see the task and the parameter names and types or table definitions. EcoAgent keeps the checks local. The browser examples show both JSON formats. For SQLite, supply rows in schema order and expected results in the requested query order.

Qwen 0.6B tries shorter tasks first. Qwen 4B gets more complex tasks and failed small-model attempts. For Boolean decisions, include pairs that change the result by varying one input at a time. For prefix or suffix removal, include a repeated occurrence. For the earliest or latest record per group, include a tie within a group. If coverage is insufficient or no local answer passes, Codex runs in an empty temporary Git project. These modes disable workspace edits, retrieval and answer caching. Passing examples only demonstrates the tested behavior. A failed final check is flagged on the dashboard and returns a nonzero terminal status.

Run `.\ecoagent.cmd codex-route-bench --coding` to repeat all 96 tasks. This uses **96–192 real Codex calls**. Resume with `--coding --resume <batch>`. Export per-task counters with `.\ecoagent.cmd codex-routes --study <batch>`. Live examples and study results do not train the adaptive router.

## Python benchmark results

The [900-question benchmark](docs/RESULTS.md) used 540 training, 180 validation and 180 test questions. EcoAgent answered **120/180 correctly (66.7%)** at **19.65 J per request**. Direct 4B answered 86/180 correctly at 39.50 J. The measured saving of 50.3% met the 30% target with no accuracy loss.

On the public test, 0.6B started 27 requests. All 27 escalated, so 4B produced all 180 final responses. The other 153 went directly to 4B. Across all 900 public prompts, 0.6B started 147 and finished 17. That count includes 720 prompts used during development. On 40 separate local examples, 0.6B finished 5 and 4B finished 35. The previous router scored 109/180. The gain on the public test came from improved retrieval. No model switch saved energy on those 180 questions.

Open [Benchmarks](http://127.0.0.1:4321/#benchmarks) after starting EcoAgent to inspect the model counts, accuracy, Pareto frontier and exports. See the [benchmark report](output/pdf/20261223T120805237Z/EcoAgent-Benchmark-Report.pdf), [technical guide](output/pdf/20261223T120805237Z/EcoAgent-Technical-Guide.pdf) and [prior run](docs/RESULTS-v6.md).

## Start on Windows

Double-click **Start EcoAgent.cmd**. The launcher checks the model files, starts FastAPI and opens the dashboard. Wait for **Local models** in the header. Keep the terminal open while working and press Ctrl+C to stop the server and its model workers.

This workspace has a private Python 3.13 interpreter and virtual environment. A fresh copy needs 64-bit Python 3.13, curl, a recent GPU driver and about 5 GB of free space. The first setup downloads the pinned llama.cpp build, two Qwen models and a BGE encoder. The Codex wrapper can run independently of those models.

For a manual setup from a fresh copy, run these commands in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m ecoagent setup
.\.venv\Scripts\python.exe -m ecoagent doctor
.\.venv\Scripts\python.exe -m ecoagent serve --open
```

The launcher selects an NVIDIA device when available. Set `$env:ECO_BACKEND='cpu'` for CPU inference. The supplied Windows build supports Vulkan. A separate compatible CUDA or Linux build can be specified using `ECO_LLAMA_SERVER` and `ECO_LLAMA_SHA256`. The dashboard reports missing energy channels as unavailable. Check the device and both meters before taking measurements.

## Use the dashboard

- **Inference lab** compares six strategies. Run **Quick fact** with Balanced, **Reasoning** with Quality, then **Local RAG** to inspect the supporting passage. The bundled Kestrel record lists 32 panels. **Compression** loads a longer sample and explicitly selects the compact route.
- **Advanced** controls the quality target, grid factor, output cap, one optional retry and a five-minute in-memory cache. The lab’s saving estimate is a forecast against direct 4B inference. Benchmarks measure each alternative.
- **Benchmarks** shows first and final model counts, retry totals, accuracy, energy, latency and the Pareto frontier. Select the public **Protocol 8** run and click **Use this router** if it is inactive. **Restore previous router** rolls it back. Fresh installations start with rules until a profile is activated.
- **History** displays recent requests. Explicit ratings inform quality estimates. History CSV exports omit prompt and answer text. The private SQLite file is not part of a portable installation.

| Profile | Total tokens | Output tokens | Energy | CO₂ | Time | Quality target |
|---|---:|---:|---:|---:|---:|---:|
| Eco | 768 | 96 | 75 J | 15 mg | 2.5 s | 65% |
| Balanced | 1,024 | 192 | 250 J | 40 mg | 5 s | 75% |
| Quality | 4,096 | 512 | 600 J | 120 mg | 15 s | 90% |

## Run experiments

Use one server or standalone experiment at a time. Stop the server before running the measurement commands below. The local suite has 80 items. The optional public suite uses 300 items per source from GSM8K, MMLU and HotpotQA.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m ecoagent stability
& $python -m ecoagent bench
& $python -m ecoagent datasets
& $python -m ecoagent bench --suite public --size 300 --seed 42 --reasoning --max-output 96
& $python -m ecoagent audit
```

For a short pipeline check use `--suite public --size 5`. A full run makes 5,400 fixed calls and 180 adaptive requests. Public arithmetic defaults to 96 output tokens. Other answers use at most 24. Direct and retrieval strategies use concise arithmetic steps. Compression strategies generate one expression for the bounded local calculator. Every policy uses the same per-task limits.

The router uses validation to pick task defaults and a confidence cutoff. Short evidence lookups can start with 0.6B if both the first call and a matching retry are forecast to fit. The verifier checks the answer against the text and the confidence cutoff before spending the remaining budget on 4B. In the lab, try **Calculate 12 times 5.** and **Compare solar and wind power in two sentences.** under Balanced. Expand **Routing decision** to inspect the difference. The confidence cutoff and the quality setting serve different purposes. Neither guarantees a correct answer.

| Command after `python -m ecoagent` | Purpose |
|---|---|
| `bench --resume RUN_ID` | Continue an interrupted protocol 8 experiment in its original configuration |
| `repeat --run RUN_ID` | Repeat a seeded subsample three times, separately from the main scores |
| `coverage --run RUN_ID` | Count model use across all public prompts and compare the frozen profile with task defaults on 40 local examples |
| `compare` | Run both uncalibrated and calibrated three-pass local evaluations |
| `sensitivity` | Compare strict arithmetic scoring with the exploratory last-number check |
| `audit` | Rebuild summaries and verify saved results. Installing public data also enables reference rescoring |

Replace RUN_ID with the name of a folder under `storage/benchmarks/v8/`. To verify the published results, use `python -m ecoagent audit 20261223T120805237Z`. Every new run saves model versions, settings, split fingerprints, idle readings and logs. The [evaluation protocol](docs/PROTOCOL.md) explains the method. Earlier reports remain available in the dashboard and the [protocol 6](docs/RESULTS-v6.md), [protocol 5](docs/RESULTS-v5.md) and [protocol 4](docs/RESULTS-v4.md) archives.

## Check the installation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m pip check
```

The optional live dashboard test uses installed Chrome and a temporary database. Stop any running instance first. Install the test driver separately with `python -m pip install playwright==1.66.1` in the virtual environment, then run `python -m tests.dashboard`. It checks responsive layouts, local generation, retrieval, feedback, exports and rollback.

## Implementation

| Component | Files |
|---|---|
| FastAPI and SQLite | [API](ecoagent/api.py), [history and cache](ecoagent/lab.py) |
| Codex CLI | [Windows command](ecoagent.cmd), [event parsing and usage storage](ecoagent/codex.py), [code indexing](ecoagent/codebase.py), [accounting tests](tests/test_codex.py), [retrieval tests](tests/test_codebase.py) |
| Prompt compression and answer reuse | [Compressor and semantic cache](ecoagent/optimization.py), [measurement report](docs/CODEX-OPTIMIZATION.md), [offline tests](tests/test_optimization.py) |
| Qwen and Codex routing | [Router and verifier](ecoagent/hybrid.py), [study tasks](data/codex-routing.json), [report](docs/CODEX-ROUTING.md), [tests](tests/test_hybrid.py) |
| Checked coding | [Policy](ecoagent/coding.py), [functional checks](ecoagent/checks.py), [study](ecoagent/coding_study.py), [report](docs/CODEX-CODING.md), [tests](tests/test_coding.py) |
| Local repair | [Policy](ecoagent/repair.py), [paired study](ecoagent/repair_study.py), [report](docs/CODEX-REPAIR.md), [tests](tests/test_repair.py) |
| Phase 9 | [Policy](ecoagent/refine.py), [sequence checks](ecoagent/sequence_checks.py), [workloads](ecoagent/refine_study.py), [report](docs/CODEX-REFINE.md), [tests](tests/test_refine.py) |
| Inference | [llama.cpp adapter](ecoagent/inference.py), [model pins](config/models.json), [runtime checksums](config/runtime.json) |
| Search and routing | [FAISS and BM25](ecoagent/retrieval.py), [router](ecoagent/routing.py), [verifier](ecoagent/agent.py) |
| Arithmetic | [Bounded expression parser and exact number formatting](ecoagent/arithmetic.py) |
| Measurement | [RAPL and NVML](ecoagent/energy.py), [resource profiles](config/budgets.json) |
| Experiments | [datasets](ecoagent/data.py), [runner](ecoagent/benchmark.py), [learning and analysis](ecoagent/analysis.py), [audit and versions](ecoagent/audit.py) |

The two Q4_K_M models are [Qwen3 0.6B](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) and [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF). The [BGE Small English encoder](https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf) runs locally on the CPU. Python manages the [llama.cpp servers](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md). Only the browser interface uses JavaScript.

This is a single-user, loopback-only application. Review documents before adding them to `knowledge/` and restart to reindex. History is unencrypted. Keep personal files out of exported reports. See [local safeguards](docs/SAFEGUARDS.md).
