"""Tests for the three checks that read only the tree: the ware registry, version files and
file classification. Each fails on a fixture that breaks it; the real tree is CI's to run them on,
except where a test below says it reads the real registry or sets."""

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meta.devcontainer_base import source_file_pattern_set as devcontainer_base
from meta.scripts.common import workspace
from meta.scripts.path_classification import common_file_pattern_set
from meta.scripts.path_classification.common_file_pattern_set import COMMON
from meta.scripts.path_classification.repository_file_pattern_set import REPO
from meta.scripts.releases import (
    check_file_classification,
    check_version_files,
    check_ware_registry,
    sources,
    versions,
    ware_registry,
)
from meta.scripts.releases.branch_kinds import EBF, OTHER, RELEASE
from meta.scripts.releases.sources import SOURCE_SETS, matches
from meta.scripts.releases.ware_registry import WARES, Ware

_IMAGE = Ware("images/base", "images/base/VERSION", "image", "//images/base:push")
_TOOL = Ware("tools/thing", "tools/thing/pyproject.toml", "tool", "//tools/thing:push")
_SETS = {"image": (r"^images/base/", r"^MODULE\.bazel$"), "tool": (r"^tools/thing/",)}
_REPO = (r"^docs/", r"^README\.md$", r"^tools/")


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

    def test_a_name_segment_an_import_cannot_name_fails(self):
        for name, segment in (
            ("tools/foo-bar", "foo-bar"),
            ("tools/class", "class"),
            ("tools/1abc", "1abc"),
            ("tools//thing", ""),
            ("foo-bar/thing", "foo-bar"),
            ("tools/class/thing", "class"),
        ):
            with self.subTest(name=name):
                (finding,) = check_ware_registry.name_findings([_IMAGE, _TOOL._replace(name=name)])
                self.assertTrue(finding.startswith(f"{ware_registry.REGISTRY}:1: ware `{name}` "))
                self.assertIn(f"segment {segment!r}", finding)
                self.assertIn("has to be a Python identifier", finding)

    def test_every_bad_segment_of_a_name_is_reported(self):
        found = check_ware_registry.name_findings([_TOOL._replace(name="foo-bar/ok/class")])
        self.assertEqual(len(found), 2)

    def test_importable_names_pass(self):
        # `match` is a keyword only where a statement can start, so an import takes it.
        soft = _TOOL._replace(name="tools/match")
        self.assertEqual(check_ware_registry.name_findings([_IMAGE, _TOOL, soft]), [])


class TestWareRegistryCheckOnAnUnimportableWare(_Tree):
    """The check run as CI runs it, over a copy of its modules with one more ware fully registered.
    In this process the pattern sets are already loaded, so nothing here could show the import
    failing."""

    def setUp(self):
        super().setUp()
        for module in (check_ware_registry, sources, versions, ware_registry, workspace):
            target = self.root / (module.__name__.replace(".", "/") + ".py")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(module.__file__, target)

    def register(self, name: str) -> None:
        self.write(f"{name}/VERSION", "0.0.0+snapshot\n")
        self.write(f"{name}/source_file_pattern_set.py", f'SOURCES = (r"^{name}/",)\n')
        ware = Ware(name, f"{name}/VERSION", "added", f"//{name}:push")
        self.append(ware_registry, f"WARES = (*WARES, Ware{tuple(ware)!r})\n")
        package = name.replace("/", ".")
        self.append(sources, f"from {package} import source_file_pattern_set as added\n")

    def append(self, module, text: str) -> None:
        with (self.root / (module.__name__.replace(".", "/") + ".py")).open("a") as copy:
            copy.write(text)

    def run_module(self, module) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", module.__name__],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(self.root)},
            capture_output=True,
            text=True,
        )

    def assert_reported(self, name: str, segment: str) -> None:
        self.register(name)
        self.assertIn("SyntaxError", self.run_module(sources).stderr)
        checked = self.run_module(check_ware_registry)
        self.assertEqual(checked.returncode, 1)
        self.assertEqual(checked.stderr, "")
        (finding,) = checked.stdout.splitlines()
        self.assertIn(f"ware `{name}` has the segment {segment!r}", finding)

    def test_a_hyphenated_name_is_reported(self):
        self.assert_reported("tools/foo-bar", "foo-bar")

    def test_a_keyword_name_is_reported(self):
        self.assert_reported("tools/class", "class")


class TestVersionFileCheck(_Tree):
    def findings(self, kind: str = OTHER) -> list[str]:
        return check_version_files.findings(self.root, (_IMAGE, _TOOL), kind)

    def test_a_kind_with_no_rule_fails_whatever_the_versions_read(self):
        for kind in (RELEASE, EBF):
            for version in ("1.0.0+snapshot\n", "1.0.0\n"):
                with self.subTest(kind=kind, version=version):
                    self.write("images/base/VERSION", version)
                    (finding,) = self.findings(kind)
                    self.assertIn(f"kind `{kind}`", finding)

    def test_every_kind_but_other_is_without_a_rule(self):
        self.assertEqual(set(check_version_files.RULES), {OTHER})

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
        return check_file_classification.findings(files, (_IMAGE, _TOOL), _SETS, _REPO)

    def test_a_file_in_one_wares_set_or_the_repositorys_passes(self):
        self.assertEqual(
            self.findings(
                "images/base/a.sh", "MODULE.bazel", "docs/x.md", "README.md", "tools/o/x"
            ),
            [],
        )

    def test_a_file_no_set_matches_fails(self):
        (finding,) = self.findings("images/base/a.sh", "newdir/file.txt")
        self.assertTrue(finding.startswith("newdir/file.txt:1: matches no ware's"))

    def test_a_file_in_the_repositorys_set_and_a_wares_fails(self):
        (finding,) = self.findings("tools/thing/main.py")
        self.assertIn("the repository file pattern set and the source file pattern set", finding)
        self.assertIn("`tools/thing`", finding)

    def test_a_file_in_two_wares_sets_passes(self):
        sets = {**_SETS, "tool": (*_SETS["tool"], r"^MODULE\.bazel$")}
        self.assertEqual(
            check_file_classification.findings(["MODULE.bazel"], (_IMAGE, _TOOL), sets, ()), []
        )

    def test_a_ware_naming_no_pattern_set_is_an_error_not_an_empty_set(self):
        orphan = _IMAGE._replace(source_set="missing")
        with self.assertRaises(SystemExit):
            check_file_classification.findings(["images/base/a.sh"], (orphan,), _SETS, _REPO)


class TestExitStatus(_Tree):
    """Each `main` reports its findings as a failing status, over the registry it is handed."""

    def status(self, module, *wares: Ware) -> int:
        with (
            patch.object(module, "workspace_root", return_value=self.root),
            patch.object(module, "WARES", wares or (_IMAGE, _TOOL)),
            patch.object(module, "SOURCE_SETS", _SETS, create=True),
            # The registry check imports the sets from here as it runs.
            patch.object(sources, "SOURCE_SETS", _SETS),
        ):
            return module.main()

    def test_the_registry_check_passes_a_sound_registry_and_fails_a_broken_one(self):
        self.assertEqual(self.status(check_ware_registry), 0)
        self.assertEqual(self.status(check_ware_registry, _IMAGE._replace(source_set="x")), 1)
        self.assertEqual(self.status(check_ware_registry, _IMAGE._replace(name="images/a-b")), 1)

    def version_status(self, base_ref: str, ref: str) -> int:
        env = {"GITHUB_BASE_REF": base_ref, "GITHUB_REF": ref}
        with patch.dict(os.environ, env, clear=True):
            return self.status(check_version_files)

    def test_the_version_check_holds_main_and_a_pull_request_into_it_to_snapshots(self):
        runs = (("", "refs/heads/main"), ("main", "refs/pull/7/merge"), ("", ""))
        for base_ref, ref in runs:
            with self.subTest(base_ref=base_ref, ref=ref):
                self.assertEqual(self.version_status(base_ref, ref), 0)
        self.write("images/base/VERSION", "1.0.0\n")
        for base_ref, ref in runs:
            with self.subTest(base_ref=base_ref, ref=ref, version="exact"):
                self.assertEqual(self.version_status(base_ref, ref), 1)

    def test_the_version_check_fails_on_a_release_branch_and_a_pull_request_into_an_ebf_one(self):
        for base_ref, ref in (
            ("", "refs/heads/release/20261205T1830Z"),
            ("ebf/images/base/v1.2.4", "refs/pull/7/merge"),
        ):
            with self.subTest(base_ref=base_ref, ref=ref):
                self.assertEqual(self.version_status(base_ref, ref), 1)

    def classification_status(self, *files: str) -> int:
        with (
            patch.object(check_file_classification, "tracked_files", return_value=list(files)),
            patch.object(check_file_classification, "REPO", _REPO),
        ):
            return self.status(check_file_classification)

    def test_the_classification_check_passes_a_classified_tree_and_fails_a_stray_file(self):
        self.assertEqual(self.classification_status("images/base/a.sh", "README.md"), 0)
        self.assertEqual(self.classification_status("images/base/a.sh", "newdir/x"), 1)

    def test_tracked_files_are_read_from_git_whole(self):
        # NUL-separated, so a path git would otherwise quote arrives as it is on disk.
        listed = subprocess.CompletedProcess([], 0, stdout="a.txt\0dir/b c.txt\0", stderr="")
        with (
            patch.object(check_file_classification, "workspace_root", return_value=self.root),
            patch.object(check_file_classification.subprocess, "run", return_value=listed) as run,
        ):
            self.assertEqual(check_file_classification.tracked_files(), ["a.txt", "dir/b c.txt"])
        self.assertEqual(run.call_args.args[0], ["git", "ls-files", "-z"])


class TestTheRealRegistry(unittest.TestCase):
    """What the fixtures cannot say: that the base image is registered as the issue has it."""

    def test_the_base_image_is_the_first_ware(self):
        ware = WARES[0]
        self.assertEqual(ware.name, "meta/devcontainer_base")
        self.assertEqual(ware.version_file, "meta/devcontainer_base/VERSION")
        self.assertEqual(SOURCE_SETS[ware.source_set], (*COMMON, *devcontainer_base.SOURCES))
        self.assertEqual(ware.publishing_target, "//meta/devcontainer_base:push")

    def test_every_version_file_is_in_its_own_wares_set(self):
        # Otherwise the file classification check would want it in REPO, where a release's
        # version commit would read as touching no ware.
        for ware in WARES:
            with self.subTest(ware=ware.name):
                self.assertTrue(matches(ware.version_file, SOURCE_SETS[ware.source_set]))
                self.assertFalse(matches(ware.version_file, REPO))

    def own_patterns_module(self, ware: Ware):
        return importlib.import_module(f"{ware.name.replace('/', '.')}.source_file_pattern_set")

    def test_every_wares_own_patterns_are_a_module_in_its_directory(self):
        for ware in WARES:
            with self.subTest(ware=ware.name):
                module = self.own_patterns_module(ware)
                self.assertEqual(SOURCE_SETS[ware.source_set], (*COMMON, *module.SOURCES))
                # In the directory, so an edit to the patterns counts toward the ware.
                self.assertTrue(matches(module.__name__.replace(".", "/") + ".py", module.SOURCES))

    def test_no_wares_own_patterns_match_another_wares_module_or_the_common_sets(self):
        # Every ware has the common set's module through the common set. One naming it too would
        # hide a ware that stopped getting the common set.
        common = common_file_pattern_set.__name__.replace(".", "/") + ".py"
        modules = {ware.name: self.own_patterns_module(ware) for ware in WARES}
        for name, module in modules.items():
            with self.subTest(ware=name):
                self.assertFalse(matches(common, module.SOURCES))
                for other, theirs in modules.items():
                    if other != name:
                        path = theirs.__name__.replace(".", "/") + ".py"
                        self.assertFalse(matches(path, module.SOURCES))

    def test_every_set_is_some_registered_wares(self):
        # Own patterns joined in `sources.py` that no ware names count toward nothing, and no
        # check reads them, so nothing else would say so.
        self.assertEqual(set(SOURCE_SETS), {ware.source_set for ware in WARES})

    def test_every_wares_set_holds_the_common_set(self):
        for name, patterns in SOURCE_SETS.items():
            with self.subTest(source_set=name):
                self.assertLessEqual(set(COMMON), set(patterns))


if __name__ == "__main__":
    unittest.main()
