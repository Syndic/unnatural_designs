#!/usr/bin/env python3
"""Holds the build's publishing targets and the ware registry equal.

A target that pushes something this repository built is how a ware reaches a consumer, so one the
registry does not name publishes with no version line, and no check here would know. The other
direction fails too: a registered publishing target that the build does not have is a ware nothing
can release.

Usage: python3 -m meta.scripts.releases.check_publishing_targets [-- <bazel flags>]
"""

from __future__ import annotations

import sys
from collections.abc import Iterable

from meta.scripts.common.workspace import exit_status
from meta.scripts.releases.bazel_query import query
from meta.scripts.releases.ware_registry import WARES, Ware

# The rule kinds that publish. A new way to publish (a wheel upload, a release asset) is a kind
# to add here when its rule is adopted, or its targets go unseen.
PUBLISHING_KINDS = ("oci_push",)

# `kind` matches a regex against `<kind> rule`, so anchor it: `oci_push` must not find a rule
# someone names `my_oci_push_wrapper`.
QUERY = f'kind("^({"|".join(PUBLISHING_KINDS)}) rule$", //...)'

_REGISTRY = "meta/scripts/releases/ware_registry.py"


def findings(publishing_targets: Iterable[str], wares: Iterable[Ware]) -> list[str]:
    """One `path:line: message` per publishing target with no ware, and per ware with no target."""
    built = set(publishing_targets)
    registered = {ware.publishing_target: ware.name for ware in wares}
    found = [
        f"{_REGISTRY}:1: `{label}` is a publishing target and no registered ware's. Register the "
        "ware it publishes."
        for label in sorted(built - set(registered))
    ]
    found += [
        f"{_REGISTRY}:1: ware `{registered[label]}` names publishing target `{label}`, which is "
        f"not a {' or '.join(f'`{kind}`' for kind in PUBLISHING_KINDS)} target in the build"
        for label in sorted(set(registered) - built)
    ]
    return found


def main(argv: list[str]) -> int:
    targets = query(QUERY, bazel_flags(argv))
    found = findings(targets, WARES)
    for line in found:
        print(line)
    if not found:
        print(f"{len(targets)} publishing target(s), each a registered ware's")
    return exit_status(len(found))


def bazel_flags(argv: list[str]) -> list[str]:
    """The flags after `--`. Anything else is refused, so a mistyped flag is not dropped."""
    if not argv:
        return []
    if argv[0] != "--":
        raise SystemExit(f"unexpected argument {argv[0]!r}; bazel flags go after `--`")
    return argv[1:]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
