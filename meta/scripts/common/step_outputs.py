"""Writes a step's outputs, for the modules a workflow or composite action runs."""

import os
import sys
import uuid
from collections.abc import Iterable


def list_output(name: str, lines: Iterable[str]) -> str:
    """The step-output text that sets `name` to `lines`, newline-separated.

    The delimiter is random, so no line can end the value early.
    """
    end = f"end-{uuid.uuid4()}"
    return "".join(f"{line}\n" for line in (f"{name}<<{end}", *lines, end))


def emit(text: str) -> None:
    """Append step outputs to $GITHUB_OUTPUT; print to stderr if unset (local invocation)."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        print(f"GITHUB_OUTPUT not set; would emit:\n{text}", file=sys.stderr, end="")
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)
