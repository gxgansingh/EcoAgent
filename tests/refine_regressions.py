"""Replay the four recorded Phase 8 misses locally. No provider calls or history writes."""

import csv
import sys
import threading

from ecoagent import coding, refine, repair_study, sequence_checks, study
from ecoagent.inference import Engine


def regressions(engine):
    cases = repair_study.tasks()
    with study.REPAIR.open(encoding="utf-8-sig", newline="") as src:
        for record in csv.DictReader(src):
            if record["phase8_correct"] == "1":
                continue
            name, task, _, public, hidden = cases[int(record["task"]) - 1]
            if name != record["name"]:
                raise ValueError("The historical task order changed.")
            _, selected, answer, _, _ = refine.plan(
                task,
                coding.request(task, public),
                public,
                engine,
                threading.Event(),
                lambda _: None,
                study=True,
            )
            attempts = selected["attempts"]
            passed = selected["final"] != "codex" and all(
                sequence_checks.passes(answer, c) for c in (public, hidden)
            )
            yield {
                "task": record["task"],
                "name": name,
                "routing_cases": len(public["cases"]),
                "reserved_cases": len(hidden["cases"]),
                "phase8_correct": 0,
                "phase9_correct": int(passed),
                "local_answer": selected["final"] if selected["final"] != "codex" else "none",
                "drafts": len(attempts),
                "revisions": sum(bool(a.get("repair")) for a in attempts),
                "local_input": sum(a["input"] for a in attempts),
                "local_output": sum(a["output"] for a in attempts),
                "provider_calls": 0,
            }


if __name__ == "__main__":
    with Engine(lambda msg: print(msg, file=sys.stderr)) as engine:
        rows = list(regressions(engine))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    if len(rows) != 4 or not all(r["phase9_correct"] for r in rows):
        raise SystemExit(1)
