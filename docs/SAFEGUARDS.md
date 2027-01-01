# Local safeguards

EcoAgent serves one trusted user on a single machine. Anyone able to connect locally can use its API and view the local corpus. Keep it bound to 127.0.0.1 and avoid port forwarding or public tunnels. A separate OS account and private project directory are needed for another user. There is no multi-user authorization layer.

| Area | Implementation | Check |
|---|---|---|
| Prompt handling | Normalizes control characters, removes comments, rejects common role overrides, escapes model control tokens and keeps settings in code | Hidden and visible override tests |
| Personal information | Masks common contact details, identifiers and key patterns before storing interactive text. The history CSV omits the text | Redaction and CSV tests |
| Model authority | Only the six fixed strategies and the adaptive selector are valid. Neither model receives tools for shell, file writes or networking | Unsupported policy and file-operation requests |
| Arithmetic | The local parser accepts only bounded decimal literals, parentheses and four operations. It never evaluates model output as code. Failed or truncated calculations earn no credit | Invalid syntax, unsafe text, divide by zero, excessive nesting and replay checks |
| Model and data integrity | Pinned GGUF revisions and hashes, local dataset fingerprints, pinned Python packages and startup verification | Digest failures, dataset checks and pip check |
| Router integrity | Training uses labelled examples. Validation compares exact match and then energy. The registry rebuilds from the saved fixed runs before activation | Incorrect training labels and held-out label mutations |
| Consumption | Per-call input limit of 4,000 tokens, output limit of 512, timeout up to 60 seconds, one retry, 30 submissions per minute and 20 kJ gross energy per interactive server session | Token, latency, burst and session tests |
| Answer quality | Flags missing evidence, uncertainty, invalid formats and repeated text. Retrieved passages are visible for inspection | Verification and no-match tests |
| Hidden context | No credentials or private system settings enter the model instruction. Common requests for hidden prompts are refused | Extraction and role-marker tests |
| Retrieval | Only reviewed local text and Markdown files up to 1 MiB are indexed. Symlinks and suspicious chunks are skipped. Public document search is scoped to the question | Corpus filtering and retrieval checks |
| Output | Escaped text in the dashboard, a restrictive content policy, parameterized SQLite queries and spreadsheet formula protection | Script markup, SQL text and CSV checks |

FastAPI binds to the loopback interface. The Python runtime launches separate loopback workers for each generation model and the embedding model, with temporary API keys. The public dashboard receives no worker keys. It serves a fixed list of assets and benchmark exports. The CPU package probe uses Windows PDH or Linux powercap. The GPU probe uses the NVIDIA management library.

## Data lifecycle

The lab stores history in `storage/lab.sqlite`. On startup and hourly while running, it removes prompt, answer, supplied context and passage text older than 30 days. History access also hides expired text immediately. Measurements, timestamps and ratings remain. Deletion is logical and backups or storage remnants may survive. Access is restricted by local OS permissions. Input patterns cannot identify every kind of personal information.

Only explicit feedback changes live correctness estimates. Completed single-attempt runs also inform device speed and energy estimates. Cache hits and retries stay outside this feedback calculation. The optional cache holds up to 64 recent answers in process memory, uses hashed request keys, excludes recognized sensitive requests and clears on feedback or router changes. Benchmarks always bypass it.

The HTTP rate limit applies to submitted lab and evaluation jobs. A benchmark is one explicit, bounded batch with separate energy accounting. Its individual generations retain the per-request budgets. Each batch can run thousands of calls. Use **Stop** to cancel. Limits are checked between decoding steps, so a long prompt or one token can exceed an estimate before cancellation. Missing meters leave consumption unverified and charge the interactive session its requested energy allowance.

## Codex CLI boundary

Codex runs separately from the local Qwen lab. Submitting a Codex task explicitly invokes the installed executable under the current account. Codex can read project files and use its configured provider, tools and integrations. Prompts and context can leave the device. The read-only sandbox restricts local command writes. Review the CLI settings and trust only appropriate projects.

The dashboard accepts one prompt field, uses a fixed working directory and requests the read-only sandbox. The CLI exposes an explicit `--write` option for individual terminal tasks. EcoAgent passes prompts on standard input and launches the executable without a shell. The dashboard shares the lab's single-job limit and request rate limit. Terminal processes operate independently. Avoid running a Codex task during a local energy benchmark.

The separate unencrypted `storage/codex.sqlite` file retains run identifiers, timestamps, source, sandbox mode, status, duration, turn counts and reported usage. The CLI's ephemeral flag limits local session persistence. Provider retention, CLI diagnostics, PowerShell history, terminal output and files you redirect remain outside EcoAgent's control. The CSV export contains metrics only. Anyone with access to the local API can submit tasks using the configured account.

### Checked coding

Coding modes use self-contained prompts and an empty temporary Git project for provider calls. The Python parameter names and inferred types or the SQLite table definitions become part of the prompt. Keep identifiers free of private information. The test inputs and expected answers stay in the scorer. A local failure can trigger a provider call. Compare coding always requests a separate baseline. For a strict offline session, choose **Local only** instead.

The Python checker interprets a limited expression tree using explicitly supported operations. It does not execute source files, imports or user-defined functions. The SQL checker creates a separate in-memory SQLite database for each fixture. It permits one read-only query with restricted operations, functions and work limits. Neither checker establishes that arbitrary generated code is safe or correct. Inspect any answer before using it elsewhere. Unsupported expressions, incorrect row order and exhausted work limits count as failures.

Phase 8 uses the same safeguards. The extended expression interpreter accepts a single non-nested comprehension over at most 128 existing items. It limits AST size and numeric operations. The repair prompt stays local. It may contain a rejected draft and identify which text column matches a word in the task. A provider call always starts from the clean task and type or schema description. Up to two local revisions can increase local token use and response time. Gaps in case coverage can still send a task directly to Codex.

Phase 9 keeps the Phase 8 coverage checks. For a single text parameter and a Boolean allowlist, it can replace a disjunction of substring tests with exact membership when the labels appear in the request. The revised expression must pass every supplied example. The bounded interpreter also supports short ranges, paired lists, enumerated items and selected built-in mappings. Inputs to these operations have a 128-item limit. Unsupported expressions fail verification. One more local 4B revision can add guidance for window functions, joins or Python sequences. The original prompt and schema or parameter types are the only task content sent to the provider.

Each Phase 9 study task has six routing examples and six separate scoring cases. Only the routing examples influence the decision. A completed task retains metrics and failure categories, without saving the code, fixtures or provider answer in routing history. The published regression replay and unseen benchmark remain separate. A new paired run makes 144–288 read-only provider calls and uses the installed CLI account. The provider may cache input tokens. The dashboard includes those tokens in the measured totals.

## Operational boundary

Use a standard user account and grant only the minimum sensor access needed. Verify both meter sources before a study. Review local documents before adding them. The input checks reduce common risks but cannot detect every misleading instruction or establish whether a generated answer is true. Benchmark exports include generated text. Review those exports before sharing if you replace the supplied datasets or knowledge files.
