"""Tests for smoke_test_devcontainer.py, in a scratch tree laid out as a healthy container.

CI runs the real checks against a healthy image, which cannot show that any of them can fail. Here
each is broken on its own, and has to be the one thing reported.
"""

import contextlib
import io
import os
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from meta.scripts.common.step_shell import install_stub
from meta.scripts.devcontainer_smoke import smoke_test_devcontainer as subject

_UV_LINE = "COPY --from=ghcr.io/astral-sh/uv:1.2.3@sha256:abc /uv /usr/local/bin/\n"
_GIT_CONFIG = {
    "core.checkstat": "minimal",
    "core.trustctime": "false",
    "gc.worktreePruneExpire": "never",
}
_ZONE = "Europe/Paris"


def _git_stub(config: dict[str, str]) -> str:
    """A `git config --file <file> --get <key>` answering from `config`, as git does for a key that
    is absent: silence and a failure."""
    answers = "".join(f"  {key}) echo {value} ;;\n" for key, value in config.items())
    return f'#!/bin/sh\ncase "$5" in\n{answers}  *) exit 1 ;;\nesac\n'


class Scratch:
    """A healthy container's files, and a PATH holding only the tools it should have."""

    def __init__(self, tmp: Path):
        self.at = subject.Container(tmp / "root", tmp / "workspace", tmp / "home")
        self.bin = tmp / "bin"
        self.read_only = {self.at.home / ".ssh/allowed_signers"}
        self.bin.mkdir()
        for name, *_ in subject._TOOLS:
            install_stub(self.bin, name, "#!/bin/sh\n")
        install_stub(self.bin, "uv", "#!/bin/sh\necho 'uv 1.2.3 (x86_64-unknown-linux-musl)'\n")
        install_stub(self.bin, "git", _git_stub(_GIT_CONFIG))

        self.write("root/usr/local/bin/devcontainer-plumbing", "").chmod(0o755)
        self.write("root/usr/local/share/devcontainer-plumbing/host-state-bridge.sh", "")
        self.write("root/run/devcontainer-plumbing/post-create.stamp", "")
        self.write("root/run/devcontainer-plumbing/post-start.stamp", "")
        self.write("root/etc/timezone", f"{_ZONE}\n")
        self.write("root/etc/environment", f'PATH="/bin"\nTZ={_ZONE}\n')
        (self.at.root / "etc/localtime").symlink_to(f"/usr/share/zoneinfo/{_ZONE}")

        self.write("workspace/.devcontainer/Dockerfile", f"FROM debian\n{_UV_LINE}")
        self.write("workspace/.devcontainer/.git-plumbing/host-git-common-path", "/repo/.git\n")
        self.write("workspace/.devcontainer/.git-plumbing/host-timezone", f"{_ZONE}\n")
        (self.at.workspace / ".devcontainer/.host-git-common").symlink_to("/repo/.git")
        (self.at.workspace / ".git").mkdir()

        self.write("home/.ssh/known_hosts", "")
        self.write("home/.ssh/allowed_signers", "")
        (self.at.home / ".ssh").chmod(0o700)

    def write(self, path: str, text: str) -> Path:
        file = self.at.root.parent / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def access(self, path: Path, mode: int) -> bool:
        """`os.access` with `read_only` standing in for read-only mounts, which a mode bit cannot:
        these tests may run as root, which it does not stop."""
        return not (mode == os.W_OK and path in self.read_only) and _ACCESS(path, mode)


_ACCESS = os.access


def _failures(break_it: Callable[[Scratch], object] = lambda _: None) -> tuple[list[str], str]:
    """What the smoke test reports in a healthy container after `break_it`, and its log."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Scratch(Path(tmp))
        break_it(scratch)
        with (
            mock.patch.dict(os.environ, {"PATH": str(scratch.bin)}),
            mock.patch("os.access", scratch.access),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            return subject.failures(scratch.at), out.getvalue()


def _remove(path: str) -> Callable[[Scratch], object]:
    return lambda s: (s.at.root.parent / path).unlink()


def _write(path: str, text: str) -> Callable[[Scratch], object]:
    return lambda s: s.write(path, text)


def _stub(name: str, body: str) -> Callable[[Scratch], object]:
    return lambda s: install_stub(s.bin, name, f"#!/bin/sh\n{body}\n")


def _link_git_dir(scratch: Scratch) -> None:
    git = scratch.at.workspace / ".git"
    git.rename(scratch.at.workspace / "elsewhere")
    git.symlink_to("elsewhere")


_SSH = "home/.ssh"
_PLUMBING = "workspace/.devcontainer/.git-plumbing"

# Each breakage, and the fact it has to be reported as.
_BREAKAGES: dict[str, tuple[Callable[[Scratch], object], str]] = {
    "uv is another version": (_stub("uv", "echo uv 0.0.1"), "the running uv, '0.0.1'"),
    "uv's line is not one the check can read": (
        _write("workspace/.devcontainer/Dockerfile", _UV_LINE.replace("@sha256:abc", "")),
        "the Dockerfile pins, ''",
    ),
    "gh is in the image": (_stub("gh", ""), "gh is not on PATH"),
    "the plumbing command is absent": (
        _remove("root/usr/local/bin/devcontainer-plumbing"),
        "devcontainer-plumbing is executable",
    ),
    "the plumbing command is not executable": (
        lambda s: (s.at.root / "usr/local/bin/devcontainer-plumbing").chmod(0o644),
        "devcontainer-plumbing is executable",
    ),
    "the plumbing library is absent": (
        _remove("root/usr/local/share/devcontainer-plumbing/host-state-bridge.sh"),
        "host-state-bridge.sh is readable",
    ),
    "initialize.sh left no link": (
        _remove("workspace/.devcontainer/.host-git-common"),
        ".host-git-common is a symlink",
    ),
    "initialize.sh recorded no git dir": (
        _write(f"{_PLUMBING}/host-git-common-path", ""),
        "host-git-common-path is not empty",
    ),
    "postCreate did not run the plumbing": (
        _remove("root/run/devcontainer-plumbing/post-create.stamp"),
        "post-create.stamp exists",
    ),
    "postStart did not run the plumbing": (
        _remove("root/run/devcontainer-plumbing/post-start.stamp"),
        "post-start.stamp exists",
    ),
    "the host's timezone is empty": (
        # Everything that would name a zone agrees with the empty one, so only the first fact fails.
        lambda s: (
            s.write(f"{_PLUMBING}/host-timezone", ""),
            s.write("root/etc/timezone", ""),
            (s.at.root / "etc/localtime").unlink(),
            (s.at.root / "etc/localtime").symlink_to("/usr/share/zoneinfo/"),
        ),
        "host-timezone names a timezone",
    ),
    "/etc/timezone is another zone": (_write("root/etc/timezone", "UTC\n"), "/etc/timezone is"),
    "/etc/localtime is another zone": (
        lambda s: (
            (s.at.root / "etc/localtime").unlink(),
            (s.at.root / "etc/localtime").symlink_to("/usr/share/zoneinfo/UTC"),
        ),
        "/etc/localtime links to",
    ),
    "TZ was appended twice": (
        _write("root/etc/environment", f"TZ={_ZONE}\nTZ={_ZONE}\n"),
        "TZ once (it does 2 times)",
    ),
    "TZ was never set": (_write("root/etc/environment", ""), "TZ once (it does 0 times)"),
    ".git is a link": (_link_git_dir, ".git is a directory and not a symlink"),
    "a stray link is nested in .git": (
        lambda s: (s.at.workspace / ".git/host-git-common").symlink_to("/nowhere"),
        "host-git-common does not exist",
    ),
    "known_hosts is mounted read-only": (
        lambda s: s.read_only.add(s.at.home / ".ssh/known_hosts"),
        "known_hosts is writable",
    ),
    "allowed_signers is not empty": (
        _write(f"{_SSH}/allowed_signers", "someone\n"),
        "allowed_signers exists and is empty",
    ),
    "allowed_signers is mounted writable": (
        lambda s: s.read_only.clear(),
        "allowed_signers is read-only",
    ),
    "~/.ssh is open": (
        lambda s: (s.at.home / ".ssh").chmod(0o755),
        "~/.ssh is mode 700",
    ),
}


class SmokeTestDevcontainerTest(unittest.TestCase):
    def assert_only_failure(self, failures: list[str], expected: str):
        self.assertEqual(len(failures), 1, failures)
        self.assertIn(expected, failures[0])

    def test_a_healthy_container_passes(self):
        failures, log = _failures()
        self.assertEqual(failures, [], log)

    def test_each_breakage_is_the_one_failure_reported(self):
        for name, (break_it, expected) in _BREAKAGES.items():
            with self.subTest(name):
                self.assert_only_failure(_failures(break_it)[0], expected)

    def test_each_tool_has_to_exist_and_run(self):
        for argv in subject._TOOLS:
            for how, break_it in (
                ("absent", lambda s, name=argv[0]: (s.bin / name).unlink()),
                ("broken", _stub(argv[0], "exit 1")),
            ):
                with self.subTest(tool=argv[0], how=how):
                    self.assert_only_failure(_failures(break_it)[0], f"`{' '.join(argv)}` runs")

    def test_each_git_setting_has_to_be_what_the_bridge_sets(self):
        for key in _GIT_CONFIG:
            for config in (
                {k: v for k, v in _GIT_CONFIG.items() if k != key},
                {**_GIT_CONFIG, key: "other"},
            ):
                with self.subTest(key=key, value=config.get(key)):
                    failures, _ = _failures(
                        lambda s, config=config: install_stub(s.bin, "git", _git_stub(config))
                    )
                    self.assert_only_failure(failures, f"git's {key} is")

    def test_a_uv_that_reports_nothing_does_not_match_a_pin_that_cannot_be_read(self):
        """Both are then empty, and equal."""

        def break_it(scratch: Scratch) -> None:
            scratch.write("workspace/.devcontainer/Dockerfile", "FROM debian\n")
            install_stub(scratch.bin, "uv", "#!/bin/sh\n")

        self.assert_only_failure(_failures(break_it)[0], "the running uv, ''")

    def test_what_cannot_be_read_fails_and_the_later_checks_still_run(self):
        for path, check in (
            ("workspace/.devcontainer/Dockerfile", "uv_is_the_pinned_version"),
            (f"{_PLUMBING}/host-git-common-path", "initialize_command_ran"),
            (f"{_PLUMBING}/host-timezone", "timezone_is_the_hosts"),
            ("root/etc/localtime", "timezone_is_the_hosts"),
            (f"{_SSH}/allowed_signers", "ssh_trust_is_mounted"),
        ):
            with self.subTest(path=path):
                failures, log = _failures(_remove(path))
                self.assert_only_failure(failures, f"{check}: ")
                self.assertIn("ok: ~/.ssh is mode 700", log)


class MainTest(unittest.TestCase):
    def run_main(self, failed: list[str]) -> tuple[int, str]:
        with (
            mock.patch.object(subject, "failures", return_value=failed),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            return subject.main(), out.getvalue()

    def test_the_exit_status_and_annotations_follow_the_failures(self):
        self.assertEqual(self.run_main([]), (0, ""))
        code, log = self.run_main(["one", "two"])
        self.assertEqual(code, 1)
        self.assertEqual(
            log.splitlines(),
            ["::error::devcontainer smoke test: one", "::error::devcontainer smoke test: two"],
        )


if __name__ == "__main__":
    unittest.main()
