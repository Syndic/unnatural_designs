"""Tests for go_derived_files.py.

`:test_regenerate_derived_files_action` runs the script as the action does, under a stub `go`.
"""

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from meta.scripts.derived_files import go_derived_files
from meta.scripts.derived_files.go_derived_files import derived_files, main, module_dirs


class TestModuleDirs(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(module_dirs([]), [])

    def test_sorted(self):
        self.assertEqual(module_dirs([Path("tools/b"), Path("tools/a")]), ["tools/a", "tools/b"])

    def test_single(self):
        self.assertEqual(
            module_dirs([Path("tools/network_infrastructure_maintenance")]),
            ["tools/network_infrastructure_maintenance"],
        )


class TestDerivedFiles(unittest.TestCase):
    def test_empty_still_has_workspace_sum(self):
        # No members yet: `go work sync` can still touch go.work.sum, so it is always listed.
        self.assertEqual(derived_files([]), ["go.work.sum"])

    def test_single_module_gomod_before_gosum(self):
        self.assertEqual(
            derived_files([Path("tools/net")]),
            ["tools/net/go.mod", "tools/net/go.sum", "go.work.sum"],
        )

    def test_multiple_modules_sorted(self):
        self.assertEqual(
            derived_files([Path("tools/b"), Path("tools/a")]),
            [
                "tools/a/go.mod",
                "tools/a/go.sum",
                "tools/b/go.mod",
                "tools/b/go.sum",
                "go.work.sum",
            ],
        )

    def test_workspace_sum_is_last(self):
        # The commit list must end with the workspace-level sum regardless of member count.
        self.assertEqual(derived_files([Path("m")])[-1], "go.work.sum")


class TestMain(unittest.TestCase):
    def run_main(self, **run):
        """What `main` ran, as (command, directory under the root)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "go.work").write_text("use ./b\nuse ./a\n", encoding="utf-8")
            with (
                mock.patch.object(go_derived_files, "workspace_root", return_value=root),
                mock.patch.object(subprocess, "run", **run) as ran,
                redirect_stdout(io.StringIO()),
            ):
                try:
                    self.assertEqual(main(), 0)
                finally:
                    self.ran = [
                        (" ".join(call.args[0]), str(call.kwargs["cwd"].relative_to(root)))
                        for call in ran.call_args_list
                    ]
                    self.checked = [call.kwargs["check"] for call in ran.call_args_list]

    def test_every_module_is_tidied_before_the_workspace_syncs(self):
        self.run_main()
        self.assertEqual(
            self.ran, [("go mod tidy", "a"), ("go mod tidy", "b"), ("go work sync", ".")]
        )
        self.assertEqual(self.checked, [True] * 3)

    def test_a_tidy_that_fails_stops_it(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_main(side_effect=subprocess.CalledProcessError(1, "go"))
        self.assertEqual(self.ran, [("go mod tidy", "a")])


if __name__ == "__main__":
    unittest.main()
