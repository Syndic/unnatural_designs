"""Tests for the repository file pattern set."""

import re
import unittest

from meta.scripts.path_classification import (
    common_file_pattern_set,
    path_classification_pattern_sets,
    repository_file_pattern_set,
)
from meta.scripts.path_classification.common_file_pattern_set import COMMON
from meta.scripts.path_classification.repository_file_pattern_set import REPO
from meta.scripts.path_classification.ware_pattern_sets import devcontainer_base


def path_of(module) -> str:
    return module.__name__.replace(".", "/") + ".py"


class TestRepositoryFilePatternSet(unittest.TestCase):
    """That every tracked file is classified is `File classification check`'s, which reads the
    tree; these hold the relations a tree cannot show until a file exists to break them."""

    def in_repo(self, path: str) -> bool:
        return any(re.search(pattern, path) for pattern in REPO)

    def test_it_does_not_claim_what_a_ware_is_built_from(self):
        sources = (*COMMON, *devcontainer_base.SOURCES)
        for path in (
            path_of(common_file_pattern_set),
            path_of(devcontainer_base),
            "meta/scripts/path_classification/ware_pattern_sets/a_ware_registered_later.py",
            "MODULE.bazel",
            ".bazelversion",
            "meta/devcontainer-base/BUILD.bazel",
            "meta/devcontainer-base/VERSION",
            "meta/devcontainer-base/scripts/devcontainer-plumbing.sh",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.in_repo(path))
                if "registered_later" not in path:
                    self.assertTrue(any(re.search(pattern, path) for pattern in sources))

    def test_it_claims_the_module_that_defines_it(self):
        self.assertTrue(self.in_repo(path_of(repository_file_pattern_set)))

    def test_it_claims_the_rest_of_its_package(self):
        package = path_of(repository_file_pattern_set).rsplit("/", 1)[0]
        for name in (
            "classify_changed_paths.py",
            "BUILD.bazel",
            "README.md",
            "ware_pattern_sets/BUILD.bazel",
        ):
            with self.subTest(name=name):
                self.assertTrue(self.in_repo(f"{package}/{name}"))
        # The module defining the sets CI gates on is no ware's: an edit to one of those sets
        # changes what a workflow does, not what a ware is built from.
        self.assertTrue(self.in_repo(path_of(path_classification_pattern_sets)))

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
                self.assertTrue(self.in_repo(path))

    def test_it_is_not_everything_else(self):
        for path in ("newdir/file.txt", "NEWFILE", "meta/newdir/file.txt", "MODULE.bazel.bak"):
            with self.subTest(path=path):
                self.assertFalse(self.in_repo(path))

    def test_every_pattern_compiles(self):
        for pattern in REPO:
            re.compile(pattern)


if __name__ == "__main__":
    unittest.main()
