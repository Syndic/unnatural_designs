"""Which kind of branch a workflow run answers for: a release branch, an EBF release branch, or
any other.

A check whose rule depends on the branch decides it here, inside the check, because a required
job may carry no job-level `if:`, and its workflow no base-branch filter (.claude/CLAUDE.md, "A
required check cannot be filtered at the trigger").

The branch a run answers for is the one its result binds: a pull request's base, and otherwise the
branch pushed to.
"""

from __future__ import annotations

RELEASE = "release"
EBF = "ebf"
OTHER = "other"

_PREFIXES = {"release/": RELEASE, "ebf/": EBF}
_BRANCH_REF = "refs/heads/"


def branch_kind(branch: str) -> str:
    """The kind of `branch`, by the prefix the release process names its branches with."""
    for prefix, kind in _PREFIXES.items():
        if branch.startswith(prefix):
            return kind
    return OTHER


def target_branch(base_ref: str, ref: str) -> str:
    """The branch a run answers for, from `GITHUB_BASE_REF` and `GITHUB_REF`.

    `GITHUB_BASE_REF` is set only on a pull request, and is its base branch's name. A ref that is
    not a branch (a tag, a pull request's merge ref with no base) yields the empty string, which
    is no release branch: every caller then runs its check, the stricter answer.
    """
    if base_ref:
        return base_ref
    return ref.removeprefix(_BRANCH_REF) if ref.startswith(_BRANCH_REF) else ""
