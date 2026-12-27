"""The mapping from a conventional PR title to a change kind, and what a title must be to merge.

PRs land by squash, so a PR's title is the commit main records, and the release process reads a
ware's minimum bump off those titles (`docs/adr/0004`). A title is `type(scope)!: description`,
with the scope and the `!` optional.
"""

from __future__ import annotations

import enum
import re

from meta.scripts.releases.branch_kinds import EBF, branch_kind

FEATURE_TYPE = "feat"

# The types a title may carry: Conventional Commits' two, and the rest of the Angular convention
# its specification points at. Closed, so a typo is refused instead of read as an "other" change.
TYPES = frozenset(
    {
        FEATURE_TYPE,
        "fix",
        "build",
        "chore",
        "ci",
        "docs",
        "perf",
        "refactor",
        "revert",
        "style",
        "test",
    }
)

_TITLE = re.compile(r"\A(?P<type>[a-z]+)(?:\((?P<scope>[^()]+)\))?(?P<breaking>!)?: \S")


class ChangeKind(enum.IntEnum):
    """What a PR does to a ware it touches, ordered so the highest among several is `max`."""

    OTHER = 1
    FEATURE = 2
    BREAKING = 3


def change_kind(title: str) -> ChangeKind | None:
    """The change kind `title` declares, or None if it is not a conventional title."""
    match = _TITLE.match(title)
    if match is None or match["type"] not in TYPES:
        return None
    if match["breaking"]:
        return ChangeKind.BREAKING
    return ChangeKind.FEATURE if match["type"] == FEATURE_TYPE else ChangeKind.OTHER


def title_problem(title: str, base_branch: str) -> str | None:
    """Why a PR titled `title` may not merge into `base_branch`, or None if it may.

    Into an EBF release branch only an "other" title passes, whatever the ware's version: an EBF
    release is always a patch and exists to carry a fix (`docs/adr/0005`).
    """
    kind = change_kind(title)
    if kind is None:
        return (
            f"{title!r} is not a conventional title. Write `type(scope)!: description`, the scope "
            f"and `!` optional, with a type from: {', '.join(sorted(TYPES))}."
        )
    if branch_kind(base_branch) == EBF and kind is not ChangeKind.OTHER:
        return (
            f"{title!r} declares a {kind.name.lower()} change, and `{base_branch}` is an EBF "
            f"release branch, which takes neither `{FEATURE_TYPE}` nor `!`: its release is a patch."
        )
    return None
