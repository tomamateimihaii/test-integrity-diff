"""Extract reviewable facts from syntax without importing the project."""

import ast
from dataclasses import dataclass, field

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
MARKS = {"pytest.mark.skip", "pytest.mark.skipif", "pytest.mark.xfail",
         "pytest.skip", "pytest.xfail", "pytest.importorskip",
         "unittest.skip", "unittest.skipIf", "unittest.skipUnless",
         "unittest.expectedFailure", "self.skipTest"}


@dataclass(frozen=True)
class Fact:
    key: str
    line: int
    expression: str


@dataclass
class Case:
    line: int
    checks: list[Fact] = field(default_factory=list)
    guards: list[Fact] = field(default_factory=list)
    parameters: list[Fact] = field(default_factory=list)


def names(module):
    bindings = {}
    for node in module.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bindings[alias.asname] = alias.name
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                bindings[alias.asname or alias.name] = node.module + "." + alias.name
    return bindings


def qualified(expr, bindings):
    if isinstance(expr, ast.Call):
        return qualified(expr.func, bindings)
    if isinstance(expr, ast.Attribute):
        return qualified(expr.value, bindings) + "." + expr.attr
    if isinstance(expr, ast.Name):
        return bindings.get(expr.id, expr.id)
    return ""


def keyword(call, name):
    return next((arg.value for arg in call.keywords if arg.arg == name), None)


def facts_for_mark(mark, bindings, case, context=""):
    if isinstance(mark, (ast.List, ast.Tuple)):
        for item in mark.elts:
            facts_for_mark(item, bindings, case, context)
        return
    kind = qualified(mark, bindings)
    if kind in MARKS:
        # A change in the explanation alone leaves the guard in place.
        condition = []
        if isinstance(mark, ast.Call):
            condition = [ast.dump(arg) for arg in mark.args]
            condition += sorted(ast.dump(arg) for arg in mark.keywords if arg.arg != "reason")
        case.guards.append(Fact(repr((context, kind, condition)), mark.lineno,
                                context + ast.unparse(mark)))
    elif kind == "pytest.mark.parametrize" and isinstance(mark, ast.Call):
        parameters(mark, bindings, case)


def parameters(mark, bindings, case):
    fields = mark.args[0] if mark.args else keyword(mark, "argnames")
    values = mark.args[1] if len(mark.args) > 1 else keyword(mark, "argvalues")
    if fields is None or values is None:
        return
    label = ast.unparse(fields)
    if isinstance(fields, ast.Constant) and isinstance(fields.value, str):
        label = ",".join(part.strip() for part in fields.value.split(","))
    if not isinstance(values, (ast.List, ast.Tuple)):
        case.parameters.append(Fact(label + ":source:" + ast.dump(values), values.lineno,
                                    f"{label} from {ast.unparse(values)}"))
        return
    for value in values.elts:
        marks = None
        if isinstance(value, ast.Call) and qualified(value, bindings) == "pytest.param":
            args = value.args
            marks = keyword(value, "marks")
        elif isinstance(value, (ast.List, ast.Tuple)) and "," in label:
            args = value.elts
        else:
            args = [value]
        key = repr((label, [ast.dump(arg) for arg in args]))
        expression = label + " = " + ", ".join(ast.unparse(arg) for arg in args)
        case.parameters.append(Fact(key, value.lineno, expression))
        if marks:
            facts_for_mark(marks, bindings, case, expression + " | ")


def body_nodes(body):
    for node in body:
        if isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        yield from body_nodes(ast.iter_child_nodes(node))


def analyze(code: bytes, path: str | None) -> dict[str, Case]:
    module = ast.parse(code, filename=path or "<absent>")
    bindings = names(module)
    cases = {}

    def visit(body, prefix, inherited):
        marks = list(inherited)
        for node in body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets
            ):
                marks.append(node.value)
            if isinstance(node, ast.Assign) and qualified(node.value, bindings) == "pytest.importorskip":
                marks.append(node.value)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                if qualified(node.value, bindings) in MARKS:
                    marks.append(node.value)
        for node in body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                visit(node.body, prefix + node.name + "::", marks + node.decorator_list)
            if not isinstance(node, FUNCTIONS) or not node.name.startswith("test"):
                continue
            name = prefix + node.name
            if name in cases:
                raise ValueError(f"Multiple definitions of {path}::{name}")
            case = Case(node.lineno)
            for mark in [*marks, *node.decorator_list]:
                facts_for_mark(mark, bindings, case)
            for item in body_nodes(node.body):
                if isinstance(item, ast.Assert):
                    case.checks.append(Fact(ast.dump(item.test), item.lineno,
                                            "assert " + ast.unparse(item.test)))
                if isinstance(item, ast.Call):
                    kind = qualified(item, bindings)
                    if kind in MARKS:
                        facts_for_mark(item, bindings, case)
                    elif kind in {"pytest.raises", "pytest.warns"} or kind.startswith("self.assert"):
                        case.checks.append(Fact(ast.dump(item), item.lineno, ast.unparse(item)))
            cases[name] = case

    visit(module.body, "", [])
    return cases
