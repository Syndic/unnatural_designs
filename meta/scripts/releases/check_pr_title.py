#!/usr/bin/env python3
"""Holds a pull request's title to the conventional shape, and to what its base branch takes.

The rule is `conventional_titles.py`'s. This reads the PR from the environment, since a title is
user-written text that must never be spliced into a shell command.

Usage: PR_TITLE=<title> PR_BASE_REF=<base branch> python3 -m meta.scripts.releases.check_pr_title
"""

from __future__ import annotations

import os
import sys

from meta.scripts.releases.conventional_titles import title_problem


def main() -> int:
    title = os.environ.get("PR_TITLE")
    base = os.environ.get("PR_BASE_REF")
    if not title or not base:
        print("PR_TITLE and PR_BASE_REF must both be set; this check reads a pull request")
        return 1
    problem = title_problem(title, base)
    if problem:
        print(f"::error title=PR title::{problem}")
        return 1
    print(f"{title!r} is a conventional title `{base}` takes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
