"""Validation-only model selection, held-out replay and paired evaluation."""

from collections import defaultdict
from itertools import product
from math import ceil, log1p
from statistics import mean, median, stdev

import numpy as np

from .agent import probe_limit, retry_allowed, weakness
from .data import shuffle
from .routing import choose, features, task_group
from .settings import CONFIG, FIXED, fingerprint


def group(rows, *keys):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    return list(groups.values())


def fit(groups):
    """Persist plain numeric coefficients. No executable serialized models."""
    from sklearn.linear_model import LogisticRegression, Ridge
    from threadpoolctl import threadpool_limits

    profile = {
        "predictors": {},
        "samples": {},
        "gains": {k: {"n": 0, "sum": 0.0} for k in ("small", "large")},
    }
    for rows in groups:
        fixed = {r["policy"]: r for r in rows}
        for name, comp, base in [("small", "compress", "rag"), ("large", "largeCompress", "largeRag")]:
            a, b = fixed[comp], fixed[base]
            if a["candidates"][0].get("calculator"):
                direct = fixed[name]
                gains = profile.setdefault("mathGains", {"small": 0.0, "large": 0.0})
                if usable(a) and usable(direct) and a["status"] == direct["status"] == "completed":
                    gains[name] += direct["joules"] - a["joules"]
                continue
            if (
                a.get("saved", 0) >= CONFIG["compression"]["minimumSavings"]
                and a["status"] == b["status"] == "completed"
                and None not in (a["joules"], b["joules"])
            ):
                profile["gains"][name]["n"] += 1
                profile["gains"][name]["sum"] += b["joules"] - a["joules"]
    with threadpool_limits(limits=1):
        for policy in FIXED:
            rows = [
                r
                for g in groups
                for r in g
                if r["policy"] == policy and r["status"] in ("completed", "limited")
            ]
            if not rows:
                continue
            x = np.asarray([features(r["candidates"][0], r["learningKind"]) for r in rows])
            predictor = profile["predictors"][policy] = {}
            profile["samples"][policy] = len(rows)
            labels = np.array([int(r["correct"]) for r in rows])
            if len(set(labels)) == 2:
                model = LogisticRegression(max_iter=500, random_state=42).fit(x, labels)
                predictor["accuracy"] = np.r_[model.intercept_, model.coef_[0]].round(10).tolist()
            else:
                prob = (labels.sum() + 1) / (len(rows) + 2)
                predictor["accuracy"] = [float(np.log(prob / (1 - prob)))]
            for key in ("ms", "joules"):
                good = [i for i, r in enumerate(rows) if r[key] is not None]
                if len(good) < 3:
                    continue
                lm = Ridge(alpha=3.0).fit(x[good], [log1p(rows[i][key]) for i in good])
                predictor[key] = np.r_[lm.intercept_, lm.coef_].round(10).tolist()
    return profile


def usable(r):
    return r["status"] != "rejected" and r["joules"] is not None


def oracle(rows):
    return min(
        (r for r in rows if usable(r)), key=lambda r: (not r["correct"], r["joules"]), default=None
    )


def metrics(rows):
    if not rows:
        return None
    accuracy = sum(r["correct"] for r in rows) / len(rows)
    energy = mean(r["joules"] for r in rows) if all(map(usable, rows)) else None
    return {
        "n": len(rows),
        "accuracy": accuracy,
        "joules": energy,
        "joulesPerCorrect": energy / accuracy if accuracy and energy is not None else None,
    }


def replay(groups, profile, b, *, verify=True, no_rag=False, no_compression=False):
    results = []
    for g in groups:
        limit = g[0].get("budget", {}).get("maxOutput", b["maxOutput"])
        request_budget = b | {"maxOutput": min(limit, b["maxOutput"])}
        best, retry, _, _ = choose(
            [r["candidates"][0] for r in g],
            g[0]["learningKind"],
            request_budget,
            profile,
            no_rag=no_rag,
            no_compression=no_compression,
        )
        first = next((r for r in g if best and r["policy"] == best["route"]), None)
        if not first or not usable(first):
            results.append({"status": "rejected", "correct": False, "joules": None})
            continue
        result = first
        probe = probe_limit(best, retry, request_budget, profile) if verify else None
        limited_probe = bool(probe and first["output"] >= probe)
        spent = min(probe, first["output"]) if probe else first["output"]
        if (
            verify
            and retry
            and (
                limited_probe
                or (first["status"] == "completed" and weakness(first["attempts"][0], profile))
            )
            and retry_allowed(retry, first, first["input"] + spent, spent, request_budget)
        ):
            second = next(r for r in g if r["policy"] == retry["route"])
            if (
                usable(second)
                and first["input"] + spent + second["tokens"] <= b["tokens"]
                and spent + second["output"] <= request_budget["maxOutput"]
            ):
                j = first["joules"] + second["joules"]
                valid = (
                    j <= b["joules"]
                    and first["ms"] + second["ms"] <= b["latency"]
                    and first["carbon"] + second["carbon"] <= b["carbon"]
                )
                result = second | {"joules": j, "correct": valid and second["correct"]}
        results.append(result)
    return metrics(results)


def gate(base, new):
    return bool(
        base
        and new
        and None not in (base["joules"], new["joules"])
        and base["n"] == new["n"]
        and new["accuracy"] >= base["accuracy"]
        and (new["accuracy"] > base["accuracy"] or new["joules"] < base["joules"])
    )


def allocate(validation, fitted, options):
    """Search task-level policies on validation, keeping a margin for live planning."""
    b = options["budget"]
    direct = metrics([r for g in validation for r in g if r["policy"] == "large"])
    tasks = defaultdict(list)
    for g in validation:
        tasks[task_group(g[0]["candidates"][0], g[0]["learningKind"])].append(g)
    routes = {
        "arithmetic": ("largeCompress", "compress", "large", "small"),
        "choice": ("large", "small"),
        "evidence": FIXED,
        "plain": ("large", "small"),
    }
    if not direct or not direct["joules"]:
        return None
    # Each group can be replayed independently. Keep token limits, vetoes and retries.
    choices = []
    for key, groups in tasks.items():
        candidates = []
        for route in routes[key]:
            if key == "arithmetic" and route in ("largeCompress", "compress"):
                model = "large" if route == "largeCompress" else "small"
                if fitted.get("mathGains", {}).get(model, 0) <= 0:
                    continue
            p = fitted | {"allocation": {key: route}, "allocationQuality": b["quality"]}
            stats = replay(groups, p, b, verify=options["verify"])
            if stats["joules"] is not None:
                candidates.append(
                    (key, route, round(stats["accuracy"] * len(groups)), stats["joules"] * len(groups))
                )
        if not candidates:
            return None
        choices.append(candidates)
    n = len(validation)
    reference = round(direct["accuracy"] * n)

    def rank(combo):
        hits = sum(c[2] for c in combo)
        energy = sum(c[3] for c in combo) / n
        saving = 100 * (1 - energy / direct["joules"])
        target = CONFIG["target"]["savingsPercent"]
        return (hits < reference, saving < target, saving < target + 10, -hits, energy)

    selected = min(product(*choices), key=rank)
    return fitted | {
        "allocation": {key: route for key, route, _, _ in selected},
        "allocationQuality": b["quality"],
    }


def calibrate_complexity(validation, selected, options):
    """Prefer wider small-model coverage only at equal or better validation accuracy."""
    budget = options["budget"]
    reference = replay(validation, selected, budget)
    direct = metrics([r for g in validation for r in g if r["policy"] == "large"])
    ceiling = (direct["joules"] or 0) * (1 - CONFIG["target"]["savingsPercent"] / 100)
    guarded = options.get("optimizer") == "complexity-v2"
    limits = {"probeCap": 8} if guarded else {}
    thresholds = (0.95, 0.97, 0.99) if guarded else (0.90, 0.93, 0.95, 0.97, 0.99)
    for threshold in thresholds:
        trial = selected | {"complexity": {"threshold": threshold, **limits}}
        result = replay(validation, trial, budget)
        if (
            result["joules"] is not None
            and result["joules"] <= ceiling
            and result["accuracy"] >= reference["accuracy"]
        ):
            return trial
    return selected | {"complexity": {"threshold": None, **limits}}


def train(rows, options):
    training, validation = [
        group([r for r in rows if r["split"] == s], "item", "pass") for s in ("train", "validation")
    ]
    fitted = fit(training)
    rules = {"gains": fitted["gains"]}
    b = options["budget"]

    def evaluate(p, q):
        return replay(validation, p, b | {"quality": q}, verify=options["verify"])

    baseline = evaluate(rules, b["quality"])
    thresholds = sorted({5, 10, 20, 30, 40, 50, 60, 65, 70, 75, 80, 85, 90, 95, b["quality"]})
    sweep = [dict(quality=q, **evaluate(fitted, q)) for q in thresholds]
    proposed = min(
        (r for r in sweep if r["joules"] is not None),
        key=lambda r: (-r["accuracy"], r["joules"], abs(r["quality"] - b["quality"])),
        default=None,
    )
    if options.get("optimizer") in ("compact-v1", "complexity-v1", "complexity-v2"):
        selected = allocate(validation, fitted, options)
        if selected:
            if options["optimizer"] in ("complexity-v1", "complexity-v2") and options["verify"]:
                selected = calibrate_complexity(validation, selected, options)
            fitted = selected
            proposed = dict(quality=b["quality"], **evaluate(fitted, b["quality"]))
            sweep = [proposed if entry["quality"] == b["quality"] else entry for entry in sweep]
    approved = options["calibrate"] and gate(baseline, proposed)
    quality = proposed["quality"] if approved else b["quality"]
    profile = fitted if approved else rules
    learning = []
    for ratio in (0.1, 0.25, 0.5, 0.75, 1):
        n = max(1, round(len(training) * ratio))
        p = fitted if ratio == 1 else fit(training[:n])
        learning.append(dict(questions=n, **evaluate(p, b["quality"])))
    decision = (
        "Calibration disabled"
        if not options["calibrate"]
        else "Validation improved"
        if approved
        else "Retained rules after validation"
    )
    return {
        "version": fingerprint({"profile": profile, "quality": quality})[:16],
        "profile": profile,
        "quality": quality,
        "approved": approved,
        "baseline": baseline,
        "proposed": proposed,
        "sweep": sweep,
        "thresholds": thresholds,
        "learningCurve": learning,
        "decision": decision,
    }


def summarize(rows):
    summary = []
    for g in group(rows, "policy"):
        n = len(g)

        def avg(k, g=g):
            return mean(r[k] for r in g) if all(r.get(k) is not None for r in g) else None

        def count(k, g=g):
            return sum(r["status"] == k for r in g)

        correct = sum(r["correct"] for r in g)
        energy = avg("joules")
        summary.append(
            {
                "policy": g[0]["policy"],
                "n": n,
                "correct": correct,
                "accuracy": correct / n,
                "done": count("completed"),
                "measured": sum(r.get("joules") is not None for r in g),
                "joules": energy,
                "ms": avg("ms"),
                "tokens": avg("tokens"),
                "carbon": avg("carbon"),
                "cpuJ": avg("cpuJ"),
                "gpuJ": avg("gpuJ"),
                "energySD": stdev(r["joules"] for r in g) if n > 1 and energy is not None else None,
                "p95Ms": sorted(r["ms"] for r in g)[ceil(0.95 * n) - 1],
                "short": sum(bool(r.get("shortWindow")) for r in g),
                "limited": count("limited"),
                "rejected": count("rejected"),
            }
        )
    eligible = [r for r in summary if r["joules"] is not None and not r["rejected"]]
    for a in summary:
        a["frontier"] = a in eligible and not any(
            b["joules"] <= a["joules"]
            and b["accuracy"] >= a["accuracy"]
            and (b["joules"] < a["joules"] or b["accuracy"] > a["accuracy"])
            for b in eligible
        )
    return summary


def paired(rows, seed, draws=5000):
    """Resample question IDs so repeated trials never become independent observations."""
    groups = group(rows, "item")
    if not groups:
        return {}
    n = len(groups)
    indices = np.random.default_rng(seed).integers(0, n, (draws, n))

    def bounds(x):
        return np.quantile(x, [0.025, 0.975]).tolist()

    comparisons = {}
    for policy in FIXED:
        pairs = []
        for g in groups:
            a, b = ([r for r in g if r["policy"] == key] for key in ("eco", policy))
            if not a or len(a) != len(b) or not all(map(usable, a + b)):
                break
            pairs.append(
                (
                    mean(r["correct"] for r in a) - mean(r["correct"] for r in b),
                    mean(r["joules"] for r in a),
                    mean(r["joules"] for r in b),
                )
            )
        if len(pairs) != n:
            continue
        delta, j1, j2 = np.array(pairs)[indices].mean(axis=1).T
        ok = j2 > 0
        if ok.any():
            comparisons[policy] = {
                "items": n,
                "draws": draws,
                "deltaAccuracyPP95": bounds(100 * delta),
                "energySavingsPct95": bounds(100 * (1 - j1[ok] / j2[ok])),
            }
    return comparisons


def analyze(measured, router, options):
    groups = group([r for r in measured if r["policy"] != "eco"], "item", "pass")
    optimal = [oracle(g) for g in groups]
    matches = {(g[0]["item"], g[0]["pass"]): r["policy"] for g, r in zip(groups, optimal) if r}
    random = [shuffle(g, options["seed"] + 389 * i)[0] for i, g in enumerate(groups)]
    summary = summarize(measured)
    by_policy = {s["policy"]: s for s in summary}
    for s in summary:
        rows = [r for r in measured if r["policy"] == s["policy"]]
        s.update(
            medianMs=median(r["ms"] for r in rows),
            joulesPerCorrect=metrics(rows)["joulesPerCorrect"],
            routingMs=mean(r["routingMs"] for r in rows),
            oracleAgreement=sum(r.get("route") == matches.get((r["item"], r["pass"])) for r in rows)
            / s["n"]
            if all(optimal)
            else None,
            retries=sum(len(r["attempts"]) > 1 for r in rows),
            belowIdle=sum(r["belowIdle"] for r in rows),
            grossJ=mean(r["grossJ"] for r in rows)
            if all(r["grossJ"] is not None for r in rows)
            else None,
        )
    eco, large = by_policy["eco"], by_policy["large"]
    valid = (
        eco["joules"] is not None
        and (large["joules"] or 0) > 0
        and not eco["rejected"]
        and not large["rejected"]
    )
    savings = 100 * (1 - eco["joules"] / large["joules"]) if valid else None
    loss = 100 * (large["accuracy"] - eco["accuracy"])
    goal = CONFIG["target"]
    if options.get("optimizer") in ("compact-v1", "complexity-v1", "complexity-v2"):
        goal = goal | {"accuracyLossPoints": 0}
    target = goal | {
        "observedSavings": savings,
        "observedLoss": loss,
        "met": (savings >= goal["savingsPercent"] and loss <= goal["accuracyLossPoints"])
        if valid
        else None,
    }
    b = options["budget"]
    adjusted = b | {"quality": router["quality"]}
    p = router["profile"]
    rules = {"gains": p["gains"]}

    def sim(**flags):
        return replay(groups, p, adjusted, verify=options["verify"], **flags)

    variants = {
        "reference": sim(),
        "noRetrieval": sim(no_rag=True),
        "noCompression": sim(no_compression=True),
        "noVerifier": replay(groups, p, adjusted, verify=False),
        "noLearning": replay(groups, rules, b, verify=options["verify"]),
    }
    if p.get("complexity"):
        task_only = {k: v for k, v in p.items() if k != "complexity"}
        variants["taskOnly"] = replay(groups, task_only, adjusted, verify=options["verify"])
    sweep = [
        dict(quality=q, **replay(groups, p, b | {"quality": q}, verify=options["verify"]))
        for q in router["thresholds"]
    ]
    return {
        "summary": summary,
        "target": target,
        "replay": {
            "random": metrics(random),
            "oracle": metrics(optimal) if all(optimal) else None,
            "rules": replay(groups, rules, b, verify=False),
            "ablations": variants,
            "sweep": sweep,
        },
    }
