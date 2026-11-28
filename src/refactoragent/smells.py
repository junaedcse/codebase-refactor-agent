"""AST-based code-smell detectors.

Each detector returns ``Finding`` objects with exact source spans so fixes can be
applied as minimal text edits: comments and formatting outside the span are preserved,
unlike ``ast.unparse``-based rewriters.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum


class Rule(StrEnum):
    MUTABLE_DEFAULT = "RA001"
    NONE_COMPARISON = "RA002"
    BARE_EXCEPT = "RA003"
    UNUSED_IMPORT = "RA004"
    REDUNDANT_BOOL_RETURN = "RA005"
    PRINT_IN_LIBRARY = "RA006"
    LONG_FUNCTION = "RA007"
    MISSING_ANNOTATIONS = "RA008"


AUTOFIXABLE = frozenset(
    {
        Rule.MUTABLE_DEFAULT,
        Rule.NONE_COMPARISON,
        Rule.BARE_EXCEPT,
        Rule.UNUSED_IMPORT,
        Rule.REDUNDANT_BOOL_RETURN,
    }
)

DESCRIPTIONS = {
    Rule.MUTABLE_DEFAULT: "mutable default argument is shared across calls",
    Rule.NONE_COMPARISON: "compare to None with `is` / `is not`",
    Rule.BARE_EXCEPT: "bare `except:` also catches KeyboardInterrupt/SystemExit",
    Rule.UNUSED_IMPORT: "import is never used",
    Rule.REDUNDANT_BOOL_RETURN: "`if c: return True else: return False` -> `return bool(c)`",
    Rule.PRINT_IN_LIBRARY: "print() in library code; use logging",
    Rule.LONG_FUNCTION: "function longer than the statement budget",
    Rule.MISSING_ANNOTATIONS: "public function lacks type annotations",
}


@dataclass(frozen=True, slots=True)
class Finding:
    rule: Rule
    line: int
    message: str
    node: ast.AST | None = None

    @property
    def fixable(self) -> bool:
        return self.rule in AUTOFIXABLE


def _bool_return(stmt: ast.stmt, value: bool) -> bool:
    return (
        isinstance(stmt, ast.Return)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is value
    )


def _used_names(tree: ast.Module) -> set[str]:
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute):
            root: ast.expr = n
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                names.add(root.id)
    for n in ast.walk(tree):  # names re-exported through __all__ count as used
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets
        ):
            names |= {
                e.value
                for e in ast.walk(n.value)
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            }
    return names


def detect(source: str, max_statements: int = 40) -> list[Finding]:
    tree = ast.parse(source)
    return sorted(_detect(tree, max_statements), key=lambda f: (f.line, f.rule))


def _detect(tree: ast.Module, max_statements: int) -> Iterator[Finding]:
    used = _used_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for d in [*node.args.defaults, *node.args.kw_defaults]:
                if isinstance(d, ast.List | ast.Dict | ast.Set):
                    yield Finding(
                        Rule.MUTABLE_DEFAULT,
                        d.lineno,
                        f"{node.name}(): {DESCRIPTIONS[Rule.MUTABLE_DEFAULT]}",
                        node,
                    )
            size = sum(1 for n in ast.walk(node) if isinstance(n, ast.stmt)) - 1
            if size > max_statements:
                yield Finding(
                    Rule.LONG_FUNCTION,
                    node.lineno,
                    f"{node.name}(): {size} statements > {max_statements}",
                    node,
                )
            public = not node.name.startswith("_")
            unannotated = node.returns is None or any(
                a.annotation is None for a in node.args.args if a.arg not in {"self", "cls"}
            )
            if public and unannotated:
                yield Finding(
                    Rule.MISSING_ANNOTATIONS,
                    node.lineno,
                    f"{node.name}(): {DESCRIPTIONS[Rule.MISSING_ANNOTATIONS]}",
                    node,
                )
        elif isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            is_none = any(isinstance(c, ast.Constant) and c.value is None for c in operands)
            if len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq | ast.NotEq) and is_none:
                yield Finding(
                    Rule.NONE_COMPARISON, node.lineno, DESCRIPTIONS[Rule.NONE_COMPARISON], node
                )
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            yield Finding(Rule.BARE_EXCEPT, node.lineno, DESCRIPTIONS[Rule.BARE_EXCEPT], node)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                name = (alias.asname or alias.name).split(".")[0]
                if (
                    name != "*"
                    and name not in used
                    and not (isinstance(node, ast.ImportFrom) and node.module == "__future__")
                ):
                    yield Finding(
                        Rule.UNUSED_IMPORT,
                        node.lineno,
                        f"`{name}` {DESCRIPTIONS[Rule.UNUSED_IMPORT]}",
                        node,
                    )
        elif isinstance(node, ast.If) and len(node.body) == 1 and len(node.orelse) == 1:
            if _bool_return(node.body[0], True) and _bool_return(node.orelse[0], False):
                yield Finding(
                    Rule.REDUNDANT_BOOL_RETURN,
                    node.lineno,
                    DESCRIPTIONS[Rule.REDUNDANT_BOOL_RETURN],
                    node,
                )
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        ):
            yield Finding(
                Rule.PRINT_IN_LIBRARY, node.lineno, DESCRIPTIONS[Rule.PRINT_IN_LIBRARY], node
            )
