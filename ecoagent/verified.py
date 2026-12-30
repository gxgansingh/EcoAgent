"""Local proofs for narrowly scoped requests. Never execute a submitted program or import its modules."""

import ast
import operator
import re
from http import HTTPStatus
from pathlib import Path

from .codebase import sources

VERSION = 1
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
SHORT = re.compile(
    r"\b(?:reply|respond|answer|return)(?: with)? only (?:the |an? )?([\w -]+)[.!]?\s*$", re.IGNORECASE
)
PYFILE = re.compile(r"(?<![\w./\\-])([\w./-]+\.py)\b")
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
PURE = {"min": min, "max": max, "sum": sum, "sorted": sorted, "len": len, "abs": abs, "ord": ord}
METHODS = {
    "upper": str.upper,
    "lower": str.lower,
    "count": str.count,
    "find": str.find,
    "strip": str.strip,
    "startswith": str.startswith,
    "endswith": str.endswith,
}


def _bounded(item):
    if type(item) in (int, bool) and abs(item) < 2**63:
        return item
    if type(item) in (str, tuple, list) and len(item) <= 512:
        return item
    raise ValueError


def _value(node, env):
    """Only built-in scalars and flat sequences. No eval, arbitrary attributes or dynamic calls."""

    def read(child):
        return _value(child, env)

    if isinstance(node, ast.Constant):
        return _bounded(node.value)
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [read(x) for x in node.elts]
        if all(type(x) in (int, str, bool) for x in items):
            return _bounded(tuple(items) if isinstance(node, ast.Tuple) else items)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _bounded(-read(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        a, b = read(node.left), read(node.right)
        if type(a) is int and type(b) is int:
            return _bounded(OPS[type(node.op)](a, b))
    if isinstance(node, ast.Subscript):
        target = read(node.value)
        sub = node.slice
        if isinstance(sub, ast.Slice):
            return target[
                slice(*(read(arg) if arg else None for arg in (sub.lower, sub.upper, sub.step)))
            ]
        return target[read(sub)]
    if isinstance(node, ast.Call) and not node.keywords and len(node.args) <= 3:
        fn = node.func
        args = [read(x) for x in node.args]
        if isinstance(fn, ast.Name) and fn.id in PURE and len(args) == 1:
            return _bounded(PURE[fn.id](*args))
        if isinstance(fn, ast.Attribute) and fn.attr in METHODS:
            value = read(fn.value)
            if type(value) is str:
                return _bounded(METHODS[fn.attr](value, *args))
    raise ValueError


def trace(program):
    if len(program) > 2000:
        return None
    try:
        tree = ast.parse(program)
        if sum(1 for _ in ast.walk(tree)) > 160:
            return None
        *setup, last = tree.body
        env = {}
        for line in setup:
            if (
                not isinstance(line, ast.Assign)
                or len(line.targets) != 1
                or not isinstance(line.targets[0], ast.Name)
            ):
                return None
            name = line.targets[0].id
            if name in PURE or name == "print":
                return None
            env[name] = _value(line.value, env)
        if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call):
            call = last.value
            if (
                isinstance(call.func, ast.Name)
                and call.func.id == "print"
                and len(call.args) == 1
                and not call.keywords
            ):
                result = _value(call.args[0], env)
                if type(result) in (int, str, bool):
                    return str(result)
    except (SyntaxError, ValueError, TypeError, ArithmeticError, KeyError, IndexError, RecursionError):
        pass
    return None


def _literal(node):
    if isinstance(node, ast.Constant) and type(node.value) in (str, int, bool, float, type(None)):
        return str(node.value)
    return None


def _branch(node, question):
    """Resolve an if-expression only when every flag on the selected path is given."""
    while isinstance(node, ast.IfExp):
        test = node.test
        if not isinstance(test, ast.Name):
            return None
        name = re.escape(test.id)
        flags = re.findall(rf"\b{name}\s*(?:is|==|=)\s*(true|false)\b", question, re.IGNORECASE)
        if re.search(rf"\b(?:to|for) (?:a |an )?{name}\b", question, re.IGNORECASE):
            flags.append("true")
        if len(flags) != 1:
            return None
        node = node.body if flags[0].lower() == "true" else node.orelse
    return _literal(node)


def _fields(function):
    for stmt in function.body:
        if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Dict):
            for key, value in zip(stmt.value.keys, stmt.value.values):
                if isinstance(key, ast.Constant) and type(key.value) is str:
                    yield key.value, value
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if isinstance(call.func, ast.Attribute) and call.func.attr == "update" and not call.args:
                for item in call.keywords:
                    if item.arg:
                        yield item.arg, item.value


def _field_lookup(function, q):
    if re.search(r"\b(?:not|except|excluding|after|before|instead)\b", q, re.IGNORECASE):
        return None
    candidates = []
    for field, node in _fields(function):
        if isinstance(node, ast.IfExp) and re.search(rf"\b{re.escape(field)}\b", q):
            value = _branch(node, q)
            if value is not None:
                candidates.append((value, node.lineno, "conditional expression"))
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            incoming = _literal(node.slice)
            if not incoming or not re.search(
                r"\b(?:result|output|destination|dictionary) key\b", q, re.IGNORECASE
            ):
                continue
            # Compare the actual input field of the copy, including unit and channel.
            explicit = re.search(rf"\b{re.escape(incoming)}\b", q)
            unit = re.search(r"\b(cpu|gpu) (joules?|watts?)\b", q, re.IGNORECASE)
            if unit and re.search(r"\b(original|raw|unadjusted|idle)\b", q, re.IGNORECASE):
                explicit = incoming.casefold() == (unit[1] + unit[2][0]).casefold()
            if explicit:
                candidates.append((field, node.lineno, "input-to-output mapping"))
    return candidates[0] if len(candidates) == 1 else None


def lookup(q, source):
    """Resolve a unique named definition, including common signature queries."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    functions = [
        n for n in tree.body if isinstance(n, FUNCTION) and re.search(rf"\b{re.escape(n.name)}\b", q)
    ]
    if len(functions) != 1:
        return None
    fn = functions[0]
    args = fn.args
    positional = args.posonlyargs + args.args
    if match := re.search(r"\b(\w+) (?:positional )?(?:parameter|argument)\b", q, re.IGNORECASE):
        word = match[1].lower()
        if (
            word in ORDINALS
            and ORDINALS.index(word) < len(positional)
            and not re.search(r"\b(call|pass|passes|from the end|last)\b", q, re.IGNORECASE)
        ):
            return positional[ORDINALS.index(word)].arg, fn.lineno, "function signature"
    if re.search(r"\bdefault\b", q, re.IGNORECASE):
        params = positional[len(positional) - len(args.defaults) :] + args.kwonlyargs
        vals = args.defaults + args.kw_defaults
        selected = [d for a, d in zip(params, vals) if re.search(rf"\b{re.escape(a.arg)}\b", q)]
        if len(selected) == 1 and (value := _literal(selected[0])) is not None:
            return value, selected[0].lineno, "parameter default"
    if (
        re.search(r"\bhow many (?:positional )?parameters\b", q, re.IGNORECASE)
        and not args.vararg
        and not args.kwarg
        and not re.search(r"\b(optional|required|excluding|without)\b", q, re.IGNORECASE)
    ):
        count = len(positional) + (0 if "positional" in q.lower() else len(args.kwonlyargs))
        return str(count), fn.lineno, "parameter count"
    return _field_lookup(fn, q)


def _source(question, info, root, cancel):
    names = PYFILE.findall(question)
    if len(names) != 1 or ".." in names[0].split("/"):
        return None
    name = names[0]
    # Reuse the indexer's Git allowlist, size, link and sensitive-content filters.
    files = [
        (path, text)
        for path, _, text in sources(Path(root).resolve(), cancel)
        if path == name or path.endswith("/" + name)
    ]
    if len(files) != 1 or not any(m["path"] == files[0][0] for m in info["matches"]):
        return None
    if found := lookup(question, files[0][1]):
        value, line, kind = found
        return value, f"Verified {kind} in the indexed Python source at line {line}."
    return None


def proof(prompt, info, root, cancel):
    """Return a supported exact answer and an explanation, otherwise abstain."""
    heading, _, body = prompt.strip().partition("\n")
    fmt = SHORT.search(heading)
    if not fmt or len(prompt) > 2000:
        return None
    question = heading[: fmt.start()].strip().replace("\x60", "")
    result = None
    if info and not body:
        result = _source(question, info, root, cancel)
    elif body and re.fullmatch(
        r"What does (?:this|the following) Python(?: 3)? (?:code|snippet) print\?",
        question,
        re.IGNORECASE,
    ):
        if body.startswith("\x60\x60\x60") and body.endswith("\x60\x60\x60"):
            body = body.partition("\n")[2][:-3]
        value = trace(body)
        if value is not None:
            result = value, "Verified a bounded Python expression without running the supplied code."
    elif match := re.fullmatch(
        r"(?:which|what) HTTP status code (?:means|stands for|indicates) ([A-Za-z '-]+)\?",
        question,
        re.IGNORECASE,
    ):
        for status in HTTPStatus:
            if status.phrase.casefold() == match[1].casefold():
                result = (
                    str(status.value),
                    "Matched the complete reason phrase in Python's HTTP status registry.",
                )
    if result and re.fullmatch(r"[-\w.]{1,96}", result[0]):
        if "integer" in fmt[1].lower() and not re.fullmatch(r"-?\d+", result[0]):
            return None
        return result
    return None
