"""Holds renovate-derived-files.yml to its half of re-deriving a Renovate PR's stale files: when it
runs, what it tells the regenerate-derived-files action, and what it commits.

The workflow runs only on Renovate's PRs, so breaking any of that shows up on none of ours. What the
action does with it is `:test_regenerate_derived_files_action`'s.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.step_shell import install_stub, read_outputs, step_env
from meta.scripts.common.workflows import job_condition

_WORKFLOW = RUNFILES_ROOT / ".github/workflows/renovate-derived-files.yml"

_REGENERATE = "./.github/actions/regenerate-derived-files"
_COMMIT = "./.github/actions/commit-file-via-app"

# Reports the arguments it was called with as the one changed path.
_GIT_STUB = '#!/bin/bash\necho "git $*"\n'
_PYTHON_STUB = '#!/bin/bash\nexec "$STUB_PYTHON" "$@"\n'


class TestRenovateDerivedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
        cls.steps = workflow["jobs"]["re-derive"]["steps"]
        # `True` is what YAML 1.1 reads a bare `on:` key as.
        cls.trigger_paths = set(workflow[True]["pull_request"]["paths"])

    def step(self, key: str, value: str) -> dict:
        """The one step whose `key` is `value`."""
        found = [step for step in self.steps if step.get(key) == value]
        self.assertEqual(len(found), 1, f"{len(found)} steps have `{key}: {value}`, not 1")
        return found[0]

    def test_every_manifest_triggers_the_workflow(self):
        self.assertLessEqual(
            {
                "MODULE.bazel",
                ".bazelversion",
                "pyproject.toml",
                "uv.lock",
                "**/go.mod",
                "go.work",
                ".devcontainer/devcontainer.json",
            },
            self.trigger_paths,
        )

    def test_the_action_is_given_the_prs_three_dot_diff(self):
        given = self.step("uses", _REGENERATE)["with"]["changed-paths"]
        self.assertEqual(given, "${{ steps.diff.outputs.paths }}")
        diff = self.step("id", "diff")
        self.assertEqual(diff["env"], {"BASE_REF": "${{ github.base_ref }}"})
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            install_stub(Path(tmp), "git", _GIT_STUB)
            install_stub(Path(tmp), "python3", _PYTHON_STUB)
            subprocess.run(
                ["bash", "-e", "-c", diff["run"]],
                check=True,
                cwd=RUNFILES_ROOT,
                env=step_env(Path(tmp), output, BASE_REF="main", STUB_PYTHON=sys.executable),
            )
            self.assertEqual(
                read_outputs(output), {"paths": "git diff --name-only origin/main...HEAD --"}
            )

    def test_the_diff_script_gets_the_repos_python(self):
        python = [
            index
            for index, step in enumerate(self.steps)
            if step.get("uses", "").startswith("actions/setup-python@")
        ]
        self.assertEqual(len(python), 1)
        self.assertLess(python[0], self.steps.index(self.step("id", "diff")))

    def test_the_transitive_python_upgrade_is_opted_into(self):
        self.assertIs(self.step("uses", _REGENERATE)["with"]["upgrade-python-transitives"], True)

    def test_what_the_action_reports_is_committed(self):
        regenerate, commit = self.step("uses", _REGENERATE), self.step("uses", _COMMIT)
        self.assertEqual(
            commit["with"]["file-paths"],
            f"${{{{ steps.{regenerate['id']}.outputs.changed-files }}}}",
        )
        self.assertLess(self.steps.index(regenerate), self.steps.index(commit))

    def test_no_step_is_conditional_or_allowed_to_fail(self):
        # The action gates its own steps and the commit skips a path with no diff, so a condition
        # could only drop work that was needed. A failed regeneration has to stop the job before the
        # commit.
        for step in self.steps:
            with self.subTest(step=step.get("name") or step.get("uses")):
                self.assertIsNone(job_condition(step))
                self.assertNotIn("continue-on-error", step)


if __name__ == "__main__":
    unittest.main()
