from refactoragent.smells import Rule, detect

SRC = """import os
import json
from __future__ import annotations

__all__ = ["os"]


def f(a, b=[]):
    if a == None:
        return True
    else:
        return False


def g(x: int) -> int:
    try:
        return 1 // x
    except:
        print("bad")
        return 0


def _private(x):
    return json.dumps(x)
"""


def test_detects_each_rule_once() -> None:
    rules = [f.rule for f in detect(SRC)]
    for r in (
        Rule.MUTABLE_DEFAULT,
        Rule.NONE_COMPARISON,
        Rule.REDUNDANT_BOOL_RETURN,
        Rule.BARE_EXCEPT,
        Rule.PRINT_IN_LIBRARY,
        Rule.MISSING_ANNOTATIONS,
    ):
        assert rules.count(r) == 1, r
    assert Rule.UNUSED_IMPORT not in rules  # os re-exported via __all__, json used


def test_long_function_and_unused_import() -> None:
    body = "\n".join(f"    x{i} = {i}" for i in range(45))
    src = f"import sys\n\ndef big() -> None:\n{body}\n"
    rules = {f.rule for f in detect(src)}
    assert {Rule.LONG_FUNCTION, Rule.UNUSED_IMPORT} <= rules


def test_fixable_flag() -> None:
    assert all(f.fixable == (f.rule.value <= "RA005") for f in detect(SRC))
