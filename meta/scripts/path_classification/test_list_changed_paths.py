"""Tests for list_changed_paths.py. The diff is `classify_changed_paths`'s, and tested with it."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from meta.scripts.common.step_shell import read_outputs
from meta.scripts.path_classification import list_changed_paths


class TestMain(unittest.TestCase):
    def test_the_branchs_changes_reach_the_step_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            with (
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                mock.patch.object(
                    list_changed_paths, "git_changed_files", return_value=["go.work", "a/go.mod"]
                ) as diff,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(list_changed_paths.main(["--base", "origin/main"]), 0)
            diff.assert_called_once_with("origin/main")
            self.assertEqual(read_outputs(output), {"paths": "go.work\na/go.mod"})


if __name__ == "__main__":
    unittest.main()
