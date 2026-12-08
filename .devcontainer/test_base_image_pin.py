"""Asserts the Dockerfile pins the base image this tree actually builds.

The pin is derived, not depended on: the digest is a pure function of `meta/devcontainer-base/`
plus the upstream base in `MODULE.bazel`, so a change to either restales it in the same commit.
The `base-image-pin` pre-commit hook rewrites it, exactly as `bazel mod tidy` does for
`MODULE.bazel.lock`. This is the backstop under that hook: hooks don't run for `--no-verify`, a
web edit, or the helper app's API commits, and don't re-run when a branch rebases onto someone
else's base change — two individually-fresh pins can be jointly stale. It can be a plain test
rather than a CI job because the digest falls out of an already-built artifact and needs no
daemon.

Without it, a stale pin is invisible: the devcontainer still builds, from the previous image, and
the difference only shows up as plumbing that mysteriously predates your change.
"""

import sys
import unittest

from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.derived_files.sync_base_image_pin import index_digest, pinned_digest

_HERE = RUNFILES_ROOT / ".devcontainer"
_DOCKERFILE = _HERE / "Dockerfile"
_LAYOUT_INDEX = RUNFILES_ROOT / "meta" / "devcontainer-base" / "image" / "index.json"


class TestBaseImagePinIsFresh(unittest.TestCase):
    def test_pin_matches_the_built_image(self):
        built = index_digest(_LAYOUT_INDEX.read_text(encoding="utf-8"))
        current = pinned_digest(_DOCKERFILE.read_text(encoding="utf-8"))
        self.assertEqual(
            current,
            built,
            "The devcontainer's base-image pin is stale. Run:\n"
            "  bazel build //meta/devcontainer-base:image && "
            "python3 -m meta.scripts.derived_files.sync_base_image_pin\n"
            "and commit .devcontainer/Dockerfile. The digest is reproducible, so this is the "
            "one a merge will publish.",
        )


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
