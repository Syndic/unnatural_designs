"""Tests for the common file pattern set."""

import re
import unittest

import meta.scripts.path_classification.path_classification_pattern_sets as pattern_sets
from meta.scripts.path_classification import common_file_pattern_set
from meta.scripts.path_classification.common_file_pattern_set import COMMON
from meta.scripts.path_classification.path_classification_pattern_sets import BASE

_SETS_MODULE = pattern_sets.__name__.replace(".", "/") + ".py"


class TestCommonFilePatternSet(unittest.TestCase):
    """That every tracked file is classified is `File classification check`'s, which reads the
    tree; these hold the relations a tree cannot show until a file exists to break them."""

    def in_common(self, path: str) -> bool:
        return any(re.search(pattern, path) for pattern in COMMON)

    def test_it_does_not_claim_what_the_base_image_is_built_from(self):
        for path in (
            _SETS_MODULE,
            "MODULE.bazel",
            ".bazelversion",
            "meta/devcontainer-base/BUILD.bazel",
            "meta/devcontainer-base/VERSION",
            "meta/devcontainer-base/scripts/devcontainer-plumbing.sh",
        ):
            with self.subTest(path=path):
                self.assertTrue(any(re.search(pattern, path) for pattern in BASE))
                self.assertFalse(self.in_common(path))

    def test_it_claims_the_module_that_defines_it(self):
        self.assertTrue(self.in_common(common_file_pattern_set.__name__.replace(".", "/") + ".py"))

    def test_it_claims_the_rest_of_its_package(self):
        package = _SETS_MODULE.rsplit("/", 1)[0]
        for name in ("classify_changed_paths.py", "BUILD.bazel", "README.md"):
            with self.subTest(name=name):
                self.assertTrue(self.in_common(f"{package}/{name}"))

    def test_it_claims_what_the_glossary_says_it_does(self):
        # CI, repo tooling, docs, this repo's own devcontainer.
        for path in (
            ".github/workflows/ci.yml",
            "meta/scripts/releases/ware_registry.py",
            "docs/adr/0004-releases-are-cut-by-our-own-tooling.md",
            "README.md",
            ".devcontainer/Dockerfile",
            "MODULE.bazel.lock",
        ):
            with self.subTest(path=path):
                self.assertTrue(self.in_common(path))

    def test_it_is_not_everything_else(self):
        for path in ("newdir/file.txt", "NEWFILE", "meta/newdir/file.txt", "MODULE.bazel.bak"):
            with self.subTest(path=path):
                self.assertFalse(self.in_common(path))

    def test_every_pattern_compiles(self):
        for pattern in COMMON:
            re.compile(pattern)


if __name__ == "__main__":
    unittest.main()
