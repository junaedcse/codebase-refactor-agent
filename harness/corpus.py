"""Seeded corpus of small Python modules with injected, labelled code smells.

Each function template has a clean form and one smelly variant. A module samples
several templates and injects smells with probability ``p``; the labels say exactly
which (rule, function) pairs a perfect detector should report.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from refactoragent.smells import Rule

# name -> (clean source, smelly source, injected rule)
TEMPLATES: dict[str, tuple[str, str, Rule]] = {
    "append_tag": (
        "def append_tag(tag: str, tags: list | None = None) -> list:\n"
        "    if tags is None:\n        tags = []\n    tags.append(tag)\n    return tags\n",
        "def append_tag(tag: str, tags: list = []) -> list:\n"
        "    tags.append(tag)\n    return tags\n",
        Rule.MUTABLE_DEFAULT,
    ),
    "merge_counts": (
        "def merge_counts(data: dict, extra: dict | None = None) -> dict:\n"
        "    out = dict(extra or {})\n    for k, v in data.items():\n"
        "        out[k] = out.get(k, 0) + v\n    return out\n",
        "def merge_counts(data: dict, extra: dict = {}) -> dict:\n"
        "    out = dict(extra)\n    for k, v in data.items():\n"
        "        out[k] = out.get(k, 0) + v\n    return out\n",
        Rule.MUTABLE_DEFAULT,
    ),
    "label_of": (
        "def label_of(name: str) -> str:\n    if name is None:\n        return 'unknown'\n"
        "    return name.strip().title()\n",
        "def label_of(name: str) -> str:\n    if name == None:\n        return 'unknown'\n"
        "    return name.strip().title()\n",
        Rule.NONE_COMPARISON,
    ),
    "has_value": (
        "def has_value(data: dict) -> bool:\n    return data.get('value') is not None\n",
        "def has_value(data: dict) -> bool:\n    return data.get('value') != None\n",
        Rule.NONE_COMPARISON,
    ),
    "parse_int": (
        "def parse_int(text: str) -> int:\n    try:\n        return int(text)\n"
        "    except ValueError:\n        return 0\n",
        "def parse_int(text: str) -> int:\n    try:\n        return int(text)\n"
        "    except:\n        return 0\n",
        Rule.BARE_EXCEPT,
    ),
    "first_item": (
        "def first_item(items: list) -> object:\n    try:\n        return items[0]\n"
        "    except IndexError:\n        return None\n",
        "def first_item(items: list) -> object:\n    try:\n        return items[0]\n"
        "    except:  # empty input\n        return None\n",
        Rule.BARE_EXCEPT,
    ),
    "is_even": (
        "def is_even(n: int) -> bool:\n    return n % 2 == 0\n",
        "def is_even(n: int) -> bool:\n    if n % 2 == 0:\n        return True\n"
        "    else:\n        return False\n",
        Rule.REDUNDANT_BOOL_RETURN,
    ),
    "is_blank": (
        "def is_blank(text: str) -> bool:\n    return not text.strip()\n",
        "def is_blank(text: str) -> bool:\n    if not text.strip():\n        return True\n"
        "    else:\n        return False\n",
        Rule.REDUNDANT_BOOL_RETURN,
    ),
    "clamp": (
        "def clamp(x: int, n: int) -> int:\n    return max(0, min(x, n))\n",
        "def clamp(x: int, n: int) -> int:\n    print('clamping', x)\n"
        "    return max(0, min(x, n))\n",
        Rule.PRINT_IN_LIBRARY,
    ),
    "slugify": (
        "def slugify(text: str) -> str:\n    return '-'.join(text.lower().split())\n",
        "def slugify(text: str) -> str:\n    return '-'.join(text.lower().split())\n",
        Rule.UNUSED_IMPORT,
    ),  # smell injected at module level: `import os`
    "total": (
        "def total(values: list) -> int:\n"
        "    return sum(v for v in values if isinstance(v, int))\n",
        "def total(values: list) -> int:\n"
        "    return sum(v for v in values if isinstance(v, int))\n",
        Rule.UNUSED_IMPORT,
    ),
}


@dataclass(frozen=True, slots=True)
class Module:
    name: str
    source: str
    labels: frozenset[tuple[Rule, str]]  # (rule, function) a perfect detector reports


def build(n: int = 60, p: float = 0.5, seed: int = 5) -> list[Module]:
    rng = random.Random(seed)
    mods = []
    for i in range(n):
        picks = rng.sample(sorted(TEMPLATES), rng.randint(3, 6))
        parts, labels, imports = [], set(), []
        for name in picks:
            clean, smelly, rule = TEMPLATES[name]
            if rng.random() < p:
                parts.append(smelly)
                if rule is Rule.UNUSED_IMPORT:  # module-level smell
                    imports.append("import os\n")
                    labels.add((rule, "<module>"))
                else:
                    labels.add((rule, name))
            else:
                parts.append(clean)
        header = f'"""Generated module {i}."""\n' + "".join(dict.fromkeys(imports))
        src = header + "\n\n" + "\n\n".join(parts)
        mods.append(Module(f"mod_{i:03d}", src, frozenset(labels)))
    return mods
