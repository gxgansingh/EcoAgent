"""Resumable experiments with versioned measurement and routing protocols."""

import csv
import io
import json
import platform
import re
import sys
from collections import Counter
from contextlib import ExitStack
from importlib.metadata import version
from statistics import mean, stdev

from .agent import infer
from .analysis import analyze, group, paired, summarize, train
from .data import lines, records, score, shuffle, suite
from .energy import Meter
from .inference import Engine
from .retrieval import Index, corpus
from .routing import analyze as classify
from .settings import (
    CONFIG,
    FIXED,
    MODELS,
    POLICIES,
    RUNS,
    Invalid,
    Stopped,
    budget,
    encode,
    fingerprint,
    load,
    now,
    save,
)

FIELDS = [
    "benchmark",
    "pass",
    "item",
    "category",
    "timestamp",
    "policy",
    "route",
    "model",
    "kind",
    "status",
    "reason",
    "query",
    "answer",
    "correct",
    "input",
    "output",
    "tokens",
    "saved",
    "ms",
    "cpuJ",
    "gpuJ",
    "gpuSamples",
    "shortWindow",
    "joules",
    "carbon",
    "grossCpuJ",
    "grossGpuJ",
    "grossJ",
    "idleCpuW",
    "idleGpuW",
    "gpuMethod",
    "belowIdle",
    "routingMs",
    "carbonUnit",
    "dataset",
    "split",
]


def csv_text(rows, text=True):
    out = io.StringIO(newline="")
    fields = [k for k in FIELDS if text or k not in ("query", "answer")]
    out.write(",".join(fields) + "\r\n")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)

    def cell(v):
        if isinstance(v, bool):
            return str(v).lower()
        if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + v
        return v

    for r in rows:
        writer.writerow([cell(r.get(k)) for k in fields])
    return out.getvalue()


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9]{8}T[0-9]{9}Z", value))


def folder(run_id):
    if valid_id(run_id):
        for v in ("v8", "v7", "v6", "v5", "v4", "v3"):
            path = RUNS / v / run_id
            if (path / "report.json").is_file():
                return path
    raise Invalid("Unknown benchmark ID.")


def reports():
    files = [
        f
        for v in ("v8", "v7", "v6", "v5", "v4", "v3")
        for f in (RUNS / v).glob("*/report.json")
        if valid_id(f.parent.name)
    ]
    return [
        load(f) | {"repeatSample": (f.parent / "repeat-sample.json").exists()}
        for f in sorted(files, key=lambda f: f.parent.name, reverse=True)
    ]


def configure(values):
    if not isinstance(values, dict):
        raise Invalid("Expected settings.")
    opts = {
        k: values.get(k, v)
        for k, v in {
            "suite": "local",
            "size": 300,
            "repeats": 1,
            "seed": 42,
            "calibrate": True,
            "verify": True,
            "reasoning": False,
        }.items()
    }
    if (
        opts["suite"] not in ("public", "local")
        or any(
            type(opts[k]) != int or not lo <= opts[k] <= hi
            for k, lo, hi in [("repeats", 1, 5), ("size", 5, 300), ("seed", 0, 2**32 - 1)]
        )
        or opts["size"] % 5
        or any(type(opts[k]) != bool for k in ("calibrate", "verify", "reasoning"))
    ):
        raise Invalid("Invalid experiment settings.")
    if not isinstance(values.get("budget", {}), dict):
        raise Invalid("Invalid budget.")
    if opts["suite"] == "public":
        opts.update(optimizer="complexity-v2", reasoning=True, shortCap=24)
    default_cap = 96 if opts["suite"] == "public" else 192 if opts["reasoning"] else 32
    opts["budget"] = budget({"maxOutput": default_cap} | values.get("budget", {}))
    return opts


def cpu():
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


class Runtime(ExitStack):
    def __init__(self, progress=print):
        super().__init__()
        self.meter = self.enter_context(Meter())
        self.corpus = corpus()
        self.progress = progress
        self.idle = {}
        self.engine = None
        self.index = None

    def start(self):
        self.progress("Measuring idle power")
        self.idle = self.meter.idle()
        self.engine = self.enter_context(Engine(self.progress))
        self.progress("Indexing local documents")
        self.index = Index(self.corpus, self.engine.embed)
        return self

    def hardware(self):
        return dict(
            cpu=cpu(),
            os=platform.platform(),
            python=platform.python_version(),
            **self.engine.info,
            meters=self.meter.sources,
            packages={
                key: version(key) for key in ("faiss-cpu", "numpy", "scikit-learn", "nvidia-ml-py")
            },
        )

    def question_index(self, item):
        if item["dataset"] == "local":
            return self.index
        return Index([d | {"external": True} for d in item.get("documents", [])], self.engine.embed)


def evaluate(rt, item, policy, b, idx, opts, signal, model=None):
    eco = policy == "eco"
    optimized = opts.get("optimizer", False)
    if optimized and item["category"] != "reasoning":
        b = b | {"maxOutput": min(b["maxOutput"], opts["shortCap"])}
    request = {
        "query": item["query"],
        "context": item.get("context", ""),
        "policy": policy,
        "budget": b if not eco else b | {"quality": model["quality"]},
    }
    row = infer(
        rt,
        request,
        profile=model["profile"] if eco else {},
        version=model["version"] if eco else "local",
        check=opts["verify"],
        signal=signal,
        exam=item["category"],
        reasoning=opts["reasoning"],
        optimized=optimized,
        index=idx,
    )
    row["queryHash"] = fingerprint(row.pop("query"))
    row.pop("context")
    row["sourceIds"] = [d["id"] for d in row.pop("hits")]
    return row | {
        "item": item["id"],
        "dataset": item["dataset"],
        "category": item["category"],
        "correct": row["status"] == "completed" and score(row["answer"], item),
    }


def stable(rows):
    v = [r["joules"] for r in rows]
    valid = len(v) >= 2 and None not in v
    avg = mean(v) if valid else None
    sd = stdev(v) if valid else None
    cv = sd / avg if avg else None
    return {
        "n": len(v),
        "mean": avg,
        "sd": sd,
        "cv": cv,
        "pass": len(v) >= 10 and cv is not None and cv < 0.1,
    }


def interrupted(signal):
    if signal is not None and signal.is_set():
        raise Stopped("Run stopped.")


def stability(rt, signal=None):
    probes = []
    for i in range(13):
        interrupted(signal)
        row = infer(
            rt,
            {
                "query": "List the integers 1 through 60 separated by commas.",
                "policy": "large",
                "budget": {"maxOutput": 64},
            },
            exam="qa",
            signal=signal,
        )
        if i >= 3:
            probes.append(
                {k: row[k] for k in ("ms", "joules", "grossJ", "cpuJ", "gpuJ", "output", "gpuMethod")}
            )
    return stable(probes) | {"probes": probes}


def model_mix(rows):
    attempts = [r["attempts"] for r in rows if r["attempts"]]
    return {
        "initial": dict(Counter(a[0]["model"] for a in attempts)),
        "final": dict(Counter(a[-1]["model"] for a in attempts)),
        "escalations": sum(len(a) > 1 for a in attempts),
        "unserved": len(rows) - len(attempts),
        "finalCorrect": dict(Counter(r["model"] for r in rows if r["correct"])),
    }


def report_from(meta, fixed, adaptive, model):
    opts = meta["options"]
    measured = [r for r in fixed if r["split"] == "test"] + adaptive
    cal = [r for r in fixed if r["split"] != "test"]

    def by(key):
        return {g[0][key]: summarize(g) for g in group(measured, key)}

    return meta | dict(
        seed=opts["seed"],
        repeats=opts["repeats"],
        calibrated=opts["calibrate"],
        budget=opts["budget"] | {"quality": model["quality"]},
        router=model,
        byCategory=by("category"),
        byDataset=by("dataset"),
        routes=dict(Counter(r.get("route", "rejected") for r in adaptive)),
        **({"modelMix": model_mix(adaptive)} if meta["protocol"] >= 7 else {}),
        calibration=len(cal),
        calibrationJ=sum(r["joules"] for r in cal)
        if all(r["joules"] is not None for r in cal)
        else None,
        sampleCount=len(measured),
        questions=len(adaptive) // opts["repeats"],
        **analyze(measured, model, opts),
        paired=paired(measured, opts["seed"]),
        matrixHash=fingerprint(fixed),
        adaptiveHash=fingerprint(adaptive),
    )


def _checkpoint(file):
    if not file.exists():
        return []
    # Only a final incomplete write is recoverable. Never skip an interior record.
    contents = file.read_bytes()
    if contents and not contents.endswith(b"\n"):
        last = contents.rsplit(b"\n", 1)[-1]
        try:
            json.loads(last)
        except ValueError:
            with file.open("r+b") as f:
                f.truncate(len(contents) - len(last))
        else:
            with file.open("ab") as f:
                f.write(b"\n")
    return records(file)


def benchmark(rt, values, progress=lambda p: None, signal=None, resume=None):
    if resume and not valid_id(resume):
        raise Invalid("Invalid experiment ID.")
    started = now()
    run_id = resume or re.sub("[-:.]", "", started)
    dest = RUNS / "v8" / run_id
    plan = dest / "plan.json"
    if resume:
        if not plan.exists() or (dest / "report.json").exists():
            raise Invalid("Select an unfinished Python benchmark.")
        values = load(plan)["options"]
    opts = configure(values)
    sets = suite(opts["suite"], opts["size"], opts["seed"])
    seed, repeats = opts["seed"], opts["repeats"]
    total = (len(sets["train"]) + len(sets["validation"]) + len(sets["test"]) * repeats) * len(FIXED)
    check = {
        "id": run_id,
        "protocol": 8,
        "options": opts,
        "hardware": rt.hardware(),
        "models": MODELS,
        "configHash": fingerprint(CONFIG),
        "corpusHash": fingerprint(rt.corpus if opts["suite"] == "local" else []),
        "dataHash": fingerprint(sets),
        "total": total,
    }
    if resume:
        meta = load(plan)
        if any(meta.get(k) != v for k, v in check.items()):
            raise Invalid("Resume needs matching models, environment, settings and data.")
    else:
        progress({"phase": "Checking repeatability", "current": 0, "total": total})
        meta = check | {"started": started, "idle": rt.idle, "repeatability": stability(rt, signal)}
        dest.mkdir(exist_ok=False, parents=True)
        save(plan, meta)
    # Resume on the original idle baseline without changing interactive accounting.
    from types import SimpleNamespace

    rt = SimpleNamespace(
        engine=rt.engine,
        meter=rt.meter,
        index=rt.index,
        idle=meta["idle"],
        question_index=rt.question_index,
    )

    def stage(adaptive, model=None):
        path = dest / ("adaptive.jsonl" if adaptive else "matrix.jsonl")
        rows = _checkpoint(path)
        expected = len(sets["test"]) * repeats if adaptive else total
        position = 0
        with path.open("a", encoding="utf8", newline="\n") as f:
            for split in ["test"] if adaptive else sets:
                for n in range(1, (repeats if split == "test" else 1) + 1):
                    for item in shuffle(sets[split], seed + n):
                        idx = None
                        for policy in ["eco"] if adaptive else shuffle(FIXED, seed + position + n):
                            interrupted(signal)
                            if position < len(rows):
                                row = rows[position]
                                if (
                                    row["item"],
                                    row["policy"],
                                    row["pass"],
                                    row["split"],
                                    row["benchmark"],
                                ) != (item["id"], policy, n, split, run_id) or (
                                    adaptive and row["routerVersion"] != model["version"]
                                ):
                                    raise Invalid("Checkpoint order or router mismatch.")
                            else:
                                progress(
                                    {
                                        "phase": "Adaptive inference"
                                        if adaptive
                                        else "Measuring " + split,
                                        "current": position,
                                        "total": expected,
                                        "pass": n,
                                        "policy": policy,
                                        "item": item["id"],
                                    }
                                )
                                if idx is None:
                                    idx = rt.question_index(item)
                                row = evaluate(
                                    rt, item, policy, opts["budget"], idx, opts, signal, model
                                )
                                interrupted(signal)
                                kind = (
                                    "reasoning"
                                    if row["candidates"][0].get("arithmetic")
                                    else (
                                        classify(item["query"], item.get("context", ""), idx)["kind"]
                                        if policy in ("small", "large")
                                        else row["kind"]
                                    )
                                )
                                row.update(
                                    {
                                        "benchmark": run_id,
                                        "split": split,
                                        "pass": n,
                                        "learningKind": kind,
                                    }
                                )
                                f.write(encode(row) + "\n")
                                f.flush()
                                rows.append(row)
                            position += 1
        if len(rows) != expected:
            raise Invalid("Unexpected number of checkpoint records.")
        return rows

    fixed = stage(False)
    progress({"phase": "Training and validating", "current": total, "total": total})
    model = train(fixed, opts)
    adaptive = stage(True, model)
    progress({"phase": "Computing comparisons", "current": len(adaptive), "total": len(adaptive)})
    report = report_from(meta, fixed, adaptive, model) | {"finished": now()}
    test = [r for r in fixed if r["split"] == "test"] + adaptive
    (dest / "calibration.jsonl").write_text(
        lines(r for r in fixed if r["split"] != "test"), encoding="utf8", newline="\n"
    )
    (dest / "GreenAgentBench.jsonl").write_text(lines(test), encoding="utf8", newline="\n")
    (dest / "GreenAgentBench.csv").write_text(csv_text(test), encoding="utf8", newline="")
    save(dest / "report.json", report)
    return report


def coverage_summary(development, test, local):
    """Keep training-set routing counts separate from held-out accuracy estimates."""
    return {
        "public": model_mix(development + test),
        "development": model_mix(development),
        "local": model_mix([r for r in local if r["policy"] == "eco"]),
        "localResults": summarize(local),
    }


def coverage(rt, run_id):
    """Exercise a frozen profile on the remaining prompts and a separate local suite."""
    path = folder(run_id)
    report = load(path / "report.json")
    output = path / "coverage.json"
    opts = report["options"]
    if output.exists() or report["protocol"] != 8 or opts["suite"] != "public" or opts["repeats"] != 1:
        raise Invalid("Choose a single-pass public protocol 8 run without a coverage sample.")
    sets = suite("public", opts["size"], opts["seed"])
    matrix = records(path / "matrix.jsonl")
    test = records(path / "adaptive.jsonl")
    model = train(matrix, opts)
    if (
        fingerprint(sets) != report["dataHash"]
        or fingerprint(matrix) != report["matrixHash"]
        or fingerprint(test) != report["adaptiveHash"]
        or model["version"] != report["router"]["version"]
        or not model["profile"].get("complexity")
        or rt.hardware() != report["hardware"]
    ):
        raise Invalid("Coverage needs the original validated profile, hardware and datasets.")
    start = now()
    development, local = [], []
    for split in ("train", "validation"):
        for item in shuffle(sets[split], opts["seed"]):
            idx = rt.question_index(item)
            row = evaluate(rt, item, "eco", opts["budget"], idx, opts, None, model)
            development.append(row | {"split": split, "benchmark": run_id})
            if len(development) % 100 == 0:
                print("Coverage", len(development))
    local = local_check(rt, run_id, model, opts)
    summary = coverage_summary(development, test, local)
    save(
        output,
        {
            "id": run_id,
            "started": start,
            "finished": now(),
            "idle": rt.idle,
            "corpusHash": fingerprint(rt.corpus),
            "routerVersion": model["version"],
            "summary": summary,
            "development": development,
            "local": local,
            "rowsHash": fingerprint(development + local),
        },
    )
    return summary


def local_check(rt, run_id, model, opts):
    """Compare the frozen public profile with task defaults on the local suite."""
    local = []
    defaults = {k: v for k, v in model["profile"].items() if k != "complexity"}
    defaults["allocation"] = defaults["allocation"] | {"plain": "large"}
    control = model | {"version": "taskOnly", "profile": defaults}
    for item in shuffle(suite()["test"], opts["seed"]):
        for candidate in shuffle([model, control], opts["seed"] + len(local)):
            row = evaluate(rt, item, "eco", opts["budget"], rt.index, opts, None, candidate)
            if candidate is control:
                row["policy"] = "taskOnly"
            local.append(row | {"split": "local", "benchmark": run_id})
    return local


def repeat(rt, run_id):
    dest = folder(run_id)
    r = load(dest / "report.json")
    path = dest / "repeat-sample.json"
    if path.exists() or r["protocol"] not in (6, 7, 8):
        raise Invalid("Select a Python run without an existing repeat sample.")
    opts = r["options"]
    seed = opts["seed"]
    sets = suite(opts["suite"], opts["size"], seed)
    fixed = records(dest / "matrix.jsonl")
    if (
        fingerprint(sets) != r["dataHash"]
        or fingerprint(fixed) != r["matrixHash"]
        or r["hardware"] != rt.hardware()
        or fingerprint(rt.corpus if opts["suite"] == "local" else []) != r["corpusHash"]
    ):
        raise Invalid("Experiment mismatch.")
    model = train(fixed, opts)
    if model["version"] != r["router"]["version"]:
        raise Invalid("Router changed.")
    items = [
        item
        for i, g in enumerate(group(sets["test"], "dataset"))
        for item in shuffle(g, seed + 499 + i)[: 3 if opts["suite"] == "public" else 9]
    ]
    probe = stability(rt)
    rows = []
    for n in range(1, 4):
        for item in shuffle(items, seed + n + 500):
            idx = rt.question_index(item)
            for policy in shuffle(POLICIES, seed + len(rows) + 501):
                row = evaluate(rt, item, policy, opts["budget"], idx, opts, None, model)
                rows.append(row | {"pass": n, "split": "repeat", "benchmark": run_id})
        print("Repeat", n, len(rows))
    within = []
    for g in group(rows, "item", "policy"):
        stats = stable(g)
        stats.pop("pass")
        within.append(dict(key=g[0]["item"] + "/" + g[0]["policy"], **stats))
    report = {
        "id": run_id,
        "items": [q["id"] for q in items],
        "idle": rt.idle,
        "repeatability": probe,
        "summary": summarize(rows),
        "within": within,
        "rows": rows,
        "rowsHash": fingerprint(rows),
    }
    save(path, report)
    return report
