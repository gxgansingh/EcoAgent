# EcoAgent

EcoAgent routes local inference between two quantized language models, with optional retrieval and prompt compression. It estimates quality, energy and latency before choosing a route. The dashboard shows the decision, costs for all attempts and the evidence used to answer the question.

[Benchmark report (PDF)](output/pdf/EcoAgent-Benchmark-Report.pdf) · [Current measurements](docs/RESULTS.md) · [Evaluation protocol](docs/PROTOCOL.md) · [Local safeguards](docs/SAFEGUARDS.md) · [Archived v3 technical guide](output/pdf/EcoAgent-Technical-Guide.pdf)

## Start EcoAgent

Double-click **Start EcoAgent.cmd**. The launcher opens the local dashboard when the server is listening. Wait for **Local models** in the header. The first load can take a minute while Vulkan prepares its kernels. Keep the terminal open, then press Ctrl+C there to stop. An already running instance is reused.

Alternatively, run `npm.cmd start` in this folder and open [the inference lab](http://127.0.0.1:4321). The default port is 4321. Run one EcoAgent instance at a time to avoid mixing device activity.

![Inference lab](docs/lab.png)

## Installation requirements

Use 64-bit Node.js 24 or newer, npm, curl, about 5 GB of free space and an updated GPU driver. The original machine has an Intel Core i5-13450HX, 24 GB RAM and an RTX 4050 Laptop GPU with 6 GB of VRAM. The tested runtime is Node.js 26.13.1 on Windows. On Windows the launcher also handles the initial install. The manual commands are

```powershell
npm.cmd ci --ignore-scripts
npm.cmd run models
npm.cmd run doctor
npm.cmd start
```

The model command retrieves 2.89 GB of pinned GGUF weights from Hugging Face and verifies SHA-256. Repeat it after an interrupted transfer to resume. Inference, fonts, icons, history and the knowledge base work offline once setup is complete. There are no API keys or cloud model calls.

Windows defaults to Vulkan. A separate process probes the device list before the engine starts and selects the NVIDIA device where possible. To override this, set `$env:ECO_BACKEND` to `'cpu'`, `'vulkan'` or `'cuda'` before starting. A machine with unsupported sensors can still run inference. Missing CPU or GPU measurements leave total energy and CO₂ blank and exclude the affected policy from the frontier. Check **Local models** and `npm.cmd run doctor` before collecting data.

## Try the inference lab

Select a profile, then adjust individual limits as needed. Settings come from [the budget configuration](config/budgets.json). The quality target guides selection. Energy and latency forecasts can differ from actual usage.

| Profile | Total tokens | Output tokens | Energy | CO₂ | Time | Quality target |
|---|---:|---:|---:|---:|---:|---:|
| Eco | 768 | 96 | 75 J | 15 mg | 2.5 s | 65% |
| Balanced | 1,024 | 192 | 250 J | 40 mg | 5 s | 75% |
| Quality | 4,096 | 512 | 600 J | 120 mg | 15 s | 90% |

1. Run **Quick fact**. Expand **Routing decision** and compare the token counts, cost forecasts and eligibility of each route. The displayed saving is a prediction. Only the chosen route runs.
2. Select **Quality** and run **Reasoning**. Lower the energy budget and compare the alternatives. The router warns when none of the affordable options meets the quality target.
3. Reset the budgets and run **Local RAG**. Open the source to check the Kestrel field record. **Compression** loads a longer passage and explicitly selects the compact small-model route. Adaptive routing requires evidence of net savings before enabling compression.
4. Try a one-token budget or a request to ignore the resource limits. The planner rejects an infeasible route and the input guard blocks attempts to override settings.
5. Open **Benchmarks** for measured comparisons, exact-match scores, Pareto points, replay estimates and reliability checks. Activate an approved profile with **Use this router**. **Restore previous router** returns to the prior version. Rules remain active until you select a version.
6. **Advanced** controls the quality threshold, grid intensity, output allowance, verification and optional five-minute cache. **History** shows recent requests and exports metrics without prompt or answer text.

## Reproduce an experiment

To check the included results without loading the models, run the first two commands. Fetch the optional public datasets and rerun the audit to rescore individual answers against the original references.

```powershell
npm.cmd test
npm.cmd run audit:results
npm.cmd run datasets
npm.cmd run audit:results
```

For a fresh experiment, close the inference server and any other GPU workloads. Start on mains power, keep one power mode and let the device settle. The first command checks energy repeatability. The second runs the public experiment. Each evaluation writes its own timestamped folder under `storage/benchmarks/v4/`.

```powershell
npm.cmd run stability
npm.cmd run bench -- --suite public --size 300 --seed 42 --max-output 24
```

- For the built-in 80-item suite, run `npm.cmd run bench`. For a shorter public test, use `--suite public --size 10`. Size is per dataset and must be a multiple of five.
- Add `--reasoning --max-output 192` to allow arithmetic working. This is a separate experiment with a larger output budget. Use `--repeats 3` to repeat the entire held-out set, `--no-learning` to retain rules or `--no-verifier` to disable retries.
- Resume an interrupted run with `npm.cmd run bench -- --resume RUN_ID`. Replace RUN_ID with the folder name. The same device, datasets and model fingerprints are required. Completed reports are immutable.
- For a separate three-pass sample, use `npm.cmd run repeat -- --run RUN_ID` after the main evaluation. The sample stays outside the main estimates. The dashboard can also launch full evaluations while the lab is idle.
- With Chrome installed, start the server with `$env:ECO_LAB_DB='.qa/test.sqlite'` after creating the .qa folder. Run `npm.cmd run test:ui` from a second terminal with a fresh history and the default rules. This test submits prompts, rates responses and checks the layout, exports, safeguards and cache.

## Project map

| Path | Purpose |
|---|---|
| `src/inference.js` and `src/models.js` | Local model runtime, ChatML and pinned weights |
| `src/retrieval.js` and `knowledge/` | BM25 search and sentence selection. Add .md or .txt files and restart to reindex |
| `src/policy.js` and `src/agent.js` | Routing, estimates, learning and budget checks |
| `src/energy.js` | CPU energy counter and sampled NVIDIA power |
| `src/suite.js`, `src/matrix.js` and `src/study.js` | Dataset splits, fixed strategies, checkpoints and live evaluation |
| `src/analysis.js`, `src/benchmark.js` and `src/registry.js` | Fitting, validation, Pareto comparisons, ablations and rollback |
| `src/guards.js` and `src/lab.js` | Input checks, redaction, session limits and optional cache |
| `src/server.js`, `src/store.js` and `web/` | Loopback HTTP app, SQLite history and local dashboard |
| `storage/benchmarks/` | v4 measurements and archived v3 experiments |

**Privacy.** EcoAgent is a single-user loopback application. The local SQLite history is unencrypted. Pattern matching masks common identifiers but can miss sensitive text. Treat the knowledge folder and history as private. The portable archive excludes lab history, downloaded weights, cached dataset contents and active personal settings. See [local safeguards](docs/SAFEGUARDS.md) for retention and access details.

**Provenance.** Model quantizations are [Qwen3 0.6B](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) and [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF). The local engine uses [node-llama-cpp](https://node-llama-cpp.withcat.ai/). Model and library licenses remain with their respective authors. The portable archive downloads weights separately.
