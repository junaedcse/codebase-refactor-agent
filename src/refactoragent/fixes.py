"""Minimal-edit autofixes. Every fix is a list of (start, end, replacement) character
spans on the *original* source; spans are applied right-to-left so offsets stay valid."""

from __future__ import annotations

import ast
import itertools
from dataclasses import dataclass

from refactoragent.smells import Finding, Rule


@dataclass(frozen=True, slots=True)
class Edit:
    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class Patch:
    finding: Finding
    edits: tuple[Edit, ...]
    waivers: frozenset[tuple[str, int]] = frozenset()  # intended behaviour changes


def _offsets(source: str) -> list[int]:
    starts, total = [0], 0
    for line in source.splitlines(keepends=True):
        total += len(line)
        starts.append(total)
    return starts


def _span(source: str, node: ast.AST) -> tuple[int, int]:
    lines = _offsets(source)
    start = lines[node.lineno - 1] + node.col_offset  # type: ignore[attr-defined]
    end = lines[node.end_lineno - 1] + node.end_col_offset  # type: ignore[attr-defined]
    return start, end


def _seg(source: str, node: ast.AST) -> str:
    seg = ast.get_source_segment(source, node)
    assert seg is not None
    return seg


_BOOL_CALLS = frozenset({"isinstance", "issubclass", "hasattr", "callable", "all", "any", "bool"})


def _is_boolean(expr: ast.expr) -> bool:
    """Expressions that already evaluate to ``bool`` need no ``bool(...)`` wrapper."""
    if isinstance(expr, ast.Compare):
        return True
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return True
    if isinstance(expr, ast.BoolOp):
        return all(_is_boolean(v) for v in expr.values)
    return (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in _BOOL_CALLS
    )


def plan_fix(source: str, f: Finding) -> Patch | None:
    node = f.node
    if node is None or not f.fixable:
        return None
    if f.rule is Rule.NONE_COMPARISON:
        assert isinstance(node, ast.Compare)
        op = "is" if isinstance(node.ops[0], ast.Eq) else "is not"
        left, right = node.left, node.comparators[0]
        subject = right if isinstance(left, ast.Constant) and left.value is None else left
        s, e = _span(source, node)
        return Patch(f, (Edit(s, e, f"{_seg(source, subject)} {op} None"),))
    if f.rule is Rule.BARE_EXCEPT:
        assert isinstance(node, ast.ExceptHandler)
        s = _offsets(source)[node.lineno - 1] + node.col_offset
        e = source.index(":", s)
        return Patch(f, (Edit(s, e, "except Exception"),))
    if f.rule is Rule.REDUNDANT_BOOL_RETURN:
        assert isinstance(node, ast.If)
        s, e = _span(source, node)
        test = _seg(source, node.test)
        expr = test if _is_boolean(node.test) else f"bool({test})"
        return Patch(f, (Edit(s, e, f"return {expr}"),))
    if f.rule is Rule.UNUSED_IMPORT:
        assert isinstance(node, ast.Import | ast.ImportFrom)
        s, e = _span(source, node)
        if len(node.names) == 1:  # drop the whole line including its newline
            if source[e : e + 1] == "\n":
                e += 1
            return Patch(f, (Edit(s, e, ""),))
        return None  # multi-name imports: report only (keeps the edit trivially reviewable)
    if f.rule is Rule.MUTABLE_DEFAULT:
        assert isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        return _fix_mutable_default(source, node, f)
    return None


def _fix_mutable_default(
    source: str, fn: ast.FunctionDef | ast.AsyncFunctionDef, f: Finding
) -> Patch | None:
    args = fn.args.args[len(fn.args.args) - len(fn.args.defaults) :]
    pairs = [
        (a, d)
        for a, d in zip(args, fn.args.defaults, strict=True)
        if isinstance(d, ast.List | ast.Dict | ast.Set)
    ]
    if not pairs:
        return None
    edits = []
    for _, d in pairs:
        s, e = _span(source, d)
        edits.append(Edit(s, e, "None"))
    body0 = fn.body[0]
    has_doc = (
        isinstance(body0, ast.Expr)
        and isinstance(body0.value, ast.Constant)
        and isinstance(body0.value.value, str)
        and len(fn.body) > 1
    )
    first_stmt = fn.body[1] if has_doc else body0
    indent = " " * first_stmt.col_offset
    lines = source.splitlines(keepends=True)
    if has_doc:
        line_no = (body0.end_lineno or body0.lineno) + 1  # directly after the docstring
    else:  # before any comment block that introduces the first statement
        line_no = first_stmt.lineno
        while line_no - 1 > fn.lineno and lines[line_no - 2].strip().startswith("#"):
            line_no -= 1
    guard = "".join(
        f"{indent}if {a.arg} is None:\n{indent}    {a.arg} = {_seg(source, d)}\n" for a, d in pairs
    )
    insert_at = _offsets(source)[line_no - 1]
    edits.append(Edit(insert_at, insert_at, guard))
    params = [a.arg for a in fn.args.args]
    waivers = frozenset((fn.name, params.index(a.arg)) for a, _ in pairs)
    return Patch(f, tuple(edits), waivers)


def non_overlapping(patches: list[Patch]) -> tuple[list[Patch], list[Patch]]:
    """Greedy selection of patches whose edits do not overlap (outermost first).
    Deferred patches are re-planned on the next pass against the updated source."""
    chosen: list[Patch] = []
    deferred: list[Patch] = []
    taken: list[tuple[int, int]] = []
    for p in sorted(patches, key=lambda p: min(e.start for e in p.edits)):
        spans = [(e.start, e.end) for e in p.edits]
        if any((s < te and ts < e) or s == ts for s, e in spans for ts, te in taken):
            deferred.append(p)
        else:
            chosen.append(p)
            taken += spans
    return chosen, deferred


def apply(source: str, patches: list[Patch]) -> str:
    edits = sorted((e for p in patches for e in p.edits), key=lambda e: (e.start, e.end))
    for a, b in itertools.pairwise(edits):
        if b.start < a.end:
            raise ValueError("overlapping edits")
    out = source
    for e in reversed(edits):
        out = out[: e.start] + e.text + out[e.end :]
    return out
