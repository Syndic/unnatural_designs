"""Holds pip-audit's export to the flags that decide what it actually scans.

`uv export` emits the **root** project's dependencies unless asked for the whole workspace. So
without `--all-packages`, a workspace member that is registered in `[tool.uv.workspace].members`,
resolved into `uv.lock`, and passing every check in ci.yml still contributes nothing to the file
pip-audit reads — the job goes green having looked at none of its dependencies.

Reproduced on uv 0.12.5 with a two-package workspace whose member depends on `idna`: the default
export carries the root's own dependency and no `idna`; adding `--all-packages` carries both.

Nothing fails when the flag is dropped. `members` is `[]` today, so the export is correct by
coincidence rather than by construction, and the day a member lands is the day the coincidence
ends — silently, since a passing scan of a smaller set looks exactly like a passing scan.

`--no-emit-workspace` is the second half. It supersedes `--no-emit-project` (uv: "Do not emit any
workspace members, including the root project"), keeping first-party packages out of the audit as
`--all-packages` pulls them in. Swapping it back for `--no-emit-project` would emit members into a
file consumed with `--require-hashes`.
"""

import itertools
import unittest

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.shell import is_operator, tokenised_lines

_WORKFLOW = RUNFILES_ROOT / ".github" / "workflows" / "security.yml"

_REQUIRED_FLAGS = ("--all-packages", "--no-emit-workspace")


def export_command() -> list[str]:
    """The words of the pip-audit job's one `uv export` command.

    Anything but exactly one raises, so a test that a flag is absent cannot pass on no command.
    """
    steps = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["pip-audit"]["steps"]
    commands = [
        list(itertools.takewhile(lambda word: not is_operator(word), words))
        for step in steps
        for _, words in tokenised_lines(step.get("run", ""), lambda line: "uv export" in line)
        if words[:2] == ["uv", "export"]
    ]
    if len(commands) != 1:
        raise AssertionError(f"expected one `uv export` in the pip-audit job, found {commands}")
    return commands[0]


class ExportCoverageTest(unittest.TestCase):
    def setUp(self):
        self.command = export_command()

    def test_export_covers_every_workspace_member(self):
        self.assertIn(
            "--all-packages",
            self.command,
            "without it `uv export` emits only the root project's dependencies, so a workspace "
            "member's deps are never handed to pip-audit and the job passes having skipped them",
        )

    def test_first_party_packages_stay_out_of_the_audit(self):
        self.assertIn(
            "--no-emit-workspace",
            self.command,
            "`--all-packages` pulls members into the export; this is what keeps them from being "
            "emitted into a file that pip-audit consumes with --require-hashes",
        )

    def test_the_superseded_flag_is_not_left_behind(self):
        """`--no-emit-project` drops only the root, so alongside `--all-packages` it is a bug."""
        self.assertNotIn("--no-emit-project", self.command)


class WorkflowPinTest(unittest.TestCase):
    """The comment at the step is the only place a reader learns why the flags are there."""

    def test_the_workflow_explains_the_flags(self):
        # Read as text, since a YAML parse drops comments.
        lines = _WORKFLOW.read_text(encoding="utf-8").splitlines()
        comments = [line for line in lines if line.lstrip().startswith("#")]
        for flag in _REQUIRED_FLAGS:
            with self.subTest(flag=flag):
                self.assertTrue(
                    any(flag in comment for comment in comments),
                    f"no comment names {flag}; a reader deleting it finds no reason not to",
                )


if __name__ == "__main__":
    unittest.main()
