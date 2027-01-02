"""Holds ci.yml's content checks behind its metadata checks, and behind nothing else.

Scheduling, not enforcement: the rule, why it is drawn there and what it costs are
.claude/CLAUDE.md's, under "Enforcement lives in the ruleset, not in `needs`". This file holds the
shape:

  - every job is classified metadata or content, in both directions;
  - every content job waits, directly or through another job, for every metadata job, and carries
    no `if:` that would let it run past a failed one unless that is recorded here;
  - no metadata job waits on anything, so one cannot skip and hide another's answer, and none
    calls Bazel for anything but `bazel mod`;
  - a content job waits on another content job only where that edge is recorded here.

Classification is a recorded decision rather than a derived one. Whether a job parses source is not
reliably readable from workflow text, so each entry says what the job compares or reads, the way
the enforcement manifest's lists carry a reason each.
"""

import re
import unittest

from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.workflows import job_condition, job_needs, step_containers

_WORKFLOW = RUNFILES_ROOT / ".github/workflows/ci.yml"
_JOBS = {container.label: container.scope for container in step_containers(_WORKFLOW)}

# The tree's declarations — manifests, locks, registration, layout — checked against each other and
# against what generates them. None parses source. Each value says what it compares.
_METADATA = {
    "bazel-lock-check": "MODULE.bazel and its lock against `bazel mod tidy`",
    "modules-check": "module registration, and uv.lock against pyproject.toml",
    "go-work-check": "every go.mod against go.work's `use` entries",
    "adr-numbers-check": "ADR file names",
    "python-version-check": "every language-level declaration against //:.python-version",
    "renovate-markers-check": "renovate.json's custom managers against the pins they track",
    "secrets-check": "the names of tracked files under secrets/",
    "ware-registry-check": "the ware registry against the version files and pattern sets it names",
    "version-file-check": "every registered ware's version file against its branch's rule",
    "file-classification-check": "the names of tracked files against the pattern sets",
}

# Reads code, or builds and tests it. Each value says what it reads.
_CONTENT = {
    "gazelle-check": (
        "every Go and Python import, to derive the BUILD files. BUILD files are build "
        "configuration, but per-package and generated from source; and gazelle's answer moves "
        "with the module metadata the gate checks, so it consumes the gate rather than joining it"
    ),
    "no-cgo-check": 'Go source for `import "C"`, and `go list -deps`',
    "unregistered-publishing-target-check": (
        "every BUILD file, through `bazel query`, for the targets that publish. Bazel beyond "
        "`bazel mod` is content work whatever it reads"
    ),
    "source-coverage-check": "every BUILD file, through `bazel query`, for each ware's inputs",
    "golangci-lint": "Go source, per module",
    "golangci-lint-all": "its matrix's results",
    "ruff": "Python source",
    "ty": "Python source",
    "shellcheck": "shell scripts",
    "shell-allowlist-check": "the shell in scripts, workflows, actions, tool config and Python",
    "actionlint": "the programs in workflow files: expressions, and shell in `run:` blocks",
    "build-and-test-per-target": "everything, per Linux platform",
    "build-and-test-darwin": "everything, on darwin_arm64",
    "build-and-test-all": "its matrices' results",
    "coverage": "everything, once more under coverage instrumentation",
    "coverage-upload": "the lcov artifact `coverage` produced",
}

# Content jobs allowed an `if:`. Any condition on a content job can let it run after a metadata
# check failed — `!cancelled()` and `always()` both do — so each one is named here.
_CONDITIONED = {
    "golangci-lint-all": "a fan-in: `always()` is what lets it refuse a skipped matrix",
    "build-and-test-all": "a fan-in: `always()` is what lets it refuse a skipped matrix",
}

# A metadata check may call Bazel only to resolve the module graph. Any other subcommand builds,
# runs or queries targets, which is content work, and a job doing it here would run on a tree the
# gate exists to refuse while every content check waited on it.
# Not after a word character, dot, hyphen or slash, so `MODULE.bazel`, `.bazelversion` and
# `setup-bazel` do not read as a call.
_BAZEL_CALL = re.compile(r"(?<![\w.\-/])bazel(?:isk)?(?:\s+--\S+)*\s+([a-z][a-z-]*)")
_METADATA_BAZEL_SUBCOMMANDS = frozenset({"mod"})

# The content-to-content edges allowed, each for a reason that is not ordering for its own sake.
_CONTENT_EDGES = {
    ("golangci-lint-all", "golangci-lint"): "a fan-in over its own matrix",
    ("build-and-test-all", "build-and-test-per-target"): "a fan-in over its own matrix",
    ("build-and-test-all", "build-and-test-darwin"): "a fan-in over its own matrix",
    ("coverage-upload", "coverage"): "uploads the artifact `coverage` writes",
}


def upstream_of(job_id: str) -> set[str]:
    """Every job reachable from `job_id` through `needs:`, however many hops away.

    Transitive on purpose: a fan-in reaches the gate through the matrix it aggregates, and
    `coverage-upload` through the job whose artifact it uploads. That orders them after the gate;
    whether they still run when it fails is their `if:`, which `GateTest` reads separately.
    """
    seen: set[str] = set()
    pending = list(job_needs(_JOBS[job_id]))
    while pending:
        needed = pending.pop()
        if needed in seen:
            continue
        seen.add(needed)
        pending.extend(job_needs(_JOBS[needed]))
    return seen


class VacuityTest(unittest.TestCase):
    """Every assertion below iterates something, and an empty something passes them all."""

    def test_the_workflow_parsed(self):
        self.assertTrue(_JOBS, f"no jobs in {_WORKFLOW.name}")

    def test_both_classes_are_populated(self):
        self.assertTrue(_METADATA, "no metadata check, so the gate gates nothing")
        self.assertTrue(_CONTENT, "no content check, so nothing waits on the gate")


class AccountingTest(unittest.TestCase):
    """Every job arrives classified, and every classification names a job."""

    def test_every_job_is_classified_exactly_once(self):
        for job_id in sorted(_JOBS):
            listed = [
                label
                for label, entries in (("metadata", _METADATA), ("content", _CONTENT))
                if job_id in entries
            ]
            with self.subTest(job=job_id):
                self.assertEqual(
                    len(listed),
                    1,
                    f"`{job_id}` is {listed or 'in neither list'}. Put it in exactly one: metadata "
                    "if it checks the tree's declarations and never parses source, content if it "
                    "reads code or builds it. Say what it compares or reads.",
                )

    def test_every_classification_names_a_job(self):
        for job_id in sorted(set(_METADATA) | set(_CONTENT)):
            with self.subTest(job=job_id):
                self.assertIn(
                    job_id,
                    _JOBS,
                    f"`{job_id}` is classified here but is not a job in {_WORKFLOW.name}. If it "
                    "was renamed, this file is now silent about the job that replaced it.",
                )

    def test_every_entry_says_why(self):
        for label, entries in (("metadata", _METADATA), ("content", _CONTENT)):
            for job_id, reason in sorted(entries.items()):
                with self.subTest(job=job_id, list=label):
                    self.assertTrue(
                        reason.strip(), f"`{job_id}` is classified {label} with no reason"
                    )


class GateTest(unittest.TestCase):
    """The shape the gate is."""

    def test_every_content_job_waits_for_every_metadata_job(self):
        for job_id in sorted(_CONTENT):
            upstream = upstream_of(job_id)
            for gate in sorted(_METADATA):
                with self.subTest(job=job_id, gate=gate):
                    self.assertIn(
                        gate,
                        upstream,
                        f"`{job_id}` reads code without waiting for `{gate}`, which checks "
                        f"{_METADATA[gate]} — so it can do real work on a tree whose declarations "
                        "are already known to be broken. Give it `needs: *metadata-gate`.",
                    )

    def test_no_content_job_runs_past_a_failed_gate_unrecorded(self):
        """`needs:` orders a job after the gate; an `if:` can still run it when the gate failed."""
        for job_id in sorted(_CONTENT):
            condition = job_condition(_JOBS[job_id])
            if condition is None:
                continue
            with self.subTest(job=job_id):
                self.assertIn(
                    job_id,
                    _CONDITIONED,
                    f"`{job_id}` carries `if: {condition}`, so it can run after a metadata check "
                    "failed — real work on a tree the gate exists to refuse. Remove the condition, "
                    "or record why this job needs it.",
                )

    def test_every_recorded_condition_is_still_there(self):
        """An exemption for a job that lost its `if:` is a hole waiting for the next one."""
        for job_id, reason in sorted(_CONDITIONED.items()):
            with self.subTest(job=job_id):
                self.assertTrue(reason.strip(), "a recorded condition with no reason is a hole")
                self.assertIn(job_id, _CONTENT, f"`{job_id}` is not a content job")
                self.assertIsNotNone(
                    job_condition(_JOBS[job_id]),
                    f"`{job_id}` no longer carries an `if:`; remove it from _CONDITIONED",
                )

    def test_no_metadata_job_calls_bazel_beyond_mod(self):
        """A misfiled build would run ungated, and hold every content check behind it."""
        for job_id in sorted(_METADATA):
            for step in _JOBS[job_id].get("steps") or []:
                for subcommand in _BAZEL_CALL.findall(step.get("run") or ""):
                    with self.subTest(job=job_id, subcommand=subcommand):
                        self.assertIn(
                            subcommand,
                            _METADATA_BAZEL_SUBCOMMANDS,
                            f"`{job_id}` is classified metadata but runs `bazel {subcommand}`, "
                            "which works on targets rather than the module graph. It is content.",
                        )

    def test_no_metadata_job_waits_on_anything(self):
        """A metadata check behind another would skip when it fails, and hide its own answer."""
        for job_id in sorted(_METADATA):
            with self.subTest(job=job_id):
                self.assertEqual(
                    job_needs(_JOBS[job_id]),
                    (),
                    f"`{job_id}` is a metadata check with a `needs:`. If what it needs fails, it "
                    "reports `skipped` instead of its own verdict, and the author fixes one "
                    "declaration only to learn about the next on the following push.",
                )


class ContentEdgeTest(unittest.TestCase):
    """Content checks are peers: one waits on another only for a recorded reason."""

    def test_every_content_to_content_edge_is_recorded(self):
        for job_id in sorted(_CONTENT):
            for needed in job_needs(_JOBS[job_id]):
                if needed not in _CONTENT:
                    continue
                with self.subTest(job=job_id, needs=needed):
                    self.assertIn(
                        (job_id, needed),
                        _CONTENT_EDGES,
                        f"`{job_id}` waits on `{needed}`, another content check, so a failure in "
                        f"`{needed}` now hides `{job_id}`'s result. Content checks report "
                        "independently; record the edge with its reason only if it is a fan-in "
                        "over its own matrix or consumes an artifact.",
                    )

    def test_every_recorded_edge_exists(self):
        """A recorded edge the workflow no longer has explains nothing."""
        for (job_id, needed), reason in sorted(_CONTENT_EDGES.items()):
            with self.subTest(job=job_id, needs=needed):
                self.assertTrue(reason.strip(), "a recorded edge with no reason is a hole")
                self.assertIn(
                    needed,
                    job_needs(_JOBS.get(job_id, {})),
                    f"`{job_id}` no longer waits on `{needed}`; remove the recorded edge",
                )


if __name__ == "__main__":
    unittest.main()
