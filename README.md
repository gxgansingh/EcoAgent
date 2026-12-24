# EcoAgent

EcoAgent runs local Qwen models under token, energy, carbon and latency budgets. A Python backend serves the inference lab, benchmark dashboard and run history on [127.0.0.1:4321](http://127.0.0.1:4321). The browser interface, fonts and icons are local. No cloud inference or API key is required.

## Python benchmark results

The [900-question benchmark](docs/RESULTS.md) used 540 training, 180 validation and 180 held-out questions. EcoAgent met the target. It used 17.98 net J per query, 52.8% less than the direct 4B model at 38.09 J. It answered 109 of 180 questions correctly (60.6%), compared with 86 (47.8%) for direct 4B.

On GSM8K, EcoAgent answered 40 of 60 correctly and direct 4B answered 33. Both had scored zero under the earlier 24-token numeric-only protocol. The new public benchmark compares against a fresh direct 4B run with worked equations. It requires at least 30% less energy per query with no accuracy loss. The paired 95% bootstrap interval was +46.5 to +57.9% for energy savings and +6.7 to +18.9 percentage points for the accuracy difference. These intervals reflect variation across questions and exclude meter error.

EcoAgent used 4B on every test question. It chose a calculator expression for all 60 GSM8K questions, direct inference for all 60 MMLU questions and retrieval for all 60 HotpotQA questions. Fixed 4B with compression also used the calculator. It scored 105/180 at 18.47 J per query. EcoAgent saved 2.6% against that policy, with a 95% interval of -2.6% to +7.6%. This smaller difference is inconclusive.

Open [Benchmarks](http://127.0.0.1:4321/#benchmarks) after starting the app for all seven policies, the Pareto frontier and exports. See the [benchmark report](output/pdf/20261223T095347005Z/EcoAgent-Benchmark-Report.pdf), [technical guide](output/pdf/20261223T095347005Z/EcoAgent-Technical-Guide.pdf) and [earlier Python results](docs/RESULTS-v5.md).

## Start on Windows

Double-click **Start EcoAgent.cmd**. The launcher checks the model files, starts FastAPI and opens the dashboard. Wait for **Local models** in the header. Keep the terminal open while working and press Ctrl+C to stop the server and its model workers.

This workspace has a private Python 3.13 interpreter and virtual environment. A fresh copy needs 64-bit Python 3.13, curl, a recent GPU driver and about 5 GB of free space. The first setup downloads the pinned llama.cpp build, two Qwen models and a BGE encoder. Subsequent inference works offline.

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
| Inference | [llama.cpp adapter](ecoagent/inference.py), [model pins](config/models.json), [runtime checksums](config/runtime.json) |
| Search and routing | [FAISS and BM25](ecoagent/retrieval.py), [router](ecoagent/routing.py), [verifier](ecoagent/agent.py) |
| Arithmetic | [Bounded expression parser and exact number formatting](ecoagent/arithmetic.py) |
| Measurement | [RAPL and NVML](ecoagent/energy.py), [resource profiles](config/budgets.json) |
| Experiments | [datasets](ecoagent/data.py), [runner](ecoagent/benchmark.py), [learning and analysis](ecoagent/analysis.py), [audit and versions](ecoagent/audit.py) |

The two Q4_K_M models are [Qwen3 0.6B](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) and [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF). The [BGE Small English encoder](https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf) runs locally on the CPU. Python manages the [llama.cpp servers](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md). Only the browser interface uses JavaScript.

This is a single-user, loopback-only application. Review documents before adding them to `knowledge/` and restart to reindex. History is unencrypted. Keep personal files out of exported reports. See [local safeguards](docs/SAFEGUARDS.md).
