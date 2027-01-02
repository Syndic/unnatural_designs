#!/usr/bin/env python3
"""Runs the shared base image and checks the plumbing command it ships.

It runs on the runner and asks the image through `docker run`, one command each, because the image
has no Python to run a module with. The layer layout is unit-tested without a daemon
(`//meta/devcontainer_base:test_image_layers`); this is what only a running container shows.

Usage: python3 -m meta.scripts.devcontainer_smoke.smoke_test_base_image <image>
"""

from __future__ import annotations

import argparse
import subprocess
import sys

_COMMAND = "devcontainer-plumbing"
_LIBRARY = "/usr/local/share/devcontainer-plumbing/host-state-bridge.sh"
_USAGE_ERROR = 2


def run_in(image: str, *argv: str) -> tuple[int, str]:
    """The exit status and combined output of `argv` in a fresh container of `image`."""
    done = subprocess.run(
        ["docker", "run", "--rm", image, *argv],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return done.returncode, done.stdout


def problems(image: str) -> list[str]:
    """What is wrong with `image`; empty when nothing is."""
    found = []
    for what, argv in (
        (f"{_COMMAND} is not an executable on PATH", ("which", _COMMAND)),
        # The command is installed without its library beside it, so this is where it looks for one.
        (f"{_LIBRARY} is not readable", ("test", "-r", _LIBRARY)),
    ):
        status, output = run_in(image, *argv)
        if status != 0:
            found.append(f"{what} (exit {status}): {output.strip()}")
    # A missing or unknown verb must be a usage error, not a silent no-op or a partial apply.
    for argv in ((_COMMAND, "bogus-verb"), (_COMMAND,)):
        status, output = run_in(image, *argv)
        if status != _USAGE_ERROR or not output.startswith("usage:"):
            found.append(
                f"`{' '.join(argv)}` exited {status}, not {_USAGE_ERROR} with a usage line: "
                f"{output.strip()}"
            )
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("image")
    image = parser.parse_args(argv).image
    found = problems(image)
    for problem in found:
        print(f"::error::base image smoke test: {problem}")
    if not found:
        print("base image smoke test OK")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
