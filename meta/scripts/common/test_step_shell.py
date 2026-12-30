"""Tests for step_shell.py."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from meta.scripts.common.step_shell import install_stub, read_outputs, step_env


class TestStepShell(unittest.TestCase):
    def test_a_step_finds_the_stub_its_output_file_and_the_extra_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            # A command every PATH already has, so this fails unless the stub comes first.
            install_stub(Path(tmp), "ls", '#!/bin/bash\necho "stub=$EXTRA"\n')
            subprocess.run(
                ["bash", "-c", 'ls >> "$GITHUB_OUTPUT"'],
                check=True,
                env=step_env(Path(tmp), output, EXTRA="x"),
            )
            self.assertEqual(read_outputs(output), {"stub": "x"})

    def test_a_value_that_looks_like_an_output_is_not_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            output.write_text("a<<END\nb=1\n\nEND\nc=x=y\nd=\n", encoding="utf-8")
            self.assertEqual(read_outputs(output), {"a": "b=1\n", "c": "x=y", "d": ""})


if __name__ == "__main__":
    unittest.main()
