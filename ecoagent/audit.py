"""Integrity checks, result reconstruction, version activation and rollback."""

import hashlib
import math
import os
from pathlib import Path

from .analysis import gate, group, summarize, train
from .arithmetic import calculate, final_number
from .benchmark import coverage_summary, csv_text, folder, report_from, stable
from .data import ready, records, score, suite
from .energy import carbon, corrected
from .retrieval import corpus
from .routing import choose
from .settings import (
    CONFIG,
    FIXED,
    MODELS,
    ROOT,
    STORAGE,
    Invalid,
    clean,
    fingerprint,
    load,
    save,
)

# The original trained model is numeric JSON. It predates the Python learner.
ARCHIVED_ROUTER = "d95e974377c610271de8d04552faf69082f748c00fdc26ebdcae2969343d9cb5"


def require(valid, message):
    if not valid:
        raise Invalid(message)


def log_hash(path):
    # Hash the compact record bytes to retain the previous floating-point encoding.
    return hashlib.sha256(b"[" + b",".join(path.read_bytes().splitlines()) + b"]").hexdigest()


def validated_model(run_id):
    if run_id is None:
        return {"version": "rules", "quality": None, "profile": {}}
    path = folder(run_id)
    r = load(path / "report.json")
    require(r["protocol"] in (4, 5, 6, 7, 8) and r["id"] == run_id, "Invalid router run.")
    plan = load(path / "plan.json")
    require(
        plan["options"] == r["options"]
        and plan["id"] == run_id
        and log_hash(path / "matrix.jsonl") == r["matrixHash"],
        "Inconsistent experiment manifest.",
    )
    if r["protocol"] == 4:
        model = r["router"]
        require(fingerprint(model) == ARCHIVED_ROUTER, "Unrecognized legacy router.")
    else:
        matrix = records(path / "matrix.jsonl")
        require(
            len(matrix) == plan["total"]
            and plan["models"] == MODELS
            and plan["configHash"] == fingerprint(CONFIG),
            "Experiment settings changed.",
        )
        model = train(matrix, r["options"])
    require(
        model["approved"]
        and gate(model["baseline"], model.get("proposed"))
        and model["version"] == r["router"]["version"],
        "Router failed validation.",
    )
    return model


class Registry:
    def __init__(self, file=None):
        self.file = Path(file or os.getenv("ECO_ROUTER_FILE", STORAGE / "router.json"))
        saved = load(self.file) if self.file.is_file() else {}
        self.active, self.previous = saved.get("active"), saved.get("previous")
        self.model = validated_model(self.active)

    def state(self):
        return {
            "active": self.active,
            "previous": self.previous,
            "version": self.model["version"],
            "quality": self.model["quality"],
        }

    def switch(self, run_id):
        if not run_id or not isinstance(run_id, str):
            raise Invalid("Choose a validated router.")
        target = self.previous if run_id == "rollback" else run_id
        candidate = validated_model(target)
        if target != self.active:
            save(self.file, {"active": target, "previous": self.active})
            self.previous, self.active, self.model = self.active, target, candidate
        return self.state()


def same(a, b):
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if type(a) in (float, int):
        return type(b) in (float, int) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def check_arithmetic(row):
    """Recreate the submitted number from the final generation, without references."""
    if row["category"] != "reasoning" or not row["attempts"]:
        return
    last = row["attempts"][-1]
    compact = last["route"] in ("compress", "largeCompress")
    field = "expression" if compact else "working"
    require(isinstance(last.get(field), str), "Missing numeric generation.")
    value = (calculate if compact else final_number)(last[field])
    expected = value if last["reason"] == "eos" and value is not None else "Invalid numeric response"
    require(row["answer"] == expected, "Numeric generation mismatch.")


def check_routing(row, model):
    """Check the attempted path against admission, the frozen model and the verifier."""
    if row["policy"] != "eco":
        return
    require(row["routerVersion"] == model["version"], "Adaptive profile mismatch.")
    first, retry, _, _ = choose(row["candidates"], row["kind"], row["budget"], model["profile"])
    attempts = row["attempts"]
    if first is None:
        require(not attempts and row["status"] == "rejected", "Invalid budget rejection.")
        return
    require(bool(attempts) and len(attempts) <= 2, "Invalid adaptive attempt count.")
    for call, candidate in zip(attempts, (first, retry)):
        require(
            candidate is not None and all(call[k] == candidate[k] for k in ("route", "model", "input")),
            "Attempt inconsistent with router.",
        )
    require(
        all(row[k] == attempts[-1][k] for k in ("route", "model"))
        and sum(t["output"] for t in attempts) == row["output"] <= row["budget"]["maxOutput"],
        "Final model or output allowance mismatch.",
    )
    if len(attempts) == 2:
        probe = model["profile"].get("complexity", {}).get("probeCap")
        capped = (
            probe and (first.get("extract") or first.get("fact")) and attempts[0]["reason"] == "output"
        )
        require(
            (attempts[0]["reason"] == "eos" or capped)
            and attempts[0]["weak"]
            and attempts[0]["weak"] == row.get("escalation"),
            "Retry without a failed check.",
        )
    threshold = model["profile"].get("complexity", {}).get("threshold")
    if first.get("extract") and threshold is not None:
        call = attempts[0]
        require(0 <= call["confidence"] <= 1, "Invalid extraction confidence.")
        if not call["grounded"] or call["confidence"] < threshold:
            require(call["weak"] and (len(attempts) == 2 or row.get("warning")), "Unchecked extraction.")


def audit_coverage(sample, report, model, test, calibration, data):
    dev, local = sample["development"], sample["local"]
    require(
        sample["id"] == report["id"]
        and sample["routerVersion"] == model["version"]
        and fingerprint(dev + local) == sample["rowsHash"]
        and same(sample["summary"], coverage_summary(dev, test, local)),
        "Coverage report changed.",
    )
    expected = {(r["item"], r["split"]) for r in calibration}
    require(
        len(dev) == len(expected) and {(r["item"], r["split"]) for r in dev} == expected,
        "Incomplete development coverage.",
    )
    examples = {q["id"]: q for q in suite()["test"]}
    require(
        len(local) == 2 * len(examples)
        and {(r["item"], r["policy"]) for r in local}
        == {(item, policy) for item in examples for policy in ("taskOnly", "eco")},
        "Incomplete local comparison.",
    )
    for row in dev + local:
        require(row["benchmark"] == report["id"], "Incorrect coverage run.")
        require(row["split"] == "local" or row["policy"] == "eco", "Incorrect coverage strategy.")
        check_routing(row, model)
        check_arithmetic(row)
        source = examples if row["split"] == "local" else data
        if source:
            q = source[row["item"]]
            require(
                row["queryHash"] == fingerprint(clean(q["query"]))
                and row["correct"] == (row["status"] == "completed" and score(row["answer"], q)),
                "Coverage scoring mismatch.",
            )
        require(
            sum(a["input"] + a["output"] for a in row["attempts"]) == row["tokens"]
            and row["tokens"] <= row["budget"]["tokens"],
            "Coverage token count mismatch.",
        )
        gross = {
            "ms": row["ms"],
            "cpuJ": row["grossCpuJ"],
            "gpuJ": row["grossGpuJ"],
            "joules": row["grossJ"],
        }
        net = corrected(gross, sample["idle"])
        require(same(net["joules"], row["joules"]), "Coverage energy mismatch.")


def audit(run_id):
    path = folder(run_id)
    r = load(path / "report.json")
    v = r["protocol"]
    test = records(path / "GreenAgentBench.jsonl")
    cal = records(path / "calibration.jsonl")
    require(r["sampleCount"] == len(test) and len(cal) == r["calibration"], "Record count mismatch.")
    rebuilt_summary = summarize(test)
    require(
        len(rebuilt_summary) == len(r["summary"])
        and all(same(s, {k: t[k] for k in s}) for s, t in zip(rebuilt_summary, r["summary"])),
        "Summary differs from logs.",
    )
    data = None
    if v == 3:
        questions = records(ROOT / "data/test.jsonl")
        training = records(ROOT / "data/calibration.jsonl") if r["calibrated"] else []
        require(
            fingerprint(questions) == r["testHash"]
            and fingerprint(training) == r["calibrationHash"]
            and fingerprint(corpus()) == r["corpusHash"],
            "Archived dataset changed.",
        )
        data = {q["id"]: q for q in questions + training}
        rows = test + cal
    else:
        plan = load(path / "plan.json")
        matrix, adaptive = records(path / "matrix.jsonl"), records(path / "adaptive.jsonl")
        rows = matrix + adaptive
        opts = plan["options"]
        require(
            plan["total"] == len(matrix) and plan["id"] == run_id and opts == r["options"],
            "Run manifest changed.",
        )
        require(
            log_hash(path / "matrix.jsonl") == r["matrixHash"]
            and log_hash(path / "adaptive.jsonl") == r["adaptiveHash"],
            "Raw logs changed.",
        )
        require(
            [a for a in matrix if a["split"] != "test"] == cal
            and [a for a in matrix if a["split"] == "test"] + adaptive == test,
            "Mismatched exports.",
        )
        require(
            same(
                stable(plan["repeatability"]["probes"]),
                {k: x for k, x in plan["repeatability"].items() if k != "probes"},
            ),
            "Probe mismatch.",
        )
        require(
            fingerprint(corpus() if opts["suite"] == "local" else []) == plan["corpusHash"],
            "Corpus changed.",
        )
        if opts["suite"] == "local" or ready():
            sets = suite(opts["suite"], opts["size"], opts["seed"])
            require(fingerprint(sets) == plan["dataHash"], "Data fingerprint changed.")
            data = {q["id"]: q for split in sets.values() for q in split}
            required = {q["id"]: k for k, g in sets.items() for q in g}
            require(all(required.get(a["item"]) == a["split"] for a in rows), "Split mismatch.")
        for g in group(rows, "item"):
            splits = {a["split"] for a in g}
            require(len(splits) == 1, "Cross-split item.")
            held = "test" in splits
            expected = {
                (p, i)
                for p in ((*FIXED, "eco") if held else FIXED)
                for i in range(1, (opts["repeats"] if held else 1) + 1)
            }
            require({(a["policy"], a["pass"]) for a in g} == expected, "Incomplete experiment design.")
        if v >= 5:
            if v >= 6 and opts["suite"] == "public":
                expected_mode = {6: "compact-v1", 7: "complexity-v1", 8: "complexity-v2"}.get(v)
                require(opts.get("optimizer") == expected_mode, "Unknown routing protocol.")
                for row in rows:
                    check_arithmetic(row)
            model = train(matrix, opts)
            if v >= 7:
                for row in adaptive:
                    check_routing(row, model)
            rebuilt = report_from(plan, matrix, adaptive, model)
            if v >= 8 and (path / "coverage.json").exists():
                audit_coverage(load(path / "coverage.json"), r, model, adaptive, cal, data)
            if v >= 8 and (path / "local-check.json").exists():
                audit_coverage(load(path / "local-check.json"), r, model, [], [], data)
            require(
                same(rebuilt, {k: val for k, val in r.items() if k != "finished"}),
                "Rebuilt report differs.",
            )
            require(
                (path / "GreenAgentBench.csv").read_text(encoding="utf8")
                == csv_text(test).replace("\r\n", "\n"),
                "CSV changed.",
            )
        elif r["router"]["approved"]:
            validated_model(run_id)
        if (path / "repeat-sample.json").exists():
            sample = load(path / "repeat-sample.json")
            if v >= 5:
                require(fingerprint(sample["rows"]) == sample["rowsHash"], "Repeat records changed.")
                if v >= 7:
                    for row in sample["rows"]:
                        check_routing(row, model)
                if v >= 6 and opts["suite"] == "public":
                    for row in sample["rows"]:
                        check_arithmetic(row)
            require(same(sample["summary"], summarize(sample["rows"])), "Repeat summary mismatch.")
            require(len(sample["rows"]) == 21 * len(sample["items"]), "Repeat count mismatch.")
            for g in group(sample["rows"], "item", "policy"):
                require([a["pass"] for a in g] == [1, 2, 3], "Missing repeat.")
                check = stable(g)
                check.pop("pass")
                check["key"] = g[0]["item"] + "/" + g[0]["policy"]
                require(
                    any(same(check, item) for item in sample["within"]), "Repeat deviation mismatch."
                )
            if data:
                for a in sample["rows"]:
                    require(
                        a["correct"]
                        == (a["status"] == "completed" and score(a["answer"], data[a["item"]])),
                        "Repeat label mismatch.",
                    )
    seen = set()
    for a in rows:
        key = (a["item"], a["policy"], a["pass"])
        require(a["benchmark"] == run_id and key not in seen, "Duplicate or misidentified record.")
        seen.add(key)
        if data:
            item = data[a["item"]]
            require(
                a["correct"] == (a["status"] == "completed" and score(a["answer"], item)),
                "Reference mismatch for " + a["item"],
            )
            if v == 3:
                require(
                    a["query"] == item["query"] and a["references"] == item["answers"],
                    "Archived reference changed.",
                )
            else:
                require(
                    a["queryHash"] == fingerprint(clean(item["query"])), "Prompt fingerprint changed."
                )
        require(
            a["tokens"] == a.get("input", 0) + a["output"] and a["tokens"] <= a["budget"]["tokens"],
            "Token accounting mismatch.",
        )
        if v >= 4:
            require(
                not {"query", "context", "hits", "references"}.intersection(a), "Unexpected source text."
            )
            require(
                sum(t["input"] + t["output"] for t in a["attempts"]) == a["tokens"]
                and len(a["attempts"]) <= (2 if a["policy"] == "eco" and opts["verify"] else 1),
                "Attempt mismatch.",
            )
            gross = {
                "ms": a["ms"],
                "cpuJ": a["grossCpuJ"],
                "gpuJ": a["grossGpuJ"],
                "joules": a["grossJ"],
            }
            summed = None if None in (gross["cpuJ"], gross["gpuJ"]) else gross["cpuJ"] + gross["gpuJ"]
            require(same(gross["joules"], summed), "Gross energy mismatch.")
            expected = corrected(gross, plan["idle"])
            require(
                all(same(a[k], expected[k]) for k in ("cpuJ", "gpuJ", "belowIdle", "joules")),
                "Idle accounting mismatch.",
            )
        j = None if None in (a["cpuJ"], a["gpuJ"]) else a["cpuJ"] + a["gpuJ"]
        require(
            same(a["joules"], j) and same(a["carbon"], carbon(j, a["budget"]["intensity"])),
            "Energy or carbon mismatch.",
        )
    print(
        "Verified",
        run_id,
        len(rows),
        "records.",
        "References rescored." if data else "Install public datasets to rescore references.",
    )
    for s in r["summary"]:
        print(
            f"  {s['policy']:16} {s['correct']:3}/{s['n']}   {s['accuracy']:.1%}   {s['joules'] if s['joules'] is None else round(s['joules'], 3)} J"
        )
