"""Phase 9. Verify bounded sequences, enforce exact categories and retry analytic queries."""

import ast
import re
import time
import uuid
from contextlib import nullcontext

from . import checks, codex, coding, hybrid, repair, sequence_checks
from .codebase import check_stop
from .settings import Invalid, now


def category_contract(task, contract):
    if (
        contract["language"] != "python"
        or not re.search(r"\b(allowlist|one of|if it is|allowed|any of|either)\b", task, re.IGNORECASE)
        or re.search(r"\b(contains?|substring|prefix|suffix|starts?|ends?)\b", task, re.IGNORECASE)
    ):
        return False
    return all(
        len(x) == 1 and type(next(iter(x.values()))) is str and type(y) is bool
        for x, y in contract["cases"]
    )


def substring_test(code):
    try:
        tree = ast.parse(code, mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        return False
    return any(
        isinstance(n, ast.Compare)
        and isinstance(n.ops[0], (ast.In, ast.NotIn))
        and any(isinstance(v, ast.Constant) and type(v.value) is str for v in (n.left, n.comparators[0]))
        for n in ast.walk(tree)
    )


def exact_match(task, code, contract):
    """Repair only a disjunction of literal substring tests on the same input."""
    root = ast.parse(code, mode="eval").body
    if not isinstance(root, ast.BoolOp) or not isinstance(root.op, ast.Or):
        return None
    name = next(iter(contract["cases"][0][0]))
    labels = []
    for node in root.values:
        if not (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.left, ast.Constant)
            and type(node.left.value) is str
        ):
            return None
        label = node.left.value
        if not re.fullmatch(r"[\w-]+", label) or not re.search(
            r"(?<!\w)" + re.escape(label) + r"(?!\w)", task, re.IGNORECASE
        ):
            return None
        subject = node.comparators[0]
        while (
            isinstance(subject, ast.Call)
            and isinstance(subject.func, ast.Attribute)
            and subject.func.attr in ("strip", "lower", "upper")
            and not subject.args
            and not subject.keywords
        ):
            subject = subject.func.value
        if not isinstance(subject, ast.Name) or subject.id != name:
            return None
        labels.append(label)
    if re.search(r"\b(trim\w*|strip\w*|whitespace)\b", task, re.IGNORECASE):
        name += ".strip()"
    if re.search(r"\b(lower\w*|case.insensitive|normalize case|ignore case)\b", task, re.IGNORECASE):
        name += ".lower()"
        labels = [v.lower() for v in labels]
    return f"{name} in {tuple(labels)!r}"


def guidance(task, contract):
    if contract["language"] == "sqlite":
        if re.search(r"\b(running|cumulative|so far|through the current)\b", task, re.IGNORECASE):
            return (
                "Keep one result per input row. Do not GROUP BY. Use a window aggregate like "
                "SUM(value) OVER (PARTITION BY group_key ORDER BY sort_key ROWS BETWEEN "
                "UNBOUNDED PRECEDING AND CURRENT ROW). Substitute the actual schema columns. "
                "Apply final output ordering separately."
            )
        if re.search(r"\b(previous|next|rank\w*|rolling|within each|position)\b", task, re.IGNORECASE):
            return (
                "Use a SQLite window function OVER (PARTITION BY ... ORDER BY ...) for per-row analytics. "
                "Use LAG or LEAD for neighbors. Preserve ties where required. Sort final rows separately."
            )
        return (
            "Verify join keys and group cardinality. Consider missing rows and NULLs before filtering. "
            "Use explicit columns, portable SQLite syntax and exact final ordering."
        )
    if category_contract(task, contract):
        return "Compare the entire normalized input against a tuple of permitted strings. Avoid substring matches."
    return (
        "Use a single Python expression. For paired sequences use zip. For adjacent values use "
        "zip(xs, xs[1:]). For extrema on empty sequences use default=. Check strict vs inclusive bounds."
    )


def plan(task, text, contract, engine, cancel, progress, *, study=False):
    _, old, original, reason = repair.plan(task, text, contract, engine, cancel, progress, study=study)
    attempts = [dict(a) for a in old["attempts"]]
    current = old | {"attempts": attempts}
    category = category_contract(task, contract)
    unsafe = category and substring_test(original)
    if not attempts or (old["final"] != "codex" and not unsafe):
        return old, current, original, reason, original
    if unsafe:
        current["final"] = "codex"
        candidate = exact_match(task, original, contract)
        if candidate and sequence_checks.passes(candidate, contract):
            current["final"] = old["final"] if old["final"] != "codex" else attempts[-1]["model"]
            attempts[-1]["issue"] = None
            return old, current, candidate, "Verified exact category membership.", original
        attempts[-1]["issue"] = "Ambiguous substring match"
    elif attempts[-1]["issue"] == "Functional check failed" and sequence_checks.passes(
        original, contract
    ):
        attempts[-1]["issue"] = None
        current["final"] = attempts[-1]["model"]
        return old, current, original, "Verified bounded sequence operations.", original
    if attempts[-1]["issue"] in ("Local model unavailable", "Context limit"):
        return old, current, original, reason, original

    check_stop(cancel)
    progress("Checking a targeted local revision…")
    code, entry = coding.draft("large", text + "\n" + guidance(task, contract), contract, engine, cancel)
    check_stop(cancel)
    if study and entry["issue"] in ("Local model unavailable", "Context limit"):
        raise Invalid("Missing local measurement. Resume after checking the models.")
    entry.update(repair=True, refine=True)
    attempts.append(entry)
    if category and substring_test(code):
        entry["issue"] = "Ambiguous substring match"
    elif entry["issue"] in (None, "Functional check failed") and sequence_checks.passes(code, contract):
        entry["issue"] = None
        current["final"] = "large"
        return old, current, code, "Targeted local revision passed all routing checks.", original
    return old, current, code, "Local refinement did not pass the checks.", original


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
        raise Invalid("Checked refinement needs a read-only request and ready local models.")
    text = coding.request(task, contract)
    cancel = options["cancel"]
    compare = mode == "compare-refine"
    with lock or nullcontext():
        started = time.monotonic()
        old, current, answer, reason, prior_answer = plan(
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
        return sequence_checks.passes(code, contract) and (
            hidden is None or sequence_checks.passes(code, hidden)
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
        original = (
            checks.clean_answer(provider["answer"], contract["language"])
            if old["final"] == "codex"
            else prior_answer
        )
        paired = metrics(old, original) | {
            "checks": len(contract["cases"]),
            "hidden": len(hidden["cases"]),
            "revision": "unseen",
        }
    return hybrid.save_result(result, family or contract["language"], current["initial"], paired, True)
