"""A ware's source file pattern set, resolved and matched.

The sets themselves are `meta/scripts/path_classification/path_classification_pattern_sets.py`'s; a
ware names one (`ware_registry.py`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from meta.scripts.path_classification.path_classification_pattern_sets import SETS
from meta.scripts.releases.ware_registry import Ware


def source_patterns(ware: Ware, sets: Mapping[str, tuple[str, ...]] = SETS) -> tuple[str, ...]:
    """The patterns of `ware`'s source file pattern set.

    A ware naming a set that does not exist is an error, not an empty set: read as empty, nothing
    would ever touch the ware and every check over its sources would pass.
    """
    if ware.source_set not in sets:
        raise SystemExit(
            f"ware `{ware.name}` names source file pattern set `{ware.source_set}`, which does "
            "not exist"
        )
    return sets[ware.source_set]


def matches(path: str, patterns: Iterable[str]) -> bool:
    return any(re.search(pattern, path) for pattern in patterns)
