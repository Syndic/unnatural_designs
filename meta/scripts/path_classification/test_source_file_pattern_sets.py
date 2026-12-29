"""Tests for the common file pattern set, and for the sets CI gates on that are built from what
wares are built from. That each ware's own patterns are sound is
`//meta/scripts/releases:test_tree_checks`'s, which reads the registry."""

import re
import unittest

from meta.devcontainer_base import source_file_pattern_set as devcontainer_base
from meta.scripts.path_classification import common_file_pattern_set
from meta.scripts.path_classification.common_file_pattern_set import BAZEL_MANIFESTS, COMMON
from meta.scripts.path_classification.path_classification_pattern_sets import BASE, BAZEL


def path_of(module) -> str:
    return module.__name__.replace(".", "/") + ".py"


def matches(path: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, path) for pattern in patterns)


class TestCommonFilePatternSet(unittest.TestCase):
    def test_it_matches_the_module_that_defines_it(self):
        self.assertTrue(matches(path_of(common_file_pattern_set), COMMON))
        self.assertTrue(matches(path_of(common_file_pattern_set), common_file_pattern_set.MODULE))

    def test_it_holds_the_bazel_manifests(self):
        for path in ("MODULE.bazel", ".bazelversion"):
            with self.subTest(path=path):
                self.assertTrue(matches(path, COMMON))
        self.assertFalse(matches("MODULE.bazel.lock", COMMON))

    def test_every_pattern_compiles(self):
        for pattern in COMMON:
            re.compile(pattern)


class TestSetsBuiltFromThem(unittest.TestCase):
    def test_the_lock_refresh_set_is_built_from_the_common_set(self):
        # Composed, not copied: a manifest added to one is in the other.
        self.assertLessEqual({*BAZEL_MANIFESTS, *common_file_pattern_set.MODULE}, set(BAZEL))

    def test_the_base_images_publish_gate_holds_its_whole_source_set(self):
        self.assertLessEqual({*COMMON, *devcontainer_base.SOURCES}, set(BASE))


if __name__ == "__main__":
    unittest.main()
