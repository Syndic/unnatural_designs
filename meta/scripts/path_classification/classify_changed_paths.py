#!/usr/bin/env python3
"""Classify changed files into named boolean outputs for GitHub Actions.

Test each changed path against a named pattern set, and emit one `<name>=true|false` per set to
`$GITHUB_OUTPUT` so later steps can gate on it. The sets live in
`path_classification_pattern_sets.py`; callers name the ones they want. The changed paths are what
the workflow's event introduced (`--base-from-event`; devcontainer.yml), what a branch introduced
since a given base (`--base`; commit-file-via-app-selftest.yml), or a list on stdin
(`--paths-from-stdin`; the regenerate-derived-files action, whose caller's changes may be
uncommitted).

Four decisions live here so every caller inherits them:

  - **Three-dot diff.** `git diff <base>...HEAD` compares the merge base to HEAD, so a base
    that advanced under an open PR does not read as the branch's own changes. Two-dot would
    misclassify a PR the moment `main` picked up an unrelated change.
  - **Branch-creation short-circuit.** A branch-creating push has an all-zero base SHA that no
    diff can resolve; treat it as "everything changed" rather than silently skipping.
  - **The base each event diffs against.** A pull request's is its base branch's tip, and a push's
    is the previous tip. A `workflow_dispatch` changed nothing to diff: it is a request to do the
    work, so everything counts as changed. Any other event is refused.
  - **The sets are shared, not passed in.** The module is the single definition and callers select
    from it by name, so two callers that have to agree cannot differ.

Pure functions carry the logic and the tests exercise them without git or the Actions
environment.

Usage:
  python3 -m meta.scripts.path_classification.classify_changed_paths \\
    (--base-from-event | --base <ref-or-sha> | --paths-from-stdin) --emit <name> [--emit <name> ...]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from meta.scripts.common import step_outputs
from meta.scripts.path_classification.path_classification_pattern_sets import SETS

# git's null object: an all-zero object id, delivered as `github.event.before` on the push
# that first creates a branch. Any length of zeros counts (abbreviated or full 40/64 hex).
_NULL_OID_RE = re.compile(r"\A0+\Z")


# ── Pure functions (the part the tests exercise) ──────────────────────────────


def is_branch_creation(base: str) -> bool:
    """True if `base` is git's all-zero null oid (a branch-creating push has no real base)."""
    return bool(_NULL_OID_RE.match(base))


def event_base(name: str, payload: dict) -> str | None:
    """The commit a workflow's event is diffed against, or None if everything counts as changed."""
    match name:
        case "pull_request":
            return payload["pull_request"]["base"]["sha"]
        case "push":
            return payload["before"]
        case "workflow_dispatch":
            return None
    raise SystemExit(f"no base to diff a {name!r} event against")


def listed_paths(text: str) -> list[str]:
    """The paths in a newline-separated list, without the blank lines a caller's quoting leaves."""
    return [line for line in text.splitlines() if line.strip()]


def classify(files: list[str], sets: dict[str, tuple[str, ...]]) -> dict[str, bool]:
    """Map each set name to whether any changed file matches one of its patterns."""
    return {
        name: any(re.search(pattern, f) for pattern in patterns for f in files)
        for name, patterns in sets.items()
    }


def select(names: list[str]) -> dict[str, tuple[str, ...]]:
    """The named sets, in the order asked for. An unknown name is an error, not an empty set:
    a caller naming a set that does not exist would otherwise emit `name=false` on every run and
    gate its steps off forever."""
    missing = sorted(n for n in names if n not in SETS)
    if missing:
        raise SystemExit(f"no such pattern set(s): {', '.join(missing)}")
    return {name: SETS[name] for name in names}


def format_outputs(result: dict[str, bool]) -> str:
    """Render the classification as GitHub Actions step-output lines (`name=true|false\\n`)."""
    return "".join(f"{name}={'true' if hit else 'false'}\n" for name, hit in result.items())


# ── I/O wrappers (thin shells around subprocess and the runner's environment) ─


def current_event() -> tuple[str, dict]:
    """The name and payload of the event that started this workflow run."""
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    return os.environ["GITHUB_EVENT_NAME"], payload


def git_changed_files(base: str) -> list[str]:
    """Return the files this branch changed vs `base`, using a three-dot (merge-base) diff."""
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD", "--"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return listed_paths(out)


# ── Driver ────────────────────────────────────────────────────────────────────


def argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--base-from-event",
        action="store_true",
        help="Diff HEAD against the base of the GitHub event that started this run.",
    )
    source.add_argument("--base", help="Base ref or SHA to diff HEAD against.")
    source.add_argument(
        "--paths-from-stdin",
        action="store_true",
        help="Read the changed paths from stdin, one per line and relative to the repo root. An "
        "empty list is refused.",
    )
    parser.add_argument(
        "--emit",
        action="append",
        default=[],
        required=True,
        metavar="NAME",
        help="A pattern set to classify into; repeatable. Emits NAME=true if any changed path "
        "matches it.",
    )
    return parser


def changed_paths(args: argparse.Namespace) -> list[str] | None:
    """The changed paths, from the source `args` names, or None if everything counts as changed."""
    if args.paths_from_stdin:
        files = listed_paths(sys.stdin.read())
        if not files:
            # A caller wired to a misspelled output lists nothing, and every set would then read
            # `false` and turn its steps off. A diff can be empty; a list has no reason to be.
            raise SystemExit("no changed paths listed on stdin")
        print("Changed, as listed on stdin:")
        return files

    if args.base_from_event:
        name, payload = current_event()
        base = event_base(name, payload)
        if base is None:
            print(f"A {name} run has no diff; all sets treated as changed.")
            return None
    else:
        base = args.base
    if is_branch_creation(base):
        print(f"Base {base} is the null oid (branch creation); all sets treated as changed.")
        return None
    files = git_changed_files(base)
    print(f"Changed vs {base}:")
    return files


def main(argv: list[str] | None = None) -> int:
    args = argument_parser().parse_args(argv)

    sets = select(args.emit)
    files = changed_paths(args)
    if files is None:
        result = dict.fromkeys(sets, True)
    else:
        print("".join(f"  {f}\n" for f in files) or "  (none)\n", end="")
        result = classify(files, sets)

    output = format_outputs(result)
    print("Classification:")
    print("".join(f"  {line}\n" for line in output.splitlines()), end="")
    step_outputs.emit(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
