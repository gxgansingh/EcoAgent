"""Read-only code synthesis with local functional acceptance checks."""

import json
import re
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

import httpx

from . import checks, codex, hybrid
from .codebase import SENSITIVE, check_stop
from .inference import HIDDEN, Engine, chat
from .settings import Invalid, now, redact, unsafe


@contextmanager
def empty_project():
    """Use the same self-contained working directory for live and study calls."""
    with tempfile.TemporaryDirectory(prefix="ecoagent-coding-") as tmp:
        try:
            subprocess.run(
                ["git", "init", "--quiet", tmp],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                creationflags=HIDDEN,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise Invalid("Git could not prepare an isolated coding task.") from exc
        yield Path(tmp)


def request(task, contract):
    text = codex.validate_prompt(checks.prompt(task, checks.validate(contract)))
    if SENSITIVE.search(text) or redact(text) != text or unsafe(text):
        raise Invalid("Sensitive coding prompts cannot be forwarded by automatic routing.")
    return text


def coverage_issue(contract, task=""):
    """Abstain on ambiguous contracts using only the supplied examples."""
    if contract["language"] == "sqlite":
        # Ordering is ambiguous when every group has a unique extreme. A query
        # that returns all tied rows can otherwise pass a single-winner task.
        group = re.search(r"\b(?:each|per)\s+[\"\x60]?(\w+)", task, re.IGNORECASE)
        latest = re.search(r"\b(latest|newest|most recent)\b", task, re.IGNORECASE)
        earliest = re.search(r"\b(earliest|oldest|least recent)\b", task, re.IGNORECASE)
        if group and (latest or earliest):
            extreme = max if latest else min
            for table, fields in contract["schema"].items():
                keys = [name.lower() for name in fields]
                if group[1].lower() not in keys or "timestamp" not in keys:
                    continue
                key, time_index = keys.index(group[1].lower()), keys.index("timestamp")
                for data, _ in contract["cases"]:
                    buckets = {}
                    for row in data[table]:
                        if row[time_index] is not None:
                            buckets.setdefault(row[key], []).append(str(row[time_index]))
                    if any(times.count(extreme(times)) > 1 for times in buckets.values()):
                        return None
                return "No group has a tie at its selected timestamp. Include tied records to test the ordering."
        return None
    pairs = contract["cases"]
    names = set(pairs[0][0])
    if len(names) > 1 and all(type(y) is bool for _, y in pairs):
        # A test pair should demonstrate each input's independent effect.
        for name in names:
            others = names - {name}
            if not any(
                y != z and a[name] != b[name] and all(a[k] == b[k] for k in others)
                for a, y in pairs
                for b, z in pairs
            ):
                return "Boolean examples do not isolate each input. Vary one input at a time to change the decision."
    if len(names) == 1:
        name = next(iter(names))
        if all(isinstance(row[name], str) and isinstance(y, str) for row, y in pairs):
            samples = [(row[name], y) for row, y in pairs]
            changes = [(x, y) for x, y in samples if x != y]
            if changes and any(x == y and x for x, y in samples):
                # One occurrence cannot distinguish a single trim from a global replacement.
                for prefix in (True, False):
                    x, y = changes[0]
                    marker = x[: len(x) - len(y)] if prefix else x[len(y) :]
                    if (
                        marker
                        and all(a == (marker + b if prefix else b + marker) for a, b in changes)
                        and not any(a.count(marker) > 1 for a, _ in samples)
                    ):
                        return "The text examples lack a repeated prefix or suffix. Include a repeated occurrence to distinguish one removal from all."
    return None


def first_model(task, contract):
    if contract["language"] == "sqlite":
        complex_task = len(contract["schema"]) > 1 or re.search(
            r"\b(per|within|group|rank|each|average|sum|prior|cumulative|ratio|distinct)\b",
            task,
            re.IGNORECASE,
        )
    else:
        complex_task = len(contract["cases"][0][0]) > 2 or len(task) > 145
    return "large" if complex_task else "small"


def draft(key, text, contract, engine, cancel):
    started = time.monotonic()
    entry = {"model": key, "input": 0, "output": 0, "issue": None}
    answer = ""
    python = contract["language"] == "python"
    system = (
        "You are a precise Python programmer. Output just a single valid Python expression, "
        "using only parameters, built-ins and methods. No import, markdown, or prose."
        if python
        else "You are a SQLite expert. Use the exact supplied table and column names. "
        "Return only the requested columns in order. Output SQL alone, no markdown or explanation."
    )
    try:
        if engine is False:
            raise RuntimeError
        with (
            nullcontext(engine) if engine is not None else Engine(lambda _: None, only_model=key)
        ) as local:
            check_stop(cancel)
            tokens = local.tokenize(key, chat(key, system, text))
            cap = 128 if python else 320
            if len(tokens) + cap > 4096:
                entry["issue"] = "Context limit"
            else:
                entry["input"] = len(tokens)
                raw, count, reason, *_ = local.generate(
                    key, tokens, cap, lambda: "cancelled" if cancel.is_set() else None
                )
                entry["output"] = count
                check_stop(cancel)
                answer = checks.clean_answer(raw, contract["language"])
                if reason != "eos" or not checks.passes(answer, contract):
                    entry["issue"] = "Output limit" if reason != "eos" else "Functional check failed"
    except (RuntimeError, OSError, subprocess.SubprocessError, httpx.HTTPError, json.JSONDecodeError):
        entry["issue"] = "Local model unavailable"
        if entry["input"]:
            entry["output"] = None
    entry["ms"] = round(1000 * (time.monotonic() - started))
    return answer, entry


def run(
    task,
    mode,
    options,
    engine,
    contract,
    progress,
    *,
    batch=None,
    index=None,
    hidden=None,
    family=None,
    control=None,
    pilot=False,
):
    if options["write"]:
        raise Invalid("Checked coding requests must be read-only.")
    if not Path(options["directory"]).is_dir():
        raise Invalid("Choose an existing working directory.")
    if engine is False:
        raise Invalid("Wait for the local models to be ready before running this mode.")
    text = request(task, contract)
    cancel = options["cancel"]
    check_stop(cancel)
    started = time.monotonic()
    issue = None if pilot else coverage_issue(contract, task)
    initial = "codex" if issue else first_model(task, contract)
    attempts = []
    final = "codex"
    provider = baseline = None

    def invoke(variant):
        # Keep a file supplied via --checks outside the CLI working directory.
        with nullcontext(options["directory"]) if batch else empty_project() as root:
            return hybrid._provider(text, options | {"directory": root}, None, variant)

    if issue:
        progress(issue)
    candidates = () if issue else ("small", "large") if initial == "small" else ("large",)
    for key in candidates:
        progress(f"Checking {hybrid.NAMES[key]} on {len(contract['cases'])} examples…")
        answer, entry = draft(key, text, contract, engine, cancel)
        attempts.append(entry)
        check_stop(cancel)
        if batch and entry["issue"] == "Local model unavailable":
            raise Invalid("Study paused because a local model is unavailable.")
        if not entry["issue"]:
            final = key
            break

    if final == "codex":
        progress("Trying read-only Codex…")
        provider = invoke("route-codex")
        if not codex._measured(provider) or not provider["answer"].strip():
            provider["error"] = provider["error"] or "Incomplete Codex fallback."
            return provider
        answer = checks.clean_answer(provider["answer"], contract["language"])
    elapsed = round(1000 * (time.monotonic() - started))
    if mode == "compare-coding" and control is None:
        check_stop(cancel)
        progress("Measuring the independent read-only Codex baseline…")
        baseline = invoke("route-baseline")
        if not codex._measured(baseline) or not baseline["answer"].strip():
            baseline["error"] = baseline["error"] or "Incomplete Codex baseline."
            return baseline

    # No reference query, held-out input or baseline answer participates in routing.
    def score(code):
        return checks.passes(code, contract) and (hidden is None or checks.passes(code, hidden))

    remote = provider["run"] if provider else None
    base = baseline["run"] if baseline else control
    correct = score(answer)
    baseline_correct = (
        score(checks.clean_answer(baseline["answer"], contract["language"]))
        if baseline
        else control["correct"]
        if control
        else None
    )
    reason = (
        f"Passed {len(contract['cases'])} functional checks locally."
        if not remote
        else ((issue + " ") if issue else "No local candidate passed. ")
        + ("Codex passed the checks." if correct else "Codex failed validation.")
    )
    row = {
        "id": str(uuid.uuid4()),
        "timestamp": now(),
        "source": options["source"],
        "batch": batch,
        "task": index,
        "policy": mode,
        "initial": initial,
        "final": final,
        "reason": reason,
        "attempts": attempts,
        "local_input": sum(a["input"] for a in attempts),
        "local_output": sum(a["output"] for a in attempts)
        if all(a["output"] is not None for a in attempts)
        else None,
        "provider_id": remote["id"] if remote else None,
        "baseline_id": base["id"] if base else None,
        "provider_tokens": remote["total_tokens"] if remote else 0,
        "baseline_tokens": base["total_tokens"] if base else None,
        "correct": correct,
        "baseline_correct": baseline_correct,
        "duration_ms": elapsed,
    }
    result = {"routing": row, "answer": answer, "error": None}
    if remote:
        result["run"] = remote
    if baseline:
        result["baseline"] = baseline
        result["comparison"] = codex.savings(row["baseline_tokens"], row["provider_tokens"])
    paired = None
    if batch:
        paired = {
            "initial": "codex",
            "final": "codex",
            "attempts": [],
            "provider_id": base["id"],
            "provider_tokens": base["total_tokens"],
            "correct": baseline_correct,
            "local_input": 0,
            "local_output": 0,
            "checks": len(contract["cases"]),
            "hidden": len(hidden["cases"]),
            "revision": "pilot" if pilot else "rechecked" if control else "fresh",
        }
    return hybrid.save_result(result, family or contract["language"], "codex", paired, True)
