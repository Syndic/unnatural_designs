"""The least a ware's version may move by at its next release, from the PRs merged since its last.

Pure functions the release jobs call (`docs/adr/0004`); gathering the PRs is theirs.
"""

from __future__ import annotations

import enum
from collections.abc import Iterable, Mapping
from typing import NamedTuple

from meta.scripts.path_classification.path_classification_pattern_sets import SETS
from meta.scripts.releases import versions
from meta.scripts.releases.conventional_titles import ChangeKind, change_kind
from meta.scripts.releases.sources import matches, source_patterns
from meta.scripts.releases.versions import Version
from meta.scripts.releases.ware_registry import Ware


class Level(enum.IntEnum):
    PATCH = 1
    MINOR = 2
    MAJOR = 3


class MergedPR(NamedTuple):
    """One PR as main records it."""

    title: str
    # Every path the PR changed, relative to the repository root.
    files: tuple[str, ...]
    # Whether the `Release` app authored it. Such a PR records a release instead of changing a
    # ware, so it counts toward nothing.
    by_release_app: bool = False


_FROM_1_0_0 = {
    ChangeKind.BREAKING: Level.MAJOR,
    ChangeKind.FEATURE: Level.MINOR,
    ChangeKind.OTHER: Level.PATCH,
}
# While a ware's major is 0 every level shifts down one, so `1.0.0` is only ever chosen.
_BEFORE_1_0_0 = {
    ChangeKind.BREAKING: Level.MINOR,
    ChangeKind.FEATURE: Level.PATCH,
    ChangeKind.OTHER: Level.PATCH,
}


def minimum_bump(
    ware: Ware,
    current_version: Version,
    prs: Iterable[MergedPR],
    sets: Mapping[str, tuple[str, ...]] = SETS,
) -> Level | None:
    """The lowest level `ware`'s next release may take, or None if it has no unreleased changes.

    `prs` are those merged since the ware's last release, or since its registration if it has none
    (`unreleased_since`). The answer is the highest change kind among the ones that touched its
    source file pattern set, as the level `current_version` gives that kind. One PR carries one
    kind, so a PR touching two wares counts the same toward both.

    Raises ValueError for a counted PR whose title is not conventional. Every PR since a ware's
    registration passed `Conventional PR title check`, so such a title means the input is not what
    this function is specified over, and no level computed from it would be a minimum.
    """
    patterns = source_patterns(ware, sets)
    kinds = []
    for pr in prs:
        if pr.by_release_app or not any(matches(path, patterns) for path in pr.files):
            continue
        kind = change_kind(pr.title)
        if kind is None:
            raise ValueError(f"{pr.title!r} touched `{ware.name}` and is not a conventional title")
        kinds.append(kind)
    if not kinds:
        return None
    levels = _BEFORE_1_0_0 if current_version.major == 0 else _FROM_1_0_0
    return levels[max(kinds)]


def _tag_prefix(ware: Ware) -> str:
    return f"{ware.name}/v"


def release_tag(ware: Ware, version: Version) -> str:
    """The git tag naming `version` of `ware`."""
    return f"{_tag_prefix(ware)}{version.major}.{version.minor}.{version.patch}"


def unreleased_since(ware: Ware, tags: Iterable[str], registered_at: str) -> str:
    """The ref `ware`'s unreleased changes are counted from.

    Its highest release tag among `tags`, which may be every tag in the repository; or
    `registered_at`, the commit that registered it, when it has none. Highest by version, not
    newest by date: an EBF tags an older line after a newer one exists.
    """
    prefix = _tag_prefix(ware)
    released = []
    for tag in tags:
        if not tag.startswith(prefix):
            continue
        version = versions.parse(tag.removeprefix(prefix))
        if version is not None and not version.snapshot:
            released.append((version, tag))
    return max(released)[1] if released else registered_at
