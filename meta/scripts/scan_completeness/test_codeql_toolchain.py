"""Guards the CodeQL job's Go toolchain step against the workflow it lives in.

CodeQL analyses Go by building it, and the autobuilder runs under GOTOOLCHAIN=local — so the
toolchain on PATH when extraction starts is the only one it can use. The `actions/setup-go` step
ahead of `codeql-action/init` is what puts go.work's version there. Drop that step, unhook it from
go.work, or let it drift after init, and nothing fails until go.work asks for a newer Go than the
runner image ships. That is the failure this job was written for: under GitHub's managed default
setup there was no step to add, and the first bump past the image's Go took Go analysis down with
`go.work requires go >= 1.27.0 (running go 1.26.6)`.

Scope is that coupling plus the matrix entries it hangs off. The language list is a policy choice
rather than a hand-copy of anything in the repo, so it is not asserted; the build modes are, since
a language that cannot use `none` is a language that needs a toolchain installed for it — and an
entry that names no mode at all is the same case wearing a default.

The `codeql-all` fan-in is not here: its name, `if: always()` and how its shell answers each result
are `//meta/scripts/enforcement:test_ci_enforcement_manifest`'s, which holds every fan-in on a
required path.
What stays is CLAUDE.md's copy of its name, which that file does not read.

The extraction report is the other coupling: it is what turns "the analysis succeeded" back into
a claim about whether the code was read, and it can only do that from the SARIF the analyze step
wrote — so its position after that step, and the `id:` it reads the path from, are held here. What
the report *says*, and the file-coverage gate it fails on, are
`//meta/scripts/scan_completeness:test_codeql_extraction_report`'s half.
"""

import unittest
from collections.abc import Callable

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.shell import tokenised_lines
from meta.scripts.common.workflows import job_condition

_WORKFLOW = RUNFILES_ROOT / ".github" / "workflows" / "security.yml"

_SETUP_GO = "actions/setup-go@"
_CODEQL_INIT = "github/codeql-action/init@"
_CODEQL_ANALYZE = "github/codeql-action/analyze@"
_SETUP_PYTHON = "actions/setup-python@"
_EXTRACTION_REPORT = "meta.scripts.scan_completeness.codeql_extraction_report"

# Each pins an input the report reads. Both are CodeQL Action *feature* overrides, which take
# precedence over GitHub's feature-flag API — so unsetting one hands the report's inputs back to a
# server-side default, silently, and the report has no way to tell that happened.
_PINNED_FEATURE_ENV = {
    # Overlay reuses a database built from another commit and re-extracts only changed source
    # files. Observed: a base built while Go 1.27 was pinned carried its extraction errors into a
    # PR that had already reverted to 1.26, failing a commit that was in fact clean.
    "CODEQL_ACTION_OVERLAY_ANALYSIS": "false",
    # Without diagnostics in the SARIF there is nothing for the report to read at all.
    "CODEQL_ACTION_EXPORT_DIAGNOSTICS": "true",
}

# README's copy of the fan-in's name is the manifest test's; CLAUDE.md's is only held here.
_CLAUDE_MD = RUNFILES_ROOT / ".claude" / "CLAUDE.md"

_JOBS = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]
_CODEQL = _JOBS["codeql"]


def only_step(what: str, matches: Callable[[dict], object]) -> int:
    """The index of the job's one step that `matches`, so a test can compare positions too.

    Exactly one: with two, what holds of one says nothing about the other.
    """
    found = [i for i, step in enumerate(_CODEQL["steps"]) if matches(step)]
    if len(found) != 1:
        raise AssertionError(f"expected one {what} step in the codeql job, found {len(found)}")
    return found[0]


def action_step(action: str) -> int:
    """The index of the step that `uses` an action, at whatever ref it is pinned to."""
    return only_step(f"`{action}`", lambda step: step.get("uses", "").startswith(action))


def report_command(step: dict) -> list[str]:
    """The words of the command in a step that runs the extraction report; empty if none does."""
    for _, words in tokenised_lines(step.get("run", ""), lambda line: _EXTRACTION_REPORT in line):
        if _EXTRACTION_REPORT in words:
            return words
    return []


def report_step() -> int:
    """The index of the step that runs the extraction report.

    Without it the only record of an extraction failure is `##[error]` lines inside a green job's
    raw log, which GitHub turns into annotations nobody can read.
    """
    return only_step("extraction report", report_command)


class MatrixTest(unittest.TestCase):
    def setUp(self):
        self.matrix = _CODEQL["strategy"]["matrix"]
        self.entries = self.matrix["include"]

    def test_every_row_is_an_include_entry(self):
        """A row from another axis carries no `build-mode`, and the tests below never see it."""
        self.assertEqual(list(self.matrix), ["include"])

    def test_every_entry_declares_a_build_mode(self):
        """An omitted `build-mode:` is not a neutral default; it is autobuild where it matters."""
        self.assertEqual(
            [entry.get("language", entry) for entry in self.entries if "build-mode" not in entry],
            [],
            "codeql-action falls back to the language's own default build mode, which is "
            "autobuild for exactly the languages that cannot use `none` — say the mode here",
        )

    def test_go_is_the_only_language_that_builds(self):
        built = {
            entry.get("language"): entry.get("build-mode")
            for entry in self.entries
            if entry.get("build-mode") != "none"
        }
        self.assertEqual(
            built,
            {"go": "autobuild"},
            "a language analysed by building needs its toolchain installed before "
            "codeql-action/init, the way the setup-go step does for Go — wire one up (and widen "
            "that step's `if:`) before adding it here",
        )


class ToolchainStepTest(unittest.TestCase):
    def setUp(self):
        self.index = action_step(_SETUP_GO)
        self.step = _CODEQL["steps"][self.index]

    def test_toolchain_comes_from_go_work(self):
        self.assertEqual(self.step["with"].get("go-version-file"), "go.work")

    def test_step_is_conditioned_on_the_go_language(self):
        self.assertEqual(job_condition(self.step), "matrix.language == 'go'")

    def test_step_precedes_codeql_init(self):
        self.assertLess(
            self.index,
            action_step(_CODEQL_INIT),
            "setup-go runs after codeql-action/init, so extraction still gets the runner "
            "image's Go",
        )


class ExtractionReportStepTest(unittest.TestCase):
    """CodeQL calls a run that read part of the code a success; this step is what says otherwise."""

    def setUp(self):
        self.analyze = action_step(_CODEQL_ANALYZE)
        self.report = report_step()

    def test_the_report_follows_analyze(self):
        self.assertLess(self.analyze, self.report, "the report reads the SARIF that step writes")

    def test_the_report_reads_the_analyze_steps_sarif(self):
        """The SARIF path is an output of that step, so the report needs its `id:` to reach it."""
        step_id = _CODEQL["steps"][self.analyze].get("id")
        self.assertIn(
            f"${{{{ steps.{step_id}.outputs.sarif-output }}}}",
            _CODEQL["steps"][self.report]["env"].values(),
        )

    def test_the_report_writes_the_step_summary(self):
        """Annotations are the loud channel; the summary is where the detail has to survive."""
        words = report_command(_CODEQL["steps"][self.report])
        self.assertIn("--summary", words)
        self.assertEqual(words[words.index("--summary") + 1], "${GITHUB_STEP_SUMMARY}")

    def test_setup_python_follows_analyze(self):
        """Ahead of extraction it is an interpreter the python extractor resolves imports against.

        The step's own comment says the position matters, which is the same class of coupling the
        setup-go assertion above exists for — and the tidy that groups both `setup-*` steps ahead
        of `init` would pass every other test in this file.
        """
        self.assertLess(
            self.analyze,
            action_step(_SETUP_PYTHON),
            "setup-python runs before extraction, so the python extractor resolves imports "
            "against an interpreter that was not on PATH when the analysis was configured",
        )

    def test_the_reports_inputs_are_pinned(self):
        """Unpinned, these follow GitHub's rollout, and the report's own inputs move under it.

        Job-level, not step-level: init reads them, and init runs before any step of ours.
        """
        for name, value in _PINNED_FEATURE_ENV.items():
            with self.subTest(env=name):
                self.assertEqual(
                    _CODEQL["env"].get(name),
                    value,
                    f"{name} is what keeps the report reading the same thing from run to run; "
                    "without it the analysis can change shape with no change in this repo",
                )


class DocumentedNameTest(unittest.TestCase):
    """CLAUDE.md names the check to require; the manifest test reads README, not this."""

    def test_claude_md_names_the_fan_in(self):
        """Read off the job, so a rename the manifest and README follow cannot leave this behind."""
        self.assertIn(_JOBS["codeql-all"]["name"], _CLAUDE_MD.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
