"""Tests for this repo's devcontainer host stub (`initialize.sh`).

The stub's job is to *present* host state in the shape the shared plumbing consumes — it does
not constrain where the host keeps anything. Its decisions are factored into `initialize_*`
functions that take everything they act on as arguments, so they can be exercised here on values
and scratch paths rather than host state: each test sources the script, whose imperative body is
guarded on `BASH_SOURCE == $0`.

The shared library these values are handed to is tested in meta/devcontainer-base/.
"""

import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_INITIALIZE_SH = Path(__file__).resolve().parent / "initialize.sh"

_SOURCE_AND_CALL = 'set -euo pipefail; source "$1"; shift; "$@"'
_SOURCE_ONLY = 'set -euo pipefail; source "$1"'


def _sh(func: str, *args: str) -> str:
    """Call one shell function and return its stdout, minus the trailing newline."""
    result = subprocess.run(
        ["bash", "-c", _SOURCE_AND_CALL, "_", str(_INITIALIZE_SH), func, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"{func}{args} failed (rc={result.returncode})\n"
            f"stdout: {result.stdout!r}\nstderr: {result.stderr!r}"
        )
    return result.stdout.rstrip("\n")


class TestSourcingIsInert(unittest.TestCase):
    """The guard that makes every other test in this file safe."""

    def test_sourcing_produces_no_output_and_no_error(self):
        # If the imperative body ran it would write .git-plumbing/ and say so.
        result = subprocess.run(
            ["bash", "-c", _SOURCE_ONLY, "_", str(_INITIALIZE_SH)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")


class TestKnownHostsDiscovery(unittest.TestCase):
    """Picks the file ssh itself writes, so a host accepted in a container reaches the host."""

    def _first(self, value: str) -> str:
        return _sh("initialize_first_abs_path", value)

    def test_first_of_several_wins(self):
        # ssh appends newly-accepted hosts to the first UserKnownHostsFile only.
        self.assertEqual(
            self._first("/home/u/.ssh/known_hosts /home/u/.ssh/known_hosts2"),
            "/home/u/.ssh/known_hosts",
        )

    def test_single_value_passes_through(self):
        self.assertEqual(self._first("/custom/kh"), "/custom/kh")

    def test_leading_whitespace_tolerated(self):
        self.assertEqual(self._first("   /home/u/.ssh/known_hosts"), "/home/u/.ssh/known_hosts")

    def test_empty_yields_empty_so_the_caller_can_default(self):
        # Lets the caller fall back to ssh's default rather than linking to nothing.
        self.assertEqual(self._first(""), "")

    def test_unexpanded_tokens_are_rejected(self):
        # An ssh that printed these literally would otherwise have the caller mkdir a literal
        # `~` in the workspace and then dangle the symlink, aborting container start.
        for literal in ("~/.ssh/known_hosts", "%d/.ssh/known_hosts", ".ssh/known_hosts"):
            with self.subTest(value=literal):
                self.assertEqual(self._first(literal), "")

    def test_absolute_path_with_traversal_is_kept(self):
        # Deliberately not rejected: unprivileged, on the user's own filesystem, and dropping
        # it would silently ignore a legitimate config. Contrast plumbing_git_path_is_safe,
        # which does reject it because it runs under sudo in the container.
        self.assertEqual(
            self._first("/home/u/../u/.ssh/known_hosts"), "/home/u/../u/.ssh/known_hosts"
        )


class TestKnownHostsTarget(unittest.TestCase):
    """Gives the bind a real target without changing the mode of a directory the user owns."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _ensure(self, khfile: Path, umask: str = "022") -> None:
        # The umask is the caller's: a created directory's mode must not depend on it.
        result = subprocess.run(
            [
                "bash",
                "-c",
                f"umask {umask}; {_SOURCE_AND_CALL}",
                "_",
                str(_INITIALIZE_SH),
                "initialize_ensure_known_hosts",
                str(khfile),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @staticmethod
    def _mode(path: Path) -> int:
        return stat.S_IMODE(path.stat().st_mode)

    def test_created_directory_is_0700_whatever_the_umask(self):
        # The mode ssh gives a ~/.ssh it creates, so the default layout looks as ssh would make it.
        for umask in ("000", "022", "077"):
            with self.subTest(umask=umask):
                khdir = self.root / f"umask{umask}" / ".ssh"
                self._ensure(khdir / "known_hosts", umask)
                self.assertEqual(self._mode(khdir), 0o700)
                self.assertEqual((khdir / "known_hosts").read_text(), "")

    def test_existing_directory_keeps_its_mode(self):
        # `UserKnownHostsFile ~/known_hosts` puts $HOME here; a shared or synced directory, or a
        # ~/.ssh deliberately at 0750, must not be tightened behind the user's back.
        for mode in (0o755, 0o750, 0o711):
            with self.subTest(mode=oct(mode)):
                khdir = self.root / f"existing{mode:o}"
                khdir.mkdir()
                khdir.chmod(mode)
                self._ensure(khdir / "known_hosts")
                self.assertEqual(self._mode(khdir), mode)
                self.assertTrue((khdir / "known_hosts").is_file())

    def test_existing_file_is_left_intact(self):
        khfile = self.root / "known_hosts"
        khfile.write_text("github.com ssh-ed25519 AAAA\n")
        self._ensure(khfile)
        self.assertEqual(khfile.read_text(), "github.com ssh-ed25519 AAAA\n")


class TestTimezoneDiscovery(unittest.TestCase):
    """Host-side parsing whose output feeds a privileged `ln` in the container."""

    def test_zone_extracted_from_zoneinfo_link(self):
        self.assertEqual(
            _sh("initialize_zone_from_link", "/var/db/timezone/zoneinfo/America/Los_Angeles"),
            "America/Los_Angeles",
        )

    def test_non_zoneinfo_link_yields_empty(self):
        self.assertEqual(_sh("initialize_zone_from_link", "/etc/somewhere"), "")

    def test_plain_zone_passes_through(self):
        self.assertEqual(_sh("initialize_sanitize_tz", "Europe/Berlin"), "Europe/Berlin")

    def test_absolute_path_is_rejected(self):
        self.assertEqual(_sh("initialize_sanitize_tz", "/etc/shadow"), "")

    def test_traversal_is_rejected(self):
        for hostile in ("../../etc/shadow", "America/../../..", "a/..b/c"):
            with self.subTest(value=hostile):
                self.assertEqual(_sh("initialize_sanitize_tz", hostile), "")

    def test_empty_stays_empty(self):
        self.assertEqual(_sh("initialize_sanitize_tz", ""), "")


class TestDockerDesktopDetection(unittest.TestCase):
    """Decides whether the host needs a placeholder ssh-agent socket created under sudo."""

    def _detects(self, script: str) -> bool:
        result = subprocess.run(
            ["bash", "-c", f"{_SOURCE_ONLY}; {script}", "_", str(_INITIALIZE_SH)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode == 0

    def test_docker_desktop_detected(self):
        self.assertTrue(
            self._detects("initialize_is_docker_desktop 'Operating System: Docker Desktop'")
        )

    def test_other_engine_not_detected(self):
        self.assertFalse(self._detects("initialize_is_docker_desktop 'Operating System: Ubuntu'"))

    def test_empty_not_detected(self):
        self.assertFalse(self._detects("initialize_is_docker_desktop ''"))

    def test_early_match_in_output_larger_than_a_pipe_buffer(self):
        # Piped into `grep -q` under pipefail, this input fails every time: grep exits at the
        # first line and the writer, still holding megabytes, takes SIGPIPE.
        self.assertTrue(
            self._detects(
                'big="$(head -c 4000000 /dev/zero | tr "\\0" x)"; '
                'initialize_is_docker_desktop "Docker Desktop"$\'\\n\'"$big"'
            )
        )


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
