#!/usr/bin/env python3
"""Which kind of branch a workflow run answers for: a release branch, an EBF release branch, or
any other.

A check that cannot hold on a release tree reports "not applicable" there instead of running, and
that has to be a step condition: a required job may carry no job-level `if:`, and its workflow no
base-branch filter (.claude/CLAUDE.md, "A required check cannot be filtered at the trigger"). This
module is what those step conditions read, so the decision is a tested function rather than an
expression repeated in each workflow.

The branch a run answers for is the one its result binds: a pull request's base, and otherwise the
branch pushed to.

Usage: python3 -m meta.scripts.releases.branch_kinds
  Reads GITHUB_BASE_REF and GITHUB_REF; appends `kind=release|ebf|other` to $GITHUB_OUTPUT.
"""

from __future__ import annotations

import os
import sys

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


def main() -> int:
    branch = target_branch(os.environ.get("GITHUB_BASE_REF", ""), os.environ.get("GITHUB_REF", ""))
    kind = branch_kind(branch)
    print(f"target branch: {branch or '(none)'}; kind: {kind}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"kind={kind}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
