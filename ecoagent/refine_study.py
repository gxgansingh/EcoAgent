"""Phase 9 held-out operations and service desk tasks."""

import random
import re

from . import adaptive, checks, coding, hybrid, repair_study
from .settings import ROOT, Invalid, fingerprint, load

SCHEMA = {
    "teams": {"team": "INTEGER", "zone": "TEXT", "enabled": "INTEGER", "target": "INTEGER"},
    "tickets": {
        "ticket": "INTEGER",
        "team": "INTEGER",
        "channel": "TEXT",
        "severity": "INTEGER",
        "minutes": "INTEGER",
        "state": "TEXT",
        "opened": "TEXT",
    },
    "events": {
        "event": "INTEGER",
        "ticket": "INTEGER",
        "worker": "INTEGER",
        "kind": "TEXT",
        "effort": "INTEGER",
    },
}
GROUPS = ("py-ops", "py-logs", "py-series", "sql-queue", "sql-service", "sql-analysis")


def fixtures(seed, n):
    rng = random.Random(seed)
    pick = rng.choice
    teams = n // 4
    tables = {k: [] for k in SCHEMA}
    for i in range(1, teams + 1):
        tables["teams"].append(
            [i, pick(("central", "west", "east", None)), pick((0, 1, 1)), pick((10, 30, 60, 90))]
        )
    for i in range(1, n + 1):
        tables["tickets"].append(
            [
                i,
                rng.randint(1, teams + 1),
                pick(("chat", "phone", "web", "mail")),
                rng.randint(1, 4),
                pick((0, 5, 10, 15, 30, 45, 60, 60, 90, 120)),
                pick(("open", "open", "done", "paused")),
                f"2026-06-{rng.randint(1, 6):02}",
            ]
        )
    for i in range(1, n + n // 2 + 1):
        tables["events"].append(
            [
                i,
                rng.randint(1, n + 2),
                rng.randint(1, 5),
                pick(("note", "reply", "close", "assign")),
                pick((None, 0, 5, 10, 15, 15, 25, 30, 60)),
            ]
        )
    for rows in tables.values():
        rng.shuffle(rows)
    return tables


def labels():
    return [*load(ROOT / "data/refine-python.json"), *load(ROOT / "data/refine-sql.json")]


def tasks():
    known = {q for _, q, _ in hybrid.coding_labels()}
    known.update(
        q for s in ("routing", "holdout", "verified", "calibration") for _, q, _ in adaptive.cases(s)
    )
    known.update(q for _, q, _ in repair_study.labels())
    seen = {" ".join(q.lower().split()) for q in known}
    data = [fixtures(9567 + i, n) for i, n in enumerate((0, 6, 11, 19, 23, 30, 4, 8, 16, 22, 25, 33))]
    cases = []
    for i, (label, task, source) in enumerate(labels()):
        key = " ".join(task.lower().split())
        if key in seen:
            raise Invalid("A Phase 9 prompt repeats an earlier task.")
        seen.add(key)
        contract = {"language": "python"}
        if isinstance(source, str):
            names = set(re.findall(r"\b(?:FROM|JOIN)\s+(\w+)", source, re.IGNORECASE))
            schema = {name: columns for name, columns in SCHEMA.items() if name in names}
            contract = {"language": "sqlite", "schema": schema}
            samples = [{k: tables[k] for k in schema} for tables in data]
            source = [[tables, checks.query(source, schema, tables)] for tables in samples]
        if len({fingerprint(x) for x, _ in source}) != len(source):
            raise Invalid(f"Repeated fixture in {label}.")
        half = len(source) // 2
        public = checks.validate(contract | {"cases": source[:half]})
        hidden = checks.validate(contract | {"cases": source[half:]})
        coding.request(task, public)
        cases.append((label, task, GROUPS[i // 24], public, hidden))
    return cases
