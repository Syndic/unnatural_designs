"""`bazel query`, for the checks that ask the build graph a question."""

from __future__ import annotations

import subprocess

from meta.scripts.common.workspace import workspace_root


def query(expression: str, bazel_flags: list[str]) -> list[str]:
    """The labels `expression` selects, one per line of `bazel query`'s output.

    A failed query raises: an unanswered question is not an empty answer.
    """
    result = subprocess.run(
        ["bazel", "query", *bazel_flags, expression, "--output=label"],
        cwd=workspace_root(),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"`bazel query {expression}` failed:\n{result.stderr}")
    return [line for line in result.stdout.splitlines() if line]
