"""Tests for what wares are built from: the common file pattern set, and each ware's own
patterns."""

import importlib
import pkgutil
import re
import unittest

from meta.scripts.path_classification import common_file_pattern_set, ware_pattern_sets
from meta.scripts.path_classification.common_file_pattern_set import BAZEL_MANIFESTS, COMMON
from meta.scripts.path_classification.path_classification_pattern_sets import BASE, BAZEL
from meta.scripts.path_classification.ware_pattern_sets import devcontainer_base


def path_of(module) -> str:
    return module.__name__.replace(".", "/") + ".py"


def matches(path: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, path) for pattern in patterns)


def ware_modules() -> list:
    """Every module under `ware_pattern_sets/`, found by listing it, so a ware added later is held
    to the same shape with no edit here."""
    return [
        importlib.import_module(f"{ware_pattern_sets.__name__}.{info.name}")
        for info in pkgutil.iter_modules(ware_pattern_sets.__path__)
    ]


class TestCommonFilePatternSet(unittest.TestCase):
    def test_it_matches_the_module_that_defines_it(self):
        self.assertTrue(matches(path_of(common_file_pattern_set), COMMON))
        self.assertTrue(matches(path_of(common_file_pattern_set), common_file_pattern_set.MODULE))

    def test_it_holds_the_bazel_manifests(self):
        for path in ("MODULE.bazel", ".bazelversion"):
            with self.subTest(path=path):
                self.assertTrue(matches(path, COMMON))
        self.assertFalse(matches("MODULE.bazel.lock", COMMON))

    def test_the_lock_refresh_set_is_built_from_it(self):
        # Composed, not copied: a manifest added to one is in the other.
        self.assertLessEqual({*BAZEL_MANIFESTS, *common_file_pattern_set.MODULE}, set(BAZEL))


class TestWarePatternSets(unittest.TestCase):
    def test_there_is_one(self):
        self.assertIn(devcontainer_base, ware_modules())

    def test_each_matches_the_module_that_defines_it_and_no_other_wares(self):
        modules = ware_modules()
        for module in modules:
            with self.subTest(module=module.__name__):
                self.assertTrue(matches(path_of(module), module.SOURCES))
                self.assertTrue(matches(path_of(module), module.MODULE))
                for other in modules:
                    if other is not module:
                        self.assertFalse(matches(path_of(other), module.SOURCES))

    def test_none_matches_the_common_sets_module(self):
        # Every ware has it through the common set. One naming it too would hide a ware that
        # stopped getting the common set.
        for module in ware_modules():
            with self.subTest(module=module.__name__):
                self.assertFalse(matches(path_of(common_file_pattern_set), module.SOURCES))

    def test_every_pattern_compiles(self):
        for module in ware_modules():
            for pattern in (*module.SOURCES, *COMMON):
                re.compile(pattern)

    def test_the_base_images_publish_gate_holds_its_whole_source_set(self):
        self.assertLessEqual({*COMMON, *devcontainer_base.SOURCES}, set(BASE))


if __name__ == "__main__":
    unittest.main()
