"""Small, auditable estimates for the two local models. No prompt or answer storage."""

import json
from collections import defaultdict

from .settings import ROOT, load

LOCAL = ("small", "large")
WINDOW = 30
MINIMUM = 5
TARGET = 0.80
VERSION = 1
FAMILIES = {
    "fact": "Short facts",
    "syntax": "Language basics",
    "literal": "Checked Python",
    "trace": "Other Python",
    "source": "Source lookups",
    "math": "Arithmetic",
    "reason": "Other reasoning",
    "tools": "Codex required",
}


def cases(suite):
    return load(ROOT / "data" / f"codex-{suite}.json")


def history(db):
    """Latest calibration and up to 30 most recent scored observations per cell."""
    # Older databases lack prompt features. The nine original case positions are stable.
    legacy = ("fact", "syntax", "syntax", "source", "source", "literal", "literal", "tools", "tools")
    seen = set()
    cells = defaultdict(list)
    prior = custom = 0
    for row in db.execute("""
        SELECT r.task,r.batch,r.final,r.correct,r.attempts,a.family
        FROM codex_routes r LEFT JOIN codex_adaptive a ON r.id=a.route_id
        WHERE r.correct IS NOT NULL AND r.baseline_correct IS NOT NULL
        AND (r.batch IS NULL OR r.policy='compare-route') ORDER BY r.rowid DESC
    """):
        family = row["family"]
        if row["batch"]:
            task = row["task"]
            if not task or not 1 <= task <= len(legacy) or task in seen:
                continue
            seen.add(task)
            family = family or legacy[task - 1]
        if family not in FAMILIES or family == "tools":
            continue
        used = False
        for attempt in json.loads(row["attempts"]):
            key = attempt["model"]
            if key not in LOCAL or attempt["issue"] in ("Local model unavailable", "Context limit"):
                continue
            bucket = cells[family, key]
            if len(bucket) < WINDOW:
                success = row["final"] == key and row["correct"] and not attempt["issue"]
                bucket.append(bool(attempt.get("passed", success)))
                used = True
        if used:
            if row["batch"]:
                prior += 1
            else:
                custom += 1

    record = db.execute("SELECT timestamp, results FROM codex_calibration WHERE id=1").fetchone()
    calibration = json.loads(record["results"]) if record else []
    for item in calibration:
        for key in LOCAL:
            bucket = cells[item["family"], key]
            if len(bucket) < WINDOW:
                bucket.append(item[key]["passed"])

    stats = {}
    for (family, key), values in cells.items():
        n, wins = len(values), sum(values)
        # Beta(1,1) smoothing prevents perfect scores from one or two observations.
        stats.setdefault(family, {})[key] = {"n": n, "wins": wins, "estimate": (wins + 1) / (n + 2)}
    return {
        "version": VERSION,
        "minimum": MINIMUM,
        "target": TARGET,
        "window": WINDOW,
        "cells": stats,
        "calibration": len(calibration),
        "calibrated_at": record["timestamp"] if record else None,
        "prior": prior,
        "custom": custom,
    }


def choose(default, reason, family, profile, restricted=False):
    """Historical performance can change the first attempt, never the capability gate."""
    if default == "codex":
        return default, reason
    stats = profile["cells"].get(family, {})
    eligible = {k: v for k, v in stats.items() if v["n"] >= profile.get("minimum", MINIMUM)}
    if not eligible:
        return default, reason + " Limited history. Using the fixed policy."
    evidence = ", ".join(
        f"{'0.6B' if key == 'small' else '4B'} {v['wins']}/{v['n']}"
        for key, v in sorted(eligible.items(), reverse=True)
    )
    why = f"{FAMILIES[family]} · accepted and correct in prior attempts · {evidence}. "
    reliable = {k for k, v in eligible.items() if v["estimate"] >= profile.get("target", TARGET)}
    checked = family in ("math", "literal")
    if "small" in reliable and (default == "small" or checked):
        return "small", why + "The small model meets the reliability target."
    if "large" in reliable:
        return "large", why + "The larger local model meets the reliability target."
    if default not in eligible:
        return default, why + "Limited history for the default model."
    if default == "small" and "large" not in eligible:
        return "large", why + "Try the larger model after weak small-model results."
    if restricted or checked:
        return "large", why + "Keep local verification before any escalation."
    return "codex", why + "Local performance fell below the reliability target."
