<div align="center">

# Codebase Refactor Agent

**An agent that refactors Python safely, and proves every change preserves behaviour before a human sees the diff**

[![CI](https://github.com/junaedcse/codebase-refactor-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/junaedcse/codebase-refactor-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-verify%20loop-1C3C3C?logo=langchain&logoColor=white)
![LangSmith](https://img.shields.io/badge/LangSmith-tracing-F97316)
![Coverage](https://img.shields.io/badge/coverage-94%25-22C55E)
![mypy](https://img.shields.io/badge/mypy-strict-2A6DB2)
![License](https://img.shields.io/badge/license-MIT-64748B)

</div>

---

> [!IMPORTANT]
> **What this achieves.** On 60 labelled modules the agent fixes **125/125 targeted smells** with **100% behaviour preservation** (2,525 generated equivalence cases), keeps every comment, and produces a reviewable unified diff plus characterization tests. Its verification gate rejects **94.9% of behaviour-changing patches** of the kind a careless contributor or a hallucinating LLM submits, while accepting **100% of safe edits**. A compile-only check, the gate many AI-codemod pipelines rely on, rejects **0%**.

## Headline results

| Verification gate | Behaviour-changing patches rejected ↑ | Safe patches accepted ↑ |
|---|:---:|:---:|
| Compile-only (parse + import) | 0.0% | 100% |
| **Behavioural equivalence gate (this repo)** | **94.9%** | **100%** |

<p align="center"><img src="results/gate.png" width="80%" alt="Gate"/></p>

| Autofix outcome (60 modules, 125 injected smells) | Result |
|---|:---:|
| Smells fixed | **125 / 125** |
| Output compiles | **100%** |
| Behaviour preserved (verified) | **100%** |
| Comments preserved | **100%** |
| Equivalence cases executed | 2,525 |

<details>
<summary><b>Mutants rejected by operator</b></summary>

| Mutation | Rejected |
|---|:---:|
| Flip comparison (`==`↔`!=`, `<`↔`<=`, `is`↔`is not`) | 100% |
| Off-by-one integer constant | 100% |
| Swap arithmetic (`+`↔`-`) | 100% |
| Remove `not` | 100% |
| Change string literal | 75% |

The surviving string mutants change dictionary keys or literals that none of the synthesised inputs reach, so they are *equivalent under the sampled inputs*. This is the known limit of characterization testing. Boundary-value injection (always also trying `None`) lifted this operator from 40% to 75%.

<img src="results/mutants.png" width="70%" alt="Mutants"/>
</details>

## Why it matters

Coding agents write a lot of code now, and the bottleneck has moved to **trusting** it. This repo treats "is this change safe?" as an engineering question with a measurable answer:

| Concern | Mechanism |
|---|---|
| Reformatting noise in diffs | Fixes are **span-level text edits** from AST positions, not `ast.unparse`; comments and layout outside the span are untouched |
| Nested smells (`x == None` inside a redundant `if/else`) | Non-overlapping patch selection + **fixpoint passes** |
| "Looks right" patches that change behaviour | **Differential execution** of original vs. candidate on synthesised inputs, comparing return values, exception types **and stdout** |
| Fixes that are *meant* to change behaviour | Explicit, per-patch **waivers** (for example, the mutable-default fix may change `f(x, None)`); nothing else may diverge |
| A failing patch blocking all the others | The graph **drops the offending patch and retries**, then rolls back if needed |
| LLM-proposed rewrites | Optional LangChain proposer, gated by the **same** checks; it cannot land an unverified change |

## Architecture

```mermaid
flowchart LR
    S([Python module]):::input --> A[🔍 analyze<br/>AST smell detectors]:::node
    A --> P[🧩 plan<br/>span edits ·<br/>non-overlapping set]:::node
    P --> X[✏️ apply]:::node
    X --> V{🧪 verify<br/>compiles · no new smells ·<br/>behaviour equivalent}:::gate
    V -- fail --> D[drop offending patch]:::warn
    D --> X
    V -- budget exhausted --> RB[rollback]:::warn
    V -- pass --> L[🤖 optional LLM proposal<br/>same gate]:::opt
    L --> R[📄 report<br/>unified diff ·<br/>characterization tests]:::out
    RB --> R
    R -. fixpoint: re-run until no change .-> A

    classDef input fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef node fill:#EDE9FE,stroke:#7C3AED,color:#4C1D95
    classDef gate fill:#FCE7F3,stroke:#DB2777,color:#831843
    classDef warn fill:#FEF3C7,stroke:#D97706,color:#78350F
    classDef opt fill:#F1F5F9,stroke:#94A3B8,color:#334155,stroke-dasharray: 4 3
    classDef out fill:#DCFCE7,stroke:#16A34A,color:#14532D
```

### Rules

| Code | Smell | Autofix |
|---|---|:---:|
| `RA001` | Mutable default argument | ✅ `None` + guard (docstring stays first) |
| `RA002` | `== None` / `!= None` (either side) | ✅ `is` / `is not` |
| `RA003` | Bare `except:` | ✅ `except Exception:` |
| `RA004` | Unused import (respects `__all__`) | ✅ single-name imports |
| `RA005` | `if c: return True else: return False` | ✅ `return c` (no redundant `bool()` on comparisons) |
| `RA006` | `print()` in library code | report |
| `RA007` | Function over the statement budget | report |
| `RA008` | Public function without annotations | report |

## Example output

```diff
--- a/mod_001.py
+++ b/mod_001.py
@@ -2,7 +2,7 @@
 def label_of(name: str) -> str:
-    if name == None:
+    if name is None:
         return 'unknown'
     return name.strip().title()
@@ -10,7 +10,7 @@
 def parse_int(text: str) -> int:
     try:
         return int(text)
-    except:
+    except Exception:
         return 0
```

Generated characterization tests ([`results/example_characterization_test.py`](results/example_characterization_test.py)):

```python
def test_label_of_3() -> None:
    assert repr(m.label_of(None)) == "'unknown'"
```

## Quickstart

```bash
git clone https://github.com/junaedcse/codebase-refactor-agent.git
cd codebase-refactor-agent
python -m venv .venv && source .venv/bin/activate
make install
make all          # lint → mypy --strict → tests → benchmark
```

```python
from pathlib import Path
from refactoragent.graph import refactor

state = refactor(Path("legacy/utils.py").read_text(), path="legacy/utils.py")
print(state["diff"])  # review like any PR
state["equivalence"].equivalent  # True, or the patch was dropped
state["rejected"]  # patches the gate refused, e.g. ['RA001@12']
```

**Let an LLM propose deeper rewrites, still gated**

```python
from langchain_openai import ChatOpenAI
from refactoragent.graph import build_refactor_graph

graph = build_refactor_graph(proposer=ChatOpenAI(model="gpt-4o-mini", temperature=0))
state = graph.invoke({"path": "utils.py", "original": source})
state["accepted_llm"]  # False if the proposal changed observable behaviour
```

## Evaluation methodology

* **Corpus** ([`harness/corpus.py`](harness/corpus.py)): 60 seeded modules built from 11 function templates. Each template has a clean and a smelly form; smells are injected with p = 0.5, and the (rule, function) labels are ground truth.
* **Detection** is scored per rule against those labels. It reaches 1.00 precision and recall, which is expected because the rules are deterministic AST checks on known patterns. The point of the benchmark is the **fix and gate** numbers, not detection.
* **Gate stress test:** for every refactored module, up to 5 AST mutants (234 total) and 3 benign variants (180 total: renamed locals, added comments, re-formatting) are submitted as patches.
* **Equivalence:** each public function runs on up to 24 synthesised argument tuples (from annotations, defaults and parameter-name hints, plus `None`), in a fresh namespace per call.

## Design decisions

| Decision | Why |
|---|---|
| Span edits instead of AST round-tripping | Reviewers reject diffs full of unrelated formatting churn |
| Differential testing instead of "the tests still pass" | Many legacy modules have no tests; the original code *is* the specification |
| stdout is observable behaviour | Removing a `print` silently breaks CLI consumers and log parsers |
| Waivers are explicit and per-parameter | Intended behaviour changes are documented in the patch, not hidden by a looser checker |
| The LLM is a proposer, never the judge | Same deterministic gate for human, rule-based and model-generated changes |

## Project layout

```text
src/refactoragent/
├── smells.py        # AST detectors with exact spans
├── fixes.py         # minimal-edit patches, overlap handling, waivers
├── equivalence.py   # differential execution + pytest emission
├── mutation.py      # mutants and benign variants for gate testing
└── graph.py         # LangGraph workflow + fixpoint driver
harness/             # labelled corpus, benchmark, charts
results/             # metrics, example diff, generated tests
```

## Quality gates

```text
ruff ✔   mypy --strict ✔   pytest ✔ 16 passed (94% coverage)   benchmark ✔ runs in CI
```

## Limitations & next steps

- [ ] Coverage-guided input generation (branch-targeted) to close the remaining string-mutant gap
- [ ] Class methods and stateful objects in the equivalence harness
- [ ] Open the diff as a merge request via the GitLab/GitHub API, with the generated tests attached
- [ ] `libcst`-based fixes for multi-line constructs

## License

MIT © Md Junaedur Rahman
