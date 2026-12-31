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


def export_study(batch):
    """One row per task. Provider input and output are looked up by the recorded call IDs."""
    stream = io.StringIO(newline="")
    writer = None
    with closing(codex._database()) as db:
        db.execute("BEGIN")
        records = db.execute(
            ROUTE_QUERY
            + " WHERE r.batch=? AND r.policy IN ('compare-verified','compare-coding','compare-repair') ORDER BY r.task",
            (batch,),
        ).fetchall()
        if not records:
            raise Invalid("No verified or coding study found for that batch.")
        repair = records[0]["policy"] == "compare-repair"
        coding = repair or records[0]["policy"] == "compare-coding"
        prior, current = ("phase6", "phase7") if coding else ("phase5", "phase6")
        if repair:
            prior, current = "phase7", "phase8"
        cases = (
            coding_labels(True) if repair else coding_labels() if coding else adaptive.cases("verified")
        )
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
                        r["provider_id"] and r["provider_id"] != old["provider_id"]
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
                    data["phase8_attempt_metrics"] = json.dumps(r["attempts"], separators=(",", ":"))
                    data["phase8_saved_vs_phase7"] = old["provider_tokens"] - r["provider_tokens"]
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


def published(coding=False, repair=False):
    """Serve the checked-in CSV read-only, separate from usage totals and learned outcomes."""
    try:
        coding = coding or repair
        path = REPAIR if repair else CODING if coding else PUBLISHED
        prior, current = ("phase6_", "phase7_") if coding else ("phase5_", "phase6_")
        if repair:
            prior, current = "phase7_", "phase8_"
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1024 * 1024:
            return None
        rows = []
        with path.open(encoding="utf-8-sig", newline="") as fp:
            for i, record in enumerate(csv.DictReader(fp), 1):
                if int(record["task"]) != i:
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
                    rows[-1]["policy"] = "compare-repair" if repair else "compare-coding"
                    rows[-1]["duration_ms"] = int(record["route_ms"])
                    if repair:
                        attempts = json.loads(record["phase8_attempt_metrics"])
                        if [a["model"] for a in attempts] != record["phase8_attempts"].split():
                            return None
                        for field in ("input", "output"):
                            if sum(a[field] for a in attempts) != int(record["phase8_local_" + field]):
                                return None
                        rows[-1]["attempts"] = attempts
                    else:
                        for attempt in rows[-1]["attempts"]:
                            for field in ("input", "output", "ms"):
                                attempt[field] = int(record[f"phase7_{attempt['model']}_{field}"])
                    rows[-1]["previous"].update(
                        checks=int(record["checks"]),
                        hidden=int(record["hidden"]),
                        revision=record["revision"],
                    )
        cases = (
            coding_labels(True) if repair else coding_labels() if coding else adaptive.cases("verified")
        )
        if not rows or len(rows) != len(cases):
            return None
        return {
            "id": "published-repair" if repair else "published-coding" if coding else "published",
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
