"""A ware's version: the two shapes a version file may hold, and how one is read.

On main a version file reads `X.Y.Z+snapshot`; on a release branch a released ware's reads exact
`X.Y.Z` (root `CONTEXT.md`, "Snapshot version"). Nothing else is a version here: no pre-release
tags, no other build metadata, no leading zeros.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import NamedTuple

_SNAPSHOT_SUFFIX = "+snapshot"
_NUMBER = r"(0|[1-9]\d*)"
_VERSION = re.compile(rf"\A{_NUMBER}\.{_NUMBER}\.{_NUMBER}({re.escape(_SNAPSHOT_SUFFIX)})?\Z")

# The one file name whose version is a field rather than the whole content.
_PYPROJECT = "pyproject.toml"


class Version(NamedTuple):
    major: int
    minor: int
    patch: int
    snapshot: bool

    def __str__(self) -> str:
        suffix = _SNAPSHOT_SUFFIX if self.snapshot else ""
        return f"{self.major}.{self.minor}.{self.patch}{suffix}"


def parse(text: str) -> Version | None:
    """The version `text` spells, or None if it is neither shape."""
    match = _VERSION.match(text)
    if match is None:
        return None
    major, minor, patch, snapshot = match.groups()
    return Version(int(major), int(minor), int(patch), snapshot is not None)


def version_text(version_file: Path) -> str:
    """The version string a version file carries, unparsed.

    A `pyproject.toml` carries it as `[project].version`; any other file is the version and a
    trailing newline. Raises OSError for a file that cannot be read and ValueError for a
    `pyproject.toml` with no such field, so a caller reports either instead of reading an empty
    string as a version.
    """
    content = version_file.read_text(encoding="utf-8")
    if version_file.name != _PYPROJECT:
        return content.removesuffix("\n")
    try:
        version = tomllib.loads(content)["project"]["version"]
    except (tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"no readable `[project].version`: {exc!r}") from exc
    if not isinstance(version, str):
        raise ValueError(f"`[project].version` is not a string: {version!r}")
    return version


def read(version_file: Path) -> Version | str:
    """A version file's version, or a sentence saying why it has none."""
    try:
        text = version_text(version_file)
    except OSError as exc:
        return f"cannot be read ({exc.strerror or exc})"
    except ValueError as exc:
        return str(exc)
    version = parse(text)
    if version is None:
        return f"reads {text!r}, which is neither `X.Y.Z{_SNAPSHOT_SUFFIX}` nor exact `X.Y.Z`"
    return version
