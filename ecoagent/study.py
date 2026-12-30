"""Portable Phase 6 reports. A published study never becomes local routing history."""

import csv
import io
from contextlib import closing

from . import adaptive, codex
from .hybrid import ROUTE_QUERY, _decode, _paired_summary, study_group, summarize
from .settings import ROOT, Invalid

PUBLISHED = ROOT / "docs" / "CODEX-VERIFIED.csv"


def export_study(batch):
    """One row per task. Provider input and output are looked up by the recorded call IDs."""
    stream = io.StringIO(newline="")
    writer = None
    cases = adaptive.cases("verified")
    with closing(codex._database()) as db:
        db.execute("BEGIN")
        records = db.execute(
            ROUTE_QUERY + " WHERE r.batch=? AND r.policy='compare-verified' ORDER BY r.task", (batch,)
        ).fetchall()
        if not records:
            raise Invalid("No verified study found for that batch.")
        for record in records:
            r = _decode(record)
            name, query, _ = cases[r["task"] - 1]
            data = {
                "task": r["task"],
                "name": name,
                "group": study_group(query, r["family"]),
                "timestamp": r["timestamp"],
            }
            for key, plan in (("baseline", None), ("phase5", r["previous"]), ("phase6", r)):
                run_id = plan["provider_id"] if plan else r["baseline_id"]
                total = plan["provider_tokens"] if plan else r["baseline_tokens"]
                prompt, cached, output = 0, 0, 0
                if run_id:
                    call = db.execute(
                        """SELECT input_tokens, cached_input_tokens, output_tokens
                        FROM codex_runs WHERE id=? AND status='completed' AND sandbox='read-only'
                        AND turns=reported_turns AND turns>0""",
                        (run_id,),
                    ).fetchone()
                    if not call:
                        raise Invalid("A provider counter is missing from this study.")
                    prompt, cached, output = call
                if prompt + output != total:
                    raise Invalid("Inconsistent provider counters.")
                data[key + "_input"] = prompt
                data[key + "_cached_input"] = cached
                data[key + "_output"] = output
                data[key + "_total"] = total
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


def published():
    """Serve the checked-in CSV read-only, separate from usage totals and learned outcomes."""
    try:
        if not PUBLISHED.is_file() or PUBLISHED.is_symlink() or PUBLISHED.stat().st_size > 1024 * 1024:
            return None
        rows = []
        with PUBLISHED.open(encoding="utf-8-sig", newline="") as fp:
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
                        "previous": _read_policy(record, "phase5_"),
                        **_read_policy(record, "phase6_"),
                    }
                )
        if not rows or len(rows) != len(adaptive.cases("verified")):
            return None
        return {
            "id": "published",
            "published": True,
            "timestamp": rows[0]["timestamp"],
            "size": len(rows),
            "rows": rows,
            "summary": summarize(rows),
            **_paired_summary(rows),
        }
    except (KeyError, ValueError, TypeError, OSError, csv.Error, AttributeError):
        return None
