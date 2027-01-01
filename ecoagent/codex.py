"""Run the installed Codex executable and persist only measured usage and run metadata."""

import csv
import io
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing, suppress
from pathlib import Path

from .settings import STORAGE, Invalid, encode, now

COUNTERS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
FIELDS = (
    "id",
    "timestamp",
    "source",
    "sandbox",
    "status",
    "duration_ms",
    "turns",
    "reported_turns",
    *COUNTERS,
    "total_tokens",
)
TIMEOUT = 600
SCORED_MODES = ("compare-route", "compare-adaptive", "compare-verified")
ROUTE_MODES = ("route", "local-only", "adaptive", "verified", *SCORED_MODES)
REPAIR_MODES = ("repair", "compare-repair")
REFINE_MODES = ("refine", "compare-refine")
CODE_MODES = ("coding", "compare-coding", *REPAIR_MODES, *REFINE_MODES)
MODES = (
    "standard",
    "preview",
    "rag",
    "compare",
    "optimize",
    "fresh",
    "compare-optimized",
    *ROUTE_MODES,
    *CODE_MODES,
)
CONTEXT_FIELDS = ("mode", "pair_id", "excerpts", "context_chars", "paired")
RUN_QUERY = """SELECT r.*, c.mode,c.pair_id,c.excerpts,c.context_chars,c.paired,
    o.original_chars, o.sent_chars, o.cache_status,
    CASE WHEN c.paired=1 THEN (SELECT count(*) FROM codex_context s WHERE s.pair_id=c.pair_id) END AS comparison_size
    FROM codex_runs r LEFT JOIN codex_context c ON c.run_id=r.id
    LEFT JOIN codex_optimization o ON o.run_id=r.id"""
OPT_FIELDS = ("original_chars", "sent_chars", "cache_status", "comparison_size")


def executable():
    # Do not run a project-local codex.cmd or rely on shell argument quoting.
    name = "codex.exe" if os.name == "nt" else "codex"
    for folder in os.get_exec_path():
        if os.path.isabs(folder) and (binary := shutil.which(os.path.join(folder, name))):
            return binary
    return None


def validate_prompt(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 24000 or "\0" in text:
        raise Invalid("Enter a Codex prompt of 1 to 24,000 characters.")
    return text


def _counter(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _detail(value, parent):
    return value if _counter(value) and value <= parent else None


class Events:
    """Only completed turns report usage. Tool events and repeated snapshots do not."""

    def __init__(self):
        self.turns = 0
        self.reported = []
        self.answer = ""
        self.failed = False
        self.problem = None
        self.used_tools = False

    def diagnostic(self, message):
        # Raw CLI errors can contain local paths, request text and credentials.
        text = str(message).lower()
        if any(
            key in text for key in ("unauthorized", "401 ", "not logged in", "codex login", "sign in")
        ):
            self.problem = "Codex needs authentication. Run codex login in a terminal."
        elif any(key in text for key in ("rate limit", "usage limit", "quota", "429 ")):
            self.problem = "Codex reported a usage or rate limit. Check your account and retry later."
        elif "trusted directory" in text or "git repository" in text:
            self.problem = "Run from a trusted Git project or choose one with --cd."
        elif "model" in text and ("not supported" in text or "not found" in text):
            self.problem = "The configured Codex model is unavailable. Check the CLI configuration."

    def read(self, line):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind in ("item.started", "item.completed"):
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") not in ("reasoning", "agent_message"):
                self.used_tools = True
            if (
                kind == "item.completed"
                and isinstance(item, dict)
                and item.get("type") == "agent_message"
                and isinstance(item.get("text"), str)
            ):
                self.answer = item["text"]
        elif kind in ("turn.failed", "error"):
            # An error can be followed by a successful automatic retry.
            self.failed |= kind == "turn.failed"
            self.diagnostic(event.get("error", event.get("message", "")))
        elif kind == "turn.completed":
            self.turns += 1
            data = event.get("usage")
            if not isinstance(data, dict):
                return
            n, cached, out, reasoning = (data.get(k) for k in COUNTERS)
            if _counter(n) and _counter(out):
                self.reported.append((n, _detail(cached, n), out, _detail(reasoning, out)))

    def usage(self):
        totals = {name: None for name in COUNTERS}
        total = None
        if self.reported:
            for key, values in zip(COUNTERS, zip(*self.reported)):
                if None not in values:
                    totals[key] = sum(values)
            total = totals["input_tokens"] + totals["output_tokens"]
        return dict(turns=self.turns, reported_turns=len(self.reported), total_tokens=total, **totals)


def _database():
    path = Path(os.getenv("ECO_CODEX_DB") or STORAGE / "codex.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS codex_runs (
            id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, source TEXT NOT NULL,
            sandbox TEXT NOT NULL, status TEXT NOT NULL, duration_ms INTEGER NOT NULL,
            turns INTEGER NOT NULL, reported_turns INTEGER NOT NULL,
            input_tokens INTEGER, cached_input_tokens INTEGER, output_tokens INTEGER,
            reasoning_output_tokens INTEGER, total_tokens INTEGER
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS codex_context (
            run_id TEXT PRIMARY KEY REFERENCES codex_runs(id), mode TEXT NOT NULL,
            pair_id TEXT, excerpts INTEGER, context_chars INTEGER, paired INTEGER DEFAULT 0,
            UNIQUE(pair_id, mode)
        )"""
    )
    db.execute("""CREATE TABLE IF NOT EXISTS codex_optimization (
        run_id TEXT PRIMARY KEY REFERENCES codex_runs(id),
        original_chars INTEGER, sent_chars INTEGER, cache_status TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS codex_cache_hits (
        id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, source TEXT NOT NULL,
        run_id TEXT REFERENCES codex_runs(id), kind TEXT NOT NULL, similarity REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS codex_routes (
        id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, source TEXT NOT NULL,
        batch TEXT, task INTEGER, policy TEXT NOT NULL, initial TEXT NOT NULL, final TEXT NOT NULL,
        reason TEXT NOT NULL, attempts TEXT NOT NULL, local_input INTEGER, local_output INTEGER,
        provider_id TEXT REFERENCES codex_runs(id), baseline_id TEXT REFERENCES codex_runs(id),
        provider_tokens INTEGER NOT NULL, baseline_tokens INTEGER, correct INTEGER, baseline_correct INTEGER,
        duration_ms INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS codex_adaptive (
        route_id TEXT PRIMARY KEY REFERENCES codex_routes(id),
        family TEXT NOT NULL, default_model TEXT NOT NULL, fixed TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS codex_calibration (
        id INTEGER PRIMARY KEY CHECK(id=1), timestamp TEXT NOT NULL, results TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS codex_studies (
        batch TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, history TEXT NOT NULL, size INTEGER NOT NULL)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS codex_holdout_task ON codex_routes(batch,task)
                  WHERE batch IS NOT NULL AND policy='compare-adaptive'""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS codex_verified_task ON codex_routes(batch,task)
                  WHERE batch IS NOT NULL AND policy='compare-verified'""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS codex_coding_task ON codex_routes(batch,task)
                  WHERE batch IS NOT NULL AND policy='compare-coding'""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS codex_repair_task ON codex_routes(batch,task)
                  WHERE batch IS NOT NULL AND policy='compare-repair'""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS codex_refine_task ON codex_routes(batch,task)
                  WHERE batch IS NOT NULL AND policy='compare-refine'""")
    return db


def record(row):
    with closing(_database()) as db, db:
        db.execute(
            f"INSERT INTO codex_runs ({','.join(FIELDS)}) VALUES ({','.join('?' for _ in FIELDS)})",
            tuple(row[k] for k in FIELDS),
        )
        if "mode" in row:
            db.execute(
                "INSERT INTO codex_context (run_id, mode, pair_id, excerpts, context_chars) VALUES (?,?,?,?,?)",
                (row["id"], row["mode"], row["pair_id"], row["excerpts"], row["context_chars"]),
            )
        if row.get("mode") == "optimized":
            db.execute(
                "INSERT INTO codex_optimization VALUES(?,?,?,?)",
                (row["id"], row["original_chars"], row["sent_chars"], row["cache_status"]),
            )


def savings(before, after):
    delta = before - after
    return {
        "before": before,
        "after": after,
        "saved": delta,
        "fraction": delta / before if before else None,
    }


def comparisons(db):
    pairs = """FROM codex_context a JOIN codex_context b ON a.pair_id=b.pair_id
               JOIN codex_runs x ON x.id=a.run_id JOIN codex_runs y ON y.id=b.run_id
               WHERE a.mode='standard' AND b.mode='rag' AND a.paired=1 AND b.paired=1
               AND NOT EXISTS (SELECT 1 FROM codex_context z WHERE z.pair_id=a.pair_id AND z.mode='optimized')"""

    def measures(row):
        return dict(
            standard=dict(zip(("input", "cached", "output"), row[:3])),
            rag=dict(zip(("input", "cached", "output"), row[4:7])),
            **savings(row[3], row[7]),
        )

    aggregate = db.execute(
        """SELECT count(*),sum(x.input_tokens),
            CASE WHEN count(x.cached_input_tokens)=count(*) THEN sum(x.cached_input_tokens) END,
            sum(x.output_tokens),sum(x.total_tokens),sum(y.input_tokens),
            CASE WHEN count(y.cached_input_tokens)=count(*) THEN sum(y.cached_input_tokens) END,
            sum(y.output_tokens),sum(y.total_tokens) """
        + pairs
    ).fetchone()
    recent = []
    for row in db.execute(
        """SELECT a.pair_id, x.timestamp, x.source, b.excerpts, b.context_chars,
                  x.input_tokens, x.cached_input_tokens, x.output_tokens, x.total_tokens,
                  y.input_tokens, y.cached_input_tokens, y.output_tokens, y.total_tokens """
        + pairs
        + " ORDER BY y.rowid DESC LIMIT 100"
    ):
        recent.append(
            dict(
                pair_id=row[0],
                timestamp=row[1],
                source=row[2],
                excerpts=row[3],
                context_chars=row[4],
                **measures(row[5:]),
            )
        )
    return {
        "count": aggregate[0],
        "recent": recent,
        "totals": measures(aggregate[1:]) if aggregate[0] else None,
    }


def optimizations(db):
    triples = """FROM codex_context a JOIN codex_context b ON a.pair_id=b.pair_id
        JOIN codex_context c ON a.pair_id=c.pair_id
        JOIN codex_runs x ON x.id=a.run_id JOIN codex_runs y ON y.id=b.run_id
        JOIN codex_runs z ON z.id=c.run_id JOIN codex_optimization o ON o.run_id=z.id
        WHERE a.mode='standard' AND b.mode='rag' AND c.mode='optimized'
        AND a.paired=1 AND b.paired=1 AND c.paired=1"""
    fields = {
        "standard": "x.total_tokens",
        "rag": "y.total_tokens",
        "optimized": "z.total_tokens",
        "rag_input": "y.input_tokens",
        "optimized_input": "z.input_tokens",
        "original_chars": "o.original_chars",
        "sent_chars": "o.sent_chars",
    }

    def stats(row):
        values = dict(row)
        values["overall"] = savings(values["standard"], values["optimized"])
        values["compression"] = savings(values["rag"], values["optimized"])
        return values

    columns = ", ".join(f"{expr} AS {name}" for name, expr in fields.items())
    totals = ", ".join(f"sum({expr}) AS {name}" for name, expr in fields.items())
    aggregate = db.execute(f"SELECT count(*) AS n,{totals} " + triples).fetchone()
    recent = [
        stats(row)
        for row in db.execute(
            f"SELECT a.pair_id, x.timestamp, x.source, {columns} "
            + triples
            + " ORDER BY z.rowid DESC LIMIT 100"
        )
    ]
    hits = dict(
        db.execute("""SELECT count(*) AS hits, count(CASE WHEN h.kind='semantic' THEN 1 END) AS semantic,
        count(CASE WHEN h.kind='exact' THEN 1 END) AS exact, sum(r.total_tokens) AS reference_tokens
        FROM codex_cache_hits h JOIN codex_runs r ON r.id=h.run_id""").fetchone()
    )
    return {
        "count": aggregate["n"],
        "totals": stats(aggregate) if aggregate["n"] else None,
        "recent": recent,
        "cache": hits,
    }


def cache_result(hit, source, context, compression):
    with closing(_database()) as db, db:
        ref = db.execute(
            """SELECT r.total_tokens FROM codex_runs r JOIN codex_optimization o ON r.id=o.run_id
            WHERE r.id=? AND r.status='completed' AND r.turns=r.reported_turns AND r.sandbox='read-only'""",
            (hit["run_id"],),
        ).fetchone()
        if ref is None:
            return None
        db.execute(
            "INSERT INTO codex_cache_hits VALUES (?,?,?,?,?,?)",
            (str(uuid.uuid4()), now(), source, hit["run_id"], hit["kind"], hit["similarity"]),
        )
    return {
        "answer": hit["answer"],
        "error": None,
        "context": context,
        "compression": compression,
        "cache": {
            "kind": hit["kind"],
            "similarity": hit["similarity"],
            "reference_tokens": ref[0],
            "run_id": hit["run_id"],
            "provider_tokens": 0,
        },
    }


def usage_report():
    from .hybrid import routing_report

    with closing(_database()) as db:
        db.execute("BEGIN")
        totals = dict(
            db.execute(
                """SELECT count(*) AS runs, count(total_tokens) AS measured,
                count(CASE WHEN reported_turns > 0 AND reported_turns < turns THEN 1 END) AS partial,
                sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
                sum(total_tokens) AS total_tokens,
                CASE WHEN count(cached_input_tokens) = count(total_tokens)
                    THEN sum(cached_input_tokens) END AS cached_input_tokens,
                CASE WHEN count(reasoning_output_tokens) = count(total_tokens)
                    THEN sum(reasoning_output_tokens) END AS reasoning_output_tokens
                FROM codex_runs"""
            ).fetchone()
        )
        rows = [
            dict(row) if row["mode"] else {k: row[k] for k in FIELDS}
            for row in db.execute(RUN_QUERY + " ORDER BY r.rowid DESC LIMIT 100")
        ]
        paired = comparisons(db)
        optimized = optimizations(db)
        routing = routing_report(db)
    return {
        "installed": bool(executable()),
        "totals": totals,
        "rows": rows,
        "comparisons": paired,
        "optimization": optimized,
        "routing": routing,
    }


def usage_csv():
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(FIELDS + CONTEXT_FIELDS + OPT_FIELDS)
    with closing(_database()) as db:
        writer.writerows(db.execute(RUN_QUERY + " ORDER BY r.rowid DESC"))
    return stream.getvalue()


def _terminate(process):
    if process.poll() is not None:
        return
    with suppress(OSError, subprocess.TimeoutExpired):
        if os.name == "nt":
            subprocess.run(
                [
                    str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                    "/PID",
                    str(process.pid),
                    "/T",
                    "/F",
                ],
                creationflags=subprocess.CREATE_NO_WINDOW,
                capture_output=True,
                timeout=5,
                check=False,
            )
        else:
            os.killpg(process.pid, signal.SIGKILL)
    if process.poll() is None:
        process.kill()
    process.wait()


def _execute(command, prompt, directory, events, cancel, timeout):
    options = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    proc = subprocess.Popen(
        command,
        cwd=directory,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **options,
    )

    def send():
        with suppress(BrokenPipeError, OSError), proc.stdin:
            proc.stdin.write(prompt.encode("utf-8"))

    def consume(pipe, read):
        with pipe:
            for line in pipe:
                read(line)

    threads = [
        threading.Thread(target=send, daemon=True),
        threading.Thread(target=consume, args=(proc.stdout, events.read), daemon=True),
        threading.Thread(target=consume, args=(proc.stderr, events.diagnostic), daemon=True),
    ]
    deadline = time.monotonic() + timeout
    try:
        for thread in threads:
            thread.start()
        while proc.poll() is None:
            if cancel.is_set():
                return "cancelled"
            if time.monotonic() >= deadline:
                return "timeout"
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=0.2)
    except KeyboardInterrupt:
        return "cancelled"
    finally:
        _terminate(proc)
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=3)
    return "completed" if proc.returncode == 0 and events.turns and not events.failed else "failed"


def _single(prompt, *, directory, source, write, cancel, timeout, metadata=None):
    if cancel.is_set():
        raise Invalid("Codex stopped.")
    binary = executable()
    if not binary:
        raise Invalid("Codex CLI was not found on PATH. Install it and restart EcoAgent.")
    if not Path(directory).is_dir():
        raise Invalid("Choose an existing working directory.")
    sandbox = "workspace-write" if write and source == "terminal" else "read-only"
    command = [binary, "exec", "--json", "--ephemeral", "--sandbox", sandbox, "-"]
    events = Events()
    started = time.monotonic()
    row = {"id": str(uuid.uuid4()), "timestamp": now(), "source": source, "sandbox": sandbox}
    if metadata:
        row.update(metadata)
    try:
        status = _execute(command, prompt, directory, events, cancel, timeout)
    except OSError as exc:
        raise Invalid(
            "Could not start Codex. Check file permissions and your CLI installation."
        ) from exc
    row.update(status=status, duration_ms=round((time.monotonic() - started) * 1000), **events.usage())
    if row.get("mode") == "optimized" and events.used_tools:
        row["cache_status"] = "tools"
    problem = {
        "cancelled": "Codex stopped.",
        "timeout": "Codex reached the time limit.",
        "failed": events.problem
        or "Codex failed. Check codex login status and the project configuration.",
    }.get(status)
    try:
        record(row)
    except (OSError, sqlite3.Error):
        problem = (
            (problem + " ") if problem else ""
        ) + "Usage could not be saved. Check EcoAgent storage."
    return {"run": row, "answer": events.answer if status == "completed" else "", "error": problem}


def _measured(result):
    row = result["run"]
    return (
        not result["error"]
        and row["status"] == "completed"
        and row["turns"] == row["reported_turns"] > 0
    )


def run_codex(
    prompt,
    *,
    directory,
    source="terminal",
    write=False,
    cancel=None,
    timeout=TIMEOUT,
    mode="standard",
    progress=lambda message: None,
    encoder=None,
    engine=None,
    expected=None,
    checks=None,
):
    prompt = validate_prompt(prompt)
    if mode not in MODES or (write and mode in ("preview", "compare", "compare-optimized")):
        raise Invalid("Preview and comparisons require a supported read-only mode.")
    cancel = cancel or threading.Event()
    options = {
        "directory": directory,
        "source": source,
        "write": write,
        "cancel": cancel,
        "timeout": timeout,
    }
    if checks is not None and mode not in CODE_MODES:
        raise Invalid("Use a coding, repair or refinement mode with functional checks.")
    if mode in ROUTE_MODES:
        from .hybrid import route

        return route(prompt, mode, options, engine, expected, progress)
    if expected is not None:
        raise Invalid("Reference answers are supported only for routing comparisons.")
    if mode in REFINE_MODES:
        from .refine import run

        return run(prompt, mode, options, engine, checks, progress)
    if mode in REPAIR_MODES:
        from .repair import run

        return run(prompt, mode, options, engine, checks, progress)
    if mode in CODE_MODES:
        from .coding import run

        return run(prompt, mode, options, engine, checks, progress)
    if mode == "standard":
        return _single(prompt, **options)

    from . import optimization as opt
    from .codebase import augment, retrieve, snapshot

    progress("Searching the local code index…")
    context, digest, evidence = retrieve(prompt, directory, cancel, encoder)
    optimized = mode in ("optimize", "fresh", "compare-optimized")
    comparing = mode in ("compare", "compare-optimized")
    if optimized or mode == "preview":
        compact, compression = opt.prepare(prompt, context, evidence)
    if mode == "preview":
        return {"context": context, "compression": compression}
    if not evidence and mode not in ("optimize", "fresh"):
        raise Invalid(
            "No relevant code found. Name a file or symbol, or use Standard. Codex was not called."
        )

    pair_id = str(uuid.uuid4()) if comparing else None
    metadata = {
        "mode": "rag",
        "pair_id": pair_id,
        "excerpts": len(context["matches"]),
        "context_chars": len(evidence),
        "paired": 0,
    }
    if mode == "rag":
        progress("Running Codex with retrieved code…")
        return _single(augment(prompt, evidence), **options, metadata=metadata) | {"context": context}

    can_cache = (
        optimized
        and not write
        and mode != "fresh"
        and opt.eligible(prompt, compression["task"], evidence)
    )
    if can_cache:
        key = opt.scope(directory, digest, evidence, executable())
        if not comparing:
            progress("Checking local answers for this source revision…")
            try:
                hit = opt.lookup(key, prompt, compression["task"], encoder, cancel)
                if hit:
                    if snapshot(directory, cancel) != digest:
                        raise Invalid("Indexed files changed during cache lookup. Retry the task.")
                    cached = cache_result(hit, source, context, compression)
                    if cached:
                        return cached
            except (OSError, sqlite3.Error, json.JSONDecodeError):
                can_cache = False

    steps = []
    if comparing:
        steps.extend([("standard", prompt), ("rag", augment(prompt, evidence))])
    if optimized:
        steps.append(("optimized", compact))

    previous = {}
    for number, (variant, text) in enumerate(steps, 1):
        meta = metadata | {"mode": variant}
        if variant == "standard":
            meta.update(excerpts=0, context_chars=0)
        elif variant == "optimized":
            if compression["supplied_only"]:
                meta.update(excerpts=0, context_chars=0)
            meta.update(
                original_chars=compression["original_chars"],
                sent_chars=compression["sent_chars"],
                cache_status="miss" if can_cache else "bypass",
            )
        progress(
            f"{number} of {len(steps)} · Running {variant.upper() if variant == 'rag' else variant.title()}…"
        )
        result = _single(text, **options, metadata=meta) | previous | {"context": context}
        if variant == "optimized":
            result["compression"] = compression
        if not _measured(result) or cancel.is_set():
            if comparing and not result["error"]:
                result["error"] = (
                    "Comparison stopped." if cancel.is_set() else "Incomplete usage. Comparison stopped."
                )
            return result
        if (comparing or can_cache) and snapshot(directory, cancel) != digest:
            result["error"] = "Indexed files changed during the run. Comparison and caching skipped."
            return result
        if variant == "optimized" and can_cache and result["run"]["cache_status"] == "miss":
            try:
                status = opt.remember(key, prompt, compression["task"], result, encoder, cancel)
                with closing(_database()) as db, db:
                    db.execute(
                        "UPDATE codex_optimization SET cache_status=? WHERE run_id=?",
                        (status, result["run"]["id"]),
                    )
                result["run"]["cache_status"] = status
            except (OSError, sqlite3.Error):
                result["run"]["cache_status"] = "unavailable"
        if number < len(steps):
            previous["baseline" if variant == "standard" else "rag"] = {
                k: result[k] for k in ("run", "answer", "error")
            }

    if comparing:
        try:
            with closing(_database()) as db, db:
                updated = db.execute("UPDATE codex_context SET paired=1 WHERE pair_id=?", (pair_id,))
                if updated.rowcount != len(steps):
                    raise sqlite3.IntegrityError("Incomplete comparison")
            for item in [*previous.values(), result]:
                item["run"]["paired"] = 1
                item["run"]["comparison_size"] = len(steps)
            total = result["run"]["total_tokens"]
            result["comparison"] = savings(previous["baseline"]["run"]["total_tokens"], total)
            if optimized:
                result["incremental"] = savings(previous["rag"]["run"]["total_tokens"], total)
        except (OSError, sqlite3.Error):
            result["error"] = "Could not save the comparison. Check EcoAgent storage."
    return result


def cli(args):
    if args.command in ("codex-route-bench", "codex-calibrate"):
        from .hybrid import benchmark, calibrate

        def progress(message):
            print(message, file=sys.stderr, flush=True)

        if getattr(args, "recheck", None) and not args.coding:
            raise Invalid("--recheck requires --coding.")
        if args.command == "codex-calibrate":
            print(encode(calibrate(progress)))
        elif args.repair or args.refine:
            from .repair_study import benchmark as repair_benchmark

            print(encode(repair_benchmark(progress, args.resume, refining=args.refine)))
        elif args.coding:
            from .coding_study import benchmark as coding_benchmark

            print(encode(coding_benchmark(progress, args.resume, args.recheck)))
        else:
            print(
                encode(
                    benchmark(
                        progress, held_out=args.adaptive, verify_run=args.verified, resume=args.resume
                    )
                )
            )
        return
    if args.command == "codex-routes":
        from .hybrid import routes_csv
        from .study import export_study

        report = export_study(args.study) if args.study else routes_csv()
        sys.stdout.write(report.replace("\r\n", "\n"))
        return
    if args.command == "codex-cache-clear":
        from .optimization import clear_cache

        print(encode({"cleared": clear_cache()}))
        return
    if args.command == "codex-usage":
        if args.csv:
            # The terminal text stream applies the platform's newline conversion.
            sys.stdout.write(usage_csv().replace("\r\n", "\n"))
        else:
            print(encode(usage_report()))
        return
    prompt = args.prompt
    if prompt in (None, "-"):
        if sys.stdin.isatty():
            raise Invalid('Supply a prompt or pipe text to "ecoagent codex -".')
        prompt = sys.stdin.read(24001)
    checks = None
    if getattr(args, "checks", None):
        try:
            with Path(args.checks).open(encoding="utf-8-sig") as fp:
                raw = fp.read(80001)
                if len(raw) > 80000:
                    raise ValueError
                checks = json.loads(raw)
        except (OSError, ValueError, RecursionError):
            raise Invalid(
                "Cannot read the coding checks. Supply a valid JSON file up to 80,000 characters."
            ) from None
    result = run_codex(
        prompt,
        directory=args.cd,
        write=args.write,
        mode=args.mode,
        expected=args.expected,
        checks=checks,
        progress=lambda msg: print(msg, file=sys.stderr) if not args.json else None,
    )
    row = result.get("run")
    if args.json:
        print(encode(result))
    elif "routing" in result:
        from .hybrid import describe

        if result.get("baseline"):
            print("Codex baseline\n" + result["baseline"]["answer"] + "\n\nRouted answer")
        print(result["answer"])
        print(describe(result["routing"]), file=sys.stderr)
        if result["error"]:
            print(result["error"], file=sys.stderr)
    else:
        if compression := result.get("compression"):
            print(
                f"Request · {compression['original_chars']:,} → {compression['sent_chars']:,} characters",
                file=sys.stderr,
            )
            if args.mode == "preview":
                print("Optimized task\n" + compression["task"], file=sys.stderr)
        if hit := result.get("cache"):
            print(result["answer"])
            print(
                f"Local {hit['kind']} hit · 0 new Codex tokens · source run {hit['reference_tokens']:,} tokens",
                file=sys.stderr,
            )
            return
        if context := result.get("context"):
            print(
                f"{context['method']} · {context['files']} files · {context['chunks']} chunks · "
                f"{context['refreshed']} refreshed · {context['chars']} context characters",
                file=sys.stderr,
            )
            for hit in context["matches"]:
                print(f"{hit['path']}:{hit['start']}-{hit['end']} {hit['symbol']}", file=sys.stderr)
                if args.mode == "preview":
                    print(hit["text"], file=sys.stderr)
            if not context["matches"]:
                print("No relevant code found.", file=sys.stderr)
        if args.mode == "preview":
            return
        if baseline := result.get("baseline"):
            print("Standard\n" + baseline["answer"] + "\n\nCode RAG")
            print(f"Standard · {baseline['run']['total_tokens']} tokens", file=sys.stderr)
        if rag := result.get("rag"):
            print(rag["answer"] + "\n\nOptimized")
            print(f"Code RAG · {rag['run']['total_tokens']} tokens", file=sys.stderr)
        if row.get("cache_status"):
            print("Local cache · " + row["cache_status"], file=sys.stderr)
        if result["answer"]:
            print(result["answer"])
        if result["error"]:
            print(result["error"], file=sys.stderr)
        print(
            "Codex · "
            + row["status"]
            + " · "
            + " · ".join(
                f"{key.removesuffix('_tokens').replace('_', ' ')} "
                + (str(row[key]) if row[key] is not None else "unavailable")
                for key in (*COUNTERS, "total_tokens")
            ),
            file=sys.stderr,
        )
        if pair := result.get("comparison"):
            rate = f" ({abs(pair['fraction']):.1%})" if pair["fraction"] is not None else ""
            label = "saved" if pair["saved"] >= 0 else "additional"
            print(
                f"{pair['before']:,} → {pair['after']:,} · {abs(pair['saved']):,} {label} tokens{rate}",
                file=sys.stderr,
            )
        if change := result.get("incremental"):
            print(f"RAG minus Optimized · {change['saved']:+,} tokens", file=sys.stderr)
    if result.get("error"):
        raise SystemExit(130 if row and row["status"] == "cancelled" else 1)
    if args.mode in CODE_MODES and result.get("routing", {}).get("correct") is False:
        raise SystemExit(1)
