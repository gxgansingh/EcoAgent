"""Pinned public sampling and original local splits."""

import hashlib
import json
import re
import subprocess
from urllib.parse import urlencode

from .settings import (
    DATASETS,
    ROOT,
    Invalid,
    clean,
    encode,
    load,
    save,
    sha256,
    unsafe,
    validate,
)

MANIFEST = load(ROOT / "config/datasets.json")
SPLITS = {"train": "calibration", "validation": "development", "test": "test"}


def records(path):
    with path.open(encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()]


def lines(rows):
    return "".join(encode(r) + "\n" for r in rows)


def shuffle(items, seed):
    result = list(items)
    for i in range(len(result) - 1, 0, -1):
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        j = (seed * (i + 1)) >> 32
        result[i], result[j] = result[j], result[i]
    return result


def ready():
    return (DATASETS / "manifest.json").is_file() and all(
        (DATASETS / (s["name"] + ".jsonl")).is_file() for s in MANIFEST
    )


def public_set(meta):
    name = meta["name"]
    category = {"gsm8k": "reasoning", "mmlu": "choice", "hotpotqa": "qa"}[name]
    rows = []
    seen = set()
    for offset in range(0, 1000, 100):
        params = urlencode(
            {
                "dataset": meta["repo"],
                "config": meta["config"],
                "split": meta["split"],
                "offset": offset,
                "length": 100,
            }
        )
        raw = subprocess.check_output(
            [
                "curl",
                "-fsSL",
                "--retry",
                "3",
                "--max-time",
                "90",
                "https://datasets-server.huggingface.co/rows?" + params,
            ]
        )
        for item in json.loads(raw)["rows"]:
            r, idx = item["row"], item["row_idx"]
            q = clean(r["question"])
            if not q or len(q) > 4000 or q in seen or unsafe(q):
                continue
            seen.add(q)
            answer = r["answer"]
            docs = []
            if name == "mmlu":
                if len(r["choices"]) != 4 or answer not in range(4):
                    continue
                q += "".join(f"\n{letter}) {v}" for letter, v in zip("ABCD", r["choices"]))
                answer = "ABCD"[answer]
            elif name == "gsm8k":
                answer = answer.split("####")[-1].strip().replace(",", "")
                if not re.fullmatch(r"-?\d+(?:\.\d+)?", answer):
                    continue
            else:
                for i, title in enumerate(r["context"]["title"]):
                    text = clean(" ".join(r["context"]["sentences"][i]))[:1400]
                    if not unsafe(title + " " + text):
                        docs.append({"title": clean(title), "id": f"{name}-{idx}-{i}", "text": text})
            if len(q) > 6000 or unsafe(q) or not answer:
                continue
            row = {"id": f"{name}-{idx}", "dataset": name, "category": category, "query": q}
            if name == "hotpotqa":
                row["documents"] = docs
            rows.append(row | {"answers": [str(answer)]})
            if len(rows) == 300:
                return rows
    raise Invalid("Incomplete dataset " + name)


def download_datasets():
    DATASETS.mkdir(exist_ok=True, parents=True)
    for meta in MANIFEST:
        path = DATASETS / (meta["name"] + ".jsonl")
        if not path.exists():
            data = lines(public_set(meta)).encode()
            if hashlib.sha256(data).hexdigest() != meta["sha256"]:
                raise Invalid(f"{path.name} no longer matches the pinned dataset.")
            with path.open("xb") as f:
                f.write(data)
        if sha256(path) != meta["sha256"]:
            raise Invalid("Dataset checksum mismatch: " + path.name)
        print("Verified", path.name, meta["rows"])
    save(DATASETS / "manifest.json", MANIFEST)


def suite(suite="local", size=300, seed=42):
    sets = {k: [] for k in SPLITS}
    if suite == "public":
        if not ready():
            raise Invalid("Run python -m ecoagent datasets first.")
        if load(DATASETS / "manifest.json") != MANIFEST:
            raise Invalid("Unexpected dataset manifest.")
        if size % 5 or not 5 <= size <= 300:
            raise Invalid("Use a multiple of five between 5 and 300.")
        for meta in MANIFEST:
            path = DATASETS / (meta["name"] + ".jsonl")
            if sha256(path) != meta["sha256"]:
                raise Invalid("Dataset mismatch: " + path.name)
            group = shuffle(records(path), seed)[:size]
            n = size // 5
            sets["train"] += group[: 3 * n]
            sets["validation"] += group[3 * n : 4 * n]
            sets["test"] += group[4 * n :]
    elif suite == "local":
        for key, name in SPLITS.items():
            sets[key] = [
                r | {"id": name + "-" + r["id"], "dataset": "local"}
                for r in records(ROOT / "data" / (name + ".jsonl"))
            ]
    else:
        raise Invalid("Unknown suite.")
    seen = set()
    for items in sets.values():
        for item in items:
            key = " ".join(validate(item)["query"].lower().split())
            if (
                key in seen
                or not item.get("answers")
                or not all(isinstance(v, str) and v.strip() for v in item["answers"])
            ):
                raise Invalid("Repeated or invalid question " + item["id"])
            seen.add(key)
    return sets


def normalize(text):
    return re.sub(r"[.!。]+$", "", " ".join(clean(text).lower().split())).strip()


def score(text, item):
    answer = normalize(text)
    if item["category"] == "choice":
        match = re.fullmatch(r"\(?([a-z])(?:[.)]\s*(.*))?", answer)
        if not match:
            return False
        answer, suffix = match.groups()
        choices = re.findall(r"\b([A-Z])[.)]\s*(.*?)(?=\s+[A-Z][.)]\s|$)", item["query"])
        if suffix and not any(k.lower() == answer and normalize(v) == suffix for k, v in choices):
            return False
    if item["category"] == "reasoning":
        last = normalize(text.strip().split("\n")[-1])
        if re.fullmatch(r"-?\d+(?:\.\d+)?", last):
            answer = last
    return any(answer == normalize(s) for s in item["answers"])
