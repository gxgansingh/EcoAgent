"""Phase 9 expression support. Lower bounded iteration to the existing AST interpreter."""

import ast

from . import checks


class SequenceLowering(ast.NodeTransformer):
    """Replace only explicitly allowed, bounded sequence sources. No Python evaluation."""

    def __init__(self, variables):
        self.values = dict(variables)
        self.serial = 0

    def operand(self, node):
        return checks.expression(ast.unparse(node), self.values, extended=True)

    def bind(self, value):
        name = f"_bounded_{self.serial}"
        self.serial += 1
        self.values[name] = checks.bounded(value)
        return ast.Name(id=name, ctx=ast.Load())

    def source(self, node):
        if (
            not isinstance(node, ast.Call)
            or not isinstance(node.func, ast.Name)
            or node.func.id not in ("range", "zip", "enumerate", "map")
        ):
            data = self.operand(node)
            if type(data) not in (list, tuple, str) or len(data) > 128:
                raise ValueError
            return data
        name = node.func.id
        if node.keywords or name in self.values:
            raise ValueError
        if name == "range" and 1 <= len(node.args) <= 3:
            args = [self.operand(a) for a in node.args]
            if not all(type(n) is int for n in args):
                raise ValueError
            seq = range(*args)
            if len(seq) > 128:
                raise ValueError
            return list(seq)
        if name == "zip" and 2 <= len(node.args) <= 4:
            return list(zip(*(self.source(a) for a in node.args)))
        if name == "enumerate" and len(node.args) in (1, 2):
            start = self.operand(node.args[1]) if len(node.args) == 2 else 0
            if type(start) is not int:
                raise ValueError
            return list(enumerate(self.source(node.args[0]), start))
        if name == "map" and len(node.args) == 2 and isinstance(node.args[0], ast.Name):
            fn = node.args[0].id
            if fn not in ("abs", "len", "int", "float", "str", "bool") or fn in self.values:
                raise ValueError
            return [checks.bounded(checks.CALLS[fn](item)) for item in self.source(node.args[1])]
        raise ValueError

    def visit_ListComp(self, node):
        (clause,) = node.generators
        if clause.is_async:
            raise ValueError
        source = self.source(clause.iter)
        clause.iter = self.bind(source)
        if isinstance(clause.target, (ast.Tuple, ast.List)):
            names = [n.id for n in clause.target.elts if isinstance(n, ast.Name)]
            if not names or len(set(names)) != len(clause.target.elts):
                raise ValueError
            if any(type(v) not in (tuple, list) or len(v) != len(names) for v in source):
                raise ValueError

            class Unpack(ast.NodeTransformer):
                def visit_Name(self, ref):
                    if ref.id not in names:
                        return ref
                    return ast.Subscript(
                        value=ast.Name(id="_pair", ctx=ast.Load()),
                        slice=ast.Constant(names.index(ref.id)),
                        ctx=ast.Load(),
                    )

            clause.target = ast.Name(id="_pair", ctx=ast.Store())
            node.elt = Unpack().visit(node.elt)
            clause.ifs = [Unpack().visit(expr) for expr in clause.ifs]
        return node

    def visit_Compare(self, node):
        for op, item in zip(node.ops, node.comparators):
            if isinstance(op, (ast.In, ast.NotIn)) and isinstance(item, ast.Set):
                if not all(isinstance(x, ast.Constant) for x in item.elts):
                    raise ValueError
                node.comparators[node.comparators.index(item)] = ast.Tuple(
                    elts=item.elts, ctx=ast.Load()
                )
        return self.generic_visit(node)

    def visit_Call(self, node):
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "join"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.GeneratorExp)
        ):
            arg = node.args[0]
            node.args[0] = self.visit_ListComp(ast.ListComp(elt=arg.elt, generators=arg.generators))
            return node
        if isinstance(node.func, ast.Name) and node.func.id in (
            "sum",
            "sorted",
            "max",
            "min",
            "all",
            "any",
            "next",
            "list",
        ):
            if node.func.id in self.values:
                raise ValueError
            if node.args:
                arg = node.args[0]
                if isinstance(arg, ast.GeneratorExp):
                    replacement = self.visit_ListComp(
                        ast.ListComp(elt=arg.elt, generators=arg.generators)
                    )
                elif (
                    isinstance(arg, ast.Call)
                    and isinstance(arg.func, ast.Name)
                    and arg.func.id in ("range", "map", "zip", "enumerate")
                ):
                    replacement = self.bind(self.source(arg))
                else:
                    return self.generic_visit(node)
                if node.func.id == "next" and len(node.args) <= 2 and not node.keywords:
                    node.args[0] = ast.Call(
                        func=ast.Name(id="iter", ctx=ast.Load()), args=[replacement], keywords=[]
                    )
                elif node.func.id == "list" and len(node.args) == 1 and not node.keywords:
                    return replacement
                else:
                    node.args[0] = replacement
                return node
        return self.generic_visit(node)


def evaluate(code, data):
    if len(code) > 1500:
        raise ValueError
    tree = ast.parse(code, mode="eval")
    nodes = list(ast.walk(tree))
    if len(nodes) > 120 or sum(isinstance(n, ast.comprehension) for n in nodes) > 1:
        raise ValueError
    if any(isinstance(n, ast.Name) and n.id.startswith("_") and n.id != "_" for n in nodes):
        raise ValueError
    lower = SequenceLowering(data)
    converted = lower.visit(tree)
    return checks.expression(ast.unparse(converted), lower.values, extended=True)


def passes(code, contract):
    if checks.passes(code, contract, extended=True):
        return True
    if contract["language"] != "python":
        return False
    try:
        return bool(contract["cases"]) and all(
            checks.equal(evaluate(code, data), expected) for data, expected in contract["cases"]
        )
    except (ValueError, TypeError, SyntaxError, LookupError, ArithmeticError, RecursionError):
        return False
