"""Tests for step_outputs.py. What it writes is read back by `step_shell.read_outputs`."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from meta.scripts.common.step_outputs import emit, list_output
from meta.scripts.common.step_shell import read_outputs


class TestEmit(unittest.TestCase):
    def test_outputs_accumulate_in_the_steps_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            with mock.patch.dict("os.environ", {"GITHUB_OUTPUT": str(output)}):
                emit("a=1\n")
                emit(list_output("paths", ["x", "EOF", "y z"]))
                emit(list_output("none", []))
            self.assertEqual(read_outputs(output), {"a": "1", "paths": "x\nEOF\ny z", "none": ""})

    def test_without_a_step_it_says_what_it_would_have_written(self):
        said = io.StringIO()
        with mock.patch.dict("os.environ", clear=True), contextlib.redirect_stderr(said):
            emit("a=1\n")
        self.assertIn("a=1", said.getvalue())


if __name__ == "__main__":
    unittest.main()
