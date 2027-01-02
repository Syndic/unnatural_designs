#!/usr/bin/env python3
"""Ask GHCR whether it serves the shared base image the tree pins, and answer a job of
`devcontainer.yml` with it.

The one definition of "the registry serves the pin": a reference to the pinned digest, or a tag,
resolves to that digest. Anything else is not served, whatever the reason (absent, another digest,
inspect failed or timed out). A tree whose pin cannot be read, or a registry that could not be
asked, is neither answer: every command fails on it. The pin and the repository come from
sync_base_image_pin.py, so the digest has one parser.

    python3 -m meta.scripts.derived_files.base_image_served probe --base-edited <true|false>

`changes`' probe. Writes the step output `pin`: `edited` when this change touches a path in the
`BASE` pattern set, moving the pin or not, since `publish` pushes the image on merge either way;
otherwise `published` or `unpublished`.

    python3 -m meta.scripts.derived_files.base_image_served check --probed <pin>

`Base image pin published`. Fails while the pin is not served. It takes only `edited` from the
probe and asks the registry again otherwise: re-running only this failed job reuses the probe's
answer, so a publish that has since landed would stay red.

    python3 -m meta.scripts.derived_files.base_image_served verify --tag <tag> [--tag <tag> ...]

`publish`'s check of the push it just made: the pinned digest, which a consumer's `FROM` resolves,
and each tag, which `crane tag` can leave behind.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from meta.scripts.common import step_outputs
from meta.scripts.derived_files.sync_base_image_pin import BASE_REPOSITORY, pinned_digest

# Long enough for a slow registry answer, short enough that a stalled one cannot hold the job.
_INSPECT_TIMEOUT_SECONDS = 60

# Seconds `verify` waits before each retry. It runs right after `crane tag`, and GHCR does not
# document tag resolution as read-your-writes, so a miss may only be lag.
_RETRY_DELAYS = (5, 10)

_DOCKERFILE = Path(".devcontainer/Dockerfile")


class Inspection(NamedTuple):
    """What `docker buildx imagetools inspect` said, or `returncode=None` if it timed out."""

    returncode: int | None
    digest: str
    stderr: str


def inspect(ref: str) -> Inspection:
    try:
        done = subprocess.run(
            ["docker", "buildx", "imagetools", "inspect", "--format", "{{.Manifest.Digest}}", ref],
            capture_output=True,
            text=True,
            timeout=_INSPECT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return Inspection(None, "", "")
    return Inspection(done.returncode, done.stdout.strip(), done.stderr)


def verdict(ref: str, pinned: str, result: Inspection) -> tuple[bool, str]:
    """Whether `result` shows `ref` serving `pinned`, and the line that says so."""
    if result.returncode is None:
        return False, f"{ref} did not resolve: inspect timed out after {_INSPECT_TIMEOUT_SECONDS}s."
    if result.returncode != 0:
        return False, f"{ref} did not resolve: inspect exited {result.returncode}."
    if result.digest != pinned:
        return (
            False,
            f"{ref} resolved to '{result.digest or 'nothing'}', but the tree pins {pinned}.",
        )
    return True, f"{ref} is served."


class Registry(NamedTuple):
    """GHCR, asked about the digest the tree pins."""

    pinned: str
    inspector: Callable[[str], Inspection]

    def serves(self, tag: str | None = None) -> bool:
        """Whether the pinned digest, or `tag`, resolves to the pin. Logs the answer."""
        ref = f"{BASE_REPOSITORY}@{self.pinned}" if tag is None else f"{BASE_REPOSITORY}:{tag}"
        result = self.inspector(ref)
        served, line = verdict(ref, self.pinned, result)
        print(line)
        if result.stderr:
            print("Its stderr follows:")
            print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
        return served


def probe(registry: Registry, base_edited: str) -> int:
    match base_edited:
        case "true":
            pin = "edited"
        case "false":
            pin = "published" if registry.serves() else "unpublished"
        case _:
            raise ValueError(f"unexpected base classification {base_edited!r}")
    print(f"The pin is {pin}.")
    step_outputs.emit(f"pin={pin}\n")
    return 0


def check(registry: Registry, probed: str) -> int:
    match probed:
        case "edited":
            print("This run builds the pinned image from the tree; publish pushes it on main.")
            return 0
        case "published" | "unpublished":
            pass
        case _:
            raise ValueError(f"unexpected pin state {probed!r}")
    if registry.serves():
        print("GHCR serves the base image this tree pins.")
        return 0
    print(
        "::error title=Base image pin not published::GHCR does not serve the base image this tree "
        "pins; the output above logs the digest and the registry's response. If the publish for "
        "the merge that moved the pin is still running, re-run this check once it finishes. "
        "Otherwise republish: run the Devcontainer workflow on main."
    )
    return 1


def verify(registry: Registry, tags: list[str], sleep: Callable[[float], None]) -> int:
    for tag in (None, *tags):
        served = registry.serves(tag)
        for delay in _RETRY_DELAYS:
            if served:
                break
            sleep(delay)
            served = registry.serves(tag)
        if not served:
            print(
                f"::error::The base image{f' tag :{tag}' if tag else ''} is not served as main "
                f"pins it after {len(_RETRY_DELAYS) + 1} attempts. Re-run this job — crane tags "
                "non-atomically."
            )
            return 1
    print("The pinned base image is published and every tag points at it.")
    return 0


def main(
    argv: list[str] | None = None,
    *,
    dockerfile: Path = _DOCKERFILE,
    inspector: Callable[[str], Inspection] = inspect,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe").add_argument("--base-edited", required=True)
    commands.add_parser("check").add_argument("--probed", required=True)
    commands.add_parser("verify").add_argument("--tag", action="append", required=True)
    args = parser.parse_args(argv)

    try:
        registry = Registry(pinned_digest(dockerfile.read_text(encoding="utf-8")), inspector)
        match args.command:
            case "probe":
                return probe(registry, args.base_edited)
            case "check":
                return check(registry, args.probed)
            case _:
                return verify(registry, args.tag, sleep)
    except (OSError, ValueError) as exc:
        print(f"::error::base_image_served.py failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
