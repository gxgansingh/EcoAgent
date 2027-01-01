"""Portable verified and coding reports, kept separate from local routing history."""

import csv
import io
import json
from contextlib import closing

from . import adaptive, codex
from .hybrid import ROUTE_QUERY, _decode, _paired_summary, coding_labels, study_group, summarize
from .settings import ROOT, Invalid

PUBLISHED = ROOT / "docs" / "CODEX-VERIFIED.csv"
CODING = ROOT / "docs" / "CODEX-CODING.csv"
REPAIR = ROOT / "docs" / "CODEX-REPAIR.csv"
REFINE = ROOT / "docs" / "CODEX-REFINE.csv"
REGRESSIONS = ROOT / "docs" / "CODEX-REFINE-REGRESSIONS.csv"


def regression_report():
    """Keep the local replay distinct from unseen scores, histories and call totals."""
    try:
        if any(p.is_symlink() or p.stat().st_size > 1024 * 1024 for p in (REGRESSIONS, REPAIR)):
            return []
        with REPAIR.open(encoding="utf-8-sig", newline="") as fp:
            misses = [
                (int(r["task"]), r["name"]) for r in csv.DictReader(fp) if r["phase8_correct"] == "0"
            ]
        with REGRESSIONS.open(encoding="utf-8-sig", newline="") as fp:
            rows = [
                {
                    "task": int(r["task"]),
                    "name": r["name"],
                    "model": r["local_answer"],
                    "checks": int(r["routing_cases"]),
                    "hidden": int(r["reserved_cases"]),
                    "correct": int(r["phase9_correct"]),
                    "calls": int(r["provider_calls"]),
                }
                for r in csv.DictReader(fp)
            ]
        if [(r["task"], r["name"]) for r in rows] != misses:
            return []
        return rows
    except (OSError, KeyError, TypeError, ValueError, csv.Error):
        return []


def _consistent_counts(record):
    for prefix in ("baseline_", "phase8_", "phase9_"):
        prompt, cached, output, total = (
            int(record[prefix + name]) for name in ("input", "cached_input", "output", "total")
        )
        if (
            not 0 <= cached <= prompt
            or output < 0
            or total != prompt + output
            or record[prefix + "correct"] not in ("0", "1")
        ):
            return False
        if prefix == "baseline_":
            if not total:
                return False
        elif (
            bool(total) != (record[prefix + "final"] == "codex")
            or int(record[prefix + "saved"]) != int(record["baseline_total"]) - total
        ):
            return False
    return int(record["phase9_saved_vs_phase8"]) == int(record["phase8_total"]) - int(
        record["phase9_total"]
    )


def export_study(batch):
    """One row per task. Provider input and output are looked up by the recorded call IDs."""
    stream = io.StringIO(newline="")
    writer = None
    with closing(codex._database()) as db:
        db.execute("BEGIN")
        records = db.execute(
            ROUTE_QUERY
            + " WHERE r.batch=? AND r.policy IN ('compare-verified','compare-coding','compare-repair','compare-refine') ORDER BY r.task",
            (batch,),
        ).fetchall()
        if not records:
            raise Invalid("No verified or coding study found for that batch.")
        refine = records[0]["policy"] == "compare-refine"
        repair = refine or records[0]["policy"] == "compare-repair"
        coding = repair or records[0]["policy"] == "compare-coding"
        prior, current = ("phase6", "phase7") if coding else ("phase5", "phase6")
        if refine:
            prior, current = "phase8", "phase9"
        elif repair:
            prior, current = "phase7", "phase8"
        cases = coding_labels(repair, refine=refine) if coding else adaptive.cases("verified")
        recorded = set()
        for record in records:
            r = _decode(record)
            name, query, _ = cases[r["task"] - 1]
            data = {
                "task": r["task"],
                "name": name,
                "group": r["family"] if coding else study_group(query, r["family"]),
                "timestamp": r["timestamp"],
            }
            if coding:
                data.update(
                    revision=r["previous"].get("revision", "pilot"),
                    checks=r["previous"]["checks"],
                    hidden=r["previous"]["hidden"],
                    route_ms=r["duration_ms"],
                )
                for model in ("small", "large"):
                    attempts = [a for a in r["attempts"] if a["model"] == model]
                    for field in ("input", "output", "ms"):
                        data[f"{current}_{model}_{field}"] = sum(a[field] for a in attempts)
                if repair:
                    old = r["previous"]
                    # Both policies may share the same fallback, never the control.
                    ids = {r["baseline_id"]}
                    if not r["baseline_id"] or (
                        r["provider_id"]
                        and (old["provider_id"] or not refine)
                        and r["provider_id"] != old["provider_id"]
                    ):
                        raise Invalid("Inconsistent repair provider references.")
                    for plan in (old, r):
                        provider = plan["provider_id"]
                        if bool(provider) != (plan["final"] == "codex") or provider == r["baseline_id"]:
                            raise Invalid("A control cannot be used as a fallback.")
                        if provider:
                            ids.add(provider)
                    if ids & recorded:
                        raise Invalid("Reused provider ID across tasks.")
                    recorded.update(ids)
                    data[current + "_attempt_metrics"] = json.dumps(r["attempts"], separators=(",", ":"))
                    data[current + "_saved_vs_" + prior] = old["provider_tokens"] - r["provider_tokens"]
                elif (
                    r["previous"]["provider_id"] != r["baseline_id"]
                    or r["provider_id"] == r["baseline_id"]
                    or r["previous"]["correct"] != r["baseline_correct"]
                    or r["baseline_id"] in recorded
                    or r["provider_id"] in recorded
                ):
                    raise Invalid("Inconsistent provider IDs in coding study.")
                recorded.add(r["baseline_id"])
                if r["provider_id"]:
                    recorded.add(r["provider_id"])
            for key, plan in (("baseline", None), (prior, r["previous"]), (current, r)):
                run_id = plan["provider_id"] if plan else r["baseline_id"]
                total = plan["provider_tokens"] if plan else r["baseline_tokens"]
                prompt, cached, output, duration = 0, 0, 0, 0
                if run_id:
                    call = db.execute(
                        """SELECT input_tokens, cached_input_tokens, output_tokens, duration_ms
                        FROM codex_runs WHERE id=? AND status='completed' AND sandbox='read-only'
                        AND turns=reported_turns AND turns>0""",
                        (run_id,),
                    ).fetchone()
                    if not call:
                        raise Invalid("A provider counter is missing from this study.")
                    prompt, cached, output, duration = call
                if prompt + output != total:
                    raise Invalid("Inconsistent provider counters.")
                data[key + "_input"] = prompt
                data[key + "_cached_input"] = cached
                data[key + "_output"] = output
                data[key + "_total"] = total
                if coding:
                    data[key + "_provider_ms"] = duration
                data[key + "_correct"] = int(plan["correct"] if plan else r["baseline_correct"])
                if plan:
                    for field in ("initial", "final", "local_input", "local_output"):
                        data[key + "_" + field] = plan[field]
                    data[key + "_attempts"] = " ".join(a["model"] for a in plan["attempts"])
                    data[key + "_issues"] = "|".join(a["issue"] or "" for a in plan["attempts"])
                    data[key + "_saved"] = r["baseline_tokens"] - total
            data["decision"] = r["reason"]
            if writer is None:
                writer = csv.DictWriter(stream, fieldnames=list(data), lineterminator="\n")
                writer.writeheader()
            writer.writerow(data)
    return stream.getvalue()


def _read_policy(record, prefix):
    models = record[prefix + "attempts"].split()
    issues = record[prefix + "issues"].split("|")
    return {
        "initial": record[prefix + "initial"],
        "final": record[prefix + "final"],
        "attempts": [{"model": k, "issue": issue or None} for k, issue in zip(models, issues)],
        "correct": int(record[prefix + "correct"]),
        "local_input": int(record[prefix + "local_input"]),
        "local_output": int(record[prefix + "local_output"]),
        "provider_tokens": int(record[prefix + "total"]),
    }


def published(coding=False, repair=False, refine=False):
    """Serve the checked-in CSV read-only, separate from usage totals and learned outcomes."""
    try:
        repair = repair or refine
        coding = coding or repair
        path = REFINE if refine else REPAIR if repair else CODING if coding else PUBLISHED
        prior, current = ("phase6_", "phase7_") if coding else ("phase5_", "phase6_")
        if refine:
            prior, current = "phase8_", "phase9_"
        elif repair:
            prior, current = "phase7_", "phase8_"
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1024 * 1024:
            return None
        rows = []
        with path.open(encoding="utf-8-sig", newline="") as fp:
            for i, record in enumerate(csv.DictReader(fp), 1):
                if int(record["task"]) != i or (refine and not _consistent_counts(record)):
                    return None
                rows.append(
                    {
                        "task": i,
                        "label": record["name"],
                        "timestamp": record["timestamp"],
                        "group": record["group"],
                        "reason": record["decision"],
                        "baseline_tokens": int(record["baseline_total"]),
                        "baseline_correct": int(record["baseline_correct"]),
                        "previous": _read_policy(record, prior),
                        **_read_policy(record, current),
                    }
                )
                if coding:
                    rows[-1]["policy"] = (
                        "compare-refine" if refine else "compare-repair" if repair else "compare-coding"
                    )
                    rows[-1]["duration_ms"] = int(record["route_ms"])
                    if repair:
                        attempts = json.loads(record[current + "attempt_metrics"])
                        if [a["model"] for a in attempts] != record[current + "attempts"].split():
                            return None
                        for field in ("input", "output"):
                            if sum(a[field] for a in attempts) != int(
                                record[current + "local_" + field]
                            ):
                                return None
                        rows[-1]["attempts"] = attempts
                        if refine:
                            previous = rows[-1]["previous"]
                            shared = [a for a in attempts if not a.get("refine")]
                            if [a["model"] for a in shared] != [
                                a["model"] for a in previous["attempts"]
                            ]:
                                return None
                            for a, old in zip(shared, previous["attempts"]):
                                old.update(a | {"issue": old["issue"]})
                            if any(
                                sum(a[k] for a in shared) != previous["local_" + k]
                                for k in ("input", "output")
                            ):
                                return None
                    else:
                        for attempt in rows[-1]["attempts"]:
                            for field in ("input", "output", "ms"):
                                attempt[field] = int(record[f"phase7_{attempt['model']}_{field}"])
                    rows[-1]["previous"].update(
                        checks=int(record["checks"]),
                        hidden=int(record["hidden"]),
                        revision=record["revision"],
                    )
        cases = coding_labels(repair, refine=refine) if coding else adaptive.cases("verified")
        if (
            not rows
            or len(rows) != len(cases)
            or (refine and any(r["label"] != c[0] for r, c in zip(rows, cases)))
        ):
            return None
        return {
            "id": "published-refine"
            if refine
            else "published-repair"
            if repair
            else "published-coding"
            if coding
            else "published",
            "refine": refine,
            "repair": repair,
            "coding": coding,
            "published": True,
            "timestamp": rows[0]["timestamp"],
            "size": len(rows),
            "rows": rows,
            "summary": summarize(rows),
            **_paired_summary(rows),
        }
    except (KeyError, ValueError, TypeError, OSError, csv.Error, AttributeError):
        return None
