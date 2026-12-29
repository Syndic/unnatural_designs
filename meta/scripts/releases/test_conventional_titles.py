"""Tests for conventional_titles.py and check_pr_title.py, and the workflow that runs the latter."""

import json
import os
import unittest
from unittest.mock import patch

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.releases import check_pr_title
from meta.scripts.releases.conventional_titles import (
    TYPES,
    ChangeKind,
    change_kind,
    title_problem,
)

_WORKFLOWS = RUNFILES_ROOT / ".github/workflows"
_TITLE_WORKFLOW = "pr-title.yml"
_RENOVATE = RUNFILES_ROOT / "renovate.json"

_EBF = "ebf/meta/devcontainer_base/v0.3.1"


def _triggers(workflow: dict) -> dict:
    """`on:`, which YAML 1.1 reads as the boolean True."""
    declared = workflow.get(True, workflow.get("on"))
    return declared if isinstance(declared, dict) else dict.fromkeys(declared or [])


class TestChangeKind(unittest.TestCase):
    def test_kinds(self):
        for title, kind in (
            ("feat: add a thing", ChangeKind.FEATURE),
            ("feat(devcontainer-base): add a thing", ChangeKind.FEATURE),
            ("feat!: drop a thing", ChangeKind.BREAKING),
            ("feat(devcontainer-base)!: drop a thing", ChangeKind.BREAKING),
            ("fix!: change a default", ChangeKind.BREAKING),
            ("chore(deps)!: update the base", ChangeKind.BREAKING),
            ("fix: mend a thing", ChangeKind.OTHER),
            ("fix(ci): mend a thing (#440)", ChangeKind.OTHER),
            ("chore(deps): update all non-major dependencies", ChangeKind.OTHER),
            ("docs(adr): amend ADR-0001", ChangeKind.OTHER),
            ("chore(release): meta/devcontainer_base 1.0.0", ChangeKind.OTHER),
            ("revert: feat: add a thing", ChangeKind.OTHER),
        ):
            with self.subTest(title=title):
                self.assertEqual(change_kind(title), kind)

    def test_kinds_order_by_how_much_they_change(self):
        self.assertLess(ChangeKind.OTHER, ChangeKind.FEATURE)
        self.assertLess(ChangeKind.FEATURE, ChangeKind.BREAKING)

    def test_titles_that_are_not_conventional(self):
        for title in (
            "",
            "Add a thing",
            "workbench: fix objcdis",
            "feature: add a thing",
            "Feat: add a thing",
            "feat:add a thing",
            "feat: ",
            "feat:  ",
            "feat (scope): add a thing",
            "feat(): add a thing",
            "feat(a)(b): add a thing",
            "feat!(scope): add a thing",
            "feat!!: add a thing",
            " feat: add a thing",
            'Revert "feat: add a thing"',
        ):
            with self.subTest(title=title):
                self.assertIsNone(change_kind(title))


class TestTitleProblem(unittest.TestCase):
    def test_main_takes_every_conventional_title(self):
        for title in ("feat: add", "fix!: change", "feat(x)!: drop", "chore: tidy"):
            with self.subTest(title=title):
                self.assertIsNone(title_problem(title, "main"))

    def test_a_release_branch_cut_from_main_is_not_an_ebf_branch(self):
        self.assertIsNone(title_problem("feat: add", "release/20261205T1830Z"))

    def test_a_title_that_is_not_conventional_is_refused_everywhere(self):
        for base in ("main", "some/stacked-branch", _EBF):
            with self.subTest(base=base):
                self.assertIn("not a conventional title", title_problem("Add a thing", base) or "")

    def test_an_ebf_release_branch_takes_other_changes(self):
        for title in (
            "fix: mend",
            "fix(devcontainer-base): mend",
            "chore(deps): update",
            "docs: say",
        ):
            with self.subTest(title=title):
                self.assertIsNone(title_problem(title, _EBF))

    def test_an_ebf_release_branch_refuses_a_feature_and_a_breaking_change(self):
        # `_EBF` names a `0.y` line, where a feature would only be a patch. The rule reads no
        # version at all, which is how it holds there too.
        for title in ("feat: add", "feat(devcontainer-base): add", "fix!: change", "feat!: drop"):
            with self.subTest(title=title):
                self.assertIn("EBF release branch", title_problem(title, _EBF) or "")


class TestMain(unittest.TestCase):
    def status(self, **env: str) -> int:
        with patch.dict(os.environ, env, clear=True):
            return check_pr_title.main()

    def test_a_conventional_title_passes(self):
        self.assertEqual(self.status(PR_TITLE="feat: add a thing", PR_BASE_REF="main"), 0)

    def test_a_refused_title_fails(self):
        self.assertEqual(self.status(PR_TITLE="Add a thing", PR_BASE_REF="main"), 1)
        self.assertEqual(self.status(PR_TITLE="feat: add a thing", PR_BASE_REF=_EBF), 1)

    def test_a_run_with_no_pull_request_fails(self):
        self.assertEqual(self.status(), 1)
        self.assertEqual(self.status(PR_TITLE="feat: add a thing"), 1)
        self.assertEqual(self.status(PR_BASE_REF="main"), 1)


class TestWorkflow(unittest.TestCase):
    """Editing a title re-runs the title check and nothing else."""

    def setUp(self):
        self.workflows = {
            path.name: yaml.safe_load(path.read_text(encoding="utf-8"))
            for path in sorted(_WORKFLOWS.glob("*.y*ml"))
        }
        self.title = self.workflows[_TITLE_WORKFLOW]

    def test_it_runs_on_a_pull_request_and_on_nothing_else(self):
        self.assertEqual(list(_triggers(self.title)), ["pull_request"])

    def test_an_edit_re_runs_it(self):
        self.assertEqual(
            sorted(_triggers(self.title)["pull_request"]["types"]),
            ["edited", "opened", "reopened", "synchronize"],
        )

    def test_an_edit_runs_no_other_workflow(self):
        # `edited` is not among `pull_request`'s default types, so a workflow runs on it only by
        # listing it.
        for name, workflow in self.workflows.items():
            if name == _TITLE_WORKFLOW:
                continue
            for event in ("pull_request", "pull_request_target"):
                kinds = (_triggers(workflow).get(event) or {}).get("types") or []
                with self.subTest(workflow=name, event=event):
                    self.assertNotIn("edited", kinds)

    def test_the_title_reaches_the_check_through_the_environment(self):
        # Spliced into `run:` it would be shell, written by whoever opened the PR.
        steps = [
            step
            for job in self.title["jobs"].values()
            for step in job["steps"]
            if "meta.scripts.releases.check_pr_title" in (step.get("run") or "")
        ]
        self.assertEqual(len(steps), 1)
        (step,) = steps
        self.assertEqual(step["env"]["PR_TITLE"], "${{ github.event.pull_request.title }}")
        self.assertEqual(step["env"]["PR_BASE_REF"], "${{ github.event.pull_request.base.ref }}")
        self.assertNotIn("${{", step["run"])


class TestRenovateTitles(unittest.TestCase):
    """Renovate titles its PRs itself, so its configuration is what keeps them passing."""

    def setUp(self):
        self.config = json.loads(_RENOVATE.read_text(encoding="utf-8"))
        self.rules = [self.config, *self.config.get("packageRules", [])]

    def test_semantic_commits_are_on_and_not_left_to_detection(self):
        # Unset, Renovate decides from the repository's recent commit messages, so its titles
        # would be conventional only while everyone else's already were.
        self.assertEqual(self.config.get("semanticCommits"), "enabled")

    def test_no_rule_turns_them_off_or_replaces_the_prefix(self):
        for rule in self.rules:
            with self.subTest(rule=rule.get("groupName") or rule.get("description") or "top level"):
                self.assertEqual(rule.get("semanticCommits", "enabled"), "enabled")
                self.assertNotIn("commitMessagePrefix", rule)
                self.assertNotIn("prTitle", rule)

    def test_every_type_a_rule_sets_is_one_the_check_takes(self):
        for rule in self.rules:
            if "semanticCommitType" in rule:
                with self.subTest(type=rule["semanticCommitType"]):
                    self.assertIn(rule["semanticCommitType"], TYPES)

    def test_the_titles_renovate_writes_by_default_pass(self):
        # `chore(deps):` is Renovate's default prefix; `fix(deps):` is what config:recommended
        # gives production dependencies.
        for title in (
            "chore(deps): update all non-major dependencies",
            "fix(deps): update all non-major dependencies",
            "chore(deps): lock file maintenance",
        ):
            with self.subTest(title=title):
                self.assertIsNone(title_problem(title, "main"))


if __name__ == "__main__":
    unittest.main()
