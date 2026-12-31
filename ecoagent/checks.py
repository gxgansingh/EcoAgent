"""Functional checks on JSON examples. No Python execution or access to the project database."""

import ast
import json
import keyword
import math
import operator
import re
import sqlite3
from contextlib import closing

from .settings import Invalid, encode

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,62}")
BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
TESTS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.Gt: operator.gt,
    ast.LtE: operator.le,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
CALLS = {
    "abs": abs,
    "sum": sum,
    "len": len,
    "min": min,
    "max": max,
    "round": round,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "sorted": sorted,
}
TEXT = {
    f.__name__: f
    for f in (
        str.strip,
        str.lstrip,
        str.rstrip,
        str.lower,
        str.upper,
        str.split,
        str.rsplit,
        str.startswith,
        str.endswith,
        str.replace,
        str.removeprefix,
        str.removesuffix,
        str.count,
        str.find,
        str.casefold,
        str.join,
        str.partition,
        str.rpartition,
    )
}
SQL_FUNCTIONS = {
    "abs",
    "avg",
    "cast",
    "ceil",
    "coalesce",
    "count",
    "date",
    "datetime",
    "dense_rank",
    "floor",
    "group_concat",
    "ifnull",
    "iif",
    "instr",
    "julianday",
    "lag",
    "lead",
    "length",
    "like",
    "lower",
    "ltrim",
    "max",
    "min",
    "nullif",
    "rank",
    "round",
    "row_number",
    "rtrim",
    "strftime",
    "substr",
    "substring",
    "sum",
    "time",
    "total",
    "trim",
    "typeof",
    "unixepoch",
    "upper",
}


def bounded(value):
    if value is None or type(value) is bool:
        return value
    if type(value) in (float, int) and abs(value) < 10**30:
        return value
    if type(value) is str and len(value) <= 1024:
        return value
    if type(value) in (dict, list, tuple) and len(value) <= 128:
        return value
    raise ValueError


def expression(code, variables, *, extended=False):
    """Interpret a bounded expression with direct dispatch to supported operations only."""
    if len(code) > 1500:
        raise ValueError
    tree = ast.parse(code, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 120:
        raise ValueError
    # The extended scorer allows one bounded loop. No nesting, async iteration,
    # arbitrary iterators, bytecode execution or writes to the caller's inputs.
    loops = [n for n in ast.walk(tree) if isinstance(n, ast.comprehension)]
    if len(loops) > 1 or (loops and not extended):
        raise ValueError
    bindings = {}

    def collect(node):
        (clause,) = node.generators
        if clause.is_async or not isinstance(clause.target, ast.Name):
            raise ValueError
        seq = get(clause.iter)
        if type(seq) not in (list, tuple, str) or len(seq) > 128:
            raise ValueError
        result = []
        try:
            for item in seq:
                bindings[clause.target.id] = bounded(item)
                if all(get(condition) for condition in clause.ifs):
                    result.append(get(node.elt))
        finally:
            bindings.clear()
        return result

    def get(n):
        return bounded(read(n))

    def read(n):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in bindings:
                return bindings[n.id]
            return variables[n.id]
        if extended and isinstance(n, ast.ListComp):
            return collect(n)
        if isinstance(n, ast.IfExp):
            return get(n.body if get(n.test) else n.orelse)
        if isinstance(n, ast.UnaryOp):
            fn = {ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos}[type(n.op)]
            return fn(get(n.operand))
        if isinstance(n, ast.BoolOp):
            for item in n.values:
                val = get(item)
                if bool(val) == isinstance(n.op, ast.Or):
                    return val
            return val
        if isinstance(n, ast.Compare):
            a = get(n.left)
            for op, comp in zip(n.ops, n.comparators):
                b = get(comp)
                if isinstance(op, (ast.Is, ast.IsNot)) and b is not None and type(b) is not bool:
                    raise ValueError
                if not TESTS[type(op)](a, b):
                    return False
                a = b
            return True
        if isinstance(n, ast.BinOp):
            a, b = get(n.left), get(n.right)
            if isinstance(n.op, ast.Add) and type(a) is type(b) and type(a) in (str, list):
                return a + b
            if type(a) not in (int, float) or type(b) not in (int, float):
                raise ValueError
            if extended and isinstance(n.op, ast.LShift) and type(a) is type(b) is int and 0 <= b <= 64:
                return a << b
            if isinstance(n.op, ast.Pow) and not (type(b) is int and -16 <= b <= 16):
                raise ValueError
            return BINARY[type(n.op)](a, b)
        if isinstance(n, (ast.Tuple, ast.List)):
            return [get(x) for x in n.elts] if isinstance(n, ast.List) else tuple(get(x) for x in n.elts)
        if isinstance(n, ast.Subscript):
            sub = n.slice
            key = (
                slice(*(get(v) if v else None for v in (sub.lower, sub.upper, sub.step)))
                if isinstance(sub, ast.Slice)
                else get(sub)
            )
            return get(n.value)[key]
        if isinstance(n, ast.Call) and len(n.args) <= 6:
            if extended and isinstance(n.func, ast.Name):
                name = n.func.id
                if name in variables or name in bindings:
                    raise ValueError
                if name == "next" and len(n.args) in (1, 2) and not n.keywords:
                    source = n.args[0]
                    if (
                        isinstance(source, ast.Call)
                        and isinstance(source.func, ast.Name)
                        and source.func.id == "iter"
                        and len(source.args) == 1
                        and not source.keywords
                    ):
                        values = get(source.args[0])
                    elif isinstance(source, ast.GeneratorExp):
                        values = collect(source)
                    else:
                        raise ValueError
                    if type(values) not in (list, tuple, str):
                        raise ValueError
                    default = get(n.args[1]) if len(n.args) > 1 else None
                    if not values and len(n.args) == 1:
                        raise ValueError
                    return values[0] if values else default
                reducers = {"sum": sum, "min": min, "max": max, "any": any, "all": all, "sorted": sorted}
                if name in reducers and len(n.args) == 1 and not n.keywords:
                    arg = n.args[0]
                    values = collect(arg) if isinstance(arg, ast.GeneratorExp) else get(arg)
                    return reducers[name](values)
                if name == "len" and len(n.args) == 1 and not n.keywords:
                    arg = n.args[0]
                    if (
                        isinstance(arg, ast.Call)
                        and isinstance(arg.func, ast.Name)
                        and arg.func.id == "set"
                        and len(arg.args) == 1
                        and not arg.keywords
                    ):
                        return len(set(get(arg.args[0])))
            if any(kw.arg not in ("default", "reverse", "ndigits", "maxsplit") for kw in n.keywords):
                raise ValueError
            kwargs = {kw.arg: get(kw.value) for kw in n.keywords}
            if len(kwargs) != len(n.keywords):
                raise ValueError
            args = [get(v) for v in n.args]
            if isinstance(n.func, ast.Name):
                if n.func.id == "round" and len(args) > 1 and abs(args[1]) > 100:
                    raise ValueError
                return CALLS[n.func.id](*args, **kwargs)
            if isinstance(n.func, ast.Attribute):
                obj = get(n.func.value)
                if (
                    extended
                    and type(obj) is int
                    and n.func.attr == "bit_length"
                    and not args
                    and not kwargs
                ):
                    return obj.bit_length()
                if type(obj) is str:
                    return TEXT[n.func.attr](obj, *args, **kwargs)
                if type(obj) is list and n.func.attr == "count" and not kwargs:
                    return obj.count(*args)
                if type(obj) is dict and n.func.attr == "get" and not kwargs:
                    return obj.get(*args)
        raise ValueError

    return get(tree.body)


def query(sql, schema, tables):
    """Execute one read-only SELECT in a new memory database with no extensions or file access."""
    if not re.match(r"(?i)^(select|with)\b", sql.strip()) or len(sql) > 4000:
        raise ValueError
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        for name, cols in schema.items():
            if (
                not NAME.fullmatch(name)
                or not cols
                or not all(
                    NAME.fullmatch(k) and v in ("INTEGER", "REAL", "TEXT") for k, v in cols.items()
                )
            ):
                raise ValueError
            declarations = ", ".join(f'"{k}" {v}' for k, v in cols.items())
            db.execute(f'CREATE TABLE "{name}" ({declarations})')
            db.executemany(f'INSERT INTO "{name}" VALUES ({",".join("?" for _ in cols)})', tables[name])
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 65536)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 32)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 40)
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 8)

        def allowed(action, arg, detail, database, source):
            if (
                action == sqlite3.SQLITE_SELECT
                or (action == sqlite3.SQLITE_READ and arg in schema and database in ("main", None))
                or (action == sqlite3.SQLITE_FUNCTION and detail in SQL_FUNCTIONS)
            ):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        db.set_authorizer(allowed)
        ticks = iter(range(1000))
        db.set_progress_handler(lambda: next(ticks, None) is None, 500)
        records = db.execute(sql).fetchmany(257)
        if len(records) > 256:
            raise ValueError
        return [list(r) for r in records]


def clean_answer(answer, language):
    value = answer.strip()
    match = re.fullmatch(
        r"\x60\x60\x60(?:sql|sqlite|python|py)?\s*\n(.*?)\n\x60\x60\x60",
        value,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        value = match[1].strip()
    if language == "python":
        value = value.removeprefix("return ").strip()
        if re.fullmatch(r"\x60[^\x60\n]+\x60", value):
            value = value[1:-1]
    return value


def equal(a, b):
    if type(a) in (float, int) and type(b) in (float, int):
        return a == b if type(a) is type(b) is int else math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-9)
    if type(a) is type(b) is list:
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def passes(code, checks, *, extended=False):
    try:
        for data, expected in checks["cases"]:
            actual = (
                expression(code, data, extended=extended)
                if checks["language"] == "python"
                else query(code, checks["schema"], data)
            )
            if not equal(actual, expected):
                return False
        return bool(checks["cases"])
    except (
        KeyError,
        ValueError,
        SyntaxError,
        TypeError,
        ArithmeticError,
        LookupError,
        RecursionError,
        sqlite3.Error,
    ):
        return False


def validate(checks):
    try:
        if (
            not isinstance(checks, dict)
            or checks["language"] not in ("python", "sqlite")
            or len(encode(checks)) > 80000
        ):
            raise ValueError
        sql = checks["language"] == "sqlite"
        cases = checks["cases"]
        if not isinstance(cases, list) or not 2 <= len(cases) <= 24:
            raise ValueError
        inputs = cases[0][0]
        if not isinstance(inputs, dict) or not inputs or not all(NAME.fullmatch(k) for k in inputs):
            raise ValueError
        if len({json.dumps(data, sort_keys=True) for data, _ in cases}) != len(cases):
            raise ValueError
        for data, expected in cases:
            if not isinstance(data, dict) or data.keys() != inputs.keys():
                raise ValueError
            if sql:
                if (
                    checks["schema"].keys() != data.keys()
                    or len(data) > 12
                    or not isinstance(expected, list)
                    or len(expected) > 256
                    or not all(isinstance(row, list) and 0 < len(row) <= 32 for row in expected)
                ):
                    raise ValueError
                for key, rows in data.items():
                    if (
                        not isinstance(rows, list)
                        or len(rows) > 256
                        or not isinstance(checks["schema"][key], dict)
                        or len(checks["schema"][key]) > 32
                        or any(not isinstance(row, list) for row in rows)
                    ):
                        raise ValueError
                query("SELECT 1", checks["schema"], data)
            else:
                if any(keyword.iskeyword(name) for name in data):
                    raise ValueError
                for value in data.values():
                    bounded(value)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
    ):
        raise Invalid(
            "Supply python or sqlite checks with 2–24 distinct [input object, expected output] pairs."
        ) from None
    return checks


def prompt(task, checks):
    if checks["language"] == "python":
        names = ", ".join(
            k + " (" + " or ".join(sorted({type(data[k]).__name__ for data, _ in checks["cases"]})) + ")"
            for k in checks["cases"][0][0]
        )
        spec = f"Python 3. Parameters: {names}. Return ONLY one Python expression using these variables. No assignment, function definition, imports, code fences or explanation."
    else:
        ddl = "\n".join(
            f'CREATE TABLE "{name}" (' + ", ".join(f'"{k}" {v}' for k, v in cols.items()) + ");"
            for name, cols in checks["schema"].items()
        )
        spec = "SQLite. Return ONLY one read-only SELECT query. No code fences or explanation.\n" + ddl
    return task.strip() + "\n\x60\x60\x60text\n" + spec + "\n\x60\x60\x60"
