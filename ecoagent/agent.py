"""Meter the complete route, including both attempts and verification."""

import re
import time
import uuid

from .arithmetic import calculate, final_number, literal_result
from .energy import carbon, corrected
from .routing import exceeded, plan
from .settings import clean, now, redact, validate


def verify(answer, kind, numeric=False):
    text = answer.strip()
    if not text or re.search(
        r"\b(not sure|cannot determine|do not know|don't know|insufficient (information|context)|unable to answer|cannot answer)\b",
        text,
        re.IGNORECASE,
    ):
        return "Uncertain or empty answer"
    if kind == "choice" and not re.fullmatch(r"\(?[A-D](?:[.)][^\n]*)?", text, re.IGNORECASE):
        return "Unexpected choice format"
    if numeric and not re.search(r"\d", text):
        return "Numeric answer missing"
    if re.search(r"(.{12,60})\1\1", text):
        return "Repeated text"
    return None


def grounded(answer, query, context, hits):
    span = answer.casefold().strip(".! ")
    text = context or "\n".join(d["title"] + ": " + d["text"] for d in hits)
    return bool(span and span in text.casefold() and span not in query.casefold())


def weakness(attempt, profile):
    if attempt["weak"]:
        return attempt["weak"]
    threshold = profile.get("complexity", {}).get("threshold")
    if attempt.get("fact") and attempt.get("confidence", 0) < (threshold or 0.95):
        return "Low factual answer confidence"
    if attempt["route"] == "rag" and threshold is not None:
        if not attempt.get("grounded"):
            return "No independent answer span in the evidence"
        if attempt.get("confidence", 0) < threshold:
            return "Low extraction confidence"
    return None


def probe_limit(first, retry, budget, profile):
    """Keep enough token budget for a verified second attempt."""
    limit = profile.get("complexity", {}).get("probeCap")
    if not limit or not (first.get("extract") or first.get("fact")) or not retry:
        return None
    space = min(budget["maxOutput"], budget["tokens"] - first["input"] - retry["input"])
    return min(limit, space - retry["expected"]) if space > retry["expected"] else None


def retry_allowed(candidate, usage, tokens, out, b):
    if candidate is None or usage["joules"] is None:
        return False
    expected = max(1, candidate["expected"])
    j = usage["joules"] + candidate["estimate"]["joules"]
    return out + expected <= b["maxOutput"] and not exceeded(
        b,
        tokens=tokens + candidate["input"] + expected,
        latency=usage["ms"] + candidate["estimate"]["ms"],
        joules=j,
        carbon=carbon(j, b["intensity"]),
    )


def base_row(req, version):
    return dict(id=str(uuid.uuid4()), timestamp=now(), **req, routerVersion=version, attempts=[])


def infer(
    runtime,
    body,
    *,
    profile=None,
    version="local",
    check=True,
    signal=None,
    emit=None,
    remaining=None,
    exam=None,
    reasoning=False,
    optimized=False,
    index=None,
):
    engine = runtime.engine
    with runtime.meter.start() as window:
        req = validate(body)
        b = req["budget"]
        row = base_row(req, version)
        t = time.perf_counter()
        info, selected, retry, sequences = plan(
            req,
            engine,
            runtime.index if index is None else index,
            profile or {},
            exam,
            reasoning,
            optimized,
        )
        row.update(info, routingMs=(time.perf_counter() - t) * 1000)
        last = -1

        def stop():
            nonlocal last
            if signal and signal.is_set():
                return "cancelled"
            stamp = time.perf_counter()
            if stamp - last < 0.008:
                return None
            last = stamp
            usage = window.read(runtime.idle)
            j = usage["joules"]
            if j is None:
                j = (usage["cpuJ"] or 0) + (usage["gpuJ"] or 0)
            if remaining is not None and usage["grossJ"] is not None and usage["grossJ"] > remaining:
                return "session"
            limits = exceeded(b, latency=usage["ms"], joules=j, carbon=carbon(j, b["intensity"]))
            return limits[0] if limits else None

        answer, reason = "", "budget"
        inputs = outputs = 0
        projected = 0
        current = selected
        while current:
            probe = probe_limit(current, retry, b, profile or {}) if check else None
            cap = min(
                probe or current["outputCap"],
                b["maxOutput"] - outputs,
                b["tokens"] - inputs - outputs - current["input"],
            )
            row.update(
                {k: current[k] for k in ("route", "model", "input", "saved", "quality", "estimate")},
                outputCap=cap,
            )
            if emit:
                emit("plan", {k: row[k] for k in ("route", "model", "why", "kind", "candidates")})
            last = -1
            fmt = (
                "expression"
                if current["calculator"]
                else "extract"
                if current.get("extract") or current.get("fact")
                else None
                if current["arithmetic"]
                else "choice"
                if exam == "choice"
                else "number"
                if exam == "reasoning" and not reasoning
                else None
            )
            answer, n, reason, *extra = engine.generate(
                row["model"], sequences[row["route"]], cap, stop, fmt
            )
            inputs += current["input"]
            outputs += n
            projected += current["estimate"]["joules"]
            answer = clean(answer)
            calculation = {}
            if current["arithmetic"]:
                operation = "expression" if current["calculator"] else "working"
                if exam:
                    calculation[operation] = answer
                result = calculate(answer) if current["calculator"] else final_number(answer)
                if reason == "eos" and result is not None:
                    answer = result
                elif current["calculator"] or exam:
                    answer = "Invalid numeric response"
            weak = verify(
                answer,
                row["kind"],
                exam == "reasoning"
                if exam
                else row["kind"] == "reasoning" and bool(re.search(r"\d", req["query"])),
            )
            if current.get("fact"):
                calculation.update(fact=True, confidence=extra[0] if extra else 0.0)
                if answer.casefold().strip(".! ") in ("yes", "no"):
                    weak = "Expected a specific fact"
            elif fmt == "extract":
                calculation.update(
                    confidence=extra[0] if extra else 0.0,
                    grounded=grounded(answer, req["query"], req["context"], row["hits"]),
                )
            if current.get("simpleRoute") == "compress" and answer != literal_result(req["query"]):
                weak = "Calculation disagrees with the explicit operation"
            row["attempts"].append(
                {
                    "route": row["route"],
                    "model": row["model"],
                    "input": current["input"],
                    "output": n,
                    "reason": reason,
                    "weak": weak,
                    **calculation,
                }
            )
            if req["policy"] == "eco":
                weak = weakness(row["attempts"][-1], profile or {})
            if probe and reason == "output":
                weak = "Short extraction exceeded its reserved output"
            row["attempts"][-1]["weak"] = weak
            can_retry = reason == "eos" or (probe and reason == "output")
            if weak and check and retry and can_retry and not (signal and signal.is_set()):
                usage = window.read(runtime.idle)
                if retry_allowed(retry, usage, inputs + outputs, outputs, b):
                    row.update(
                        escalation=weak,
                        why=row["why"] + " Verification triggered one larger-model retry.",
                    )
                    current, retry = retry, None
                    continue
                row["warning"] = "Weak answer. The remaining verified budget does not cover a retry."
            if weak:
                row.setdefault("warning", weak + ". Check the answer before using it.")
            if not row["hits"] and not req["context"] and (row["needsDocuments"] or current["rag"]):
                row.setdefault("warning", "No supporting passage matched the question.")
            if not exam:
                answer = redact(answer)
            if not exam and reason == "eos" and answer and emit:
                emit("text", answer)
            break
    usage = corrected(window.result, runtime.idle)
    co2 = carbon(usage["joules"], b["intensity"])
    violations = exceeded(
        b, latency=usage["ms"], joules=usage["joules"], carbon=co2, tokens=inputs + outputs
    )
    status = (
        "rejected"
        if not selected
        else "cancelled"
        if reason == "cancelled"
        else "limited"
        if violations or reason != "eos"
        else "completed"
    )
    large = next((c for c in row["candidates"] if c["route"] == "large"), None)
    savings = 100 * (1 - projected / large["estimate"]["joules"]) if large and selected else None
    return (
        row
        | usage
        | {
            "answer": answer,
            "reason": reason,
            "status": status,
            "violations": violations,
            "carbon": co2,
            "carbonUnit": "mg CO2",
            "verified": usage["joules"] is not None,
            "input": inputs,
            "output": outputs,
            "tokens": inputs + outputs,
            "estimatedSavingPct": savings,
        }
    )
