"""A paired comparison on unseen retail, inventory and fulfillment tasks."""

import random
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import adaptive, checks, codex, coding, hybrid, repair
from .inference import Engine
from .settings import ROOT, Invalid, fingerprint, load, sha256

SCHEMA = {
    "products": {
        "sku": "INTEGER",
        "category": "TEXT",
        "supplier": "TEXT",
        "cents": "INTEGER",
        "stock": "INTEGER",
        "active": "INTEGER",
    },
    "stores": {"shop": "INTEGER", "city": "TEXT", "open": "INTEGER"},
    "sales": {
        "receipt": "INTEGER",
        "shop": "INTEGER",
        "sku": "INTEGER",
        "units": "INTEGER",
        "unit_price": "INTEGER",
        "discount": "INTEGER",
        "status": "TEXT",
        "sold_on": "TEXT",
    },
    "parcels": {
        "parcel": "INTEGER",
        "receipt": "INTEGER",
        "carrier": "TEXT",
        "state": "TEXT",
        "weight": "INTEGER",
        "fee": "INTEGER",
    },
}
GROUPS = ("py-commerce", "py-text", "py-sequences", "sql-catalog", "sql-metrics", "sql-logistics")


def fixtures(seed, n):
    rng = random.Random(seed)
    pick = rng.choice
    shops = n // 3
    products = n // 2
    tables = {k: [] for k in SCHEMA}
    for i in range(1, products + 1):
        tables["products"].append(
            [
                i,
                pick(("books", "games", "food", "garden")),
                pick(("east", "north", "west")),
                pick((300, 500, 750, 1000, 1000, 1200, 1800)),
                pick((0, 0, 1, 3, 4, 5, 7, 10)),
                pick((0, 1, 1)),
            ]
        )
    for i in range(1, shops + 1):
        tables["stores"].append([i, pick(("Bath", "Berlin", "Oslo", "Lima", None)), rng.randrange(2)])
    for i in range(1, n + 1):
        tables["sales"].append(
            [
                i,
                rng.randint(1, shops + 1),
                rng.randint(1, products + 2),
                rng.randint(1, 6),
                pick((200, 300, 500, 700, 1000, 1500)),
                pick((0, 0, 20, 50, 100)),
                pick(("paid", "pending", "cancelled", "paid")),
                f"2026-0{rng.randint(1, 4)}-0{rng.randint(1, 5)}",
            ]
        )
        tables["parcels"].append(
            [
                i,
                rng.randint(1, n + 2),
                pick(("red", "blue", "green", None)),
                pick(("delivered", "delayed", "pending", "delivered")),
                pick((10, 20, 25, 100, 150, 150)),
                pick((None, 0, 0, 20, 40, 150)),
            ]
        )
    for rows in tables.values():
        rng.shuffle(rows)
    return tables


def labels():
    return [*load(ROOT / "data/repair-python.json"), *load(ROOT / "data/repair-sql.json")]


def tasks():
    known = {q for _, q, _ in hybrid.coding_labels()}
    known.update(
        q for s in ("routing", "holdout", "verified", "calibration") for _, q, _ in adaptive.cases(s)
    )
    seen = {" ".join(q.lower().split()) for q in known}
    data = [fixtures(8120 + i, n) for i, n in enumerate((0, 6, 11, 19, 23, 30, 4, 8, 16, 22, 25, 33))]
    cases = []
    for i, (label, task, source) in enumerate(labels()):
        key = " ".join(task.lower().split())
        if key in seen:
            raise Invalid("A Phase 8 prompt repeats an earlier task.")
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
        cases.append((label, task, GROUPS[i // 20], public, hidden))
    return cases


def benchmark(progress, resume=None, *, refining=False):
    sources = ["checks.py", "coding.py", "repair.py"]
    if refining:
        from . import refine as policy
        from . import refine_study

        suite = "refine"
        sources.extend(("sequence_checks.py", "refine.py", "refine_study.py"))
        cases = refine_study.tasks()
    else:
        policy = repair
        suite = "repair"
        cases = tasks()
    batch = resume or str(uuid.uuid4())
    version = fingerprint(
        [
            f"{suite}-v1",
            cases,
            sha256(ROOT / "config/models.json"),
            [sha256(ROOT / "ecoagent" / f) for f in sources],
        ]
    )
    _, rows = hybrid.freeze_study(batch, version, len(cases), resume, sparse=True)
    finished = {r["task"] for r in rows}
    progress(f"Frozen study {batch} · {len(rows)} complete · resume with --{suite} --resume {batch}")
    if len(rows) < len(cases):
        if not codex.executable():
            raise Invalid("Install Codex CLI before starting the study.")
        cancel = threading.Event()
        lock = threading.Lock()
        stopped = threading.Event()
        with Engine(progress) as engine:

            def evaluate(i, case):
                if stopped.is_set():
                    return None
                name, task, family, public, hidden = case
                progress(f"{i}/{len(cases)} · {name}")
                options = {
                    "source": "terminal",
                    "write": False,
                    "timeout": codex.TIMEOUT,
                    "cancel": cancel,
                }
                try:
                    result = policy.run(
                        task,
                        f"compare-{suite}",
                        options,
                        engine,
                        public,
                        lambda _: None,
                        batch=batch,
                        index=i,
                        family=family,
                        hidden=hidden,
                        lock=lock,
                    )
                    if result["error"]:
                        raise Invalid(result["error"])
                    return result["routing"]
                except Exception:
                    stopped.set()
                    raise

            # Each remote call gets an empty temporary project. GPU work is serialized.
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(evaluate, i, c) for i, c in enumerate(cases, 1) if i not in finished]
                try:
                    for job in as_completed(jobs):
                        row = job.result()
                        if row:
                            rows.append(row)
                            progress(
                                f"{len(rows)} complete · {row['final']} · {row['provider_tokens']} provider tokens"
                            )
                except KeyboardInterrupt:
                    stopped.set()
                    cancel.set()
                    raise
    rows.sort(key=lambda r: r["task"])
    return {
        "batch": batch,
        "summary": hybrid.summarize(rows),
        "rows": rows,
        **hybrid._paired_summary(rows),
    }
