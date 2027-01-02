"""Tests for smoke_test_base_image.py, against a stub `docker` standing in for the image."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from meta.scripts.common.step_shell import install_stub
from meta.scripts.devcontainer_smoke import smoke_test_base_image as subject

_IMAGE = "some-image:ci"
_LIBRARY = "/usr/local/share/devcontainer-plumbing/host-state-bridge.sh"
_USAGE = "echo 'usage: devcontainer-plumbing <verb>' >&2; exit 2"

# What a healthy image does with each command, by the command's words.
_HEALTHY = {
    "which devcontainer-plumbing": "echo /usr/local/bin/devcontainer-plumbing",
    f"test -r {_LIBRARY}": ":",
    "devcontainer-plumbing bogus-verb": _USAGE,
    "devcontainer-plumbing": _USAGE,
}


class SmokeTestBaseImageTest(unittest.TestCase):
    def run_main(self, changed: dict[str, str] | None = None) -> tuple[int, str]:
        """`main` against an image that answers as a healthy one does, except for `changed`."""
        cases = "".join(
            f'  "run --rm {_IMAGE} {command}") {body} ;;\n'
            for command, body in {**_HEALTHY, **(changed or {})}.items()
        )
        stub = f'#!/bin/sh\ncase "$*" in\n{cases}  *) echo "unexpected: $*"; exit 125 ;;\nesac\n'
        with tempfile.TemporaryDirectory() as tmp:
            install_stub(Path(tmp), "docker", stub)
            with (
                mock.patch.dict(os.environ, {"PATH": tmp}),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                return subject.main([_IMAGE]), out.getvalue()

    def test_a_healthy_image_passes(self):
        self.assertEqual(self.run_main(), (0, "base image smoke test OK\n"))

    def test_each_breakage_is_the_one_problem_reported(self):
        for command, body, expected in (
            ("which devcontainer-plumbing", "exit 1", "not an executable on PATH (exit 1)"),
            (f"test -r {_LIBRARY}", "exit 1", f"{_LIBRARY} is not readable"),
            # A silent no-op, another failure, and a usage status without the usage line.
            ("devcontainer-plumbing bogus-verb", "exit 0", "bogus-verb` exited 0"),
            ("devcontainer-plumbing bogus-verb", "echo usage: x; exit 1", "bogus-verb` exited 1"),
            ("devcontainer-plumbing bogus-verb", "echo boom; exit 2", "a usage line: boom"),
            ("devcontainer-plumbing", "exit 0", "`devcontainer-plumbing` exited 0"),
            # What `docker run` itself exits with when it cannot start the image.
            ("devcontainer-plumbing", "exit 125", "`devcontainer-plumbing` exited 125"),
        ):
            with self.subTest(command=command, body=body):
                code, log = self.run_main({command: body})
                self.assertEqual(code, 1)
                self.assertEqual(log.count("::error::"), 1, log)
                self.assertNotIn("OK", log)
                self.assertIn(expected, log)


if __name__ == "__main__":
    unittest.main()
