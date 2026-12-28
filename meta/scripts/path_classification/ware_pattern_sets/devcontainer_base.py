"""The base image's own source patterns: what it is built from beyond the common file pattern set.

One module per ware (`meta/scripts/path_classification/README.md`), matching the file that defines
it, so an edit here counts toward this ware and no other.

Patterns are matched with `re.search`, so each one anchors itself.
"""

from __future__ import annotations

# The module you are reading, as a path.
MODULE = (r"^meta/scripts/path_classification/ware_pattern_sets/devcontainer_base\.py$",)

SOURCES = (
    # A plain prefix rather than a per-file allowlist. The README under here is rationale rather
    # than build input, but the image is cheap to rebuild and an allowlist would drift from the
    # directory.
    r"^meta/devcontainer-base/",
    *MODULE,
)
