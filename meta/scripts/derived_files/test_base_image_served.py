"""Tests for base_image_served.py: what counts as "GHCR serves the pin", and what each command does
with each answer.

Served, not served and an error are three outcomes, and no command may report the third as either of
the others: an error always fails, and never writes a `pin`.
"""

import os
import tempfile
import unittest
from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from unittest import mock

from meta.scripts.common.step_shell import install_stub, read_outputs
from meta.scripts.derived_files import base_image_served as subject
from meta.scripts.derived_files.sync_base_image_pin import BASE_REPOSITORY

_PIN = "sha256:" + "a" * 64
_OTHER = "sha256:" + "b" * 64
_DOCKERFILE = f"ARG BASE_IMAGE=pinned-base\nFROM {BASE_REPOSITORY}:latest@{_PIN} AS pinned-base\n"

_BY_DIGEST = f"{BASE_REPOSITORY}@{_PIN}"

_SERVED = subject.Inspection(0, _PIN, "")
# Every way of not being served, and what the log says about each.
_NOT_SERVED = {
    "another digest": (subject.Inspection(0, _OTHER, ""), [_OTHER, _PIN]),
    "no digest": (subject.Inspection(0, "", ""), ["'nothing'"]),
    "absent": (subject.Inspection(1, "", "ERROR: not found\n"), ["exited 1", "ERROR: not found"]),
    # A killed process leaves no stderr, so the line itself has to name the cause.
    "timed out": (subject.Inspection(None, "", ""), ["timed out"]),
}


class Ran:
    """One run of `main`, answered by `answers` in turn and then by the last of them."""

    def __init__(
        self, *argv: str, answers: list[subject.Inspection], dockerfile: str = _DOCKERFILE
    ):
        self.asked: list[str] = []
        self.slept: list[float] = []
        remaining: Iterator[subject.Inspection] = iter(answers)
        last = answers[-1]

        def inspector(ref: str) -> subject.Inspection:
            self.asked.append(ref)
            return next(remaining, last)

        with tempfile.TemporaryDirectory() as tmp:
            pin_file, output = Path(tmp) / "Dockerfile", Path(tmp) / "output"
            pin_file.write_text(dockerfile, encoding="utf-8")
            output.touch()
            with (
                mock.patch("sys.stdout", StringIO()) as out,
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
            ):
                self.code = subject.main(
                    [*argv], dockerfile=pin_file, inspector=inspector, sleep=self.slept.append
                )
            self.outputs = read_outputs(output)
        self.log = out.getvalue()
        self.errors = [line for line in self.log.splitlines() if line.startswith("::error")]


class _CommandCase(unittest.TestCase):
    def assert_failed_as_an_error(self, ran: Ran):
        self.assertEqual(ran.code, 1)
        self.assertEqual(len(ran.errors), 1, ran.log)
        self.assertIn("base_image_served.py failed", ran.errors[0])
        self.assertEqual(ran.outputs, {})
        self.assertEqual(ran.asked, [])


class EveryCommandTest(_CommandCase):
    def test_an_unreadable_pin_fails_every_command_without_asking(self):
        for argv in (
            ("probe", "--base-edited", "false"),
            ("check", "--probed", "published"),
            ("verify", "--tag", "latest"),
        ):
            with self.subTest(argv=argv):
                ran = Ran(*argv, answers=[_SERVED], dockerfile="FROM debian\n")
                self.assert_failed_as_an_error(ran)
                self.assertEqual(ran.slept, [])

    def test_a_registry_that_cannot_be_asked_is_an_error(self):
        """A runner without `docker` says nothing about the pin."""
        for argv in (
            ("probe", "--base-edited", "false"),
            ("check", "--probed", "published"),
            ("verify", "--tag", "latest"),
        ):
            with (
                self.subTest(argv=argv),
                tempfile.TemporaryDirectory() as tmp,
                mock.patch("sys.stdout", StringIO()) as out,
                mock.patch.dict(os.environ, {"GITHUB_OUTPUT": f"{tmp}/output"}),
            ):
                dockerfile = Path(tmp) / "Dockerfile"
                dockerfile.write_text(_DOCKERFILE, encoding="utf-8")
                absent = mock.Mock(side_effect=FileNotFoundError("docker"))
                self.assertEqual(subject.main([*argv], dockerfile=dockerfile, inspector=absent), 1)
                self.assertIn("::error::base_image_served.py failed", out.getvalue())
                self.assertFalse((Path(tmp) / "output").exists())


class ProbeTest(_CommandCase):
    def test_a_served_pin_is_published(self):
        ran = Ran("probe", "--base-edited", "false", answers=[_SERVED])
        self.assertEqual((ran.code, ran.outputs), (0, {"pin": "published"}))
        self.assertEqual(ran.asked, [_BY_DIGEST])
        self.assertIn("is served", ran.log)

    def test_every_way_of_not_being_served_is_unpublished_and_logged(self):
        for name, (answer, logged) in _NOT_SERVED.items():
            with self.subTest(name):
                ran = Ran("probe", "--base-edited", "false", answers=[answer])
                self.assertEqual((ran.code, ran.outputs), (0, {"pin": "unpublished"}))
                self.assertEqual(ran.errors, [])
                for text in logged:
                    self.assertIn(text, ran.log)

    def test_a_change_moving_the_pin_is_not_asked_about(self):
        ran = Ran("probe", "--base-edited", "true", answers=[_SERVED])
        self.assertEqual((ran.code, ran.outputs), (0, {"pin": "edited"}))
        self.assertEqual(ran.asked, [])

    def test_any_other_classification_is_an_error(self):
        for value in ("", "True", "1"):
            with self.subTest(base_edited=value):
                self.assert_failed_as_an_error(
                    Ran("probe", "--base-edited", value, answers=[_SERVED])
                )


class CheckTest(_CommandCase):
    def test_a_served_pin_passes_whatever_the_probe_said(self):
        for probed in ("published", "unpublished"):
            with self.subTest(probed=probed):
                ran = Ran("check", "--probed", probed, answers=[_SERVED])
                self.assertEqual((ran.code, ran.errors), (0, []))
                self.assertEqual(ran.asked, [_BY_DIGEST])

    def test_every_way_of_not_being_served_fails_saying_what_to_do(self):
        for name, (answer, _) in _NOT_SERVED.items():
            with self.subTest(name):
                ran = Ran("check", "--probed", "published", answers=[answer])
                self.assertEqual(ran.code, 1)
                self.assertEqual(len(ran.errors), 1, ran.log)
                self.assertIn("title=Base image pin not published", ran.errors[0])
                self.assertIn("re-run this check", ran.errors[0])

    def test_a_change_moving_the_pin_passes_without_asking(self):
        ran = Ran("check", "--probed", "edited", answers=[_NOT_SERVED["absent"][0]])
        self.assertEqual((ran.code, ran.asked), (0, []))

    def test_any_other_state_is_an_error(self):
        for value in ("", "Published", "unknown"):
            with self.subTest(probed=value):
                self.assert_failed_as_an_error(Ran("check", "--probed", value, answers=[_SERVED]))


class VerifyTest(_CommandCase):
    _ARGV = ("verify", "--tag", "latest", "--tag", "sha-abc")
    _REFS = (_BY_DIGEST, f"{BASE_REPOSITORY}:latest", f"{BASE_REPOSITORY}:sha-abc")

    def test_the_digest_and_every_tag_are_asked_about_once_when_served(self):
        ran = Ran(*self._ARGV, answers=[_SERVED])
        self.assertEqual((ran.code, ran.errors, ran.slept), (0, [], []))
        self.assertEqual(ran.asked, [*self._REFS])

    def test_a_late_answer_is_retried_after_a_growing_wait(self):
        late = _NOT_SERVED["another digest"][0]
        ran = Ran(*self._ARGV, answers=[_SERVED, late, late, _SERVED])
        self.assertEqual((ran.code, ran.errors), (0, []))
        self.assertEqual(ran.asked, [self._REFS[0], *[self._REFS[1]] * 3, self._REFS[2]])
        self.assertEqual(ran.slept, [5, 10])

    def test_a_tag_left_behind_fails_naming_it_and_stops(self):
        ran = Ran(*self._ARGV, answers=[_SERVED, _NOT_SERVED["another digest"][0]])
        self.assertEqual(ran.code, 1)
        self.assertEqual(len(ran.errors), 1, ran.log)
        self.assertIn("tag :latest is not served", ran.errors[0])
        self.assertIn("after 3 attempts", ran.errors[0])
        self.assertEqual(ran.asked, [self._REFS[0], *[self._REFS[1]] * 3])

    def test_a_digest_not_served_fails(self):
        ran = Ran(*self._ARGV, answers=[_NOT_SERVED["absent"][0]])
        self.assertEqual(ran.code, 1)
        self.assertEqual(ran.asked, [_BY_DIGEST] * 3)


class InspectTest(unittest.TestCase):
    """The real subprocess call, against a stub `docker` standing in for the registry."""

    def run_inspect(self, body: str) -> tuple[subject.Inspection, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "argv"
            install_stub(Path(tmp), "docker", f'#!/bin/bash\necho "$*" > "{log}"\n{body}\n')
            path = f"{tmp}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}"
            with mock.patch.dict(os.environ, {"PATH": path}):
                result = subject.inspect(_BY_DIGEST)
            return result, log.read_text(encoding="utf-8").split() if log.exists() else []

    def test_it_asks_imagetools_for_the_manifest_digest(self):
        result, argv = self.run_inspect(f"echo {_PIN}")
        self.assertEqual(result, subject.Inspection(0, _PIN, ""))
        self.assertEqual(
            argv,
            [
                "buildx",
                "imagetools",
                "inspect",
                "--format",
                "{{.Manifest.Digest}}",
                _BY_DIGEST,
            ],
        )

    def test_it_keeps_the_status_and_stderr_of_a_failure(self):
        result, _ = self.run_inspect("echo 'ERROR: not found' >&2; exit 1")
        self.assertEqual(result, subject.Inspection(1, "", "ERROR: not found\n"))

    def test_a_stalled_registry_is_cut_off(self):
        with mock.patch.object(subject, "_INSPECT_TIMEOUT_SECONDS", 0.5):
            result, _ = self.run_inspect("exec sleep 5")
        self.assertIsNone(result.returncode)


if __name__ == "__main__":
    unittest.main()
