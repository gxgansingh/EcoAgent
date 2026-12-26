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
MODES = ("standard", "preview", "rag", "compare")
CONTEXT_FIELDS = ("mode", "pair_id", "excerpts", "context_chars", "paired")
RUN_QUERY = """SELECT r.*, c.mode,c.pair_id,c.excerpts,c.context_chars,c.paired
    FROM codex_runs r LEFT JOIN codex_context c ON c.run_id=r.id"""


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
        if kind == "item.completed":
            item = event.get("item")
            if (
                isinstance(item, dict)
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
               WHERE a.mode='standard' AND b.mode='rag' AND a.paired=1 AND b.paired=1"""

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


def usage_report():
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
    return {"installed": bool(executable()), "totals": totals, "rows": rows, "comparisons": paired}


def usage_csv():
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(FIELDS + CONTEXT_FIELDS)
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
):
    prompt = validate_prompt(prompt)
    if mode not in MODES or (write and mode in ("preview", "compare")):
        raise Invalid("Choose a valid mode. Preview and Compare require read-only access.")
    cancel = cancel or threading.Event()
    options = {
        "directory": directory,
        "source": source,
        "write": write,
        "cancel": cancel,
        "timeout": timeout,
    }
    if mode == "standard":
        return _single(prompt, **options)

    from .codebase import augment, retrieve, snapshot

    progress("Searching the local code index…")
    context, digest, evidence = retrieve(prompt, directory, cancel, encoder)
    if mode == "preview":
        return {"context": context}
    if not evidence:
        raise Invalid(
            "No relevant code found. Name a file or symbol, or use Standard. Codex was not called."
        )
    pair_id = str(uuid.uuid4()) if mode == "compare" else None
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

    progress("1 of 2 · Running the original task in Codex…")
    baseline = _single(
        prompt, **options, metadata=metadata | {"mode": "standard", "excerpts": 0, "context_chars": 0}
    )
    if not _measured(baseline) or cancel.is_set():
        return baseline | {
            "context": context,
            "error": baseline["error"]
            or (
                "Comparison stopped."
                if cancel.is_set()
                else "Incomplete standard usage. RAG was skipped."
            ),
        }
    if snapshot(directory, cancel) != digest:
        return baseline | {"error": "Indexed files changed during the standard run. RAG was skipped."}
    progress("2 of 2 · Running the same task with retrieved code…")
    result = _single(augment(prompt, evidence), **options, metadata=metadata) | {
        "context": context,
        "baseline": baseline,
    }
    if not _measured(result) or cancel.is_set():
        result["error"] = result["error"] or (
            "Comparison stopped." if cancel.is_set() else "Incomplete RAG usage. Savings unavailable."
        )
    elif snapshot(directory, cancel) != digest:
        result["error"] = "Indexed files changed during the RAG run. Savings unavailable."
    else:
        try:
            with closing(_database()) as db, db:
                db.execute("UPDATE codex_context SET paired=1 WHERE pair_id=?", (pair_id,))
            result["run"]["paired"] = baseline["run"]["paired"] = 1
            result["comparison"] = savings(
                baseline["run"]["total_tokens"], result["run"]["total_tokens"]
            )
        except (OSError, sqlite3.Error):
            result["error"] = "Could not save the comparison. Check EcoAgent storage."
    return result


def cli(args):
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
    result = run_codex(
        prompt,
        directory=args.cd,
        write=args.write,
        mode=args.mode,
        progress=lambda msg: print(msg, file=sys.stderr) if not args.json else None,
    )
    row = result.get("run")
    if args.json:
        print(encode(result))
    else:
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
    if result.get("error"):
        raise SystemExit(130 if row["status"] == "cancelled" else 1)
