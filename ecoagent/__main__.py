"""Run the local lab and all reproducible experiments from one entry point."""

import argparse
import os
import re
import sys
import threading
import time
import webbrowser

import httpx

from .audit import audit
from .benchmark import Runtime, benchmark, configure, coverage, folder, repeat, reports, stability
from .data import download_datasets, records, suite
from .energy import Meter
from .inference import executable, setup, verify
from .settings import MODELS, Invalid


def dashboard(port, open_browser):
    import uvicorn

    from .api import create_app

    url = f"http://127.0.0.1:{port}"

    def listening():
        try:
            r = httpx.get(url + "/api/state", timeout=0.5, trust_env=False)
            return r.is_success and "profiles" in r.json()
        except (httpx.HTTPError, ValueError):
            return False

    if listening():
        print("Already running at", url)
        if open_browser:
            webbrowser.open(url)
        return
    if open_browser:

        def launch():
            for _ in range(60):
                if listening():
                    webbrowser.open(url)
                    break
                time.sleep(0.25)

        threading.Thread(target=launch, daemon=True).start()
    uvicorn.run(
        create_app(port), host="127.0.0.1", port=port, access_log=False, proxy_headers=False, ws="none"
    )


def sensitivity():
    for report in reports():
        opts = report.get("options", {})
        items = (
            {
                r["id"]: r
                for r in suite(opts.get("suite", "local"), opts.get("size", 300), report["seed"])["test"]
            }
            if report["protocol"] >= 4
            else {}
        )
        rows = records(folder(report["id"]) / "GreenAgentBench.jsonl")

        def last_number(r, items=items):
            matches = re.findall(r"-?\d+(?:\.\d+)?", r["answer"])
            refs = r.get("references") or items[r["item"]]["answers"]
            return bool(
                r["status"] == "completed"
                and matches
                and any(
                    re.fullmatch(r"-?\d+(?:\.\d+)?", s) and float(matches[-1]) == float(s) for s in refs
                )
            )

        for summary in report["summary"]:
            subset = [
                r for r in rows if r["category"] == "reasoning" and r["policy"] == summary["policy"]
            ]
            print(
                report["id"],
                summary["policy"],
                len(subset),
                "attempts",
                sum(r["correct"] for r in subset),
                "exact",
                sum(map(last_number, subset)),
                "last number",
            )


def main():
    parser = argparse.ArgumentParser(prog="python -m ecoagent")
    commands = parser.add_subparsers(dest="command")
    codex = commands.add_parser("codex", help="Run the installed Codex CLI and record token usage")
    codex.add_argument("prompt", nargs="?", help="Task text, or - for standard input")
    codex.add_argument("--cd", default=os.getcwd(), help="Working directory for Codex")
    codex.add_argument("--write", action="store_true", help="Allow Codex workspace edits for this run")
    codex.add_argument("--json", action="store_true", help="Print the answer and metrics as JSON")
    codex.add_argument("--expected", help="Optional local exact-match reference for routing comparisons")
    codex.add_argument("--checks", metavar="FILE", help="Local JSON test cases for coding modes")
    modes = codex.add_mutually_exclusive_group()
    modes.add_argument(
        "--preview",
        dest="mode",
        action="store_const",
        const="preview",
        help="Search local code without calling Codex",
    )
    modes.add_argument(
        "--rag",
        dest="mode",
        action="store_const",
        const="rag",
        help="Supply relevant code excerpts to Codex",
    )
    modes.add_argument(
        "--compare",
        dest="mode",
        action="store_const",
        const="compare",
        help="Run standard and RAG tasks read-only, using two Codex calls",
    )
    codex.set_defaults(mode="standard")
    for option, description in [
        ("optimize", "Compress the task and retrieved code, reuse eligible read-only answers locally"),
        ("fresh", "Optimize once without reading or saving answers"),
        ("compare-optimized", "Measure Standard, RAG and Optimized with three fresh read-only calls"),
        ("route", "Choose Qwen 0.6B, Qwen 4B or Codex, with verified retries"),
        ("local-only", "Use Qwen without any Codex provider calls"),
        ("compare-route", "Compare a fresh Codex baseline with automatic routing, read-only"),
        ("adaptive", "Use scored history to choose a model, with verified retries"),
        ("compare-adaptive", "Compare Codex with adaptive routing, read-only"),
        (
            "verified",
            "Check source lookups and Python expressions locally before using adaptive routing",
        ),
        ("compare-verified", "Compare Codex with verified routing, read-only"),
        ("coding", "Check local Python or SQLite answers before falling back to Codex"),
        ("compare-coding", "Measure checked coding against a separate Codex call"),
        ("repair", "Check and revise local coding answers before a read-only Codex handoff"),
        ("compare-repair", "Compare local repair with an independent Codex call"),
        ("refine", "Check bounded sequences, exact categories and analytic SQL before handoff"),
        ("compare-refine", "Compare Phase 9 refinement with an independent Codex call"),
    ]:
        modes.add_argument(
            "--" + option, dest="mode", action="store_const", const=option, help=description
        )
    commands.add_parser(
        "codex-cache-clear", help="Clear local Codex answers without deleting usage history"
    )
    usage = commands.add_parser("codex-usage", help="Show tracked Codex totals and recent runs")
    routes = commands.add_parser("codex-routes", help="Export local and provider routing metrics as CSV")
    routes.add_argument(
        "--study", metavar="BATCH", help="Export one verified or coding study with per-policy counters"
    )
    study = commands.add_parser(
        "codex-route-bench", help="Run the nine-task routing study or held-out test"
    )
    suite = study.add_mutually_exclusive_group()
    suite.add_argument(
        "--refine",
        action="store_true",
        help="144 unseen Python and SQLite tasks, 144 to 288 Codex calls",
    )
    suite.add_argument(
        "--repair", action="store_true", help="120 unseen Python and SQL tasks, 120 to 240 Codex calls"
    )
    suite.add_argument("--adaptive", action="store_true", help="40 held-out tasks, 40 to 80 Codex calls")
    suite.add_argument("--verified", action="store_true", help="72 new tasks, 72 to 144 Codex calls")
    suite.add_argument(
        "--coding", action="store_true", help="96 Python and SQLite tasks, 96 to 192 Codex calls"
    )
    study.add_argument(
        "--resume", metavar="BATCH", help="Resume an interrupted adaptive, verified or coding study"
    )
    study.add_argument(
        "--recheck",
        metavar="PILOT",
        help="Re-evaluate a completed coding pilot with the coverage checks",
    )
    commands.add_parser("codex-calibrate", help="Score both Qwen models on local calibration tasks")
    usage.add_argument("--csv", action="store_true", help="Export all Codex metrics as CSV")
    serve = commands.add_parser("serve")
    serve.add_argument("--open", action="store_true")
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "4321")))
    for name in ("setup", "models", "datasets", "stability", "doctor", "compare", "sensitivity"):
        commands.add_parser(name)
    commands.add_parser("audit").add_argument("id", nargs="?")
    commands.add_parser("repeat").add_argument("--run", required=True)
    commands.add_parser("coverage").add_argument("--run", required=True)
    bench = commands.add_parser("bench")
    bench.add_argument("--resume")
    bench.add_argument("--suite", choices=["public", "local"], default="local")
    for key, default in [
        ("size", 300),
        ("repeats", 1),
        ("seed", 42),
        ("quality", None),
        ("intensity", None),
        ("max-output", None),
    ]:
        bench.add_argument("--" + key, type=int, default=default)
    for key in ("no-learning", "no-verifier", "reasoning"):
        bench.add_argument("--" + key, action="store_true")
    args = parser.parse_args()
    cmd = args.command
    if cmd in (
        "codex",
        "codex-usage",
        "codex-cache-clear",
        "codex-route-bench",
        "codex-routes",
        "codex-calibrate",
    ):
        from .codex import cli

        return cli(args)
    if not cmd or cmd == "serve":
        return dashboard(
            getattr(args, "port", int(os.getenv("PORT", "4321"))), getattr(args, "open", False)
        )
    if cmd in ("setup", "models"):
        return setup()
    if cmd == "datasets":
        return download_datasets()
    if cmd == "doctor":
        print("Python", sys.version.split()[0])
        with Meter() as meter:
            with meter.start() as w:
                time.sleep(0.6)
            print(w.result, meter.errors)
        print("Server", executable().name)
        for model in MODELS.values():
            verify(model)
            print("Verified", model["name"])
        return
    if cmd == "audit":
        ids = [args.id] if args.id else [r["id"] for r in reports()]
        if not ids:
            raise Invalid("No completed benchmarks.")
        for run_id in ids:
            audit(run_id)
        return
    if cmd == "sensitivity":
        return sensitivity()

    def progress(p):
        if p["current"] % 50 == 0:
            print(p["phase"], p["current"], "/", p["total"], flush=True)

    if cmd == "bench":
        if args.resume and len(sys.argv) != 4:
            raise Invalid("Pass only --resume and a run ID.")
        b = {
            k: v
            for k, v in {
                "quality": args.quality,
                "intensity": args.intensity,
                "maxOutput": args.max_output,
            }.items()
            if v is not None
        }
        opts = configure(
            {
                "suite": args.suite,
                "size": args.size,
                "repeats": args.repeats,
                "seed": args.seed,
                "verify": not args.no_verifier,
                "calibrate": not args.no_learning,
                "reasoning": args.reasoning,
                "budget": b,
            }
        )
    with Runtime() as rt:
        rt.start()
        if cmd == "stability":
            print(stability(rt))
            return
        if cmd == "repeat":
            print(repeat(rt, args.run)["summary"])
            return
        if cmd == "coverage":
            print(coverage(rt, args.run))
            return
        for learn in [False, True] if cmd == "compare" else [None]:
            options = {"repeats": 3, "calibrate": learn} if cmd == "compare" else opts
            result = benchmark(rt, options, progress, resume=getattr(args, "resume", None))
            print("Saved", result["id"], result["router"]["decision"], result["target"])
            for s in result["summary"]:
                print(s["policy"], s["accuracy"], s["joules"], "J")


if __name__ == "__main__":
    try:
        main()
    except (Invalid, RuntimeError) as e:
        raise SystemExit(str(e)) from None
