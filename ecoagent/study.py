"""Portable verified and coding reports, kept separate from local routing history."""

import csv
import io
from contextlib import closing

from . import adaptive, codex
from .hybrid import ROUTE_QUERY, _decode, _paired_summary, coding_labels, study_group, summarize
from .settings import ROOT, Invalid

PUBLISHED = ROOT / "docs" / "CODEX-VERIFIED.csv"
CODING = ROOT / "docs" / "CODEX-CODING.csv"


def export_study(batch):
    """One row per task. Provider input and output are looked up by the recorded call IDs."""
    stream = io.StringIO(newline="")
    writer = None
    with closing(codex._database()) as db:
        db.execute("BEGIN")
        records = db.execute(
            ROUTE_QUERY
            + " WHERE r.batch=? AND r.policy IN ('compare-verified','compare-coding') ORDER BY r.task",
            (batch,),
        ).fetchall()
        if not records:
            raise Invalid("No verified or coding study found for that batch.")
        coding = records[0]["policy"] == "compare-coding"
        prior, current = ("phase6", "phase7") if coding else ("phase5", "phase6")
        cases = coding_labels() if coding else adaptive.cases("verified")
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
                        data[f"phase7_{model}_{field}"] = sum(a[field] for a in attempts)
                if (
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


def published(coding=False):
    """Serve the checked-in CSV read-only, separate from usage totals and learned outcomes."""
    try:
        path = CODING if coding else PUBLISHED
        prior, current = ("phase6_", "phase7_") if coding else ("phase5_", "phase6_")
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
                    rows[-1]["policy"] = "compare-coding"
                    rows[-1]["duration_ms"] = int(record["route_ms"])
                    for attempt in rows[-1]["attempts"]:
                        for field in ("input", "output", "ms"):
                            attempt[field] = int(record[f"phase7_{attempt['model']}_{field}"])
                    rows[-1]["previous"].update(
                        checks=int(record["checks"]),
                        hidden=int(record["hidden"]),
                        revision=record["revision"],
                    )
        if not rows or len(rows) != len(coding_labels() if coding else adaptive.cases("verified")):
            return None
        return {
            "id": "published-coding" if coding else "published",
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
