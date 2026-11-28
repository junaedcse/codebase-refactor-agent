"""Patch generators used to stress-test the verification gate.

``mutants`` produce *behaviour-changing* edits (what a careless human or a hallucinating
LLM might submit); ``benign_variants`` produce behaviour-preserving edits. A good gate
rejects the former and accepts the latter.
"""

from __future__ import annotations

import ast
import random
from collections.abc import Callable

Mutator = Callable[[ast.Module, random.Random], bool]

_FLIP = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}


def _pick(nodes: list[ast.AST], rng: random.Random) -> ast.AST | None:
    return rng.choice(nodes) if nodes else None


def flip_comparison(tree: ast.Module, rng: random.Random) -> bool:
    n = _pick(
        [c for c in ast.walk(tree) if isinstance(c, ast.Compare) and type(c.ops[0]) in _FLIP], rng
    )
    if not isinstance(n, ast.Compare):
        return False
    n.ops[0] = _FLIP[type(n.ops[0])]()
    return True


def off_by_one(tree: ast.Module, rng: random.Random) -> bool:
    n = _pick(
        [c for c in ast.walk(tree) if isinstance(c, ast.Constant) and type(c.value) is int], rng
    )
    if not isinstance(n, ast.Constant) or not isinstance(n.value, int):
        return False
    n.value = n.value + 1
    return True


def swap_arith(tree: ast.Module, rng: random.Random) -> bool:
    n = _pick(
        [
            b
            for b in ast.walk(tree)
            if isinstance(b, ast.BinOp) and isinstance(b.op, ast.Add | ast.Sub | ast.Mod)
        ],
        rng,
    )
    if not isinstance(n, ast.BinOp):
        return False
    n.op = ast.Sub() if isinstance(n.op, ast.Add) else ast.Add()
    return True


def drop_not(tree: ast.Module, rng: random.Random) -> bool:
    n = _pick(
        [u for u in ast.walk(tree) if isinstance(u, ast.UnaryOp) and isinstance(u.op, ast.Not)], rng
    )
    if not isinstance(n, ast.UnaryOp):
        return False
    n.op = ast.UAdd()  # +x on a bool is still truthy-equivalent for ints but changes bools
    return True


def change_string(tree: ast.Module, rng: random.Random) -> bool:
    n = _pick(
        [
            c
            for c in ast.walk(tree)
            if isinstance(c, ast.Constant)
            and isinstance(c.value, str)
            and c.value
            and not _is_docstring(tree, c)
        ],
        rng,
    )
    if not isinstance(n, ast.Constant):
        return False
    n.value = str(n.value) + "_"
    return True


def _is_docstring(tree: ast.Module, node: ast.AST) -> bool:
    scopes: list[ast.Module | ast.FunctionDef] = [
        tree,
        *[n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)],
    ]
    for f in scopes:
        body = f.body
        if body and isinstance(body[0], ast.Expr) and body[0].value is node:
            return True
    return False


MUTATORS: dict[str, Mutator] = {
    "flip_comparison": flip_comparison,
    "off_by_one": off_by_one,
    "swap_arith": swap_arith,
    "drop_not": drop_not,
    "change_string": change_string,
}


def mutants(source: str, k: int = 5, seed: int = 0) -> list[tuple[str, str]]:
    rng = random.Random(seed)
    out = []
    for name in rng.sample(sorted(MUTATORS), len(MUTATORS)):
        tree = ast.parse(source)
        if MUTATORS[name](tree, rng):
            out.append((name, ast.unparse(tree)))
        if len(out) >= k:
            break
    return out


class _RenameLocals(ast.NodeTransformer):
    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.FunctionDef:
        params = {a.arg for a in node.args.args}
        assigned = {
            t.id
            for n in ast.walk(node)
            if isinstance(n, ast.Assign)
            for t in n.targets
            if isinstance(t, ast.Name)
        } - params
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id in assigned:
                n.id = f"{n.id}_v"
        return node


def benign_variants(source: str) -> list[tuple[str, str]]:
    renamed = ast.unparse(_RenameLocals().visit(ast.parse(source)))
    commented = (
        "\n".join(
            line + ("  # reviewed" if line.strip().startswith("return") else "")
            for line in source.splitlines()
        )
        + "\n"
    )
    reformatted = ast.unparse(ast.parse(source))  # normalised formatting only
    return [("rename_locals", renamed), ("add_comments", commented), ("reformat", reformatted)]
