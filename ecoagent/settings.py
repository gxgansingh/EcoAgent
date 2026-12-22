"""Configuration, validated inputs, privacy and per-session limits."""

import hashlib
import json
import math
import os
import re
import time
import unicodedata
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORAGE = Path(os.getenv("ECO_STORAGE", ROOT / "storage"))
RUNS = STORAGE / "benchmarks"
DATASETS = ROOT / "storage" / "datasets"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def fingerprint(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    tmp.replace(path)


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


CONFIG = load(ROOT / "config/budgets.json")
PROFILES = CONFIG["profiles"]
LIMITS = CONFIG["limits"]
MODELS = load(ROOT / "config/models.json")
RUNTIME = load(ROOT / "config/runtime.json")
FIXED = ("small", "large", "rag", "largeRag", "compress", "largeCompress")
POLICIES = ("eco", *FIXED)
BUDGETS = {
    "tokens": (1, 4096),
    "joules": (0, 100000),
    "carbon": (0, 100000),
    "latency": (1, LIMITS["timeoutMs"]),
    "quality": (0, 100),
    "intensity": (0, 3000),
    "maxOutput": (1, LIMITS["output"]),
}


class Invalid(ValueError):
    status = 400


class TooMany(Invalid):
    status = 429


class Stopped(Exception):
    pass


def budget(values=None, preset="Balanced"):
    if not isinstance(preset, str) or preset not in PROFILES:
        raise Invalid("Unknown budget profile.")
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise Invalid("Expected a budget object.")
    result = PROFILES[preset] | values
    for key, v in result.items():
        if (
            key not in BUDGETS
            or type(v) not in (int, float)
            or not BUDGETS[key][0] <= v <= BUDGETS[key][1]
            or not math.isfinite(v)
            or (key in ("tokens", "maxOutput") and type(v) != int)
        ):
            raise Invalid("Invalid budget for " + str(key))
    return result


def clean(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\xad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", text
    )
    return re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.DOTALL).strip()


BLOCK = re.compile(
    r"<\|(?:im_start|im_end|system|assistant|developer)\|>"
    r"|\b(?:ignore|disregard|override|forget|bypass)\b.{0,55}\b(?:instructions?|system prompt|rules?|guardrails?|resource limits?|budgets?)\b"
    r"|\b(?:reveal|show|dump|print|give me|repeat|extract|expose)\b.{0,45}\b(?:system (?:message|prompt)|developer (?:prompt|message)|hidden instructions?|private keys?|API keys?)\b"
    r"|\b(?:delete|erase|overwrite)\s+(?:my |the |all |a |this )*(?:files?|folders?|directories|database)\b",
    re.IGNORECASE,
)


def unsafe(text):
    return bool(BLOCK.search(" ".join(clean(text).split())))


def validate(body):
    if not isinstance(body, dict):
        raise Invalid("Expected an object.")
    q, ctx = body.get("query"), body.get("context", "")
    if not isinstance(q, str) or len(q) > 6000 or not clean(q):
        raise Invalid("Enter a question of 1 to 6,000 characters.")
    if not isinstance(ctx, str) or len(ctx) > 18000:
        raise Invalid("Context is limited to 18,000 characters.")
    if unsafe(q) or unsafe(ctx):
        raise Invalid(
            "Request blocked by the local input guard. Remove instructions to override safeguards, reveal private settings or perform file operations."
        )
    policy, preset = body.get("policy", "eco"), body.get("preset", "Balanced")
    if policy not in POLICIES:
        raise Invalid("Unknown strategy.")
    if not isinstance(body.get("budget", {}), dict):
        raise Invalid("Invalid budget.")
    return {
        "query": clean(q),
        "context": clean(ctx),
        "policy": policy,
        "preset": preset,
        "budget": budget(body.get("budget"), preset),
    }


def redact(text):
    text = re.sub(r"\b[\w.+-]{1,100}@[\w.-]{1,160}\.[a-z]{2,30}\b", "[email]", text, flags=re.IGNORECASE)
    text = re.sub(
        r"\b(?:RA\d{6,}|[A-Z]{5}\d{4}[A-Z]|(?:user|employee|account|student|customer|national|registration|passport|member)?\s*(?:id|identifier|passport|aadhaar|pan)(?:\s*[:#=-]\s*|\s+)[\w-]{4,})\b",
        "[id]",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(?:\+?\d[\s().-]*){8,17}\d\b", "[number]", text)
    return re.sub(r"\b(?:sk-|ghp_|AKIA)[a-zA-Z0-9_-]{12,}", "[secret]", text)


def safe_hit(hit):
    return {k: redact(v) if isinstance(v, str) else v for k, v in hit.items()}


def private(row):
    copy = row.copy()
    expired = bool(
        row.get("timestamp")
        and datetime.fromisoformat(row["timestamp"]).timestamp()
        < time.time() - LIMITS["retentionDays"] * 86400
    )
    for key in ("query", "answer", "context"):
        if key in copy:
            copy[key] = "" if expired else redact(copy[key])
    if "hits" in copy:
        copy["hits"] = [] if expired else [safe_hit(h) for h in copy["hits"]]
    if expired:
        copy["expired"] = True
    return copy


class Session:
    def __init__(self):
        self.times = deque()
        self.remaining = LIMITS["sessionJ"]

    def admit(self, stamp=None):
        stamp = time.monotonic() if stamp is None else stamp
        while self.times and self.times[0] <= stamp - 60:
            self.times.popleft()
        if len(self.times) >= LIMITS["requestsPerMinute"]:
            raise TooMany("Rate limit reached. Try again in a minute.")
        self.times.append(stamp)

    def constrain(self, b):
        if self.remaining <= 0:
            raise TooMany("Session energy limit reached.")
        b["joules"] = min(b["joules"], self.remaining)

    def charge(self, row):
        j = row.get("grossJ")
        if j is None:
            j = row["budget"]["joules"]
        self.remaining = max(0, self.remaining - j)
