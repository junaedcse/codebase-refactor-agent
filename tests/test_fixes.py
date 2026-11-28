import pytest

from refactoragent.fixes import Edit, Patch, apply, non_overlapping, plan_fix
from refactoragent.smells import Finding, Rule, detect


def _fix_all(src: str) -> str:
    patches = [p for f in detect(src) if (p := plan_fix(src, f))]
    chosen, _ = non_overlapping(patches)
    return apply(src, chosen)


def test_mutable_default_keeps_docstring_first_and_comments() -> None:
    src = 'def f(x, acc=[]):\n    """Doc."""\n    # note\n    acc.append(x)\n    return acc\n'
    out = _fix_all(src)
    assert out.startswith('def f(x, acc=None):\n    """Doc."""\n    if acc is None:')
    assert "# note" in out


def test_none_comparison_both_sides_and_not_equal() -> None:
    assert _fix_all("y = None == x\n") == "y = x is None\n"
    assert _fix_all("y = x != None\n") == "y = x is not None\n"


def test_redundant_bool_return_avoids_double_bool() -> None:
    src = "def f(x):\n    if x > 1:\n        return True\n    else:\n        return False\n"
    assert "return x > 1" in _fix_all(src)
    src2 = "def f(x):\n    if x:\n        return True\n    else:\n        return False\n"
    assert "return bool(x)" in _fix_all(src2)


def test_bare_except_and_unused_import() -> None:
    src = "import os\ntry:\n    pass\nexcept:  # why\n    pass\n"
    assert _fix_all(src) == "try:\n    pass\nexcept Exception:  # why\n    pass\n"


def test_multi_name_unused_import_is_report_only() -> None:
    src = "from os import path, sep\nprint(sep)\n"
    f = next(f for f in detect(src) if f.rule is Rule.UNUSED_IMPORT)
    assert plan_fix(src, f) is None


def test_overlap_detection() -> None:
    fnd = Finding(Rule.BARE_EXCEPT, 1, "x")
    with pytest.raises(ValueError):
        apply("abcdef", [Patch(fnd, (Edit(0, 3, "x"),)), Patch(fnd, (Edit(2, 4, "y"),))])
    chosen, deferred = non_overlapping(
        [Patch(fnd, (Edit(0, 3, "x"),)), Patch(fnd, (Edit(2, 4, "y"),))]
    )
    assert len(chosen) == 1 and len(deferred) == 1
    assert plan_fix("x = 1\n", Finding(Rule.PRINT_IN_LIBRARY, 1, "p")) is None
