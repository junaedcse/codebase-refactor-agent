"""Benchmark the refactoring agent on a labelled corpus.

    python -m harness.run [--out results]

1. Detection precision/recall per rule against injected labels.
2. Autofix outcomes: smells removed, compile rate, behaviour preserved, comments kept.
3. Verification-gate stress test: behaviour-changing mutants vs. benign edits, compared
   with a compile-only gate (what many "AI codemod" pipelines rely on).
"""

from __future__ import annotations

import argparse
import ast
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from harness.corpus import TEMPLATES, build
from harness.plots import bars, grouped_bars
from refactoragent.equivalence import check, to_pytest
from refactoragent.graph import refactor
from refactoragent.mutation import benign_variants, mutants
from refactoragent.smells import AUTOFIXABLE, Finding, Rule, detect

LABELLED = sorted({r for _, _, r in TEMPLATES.values()}, key=lambda r: r.value)


def owner(source: str, f: Finding) -> str:
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.lineno <= f.line <= (node.end_lineno or 0):
            return node.name
    return "<module>"


def comments(src: str) -> int:
    return sum(1 for line in src.splitlines() if "#" in line)


def compiles(src: str) -> bool:
    try:
        ast.parse(src)
    except SyntaxError:
        return False
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("results"))
    ap.add_argument("--modules", type=int, default=60)
    args = ap.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    mods = build(args.modules)

    tp: dict[Rule, int] = defaultdict(int)
    fp: dict[Rule, int] = defaultdict(int)
    fn: dict[Rule, int] = defaultdict(int)
    fixed = fixable_total = preserved = comp = comments_kept = 0
    eq_cases = 0
    gate = {
        "ours": {"mutants_rejected": 0, "benign_accepted": 0},
        "compile_only": {"mutants_rejected": 0, "benign_accepted": 0},
    }
    n_mut = n_ben = 0
    per_mutator: dict[str, list[bool]] = defaultdict(list)
    t0 = time.perf_counter()
    example: dict[str, Any] | None = None

    for m in mods:
        found = {(f.rule, owner(m.source, f)) for f in detect(m.source) if f.rule in LABELLED}
        for r in LABELLED:
            got = {x for x in found if x[0] is r}
            want = {x for x in m.labels if x[0] is r}
            tp[r] += len(got & want)
            fp[r] += len(got - want)
            fn[r] += len(want - got)

        state = refactor(m.source, path=f"{m.name}.py")
        cand = state["candidate"]
        after = {(f.rule, owner(cand, f)) for f in detect(cand)}
        targets = {x for x in m.labels if x[0] in AUTOFIXABLE}
        fixable_total += len(targets)
        fixed += len(targets - after)
        comp += compiles(cand)
        preserved += state["equivalence"].equivalent
        eq_cases += state["equivalence"].cases
        comments_kept += comments(cand) >= comments(m.source)
        if example is None and len(m.labels) >= 3:
            example = {
                "module": m.name,
                "diff": state["diff"],
                "tests": to_pytest(m.name, state["equivalence"].recorded, limit=6),
            }

        for name, mutant in mutants(cand, k=5, seed=hash(m.name) % 1000):
            n_mut += 1
            rejected = not check(cand, mutant).equivalent
            per_mutator[name].append(rejected)
            gate["ours"]["mutants_rejected"] += rejected
            gate["compile_only"]["mutants_rejected"] += not compiles(mutant)
        for _, variant in benign_variants(cand):
            n_ben += 1
            gate["ours"]["benign_accepted"] += check(cand, variant).equivalent
            gate["compile_only"]["benign_accepted"] += compiles(variant)

    detection = {}
    for r in LABELLED:
        p = tp[r] / max(1, tp[r] + fp[r])
        rc = tp[r] / max(1, tp[r] + fn[r])
        detection[r.value] = {
            "rule": r.name.lower(),
            "precision": round(p, 3),
            "recall": round(rc, 3),
            "support": tp[r] + fn[r],
        }
    n = len(mods)
    table: dict[str, Any] = {
        "modules": n,
        "detection": detection,
        "autofix": {
            "smells_targeted": fixable_total,
            "smells_fixed": fixed,
            "fix_rate": round(fixed / max(1, fixable_total), 3),
            "compile_rate": comp / n,
            "behaviour_preserved_rate": preserved / n,
            "comment_preservation_rate": comments_kept / n,
            "equivalence_cases_run": eq_cases,
        },
        "gate": {
            k: {
                "mutant_rejection_rate": round(v["mutants_rejected"] / max(1, n_mut), 3),
                "benign_acceptance_rate": round(v["benign_accepted"] / max(1, n_ben), 3),
            }
            for k, v in gate.items()
        },
        "mutants": n_mut,
        "benign_variants": n_ben,
        "mutant_rejection_by_operator": {
            k: round(sum(v) / len(v), 3) for k, v in sorted(per_mutator.items())
        },
        "seconds": round(time.perf_counter() - t0, 2),
    }
    (out / "metrics.json").write_text(json.dumps(table, indent=2) + "\n")
    if example:
        (out / "example_diff.patch").write_text(example["diff"])
        (out / "example_characterization_test.py").write_text(example["tests"] + "\n")

    grouped_bars(
        {
            d["rule"]: {"precision": d["precision"], "recall": d["recall"]}
            for d in detection.values()
        },
        ["precision", "recall"],
        "Smell detection vs. injected labels",
        out / "detection.png",
    )
    grouped_bars(
        {
            "compile-only gate": table["gate"]["compile_only"],
            "equivalence gate (ours)": table["gate"]["ours"],
        },
        ["mutant_rejection_rate", "benign_acceptance_rate"],
        "Verification gate: reject bad patches, accept safe ones",
        out / "gate.png",
    )
    bars(
        table["mutant_rejection_by_operator"],
        "Mutants rejected by operator",
        out / "mutants.png",
        "rejection rate",
        highlight_last=False,
    )
    print(json.dumps({k: v for k, v in table.items() if k != "detection"}, indent=2))
    for r, d in detection.items():
        print(r, d)


if __name__ == "__main__":
    main()
