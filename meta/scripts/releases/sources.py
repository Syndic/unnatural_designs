"""Each ware's source file pattern set, built and matched.

A ware's set is the common file pattern set and the ware's own patterns. The join is made here,
for every ware, so none can leave the common set out. The patterns are
`common_file_pattern_set.py` in `meta/scripts/path_classification/`, and a
`source_file_pattern_set.py` in each ware's directory. A ware names its set by its key in
`SOURCE_SETS` (`ware_registry.py`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from meta.devcontainer_base import source_file_pattern_set as devcontainer_base
from meta.scripts.path_classification.common_file_pattern_set import COMMON
from meta.scripts.releases.ware_registry import Ware

# Each ware's own patterns, by the name its registration gives.
# TEND(ware-expand): add an entry for each new ware, importing its `source_file_pattern_set`.
_OWN: dict[str, tuple[str, ...]] = {
    "devcontainer_base": devcontainer_base.SOURCES,
}

SOURCE_SETS: dict[str, tuple[str, ...]] = {name: (*COMMON, *own) for name, own in _OWN.items()}


def source_patterns(
    ware: Ware, sets: Mapping[str, tuple[str, ...]] = SOURCE_SETS
) -> tuple[str, ...]:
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
