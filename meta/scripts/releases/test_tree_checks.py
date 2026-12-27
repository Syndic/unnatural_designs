"""Tests for the three checks that read only the tree: the ware registry, snapshot versions and
file classification. Each fails on a fixture that breaks it; the real tree is CI's to run them on,
except where a test below says it reads the real registry or sets."""

import tempfile
import unittest
from pathlib import Path

from meta.scripts.path_classification.common_file_pattern_set import COMMON
from meta.scripts.path_classification.path_classification_pattern_sets import BASE, SETS
from meta.scripts.releases import (
    check_file_classification,
    check_snapshot_versions,
    check_ware_registry,
)
from meta.scripts.releases.sources import matches
from meta.scripts.releases.ware_registry import WARES, Ware

_IMAGE = Ware("images/base", "images/base/VERSION", "image", "//images/base:push")
_TOOL = Ware("tools/thing", "tools/thing/pyproject.toml", "tool", "//tools/thing:push")
_SETS = {"image": (r"^images/base/", r"^MODULE\.bazel$"), "tool": (r"^tools/thing/",)}
_COMMON = (r"^docs/", r"^README\.md$", r"^tools/")


class _Tree(unittest.TestCase):
    """A fixture tree holding both fixture wares, each at a snapshot version."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("images/base/VERSION", "0.0.0+snapshot\n")
        self.write("tools/thing/pyproject.toml", '[project]\nversion = "1.4.2+snapshot"\n')

    def write(self, path: str, content: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


class TestWareRegistryCheck(_Tree):
    def findings(self, *wares: Ware) -> list[str]:
        return check_ware_registry.findings(self.root, wares or (_IMAGE, _TOOL), _SETS)

    def test_a_sound_registry_passes(self):
        self.assertEqual(self.findings(), [])

    def test_both_version_shapes_pass(self):
        self.write("images/base/VERSION", "1.0.0\n")
        self.write("tools/thing/pyproject.toml", '[project]\nversion = "2.3.4"\n')
        self.assertEqual(self.findings(), [])

    def test_a_missing_version_file_fails(self):
        (self.root / "images/base/VERSION").unlink()
        (finding,) = self.findings()
        self.assertTrue(finding.startswith("images/base/VERSION:1: "))

    def test_a_version_file_that_is_not_a_version_fails(self):
        for content in ("", "1.0\n", "1.0.0-rc1\n", "1.0.0+snap\n", "latest\n"):
            self.write("images/base/VERSION", content)
            with self.subTest(content=content):
                self.assertEqual(len(self.findings()), 1)

    def test_a_pattern_set_that_does_not_exist_fails(self):
        orphan = _IMAGE._replace(source_set="imaeg")
        (finding,) = self.findings(orphan)
        self.assertIn("`imaeg`, which does not exist", finding)

    def test_a_name_that_is_no_directory_fails(self):
        moved = _IMAGE._replace(name="images/bass")
        (finding,) = self.findings(moved)
        self.assertIn("a directory that does not exist", finding)

    def test_a_ware_registered_twice_fails(self):
        (finding,) = self.findings(_IMAGE, _IMAGE)
        self.assertIn("more than once", finding)


class TestSnapshotVersionCheck(_Tree):
    def findings(self) -> list[str]:
        return check_snapshot_versions.findings(self.root, (_IMAGE, _TOOL))

    def test_snapshot_versions_pass(self):
        self.assertEqual(self.findings(), [])

    def test_an_exact_version_fails(self):
        self.write("images/base/VERSION", "1.0.0\n")
        (finding,) = self.findings()
        self.assertTrue(finding.startswith("images/base/VERSION:1: "))
        self.assertIn("`1.0.0+snapshot`", finding)

    def test_an_exact_version_in_a_pyproject_fails(self):
        self.write("tools/thing/pyproject.toml", '[project]\nversion = "1.4.2"\n')
        (finding,) = self.findings()
        self.assertTrue(finding.startswith("tools/thing/pyproject.toml:1: "))

    def test_a_version_it_cannot_read_is_not_a_snapshot(self):
        (self.root / "images/base/VERSION").unlink()
        self.write("tools/thing/pyproject.toml", "[project]\n")
        self.assertEqual(len(self.findings()), 2)


class TestFileClassificationCheck(unittest.TestCase):
    def findings(self, *files: str) -> list[str]:
        return check_file_classification.findings(files, (_IMAGE, _TOOL), _SETS, _COMMON)

    def test_a_file_in_one_wares_set_or_in_common_passes(self):
        self.assertEqual(
            self.findings(
                "images/base/a.sh", "MODULE.bazel", "docs/x.md", "README.md", "tools/o/x"
            ),
            [],
        )

    def test_a_file_no_set_matches_fails(self):
        (finding,) = self.findings("images/base/a.sh", "newdir/file.txt")
        self.assertTrue(finding.startswith("newdir/file.txt:1: matches no ware's"))

    def test_a_file_in_common_and_a_wares_set_fails(self):
        (finding,) = self.findings("tools/thing/main.py")
        self.assertIn("the common file pattern set and the source file pattern set", finding)
        self.assertIn("`tools/thing`", finding)

    def test_a_file_in_two_wares_sets_passes(self):
        sets = {**_SETS, "tool": (*_SETS["tool"], r"^MODULE\.bazel$")}
        self.assertEqual(
            check_file_classification.findings(["MODULE.bazel"], (_IMAGE, _TOOL), sets, ()), []
        )

    def test_a_ware_naming_no_pattern_set_is_an_error_not_an_empty_set(self):
        orphan = _IMAGE._replace(source_set="missing")
        with self.assertRaises(SystemExit):
            check_file_classification.findings(["images/base/a.sh"], (orphan,), _SETS, _COMMON)


class TestTheRealRegistry(unittest.TestCase):
    """What the fixtures cannot say: that the base image is registered as the issue has it."""

    def test_the_base_image_is_the_first_ware(self):
        ware = WARES[0]
        self.assertEqual(ware.name, "meta/devcontainer-base")
        self.assertEqual(ware.version_file, "meta/devcontainer-base/VERSION")
        self.assertIs(SETS[ware.source_set], BASE)
        self.assertEqual(ware.publishing_target, "//meta/devcontainer-base:push")

    def test_every_version_file_is_in_its_own_wares_set(self):
        # Otherwise the file classification check would want it in COMMON, where a release's
        # version commit would read as touching no ware.
        for ware in WARES:
            with self.subTest(ware=ware.name):
                self.assertTrue(matches(ware.version_file, SETS[ware.source_set]))
                self.assertFalse(matches(ware.version_file, COMMON))


if __name__ == "__main__":
    unittest.main()
