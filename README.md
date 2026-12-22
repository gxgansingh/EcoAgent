# EcoAgent

EcoAgent is an independent project for running language models locally within token, energy, carbon and latency budgets. It uses Qwen3 0.6B for direct answers, retrieval and extractive prompt compression, and Qwen3 4B Instruct for harder tasks. The dashboard shows why each route was selected and compares exact-match accuracy with measured CPU and GPU energy.

[Technical guide (PDF)](output/pdf/EcoAgent-Technical-Guide.pdf) · [Measurement protocol](docs/PROTOCOL.md) · [Benchmark results](docs/RESULTS.md)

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

Windows defaults to Vulkan. A separate process probes the device list before the engine starts and selects the NVIDIA device where possible. To override this, set `$env:ECO_BACKEND` to `'cpu'`, `'vulkan'` or `'cuda'` before starting. A machine with unsupported sensors can still run inference. Missing CPU or GPU measurements leave total energy and CO₂e blank and exclude the affected policy from the frontier. Check **Local models** and `npm.cmd run doctor` before collecting data.

## Check the routing decisions

1. Select **Quick fact** and run it. Expand **Routing decision** to show the token counts, predicted costs and selected model. Use the thumbs to update the quality estimate for that task and route.
2. Select **Reasoning**. The 4B model should handle this example with the default budgets and fresh lab history. Reduce the energy budget to 50 J and rerun. Inspect the fallback decision. The small model can make arithmetic mistakes.
3. Reset the budgets. Choose **Local RAG**, run it and open the source underneath the response. The fictional Kestrel fieldwork record lists 32 panels.
4. Choose **Compression**, inspect the attached passage with **Add context**, then run it to see how many input tokens were removed. A shorter passage can omit evidence.
5. Type 1 into the token limit, then run the prompt. The planner rejects it before decoding. Reset to restore the defaults.
6. Open **Benchmarks**, select the calibrated experiment and compare points on the frontier. Expand the task breakdown and uncertainty sections. Download the CSV or JSONL to inspect individual answers. **History** contains the latest 200 lab queries.

## Reproduce the benchmarks

- Read [the experiment report](docs/RESULTS.md) and [the protocol](docs/PROTOCOL.md).
- With the server running, `npm.cmd run compare` executes a three-pass uncalibrated run followed by the calibrated run. Both use seed 42. Avoid other GPU work during collection.
- For a single evaluation, use **Run benchmark** in the dashboard. For a standalone CLI experiment, stop the server first and run `npm.cmd run bench -- --repeats 3 --seed 42 --intensity 500`. Add `--no-learning` to omit calibration.
- Run `npm.cmd test` for the offline unit suite. Run `npm.cmd run audit:results` to check current protocol logs, question and corpus hashes, scoring, cost arithmetic and summaries. A changed dataset or knowledge base will cause the original experiment audit to fail by design.
- With the server idle, unmodified lab feedback and Chrome installed, run `npm.cmd run test:ui`. This records five example lab queries and checks the live interface and downloads. It expects a completed benchmark and the original example corpus.

## Project map

| Path | Purpose |
|---|---|
| `src/inference.js` and `src/models.js` | Local model runtime, ChatML and pinned weights |
| `src/retrieval.js` and `knowledge/` | BM25 search and sentence selection. Add .md or .txt files and restart to reindex |
| `src/policy.js` and `src/agent.js` | Routing, estimates, learning and budget checks |
| `src/energy.js` | CPU energy counter and sampled NVIDIA power |
| `src/benchmark.js` and `data/` | Evaluation, exact match, Pareto filtering and paired bootstrap |
| `src/server.js`, `src/store.js` and `web/` | Loopback HTTP app, SQLite history and local dashboard |
| `storage/benchmarks/v3/` | Per-experiment reports, calibration data and GreenAgentBench exports |

**Privacy.** The server binds to 127.0.0.1. Anyone with local machine access can potentially read local data. Lab queries, supplied passages and model answers are stored unencrypted in `storage/lab.sqlite`. This database is excluded from the portable archive. Logs can contain retrieved text, so inspect them before sharing. Avoid publishing confidential material.

**Provenance.** Model quantizations are [Qwen3 0.6B](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) and [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF). The local engine uses [node-llama-cpp](https://node-llama-cpp.withcat.ai/). Model and library licenses remain with their respective authors. The portable archive downloads weights separately.
