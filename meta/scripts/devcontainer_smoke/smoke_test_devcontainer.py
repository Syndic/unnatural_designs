#!/usr/bin/env python3
"""Checks this repository's built devcontainer from the inside, as `devcontainer.yml` starts it.

Everything here is something only the built and started container shows. Most of it pins the
host-plumbing mechanism, whose rationale is meta/devcontainer_base/README.md. Every check runs, so
one run reports every failure.

Run from the workspace folder, by the container's own Python:

    python3 -m meta.scripts.devcontainer_smoke.smoke_test_devcontainer
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

# What has to hold, in words, and whether it does.
type Facts = Iterator[tuple[str, bool]]

_TOOLS = (
    # The full Bazelisk chain: download from the URL baked into BAZELISK_VERSION, then bootstrap
    # Bazel per .bazelversion.
    ("bazel", "--version"),
    # The `go` feature landed the toolchain on PATH.
    ("go", "version"),
    # The Dockerfile's uv-installed interpreter did too.
    ("python3", "--version"),
    # Agent tools no gate runs. A failed install already fails the build; these catch one that
    # installs but won't run for remoteUser (wrong-arch asset, unreachable interpreter) or isn't on
    # PATH. jq has no pin of ours: common-utils provides it.
    ("actionlint", "--version"),
    ("yq", "--version"),
    ("cosmic-ray", "--version"),
    ("check-jsonschema", "--version"),
    ("gremlins", "--version"),
    ("jq", "--version"),
)

_UV_PIN_RE = re.compile(r"^COPY --from=ghcr\.io/astral-sh/uv:([^@ ]*)@", re.M)

_GIT_CONFIG = (
    ("core.checkstat", "minimal"),
    ("core.trustctime", "false"),
    ("gc.worktreePruneExpire", "never"),
)


class Container(NamedTuple):
    """Where the checks look."""

    root: Path = Path("/")
    workspace: Path = Path()
    home: Path = Path.home()


def _output(*argv: str) -> str:
    """What a command prints, without the trailing newline; its exit status is not looked at."""
    return subprocess.run(argv, stdout=subprocess.PIPE, text=True).stdout.strip()


def tools_run(_: Container) -> Facts:
    for argv in _TOOLS:
        try:
            ran = subprocess.run(argv).returncode == 0
        except OSError:
            ran = False
        yield f"`{' '.join(argv)}` runs", ran


def pinned_uv_version(dockerfile: str) -> str:
    """The version uv's tag names, or an empty string unless exactly one line pins one."""
    pins = _UV_PIN_RE.findall(dockerfile)
    return pins[0] if len(pins) == 1 else ""


def uv_is_the_pinned_version(at: Container) -> Facts:
    """Docker pulls uv by digest, so a bump that moved only the tag would leave the old uv running
    under the new version's name."""
    pinned = pinned_uv_version(
        (at.workspace / ".devcontainer/Dockerfile").read_text(encoding="utf-8")
    )
    # `uv 1.2.3 (<target>)`
    running = "".join(_output("uv", "--version").split()[1:2])
    yield (
        f"the running uv, '{running}', is the version the Dockerfile pins, '{pinned}'",
        bool(pinned) and running == pinned,
    )


def gh_is_absent(_: Container) -> Facts:
    """`gh` runs on the host: .claude/CLAUDE.md "Run all tooling in the devcontainer"."""
    yield "gh is not on PATH in the image; it belongs on the host", shutil.which("gh") is None


def plumbing_is_installed(at: Container) -> Facts:
    """It arrived via the base image, at the paths the hooks call it by. Nothing in this repo
    installs either file, so these fail if the FROM regressed to a plain Debian base."""
    command = at.root / "usr/local/bin/devcontainer-plumbing"
    library = at.root / "usr/local/share/devcontainer-plumbing/host-state-bridge.sh"
    yield f"{command} is executable", os.access(command, os.X_OK)
    yield f"{library} is readable", os.access(library, os.R_OK)


def initialize_command_ran(at: Container) -> Facts:
    """Only initialize.sh writes these, and only on the host, so they pin the fact that
    devcontainers/ci runs initializeCommand (plain `devcontainer build` doesn't)."""
    link = at.workspace / ".devcontainer/.host-git-common"
    recorded = at.workspace / ".devcontainer/.git-plumbing/host-git-common-path"
    yield f"{link} is a symlink", link.is_symlink()
    yield f"{recorded} is not empty", recorded.stat().st_size > 0


def both_hooks_ran_the_plumbing(at: Container) -> Facts:
    """Most of the postStart bridge is environment-dependent here (the agent socket is a placeholder
    regular file, allowed_signers is empty), so the stamps, plus the ~/.ssh mode, are what can be
    checked."""
    for phase in ("post-create", "post-start"):
        stamp = at.root / f"run/devcontainer-plumbing/{phase}.stamp"
        yield f"{stamp} exists", stamp.is_file()


def git_config_is_shared_safely(at: Container) -> Facts:
    for key, expected in _GIT_CONFIG:
        # `--file` skips repo discovery, which would trip git's dubious-ownership check (runner
        # uid != container uid).
        actual = _output("git", "config", "--file", str(at.workspace / ".git/config"), "--get", key)
        yield f"git's {key} is '{expected}' (it is '{actual}')", actual == expected


def timezone_is_the_hosts(at: Container) -> Facts:
    snapshot = at.workspace / ".devcontainer/.git-plumbing/host-timezone"
    zone = snapshot.read_text(encoding="utf-8").strip()
    yield f"{snapshot} names a timezone", bool(zone)
    named = (at.root / "etc/timezone").read_text(encoding="utf-8").strip()
    yield f"/etc/timezone is '{zone}' (it is '{named}')", named == zone
    linked = os.readlink(at.root / "etc/localtime")
    yield (
        f"/etc/localtime links to '{zone}' (it is '{linked}')",
        linked.endswith(f"zoneinfo/{zone}"),
    )
    # postCreate and postStart both ran, so a write that appends instead of replacing reads as 2.
    environment = (at.root / "etc/environment").read_text(encoding="utf-8").splitlines()
    count = sum(line.startswith("TZ=") for line in environment)
    yield f"/etc/environment sets TZ once (it does {count} times)", count == 1


def git_dir_is_left_alone(at: Container) -> Facts:
    """CI is a full clone, so the bridge must no-op: the workspace mount already provides .git, and
    an unguarded `ln -sfn` would nest a stray link inside it."""
    git = at.workspace / ".git"
    yield f"{git} is a directory and not a symlink", git.is_dir() and not git.is_symlink()
    nested = git / "host-git-common"
    yield f"{nested} does not exist", not os.path.lexists(nested)


def ssh_trust_is_mounted(at: Container) -> Facts:
    """A dangling symlink would have failed the `up` already, but CI is what exercises the
    empty-allowed-signers fallback, since the runner has no signers file of its own. The mount flags
    are what make host write-back work at all."""
    known_hosts = at.home / ".ssh/known_hosts"
    signers = at.home / ".ssh/allowed_signers"
    yield f"{known_hosts} exists", known_hosts.exists()
    yield f"{known_hosts} is writable", os.access(known_hosts, os.W_OK)
    yield f"{signers} exists and is empty", signers.stat().st_size == 0
    yield f"{signers} is read-only", not os.access(signers, os.W_OK)


def ssh_dir_is_private(at: Container) -> Facts:
    """The one step of the postStart signing bridge whose effect is visible here: Docker creates
    that mount parent root-owned 0755, and ssh then ignores the whole directory. Nothing in this
    repo fixes that, so it also proves the bridge arrived from the image."""
    status = (at.home / ".ssh").stat()
    mode = stat.S_IMODE(status.st_mode)
    yield (
        f"~/.ssh is mode 700 and owned by uid {os.getuid()} (it is {mode:o}, uid {status.st_uid})",
        mode == 0o700 and status.st_uid == os.getuid(),
    )


CHECKS = (
    tools_run,
    uv_is_the_pinned_version,
    gh_is_absent,
    plumbing_is_installed,
    initialize_command_ran,
    both_hooks_ran_the_plumbing,
    git_config_is_shared_safely,
    timezone_is_the_hosts,
    git_dir_is_left_alone,
    ssh_trust_is_mounted,
    ssh_dir_is_private,
)


def failures(at: Container) -> list[str]:
    """Every fact that does not hold, and every check that could not read what it looks at."""
    failed = []
    for check in CHECKS:
        try:
            for fact, holds in check(at):
                print(f"{'ok' if holds else 'FAILED'}: {fact}", flush=True)
                if not holds:
                    failed.append(fact)
        except OSError as exc:
            print(f"FAILED: {check.__name__}: {exc}", flush=True)
            failed.append(f"{check.__name__}: {exc}")
    return failed


def main() -> int:
    failed = failures(Container())
    for failure in failed:
        print(f"::error::devcontainer smoke test: {failure}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
