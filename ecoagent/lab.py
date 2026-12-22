"""SQLite history and an explicitly enabled, short-lived in-memory response cache."""

import json
import os
import sqlite3
import time
from copy import deepcopy
from threading import RLock

from .agent import base_row, infer
from .energy import carbon, corrected
from .routing import observe
from .settings import STORAGE, Session, encode, fingerprint, private, redact, validate


class History:
    def __init__(self, path=None):
        STORAGE.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            path or os.getenv("ECO_LAB_DB", STORAGE / "lab.sqlite"), check_same_thread=False
        )
        self.lock = RLock()
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS lab (id TEXT PRIMARY KEY, data TEXT NOT NULL, rating INTEGER)"
        )
        self.clean()

    def clean(self):
        with self.lock, self.db:
            for key, data in self.db.execute("SELECT id,data FROM lab").fetchall():
                row = json.loads(data)
                safe = private(row)
                if safe != row:
                    self.db.execute("UPDATE lab SET data=? WHERE id=?", (encode(safe), key))

    def add(self, row):
        with self.lock, self.db:
            self.db.execute("INSERT INTO lab (id,data) VALUES (?,?)", (row["id"], encode(private(row))))

    def rate(self, key, value):
        with self.lock, self.db:
            return self.db.execute("UPDATE lab SET rating=? WHERE id=?", (value, key)).rowcount == 1

    def rows(self, limit=-1):
        with self.lock:
            return [
                private(json.loads(data)) | {"rating": None if rating is None else bool(rating)}
                for data, rating in self.db.execute(
                    "SELECT data,rating FROM lab ORDER BY rowid DESC LIMIT ?", (limit,)
                )
            ]

    def profile(self, base):
        profile = deepcopy(base)
        for row in self.rows():
            observe(profile, row, row["rating"])
        return profile

    def close(self):
        self.db.close()


class Lab:
    def __init__(self, history, registry):
        self.history = history
        self.registry = registry
        self.cache = {}
        self.session = Session()

    def prepare(self, body):
        req = validate(body)
        self.session.constrain(req["budget"])
        model = self.registry.model
        if (
            not body.get("preset")
            and "quality" not in body.get("budget", {})
            and model["quality"] is not None
        ):
            req["budget"]["quality"] = model["quality"]
        return req

    def run(self, runtime, req, options, signal, emit):
        model = self.registry.model
        verify = options.get("verify") is not False
        cache = options.get("cache") is True and all(
            redact(req[k]) == req[k] for k in ("query", "context")
        )
        key = fingerprint([req, model["version"], verify]) if cache else None
        row = None
        if cache:
            with runtime.meter.start() as w:
                stamp = time.monotonic()
                for old in [k for k, v in self.cache.items() if v[0] <= stamp]:
                    self.cache.pop(old, None)
                hit = self.cache.get(key)
            if hit:
                met = corrected(w.result, runtime.idle)
                row = (
                    base_row(req, model["version"])
                    | met
                    | hit[1]
                    | {
                        "input": 0,
                        "output": 0,
                        "tokens": 0,
                        "saved": 0,
                        "cached": True,
                        "status": "completed",
                        "reason": "cache",
                        "why": "Reused a recent answer with matching settings. No model ran.",
                        "candidates": [],
                        "hits": [],
                        "violations": [],
                        "verified": met["joules"] is not None,
                        "carbon": carbon(met["joules"], req["budget"]["intensity"]),
                        "carbonUnit": "mg CO2",
                    }
                )
        if row is None:
            row = infer(
                runtime,
                req,
                profile=self.history.profile(model["profile"]),
                version=model["version"],
                check=verify,
                remaining=self.session.remaining,
                signal=signal,
                emit=emit,
            )
            if (
                cache
                and row["status"] == "completed"
                and not row.get("warning")
                and "[" not in row["answer"]
            ):
                if len(self.cache) >= 64:
                    self.cache.pop(next(iter(self.cache)), None)
                self.cache[key] = (
                    time.monotonic() + 300,
                    {
                        k: row[k]
                        for k in ("answer", "kind", "difficulty", "needsDocuments", "model", "route")
                    },
                )
        self.session.charge(row)
        self.history.add(row)
        return private(row) | {"remaining": self.session.remaining}
