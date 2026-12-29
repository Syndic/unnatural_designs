"""The base image's own source patterns: what it is built from beyond the common file pattern set.

Each ware's own patterns are a module of this name in the ware's directory
(`meta/scripts/path_classification/README.md`), so an edit to them counts toward that ware and no
other.

Patterns are matched with `re.search`, so each one anchors itself.
"""

from __future__ import annotations

SOURCES = (
    # A plain prefix rather than a per-file allowlist. The README under here is rationale rather
    # than build input, but the image is cheap to rebuild and an allowlist would drift from the
    # directory.
    r"^meta/devcontainer_base/",
)
