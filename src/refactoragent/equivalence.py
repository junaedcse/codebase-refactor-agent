"""Behavioural equivalence checking via characterization testing.

For every top-level function, inputs are synthesised from annotations / defaults /
parameter names, the original and the refactored module are executed in *fresh*
namespaces per call, and outputs (or exception types) are compared. The same recorded
cases are emitted as a pytest file a human reviewer can keep.
"""

from __future__ import annotations

import ast
import contextlib
import copy
import io
import itertools
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

SAMPLES: dict[str, list[Any]] = {
    "int": [0, 1, -3, 7, 42],
    "float": [0.0, 1.5, -2.25],
    "str": ["", "a", "Hello World", "x,y,z"],
    "bool": [True, False],
    "list": [[], [1], [3, 1, 2], ["b", "a"]],
    "dict": [{}, {"a": 1}, {"k": "v", "n": 2}],
    "None": [None],
}
NAME_HINTS = {
    "n": "int",
    "count": "int",
    "size": "int",
    "i": "int",
    "x": "int",
    "y": "int",
    "text": "str",
    "name": "str",
    "s": "str",
    "items": "list",
    "values": "list",
    "xs": "list",
    "data": "dict",
    "mapping": "dict",
    "flag": "bool",
}


@dataclass
class Case:
    func: str
    args: tuple[Any, ...]
    outcome: str  # repr of the return value, or "raises:<ExcType>"


@dataclass
class EquivalenceReport:
    cases: int = 0
    mismatches: list[str] = field(default_factory=list)
    recorded: list[Case] = field(default_factory=list)

    @property
    def equivalent(self) -> bool:
        return not self.mismatches


def _kind(arg: ast.arg, default: ast.expr | None) -> str:
    if arg.annotation is not None:
        ann = ast.unparse(arg.annotation).split("[")[0].split("|")[0].strip()
        if ann in SAMPLES:
            return ann
    if default is not None and isinstance(default, ast.Constant):
        return type(default.value).__name__ if type(default.value).__name__ in SAMPLES else "int"
    if isinstance(default, ast.List | ast.ListComp):
        return "list"
    if isinstance(default, ast.Dict):
        return "dict"
    return NAME_HINTS.get(arg.arg, "int")


def _signatures(source: str) -> dict[str, list[str]]:
    sigs = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            args = node.args.args
            defaults: list[ast.expr | None] = [None] * (len(args) - len(node.args.defaults))
            defaults += list(node.args.defaults)
            sigs[node.name] = [_kind(a, d) for a, d in zip(args, defaults, strict=True)]
    return sigs


def _call(source: str, func: str, args: tuple[Any, ...]) -> str:
    """Observable behaviour = return value (or exception type) + anything written to stdout."""
    ns: dict[str, Any] = {"__name__": "candidate"}
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(source, "<candidate>", "exec"), ns)
            fn: Callable[..., Any] = ns[func]
            result = repr(fn(*copy.deepcopy(args)))
    except Exception as exc:
        result = f"raises:{type(exc).__name__}"
    out = buf.getvalue()
    return f"{result} | stdout={out!r}" if out else result


Waiver = frozenset[tuple[str, int]]  # (function, positional index) allowed to diverge on None


def check(
    original: str, candidate: str, max_cases: int = 24, seed: int = 0, waivers: Waiver = frozenset()
) -> EquivalenceReport:
    """Compare behaviour on synthesised inputs. ``waivers`` lists (function, arg-index)
    pairs whose explicit ``None`` input is an *intended* contract change (e.g. the
    mutable-default fix turns ``f(x, None)`` from a crash into "use a fresh list")."""
    rng = random.Random(seed)
    report = EquivalenceReport()
    for func, kinds in _signatures(original).items():
        # boundary-value injection: annotations lie in real code, so always also try None
        pools = [[*SAMPLES[k], None] if k != "None" else SAMPLES[k] for k in kinds]
        combos = list(itertools.product(*pools)) if pools else [()]
        rng.shuffle(combos)
        for args in combos[:max_cases]:
            if any((func, i) in waivers and a is None for i, a in enumerate(args)):
                continue
            before, after = _call(original, func, args), _call(candidate, func, args)
            report.cases += 1
            report.recorded.append(Case(func, args, before))
            if before != after:
                report.mismatches.append(f"{func}{args!r}: {before} -> {after}")
    return report


def to_pytest(module: str, cases: list[Case], limit: int = 40) -> str:
    """Render recorded behaviour as a reviewable pytest module (PEP 8 formatted)."""
    out = [
        f'"""Characterization tests for `{module}` (generated; review before keeping)."""',
        "",
        *sorted(["import pytest", f"import {module} as m"]),
    ]
    for i, c in enumerate(cases[:limit]):
        call = f"m.{c.func}({', '.join(repr(a) for a in c.args)})"
        outcome, _, printed = c.outcome.partition(" | stdout=")
        out += ["", "", f"def test_{c.func}_{i}() -> None:"]
        if printed:
            out.append(f"    # also prints {printed}")
        if outcome.startswith("raises:"):
            out += [f"    with pytest.raises({outcome.split(':', 1)[1]}):", f"        {call}"]
        else:
            out.append(f"    assert repr({call}) == {outcome!r}")
    return "\n".join(out) + "\n"
