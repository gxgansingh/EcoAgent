"""Hybrid local search. Each corpus has its own in-memory FAISS index."""

import math
import re
from collections import Counter

import faiss
import numpy as np

from .settings import ROOT, clean, unsafe

STOP = {
    "a",
    "an",
    "and",
    "any",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "do",
    "does",
    "did",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "my",
    "of",
    "on",
    "or",
    "please",
    "that",
    "the",
    "this",
    "to",
    "was",
    "were",
    "what",
    "where",
    "when",
    "which",
    "who",
    "why",
    "will",
    "with",
    "would",
    "you",
    "your",
    "give",
    "tell",
    "only",
    "answer",
    "many",
    "much",
}


def words(text):
    return [s for s in re.findall(r"[^\W_]+", text.lower()) if s not in STOP]


def corpus(directory=ROOT / "knowledge"):
    docs = []
    for file in sorted(directory.iterdir()):
        if (
            file.suffix.lower() not in (".txt", ".md")
            or file.is_symlink()
            or not file.is_file()
            or file.stat().st_size > 1048576
            or unsafe(file.name)
        ):
            continue
        text = file.read_text(encoding="utf8").strip()
        heading, _, rest = text.partition("\n")
        title = clean(heading[2:]) if heading.startswith("# ") else file.name
        content = rest if heading.startswith("# ") else text
        parts = [
            chunk
            for p in re.split(r"\n\s*\n", content.strip())
            for chunk in re.findall(r"[\s\S]{1,1100}(?:\s|$)|[\s\S]{1,1100}", p)
        ]
        for i, part in enumerate(parts, 1):
            if clean(part) and not unsafe(title + " " + part):
                docs.append({"id": f"{file.name}#{i}", "title": title, "text": clean(part)})
    return docs


def rank(query, docs, bags=None):
    terms = set(words(query))
    if bags is None:
        bags = [Counter(words(d.get("title", "") + " " + d["text"])) for d in docs]
    avg = sum(b.total() for b in bags) / max(1, len(bags)) or 1
    idfs = {t: math.log((len(bags) + 1) / (sum(t in b for b in bags) + 0.5)) for t in terms}
    ranked = []
    for d, bag in zip(docs, bags):
        score = sum(
            idfs[t] * bag[t] * 2.2 / (bag[t] + 1.2 * (0.25 + 0.75 * bag.total() / avg))
            for t in sorted(terms)
        )
        matches = len(terms.intersection(bag))
        ranked.append(d | {"score": score, "coverage": matches / max(1, len(terms)), "matches": matches})
    return sorted(ranked, key=lambda d: -d["score"])


def linked_passages(query, docs, hits):
    """Expand a matched document set with up to two passages linked by title."""
    if not docs or not hits:
        return hits
    ordered = rank(query, docs)
    top = ordered[0]["score"] or 1
    hybrid = {d["id"]: max(0.0, 0.3 - i * 0.08) for i, d in enumerate(hits)}

    def name(doc):
        return re.sub(r" +\([^()]*\)$", "", doc["title"].lower()).strip()

    def mentions(term, text):
        return (
            len(term) >= 3
            and re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text.lower()) is not None
        )

    selected = []

    def quality(doc):
        title = name(doc)
        linked = any(
            title != name(other)
            and (mentions(title, other["text"]) or mentions(name(other), doc["text"]))
            for other in selected
        )
        return (
            doc["score"] / top + hybrid.get(doc["id"], 0) + 0.8 * mentions(title, query) + 1.25 * linked
        )

    while ordered and len(selected) < 3:
        doc = max(ordered, key=quality)
        if quality(doc) < 0.08:
            break
        ordered.remove(doc)
        selected.append(doc)
    return [d | {"text": d["text"][:800]} for d in selected]


def compress(query, text):
    parts = list(dict.fromkeys(s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()))
    if len(parts) < 3:
        return "\n".join(parts)
    scores = rank(query, [{"text": s, "index": i} for i, s in enumerate(parts)])
    chosen = scores[: max(2, math.ceil(0.35 * len(parts)))]
    return "\n".join(d["text"] for d in sorted(chosen, key=lambda d: d["index"]))


class Index:
    def __init__(self, docs, embed=None):
        self.docs = [d for d in docs if not unsafe(d["title"] + " " + d["text"])]
        self.embed = embed
        self.vectors = None
        if embed and self.docs:
            vectors = np.ascontiguousarray(
                [embed(d["title"] + "\n" + d["text"]) for d in self.docs], dtype="float32"
            )
            faiss.normalize_L2(vectors)
            self.vectors = faiss.IndexFlatIP(vectors.shape[1])
            self.vectors.add(vectors)

    def similarities(self, query):
        semantic = {}
        if self.vectors is not None:
            v = np.array(
                [self.embed("Represent this sentence for searching relevant passages: " + query)],
                dtype="float32",
            )
            faiss.normalize_L2(v)
            dist, order = self.vectors.search(v, len(self.docs))
            semantic = {self.docs[i]["id"]: float(s) for i, s in zip(order[0], dist[0])}
        return semantic

    def search(self, query):
        if not self.docs or not words(query):
            return []
        ranked = rank(query, self.docs)
        best = ranked[0]["score"]
        semantic = self.similarities(query)
        matches = []
        for d in ranked:
            similarity = semantic.get(d["id"], 0)
            lexical = (
                d["matches"]
                and d["coverage"] >= (0.12 if d.get("external") else 0.5)
                and d["score"] >= 0.55 * best
            )
            if lexical or similarity >= 0.74:
                matches.append(
                    d
                    | {
                        "similarity": similarity,
                        "rank": 0.6 * d["score"] / (best or 1) + 0.4 * similarity,
                    }
                )
        return sorted(matches, key=lambda d: -d["rank"])[:2]
