"""Every ware this repository publishes: where its version lives, what it is built from, and what
pushes it.

Constants and nothing else, in the style of
`meta/scripts/path_classification/path_classification_pattern_sets.py`. A ware names its source
file pattern set, which `sources.py` builds. The vocabulary (ware, source file pattern set,
snapshot version) is root `CONTEXT.md`'s, under "Releases"; the release model is `docs/adr/0004`.

Registering a ware is adding an entry here, a version file reading `0.0.0+snapshot`, and its source
file pattern set. `meta/scripts/path_classification/README.md` has the steps for the set, and the
rule every segment of the ware's directory path has to follow. The checks beside this module hold
the rest: `check_ware_registry` the entry itself, `check_version_files` the version its branch calls
for, `check_file_classification` that every tracked file is some ware's or the repository's,
`check_publishing_targets` that nothing publishes unregistered, and `check_source_coverage` that
the named pattern set covers what the publishing target is built from.
"""

from __future__ import annotations

from typing import Final, NamedTuple

# This module, as a path: what a finding about a registration points at.
REGISTRY: Final = "meta/scripts/releases/ware_registry.py"


class Ware(NamedTuple):
    """One ware's registration."""

    # The ware's directory, relative to the repository root. It is also the ware's name, and the
    # prefix of its release tags (`<name>/vX.Y.Z`).
    name: str
    # Where its version is read from: `pyproject.toml` for a Python ware, since that is where its
    # ecosystem expects it, and a `VERSION` file otherwise.
    version_file: str
    # Its source file pattern set, as a key of `sources.py`'s `SOURCE_SETS`.
    source_set: str
    # The Bazel target that pushes its artifacts.
    publishing_target: str


# TEND(ware-expand): add an entry for each new ware.
WARES: Final[tuple[Ware, ...]] = (
    Ware(
        name="meta/devcontainer_base",
        version_file="meta/devcontainer_base/VERSION",
        source_set="devcontainer_base",
        publishing_target="//meta/devcontainer_base:push",
    ),
)
