"""The common file pattern set: the checked-in files every ware is built from.

A change under it is a change to every ware (root CONTEXT.md, "Releases"). A ware's source file
pattern set is this set and the ware's own patterns, joined in `meta/scripts/releases/sources.py`,
so no ware can leave it out.

It matches the file that defines it, so an edit to it counts toward every ware. It is a module of
its own so that an edit to any other set does not.

Patterns are matched with `re.search`, so each one anchors itself.
"""

from __future__ import annotations

# The module you are reading, as a path.
MODULE = (r"^meta/scripts/path_classification/common_file_pattern_set\.py$",)

# The module graph every publishing target resolves its rules and base layers from, and the Bazel
# release that builds it. `BAZEL` in `path_classification_pattern_sets.py` is built from these and
# has why each is matched whole and at the root.
BAZEL_MANIFESTS = (
    r"^MODULE\.bazel$",
    r"^\.bazelversion$",
)

COMMON = (
    *BAZEL_MANIFESTS,
    *MODULE,
)
