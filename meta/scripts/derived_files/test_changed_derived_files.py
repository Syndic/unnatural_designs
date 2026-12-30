"""Tests for changed_derived_files.py, against a real repository.

`:test_regenerate_derived_files_action` holds which files it asks about.
"""

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from meta.scripts.common.step_shell import read_outputs
from meta.scripts.derived_files import changed_derived_files


class TestMain(unittest.TestCase):
    def files(self, *moved: str) -> str:
        """The `files` output once `moved` differ from the index."""
        with tempfile.TemporaryDirectory() as tmp:
            root, output = Path(tmp) / "tree", Path(tmp) / "output"
            (root / "a").mkdir(parents=True)
            for name in ("a/go.mod", "uv.lock", "README.md"):
                (root / name).write_text("before\n", encoding="utf-8")
            (root / "go.work").write_text("use ./a\n", encoding="utf-8")
            for command in (["init", "-q"], ["add", "."]):
                subprocess.run(["git", *command], cwd=root, check=True)
            for name in moved:
                (root / name).write_text("after\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                mock.patch.object(changed_derived_files, "workspace_root", return_value=root),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(changed_derived_files.main(), 0)
            return read_outputs(output)["files"]

    def test_only_the_derived_files_that_moved_are_listed(self):
        self.assertEqual(self.files("uv.lock", "a/go.mod", "README.md"), "a/go.mod\nuv.lock")

    def test_nothing_moved(self):
        self.assertEqual(self.files(), "")


if __name__ == "__main__":
    unittest.main()
