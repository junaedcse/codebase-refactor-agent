"""Refactoring workflow as a LangGraph state machine.

    analyze -> plan -> apply -> verify --ok--> report
                         ^        |
                         +--------+  (drop the first offending patch, retry)

``verify`` is the gate: the candidate must compile, introduce no new findings, and be
behaviourally equivalent to the original. Optional ``proposer`` (any LangChain chat
model) can suggest extra rewrites; they pass through the same gate, so an LLM can
never land an unverified change.
"""

from __future__ import annotations

import ast
import difflib
from typing import Any, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph
from langsmith import traceable

from refactoragent.equivalence import EquivalenceReport, check
from refactoragent.fixes import Patch, apply, non_overlapping, plan_fix
from refactoragent.smells import Finding, detect


class RefactorState(TypedDict, total=False):
    path: str
    original: str
    findings: list[Finding]
    patches: list[Patch]
    rejected: list[str]
    candidate: str
    equivalence: EquivalenceReport
    llm_candidate: str | None
    accepted_llm: bool
    diff: str
    attempts: int


PROPOSE = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Refactor this Python module for readability without changing behaviour. "
            "Return only the full module source.",
        ),
        ("human", "{source}"),
    ]
)


def _compiles(src: str) -> bool:
    try:
        ast.parse(src)
    except SyntaxError:
        return False
    return True


def build_refactor_graph(proposer: BaseChatModel | None = None, max_attempts: int = 6) -> Any:
    @traceable(name="refactor.analyze")
    def analyze(state: RefactorState) -> RefactorState:
        return {"findings": detect(state["original"]), "rejected": [], "attempts": 0}

    def plan(state: RefactorState) -> RefactorState:
        patches = [p for f in state["findings"] if (p := plan_fix(state["original"], f))]
        chosen, _deferred = non_overlapping(patches)  # deferred ones return on the next pass
        return {"patches": chosen}

    def apply_node(state: RefactorState) -> RefactorState:
        return {
            "candidate": apply(state["original"], state["patches"]),
            "attempts": state["attempts"] + 1,
        }

    @traceable(name="refactor.verify")
    def verify(state: RefactorState) -> RefactorState:
        waivers = frozenset(w for p in state["patches"] for w in p.waivers)
        return {"equivalence": check(state["original"], state["candidate"], waivers=waivers)}

    def route(state: RefactorState) -> str:
        cand = state["candidate"]
        ok = (
            _compiles(cand)
            and state["equivalence"].equivalent
            and _no_new_findings(state["original"], cand)
        )
        if ok or not state["patches"] or state["attempts"] >= max_attempts:
            return "llm" if ok and proposer is not None else ("report" if ok else "rollback")
        return "drop"

    def drop(state: RefactorState) -> RefactorState:
        bad, *rest = state["patches"]
        return {
            "patches": rest,
            "rejected": [*state["rejected"], f"{bad.finding.rule.value}@{bad.finding.line}"],
        }

    def rollback(state: RefactorState) -> RefactorState:
        return {"candidate": state["original"], "patches": []}

    def llm(state: RefactorState) -> RefactorState:
        assert proposer is not None
        proposal = str((PROPOSE | proposer).invoke({"source": state["candidate"]}).content)
        accepted = (
            _compiles(proposal)
            and check(state["original"], proposal).equivalent
            and _no_new_findings(state["original"], proposal)
        )
        return {
            "llm_candidate": proposal,
            "accepted_llm": accepted,
            "candidate": proposal if accepted else state["candidate"],
        }

    def report(state: RefactorState) -> RefactorState:
        diff = "".join(
            difflib.unified_diff(
                state["original"].splitlines(keepends=True),
                state["candidate"].splitlines(keepends=True),
                fromfile=f"a/{state['path']}",
                tofile=f"b/{state['path']}",
            )
        )
        return {"diff": diff}

    g = StateGraph(RefactorState)
    for name, fn in [
        ("analyze", analyze),
        ("plan", plan),
        ("apply", apply_node),
        ("verify", verify),
        ("drop", drop),
        ("rollback", rollback),
        ("llm", llm),
        ("report", report),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "analyze")
    g.add_edge("analyze", "plan")
    g.add_edge("plan", "apply")
    g.add_edge("apply", "verify")
    g.add_conditional_edges(
        "verify", route, {"report": "report", "drop": "drop", "rollback": "rollback", "llm": "llm"}
    )
    g.add_edge("drop", "apply")
    g.add_edge("rollback", "report")
    g.add_edge("llm", "report")
    g.add_edge("report", END)
    return g.compile()


def _no_new_findings(original: str, candidate: str) -> bool:
    before = {(f.rule, f.message) for f in detect(original)}
    return all((f.rule, f.message) in before for f in detect(candidate))


def refactor(
    source: str, path: str = "module.py", max_passes: int = 3, **kwargs: Any
) -> RefactorState:
    """Run the graph to a fixpoint: nested smells (``x == None`` inside a redundant
    ``if/return True/else/return False``) are fixed on successive passes."""
    graph = build_refactor_graph(**kwargs)
    current, first, rejected = source, None, []
    waivers: set[tuple[str, int]] = set()
    state: RefactorState = {}
    for _ in range(max_passes):
        state = graph.invoke({"path": path, "original": current})
        first = first or state["findings"]
        rejected += state["rejected"]
        waivers |= {w for p in state.get("patches", []) for w in p.waivers}
        if state["candidate"] == current:
            break
        current = state["candidate"]
    final_eq = check(source, current, waivers=frozenset(waivers))
    diff = "".join(
        difflib.unified_diff(
            source.splitlines(keepends=True),
            current.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )
    return {
        **state,
        "original": source,
        "candidate": current,
        "findings": first or [],
        "rejected": rejected,
        "equivalence": final_eq,
        "diff": diff,
    }
