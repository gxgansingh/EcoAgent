"""Frozen application coding tasks with distinct acceptance and scoring fixtures."""

import random
import re
import threading
import uuid
from contextlib import closing, nullcontext

from . import adaptive, checks, codex, coding, hybrid
from .inference import Engine
from .settings import ROOT, Invalid, fingerprint, load


def columns(text, integers):
    return dict.fromkeys(text.split(), "TEXT") | dict.fromkeys(integers.split(), "INTEGER")


SCHEMA = {
    "codex_runs": columns(
        "id timestamp source sandbox status",
        "turns reported_turns duration_ms input_tokens cached_input_tokens output_tokens total_tokens",
    ),
    "codex_routes": columns(
        "id timestamp policy initial final provider_id baseline_id",
        "provider_tokens baseline_tokens correct baseline_correct local_input local_output",
    ),
    "codex_context": columns("run_id mode", "context_chars paired"),
    "codex_optimization": columns("run_id", "original_chars sent_chars"),
    "codex_cache_hits": columns("id run_id kind", "") | {"similarity": "REAL"},
}


def database(seed, size):
    rng = random.Random(seed)
    choose = rng.choice
    records = {name: [] for name in SCHEMA}
    ids = [f"r{i:03d}" for i in range(size)]
    rng.shuffle(ids)
    for i, rid in enumerate(ids):
        timestamp = f"2025-01-0{rng.randint(1, 4)}T0{rng.randint(1, 3)}:00:00Z"
        turns = rng.randint(1, 4)
        reported = choose([0, turns, turns, turns - 1])
        tokens = choose([120, 300, 700, 1300]) if reported else None
        output = choose([5, 30, 60]) if reported else None
        records["codex_runs"].append(
            [
                rid,
                timestamp,
                choose(["dashboard", "terminal"]),
                choose(["workspace-write", "read-only"]),
                choose(["completed", "completed", "completed", "timeout", "failed", "cancelled"]),
                turns,
                reported,
                choose([100, 100, 300, 800, 1200]),
                tokens,
                choose([None, 0, 90]) if tokens else None,
                output,
                tokens + output if reported else None,
            ]
        )
        first = choose(["small", "large", "codex"])
        final = choose([first, "codex", "codex" if first == "codex" else "large"])
        records["codex_routes"].append(
            [
                f"t{i:03d}",
                timestamp,
                choose(["route", "adaptive", "verified", "coding"]),
                first,
                final,
                rid if final == "codex" else None,
                choose(ids + ["absent", None]),
                choose([90, 130, 200, 300]) if final == "codex" else 0,
                choose([None, 100, 120, 300]),
                choose([None, 0, 1, 1]),
                choose([None, 0, 1]),
                choose([None, 50, 75, 80]),
                choose([None, 3, 8, 10]),
            ]
        )
        if rng.random() < 0.75:
            records["codex_context"].append(
                [rid, choose(["optimized", "rag", "compare"]), rng.randrange(4500), rng.randrange(2)]
            )
        if rng.random() < 0.55:
            records["codex_optimization"].append([rid, 500, choose([150, 400, 500, 600])])
        kind = choose(["exact", "semantic", "semantic"])
        records["codex_cache_hits"].append(
            [
                f"h{i:03d}",
                choose(ids),
                kind,
                1.0 if kind == "exact" else choose([0.93, 0.95, 0.97, 0.99]),
            ]
        )
    return records


def tasks():
    def split(name, prompt, family, contract):
        pairs = contract["cases"]
        public = checks.validate(contract | {"cases": pairs[:4]})
        private = checks.validate(contract | {"cases": pairs[4:]})
        return name, prompt, family, public, private

    cases = []
    for i, (name, prompt, pairs) in enumerate(load(ROOT / "data/coding-python.json")):
        family = "py-numeric" if i < 16 else "py-data" if i < 36 else "py-logic"
        cases.append(split(name, prompt, family, {"language": "python", "cases": pairs}))
    samples = [database(7031 + i, n) for i, n in enumerate((0, 6, 18, 25, 3, 11, 19, 23))]
    for i, (name, prompt, reference) in enumerate(load(ROOT / "data/coding-sql.json")):
        family = "sql-filter" if i < 16 else "sql-group" if i < 32 else "sql-analytics"
        names = set(re.findall(r"\bcodex_\w+\b", reference))
        schema = {name: cols for name, cols in SCHEMA.items() if name in names}
        inputs = [{name: data[name] for name in schema} for data in samples]
        pairs = [[data, checks.query(reference, schema, data)] for data in inputs]
        cases.append(
            split(name, prompt, family, {"language": "sqlite", "schema": schema, "cases": pairs})
        )
    seen = {
        " ".join(q.casefold().split())
        for suite in ("routing", "calibration", "holdout", "verified")
        for _, q, _ in adaptive.cases(suite)
    }
    for _, task, _, contract, _ in cases:
        key = " ".join(task.casefold().split())
        if key in seen:
            raise Invalid("Repeated coding task.")
        seen.add(key)
        control(coding.request(task, contract))
    return cases


def control(text):
    # Exercise the frozen Phase 6 capability gate. These standalone implementation
    # requests must take its direct path, with no retrieval or prompt changes.
    prepared, context, _, _, default, reason, family = hybrid._prepare_task(
        text, None, None, threading.Event(), lambda _: None
    )
    if (
        prepared != text
        or context
        or not hybrid.ACTION.search(text)
        or adaptive.choose(default, reason, family, {})[0] != "codex"
    ):
        raise Invalid("Phase 6 requires a separate control for this task.")


def replay(original, batch):
    """Retain the original call IDs and measurements if the policy took the identical path."""
    row = {
        k: v for k, v in original.items() if k not in ("family", "default_model", "previous", "fixed")
    }
    row.update(id=str(uuid.uuid4()), batch=batch)
    return hybrid.save_result(
        {"routing": row, "error": None},
        original["family"],
        original["default_model"],
        original["previous"] | {"revision": "unchanged"},
        True,
    )


def benchmark(progress, resume=None, recheck=None):
    cases = tasks()
    batch = resume or str(uuid.uuid4())
    original = fingerprint(["coding-v1", cases])
    pilot = False
    references = []
    if recheck:
        _, references = hybrid.freeze_study(recheck, original, len(cases), True)
        if len(references) != len(cases) or any(r["policy"] != "compare-coding" for r in references):
            raise Invalid("Rechecking requires a completed coding pilot with the identical cases.")
    elif resume:
        with closing(codex._database()) as db:
            record = db.execute(
                "SELECT fingerprint FROM codex_studies WHERE batch=?", (resume,)
            ).fetchone()
            pilot = bool(record and record[0] == original)
    version = original if pilot else fingerprint(["coding-v2", original, recheck])
    _, rows = hybrid.freeze_study(batch, version, len(cases), resume)
    flags = f"--recheck {recheck} " if recheck else ""
    progress(
        f"Frozen coding study · {batch} · {len(rows)} complete. Resume with --coding {flags}--resume {batch}"
    )
    if len(rows) < len(cases):
        if not codex.executable():
            raise Invalid("Install Codex CLI before starting the coding study.")
        # The only changed paths are direct provider requests. No Qwen call is needed on replay.
        with coding.empty_project() as tmp, nullcontext() if recheck else Engine(progress) as engine:
            options = {
                "directory": tmp,
                "source": "terminal",
                "cancel": threading.Event(),
                "timeout": codex.TIMEOUT,
                "write": False,
            }
            for i, (name, task, family, public, private) in enumerate(cases[len(rows) :], len(rows) + 1):
                progress(f"{i}/{len(cases)} · {name}")
                if recheck and not coding.coverage_issue(public, task):
                    result = replay(references[i - 1], batch)
                else:
                    control = None
                    if recheck:
                        prior = references[i - 1]
                        control = {
                            "id": prior["baseline_id"],
                            "total_tokens": prior["baseline_tokens"],
                            "correct": prior["baseline_correct"],
                        }
                    result = coding.run(
                        task,
                        "compare-coding",
                        options,
                        engine,
                        public,
                        progress,
                        batch=batch,
                        index=i,
                        hidden=private,
                        family=family,
                        control=control,
                        pilot=pilot,
                    )
                if result["error"]:
                    raise Invalid(result["error"])
                rows.append(result["routing"])
                progress(hybrid.describe(rows[-1]))
    return {
        "batch": batch,
        "summary": hybrid.summarize(rows),
        "rows": rows,
        **hybrid._paired_summary(rows),
    }
