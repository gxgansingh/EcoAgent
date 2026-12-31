"""Phase 8. Reuse checked local drafts and repair failures before handing off to Codex."""

import re
import time
import uuid
from contextlib import nullcontext

from . import checks, codex, coding, hybrid
from .codebase import check_stop
from .settings import Invalid, now


def guidance(task, contract):
    """Compute local hints from the contract. Never include example rows or expected outputs."""
    if contract["language"] == "sqlite":
        words = set(re.findall(r"\w+", task.casefold()))
        hints = []
        for table, columns in contract["schema"].items():
            for index, (name, kind) in enumerate(columns.items()):
                if kind != "TEXT":
                    continue
                for word in sorted(words):
                    if len(word) > 2 and any(
                        row[index] == word for data, _ in contract["cases"] for row in data[table]
                    ):
                        hints.append(
                            f"The task word '{word}' occurs in column {table}.{name}. Check its filter."
                        )
        return (
            " ".join(hints[:6])
            + " Check every filter, NULL value, group, sort direction and tie breaker. Return SQLite only."
        )
    names = contract["cases"][0][0]
    if any(isinstance(v, list) for v in names.values()):
        return (
            "For sequence access use indexing or slicing with an explicit empty-list guard. "
            "For filtering use a single comprehension. Do not create sample inputs or assignments."
        )
    return (
        "Handle boundary values and missing values explicitly. Use Python built-ins, operators, "
        "slices, string methods or a conditional expression. Avoid modules and assignments."
    )


def plan(task, text, contract, engine, cancel, progress, *, study=False):
    """Run Phase 7 once, then extend only its unresolved local path."""
    issue = coding.coverage_issue(contract, task)
    initial = "codex" if issue else coding.first_model(task, contract)
    attempts = []
    drafts = []
    answer = ""
    final = "codex"

    def attempt(key, prompt, repair=False):
        check_stop(cancel)
        progress(("Repairing with " if repair else "Checking ") + hybrid.NAMES[key] + "…")
        code, entry = coding.draft(key, prompt, contract, engine, cancel)
        check_stop(cancel)
        if study and entry["issue"] in ("Local model unavailable", "Context limit"):
            raise Invalid("Missing local measurement. Resume after checking the models.")
        if repair:
            entry["repair"] = True
        attempts.append(entry)
        return code, entry

    for key in () if issue else ("small", "large") if initial == "small" else ("large",):
        answer, entry = attempt(key, text)
        if not entry["issue"]:
            final = key
            break
        if entry["issue"] == "Functional check failed":
            drafts.append((len(attempts) - 1, answer))

    previous = {"initial": initial, "final": final, "attempts": [dict(a) for a in attempts]}
    reason = issue or "Local draft passed the functional checks."
    if final == "codex" and drafts:
        for idx, code in reversed(drafts):
            if checks.passes(code, contract, extended=True):
                answer = code
                attempts[idx]["issue"] = None
                final = attempts[idx]["model"]
                reason = "The bounded expression checker verified a previously unsupported draft."
                break
        if final == "codex":
            hint = guidance(task, contract)
            for i in range(2):
                advice = (
                    "Your draft failed local tests. Correct it."
                    if not i
                    else "Solve again independently. Use the simplest expression or SELECT satisfying every condition."
                )
                snippet = ("\nRejected draft:\n" + drafts[-1][1][:800]) if not i else ""
                retry = text + snippet + "\n" + advice + " " + hint
                answer, entry = attempt("large", retry, True)
                if not entry["issue"] or (
                    entry["issue"] == "Functional check failed"
                    and checks.passes(answer, contract, extended=True)
                ):
                    entry["issue"] = None
                    final = "large"
                    reason = "Revised Qwen draft passed all routing examples."
                    break
                if entry["issue"] != "Functional check failed":
                    break
    if final == "codex" and not issue:
        reason = "Local drafts did not pass the checks."
    return previous, {"initial": initial, "final": final, "attempts": attempts}, answer, reason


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
    lock=None,
):
    if options["write"] or engine is False:
        raise Invalid("Checked repair needs a read-only request and ready local models.")
    text = coding.request(task, contract)
    cancel = options["cancel"]
    compare = mode == "compare-repair"
    with lock or nullcontext():
        started = time.monotonic()
        old, current, answer, reason = plan(
            task, text, contract, engine, cancel, progress, study=bool(batch)
        )
        elapsed = round(1000 * (time.monotonic() - started))
    provider = baseline = None

    def invoke(variant):
        check_stop(cancel)
        with coding.empty_project() as root:
            return hybrid._provider(text, options | {"directory": root}, None, variant)

    if current["final"] == "codex" or (batch and old["final"] == "codex"):
        progress("Measuring the independent read-only handoff…")
        provider = invoke("route-codex")
        if not codex._measured(provider) or not provider["answer"].strip():
            provider["error"] = provider["error"] or "Incomplete Codex handoff."
            return provider
        if current["final"] == "codex":
            elapsed += provider["run"]["duration_ms"]
            answer = checks.clean_answer(provider["answer"], contract["language"])
    if compare:
        progress("Measuring a fresh Codex baseline…")
        baseline = invoke("route-baseline")
        if not codex._measured(baseline) or not baseline["answer"].strip():
            baseline["error"] = baseline["error"] or "Incomplete Codex baseline."
            return baseline

    # Routing has ended. Only here can the scoring cases and control be consulted.
    def score(code):
        return checks.passes(code, contract, extended=True) and (
            hidden is None or checks.passes(code, hidden, extended=True)
        )

    def metrics(path, code):
        remote = provider["run"] if path["final"] == "codex" else None
        attempts = path["attempts"]
        return path | {
            "local_input": sum(a["input"] for a in attempts),
            "local_output": sum(a["output"] for a in attempts)
            if all(a["output"] is not None for a in attempts)
            else None,
            "provider_id": remote["id"] if remote else None,
            "provider_tokens": remote["total_tokens"] if remote else 0,
            "correct": score(code),
        }

    row = metrics(current, answer)
    if not row["correct"]:
        reason += " Final validation failed."
    base = baseline["run"] if baseline else None
    row.update(
        id=str(uuid.uuid4()),
        timestamp=now(),
        source=options["source"],
        batch=batch,
        task=index,
        policy=mode,
        reason=reason,
        baseline_id=base["id"] if base else None,
        baseline_tokens=base["total_tokens"] if base else None,
        baseline_correct=score(checks.clean_answer(baseline["answer"], contract["language"]))
        if base
        else None,
        duration_ms=elapsed,
    )
    result = {"routing": row, "answer": answer, "error": None}
    if current["final"] == "codex":
        result["run"] = provider["run"]
    if base:
        result.update(
            baseline=baseline, comparison=codex.savings(row["baseline_tokens"], row["provider_tokens"])
        )
    paired = None
    if batch:
        original = checks.clean_answer(provider["answer"], contract["language"]) if provider else answer
        paired = metrics(old, original) | {
            "checks": len(contract["cases"]),
            "hidden": len(hidden["cases"]),
            "revision": "unseen",
        }
    return hybrid.save_result(result, family or contract["language"], current["initial"], paired, True)
