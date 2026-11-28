from typing import Any

from refactoragent.equivalence import check, to_pytest
from refactoragent.graph import build_refactor_graph, refactor
from refactoragent.mutation import benign_variants, mutants
from tests.stubs import ScriptedChatModel

SMELLY = """import os


def label(name: str) -> str:
    if name == None:
        return "unknown"
    return name.title()


def is_even(n: int) -> bool:
    if n % 2 == 0:
        return True
    else:
        return False


def shout(text: str) -> str:
    print("shouting")
    return text.upper()
"""


def test_refactor_is_verified_equivalent_and_produces_diff() -> None:
    s = refactor(SMELLY, path="m.py")
    assert s["equivalence"].equivalent and s["equivalence"].cases > 10
    assert "-import os" in s["diff"] and "+    return n % 2 == 0" in s["diff"]
    assert "is None" in s["candidate"]


def test_stdout_is_part_of_behaviour() -> None:
    quiet = SMELLY.replace('    print("shouting")\n', "")
    assert not check(SMELLY, quiet).equivalent


def test_gate_rejects_mutants_and_accepts_benign() -> None:
    clean = refactor(SMELLY)["candidate"]
    rejected = [not check(clean, m).equivalent for _, m in mutants(clean, k=4)]
    assert sum(rejected) >= 3
    assert all(check(clean, v).equivalent for _, v in benign_variants(clean))


def test_llm_proposal_is_gated() -> None:
    good_clean = refactor(SMELLY)["candidate"]
    bad = good_clean.replace('"unknown"', '"n/a"')
    for proposal, accepted in ((bad, False), (good_clean, True)):
        g = build_refactor_graph(proposer=ScriptedChatModel(responses=[proposal]))
        s: dict[str, Any] = g.invoke({"path": "m.py", "original": good_clean})
        assert s["accepted_llm"] is accepted


def test_failed_patch_is_dropped_then_rolled_back(monkeypatch: Any) -> None:
    import refactoragent.graph as gmod

    monkeypatch.setattr(
        gmod,
        "check",
        lambda a, b, **k: type(
            "R", (), {"equivalent": a == b, "cases": 1, "mismatches": [], "recorded": []}
        )(),
    )
    s = gmod.build_refactor_graph().invoke({"path": "m.py", "original": SMELLY})
    assert s["rejected"] and s["candidate"] == SMELLY


def test_pytest_emission() -> None:
    rep = check(SMELLY, SMELLY)
    code = to_pytest("m", rep.recorded, limit=5)
    compile(code, "t.py", "exec")
    assert "def test_" in code


def test_waiver_is_scoped_to_declared_parameter() -> None:
    before = "def add(x: int, acc: list = []) -> list:\n    acc.append(x)\n    return acc\n"
    after = refactor(before)["candidate"]
    assert not check(before, after).equivalent  # explicit None now means "fresh list"
    assert check(before, after, waivers=frozenset({("add", 1)})).equivalent
    assert not check(before, after, waivers=frozenset({("add", 0)})).equivalent
